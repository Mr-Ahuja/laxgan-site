"""engine.data — market data pipeline (Task 03).

Modules:
  types        — TickData, CandleData dataclasses; TIMEFRAME_MINUTES
  instruments  — InstrumentStore (symbol ↔ token mapping, daily dump)
  ticker       — EngineTicker (KiteTicker WS → asyncio event bus bridge)
  candles      — CandleAggregator / MultiAggregator (tick → OHLCV)
  buffer       — RollingBuffer (in-memory lookback window for strategies)
  archive      — TickArchive (batched tick persistence to DB)
  historical   — HistoricalFetcher (Kite Historical API → candles table)
"""
