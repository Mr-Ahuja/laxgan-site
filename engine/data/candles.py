"""Tick-to-OHLCV candle aggregator.

Consumes TickData objects and builds live OHLCV bars aligned to IST market bars
(e.g. 9:15, 9:20, 9:25 … for 5-minute). When a tick crosses a bar boundary the
completed CandleData is published onto the event bus, then a new bar opens.

Usage:
    agg = CandleAggregator(instrument_token=779521, timeframe="5minute")
    # call on every tick:
    completed = agg.on_tick(tick)
    # completed is a CandleData with is_complete=True, or None if bar is still open
"""

from __future__ import annotations

from datetime import datetime, timedelta

from core.events import Event, bus
from core.logging import get_logger
from engine.data.types import TIMEFRAME_MINUTES, CandleData, TickData
from engine.event_types import MarketCandlePayload

log = get_logger(__name__)


def _bar_open_time(ts: datetime, bar_minutes: int) -> datetime:
    """Truncate ts to the start of its enclosing bar (IST-aligned)."""
    # Work in UTC; IST offset is +5:30, so minute alignment needs no special treatment
    # as long as we're consistent — bar boundaries fall at the same UTC minutes every day
    # (9:15 IST = 3:45 UTC; 9:20 IST = 3:50 UTC, etc.)
    ts_floor = ts.replace(second=0, microsecond=0)
    minutes_past = ts_floor.minute % bar_minutes
    return ts_floor - timedelta(minutes=minutes_past)


class CandleAggregator:
    """Aggregates ticks for one instrument / one timeframe."""

    def __init__(self, instrument_token: int, timeframe: str) -> None:
        if timeframe not in TIMEFRAME_MINUTES:
            raise ValueError(f"Unknown timeframe {timeframe!r}. Valid: {list(TIMEFRAME_MINUTES)}")
        self.instrument_token = instrument_token
        self.timeframe = timeframe
        self._bar_minutes = TIMEFRAME_MINUTES[timeframe]
        self._current: CandleData | None = None  # bar in progress

    def on_tick(self, tick: TickData) -> CandleData | None:
        """Process one tick. Returns a completed CandleData if a bar just closed, else None."""
        if tick.instrument_token != self.instrument_token:
            return None

        bar_ts = _bar_open_time(tick.ts, self._bar_minutes)
        ltp = tick.ltp

        if self._current is None:
            # First tick ever — open first bar
            self._current = self._new_bar(bar_ts, ltp, tick.volume)
            return None

        if bar_ts == self._current.ts:
            # Same bar — update in place
            self._current.high = max(self._current.high, ltp)
            self._current.low = min(self._current.low, ltp)
            self._current.close = ltp
            self._current.volume = tick.volume  # Kite volume is cumulative day total
            return None

        # New bar — finalise current, start fresh
        completed = self._current
        completed.is_complete = True
        self._current = self._new_bar(bar_ts, ltp, tick.volume)
        return completed

    def current_bar(self) -> CandleData | None:
        """The live bar currently forming (not yet complete)."""
        return self._current

    def _new_bar(self, ts: datetime, ltp: float, volume: int) -> CandleData:
        return CandleData(
            instrument_token=self.instrument_token,
            timeframe=self.timeframe,
            ts=ts,
            open=ltp,
            high=ltp,
            low=ltp,
            close=ltp,
            volume=volume,
        )


class MultiAggregator:
    """Manages CandleAggregators for multiple instruments and/or timeframes.

    Publishes a 'market_candle' event onto the bus whenever a bar completes.
    The strategy engine calls feed(tick) on each incoming tick.
    """

    def __init__(self) -> None:
        self._aggs: dict[tuple[int, str], CandleAggregator] = {}

    def register(self, instrument_token: int, timeframe: str) -> None:
        key = (instrument_token, timeframe)
        if key not in self._aggs:
            self._aggs[key] = CandleAggregator(instrument_token, timeframe)

    async def feed(self, tick: TickData) -> None:
        """Push a tick through all registered aggregators; publish completed bars."""
        for (token, _tf), agg in self._aggs.items():
            if token != tick.instrument_token:
                continue
            completed = agg.on_tick(tick)
            if completed is not None:
                await bus.publish(Event(kind="market_candle", payload=MarketCandlePayload(candle=completed)))
