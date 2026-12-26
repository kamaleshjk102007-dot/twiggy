"""Conversation persistence and message history helpers."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.conversation import ConversationMessage, ConversationSession
from app.models.user import new_uuid

MAX_HISTORY_MESSAGES = 24


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_or_create_conversation(db: Session, user_id: str, conversation_id: str | None, first_message: str):
    session_row = None
    if conversation_id:
        session_row = db.execute(
            select(ConversationSession).where(
                ConversationSession.id == conversation_id,
                ConversationSession.user_id == user_id,
            )
        ).scalar_one_or_none()
        if session_row is None:
            # Unknown or someone else's conversation: never reveal or reuse it
            raise AppError("Conversation not found.", 404, "CONVERSATION_NOT_FOUND")
    if session_row is None:
        session_row = ConversationSession(
            id=new_uuid(),
            user_id=user_id,
            title=(first_message or "New conversation").strip()[:60] or "New conversation",
        )
        db.add(session_row)
        db.flush()
    return session_row


def add_message(
    db: Session,
    session_row: ConversationSession,
    *,
    role: str,
    content: str = "",
    tool_calls: list | None = None,
    tool_results: list | None = None,
    tool_call_id: str | None = None,
    tool_name: str | None = None,
    message_id: str | None = None,
) -> ConversationMessage:
    seq = db.execute(
        select(ConversationMessage.sequence)
        .where(ConversationMessage.session_id == session_row.id)
        .order_by(ConversationMessage.sequence.desc())
        .limit(1)
    ).scalar_one_or_none()
    msg = ConversationMessage(
        id=message_id or new_uuid(),
        session_id=session_row.id,
        role=role,
        content=content or "",
        tool_calls=tool_calls or [],
        tool_results=tool_results or [],
        tool_call_id=tool_call_id,
        tool_name=tool_name,
        sequence=(seq or 0) + 1,
        created_at=_now(),
    )
    db.add(msg)
    session_row.updated_at = _now()
    db.flush()
    return msg


def load_history(db: Session, session_row: ConversationSession) -> list[ConversationMessage]:
    rows = list(
        db.execute(
            select(ConversationMessage)
            .where(ConversationMessage.session_id == session_row.id)
            .order_by(ConversationMessage.sequence)
        )
        .scalars()
        .all()
    )
    return rows[-MAX_HISTORY_MESSAGES:]


def to_provider_messages(system_prompt: str, history: list[ConversationMessage]) -> list[dict]:
    """Convert stored rows into the canonical provider message format."""
    messages: list[dict] = [{"role": "system", "content": system_prompt}]
    for row in history:
        if row.role == "user":
            messages.append({"role": "user", "content": row.content})
        elif row.role == "assistant":
            entry: dict = {"role": "assistant", "content": row.content or ""}
            if row.tool_calls:
                # Gemini's opaque provider Content must survive history replay,
                # but it is metadata rather than part of the canonical tool call.
                provider_content = None
                canonical_calls = []
                for tool_call in row.tool_calls:
                    if not isinstance(tool_call, dict):
                        continue
                    if provider_content is None:
                        candidate = tool_call.get("_gemini_provider_content")
                        if (
                            isinstance(candidate, dict)
                            and candidate.get("role") == "model"
                            and isinstance(candidate.get("parts"), list)
                        ):
                            provider_content = candidate
                    canonical_calls.append(
                        {key: value for key, value in tool_call.items() if key != "_gemini_provider_content"}
                    )
                entry["tool_calls"] = canonical_calls
                if provider_content is not None:
                    entry["provider_content"] = provider_content
            messages.append(entry)
            # Persisted tool results are replayed after the assistant tool call
            if row.tool_results:
                for tr in row.tool_results:
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tr.get("tool_call_id"),
                            "name": tr.get("name"),
                            "content": tr.get("content", ""),
                        }
                    )
    return messages


def serialize_tool_content(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str)
