"""Backtest API — submit, poll, and retrieve results."""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import ValidationError as AppValidationError
from core.schemas import ApiResponse
from core.security import current_user, require_csrf
from db.base import get_session
from db.models import Backtest, Trade, TradeVar

router = APIRouter(tags=["backtest"])
IST = ZoneInfo("Asia/Kolkata")


class BacktestIn(BaseModel):
    strategy: str           # "module.ClassName"
    symbol: str             # instrument_token as string (e.g. "256265")
    timeframe: str          # minute | 5minute | 15minute | 60minute | day
    date_from: str          # YYYY-MM-DD
    date_to: str            # YYYY-MM-DD
    params: dict = {}


@router.post("")
async def submit_backtest(
    body: BacktestIn,
    background_tasks: BackgroundTasks,
    user: str = Depends(current_user),
    _csrf: None = Depends(require_csrf),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    valid_intervals = {"minute", "3minute", "5minute", "10minute", "15minute",
                       "30minute", "60minute", "day"}
    if body.timeframe not in valid_intervals:
        raise AppValidationError(f"Invalid timeframe: {body.timeframe!r}")

    bt = Backtest(
        strategy=body.strategy,
        symbol=body.symbol,
        timeframe=body.timeframe,
        date_from=body.date_from,
        date_to=body.date_to,
        params_json=json.dumps(body.params),
        status="pending",
    )
    session.add(bt)
    await session.flush()
    bt_id = bt.id
    await session.commit()

    from engine.backtest_runner import run_backtest
    background_tasks.add_task(run_backtest, bt_id)

    return ApiResponse(data={"id": bt_id, "status": "pending"})


@router.get("")
async def list_backtests(
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    stmt = select(Backtest).order_by(Backtest.id.desc()).limit(50)
    rows = (await session.execute(stmt)).scalars().all()
    return ApiResponse(data=[_bt_row(r) for r in rows])


@router.get("/{bt_id}")
async def get_backtest(
    bt_id: int,
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    bt = await session.get(Backtest, bt_id)
    if bt is None:
        raise AppValidationError(f"Backtest {bt_id} not found.")
    return ApiResponse(data=_bt_row(bt, full=True))


@router.get("/{bt_id}/sessions")
async def get_sessions(
    bt_id: int,
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    bt = await session.get(Backtest, bt_id)
    if bt is None:
        raise AppValidationError(f"Backtest {bt_id} not found.")

    result = json.loads(bt.result_json) if bt.result_json else {}
    run_id = result.get("run_id")
    if not run_id:
        return ApiResponse(data={"sessions": []})

    stmt = select(Trade).where(Trade.run_id == run_id).order_by(Trade.entry_at)
    trades = list((await session.execute(stmt)).scalars().all())

    sessions = []
    for t in trades:
        tv_stmt = (
            select(TradeVar)
            .where(TradeVar.trade_id == t.id)
            .order_by(TradeVar.ts.desc())
            .limit(1)
        )
        latest_tv = (await session.execute(tv_stmt)).scalar_one_or_none()
        latest_vars: dict = json.loads(latest_tv.vars_json) if latest_tv else {}

        sessions.append({
            "trade_id": t.id,
            "session_date": t.entry_at.astimezone(IST).strftime("%Y-%m-%d"),
            "direction": t.direction or ("LONG" if t.side == "BUY" else "SHORT"),
            "side": t.side,
            "qty": t.qty,
            "entry_time": t.entry_at.astimezone(IST).strftime("%H:%M"),
            "entry_price": t.entry_price,
            "exit_time": t.exit_at.astimezone(IST).strftime("%H:%M") if t.exit_at else None,
            "exit_price": t.exit_price,
            "pnl": t.pnl,
            "exit_reason": t.exit_reason,
            "status": t.status,
            "opening_reference": t.opening_reference or latest_vars.get("opening_reference"),
            "armed": bool(latest_vars.get("armed", False)),
            "best_fav_pct": t.best_favourable_pct or latest_vars.get("best_favourable_pct"),
            "highest_milestone_pct": t.highest_milestone_pct or latest_vars.get("current_milestone_pct"),
            "has_chart_data": latest_tv is not None,
        })

    return ApiResponse(data={"sessions": sessions})


@router.get("/{bt_id}/sessions/{trade_id}/chart")
async def get_session_chart(
    bt_id: int,
    trade_id: int,
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    bt = await session.get(Backtest, bt_id)
    if bt is None:
        raise AppValidationError(f"Backtest {bt_id} not found.")

    trade = await session.get(Trade, trade_id)
    if trade is None:
        raise AppValidationError(f"Trade {trade_id} not found.")

    from services import kite_service
    if not await kite_service.ensure_client(session):
        raise AppValidationError("Kite not connected — connect via the dashboard to view intraday charts.")

    from integrations.kite.historical import fetch_candles, resolve_token
    instrument_token = await resolve_token(bt.symbol)
    date_str = trade.entry_at.astimezone(IST).strftime("%Y-%m-%d")

    minute_candles = await fetch_candles(
        instrument_token=instrument_token,
        from_date=date_str,
        to_date=date_str,
        interval="minute",
    )

    # Build ratchet timeline from trade_var snapshots
    tv_stmt = select(TradeVar).where(TradeVar.trade_id == trade_id).order_by(TradeVar.ts)
    trade_vars = list((await session.execute(tv_stmt)).scalars().all())

    ratchet_by_minute: dict = {}
    for tv in trade_vars:
        minute_key = tv.ts.astimezone(IST).strftime("%H:%M")
        v = json.loads(tv.vars_json)
        ratchet_by_minute[minute_key] = v

    entry_time_str = trade.entry_at.astimezone(IST).strftime("%H:%M")
    exit_time_str = trade.exit_at.astimezone(IST).strftime("%H:%M") if trade.exit_at else None

    # Merge minute candles with ratchet state (step-forward propagation)
    chart: list[dict] = []
    current_trail_stop: float | None = None

    for raw in minute_candles:
        ts = raw["date"]
        if not isinstance(ts, datetime):
            ts = datetime.fromisoformat(str(ts))
        if ts.tzinfo is None:
            from datetime import timezone
            ts = ts.replace(tzinfo=timezone.utc)

        minute_str = ts.astimezone(IST).strftime("%H:%M")

        if minute_str in ratchet_by_minute:
            v = ratchet_by_minute[minute_str]
            if v.get("armed") and v.get("exit_trigger_price"):
                current_trail_stop = float(v["exit_trigger_price"])

        chart.append({
            "time": minute_str,
            "price": float(raw["close"]),
            "trail_stop": current_trail_stop,
            "is_entry": minute_str == entry_time_str,
            "is_exit": minute_str == exit_time_str,
        })

    return ApiResponse(data={
        "trade_id": trade_id,
        "session_date": date_str,
        "direction": trade.direction or ("LONG" if trade.side == "BUY" else "SHORT"),
        "entry_time": entry_time_str,
        "entry_price": trade.entry_price,
        "exit_time": exit_time_str,
        "exit_price": trade.exit_price,
        "exit_reason": trade.exit_reason,
        "pnl": trade.pnl,
        "qty": trade.qty,
        "opening_reference": trade.opening_reference,
        "best_fav_pct": trade.best_favourable_pct,
        "chart": chart,
    })


def _bt_row(bt: Backtest, *, full: bool = False) -> dict:
    result = json.loads(bt.result_json) if bt.result_json else None
    row: dict = {
        "id": bt.id,
        "strategy": bt.strategy.split(".")[-1] if bt.strategy else bt.strategy,
        "strategy_full": bt.strategy,
        "symbol": bt.symbol,
        "timeframe": bt.timeframe,
        "date_from": bt.date_from,
        "date_to": bt.date_to,
        "status": bt.status,
        "started_at": bt.started_at.astimezone(IST).isoformat() if bt.started_at else None,
        "finished_at": bt.finished_at.astimezone(IST).isoformat() if bt.finished_at else None,
    }
    if full and result:
        row["result"] = result
    elif result:
        row["run_id"] = result.get("run_id")
        row["metrics"] = result.get("metrics")
        row["error"] = result.get("error")
    return row
