from __future__ import annotations

import logging
import traceback
from copy import deepcopy
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import pytest

from app.agent import providers
from app.agent.conversation import serialize_tool_content, to_provider_messages
from app.core.config import Settings
from app.core.exceptions import AppError


class _FakeClient:
    def __init__(self, **_kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def _response(status_code: int, *, json_body=None, text_body: str = "") -> httpx.Response:
    request = httpx.Request("POST", "https://provider.invalid/test")
    if json_body is not None:
        return httpx.Response(status_code, json=json_body, request=request)
    return httpx.Response(status_code, text=text_body, request=request)


def test_provider_model_defaults_are_independent(monkeypatch):
    monkeypatch.delenv("AI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    configured = Settings(_env_file=None)
    assert configured.gemini_model == "gemini-3.5-flash-lite"
    assert configured.groq_model == "openai/gpt-oss-120b"

    monkeypatch.setattr(providers.settings, "ai_model", "")
    monkeypatch.setattr(providers.settings, "gemini_model", configured.gemini_model)
    monkeypatch.setattr(providers.settings, "groq_model", configured.groq_model)
    assert providers.GeminiProvider(api_key="test-key").model == "gemini-3.5-flash-lite"
    assert providers.GroqProvider(api_key="test-key").model == "openai/gpt-oss-120b"


def test_gemini_uses_new_default_model_and_expected_rest_identifier(monkeypatch):
    monkeypatch.setattr(providers.settings, "ai_model", "")
    monkeypatch.setattr(providers.settings, "gemini_model", providers.DEFAULT_GEMINI_MODEL)
    monkeypatch.setattr(providers.httpx, "Client", _FakeClient)
    captured = {}

    def post(_client, url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return _response(200, json_body={"candidates": []})

    monkeypatch.setattr(providers, "_post_with_retry", post)
    provider = providers.GeminiProvider(api_key="gemini-test-key")
    provider.generate([{"role": "user", "content": "hello"}])

    assert providers.DEFAULT_GEMINI_MODEL == "gemini-3.5-flash-lite"
    assert provider.model == "gemini-3.5-flash-lite"
    assert captured["url"].endswith("/v1beta/models/gemini-3.5-flash-lite:generateContent")
    assert urlsplit(captured["url"]).query == ""
    assert captured["headers"] == {"x-goog-api-key": "gemini-test-key"}
    assert captured.get("params") is None


def test_provider_specific_environment_overrides_are_independent(monkeypatch):
    monkeypatch.setenv("AI_MODEL", "gemini-env-model")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-custom-preview")
    monkeypatch.setenv("GROQ_MODEL", "acme/custom-model-v2")
    configured = Settings(_env_file=None)
    assert configured.ai_model == "gemini-env-model"
    assert configured.gemini_model == "gemini-custom-preview"
    assert configured.groq_model == "acme/custom-model-v2"

    monkeypatch.setattr(providers.settings, "ai_model", configured.ai_model)
    monkeypatch.setattr(providers.settings, "gemini_model", configured.gemini_model)
    monkeypatch.setattr(providers.settings, "groq_model", configured.groq_model)
    assert providers.GeminiProvider(api_key="test-key").model == "gemini-custom-preview"
    assert providers.GroqProvider(api_key="test-key").model == "acme/custom-model-v2"


def test_explicit_gemini_model_override_is_preserved(monkeypatch):
    monkeypatch.setattr(providers.settings, "ai_model", "")
    provider = providers.GeminiProvider(api_key="test-key", model="gemini-explicit-model")
    assert provider.model == "gemini-explicit-model"


@pytest.mark.parametrize(
    "provider_cls, model",
    [
        (providers.GeminiProvider, ""),
        (providers.GeminiProvider, "gemini model"),
        (providers.GeminiProvider, "gemini/model"),
        (providers.GeminiProvider, "gemini?key=secret"),
        (providers.GeminiProvider, "gemini#fragment"),
        (providers.GeminiProvider, "gemini%2fother"),
        (providers.GeminiProvider, "../generateContent"),
        (providers.GroqProvider, ""),
        (providers.GroqProvider, "groq model"),
        (providers.GroqProvider, "owner/model?query=bad"),
        (providers.GroqProvider, "owner/model#fragment"),
        (providers.GroqProvider, "owner/model/extra"),
        (providers.GroqProvider, "../other"),
        (providers.GroqProvider, "owner/model\twith-tab"),
    ],
)
def test_invalid_provider_model_identifiers_are_rejected(provider_cls, model):
    with pytest.raises(AppError) as raised:
        provider_cls(api_key="test-key", model=model)
    assert raised.value.code == "AI_MODEL_INVALID"
    if model:
        assert model not in str(raised.value)


def test_invalid_configured_model_fails_before_provider_request(monkeypatch):
    monkeypatch.setattr(providers.settings, "gemini_model", "gemini?key=bad")
    called = False

    def unexpected_request(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("request should not begin with an invalid model")

    monkeypatch.setattr(providers, "_post_with_retry", unexpected_request)
    with pytest.raises(AppError) as raised:
        providers.GeminiProvider(api_key="test-key")
    assert raised.value.code == "AI_MODEL_INVALID"
    assert called is False


def test_legacy_ai_model_is_ignored_with_value_free_warning(monkeypatch, caplog):
    legacy_value = "legacy-private-model-name"
    monkeypatch.setattr(providers, "_legacy_model_warning_emitted", False)
    monkeypatch.setattr(providers.settings, "ai_model", legacy_value)
    monkeypatch.setattr(providers.settings, "gemini_model", "gemini-provider-model")
    monkeypatch.setattr(providers.settings, "groq_model", "groq-owner/model")
    with caplog.at_level(logging.WARNING, logger="twiggy.providers"):
        gemini = providers.GeminiProvider(api_key="test-key")
        groq = providers.GroqProvider(api_key="test-key")

    assert gemini.model == "gemini-provider-model"
    assert groq.model == "groq-owner/model"
    assert caplog.text.count("AI_MODEL is deprecated and ignored") == 1
    assert legacy_value not in caplog.text


def test_groq_accepts_namespaced_model_override():
    provider = providers.GroqProvider(api_key="test-key", model="meta-llama/llama-4-scout-17b-16e-instruct")
    assert provider.model == "meta-llama/llama-4-scout-17b-16e-instruct"


def test_groq_accepts_fine_tuned_model_identifier_format():
    identifier = "ft:llama-3.1-8b-instant:org_01abc/custom-adapter-123"
    provider = providers.GroqProvider(api_key="test-key", model=identifier)
    assert provider.model == identifier


def test_gemini_transport_exception_is_redacted_from_logs_and_traceback(monkeypatch, caplog):
    secret = "test-gemini-secret-sentinel"
    monkeypatch.setattr(providers.httpx, "Client", _FakeClient)

    def fail(*_args, **_kwargs):
        raise httpx.ConnectError(f"synthetic transport detail {secret}")

    monkeypatch.setattr(providers, "_post_with_retry", fail)
    provider = providers.GeminiProvider(api_key=secret, model="test-model")
    with caplog.at_level(logging.WARNING, logger="twiggy.providers"):
        with pytest.raises(AppError) as raised:
            provider.generate([{"role": "user", "content": "hello"}])

    rendered = "".join(traceback.format_exception(raised.value))
    assert secret not in rendered
    assert secret not in caplog.text
    assert "ConnectError" in caplog.text
    assert raised.value.code == "AI_UNAVAILABLE"
    assert raised.value.__context__ is None
    assert raised.value.__cause__ is None


def test_gemini_http_error_body_is_not_logged(monkeypatch, caplog):
    secret = "test-response-secret-sentinel"
    monkeypatch.setattr(providers.httpx, "Client", _FakeClient)
    monkeypatch.setattr(providers, "_post_with_retry", lambda *_args, **_kwargs: _response(500, text_body=secret))
    provider = providers.GeminiProvider(api_key="test-key", model="test-model")
    with caplog.at_level(logging.WARNING, logger="twiggy.providers"):
        with pytest.raises(AppError) as raised:
            provider.generate([{"role": "user", "content": "hello"}])
    assert secret not in caplog.text
    assert secret not in str(raised.value)
    assert "HTTP 500" in caplog.text


def test_gemini_tool_call_round_trip_preserves_original_model_content(monkeypatch):
    monkeypatch.setattr(providers.settings, "ai_model", "")
    monkeypatch.setattr(providers.settings, "gemini_model", "gemini-3.5-flash-lite")
    monkeypatch.setattr(providers.httpx, "Client", _FakeClient)
    original_model_content = {
        "role": "model",
        "parts": [
            {
                "functionCall": {
                    "name": "search_restaurants",
                    "args": {"query": "biryani"},
                },
                "thoughtSignature": "opaque-test-signature",
            }
        ],
    }
    tool_result = {"ok": True, "result": {"count": 19}}
    captured_bodies = []

    def post(_client, _url, **kwargs):
        captured_bodies.append(kwargs["json_body"])
        if len(captured_bodies) == 1:
            return _response(200, json_body={"candidates": [{"content": original_model_content}]})
        return _response(
            200,
            json_body={"candidates": [{"content": {"role": "model", "parts": [{"text": "Found 19 restaurants."}]}}]},
        )

    monkeypatch.setattr(providers, "_post_with_retry", post)
    provider = providers.GeminiProvider(api_key="test-key")
    first = provider.generate([{"role": "user", "content": "Find biryani"}])

    assert len(first.tool_calls) == 1
    assert first.tool_calls[0].name == "search_restaurants"
    assert first.tool_calls[0].arguments == {"query": "biryani"}
    assert first.provider_content == original_model_content

    stored_tool_calls = [
        {
            "id": first.tool_calls[0].id,
            "name": first.tool_calls[0].name,
            "arguments": first.tool_calls[0].arguments,
            "_gemini_provider_content": first.provider_content,
        }
    ]
    result_content = serialize_tool_content(tool_result)
    stored_tool_results = [
        {
            "tool_call_id": first.tool_calls[0].id,
            "name": "search_restaurants",
            "content": result_content,
        }
    ]
    database_call_record = deepcopy(stored_tool_calls)
    database_result_record = deepcopy(stored_tool_results)
    history = [
        SimpleNamespace(role="user", content="Find biryani", tool_calls=[], tool_results=[]),
        SimpleNamespace(
            role="assistant",
            content="",
            tool_calls=stored_tool_calls,
            tool_results=stored_tool_results,
        ),
        SimpleNamespace(role="assistant", content="The matching dishes are listed above.", tool_calls=[], tool_results=[]),
        SimpleNamespace(role="user", content="Show me the results", tool_calls=[], tool_results=[]),
    ]
    messages = to_provider_messages("system prompt", history)
    second = provider.generate(messages)

    assert second.content == "Found 19 restaurants."
    second_contents = captured_bodies[1]["contents"]
    assert [item["role"] for item in second_contents] == ["user", "model", "user", "model", "user"]
    assert second_contents[1] == original_model_content
    assert second_contents[1]["parts"][0]["thoughtSignature"] == "opaque-test-signature"
    assert second_contents[2] == {
        "role": "user",
        "parts": [
            {
                "functionResponse": {
                    "name": "search_restaurants",
                    "response": tool_result,
                }
            }
        ],
    }
    assert second_contents[2]["parts"][0]["functionResponse"]["name"] == original_model_content["parts"][0]["functionCall"]["name"]
    assert stored_tool_calls == database_call_record
    assert stored_tool_results == database_result_record


def test_gemini_400_logs_only_safe_structured_error_diagnostics(monkeypatch, caplog):
    secret = "synthetic-private-error-detail"
    request_marker = "synthetic-private-user-prompt"
    monkeypatch.setattr(providers.httpx, "Client", _FakeClient)
    monkeypatch.setattr(
        providers,
        "_post_with_retry",
        lambda *_args, **_kwargs: _response(
            400,
            json_body={
                "error": {
                    "code": 400,
                    "status": "INVALID_ARGUMENT",
                    "message": f"Function call is missing required thoughtSignature {secret} {request_marker}",
                }
            },
        ),
    )
    provider = providers.GeminiProvider(api_key="synthetic-gemini-api-key")

    with caplog.at_level(logging.WARNING, logger="twiggy.providers"):
        with pytest.raises(AppError) as raised:
            provider.generate([{"role": "user", "content": request_marker}])

    assert "google_code=400" in caplog.text
    assert "google_status=INVALID_ARGUMENT" in caplog.text
    assert "message_category=MISSING_THOUGHT_SIGNATURE" in caplog.text
    for sensitive in (secret, request_marker, "synthetic-gemini-api-key", "generativelanguage.googleapis.com"):
        assert sensitive not in caplog.text
        assert sensitive not in str(raised.value)
    assert raised.value.code == "AI_PROVIDER_ERROR"


def test_gemini_parallel_function_responses_are_grouped_and_match_call_names():
    original_model_content = {
        "role": "model",
        "parts": [
            {
                "functionCall": {"name": "search_restaurants", "args": {"query": "biryani"}},
                "thoughtSignature": "first-opaque-signature",
            },
            {
                "functionCall": {"name": "get_menu", "args": {"restaurantId": "r1"}},
            },
        ],
    }
    messages = [
        {
            "role": "assistant",
            "provider_content": original_model_content,
            "tool_calls": [
                {"id": "call-one", "name": "search_restaurants", "arguments": {"query": "biryani"}},
                {"id": "call-two", "name": "get_menu", "arguments": {"restaurantId": "r1"}},
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call-one",
            "name": "search_restaurants",
            "content": serialize_tool_content({"ok": True, "result": {"count": 19}}),
        },
        {
            "role": "tool",
            "tool_call_id": "call-two",
            "name": "get_menu",
            "content": serialize_tool_content({"ok": True, "result": {"items": []}}),
        },
    ]

    _, contents = providers.GeminiProvider(api_key="test-key")._convert(messages)

    assert contents[0] == original_model_content
    assert contents[1]["role"] == "user"
    assert [part["functionResponse"]["name"] for part in contents[1]["parts"]] == [
        "search_restaurants",
        "get_menu",
    ]
    assert contents[1]["parts"][0]["functionResponse"]["response"] == {
        "ok": True,
        "result": {"count": 19},
    }


def test_gemini_omits_legacy_unsigned_exchange_but_keeps_latest_user_message():
    messages = [
        {"role": "user", "content": "Earlier request"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "old-call", "name": "search_restaurants", "arguments": {"query": "old"}}
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "old-call",
            "name": "search_restaurants",
            "content": serialize_tool_content({"ok": True, "result": {"count": 1}}),
        },
        {"role": "user", "content": "My latest request must remain"},
    ]

    _, contents = providers.GeminiProvider(api_key="test-key")._convert(messages)

    assert contents == [
        {
            "role": "user",
            "parts": [
                {"text": "Earlier request"},
                {"text": "My latest request must remain"},
            ],
        },
    ]
    assert all("functionCall" not in part and "functionResponse" not in part for content in contents for part in content["parts"])


def test_gemini_omits_raw_legacy_call_content_without_required_signature():
    messages = [
        {"role": "user", "content": "Earlier request"},
        {
            "role": "assistant",
            "provider_content": {
                "role": "model",
                "parts": [{"functionCall": {"name": "search_restaurants", "args": {"query": "old"}}}],
            },
            "tool_calls": [{"name": "search_restaurants", "arguments": {"query": "old"}}],
        },
        {"role": "tool", "name": "search_restaurants", "content": "{}"},
        {"role": "user", "content": "Keep the latest request"},
    ]

    _, contents = providers.GeminiProvider(api_key="test-key")._convert(messages)

    assert contents == [
        {
            "role": "user",
            "parts": [
                {"text": "Earlier request"},
                {"text": "Keep the latest request"},
            ],
        },
    ]


def test_gemini_omits_orphaned_legacy_function_response():
    messages = [
        {"role": "tool", "tool_call_id": "dangling", "name": "search_restaurants", "content": "{}"},
        {"role": "user", "content": "Still keep this message"},
    ]

    _, contents = providers.GeminiProvider(api_key="test-key")._convert(messages)

    assert contents == [{"role": "user", "parts": [{"text": "Still keep this message"}]}]


def test_gemini_mixed_history_keeps_new_signed_multi_call_exchange_only():
    signed_content = {
        "role": "model",
        "parts": [
            {
                "functionCall": {"name": "search_restaurants", "args": {"query": "new"}},
                "thoughtSignature": "signature-one",
            },
            {
                "functionCall": {"name": "get_menu", "args": {"restaurantId": "r2"}},
                "thoughtSignature": "signature-two",
            },
        ],
    }
    messages = [
        {"role": "user", "content": "Before old history"},
        {"role": "assistant", "tool_calls": [{"name": "search_restaurants", "arguments": {"query": "old"}}]},
        {"role": "tool", "name": "search_restaurants", "content": "{}"},
        {"role": "user", "content": "Current user message"},
        {"role": "assistant", "provider_content": signed_content},
        {
            "role": "tool",
            "name": "search_restaurants",
            "content": serialize_tool_content({"result": {"count": 3}}),
        },
        {
            "role": "tool",
            "name": "get_menu",
            "content": serialize_tool_content({"result": {"items": []}}),
        },
    ]

    _, contents = providers.GeminiProvider(api_key="test-key")._convert(messages)

    assert [item["role"] for item in contents] == ["user", "model", "user"]
    assert [part["text"] for part in contents[0]["parts"]] == [
        "Before old history",
        "Current user message",
    ]
    assert contents[1] == signed_content
    assert [part["functionResponse"]["name"] for part in contents[2]["parts"]] == [
        "search_restaurants",
        "get_menu",
    ]


def test_groq_history_ignores_gemini_provider_content():
    original = {
        "role": "model",
        "parts": [
            {
                "functionCall": {"name": "search_restaurants", "args": {"query": "biryani"}},
                "thoughtSignature": "opaque-signature",
            }
        ],
    }
    canonical = [
        {
            "role": "assistant",
            "content": "",
            "provider_content": original,
            "tool_calls": [
                {"id": "call-1", "name": "search_restaurants", "arguments": {"query": "biryani"}}
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call-1",
            "name": "search_restaurants",
            "content": serialize_tool_content({"ok": True, "result": {"count": 19}}),
        },
    ]

    converted = providers.GroqProvider(api_key="test-key")._convert(canonical)

    assert converted[0]["tool_calls"][0]["function"]["name"] == "search_restaurants"
    assert converted[1]["tool_call_id"] == "call-1"
    assert "thoughtSignature" not in str(converted)


def test_groq_and_rules_provider_selection_are_unchanged(monkeypatch):
    monkeypatch.setattr(providers.settings, "ai_model", "")
    monkeypatch.setattr(providers.settings, "groq_api_key", "test-groq-key")
    monkeypatch.setattr(providers.settings, "ai_provider", "groq")
    groq = providers.get_provider()
    assert isinstance(groq, providers.GroqProvider)
    assert groq.model == providers.DEFAULT_GROQ_MODEL

    monkeypatch.setattr(providers.settings, "ai_provider", "rules")
    assert isinstance(providers.get_provider(), providers.RulesProvider)


def test_groq_transport_error_does_not_expose_key(monkeypatch, caplog):
    secret = "test-groq-secret-sentinel"
    monkeypatch.setattr(providers.httpx, "Client", _FakeClient)
    monkeypatch.setattr(providers, "_wait_for_groq_slot", lambda: None)

    def fail(*_args, **_kwargs):
        raise httpx.ConnectError(f"synthetic transport detail {secret}")

    monkeypatch.setattr(providers, "_post_with_retry", fail)
    provider = providers.GroqProvider(api_key=secret, model="test-groq-model")
    with caplog.at_level(logging.WARNING, logger="twiggy.providers"):
        with pytest.raises(AppError) as raised:
            provider.generate([{"role": "user", "content": "hello"}])
    rendered = "".join(traceback.format_exception(raised.value))
    assert secret not in rendered
    assert secret not in caplog.text
    assert raised.value.code == "AI_UNAVAILABLE"
    assert raised.value.__context__ is None
    assert raised.value.__cause__ is None


def test_groq_http_error_body_is_not_logged(monkeypatch, caplog):
    secret = "test-groq-response-secret-sentinel"
    monkeypatch.setattr(providers.httpx, "Client", _FakeClient)
    monkeypatch.setattr(providers, "_wait_for_groq_slot", lambda: None)
    monkeypatch.setattr(providers, "_post_with_retry", lambda *_args, **_kwargs: _response(500, text_body=secret))
    provider = providers.GroqProvider(api_key="test-key", model="test-model")
    with caplog.at_level(logging.WARNING, logger="twiggy.providers"):
        with pytest.raises(AppError) as raised:
            provider.generate([{"role": "user", "content": "hello"}])
    assert secret not in caplog.text
    assert secret not in str(raised.value)
    assert "HTTP 500" in caplog.text
