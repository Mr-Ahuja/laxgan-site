"""Standalone backtest runner — feeds historical candles through the engine offline.

Does NOT touch the live EngineState singleton so it can run in the background
while the paper/live engine is idle.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, time

from sqlalchemy import select

from core.clock import IST
from core.logging import get_logger
from db.base import async_session
from db.models import Backtest, Run, Trade, TradeVar
from engine.data.types import CandleData, TickData
from engine.strategy.loader import instantiate, load_strategy
from engine.strategy.position import Position
from integrations.kite.historical import fetch_candles, resolve_token

# IST end-of-session forced square-off (matches engine RiskGuard default)
_SQUAREOFF = time(15, 15)

log = get_logger(__name__)


def _compute_metrics(trades: list[Trade]) -> dict:
    closed = [t for t in trades if t.pnl is not None]
    if not closed:
        return {"total_trades": 0, "wins": 0, "losses": 0}

    pnls = [t.pnl for t in closed]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]

    gross_profit = sum(wins) if wins else 0.0
    gross_loss = abs(sum(losses)) if losses else 0.0
    profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 0 else None

    # Max drawdown from cumulative P&L series
    cum = 0.0
    peak = 0.0
    max_dd = 0.0
    for p in sorted(pnls, key=lambda _: 0):  # order preserved (entry_at sorted)
        cum += p
        if cum > peak:
            peak = cum
        dd = peak - cum
        if dd > max_dd:
            max_dd = dd

    return {
        "total_trades": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(closed) * 100, 1) if closed else None,
        "avg_win": round(gross_profit / len(wins), 2) if wins else None,
        "avg_loss": round(-gross_loss / len(losses), 2) if losses else None,
        "profit_factor": profit_factor,
        "total_pnl": round(sum(pnls), 2),
        "max_drawdown": round(max_dd, 2),
        "largest_win": round(max(wins), 2) if wins else None,
        "largest_loss": round(min(losses), 2) if losses else None,
    }


async def run_backtest(backtest_id: int) -> None:
    """Background task: load config from DB, run, save results."""
    async with async_session() as session:
        bt = await session.get(Backtest, backtest_id)
        if bt is None:
            log.error("backtest_not_found", id=backtest_id)
            return

        try:
            bt.status = "running"
            bt.started_at = datetime.now(UTC)
            await session.commit()

            params = json.loads(bt.params_json or "{}")

            # Rehydrate the shared Kite client from the stored token if this process
            # hasn't primed it yet (e.g. after a restart) — keeps the historical fetch
            # consistent with what /kite/status shows in the header.
            from services import kite_service
            if not await kite_service.ensure_client(session):
                raise RuntimeError("Kite not connected — log in via the dashboard first.")

            # Accept a numeric token or a symbol name (e.g. "KOTAKBANK" / "NSE:KOTAKBANK").
            instrument_token = await resolve_token(bt.symbol)

            # ── Fetch historical candles ─────────────────────────────────────
            raw_candles = await fetch_candles(
                instrument_token=instrument_token,
                from_date=bt.date_from,
                to_date=bt.date_to,
                interval=bt.timeframe,
            )

            if not raw_candles:
                raise RuntimeError("No candles returned from Kite Historical API for this range.")

            # ── Create a fresh Run row ────────────────────────────────────────
            run = Run(
                mode="backtest",
                strategy=bt.strategy,
                params_json=bt.params_json or "{}",
                instrument=bt.symbol,
                started_at=datetime.now(UTC),
                status="running",
            )
            session.add(run)
            await session.flush()  # get run.id
            run_id = run.id

            # ── Build the strategy ───────────────────────────────────────────
            # This is a close-price simulator: entries/exits are booked at each
            # candle's close (no broker fill queue). Intrabar precision is therefore
            # approximate — see docs/06-backtest.md.
            cls = load_strategy(bt.strategy)
            strategy = instantiate(cls, params_override=params)
            strategy._run_id = run_id
            strategy._mode = "backtest"

            strategy.on_start()
            strategy._reset_session_indicators()

            position = None
            trade_id = None

            # ── Feed candles ─────────────────────────────────────────────────
            for raw in raw_candles:
                ts = raw["date"]
                if not isinstance(ts, datetime):
                    ts = datetime.fromisoformat(str(ts))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=UTC)

                candle = CandleData(
                    instrument_token=instrument_token,
                    timeframe=bt.timeframe,
                    ts=ts,
                    open=float(raw["open"]),
                    high=float(raw["high"]),
                    low=float(raw["low"]),
                    close=float(raw["close"]),
                    volume=int(raw["volume"]),
                    is_complete=True,
                )

                strategy._feed_candle(candle)

                # The hooks expect a TickData (with .ltp); synthesize one at the bar
                # close. NOTE: close-only ticks → intrabar stop precision is approximate
                # (a stop touched and recovered within the bar is not seen).
                tick = TickData(
                    instrument_token=instrument_token,
                    ts=candle.ts,
                    ltp=candle.close,
                    qty=0,
                    volume=int(raw["volume"]),
                )
                strategy._observe(tick)

                # Strategy hooks
                if position is None:
                    order = strategy._call_entry(tick)
                    if order:
                        direction = "LONG" if order.side == "BUY" else "SHORT"
                        trade = Trade(
                            run_id=run_id,
                            symbol=str(bt.symbol),
                            instrument_token=instrument_token,
                            side=order.side,
                            qty=order.qty,
                            mode="backtest",
                            entry_price=candle.close,
                            entry_at=candle.ts,
                            status="open",
                            direction=direction,
                        )
                        session.add(trade)
                        await session.flush()
                        trade_id = trade.id
                        position = Position(
                            trade_id=trade_id,
                            side=direction,
                            qty=order.qty,
                            entry_price=candle.close,
                            entry_time=candle.ts,
                            mode="backtest",
                        )
                else:
                    position.update_ltp(candle.close)
                    strategy._call_on_tick(tick, position)

                    # Persist ratchet state snapshot whenever pos.vars changed
                    if position.vars._dirty:
                        position.vars.mark_clean()
                        tv = TradeVar(
                            trade_id=trade_id,
                            ts=candle.ts,
                            vars_json=json.dumps(dict(position.vars)),
                        )
                        session.add(tv)

                    exit_reason: str | None = None
                    should_exit = strategy._call_exit(tick, position)
                    if should_exit:
                        exit_reason = "trailing_reversal"

                    # Risk backstop — 15:15 IST forced exit
                    if not should_exit:
                        ist_time = candle.ts.astimezone(IST).time()
                        if ist_time >= _SQUAREOFF:
                            should_exit = True
                            exit_reason = "forced_squareoff"

                    if should_exit and trade_id is not None:
                        trade = await session.get(Trade, trade_id)
                        if trade:
                            trade.exit_price = candle.close
                            trade.exit_at = candle.ts
                            trade.pnl = round(position.pnl, 2)
                            trade.status = "closed"
                            trade.exit_reason = exit_reason or "strategy"
                            # Copy final ratchet summary fields if available
                            vars_snap = dict(position.vars)
                            trade.opening_reference = vars_snap.get("opening_reference")
                            trade.opening_reference_source = vars_snap.get("opening_reference_source")
                            trade.best_favourable_pct = vars_snap.get("best_favourable_pct")
                            trade.highest_milestone_pct = vars_snap.get("current_milestone_pct")
                            trade.protected_move_pct_at_exit = vars_snap.get("protected_move_pct")
                        position = None
                        trade_id = None

            # Close any still-open position at last candle
            if position and trade_id:
                last = raw_candles[-1]
                last_price = float(last["close"])
                position.update_ltp(last_price)
                trade = await session.get(Trade, trade_id)
                if trade:
                    trade.exit_price = last_price
                    trade.exit_at = candle.ts if raw_candles else datetime.now(UTC)
                    trade.pnl = round(position.pnl, 2)
                    trade.status = "closed"
                    trade.exit_reason = "forced_squareoff"
                    vars_snap = dict(position.vars)
                    trade.opening_reference = vars_snap.get("opening_reference")
                    trade.best_favourable_pct = vars_snap.get("best_favourable_pct")
                    trade.highest_milestone_pct = vars_snap.get("current_milestone_pct")
                    trade.protected_move_pct_at_exit = vars_snap.get("protected_move_pct")

            run.stopped_at = datetime.now(UTC)
            run.status = "stopped"
            await session.flush()

            # ── Collect trades and metrics ────────────────────────────────────
            result = await session.execute(
                select(Trade).where(Trade.run_id == run_id)
            )
            trades = list(result.scalars().all())
            metrics = _compute_metrics(trades)

            bt.status = "done"
            bt.finished_at = datetime.now(UTC)
            bt.result_json = json.dumps({"run_id": run_id, "metrics": metrics})
            await session.commit()

            log.info("backtest_done", id=backtest_id, run_id=run_id,
                     trades=metrics.get("total_trades"))

        except Exception as exc:
            log.error("backtest_error", id=backtest_id, error=str(exc))
            bt.status = "error"
            bt.result_json = json.dumps({"error": str(exc)})
            await session.commit()
