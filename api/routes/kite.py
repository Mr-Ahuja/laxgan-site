"""Kite OAuth endpoints: login-url, callback, status, postback stub."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import KiteError
from core.logging import get_logger
from core.schemas import ApiResponse
from core.security import current_user
from db.base import get_session
from integrations.kite.auth import exchange, login_url
from services import kite_service

router = APIRouter(tags=["kite"])
log = get_logger(__name__)


@router.get("/login-url")
async def kite_login_url(
    session: AsyncSession = Depends(get_session),
    user: str = Depends(current_user),
) -> ApiResponse:
    return ApiResponse(data={"url": await login_url(session)})


@router.get("/callback")
async def kite_callback(
    request_token: str,
    status: str = "success",
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    # Zerodha redirects the browser here: ?request_token=...&action=login&status=success
    if status != "success":
        raise KiteError("kite login failed")
    data = await exchange(session, request_token)
    await kite_service.store_session(session, data)
    await session.commit()
    return RedirectResponse(url="/?kite=connected", status_code=302)


@router.get("/status")
async def kite_status(
    session: AsyncSession = Depends(get_session),
    user: str = Depends(current_user),
) -> ApiResponse:
    return ApiResponse(data=await kite_service.status(session))


@router.get("/quotes")
async def kite_quotes(
    instruments: str = "",
    user: str = Depends(current_user),
) -> ApiResponse:
    """Return live quote snapshot for a comma-separated list of instrument keys (e.g. NSE:SBIN,NSE:INFY).

    Uses kite.quote() which always returns today's OHLC + last_price.
    When market is open: last_price is the current LTP.
    When market is closed: last_price is the final closing price.
    Returns {} silently if Kite is not connected or instruments is empty.
    """
    from integrations.kite.client import get_kite

    if not instruments.strip():
        return ApiResponse(data={})

    tokens = [t.strip() for t in instruments.split(",") if t.strip()][:20]
    client = get_kite()
    if not client.connected:
        return ApiResponse(data={})

    try:
        raw = await asyncio.to_thread(client.kite.quote, tokens)
    except Exception as exc:
        log.warning("kite_quote_error", error=str(exc))
        return ApiResponse(data={})

    result: dict = {}
    for key, q in raw.items():
        ohlc = q.get("ohlc", {})
        prev_close = ohlc.get("close") or 0
        ltp = q.get("last_price") or 0
        change = ltp - prev_close
        change_pct = round(change / prev_close * 100, 2) if prev_close else 0
        result[key] = {
            "ltp": ltp,
            "open": ohlc.get("open", 0),
            "high": ohlc.get("high", 0),
            "low": ohlc.get("low", 0),
            "prev_close": prev_close,
            "change": round(change, 2),
            "change_pct": change_pct,
        }

    return ApiResponse(data=result)


@router.post("/postback")
async def kite_postback(request: Request) -> dict:
    # Public endpoint; Kite order updates. Task 07 verifies the checksum + enqueues the update.
    payload = await request.json()
    log.info("kite_postback", payload=payload)
    return {"ok": True}
