"""Instruments dump — maps trading symbols to Kite instrument tokens.

Kite Ticker requires integer instrument_tokens, not symbol strings. This module
fetches the full NSE/BSE instruments list from Kite once per day and keeps it in
memory for the lifetime of the process.

Usage:
    store = InstrumentStore(get_kite().kite)
    await store.load()
    token = store.token_for("NSE:SBIN")   # → 779521
    symbol = store.symbol_for(779521)      # → "NSE:SBIN"
"""

from __future__ import annotations

import asyncio
from datetime import date

from core.logging import get_logger
from integrations.kite.client import KiteClientWrapper

log = get_logger(__name__)

# Exchanges we care about in v1
_EXCHANGES = {"NSE", "BSE"}
_EQUITY_TYPES = {"EQ"}


class InstrumentStore:
    def __init__(self, wrapper: KiteClientWrapper) -> None:
        self._wrapper = wrapper
        self._token_map: dict[str, int] = {}    # "NSE:SBIN" → 779521
        self._symbol_map: dict[int, str] = {}   # 779521 → "NSE:SBIN"
        self._loaded_date: date | None = None

    async def load(self, *, force: bool = False) -> None:
        """Fetch instruments from Kite (runs in a thread — the SDK call is blocking)."""
        today = date.today()
        if not force and self._loaded_date == today and self._token_map:
            log.info("instruments_cache_hit", date=str(today))
            return

        log.info("instruments_fetch_start")
        instruments = await asyncio.to_thread(self._fetch_all)
        self._token_map.clear()
        self._symbol_map.clear()
        for inst in instruments:
            exchange = inst.get("exchange", "")
            inst_type = inst.get("instrument_type", "")
            if exchange not in _EXCHANGES or inst_type not in _EQUITY_TYPES:
                continue
            symbol = f"{exchange}:{inst['tradingsymbol']}"
            token: int = inst["instrument_token"]
            self._token_map[symbol] = token
            self._symbol_map[token] = symbol

        self._loaded_date = today
        log.info("instruments_fetch_done", count=len(self._token_map), date=str(today))

    def _fetch_all(self) -> list[dict]:
        """Blocking call — runs inside asyncio.to_thread."""
        results: list[dict] = []
        for exchange in _EXCHANGES:
            try:
                results.extend(self._wrapper.kite.instruments(exchange))
            except Exception as exc:  # noqa: BLE001
                log.warning("instruments_fetch_error", exchange=exchange, error=str(exc))
        return results

    def token_for(self, symbol: str) -> int:
        """Resolve "NSE:SBIN" → 779521. Raises KeyError if unknown."""
        try:
            return self._token_map[symbol]
        except KeyError:
            raise KeyError(f"Unknown symbol {symbol!r} — run load() first") from None

    def symbol_for(self, token: int) -> str | None:
        """Resolve 779521 → "NSE:SBIN". Returns None if not found."""
        return self._symbol_map.get(token)

    @property
    def loaded(self) -> bool:
        return bool(self._token_map)


# Process-wide singleton — populated by the engine at startup
_store: InstrumentStore | None = None


def get_instrument_store() -> InstrumentStore:
    if _store is None:
        raise RuntimeError("InstrumentStore not initialised — call init_instrument_store() first")
    return _store


def init_instrument_store(wrapper: KiteClientWrapper) -> InstrumentStore:
    global _store
    _store = InstrumentStore(wrapper)
    return _store
