"""Typed event payload dataclasses for the internal engine event bus (#4).

Internal events (market_tick, market_candle) carry dataclass payloads so
callers get attribute access and static type checking instead of string-key
dict lookups.  These are NOT JSON-serialisable; ws.py filters them.

Browser-facing events (tick, trade_closed, engine_started, …) keep plain dict
payloads for zero-overhead JSON serialisation.
"""

from __future__ import annotations

from dataclasses import dataclass

from engine.data.types import CandleData, TickData


@dataclass(frozen=True, slots=True)
class MarketTickPayload:
    tick: TickData


@dataclass(frozen=True, slots=True)
class MarketCandlePayload:
    candle: CandleData
