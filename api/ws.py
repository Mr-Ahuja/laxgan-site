"""WebSocket endpoint — authenticated live event stream to the browser.

Authentication: the browser's httpOnly session cookie is sent automatically on the
WS upgrade request (same-origin). The backend reads it directly from the headers,
so the frontend just connects to /api/ws with no extra token setup.

Events published on the bus and forwarded here (kind → payload):
  tick          → {token, ltp, ts, pnl, in_position}
  trade_closed  → {pnl, reason, run_id}
  engine_started / engine_stopped / kill_switch
  order_fill    → {order_ref, state, qty, price}
  position_adopted / alert
"""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from core.events import bus
from core.logging import get_logger
from core.security import decode_token

router = APIRouter()
log = get_logger(__name__)

# Feed events carrying raw dataclasses — consumed by the engine runner, not forwarded
# to browsers (their payloads are not JSON-serializable).
_INTERNAL_KINDS = frozenset({"market_tick", "market_candle"})


@router.websocket("/ws")
async def ws_endpoint(websocket: WebSocket) -> None:
    # Session cookie is sent automatically on WS upgrade for same-origin connections.
    session_token = websocket.cookies.get("session")
    if not session_token or not _valid_token(session_token):
        await websocket.close(code=4001)
        log.warning("ws_auth_rejected")
        return

    await websocket.accept()
    log.info("ws_connected")
    try:
        async for event in bus.subscribe():
            # Internal data-feed events carry raw dataclasses (not JSON-serializable)
            # and are meant only for the engine runner, never the browser.
            if event.kind in _INTERNAL_KINDS:
                continue
            await websocket.send_json({"kind": event.kind, "payload": event.payload})
    except WebSocketDisconnect:
        log.info("ws_disconnect")
    except Exception as exc:  # noqa: BLE001
        log.warning("ws_error", error=str(exc))


def _valid_token(raw: str) -> bool:
    try:
        return bool(decode_token(raw))
    except Exception:  # noqa: BLE001
        return False
