"""Engine orchestration service (#7) — thin wrapper called by API routes.

API routes validate input and delegate here. This service owns:
  - run lifecycle (start / stop / kill)
  - broker and MarketDataRuntime wiring
  - the background _run_loop event task
  - preflight readiness checks
  - strategy profile resolution

Nothing in this module touches HTTP or FastAPI — it is independently testable.
"""

from __future__ import annotations

import asyncio
from datetime import time
from typing import TYPE_CHECKING, Any

from core.clock import now_ist
from core.config import get_settings
from core.logging import get_logger

if TYPE_CHECKING:
    from fastapi import BackgroundTasks
    from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


# ── Start ──────────────────────────────────────────────────────────────────────

async def start_engine(
    *,
    strategy_name: str,
    mode: str,
    params: dict[str, Any] | None,
    instrument: str | None = None,
    execution_mode: str = "tick",
    session: AsyncSession,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """Create and start a new engine run; fire the event loop as a background task."""
    from engine.runner import create_runner, get_engine_state

    runner = await create_runner(strategy_name, mode, params, instrument=instrument)
    await runner.start()

    # Wire live market data for paper/live (not needed for backtest)
    mdr = None
    if mode != "backtest":
        try:
            mdr = await _start_market_data(runner, mode, execution_mode=execution_mode)
        except RuntimeError as exc:
            log.warning("market_data_unavailable", error=str(exc))
            # Paper mode can still run without a live ticker (manual tick injection etc.)

    state = get_engine_state()
    state.market_data = mdr

    background_tasks.add_task(_run_loop, runner, mdr)
    return {"started": True, "run_id": state.run_id, "mode": mode}


async def start_engine_detached(
    *,
    strategy_name: str,
    mode: str,
    params: dict[str, Any] | None,
    instrument: str | None = None,
    execution_mode: str = "tick",
) -> dict[str, Any]:
    """Like start_engine but fired from a background task (no HTTP/BackgroundTasks context).

    Uses asyncio.ensure_future to spin up the run loop instead of FastAPI BackgroundTasks.
    Called by the scheduler service when a scheduled run's date arrives.
    """
    from engine.runner import create_runner, get_engine_state

    runner = await create_runner(strategy_name, mode, params, instrument=instrument)
    await runner.start()

    mdr = None
    if mode != "backtest":
        try:
            mdr = await _start_market_data(runner, mode, execution_mode=execution_mode)
        except RuntimeError as exc:
            log.warning("market_data_unavailable", error=str(exc))

    state = get_engine_state()
    state.market_data = mdr

    asyncio.ensure_future(_run_loop(runner, mdr))
    return {"started": True, "run_id": state.run_id, "mode": mode}


async def _start_market_data(runner: object, mode: str, execution_mode: str = "tick") -> object | None:
    """Resolve instrument token and start the MarketDataRuntime."""
    from engine.market_data import MarketDataRuntime
    from engine.runner import EngineRunner
    from integrations.kite.historical import resolve_token

    if not isinstance(runner, EngineRunner):
        return None

    instrument = runner._strategy.instrument
    timeframe = runner._strategy.timeframe
    try:
        token = await resolve_token(instrument)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"Cannot resolve instrument token for {instrument!r}: {exc}"
        ) from exc

    loop = asyncio.get_event_loop()
    tick_only = execution_mode == "tick"
    mdr = MarketDataRuntime(token, timeframe, tick_only=tick_only)
    await mdr.start(loop)
    return mdr


async def _run_loop(runner: object, mdr: object | None) -> None:
    """Background task: consume bus events and feed the runner (#7 thin route)."""
    from core.events import bus
    from engine.event_types import MarketCandlePayload, MarketTickPayload
    from engine.runner import EngineRunner

    if not isinstance(runner, EngineRunner):
        return

    try:
        async for event in bus.subscribe():
            if event.kind == "market_tick" and isinstance(event.payload, MarketTickPayload):
                if runner._stopping.is_set():
                    break
                await runner.on_tick(event.payload.tick)

            elif event.kind == "market_candle" and isinstance(event.payload, MarketCandlePayload):
                await runner.on_candle(event.payload.candle)

            elif event.kind in ("engine_stopped", "kill_switch"):
                break
    except Exception as exc:  # noqa: BLE001
        log.error("run_loop_error", error=str(exc))
    finally:
        if mdr is not None:
            from engine.market_data import MarketDataRuntime
            if isinstance(mdr, MarketDataRuntime):
                await mdr.stop()


# ── Stop / Kill ────────────────────────────────────────────────────────────────

async def stop_engine(reason: str = "manual") -> dict[str, Any]:
    from engine.runner import get_engine_state
    state = get_engine_state()
    if not state.running or state.runner is None:
        raise ValueError("Engine is not running.")
    await state.runner.stop(reason=reason)
    return {"stopped": True}


