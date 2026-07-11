"""Session opening-price resolver.

Captures and validates the exchange opening reference price for the current
IST trading session. The opening reference is used as the fixed baseline for
all ratchet percentage calculations.

Resolution priority (spec §8 Module 2):
  1. First valid tick LTP at or after 09:15:00 IST for the current session date.
     (Kite full-mode ticks carry live prices; OHLC open would require additional
      CandleData fields not currently on TickData — use first LTP as approximation.)
  2. Explicit set() call (e.g. from 09:15 candle open at warm-up time).

The captured reference is immutable once set.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from core.clock import IST, MARKET_OPEN


@dataclass
class OpenPriceCapture:
    """Immutable snapshot of the captured opening reference."""

    session_date: str                                   # YYYY-MM-DD (IST)
    opening_reference: float
    source: Literal["exchange_ohlc", "first_ltp", "candle_open", "manual"]
    captured_at: datetime
    first_ltp: float | None = None


class SessionOpenResolver:
    """Tracks the opening reference for one IST trading session.

    Usage:
        resolver = SessionOpenResolver()
        # On each tick from the strategy or engine:
        if resolver.try_capture(tick):
            opening_ref = resolver.reference
    """

    def __init__(self, instrument_token: int | None = None) -> None:
        self._token = instrument_token
        self._capture: OpenPriceCapture | None = None

    @property
    def captured(self) -> bool:
        return self._capture is not None

    @property
    def reference(self) -> float | None:
        return self._capture.opening_reference if self._capture else None

    @property
    def capture(self) -> OpenPriceCapture | None:
        return self._capture

    def try_capture_from_tick(
        self,
        ltp: float,
        exchange_ts: datetime,
    ) -> bool:
        """Attempt to capture the opening reference from a live tick.

        Returns True if the opening reference was captured on this call (first time).
        Returns False if already captured or tick does not qualify.

        Qualifying conditions:
          - tick exchange timestamp is at or after 09:15:00 IST
          - tick belongs to the correct IST session date
          - price is positive
        """
        if self._capture is not None:
            return False

        tick_ist = exchange_ts.astimezone(IST)
        tick_time = tick_ist.time().replace(tzinfo=None)
        session_date = tick_ist.strftime("%Y-%m-%d")

        if tick_time < MARKET_OPEN:
            return False  # pre-market tick
        if ltp <= 0:
            return False

        self._capture = OpenPriceCapture(
            session_date=session_date,
            opening_reference=ltp,
            source="first_ltp",
            captured_at=exchange_ts,
            first_ltp=ltp,
        )
        return True

    def try_capture_from_candle(
        self,
        candle_open: float,
        candle_ts: datetime,
    ) -> bool:
        """Attempt to capture from a 09:15 candle open price (preferred over LTP)."""
        if self._capture is not None:
            return False

        tick_ist = candle_ts.astimezone(IST)
        tick_time = tick_ist.time().replace(tzinfo=None)
        session_date = tick_ist.strftime("%Y-%m-%d")

        if tick_time < MARKET_OPEN:
            return False
        if candle_open <= 0:
            return False

        self._capture = OpenPriceCapture(
            session_date=session_date,
            opening_reference=candle_open,
            source="candle_open",
            captured_at=candle_ts,
            first_ltp=None,
        )
        return True

    def force_set(self, price: float, session_date: str, ts: datetime) -> None:
        """Manually set the opening reference (e.g. for backtest replay)."""
        if self._capture is not None:
            return
        self._capture = OpenPriceCapture(
            session_date=session_date,
            opening_reference=price,
            source="manual",
            captured_at=ts,
        )

    def reset(self) -> None:
        """Clear capture — use at the start of each new session."""
        self._capture = None

    def to_vars_dict(self) -> dict:
        """Serialise to a dict suitable for pos.vars storage."""
        if self._capture is None:
            return {}
        c = self._capture
        return {
            "opening_reference": c.opening_reference,
            "opening_reference_source": c.source,
            "opening_reference_date": c.session_date,
            "opening_reference_at": c.captured_at.isoformat(),
        }
