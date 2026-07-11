"""Analytics API — equity curve, metrics, and daily breakdown."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import ValidationError as AppValidationError
from core.schemas import ApiResponse
from core.security import current_user
from db.base import get_session
from db.models import Run, Trade

router = APIRouter(tags=["analytics"])
IST = ZoneInfo("Asia/Kolkata")


def _metrics_from_trades(trades: list[Trade]) -> dict:
    closed = [t for t in trades if t.pnl is not None]
    if not closed:
        return {
            "total_trades": 0, "wins": 0, "losses": 0,
            "win_rate": None, "avg_win": None, "avg_loss": None,
            "profit_factor": None, "total_pnl": 0.0,
            "max_drawdown": 0.0, "largest_win": None, "largest_loss": None,
        }

    # closed is filtered to t.pnl is not None above; normalise to plain floats so the
    # arithmetic below doesn't fight the float | None column type.
    pnls: list[float] = [float(t.pnl) for t in closed]  # type: ignore[arg-type]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    gross_profit = sum(wins) if wins else 0.0
    gross_loss = abs(sum(losses)) if losses else 0.0

    # Drawdown from cumulative equity (sorted by exit_at)
    sorted_pnls = [
        float(t.pnl)  # type: ignore[arg-type]
        for t in sorted(closed, key=lambda t: t.exit_at or t.entry_at)
    ]
    cum, peak, max_dd = 0.0, 0.0, 0.0
    for p in sorted_pnls:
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
        "win_rate": round(len(wins) / len(closed) * 100, 1),
        "avg_win": round(gross_profit / len(wins), 2) if wins else None,
        "avg_loss": round(-gross_loss / len(losses), 2) if losses else None,
        "profit_factor": round(gross_profit / gross_loss, 2) if gross_loss > 0 else None,
        "total_pnl": round(sum(pnls), 2),
        "max_drawdown": round(max_dd, 2),
        "largest_win": round(max(wins), 2) if wins else None,
        "largest_loss": round(min(losses), 2) if losses else None,
    }


def _equity_series(trades: list[Trade]) -> list[dict]:
    """Cumulative P&L series sorted by trade exit time."""
    closed = sorted(
        [t for t in trades if t.pnl is not None and t.exit_at is not None],
        key=lambda t: t.exit_at,  # type: ignore[arg-type]
    )
    cum = 0.0
    points = []
    for t in closed:
        cum += t.pnl  # type: ignore[operator]
        exit_ist = t.exit_at.astimezone(IST)  # type: ignore[union-attr]
        points.append({
            "date": exit_ist.strftime("%d %b %H:%M"),
            "pnl": round(cum, 2),
            "trade_pnl": round(t.pnl, 2),  # type: ignore[arg-type]
            "symbol": t.symbol,
        })
    return points


def _daily_series(trades: list[Trade]) -> list[dict]:
    """Per-day P&L totals."""
    closed = [t for t in trades if t.pnl is not None and t.exit_at is not None]
    daily: dict[str, float] = {}
    for t in closed:
        day = t.exit_at.astimezone(IST).strftime("%d %b")  # type: ignore[union-attr]
        daily[day] = round(daily.get(day, 0.0) + t.pnl, 2)  # type: ignore[operator]
    return [{"date": d, "pnl": v} for d, v in daily.items()]


async def _load_trades(
    session: AsyncSession,
    run_id: int | None,
    mode: str | None,
) -> list[Trade]:
    stmt = select(Trade).where(Trade.status == "closed")
    if run_id is not None:
        stmt = stmt.where(Trade.run_id == run_id)
    if mode:
        stmt = stmt.where(Trade.mode == mode)
    stmt = stmt.order_by(Trade.exit_at.asc())
    return list((await session.execute(stmt)).scalars().all())


@router.get("/metrics")
async def get_metrics(
    run_id: int | None = None,
    mode: str | None = None,
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    trades = await _load_trades(session, run_id, mode)
    return ApiResponse(data=_metrics_from_trades(trades))


@router.get("/equity")
async def get_equity(
    run_id: int | None = None,
    mode: str | None = None,
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    trades = await _load_trades(session, run_id, mode)
    return ApiResponse(data=_equity_series(trades))


@router.get("/daily")
async def get_daily(
    run_id: int | None = None,
    mode: str | None = None,
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    trades = await _load_trades(session, run_id, mode)
    return ApiResponse(data=_daily_series(trades))


@router.get("/ohlc")
async def get_ohlc(
    instrument: str,
    date_from: str,
    date_to: str,
    user: str = Depends(current_user),
) -> ApiResponse:
    """Daily OHLC candles for an instrument over a date range.

    instrument: exchange:symbol string, e.g. "NSE:SBIN"
    date_from / date_to: YYYY-MM-DD
    Requires an active Kite session.
    """
    from datetime import datetime as _dt
    from integrations.kite.historical import fetch_candles, resolve_token

    try:
        token = await resolve_token(instrument)
        candles = await fetch_candles(token, date_from, date_to, "day")
    except RuntimeError as exc:
        raise AppValidationError(str(exc)) from exc

    rows = []
    for c in candles:
        dt = c["date"]
        if isinstance(dt, _dt):
            label = dt.strftime("%d %b")
            date_str = dt.strftime("%Y-%m-%d")
        elif hasattr(dt, "strftime"):
            label = dt.strftime("%d %b")
            date_str = dt.strftime("%Y-%m-%d")
        else:
            date_str = str(dt)[:10]
            try:
                label = _dt.fromisoformat(date_str).strftime("%d %b")
            except ValueError:
                label = date_str
        rows.append({
            "date": date_str,
            "label": label,
            "open": round(float(c["open"]), 2),
            "high": round(float(c["high"]), 2),
            "low": round(float(c["low"]), 2),
            "close": round(float(c["close"]), 2),
            "volume": int(c.get("volume", 0)),
        })
    return ApiResponse(data=rows)


@router.get("/trades")
async def get_trades(
    run_id: int | None = None,
    mode: str | None = None,
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    trades = await _load_trades(session, run_id, mode)
    rows = []
    for t in trades:
        duration_mins: float | None = None
        if t.entry_at and t.exit_at:
            delta = t.exit_at - t.entry_at
            duration_mins = round(delta.total_seconds() / 60, 1)
        rows.append({
            "id": t.id,
            "run_id": t.run_id,
            "symbol": t.symbol,
            "side": t.side,
            "qty": t.qty,
            "mode": t.mode,
            "entry_price": t.entry_price,
            "exit_price": t.exit_price,
            "pnl": round(float(t.pnl), 2) if t.pnl is not None else None,
            "entry_at": t.entry_at.astimezone(IST).strftime("%d %b %H:%M") if t.entry_at else None,
            "exit_at": t.exit_at.astimezone(IST).strftime("%d %b %H:%M") if t.exit_at else None,
            "exit_reason": t.exit_reason,
            "duration_mins": duration_mins,
        })
    return ApiResponse(data=rows)


@router.get("/runs")
async def list_runs(
    mode: str | None = None,
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    stmt = select(Run).order_by(Run.started_at.desc()).limit(100)
    if mode:
        stmt = stmt.where(Run.mode == mode)
    runs = (await session.execute(stmt)).scalars().all()
    return ApiResponse(data=[
        {
            "id": r.id,
            "mode": r.mode,
            "strategy": r.strategy.split(".")[-1] if r.strategy else r.strategy,
            "started_at": r.started_at.astimezone(IST).strftime("%d %b %H:%M"),
            "stopped_at": r.stopped_at.astimezone(IST).strftime("%d %b %H:%M") if r.stopped_at else None,
            "status": r.status,
        }
        for r in runs
    ])
