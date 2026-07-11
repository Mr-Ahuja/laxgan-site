"""Internal tick and candle types used throughout the engine data layer.

These are not the DB models — they are lightweight in-memory data carriers that
flow through the pipeline: ticker → aggregator → buffer → strategy hooks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(slots=True)
class TickData:
    """One raw tick from KiteTicker (full mode)."""

    instrument_token: int
    ts: datetime                        # exchange-side timestamp (UTC)
    ltp: float                          # last traded price
    qty: int                            # last traded quantity
    volume: int                         # cumulative day volume
    bid: float | None = None            # best bid (full mode)
    ask: float | None = None            # best ask (full mode)
    depth: dict | None = None           # 5-level depth snapshot (full mode)


@dataclass(slots=True)
class CandleData:
    """One OHLCV bar — either in-progress or complete."""

    instrument_token: int
    timeframe: str                      # e.g. "5minute"
    ts: datetime                        # bar open time (UTC, bar-aligned)
    open: float
    high: float
    low: float
    close: float
    volume: int
    is_complete: bool = False           # True once the bar is finalised


# Timeframe name → duration in minutes (Kite naming convention)
TIMEFRAME_MINUTES: dict[str, int] = {
    "minute": 1,
    "3minute": 3,
    "5minute": 5,
    "10minute": 10,
    "15minute": 15,
    "30minute": 30,
    "60minute": 60,
}
