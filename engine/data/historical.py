"""Kite Historical API fetcher + candle cache writer.

Fetches OHLCV bars for an instrument/timeframe/date-range from Kite's Historical
API (a paid Kite Connect add-on). Results are stored in the `candles` table via
CandleRepository.upsert() so they double as the backtest data source.

Usage:
    fetcher = HistoricalFetcher(kite_wrapper, candle_repo, session)
    candles = await fetcher.fetch(
        instrument_token=779521,
        timeframe="5minute",
        from_date=date(2026, 1, 1),
        to_date=date(2026, 1, 31),
    )
    # candles: list[CandleData], also written to DB
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from db.repositories import CandleRepository
from engine.data.types import TIMEFRAME_MINUTES, CandleData
from integrations.kite.client import KiteClientWrapper

log = get_logger(__name__)

# Kite Historical API: max 60 days per OHLC request; we chunk to 60-day windows
_MAX_DAYS_PER_REQUEST = 60
# Be polite — avoid hammering the API when chunking
_INTER_REQUEST_DELAY = 0.4  # seconds


class HistoricalFetcher:
    def __init__(
        self,
        wrapper: KiteClientWrapper,
        session: AsyncSession,
    ) -> None:
        self._wrapper = wrapper
        self._repo = CandleRepository(session)
        self._session = session

    async def fetch(
        self,
        instrument_token: int,
        timeframe: str,
        from_date: date,
        to_date: date,
        *,
        continuous: bool = False,
        oi: bool = False,
    ) -> list[CandleData]:
        """Fetch + persist OHLCV bars. Returns the full list sorted by time."""
        if timeframe not in TIMEFRAME_MINUTES:
            raise ValueError(f"Unknown timeframe {timeframe!r}")

        all_candles: list[CandleData] = []
        chunks = _date_chunks(from_date, to_date, _MAX_DAYS_PER_REQUEST)

        for i, (chunk_from, chunk_to) in enumerate(chunks):
            if i > 0:
                await asyncio.sleep(_INTER_REQUEST_DELAY)
            chunk = await self._fetch_chunk(
                instrument_token, timeframe, chunk_from, chunk_to,
                continuous=continuous, oi=oi,
            )
            all_candles.extend(chunk)

        log.info(
            "historical_fetch_done",
            token=instrument_token,
            timeframe=timeframe,
            from_date=str(from_date),
            to_date=str(to_date),
            bars=len(all_candles),
        )
        return all_candles

    async def _fetch_chunk(
        self,
        instrument_token: int,
        timeframe: str,
        from_date: date,
        to_date: date,
        *,
        continuous: bool,
        oi: bool,
    ) -> list[CandleData]:
        """Fetch one chunk (≤60 days) and upsert into candles table."""
        raw_bars = await asyncio.to_thread(
            self._wrapper.kite.historical_data,
            instrument_token,
            from_date,
            to_date,
            timeframe,
            continuous,
            oi,
        )

        candles: list[CandleData] = []
        for bar in raw_bars:
            ts = bar["date"]
            if isinstance(ts, datetime):
                ts_utc = ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
            else:
                ts_utc = datetime(ts.year, ts.month, ts.day, tzinfo=UTC)

            c = CandleData(
                instrument_token=instrument_token,
                timeframe=timeframe,
                ts=ts_utc,
                open=float(bar["open"]),
                high=float(bar["high"]),
                low=float(bar["low"]),
                close=float(bar["close"]),
                volume=int(bar["volume"]),
                is_complete=True,
            )
            candles.append(c)
            await self._repo.upsert(
                instrument_token=instrument_token,
                timeframe=timeframe,
                ts=ts_utc,
                open=c.open,
                high=c.high,
                low=c.low,
                close=c.close,
                volume=c.volume,
                source="kite_historical",
            )

        await self._session.commit()
        return candles


def _date_chunks(from_date: date, to_date: date, max_days: int) -> list[tuple[date, date]]:
    """Split a date range into chunks of at most max_days days."""
    chunks: list[tuple[date, date]] = []
    current = from_date
    while current <= to_date:
        chunk_end = min(current + timedelta(days=max_days - 1), to_date)
        chunks.append((current, chunk_end))
        current = chunk_end + timedelta(days=1)
    return chunks
