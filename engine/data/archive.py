"""Batched tick archiver — persists raw ticks to DB without write-amplifying the hot path.

Ticks are pushed into an asyncio.Queue. A background task drains the queue in
batches (every BATCH_SIZE ticks or every FLUSH_INTERVAL_SECS, whichever comes first)
and bulk-inserts to the `ticks` table.

Usage:
    archive = TickArchive(session_factory, batch_size=100, flush_interval=10.0)
    await archive.start()           # launches the background flush task
    archive.push(tick)              # non-blocking, O(1)
    await archive.stop()            # flushes remaining ticks and exits
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime

from core.logging import get_logger
from engine.data.types import TickData

log = get_logger(__name__)

SessionFactory = Callable[[], object]  # async_session() → AsyncSession context manager


class TickArchive:
    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        batch_size: int = 100,
        flush_interval: float = 10.0,
    ) -> None:
        self._factory = session_factory
        self._batch_size = batch_size
        self._flush_interval = flush_interval
        self._queue: asyncio.Queue[TickData] = asyncio.Queue()
        self._task: asyncio.Task | None = None
        self._stopped = False

    def push(self, tick: TickData) -> None:
        """Enqueue a tick (non-blocking, called from the hot tick path)."""
        if not self._stopped:
            self._queue.put_nowait(tick)

    async def start(self) -> None:
        """Launch the background flush task. Call once after engine startup."""
        self._task = asyncio.create_task(self._flush_loop(), name="tick-archive")
        log.info("tick_archive_started", batch=self._batch_size, interval=self._flush_interval)

    async def stop(self) -> None:
        """Drain remaining ticks and cancel the flush task."""
        self._stopped = True
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        # Final flush of whatever remains
        await self._flush(drain=True)
        log.info("tick_archive_stopped")

    # ── Internal ──────────────────────────────────────────────────────────────

    async def _flush_loop(self) -> None:
        while not self._stopped:
            try:
                await asyncio.wait_for(self._wait_for_batch(), timeout=self._flush_interval)
            except TimeoutError:
                pass  # interval elapsed — flush what we have
            await self._flush()

    async def _wait_for_batch(self) -> None:
        """Block until the queue reaches batch_size."""
        while self._queue.qsize() < self._batch_size:
            await asyncio.sleep(0.1)

    async def _flush(self, *, drain: bool = False) -> None:
        batch: list[TickData] = []
        limit = self._queue.qsize() if drain else min(self._queue.qsize(), self._batch_size * 2)
        for _ in range(limit):
            try:
                batch.append(self._queue.get_nowait())
            except asyncio.QueueEmpty:
                break

        if not batch:
            return

        from db.base import async_session
        from db.repositories import TickRepository

        recorded_at = datetime.now(UTC)
        try:
            async with async_session() as session:
                repo = TickRepository(session)
                for tick in batch:
                    await repo.create(
                        instrument_token=tick.instrument_token,
                        ts=tick.ts,
                        ltp=tick.ltp,
                        qty=tick.qty,
                        volume=tick.volume,
                        bid=tick.bid,
                        ask=tick.ask,
                        depth_json=_depth_json(tick.depth),
                        recorded_at=recorded_at,
                    )
                await session.commit()
            log.debug("tick_archive_flush", count=len(batch))
        except Exception as exc:  # noqa: BLE001
            log.error("tick_archive_flush_error", error=str(exc), dropped=len(batch))


def _depth_json(depth: dict | None) -> str | None:
    if depth is None:
        return None
    import json
    try:
        return json.dumps(depth)
    except Exception:  # noqa: BLE001
        return None
