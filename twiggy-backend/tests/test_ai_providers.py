from __future__ import annotations

import logging
import traceback
from urllib.parse import urlsplit

import httpx
import pytest

from app.agent import providers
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
