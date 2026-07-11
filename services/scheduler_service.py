"""Scheduled-run service — CRUD and the 60-second background watcher.

The watcher fires pending schedules at or after 09:15 IST on their scheduled_date.
It calls start_engine_detached() which spins up the strategy without an HTTP context.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, time
from typing import Any

from core.clock import IST, now_ist
from core.logging import get_logger
from db.base import async_session
from db.models import ScheduledRun

log = get_logger(__name__)

_MARKET_OPEN = time(9, 15, 0)
_MARKET_CLOSE = time(15, 0, 0)   # stop trying to trigger after 15:00
_CHECK_INTERVAL = 60              # seconds


# ── CRUD ──────────────────────────────────────────────────────────────────────

async def create_schedule(
    *,
    strategy: str,
    instrument: str | None,
    mode: str,
    params: dict[str, Any],
    scheduled_date: str,
    execution_mode: str = "tick",
) -> ScheduledRun:
    async with async_session() as session:
        sr = ScheduledRun(
            strategy=strategy,
            instrument=instrument,
            mode=mode,
            params_json=json.dumps(params),
            scheduled_date=scheduled_date,
            execution_mode=execution_mode,
            status="pending",
            created_at=datetime.now(UTC),
        )
        session.add(sr)
        await session.commit()
        await session.refresh(sr)
        return sr


async def list_schedules() -> list[dict]:
    from sqlalchemy import select
    async with async_session() as session:
        result = await session.execute(
            select(ScheduledRun)
            .order_by(ScheduledRun.scheduled_date.desc(), ScheduledRun.id.desc())
            .limit(50)
        )
        return [_serialize(r) for r in result.scalars().all()]


async def cancel_schedule(schedule_id: int) -> bool:
    async with async_session() as session:
        sr = await session.get(ScheduledRun, schedule_id)
        if sr is None or sr.status == "triggered":
            return False
        sr.status = "cancelled"
        await session.commit()
        return True


def _serialize(sr: ScheduledRun) -> dict:
    return {
        "id": sr.id,
        "strategy": sr.strategy,
        "instrument": sr.instrument,
        "mode": sr.mode,
        "execution_mode": sr.execution_mode,
        "params": json.loads(sr.params_json or "{}"),
        "scheduled_date": sr.scheduled_date,
        "status": sr.status,
        "created_at": sr.created_at.isoformat(),
        "triggered_at": sr.triggered_at.isoformat() if sr.triggered_at else None,
        "run_id": sr.run_id,
        "notes": sr.notes,
    }


# ── Background watcher ─────────────────────────────────────────────────────────

async def _try_trigger() -> None:
    """Check for pending schedules due today and fire them if the engine is idle."""
    from sqlalchemy import and_, select
    from engine.runner import get_engine_state

    ist_now = now_ist()
    today_str = ist_now.strftime("%Y-%m-%d")
    ist_time = ist_now.time()

    # Outside the trigger window — nothing to do
    if ist_time < _MARKET_OPEN or ist_time > _MARKET_CLOSE:
        return

    async with async_session() as session:
        result = await session.execute(
            select(ScheduledRun).where(
                and_(
                    ScheduledRun.status == "pending",
                    ScheduledRun.scheduled_date == today_str,
                )
            )
        )
        due = result.scalars().all()

    for sr in due:
        state = get_engine_state()
        if state.running:
            log.warning(
                "scheduler_skip_engine_busy",
                schedule_id=sr.id,
                strategy=sr.strategy,
            )
            continue

        try:
            from services.engine_service import start_engine_detached
            params = json.loads(sr.params_json or "{}")
            result_data = await start_engine_detached(
                strategy_name=sr.strategy,
                mode=sr.mode,
                params=params or None,
                instrument=sr.instrument or None,
                execution_mode=sr.execution_mode,
            )
            run_id = result_data.get("run_id")

            async with async_session() as upd:
                row = await upd.get(ScheduledRun, sr.id)
                if row:
                    row.status = "triggered"
                    row.triggered_at = datetime.now(UTC)
                    row.run_id = run_id
                    await upd.commit()

            log.info(
                "scheduler_triggered",
                schedule_id=sr.id,
                strategy=sr.strategy,
                run_id=run_id,
            )

        except Exception as exc:
            log.error("scheduler_trigger_error", schedule_id=sr.id, error=str(exc))
            async with async_session() as upd:
                row = await upd.get(ScheduledRun, sr.id)
                if row:
                    row.status = "failed"
                    row.notes = str(exc)
                    await upd.commit()


async def run_scheduler_loop() -> None:
    """Long-running background task started at app startup."""
    log.info("scheduler_loop_started")
    while True:
        try:
            await _try_trigger()
        except Exception as exc:
            log.error("scheduler_loop_unhandled", error=str(exc))
        await asyncio.sleep(_CHECK_INTERVAL)
