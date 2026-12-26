"""LLM providers for the Genie agent.

Canonical message format used everywhere in the agent:
  {"role": "system", "content": str}
  {"role": "user", "content": str}
  {"role": "assistant", "content": str, "tool_calls": [{"id", "name", "arguments"}]}
  {"role": "tool", "tool_call_id": str, "name": str, "content": str}

Providers:
- GeminiProvider: Google Gemini REST API (GEMINI_API_KEY, GEMINI_MODEL).
- GroqProvider: Groq OpenAI-compatible REST API (GROQ_API_KEY, GROQ_MODEL).
- RulesProvider: deterministic offline rules driver (AI_PROVIDER=rules).
  Not a language model. Used for tests, evals and local demos without API keys.

No API keys are hardcoded; keys come from the environment / .env only.
"""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import DEFAULT_GEMINI_MODEL, DEFAULT_GROQ_MODEL, settings
from app.core.exceptions import AppError

logger = logging.getLogger("twiggy.providers")

_GEMINI_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,255}\Z", re.ASCII)
_GROQ_MODEL_RE = re.compile(
    # Groq IDs include simple names, owner/model names, and fine-tuned IDs
    # such as ``ft:base-model:org_id/adapter-name``.
    r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}(?:/[A-Za-z0-9][A-Za-z0-9._:-]{0,255})?\Z",
    re.ASCII,
)
_legacy_model_warning_emitted = False


def _warn_legacy_ai_model() -> None:
    """Explain the deprecated, ignored AI_MODEL setting without logging its value."""
    global _legacy_model_warning_emitted
    if settings.ai_model and not _legacy_model_warning_emitted:
        logger.warning("AI_MODEL is deprecated and ignored; use GEMINI_MODEL or GROQ_MODEL.")
        _legacy_model_warning_emitted = True


def _validated_model(model: str | None, configured: str, pattern: re.Pattern[str]) -> str:
    candidate = configured if model is None else model
    if not isinstance(candidate, str) or not pattern.fullmatch(candidate):
        raise AppError(
            "The configured AI model identifier is invalid.",
            503,
            "AI_MODEL_INVALID",
        )
    return candidate


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    usage: dict[str, int] = field(default_factory=dict)
    # Opaque provider response content needed to replay signed/annotated parts
    # (for example Gemini 3 thoughtSignature) exactly on the next tool round.
    provider_content: dict[str, Any] | None = None


def _header_seconds(resp: httpx.Response, header: str) -> float:
    raw = resp.headers.get(header, "").strip()
    if not raw:
        return 0.0
    try:
        return max(0.0, float(raw.rstrip("s")))
    except ValueError:
        return 0.0


MAX_RETRY_SECONDS = 120.0


def _retry_delay(resp: httpx.Response, attempt: int) -> float:
    """Seconds to wait after HTTP 429/503. Uses provider headers when present,
    otherwise exponential backoff. Capped to avoid unbounded waits."""
    hint = max(
        _header_seconds(resp, "x-ratelimit-reset-tokens"),
        _header_seconds(resp, "retry-after"),
        _header_seconds(resp, "x-ratelimit-reset-requests"),
    )
    # Exponential backoff: 2s, 4s, 8s, 16s, 32s (capped at 60s).
    backoff = min(2.0 * (2 ** attempt), 60.0)
    wait = max(hint, backoff)
    return min(wait, 60.0)


def _post_with_retry(
    client: httpx.Client,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
) -> httpx.Response:
    """POST with retries on temporary failures (429, 503). Permanent failures
    (4xx except 429, and 5xx other than 503) are returned immediately without
    retry. Total retry time is capped at MAX_RETRY_SECONDS."""
    started = time.time()
    resp = client.post(url, headers=headers, params=params, json=json_body)
    attempt = 0
    while resp.status_code in (429, 503) and (time.time() - started) < MAX_RETRY_SECONDS:
        wait = _retry_delay(resp, attempt)
        if time.time() - started + wait > MAX_RETRY_SECONDS:
            break
        logger.warning("AI provider returned HTTP %s; retrying in %.1fs", resp.status_code, wait)
        time.sleep(wait)
        resp = client.post(url, headers=headers, params=params, json=json_body)
        attempt += 1
    return resp


