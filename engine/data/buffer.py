"""Rolling in-memory buffer for recent candles and ticks.

Strategies read lookback data from here rather than hitting the DB each tick.
The buffer is warm-started from the DB on engine startup (see warm_up()).

Usage:
    buf = RollingBuffer(max_candles=500, max_ticks=1000)
    await buf.warm_up(instrument_token, timeframe, candle_repo)
    buf.push_tick(tick)
    buf.push_candle(candle)
    last_20 = buf.candles[-20:]
"""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime, timedelta

from engine.data.types import CandleData, TickData


class RollingBuffer:
    """Fixed-size FIFO of recent CandleData and TickData for one instrument/timeframe."""

    def __init__(self, *, max_candles: int = 500, max_ticks: int = 1000) -> None:
        self._candles: deque[CandleData] = deque(maxlen=max_candles)
        self._ticks: deque[TickData] = deque(maxlen=max_ticks)

    # ── Write ─────────────────────────────────────────────────────────────────

    def push_candle(self, candle: CandleData) -> None:
        self._candles.append(candle)

    def push_tick(self, tick: TickData) -> None:
        self._ticks.append(tick)

    # ── Read (strategies call these) ──────────────────────────────────────────

    @property
    def candles(self) -> list[CandleData]:
        """All buffered candles, oldest first."""
        return list(self._candles)

    @property
    def ticks(self) -> list[TickData]:
        """All buffered ticks, oldest first."""
        return list(self._ticks)

    def last_n_candles(self, n: int) -> list[CandleData]:
        items = list(self._candles)
        return items[-n:] if len(items) >= n else items

    def last_n_ticks(self, n: int) -> list[TickData]:
        items = list(self._ticks)
        return items[-n:] if len(items) >= n else items

    @property
    def latest_candle(self) -> CandleData | None:
        return self._candles[-1] if self._candles else None

    @property
    def latest_tick(self) -> TickData | None:
        return self._ticks[-1] if self._ticks else None

    def __len__(self) -> int:
        return len(self._candles)

    # ── Warm-up ───────────────────────────────────────────────────────────────

    async def warm_up(
        self,
        instrument_token: int,
        timeframe: str,
        candle_repo: object,  # CandleRepository — avoid circular import
        lookback_days: int = 5,
    ) -> int:
        """Load recent candles from DB to pre-fill the buffer before live ticks arrive.
        Returns the number of candles loaded."""
        from db.repositories import CandleRepository

        repo: CandleRepository = candle_repo  # type: ignore[assignment]
        to_ts = datetime.now(UTC)
        from_ts = to_ts - timedelta(days=lookback_days)
        db_candles = await repo.range(instrument_token, timeframe, from_ts, to_ts)
        for c in db_candles:
            self._candles.append(
                CandleData(
                    instrument_token=c.instrument_token,
                    timeframe=c.timeframe,
                    ts=c.ts,
                    open=c.open,
                    high=c.high,
                    low=c.low,
                    close=c.close,
                    volume=c.volume,
                    is_complete=True,
                )
            )
        return len(db_candles)
