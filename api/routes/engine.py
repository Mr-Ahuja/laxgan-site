"""Engine control API — thin routes that delegate to services.engine_service.

All mutation endpoints require a valid JWT session (current_user) and a
double-submit CSRF token (require_csrf).  Kill additionally needs X-Kill-Token.

New endpoints vs original:
  GET  /engine/status           — now includes phase, halted, kite_connected
  GET  /engine/preflight        — readiness checklist before live start (#2)
  GET  /engine/strategies/{n}/profile — parsed strategy profile (#8)
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import ValidationError as AppValidationError
from core.schemas import ApiResponse
from core.security import current_user, require_csrf
from db.base import get_session
from engine.runner import get_engine_state

router = APIRouter(tags=["engine"])


# ── Request schemas ────────────────────────────────────────────────────────────

class EngineStartIn(BaseModel):
    strategy: str
    mode: str = "paper"
    params: dict[str, Any] = {}
    instrument: str | None = None       # optional runtime instrument override (e.g. "NSE:SBIN")
    execution_mode: str = "tick"        # "tick" | "candle"


class ReconcileAdoptIn(BaseModel):
    side: str
    qty: int
    avg_price: float


class ScheduleIn(BaseModel):
    strategy: str
    instrument: str | None = None
    mode: str = "paper"
    params: dict[str, Any] = {}
    scheduled_date: str             # YYYY-MM-DD
    execution_mode: str = "tick"    # "tick" | "candle"


# ── Strategy discovery ─────────────────────────────────────────────────────────

@router.get("/strategies")
async def list_strategies(user: str = Depends(current_user)) -> ApiResponse:
    from engine.strategy.loader import discover_strategies
    found = discover_strategies()
    return ApiResponse(data={"strategies": list(found.keys())})


# ── Strategy profile (#8) ──────────────────────────────────────────────────────

@router.get("/strategies/{strategy_name:path}/profile")
async def get_strategy_profile(
    strategy_name: str,
    user: str = Depends(current_user),
) -> ApiResponse:
    from engine.strategy.loader import StrategyLoadError
    from services.engine_service import strategy_profile
    try:
        return ApiResponse(data=strategy_profile(strategy_name))
    except StrategyLoadError as exc:
        raise AppValidationError(str(exc)) from exc


# ── Status (#1) ────────────────────────────────────────────────────────────────

@router.get("/status")
async def engine_status(
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    import services.kite_service as kite_svc
    s = get_engine_state()
    kite = await kite_svc.status(session)

    # Compute the explicit phase — engine state alone gives idle/running/safe/halted;
    # we layer in Kite connection to distinguish kite_connected from idle.
    phase = s.phase
    if phase == "idle" and kite["connected"]:
        phase = "kite_connected"

    return ApiResponse(data={
        **s.snapshot(),
        "phase": phase,
        "kite_connected": kite["connected"],
    })


# ── Preflight (#2) ─────────────────────────────────────────────────────────────

@router.get("/preflight")
async def engine_preflight(
    mode: str = "live",
    strategy: str = "",
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    """Return a structured readiness checklist for the given mode + strategy."""
    from services.engine_service import preflight_checks
    result = await preflight_checks(mode=mode, strategy_name=strategy, session=session)
    return ApiResponse(data=result)


# ── Start ──────────────────────────────────────────────────────────────────────

@router.post("/start")
async def engine_start(
    body: EngineStartIn,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    user: str = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> ApiResponse:
    s = get_engine_state()
    if s.running:
        raise AppValidationError("Engine is already running. Stop it first.")
    if body.mode not in ("paper", "live", "backtest"):
        raise AppValidationError(f"Invalid mode: {body.mode!r}")

    from services.engine_service import start_engine
    result = await start_engine(
        strategy_name=body.strategy,
        mode=body.mode,
        params=body.params or None,
        instrument=body.instrument or None,
        execution_mode=body.execution_mode,
        session=session,
        background_tasks=background_tasks,
    )
    return ApiResponse(data=result)


# ── Stop ───────────────────────────────────────────────────────────────────────

@router.post("/stop")
async def engine_stop(
    user: str = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> ApiResponse:
    from services.engine_service import stop_engine
    try:
        result = await stop_engine(reason="manual")
    except ValueError as exc:
        raise AppValidationError(str(exc)) from exc
    return ApiResponse(data=result)


# ── Kill-switch ────────────────────────────────────────────────────────────────

@router.post("/kill")
async def engine_kill(
    user: str = Depends(current_user),
    _csrf: None = Depends(require_csrf),
    x_kill_token: str | None = Header(default=None, alias="X-Kill-Token"),
) -> ApiResponse:
    from services.engine_service import kill_engine
    try:
        result = await kill_engine(x_kill_token or "")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Invalid kill token") from exc
    except ValueError as exc:
        raise AppValidationError(str(exc)) from exc
    return ApiResponse(data=result)


# ── SAFE-mode reconciliation ───────────────────────────────────────────────────

@router.post("/reconcile/adopt")
async def reconcile_adopt(
    body: ReconcileAdoptIn,
    user: str = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> ApiResponse:
    s = get_engine_state()
    if not s.safe_mode or s.runner is None:
        raise AppValidationError("Engine is not in SAFE mode.")
    await s.runner.reconcile_adopt(side=body.side, qty=body.qty, avg_price=body.avg_price)
    return ApiResponse(data={"adopted": True})


@router.post("/reconcile/square-off")
async def reconcile_squareoff(
    user: str = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> ApiResponse:
    s = get_engine_state()
    if not s.safe_mode or s.runner is None:
        raise AppValidationError("Engine is not in SAFE mode.")
    await s.runner.reconcile_squareoff()
    return ApiResponse(data={"squared_off": True})


@router.post("/resume")
async def engine_resume(
    user: str = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> ApiResponse:
    s = get_engine_state()
    if not s.safe_mode or s.runner is None:
        raise AppValidationError("Engine is not in SAFE mode.")
    await s.runner.reconcile_resume()
    return ApiResponse(data={"resumed": True})


# ── Scheduled runs ─────────────────────────────────────────────────────────────

@router.post("/schedule")
async def engine_schedule_create(
    body: ScheduleIn,
    user: str = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> ApiResponse:
    import re
    from core.clock import now_ist
    from services.scheduler_service import create_schedule

    if not re.match(r"^\d{4}-\d{2}-\d{2}$", body.scheduled_date):
        raise AppValidationError("scheduled_date must be YYYY-MM-DD")
    today = now_ist().strftime("%Y-%m-%d")
    if body.scheduled_date < today:
        raise AppValidationError("scheduled_date cannot be in the past")
    if body.mode not in ("paper", "live"):
        raise AppValidationError(f"Invalid mode: {body.mode!r}. Scheduled runs support paper and live only.")

    sr = await create_schedule(
        strategy=body.strategy,
        instrument=body.instrument or None,
        mode=body.mode,
        params=body.params,
        scheduled_date=body.scheduled_date,
        execution_mode=body.execution_mode,
    )
    return ApiResponse(data={"id": sr.id, "scheduled_date": sr.scheduled_date, "status": sr.status})


@router.get("/schedules")
async def engine_schedules_list(
    user: str = Depends(current_user),
) -> ApiResponse:
    from services.scheduler_service import list_schedules
    return ApiResponse(data=await list_schedules())


@router.delete("/schedules/{schedule_id}")
async def engine_schedule_cancel(
    schedule_id: int,
    user: str = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> ApiResponse:
    from services.scheduler_service import cancel_schedule
    ok = await cancel_schedule(schedule_id)
    if not ok:
        raise AppValidationError("Schedule not found or already triggered.")
    return ApiResponse(data={"cancelled": True})


# ── Trade data queries ─────────────────────────────────────────────────────────

@router.get("/trades")
async def list_trades(
    run_id: int | None = None,
    status: str | None = None,
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    from sqlalchemy import select

    from db.models import Trade

    stmt = select(Trade)
    if run_id is not None:
        stmt = stmt.where(Trade.run_id == run_id)
    if status is not None:
        stmt = stmt.where(Trade.status == status)
    stmt = stmt.order_by(Trade.entry_at.desc()).limit(50)
    result = await session.execute(stmt)
    trades = result.scalars().all()
    return ApiResponse(data=[
        {
            "id": t.id, "symbol": t.symbol, "side": t.side, "qty": t.qty,
            "mode": t.mode, "entry_price": t.entry_price,
            "entry_at": t.entry_at.isoformat(), "status": t.status,
            "exit_price": t.exit_price,
            "exit_at": t.exit_at.isoformat() if t.exit_at else None,
            "pnl": t.pnl, "exit_reason": t.exit_reason,
        }
        for t in trades
    ])


@router.get("/trades/{trade_id}/vars")
async def get_trade_vars(
    trade_id: int,
    user: str = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse:
    import json

    from db.repositories import TradeVarRepository

    repo = TradeVarRepository(session)
    latest = await repo.latest(trade_id)
    if not latest:
        return ApiResponse(data=[])
    snap = json.loads(latest.vars_json)
    return ApiResponse(data=[{"key": k, "value": v} for k, v in snap.items()])


# ── Kite postback webhook ──────────────────────────────────────────────────────

@router.post("/postback")
async def kite_postback(data: dict[str, Any]) -> dict:
    s = get_engine_state()
    if s.running and s.mode == "live" and s.runner is not None:
        from engine.brokers.live import LiveBroker
        broker = s.runner._broker
        if isinstance(broker, LiveBroker):
            fill = await broker.handle_postback(data)
            if fill:
                from core.events import Event, bus
                await bus.publish(Event("order_fill", {
                    "order_ref": fill.order_ref,
                    "state": fill.state,
                    "qty": fill.filled_qty,
                    "price": fill.avg_price,
                }))
    return {"status": "ok"}
