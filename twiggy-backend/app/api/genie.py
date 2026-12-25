"""Genie chat endpoints: POST /api/genie/chat and POST /api/genie/chat/stream."""
from __future__ import annotations

import asyncio
import json
import logging
import threading

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.agent.genie_agent import iter_turn, run_turn
from app.core.dependencies import CurrentUser, DbSession, authenticate_bearer
from app.core.exceptions import AppError, UnauthorizedError
from app.database.session import session_scope
from app.schemas.order import GenieChatRequest
from app.services import auth_service

logger = logging.getLogger("twiggy.genie")

router = APIRouter(prefix="/api/genie", tags=["genie"])


def _user_id_from_request(request: Request) -> str:
    auth = request.headers.get("authorization") or ""
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if not token:
        raise UnauthorizedError("Sign in to continue.", "UNAUTHORIZED")
    with session_scope() as db:
        user = authenticate_bearer(db, token)
        if user is None:
            raise UnauthorizedError("Session expired. Please sign in again.", "TOKEN_INVALID")
        return user.id


@router.post("/chat")
def chat(payload: GenieChatRequest, user: CurrentUser, db: DbSession):
    return run_turn(db, user, payload.message, payload.conversationId)


@router.post("/chat/stream")
async def chat_stream(payload: GenieChatRequest, request: Request):
    """Server-Sent Events stream compatible with the existing frontend parser.

    Frames are `data: {json}\n\n`. Event types: start, token, tool_start,
    tool_end, recommendations, confirmation, done, error.
    """
    user_id = _user_id_from_request(request)
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def worker() -> None:
        try:
            with session_scope() as db:
                user = auth_service.load_user(db, user_id)
                if user is None or not user.is_active:
                    raise UnauthorizedError("Session expired. Please sign in again.", "TOKEN_INVALID")
                for event in iter_turn(db, user, payload.message, payload.conversationId):
                    loop.call_soon_threadsafe(queue.put_nowait, ("event", event))
            loop.call_soon_threadsafe(queue.put_nowait, ("end", None))
        except AppError as exc:
            loop.call_soon_threadsafe(queue.put_nowait, ("error", exc.message))
        except Exception:  # noqa: BLE001
            logger.exception("Genie stream failed")
            loop.call_soon_threadsafe(
                queue.put_nowait, ("error", "Genie could not respond right now. Please try again.")
            )

    threading.Thread(target=worker, name="genie-stream", daemon=True).start()

    async def event_stream():
        while True:
            kind, data = await queue.get()
            if kind == "event":
                yield f"data: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
                if isinstance(data, dict) and data.get("type") == "done":
                    break
            elif kind == "error":
                yield f"data: {json.dumps({'type': 'error', 'message': data}, ensure_ascii=False)}\n\n"
                break
            else:
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                break

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
