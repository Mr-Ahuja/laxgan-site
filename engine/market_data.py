"""MarketDataRuntime — wires KiteTicker and MultiAggregator for live/paper data (#3).

Responsibility:
  - Resolve Kite credentials from the shared client
  - Subscribe the instrument token to KiteTicker (WebSocket)
  - Register the instrument/timeframe in MultiAggregator
  - Run an aggregator feed loop (market_tick → market_candle events on the bus)
  - Stop cleanly on engine shutdown

The coordinator (EngineService) creates one MarketDataRuntime per live/paper run and
calls start() / stop().  Backtest mode does not use this class.
"""

from __future__ import annotations

import asyncio

from core.logging import get_logger
from engine.data.candles import MultiAggregator

log = get_logger(__name__)


class MarketDataRuntime:
    """Manages live market data for one instrument and timeframe.

    tick_only=True: subscribe to raw ticks only — no candle aggregation.
        Strategy on_tick() fires on every price update; on_candle() never fires.
    tick_only=False (default): also aggregate ticks into candles and emit
        market_candle events. Use for indicator-driven candle-signal strategies.
    """

    def __init__(self, instrument_token: int, timeframe: str, tick_only: bool = False) -> None:
        self._token = instrument_token
        self._timeframe = timeframe
        self._tick_only = tick_only
        self._aggregator: MultiAggregator | None = None
        if not tick_only:
            self._aggregator = MultiAggregator()
            self._aggregator.register(instrument_token, timeframe)
        self._ticker: object | None = None
        self._feed_task: asyncio.Task | None = None  # type: ignore[type-arg]
        self._running = False

    async def start(self, loop: asyncio.AbstractEventLoop) -> None:
        """Connect KiteTicker and (if not tick_only) start the aggregator feed loop."""
        from engine.data.ticker import EngineTicker
        from integrations.kite.client import get_kite

        client = get_kite()
        if not client.connected:
            raise RuntimeError(
                "Kite client is not connected — log in via the dashboard before starting live/paper."
            )

        self._ticker = EngineTicker(
            api_key=client._api_key,  # type: ignore[arg-type]
            access_token=client._access_token,  # type: ignore[arg-type]
            loop=loop,
        )
        self._ticker.subscribe([self._token])  # type: ignore[union-attr]
        self._ticker.start()  # type: ignore[union-attr]
        self._running = True
        if not self._tick_only:
            self._feed_task = asyncio.ensure_future(self._aggregate_loop(), loop=loop)
        log.info(
            "market_data_started",
            token=self._token,
            timeframe=self._timeframe,
            tick_only=self._tick_only,
        )

    async def stop(self) -> None:
        """Disconnect ticker and cancel the aggregator loop."""
        self._running = False
        if self._ticker is not None:
            self._ticker.stop()  # type: ignore[union-attr]
            self._ticker = None
        if self._feed_task is not None and not self._feed_task.done():
            self._feed_task.cancel()
            try:
                await self._feed_task
            except asyncio.CancelledError:
                pass
        log.info("market_data_stopped", token=self._token)

    async def _aggregate_loop(self) -> None:
        """Subscribe to market_tick events, pass through aggregator to emit market_candle."""
        from core.events import bus
        from engine.event_types import MarketTickPayload

        async for event in bus.subscribe():
            if event.kind == "market_tick" and isinstance(event.payload, MarketTickPayload):
                await self._aggregator.feed(event.payload.tick)
            elif event.kind in ("engine_stopped", "kill_switch") or not self._running:
                break