async def kill_engine(kill_token: str) -> dict[str, Any]:
    from core.config import get_settings
    from engine.runner import get_engine_state
    cfg = get_settings()
    if kill_token != cfg.kill_token:
        raise PermissionError("Invalid kill token.")
    state = get_engine_state()
    if not state.running or state.runner is None:
        raise ValueError("Engine is not running.")
    await state.runner.kill()
    return {"killed": True}


# ── Preflight (#2) ─────────────────────────────────────────────────────────────

async def preflight_checks(
    *,
    mode: str,
    strategy_name: str,
    session: AsyncSession,
) -> dict[str, Any]:
    """Return a structured readiness report for the given mode + strategy."""
    import services.kite_service as kite_svc
    from engine.strategy.loader import StrategyLoadError, load_strategy

    checks: list[dict[str, Any]] = []
    profile: dict[str, Any] = {}

    # 1. Kite session
    kite_status = await kite_svc.status(session)
    kite_ok = kite_status["connected"]
    checks.append({
        "id": "kite_connected",
        "label": "Kite session active",
        "pass": kite_ok,
        "detail": kite_status.get("user_id") or ("Not connected" if not kite_ok else None),
        "required": mode == "live",
    })

    # 2. Strategy loaded
    strat_ok = False
    try:
        cls = load_strategy(strategy_name)
        profile = cls.profile()
        strat_ok = True
        checks.append({
            "id": "strategy_loaded",
            "label": "Strategy found",
            "pass": True,
            "detail": strategy_name,
            "required": True,
        })
    except StrategyLoadError as exc:
        checks.append({
            "id": "strategy_loaded",
            "label": "Strategy found",
            "pass": False,
            "detail": str(exc),
            "required": True,
        })

    # 3. Instrument (from profile)
    if strat_ok and profile.get("instrument"):
        checks.append({
            "id": "instrument",
            "label": "Instrument",
            "pass": True,
            "detail": profile["instrument"],
            "required": False,
        })

    # 4. Timeframe
    if strat_ok and profile.get("timeframe"):
        checks.append({
            "id": "timeframe",
            "label": "Timeframe",
            "pass": True,
            "detail": profile["timeframe"],
            "required": False,
        })

    # 5. Market hours (9:15–15:30 IST, Mon–Fri)
    ist_now = now_ist()
    weekday_ok = ist_now.weekday() < 5
    t = ist_now.time().replace(tzinfo=None)
    hours_ok = weekday_ok and time(9, 15) <= t <= time(15, 30)
    checks.append({
        "id": "market_hours",
        "label": "Within market hours (9:15–15:30 IST, Mon–Fri)",
        "pass": hours_ok,
        "detail": ist_now.strftime("%H:%M IST, %A"),
        "required": mode == "live",
    })

    # 6. Risk: max daily loss
    cfg = get_settings()
    checks.append({
        "id": "risk_daily_loss",
        "label": "Max daily loss configured",
        "pass": cfg.max_daily_loss > 0,
        "detail": f"₹{cfg.max_daily_loss:,.0f}",
        "required": True,
    })

    # 7. Square-off time
    checks.append({
        "id": "squareoff_time",
        "label": "Forced square-off",
        "pass": True,
        "detail": f"{cfg.force_squareoff_time} IST",
        "required": False,
    })

    # 8. Broker selection
    broker_name = "LiveBroker" if mode == "live" else ("BacktestBroker" if mode == "backtest" else "PaperBroker")
    checks.append({
        "id": "broker",
        "label": "Broker",
        "pass": True,
        "detail": broker_name,
        "required": False,
    })

    # Overall readiness = all required checks pass
    ready = all(c["pass"] for c in checks if c.get("required"))

    return {"checks": checks, "ready": ready, "mode": mode, "profile": profile}


# ── Strategy profile (#8) ──────────────────────────────────────────────────────

def _json_safe(obj: Any) -> Any:
    """Recursively convert non-JSON-serializable values to safe equivalents.

    param_schema values often contain Python type objects (int, float, type(None))
    which Pydantic's dump_json cannot serialize. This converts them to strings.
    """
    from decimal import Decimal
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        safe = [_json_safe(v) for v in obj]
        return safe[0] if isinstance(obj, tuple) and len(safe) == 1 else safe
    if isinstance(obj, type):
        return "null" if obj is type(None) else obj.__name__
    if isinstance(obj, Decimal):
        return float(obj)
    return obj


def strategy_profile(strategy_name: str) -> dict[str, Any]:
    from engine.strategy.loader import load_strategy
    cls = load_strategy(strategy_name)
    raw = {"name": strategy_name, **cls.profile()}
    return _json_safe(raw)