def _args_dict(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    return {}


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = api_key or settings.gemini_api_key
        _warn_legacy_ai_model()
        self.model = _validated_model(model, settings.gemini_model, _GEMINI_MODEL_RE)
        if not self.api_key:
            raise AppError(
                "The AI provider is not configured. Set GEMINI_API_KEY on the backend.",
                503,
                "AI_NOT_CONFIGURED",
            )

    def _convert(self, messages: list[dict]) -> tuple[list[str], list[dict]]:
        system_parts: list[str] = []
        contents: list[dict] = []
        i = 0
        while i < len(messages):
            m = messages[i]
            role = m.get("role")
            if role == "system":
                if m.get("content"):
                    system_parts.append(m["content"])
            elif role == "user":
                contents.append({"role": "user", "parts": [{"text": m.get("content", "")}]})
            elif role == "assistant":
                provider_content = m.get("provider_content")
                provider_call_names, has_provider_calls, signature_is_present = (
                    self._provider_function_call_info(provider_content)
                )
                if has_provider_calls:
                    # A function call and all corresponding responses are one
                    # protocol exchange. Replay it only when the original model
                    # content and its required signature are present and every
                    # response matches by name/order.
                    end = i + 1
                    tool_messages: list[dict] = []
                    while end < len(messages) and messages[end].get("role") == "tool":
                        tool_messages.append(messages[end])
                        end += 1
                    response_names = [tool.get("name") for tool in tool_messages]
                    if signature_is_present and all(provider_call_names) and response_names == provider_call_names:
                        contents.append(provider_content)
                        contents.append(
                            {"role": "user", "parts": self._function_response_parts(tool_messages)}
                        )
                    # Missing/mismatched responses make the entire exchange
                    # incomplete. Skip it without consuming any later user turn.
                    i = end
                    continue

                if m.get("tool_calls"):
                    # Legacy rows contain only reconstructed names/arguments,
                    # not Gemini's opaque signature. Never fabricate one or send
                    # an orphaned response for the incomplete exchange.
                    i += 1
                    while i < len(messages) and messages[i].get("role") == "tool":
                        i += 1
                    continue

                if isinstance(provider_content, dict) and provider_content.get("role") == "model":
                    contents.append(provider_content)
                    i += 1
                    continue
                parts: list[dict] = []
                if m.get("content"):
                    parts.append({"text": m["content"]})
                if not parts:
                    parts.append({"text": ""})
                contents.append({"role": "model", "parts": parts})
            elif role == "tool":
                # Tool rows without a preceding preserved model function call
                # are orphaned (including legacy rows) and cannot be replayed.
                while i < len(messages) and messages[i].get("role") == "tool":
                    i += 1
                continue
            i += 1
        return system_parts, self._merge_adjacent_user_text(contents)

    @staticmethod
    def _merge_adjacent_user_text(contents: list[dict]) -> list[dict]:
        """Keep role ordering valid after an incomplete exchange is omitted."""
        merged: list[dict] = []
        for content in contents:
            parts = content.get("parts") if isinstance(content, dict) else None
            is_user_text = (
                isinstance(content, dict)
                and content.get("role") == "user"
                and isinstance(parts, list)
                and all(isinstance(part, dict) and set(part) == {"text"} for part in parts)
            )
            if (
                is_user_text
                and merged
                and merged[-1].get("role") == "user"
                and all(
                    isinstance(part, dict) and set(part) == {"text"}
                    for part in merged[-1].get("parts", [])
                )
            ):
                merged[-1]["parts"].extend(parts)
            else:
                merged.append(content)
        return merged

    @staticmethod
    def _provider_function_call_info(provider_content: Any) -> tuple[list[str], bool, bool]:
        if (
            not isinstance(provider_content, dict)
            or provider_content.get("role") != "model"
            or not isinstance(provider_content.get("parts"), list)
        ):
            return [], False, False
        names: list[str] = []
        function_parts: list[dict] = []
        for part in provider_content["parts"]:
            if not isinstance(part, dict):
                continue
            if "functionCall" not in part:
                continue
            function_parts.append(part)
            call = part.get("functionCall")
            names.append(call.get("name") if isinstance(call, dict) and isinstance(call.get("name"), str) else "")
        if not function_parts:
            return [], False, False
        # Gemini 3 puts the required signature on the first functionCall part;
        # parallel calls can legitimately leave later functionCall parts bare.
        signature = function_parts[0].get("thoughtSignature")
        if not isinstance(signature, str):
            signature = function_parts[0].get("thought_signature")
        return names, True, isinstance(signature, str) and bool(signature)

    @staticmethod
    def _function_response_parts(tool_messages: list[dict]) -> list[dict]:
        response_parts: list[dict] = []
        for tool_message in tool_messages:
            raw_content = tool_message.get("content", "")
            try:
                parsed = json.loads(raw_content)
            except (TypeError, ValueError):
                parsed = None
            response_obj = parsed if isinstance(parsed, dict) else {"result": raw_content}
            response_parts.append(
                {
                    "functionResponse": {
                        "name": tool_message["name"],
                        "response": response_obj,
                    }
                }
            )
        return response_parts

    @staticmethod
    def _safe_error_details(resp: httpx.Response) -> tuple[int, str, str]:
        """Return allowlisted structured error details, never provider text."""
        try:
            payload = resp.json()
        except (TypeError, ValueError):
            return resp.status_code, "UNKNOWN", "UNSTRUCTURED_ERROR"
        error = payload.get("error") if isinstance(payload, dict) else None
        if not isinstance(error, dict):
            return resp.status_code, "UNKNOWN", "UNSTRUCTURED_ERROR"

        raw_code = error.get("code")
        code = raw_code if type(raw_code) is int and 100 <= raw_code <= 599 else resp.status_code
        known_statuses = {
            "INVALID_ARGUMENT", "PERMISSION_DENIED", "UNAUTHENTICATED", "RESOURCE_EXHAUSTED",
            "NOT_FOUND", "FAILED_PRECONDITION", "INTERNAL", "UNAVAILABLE",
            "DEADLINE_EXCEEDED", "UNKNOWN", "CANCELLED", "ABORTED",
        }
        raw_status = error.get("status")
        status = raw_status if isinstance(raw_status, str) and raw_status in known_statuses else "UNKNOWN"

        raw_message = error.get("message")
        if not isinstance(raw_message, str) or not raw_message:
            category = "UNSTRUCTURED_ERROR"
        else:
            normalized = raw_message.lower().replace("_", " ").replace("-", " ")
            normalized = normalized.replace("thoughtsignature", "thought signature")
            if "thought signature" in normalized:
                category = (
                    "MISSING_THOUGHT_SIGNATURE"
                    if any(word in normalized for word in ("missing", "required", "include", "provide"))
                    else "THOUGHT_SIGNATURE_REJECTED"
                )
            elif "functioncall" in normalized or "functionresponse" in normalized or "function call" in normalized:
                category = "FUNCTION_CALL_HISTORY_INVALID"
            else:
                category = "PROVIDER_REQUEST_REJECTED"
        return code, status, category

    def generate(self, messages: list[dict], tools: list | None = None, context: dict | None = None) -> LLMResponse:
        from app.agent.tool_router import gemini_tool_declarations

        system_parts, contents = self._convert(messages)
        body: dict[str, Any] = {
            "contents": contents,
            "tools": [{"functionDeclarations": gemini_tool_declarations()}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": settings.ai_max_output_tokens,
            },
        }
        if system_parts:
            body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        transport_failed = False
        try:
            with httpx.Client(timeout=settings.ai_timeout_seconds) as client:
                resp = _post_with_retry(
                    client,
                    url,
                    headers={"x-goog-api-key": self.api_key},
                    json_body=body,
                )
        except httpx.HTTPError as exc:
            logger.warning("Gemini request failed: %s", type(exc).__name__)
            transport_failed = True
        if transport_failed:
            raise AppError(
                "The AI service is unavailable right now. Please try again.",
                502,
                "AI_UNAVAILABLE",
            ) from None
        if resp.status_code != 200:
            google_code, google_status, message_category = self._safe_error_details(resp)
            logger.warning(
                "Gemini returned HTTP %s: google_code=%s google_status=%s message_category=%s",
                resp.status_code,
                google_code,
                google_status,
                message_category,
            )
            if resp.status_code == 429:
                raise AppError(
                    "The AI service is rate-limited right now. Please try again in a moment.",
                    502,
                    "AI_RATE_LIMITED",
                )
            raise AppError("The AI service returned an error. Please try again.", 502, "AI_PROVIDER_ERROR")
        data = resp.json()
        usage_meta = data.get("usageMetadata") or {}
        usage = {
            "promptTokens": int(usage_meta.get("promptTokenCount") or 0),
            "completionTokens": int(usage_meta.get("candidatesTokenCount") or 0),
            "totalTokens": int(usage_meta.get("totalTokenCount") or 0),
        }
        candidates = data.get("candidates") or []
        if not candidates:
            return LLMResponse(content="", model=self.model, usage=usage)
        model_content = (candidates[0] or {}).get("content") or {}
        parts = model_content.get("parts") or []
        texts: list[str] = []
        calls: list[ToolCall] = []
        for part in parts:
            if part.get("text"):
                texts.append(part["text"])
            fc = part.get("functionCall")
            if fc:
                calls.append(
                    ToolCall(
                        id=str(fc.get("id") or f"call_{uuid.uuid4().hex[:10]}"),
                        name=str(fc.get("name") or ""),
                        arguments=_args_dict(fc.get("args")),
                    )
                )
        return LLMResponse(
            content="".join(texts).strip(),
            tool_calls=calls,
            model=self.model,
            usage=usage,
            provider_content=model_content if calls and isinstance(model_content, dict) else None,
        )


# Groq enforces tokens-per-minute. One Genie prompt can use most of the window, so
# remember when the window reopens and wait before the next call.
_GROQ_RESUME_AT = 0.0


def _wait_for_groq_slot() -> None:
    wait = _GROQ_RESUME_AT - time.time()
    if wait > 0:
        time.sleep(min(wait, 65.0))


def _note_groq_usage(resp: httpx.Response) -> None:
    global _GROQ_RESUME_AT
    remaining = int(resp.headers.get("x-ratelimit-remaining-tokens") or 0)
    reset = _header_seconds(resp, "x-ratelimit-reset-tokens")
    if reset <= 0:
        return
    # Leave room for the next prompt (system prompt, tool schemas and new tool results).
    if remaining < 6000:
        _GROQ_RESUME_AT = time.time() + reset + 1.0


class GroqProvider:
    name = "groq"

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = api_key or settings.groq_api_key
        _warn_legacy_ai_model()
        self.model = _validated_model(model, settings.groq_model, _GROQ_MODEL_RE)
        if not self.api_key:
            raise AppError(
                "The AI provider is not configured. Set GROQ_API_KEY on the backend.",
                503,
                "AI_NOT_CONFIGURED",
            )

    def _convert(self, messages: list[dict]) -> list[dict]:
        # Groq's per-request limit is small (for example 8000 tokens per minute on
        # gpt-oss-120b). Keep the newest tool results full and trim older or huge ones
        # so the prompt still fits in one request.
        tool_positions = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
        keep_full = set(tool_positions[-2:])
        out: list[dict] = []
        for idx, m in enumerate(messages):
            role = m.get("role")
            if role in ("system", "user"):
                out.append({"role": role, "content": m.get("content", "")})
            elif role == "assistant":
                entry: dict[str, Any] = {"role": "assistant", "content": m.get("content") or None}
                if m.get("tool_calls"):
                    entry["tool_calls"] = [
                        {
                            "id": tc.get("id"),
                            "type": "function",
                            "function": {
                                "name": tc.get("name", ""),
                                "arguments": json.dumps(_args_dict(tc.get("arguments")), ensure_ascii=False),
                            },
                        }
                        for tc in m["tool_calls"]
                    ]
                elif entry["content"] is None:
                    entry["content"] = ""
                out.append(entry)
            elif role == "tool":
                content = m.get("content", "") or ""
                if idx in keep_full:
                    if len(content) > 6000:
                        content = content[:6000] + " …[result shortened]"
                elif len(content) > 400:
                    content = content[:400] + " …[older result shortened]"
                out.append(
                    {
                        "role": "tool",
                        "tool_call_id": m.get("tool_call_id"),
                        "name": m.get("name"),
                        "content": content,
                    }
                )
        return out

    def generate(self, messages: list[dict], tools: list | None = None, context: dict | None = None) -> LLMResponse:
        from app.agent.tool_router import openai_tool_definitions

        body: dict[str, Any] = {
            "model": self.model,
            "messages": self._convert(messages),
            "tools": openai_tool_definitions(),
            "tool_choice": "auto",
            "temperature": 0.2,
            "max_tokens": settings.ai_max_output_tokens,
        }
        url = "https://api.groq.com/openai/v1/chat/completions"
        _wait_for_groq_slot()
        transport_failed = False
        try:
            with httpx.Client(timeout=settings.ai_timeout_seconds) as client:
                resp = _post_with_retry(
                    client, url, headers={"Authorization": f"Bearer {self.api_key}"}, json_body=body
                )
        except httpx.HTTPError as exc:
            logger.warning("Groq request failed: %s", type(exc).__name__)
            transport_failed = True
        if transport_failed:
            raise AppError(
                "The AI service is unavailable right now. Please try again.",
                502,
                "AI_UNAVAILABLE",
            ) from None
        if resp.status_code != 200:
            logger.warning("Groq returned HTTP %s", resp.status_code)
            if resp.status_code == 429:
                raise AppError(
                    "The AI service is rate-limited right now. Please try again in a moment.",
                    502,
                    "AI_RATE_LIMITED",
                )
            if resp.status_code == 413:
                raise AppError(
                    "The request was too large for the AI service. Please shorten it.",
                    502,
                    "AI_REQUEST_TOO_LARGE",
                )
            if 400 <= resp.status_code < 500:
                raise AppError(
                    "The AI service rejected the request. Please try again.",
                    502,
                    "AI_PROVIDER_ERROR",
                )
            raise AppError("The AI service returned an error. Please try again.", 502, "AI_PROVIDER_ERROR")
        _note_groq_usage(resp)
        data = resp.json()
        raw_usage = data.get("usage") or {}
        usage = {
            "promptTokens": int(raw_usage.get("prompt_tokens") or 0),
            "completionTokens": int(raw_usage.get("completion_tokens") or 0),
            "totalTokens": int(raw_usage.get("total_tokens") or 0),
        }
        choices = data.get("choices") or []
        if not choices:
            return LLMResponse(content="", model=self.model, usage=usage)
        message = (choices[0] or {}).get("message") or {}
        calls: list[ToolCall] = []
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function") or {}
            calls.append(
                ToolCall(
                    id=str(tc.get("id") or f"call_{uuid.uuid4().hex[:10]}"),
                    name=str(fn.get("name") or ""),
                    arguments=_args_dict(fn.get("arguments")),
                )
            )
        content = message.get("content") or ""
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        return LLMResponse(content=str(content).strip(), tool_calls=calls, model=self.model, usage=usage)


class RulesProvider:
    """Deterministic rules driver. Not a language model."""

    name = "rules"
    model = "rules-driver"

    def generate(self, messages: list[dict], tools: list | None = None, context: dict | None = None) -> LLMResponse:
        from app.agent import rules_driver

        return rules_driver.decide(messages, context or {})


def get_provider() -> Any:
    name = (settings.ai_provider or "gemini").strip().lower()
    if name == "rules":
        return RulesProvider()
    if name == "groq":
        return GroqProvider()
    if name == "gemini":
        return GeminiProvider()
    raise AppError(
        f"Unsupported AI_PROVIDER '{name}'. Use gemini, groq or rules.",
        503,
        "AI_NOT_CONFIGURED",
    )
