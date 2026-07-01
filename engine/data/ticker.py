"""KiteTicker WebSocket wrapper with asyncio bridging and auto-reconnect.

KiteTicker runs its WebSocket in a background thread (websocket-client). We bridge
each incoming tick batch to the asyncio event loop via run_coroutine_threadsafe so
the rest of the engine stays purely async.

Usage:
    ticker = EngineTicker(api_key, access_token, loop=asyncio.get_event_loop())
    ticker.subscribe([779521])          # instrument tokens
    ticker.start()                      # non-blocking — WS thread starts in bg
    # ticks arrive on bus as Event(kind="market_tick", payload={"tick": TickData(...)})
    ticker.stop()
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from kiteconnect import KiteTicker

from core.events import Event, bus
from core.logging import get_logger
from engine.data.types import TickData
from engine.event_types import MarketTickPayload

if TYPE_CHECKING:
    pass

log = get_logger(__name__)


def _parse_tick(raw: dict) -> TickData:
    """Convert a raw KiteTicker tick dict to our internal TickData."""
    depth = raw.get("depth")
    ts_raw = raw.get("last_trade_time") or raw.get("exchange_timestamp")
    if isinstance(ts_raw, datetime):
        ts = ts_raw.replace(tzinfo=UTC) if ts_raw.tzinfo is None else ts_raw.astimezone(UTC)
    else:
        ts = datetime.now(UTC)

    bid: float | None = None
    ask: float | None = None
    if depth:
        buys = depth.get("buy", [])
        sells = depth.get("sell", [])
        if buys:
            bid = buys[0].get("price")
        if sells:
            ask = sells[0].get("price")

    return TickData(
        instrument_token=raw["instrument_token"],
        ts=ts,
        ltp=raw.get("last_price", 0.0),
        qty=raw.get("last_traded_quantity", 0),
        volume=raw.get("volume_traded", 0),
        bid=bid,
        ask=ask,
        depth=depth,
    )


class EngineTicker:
    """Thin async-friendly wrapper around KiteTicker."""

    MODE_FULL = KiteTicker.MODE_FULL

    def __init__(self, api_key: str, access_token: str, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._kt = KiteTicker(api_key, access_token, reconnect=True, reconnect_max_tries=10)
        self._tokens: list[int] = []
        self._running = False

        self._kt.on_ticks = self._on_ticks
        self._kt.on_connect = self._on_connect
        self._kt.on_close = self._on_close
        self._kt.on_reconnect = self._on_reconnect
        self._kt.on_error = self._on_error
        self._kt.on_noreconnect = self._on_noreconnect

    # ── Public API ────────────────────────────────────────────────────────────

    def subscribe(self, tokens: list[int]) -> None:
        """Add tokens to the subscription list (call before or after start)."""
        self._tokens = list(tokens)

    def start(self) -> None:
        """Connect to Kite WebSocket in a background thread (non-blocking)."""
        self._running = True
        self._kt.connect(threaded=True)

    def stop(self) -> None:
        """Gracefully disconnect."""
        self._running = False
        try:
            self._kt.stop()
        except Exception:  # noqa: BLE001
            pass

    # ── KiteTicker callbacks (called from the WS thread) ─────────────────────

    def _on_connect(self, ws: object, response: object) -> None:
        log.info("ticker_connected")
        if self._tokens:
            self._kt.subscribe(self._tokens)
            self._kt.set_mode(self._kt.MODE_FULL, self._tokens)
            log.info("ticker_subscribed", tokens=self._tokens)

    def _on_ticks(self, ws: object, ticks: list[dict]) -> None:
        for raw in ticks:
            try:
                tick = _parse_tick(raw)
            except Exception as exc:  # noqa: BLE001
                log.warning("tick_parse_error", error=str(exc))
                continue
            asyncio.run_coroutine_threadsafe(
                bus.publish(Event(kind="market_tick", payload=MarketTickPayload(tick=tick))),
                self._loop,
            )

    def _on_close(self, ws: object, code: int, reason: str) -> None:
        log.info("ticker_closed", code=code, reason=reason)
        if self._running:
            # Unexpected close — engine will receive the event and may halt
            asyncio.run_coroutine_threadsafe(
                bus.publish(Event(kind="ticker_disconnected", payload={"code": code, "reason": reason})),
                self._loop,
            )

    def _on_reconnect(self, ws: object, attempt: int, delay: int) -> None:
        log.info("ticker_reconnecting", attempt=attempt, delay=delay)

    def _on_error(self, ws: object, code: int, reason: str) -> None:
        log.error("ticker_error", code=code, reason=reason)

    def _on_noreconnect(self, ws: object) -> None:
        log.error("ticker_noreconnect_exhausted")
        asyncio.run_coroutine_threadsafe(
            bus.publish(Event(kind="ticker_failed", payload={})),
            self._loop,
        )
