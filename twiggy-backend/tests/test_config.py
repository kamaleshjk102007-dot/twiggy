from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app.core import config
from app.core.config import settings, validate_production_settings
from scripts import run_production_migrations as runner


PRODUCTION_URL = (
    "postgresql+psycopg://runtime_user:test-only-password@"
    "ep-morning-bread-bilsl59e-pooler.c-5.ap-southeast-1.aws.neon.tech:5432/"
    "neondb?sslmode=verify-full"
)


def _ca_file(path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Twiggy runtime test CA")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    data = cert.public_bytes(serialization.Encoding.PEM)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _ca_environment(path, fingerprint):
    return {"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: fingerprint}


def test_production_requires_matching_https_mcp_host_and_origin(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "mcp_auth_mode", "logto")
    monkeypatch.setattr(settings, "jwt_secret", "production-test-secret-with-more-than-32-chars")
    monkeypatch.setattr(settings, "public_base_url", "https://api.twiggy.example")
    monkeypatch.setattr(settings, "mcp_allowed_hosts_csv", "other.twiggy.example")
    monkeypatch.setattr(settings, "mcp_allowed_origins_csv", "http://app.twiggy.example")
    monkeypatch.setattr(settings, "order_simulator_enabled", False)

    with pytest.raises(RuntimeError) as exc:
        validate_production_settings()

    assert "MCP_ALLOWED_HOSTS must include the host configured in PUBLIC_BASE_URL" in str(exc.value)
    assert "MCP_ALLOWED_ORIGINS must use HTTPS origins in production" in str(exc.value)


def test_production_database_target_accepts_only_approved_neon_url(monkeypatch):
    monkeypatch.setattr(
        runner,
        "validate_libpq_environment",
        lambda _environment: runner._TrustConfig("custom", "pinned", "a" * 64),
    )
    assert config._production_database_configuration_errors(PRODUCTION_URL, {}) == []


@pytest.mark.parametrize(
    "url",
    [
        PRODUCTION_URL.replace("ep-morning-bread-bilsl59e-pooler.c-5.ap-southeast-1.aws.neon.tech", "localhost"),
        PRODUCTION_URL.replace("ep-morning-bread-bilsl59e-pooler.c-5.ap-southeast-1.aws.neon.tech", "127.0.0.1"),
        PRODUCTION_URL.replace("neondb?", "twiggy?"),
        PRODUCTION_URL.replace(":5432/", ":51555/"),
        PRODUCTION_URL.replace("postgresql+psycopg://", "postgresql://"),
        PRODUCTION_URL.replace("sslmode=verify-full", "sslmode=require"),
        PRODUCTION_URL + "&host=localhost",
    ],
)
def test_production_database_target_rejects_unapproved_url_without_echoing_it(monkeypatch, url):
    monkeypatch.setattr(
        runner,
        "validate_libpq_environment",
        lambda _environment: runner._TrustConfig("custom", "pinned", "a" * 64),
    )
    errors = config._production_database_configuration_errors(url, {})
    assert any("DATABASE_URL" in error for error in errors)
    assert all("test-only-password" not in error and url not in error for error in errors)


def test_production_ca_file_and_pin_are_validated(tmp_path):
    path = tmp_path / "ca-bundle.pem"
    fingerprint = _ca_file(path)
    errors = config._production_database_configuration_errors(
        PRODUCTION_URL, _ca_environment(path, fingerprint)
    )
    assert errors == []


def test_production_ca_diagnostic_reports_only_safe_fields_for_valid_bundle(tmp_path):
    path = tmp_path / "private-ca-bundle.pem"
    fingerprint = _ca_file(path)

    diagnostic = config.production_ca_diagnostic(_ca_environment(path, fingerprint))

    assert diagnostic == {
        "file_exists": True,
        "file_readable": True,
        "regular_file": True,
        "sha256_match": True,
        "validation_category": "CA_PIN_MATCHED_PENDING_VALIDATION",
    }
    assert str(path) not in repr(diagnostic)
    assert fingerprint not in repr(diagnostic)


def test_production_ca_diagnostic_resolves_render_secret_file_safely(tmp_path, monkeypatch):
    root = tmp_path / "render-secrets"
    root.mkdir()
    path = root / "mozilla-cacert.pem"
    fingerprint = _ca_file(path)
    monkeypatch.setattr(runner, "_RENDER_SECRETS_ROOT", root)

    diagnostic = config.production_ca_diagnostic(
        _ca_environment("/etc/secrets/mozilla-cacert.pem", fingerprint)
    )

    assert diagnostic == {
        "file_exists": True,
        "file_readable": True,
        "regular_file": True,
        "sha256_match": True,
        "validation_category": "CA_PIN_MATCHED_PENDING_VALIDATION",
    }
    assert str(path) not in repr(diagnostic)


@pytest.mark.parametrize(
    ("file_state", "expected_category", "expected_exists", "expected_readable", "expected_regular", "expected_pin"),
    [
        ("missing", "CA_PATH_INVALID", False, False, False, False),
        ("directory", "CA_PATH_INVALID", True, False, False, False),
        ("pin_mismatch", "CA_PIN_MISMATCH", True, True, True, False),
        ("invalid_pem", "CA_PIN_MATCHED_PENDING_VALIDATION", True, True, True, True),
    ],
)
def test_production_ca_diagnostic_distinguishes_safe_failure_category(
    tmp_path,
    file_state,
    expected_category,
    expected_exists,
    expected_readable,
    expected_regular,
    expected_pin,
):
    path = tmp_path / "sensitive-local-ca-name.pem"
    if file_state == "missing":
        environment = _ca_environment(path, "a" * 64)
    elif file_state == "directory":
        path.mkdir()
        environment = _ca_environment(path, "a" * 64)
    elif file_state == "pin_mismatch":
        _ca_file(path)
        environment = _ca_environment(path, "b" * 64)
    else:
        contents = b""
        path.write_bytes(contents)
        environment = _ca_environment(path, hashlib.sha256(contents).hexdigest())

    diagnostic = config.production_ca_diagnostic(environment)

    assert diagnostic == {
        "file_exists": expected_exists,
        "file_readable": expected_readable,
        "regular_file": expected_regular,
        "sha256_match": expected_pin,
        "validation_category": expected_category,
    }
    assert str(path) not in repr(diagnostic)


def test_production_ca_diagnostic_does_not_repeat_certificate_validation(monkeypatch, tmp_path):
    path = tmp_path / "ca-bundle.pem"
    fingerprint = _ca_file(path)
    monkeypatch.setattr(
        runner,
        "validate_libpq_environment",
        lambda *_args, **_kwargs: pytest.fail("Diagnostic must not re-parse the CA bundle"),
    )

    diagnostic = config.production_ca_diagnostic(_ca_environment(path, fingerprint))

    assert diagnostic["sha256_match"] is True
    assert diagnostic["validation_category"] == "CA_PIN_MATCHED_PENDING_VALIDATION"


def test_production_rejects_missing_ca_file_without_exposing_path(tmp_path):
    missing = tmp_path / "private-ca-bundle.pem"
    errors = config._production_database_configuration_errors(
        PRODUCTION_URL, _ca_environment(missing, "a" * 64)
    )
    assert len(errors) == 1
    assert "PGSSLROOTCERT" in errors[0]
    assert str(missing) not in errors[0]


def test_production_rejects_unreadable_ca_file_without_exposing_path(monkeypatch, tmp_path):
    path = tmp_path / "ca-bundle.pem"
    fingerprint = _ca_file(path)
    original_read_bytes = type(path).read_bytes

    def denied_read(candidate):
        if candidate == path:
            raise PermissionError("private test detail")
        return original_read_bytes(candidate)

    monkeypatch.setattr(type(path), "read_bytes", denied_read)
    errors = config._production_database_configuration_errors(
        PRODUCTION_URL, _ca_environment(path, fingerprint)
    )
    assert len(errors) == 1
    assert str(path) not in errors[0]
    assert "private test detail" not in errors[0]


def test_production_rejects_incorrect_ca_fingerprint_without_exposing_pin(tmp_path):
    path = tmp_path / "ca-bundle.pem"
    _ca_file(path)
    errors = config._production_database_configuration_errors(
        PRODUCTION_URL, _ca_environment(path, "b" * 64)
    )
    assert len(errors) == 1
    assert "b" * 64 not in errors[0]


def test_production_rejects_system_trust_for_runtime_database(tmp_path):
    errors = config._production_database_configuration_errors(PRODUCTION_URL, {})
    assert errors == ["PGSSLROOTCERT must point to a pinned production CA bundle"]


def test_production_requires_simulator_disabled(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "order_simulator_enabled", True)
    monkeypatch.setattr(settings, "database_url", "invalid")

    with pytest.raises(RuntimeError) as error:
        validate_production_settings()

    assert "ORDER_SIMULATOR_ENABLED must be false in production" in str(error.value)


def test_local_configuration_keeps_simulator_enabled_by_default(monkeypatch):
    monkeypatch.delenv("ORDER_SIMULATOR_ENABLED", raising=False)
    assert config.Settings(_env_file=None).order_simulator_enabled is True
