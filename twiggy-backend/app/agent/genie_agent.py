"""Genie agent orchestration: tool loop, SSE events and persistence.

iter_turn() is a sync generator that yields frontend SSE event dicts and fills
a result dict. The streaming endpoint runs it in a background thread and
forwards events; the non-stream endpoint collects events.

Frontend SSE event names (src/types/index.ts GenieStreamEvent):
  start, token, tool_start, tool_end, recommendations, confirmation, done, error
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Iterator

from sqlalchemy.orm import Session

from app.agent.conversation import (
    add_message,
    get_or_create_conversation,
    load_history,
    serialize_tool_content,
    to_provider_messages,
)
from app.agent.prompts import build_system_prompt
from app.agent.providers import get_provider
from app.agent.rules_driver import explicit_extra_approval, explicit_order_approval
from app.agent.tool_router import AGENT_TOOLS, TOOL_BY_NAME, execute_tool
from app.core.config import settings
from app.core.exceptions import AppError
from app.mcp.tools.common import profile_context

logger = logging.getLogger("twiggy.agent")


def _tool_description(name: str, ok: bool, result: Any, error: dict | None) -> str:
    if not ok:
        return (error or {}).get("message") or "Tool failed."
    if not isinstance(result, dict):
        return "Done."
    if name == "search_restaurants":
        return f"Found {result.get('count', 0)} restaurants."
    if name == "get_menu":
        rest = result.get("restaurant") or {}
        return f"{result.get('count', 0)} safe dishes at {rest.get('name', 'restaurant')}."
    if name == "add_to_cart":
        return result.get("message") or "Added to cart."
    if name == "view_cart":
        return result.get("summary") or "Cart loaded."
    if name == "preview_order":
        return f"Total ₹{result.get('total')} · confirmation ready."
    if name == "place_order":
        order = result.get("order") or {}
        return f"Order #{order.get('orderNumber')} placed."
    if name in ("track_order", "cancel_order"):
        return result.get("summary") or "Order updated."
    if name == "update_cart_item":
        return result.get("message") or "Cart updated."
    return "Done."


def _chunks(text: str, size: int = 24) -> Iterator[str]:
    """Split final text into small token-like chunks for the SSE 'token' event."""
    if not text:
        return
    i = 0
    while i < len(text):
        end = min(len(text), i + size)
        if end < len(text):
            space = text.rfind(" ", i, end + 1)
            if space > i:
                end = space + 1
        yield text[i:end]
        i = end


def iter_turn(
    db: Session,
    user,
    message: str,
    conversation_id: str | None,
    result_out: dict | None = None,
) -> Iterator[dict]:
    """Run one agent turn. Yields frontend SSE events; fills result_out at the end."""
    out = result_out if result_out is not None else {}
    text = (message or "").strip()
    conversation = get_or_create_conversation(db, user.id, conversation_id, text)
    add_message(db, conversation, role="user", content=text)
    db.commit()

    assistant_message_id = str(uuid.uuid4())
    yield {"type": "start", "conversationId": conversation.id, "messageId": assistant_message_id}

    history = load_history(db, conversation)
    messages = to_provider_messages(build_system_prompt(user), history)
    context = {"profile": profile_context(user)}

    tool_executions: list[dict] = []
    recommendations: list[dict] = []
    confirmation: dict | None = None
    final_text = ""

    try:
        provider = get_provider()
        seen_calls: dict[str, dict] = {}
        for _round in range(max(1, settings.ai_max_tool_rounds)):
            response = provider.generate(messages, tools=AGENT_TOOLS, context=context)
            if response.tool_calls:
                stored_calls: list[dict] = []
                call_args: list[dict] = []
                for tc in response.tool_calls:
                    tool_id = tc.id or f"call_{uuid.uuid4().hex[:8]}"
                    arguments = dict(tc.arguments or {})
                    if tc.name == "place_order":
                        # Legacy model callers sometimes send this boolean. It
                        # is ignored; approval is recorded from the current
                        # authenticated user's explicit message below.
                        arguments.pop("extraApproved", None)
                    stored_calls.append({"id": tool_id, "name": tc.name, "arguments": arguments})
                    call_args.append({"id": tool_id, "name": tc.name, "arguments": arguments})

                if response.provider_content and stored_calls:
                    # Keep the original Gemini model Content intact for the
                    # follow-up request and later conversation turns.
                    stored_calls[0]["_gemini_provider_content"] = response.provider_content

                # Assistant tool-call message must come before the tool results in history
                assistant_message = {
                    "role": "assistant",
                    "content": response.content or "",
                    "tool_calls": stored_calls,
                }
                if response.provider_content:
                    assistant_message["provider_content"] = response.provider_content
                messages.append(assistant_message)
                stored_results: list[dict] = []

                for call in call_args:
                    tool_id = call["id"]
                    name = call["name"]
                    arguments = call["arguments"]
                    spec = TOOL_BY_NAME.get(name)
                    label = spec.label if spec else name
                    call_key = name + "|" + json.dumps(arguments, sort_keys=True, default=str)
                    if call_key in seen_calls:
                        # The model repeated an identical call. Return the earlier result
                        # instead of running it again (saves tokens and stops loops).
                        earlier = seen_calls[call_key]
                        payload = (
                            {"ok": True, "result": earlier["result"]}
                            if earlier["ok"]
                            else {"ok": False, "error": earlier["error"]}
                        )
                        content = serialize_tool_content(payload)
                        description = "Used the earlier result for this same request."
                        yield {
                            "type": "tool_end",
                            "id": tool_id,
                            "status": "success" if earlier["ok"] else "error",
                            "description": description,
                            "durationMs": 0,
                        }
                        messages.append(
                            {"role": "tool", "tool_call_id": tool_id, "name": name, "content": content}
                        )
                        continue

                    yield {
                        "type": "tool_start",
                        "id": tool_id,
                        "name": name,
                        "label": label,
                        "description": (spec.description[:120] if spec else name),
                    }

                    started = time.perf_counter()
                    ok = True
                    result: Any = None
                    error: dict | None = None
                    try:
                        if name in {"approve_order", "place_order"}:
                            if not explicit_order_approval(text):
                                raise AppError(
                                    "Review the order preview and explicitly approve it before continuing.",
                                    409,
                                    "ORDER_APPROVAL_REQUIRED",
                                )
                            confirmation_id = arguments.get("confirmationId")
                            pending = None
                            if confirmation_id:
                                from app.services import confirmation_service, order_service

                                pending = confirmation_service.preview_lookup(db, user.id, confirmation_id)
                            if pending is None:
                                raise AppError(
                                    "The order preview is missing or expired. Please review it again.",
                                    409,
                                    "INVALID_CONFIRMATION",
                                )
                            if pending.requires_extra_approval and not explicit_extra_approval(text):
                                raise AppError(
                                    f"This order is above ₹{settings.approval_threshold}. Explicitly approve the higher total before placing it.",
                                    400,
                                    "EXTRA_APPROVAL_REQUIRED",
                                )
                            if name == "approve_order":
                                arguments["approvedTotal"] = pending.total
                                arguments["extraApprovedTotal"] = pending.total if pending.requires_extra_approval else None
                            elif name == "place_order":
                                order_service.approve_order(
                                    db,
                                    user,
                                    confirmation_id=confirmation_id,
                                    approved_total=pending.total,
                                    extra_approved_total=pending.total if pending.requires_extra_approval else None,
                                    address_id=arguments.get("addressId"),
                                    approval_channel="genie",
                                )
                        result = execute_tool(db, user, name, arguments)
                    except AppError as exc:
                        db.rollback()
                        ok = False
                        error = {"code": exc.code, "message": exc.message}
                    except Exception:  # noqa: BLE001
                        logger.exception("Tool %s failed unexpectedly", name)
                        db.rollback()
                        ok = False
                        error = {"code": "TOOL_ERROR", "message": "The action could not be completed."}
                    duration_ms = int((time.perf_counter() - started) * 1000)

                    status = "success" if ok else "error"
                    description = _tool_description(name, ok, result, error)
                    yield {
                        "type": "tool_end",
                        "id": tool_id,
                        "status": status,
                        "description": description,
                        "durationMs": duration_ms,
                    }
                    tool_executions.append(
                        {
                            "id": tool_id,
                            "name": name,
                            "label": label,
                            "description": description,
                            "status": status,
                            "durationMs": duration_ms,
                        }
                    )

                    seen_calls[call_key] = {"ok": ok, "result": result, "error": error}
                    payload = {"ok": True, "result": result} if ok else {"ok": False, "error": error}
                    content = serialize_tool_content(payload)
                    stored_results.append({"tool_call_id": tool_id, "name": name, "content": content})
                    messages.append({"role": "tool", "tool_call_id": tool_id, "name": name, "content": content})

                    if ok and isinstance(result, dict):
                        if name == "get_menu":
                            recs = result.get("recommendations") or []
                            if recs:
                                recommendations = recs
                        if name in ("preview_order", "place_order") and result.get("confirmation"):
                            confirmation = result["confirmation"]

                add_message(
                    db,
                    conversation,
                    role="assistant",
                    content=response.content or "",
                    tool_calls=stored_calls,
                    tool_results=stored_results,
                )
                db.commit()
                continue

            final_text = (response.content or "").strip()
            break
        else:
            final_text = (
                "I'm sorry, I couldn't finish that request in the allowed steps. "
                "Please try again with a simpler request."
            )

        if not final_text:
            final_text = "I'm sorry, I couldn't produce a reply. Please try again."

        add_message(db, conversation, role="assistant", content=final_text, message_id=assistant_message_id)
        db.commit()

        for chunk in _chunks(final_text):
            yield {"type": "token", "text": chunk}
        if recommendations:
            yield {"type": "recommendations", "items": recommendations}
        if confirmation:
            yield {"type": "confirmation", "confirmation": confirmation}
        yield {"type": "done", "conversationId": conversation.id}

        out.update(
            {
                "conversationId": conversation.id,
                "messageId": assistant_message_id,
                "content": final_text,
                "toolExecutions": tool_executions,
                "recommendations": recommendations,
                "confirmation": confirmation,
            }
        )
    except AppError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Agent turn failed")
        raise AppError("Genie could not respond right now. Please try again.", 500, "AGENT_ERROR")


def run_turn(db: Session, user, message: str, conversation_id: str | None) -> dict:
    """Non-streaming variant: consumes all events and returns the final result."""
    out: dict = {}
    for _event in iter_turn(db, user, message, conversation_id, out):
        pass
    return out
