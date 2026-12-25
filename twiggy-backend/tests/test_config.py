from __future__ import annotations

import pytest

from app.core.config import settings, validate_production_settings


def test_production_requires_matching_https_mcp_host_and_origin(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "mcp_auth_mode", "logto")
    monkeypatch.setattr(settings, "jwt_secret", "production-test-secret-with-more-than-32-chars")
    monkeypatch.setattr(settings, "public_base_url", "https://api.twiggy.example")
    monkeypatch.setattr(settings, "mcp_allowed_hosts_csv", "other.twiggy.example")
    monkeypatch.setattr(settings, "mcp_allowed_origins_csv", "http://app.twiggy.example")

    with pytest.raises(RuntimeError) as exc:
        validate_production_settings()

    assert "MCP_ALLOWED_HOSTS must include the host configured in PUBLIC_BASE_URL" in str(exc.value)
    assert "MCP_ALLOWED_ORIGINS must use HTTPS origins in production" in str(exc.value)
