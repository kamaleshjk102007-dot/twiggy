from __future__ import annotations

import asyncio
import hashlib
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app import main
from app.database import runtime_tls
from scripts import run_production_migrations as migration_runner


def _write_ca(path: Path) -> tuple[bytes, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Twiggy runtime snapshot test CA")])
    now = datetime.now(timezone.utc)
    certificate = (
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
    contents = certificate.public_bytes(serialization.Encoding.PEM)
    path.write_bytes(contents)
    return contents, hashlib.sha256(contents).hexdigest()


def _environment(path: Path, fingerprint: str) -> dict[str, str]:
    return {"PGSSLROOTCERT": str(path), migration_runner.CA_FINGERPRINT_ENV: fingerprint}


def _capture_event_listener(monkeypatch):
    captured = {}

    def listen(engine, name, listener):
        captured["engine"] = engine
        captured["name"] = name
        captured["listener"] = listener

    def remove(engine, name, listener):
        captured["removed"] = (engine, name, listener)

    monkeypatch.setattr(runtime_tls.event, "listen", listen)
    monkeypatch.setattr(runtime_tls.event, "remove", remove)
    return captured


def test_runtime_snapshot_is_pinned_and_engine_uses_snapshot_path(monkeypatch, tmp_path):
    source = tmp_path / "original-ca.pem"
    original_bytes, fingerprint = _write_ca(source)
    events = _capture_event_listener(monkeypatch)
    engine = SimpleNamespace(disposed=0, dispose=lambda: setattr(engine, "disposed", engine.disposed + 1))

    runtime = runtime_tls.install_runtime_ca_snapshot(engine, _environment(source, fingerprint))
    snapshot_path = Path(runtime.path)
    assert snapshot_path.read_bytes() == original_bytes
    assert snapshot_path != source

    # Replacing the source after preflight cannot alter the bytes used by libpq.
    source.write_bytes(b"replacement source contents")
    connection_parameters = {}
    events["listener"](None, None, [], connection_parameters)
    assert connection_parameters["sslrootcert"] == str(snapshot_path)
    assert snapshot_path.read_bytes() == original_bytes

    runtime.close()


def test_runtime_snapshot_detects_modified_snapshot_before_new_connection(monkeypatch, tmp_path):
    source = tmp_path / "original-ca.pem"
    _original_bytes, fingerprint = _write_ca(source)
    events = _capture_event_listener(monkeypatch)
    engine = SimpleNamespace(dispose=lambda: None)
    runtime = runtime_tls.install_runtime_ca_snapshot(engine, _environment(source, fingerprint))

    Path(runtime.path).write_bytes(b"modified snapshot")
    with pytest.raises(migration_runner.MigrationPreflightError, match="fingerprint changed"):
        events["listener"](None, None, [], {})

    runtime.close()


def test_runtime_snapshot_cleanup_removes_private_files_and_listener(monkeypatch, tmp_path):
    source = tmp_path / "original-ca.pem"
    _original_bytes, fingerprint = _write_ca(source)
    events = _capture_event_listener(monkeypatch)
    engine = SimpleNamespace(disposed=0, dispose=lambda: setattr(engine, "disposed", engine.disposed + 1))
    runtime = runtime_tls.install_runtime_ca_snapshot(engine, _environment(source, fingerprint))
    snapshot_path = Path(runtime.path)
    snapshot_directory = snapshot_path.parent
    assert snapshot_path.exists()

    runtime.close()
    runtime.close()

    assert not snapshot_directory.exists()
    assert engine.disposed == 1
    assert events["removed"] == (engine, "do_connect", events["listener"])


def test_missing_ca_fails_closed_without_exposing_path(tmp_path):
    missing = tmp_path / "private-ca-file.pem"
    environment = _environment(missing, "a" * 64)
    engine = SimpleNamespace(dispose=lambda: None)

    with pytest.raises(RuntimeError, match="Production CA snapshot setup failed") as error:
        runtime_tls.install_runtime_ca_snapshot(engine, environment)

    assert str(missing) not in str(error.value)


def test_invalid_fingerprint_fails_closed_without_creating_snapshot(tmp_path):
    source = tmp_path / "original-ca.pem"
    _contents, _fingerprint = _write_ca(source)
    environment = _environment(source, "b" * 64)
    engine = SimpleNamespace(dispose=lambda: None)

    with pytest.raises(RuntimeError, match="Production CA snapshot setup failed"):
        runtime_tls.install_runtime_ca_snapshot(engine, environment)


def test_production_startup_fails_when_ca_snapshot_configuration_is_invalid(monkeypatch):
    monkeypatch.setattr(main.settings, "app_env", "production")
    monkeypatch.setattr(main.settings, "order_simulator_enabled", False)
    monkeypatch.setattr(main, "validate_production_settings", lambda: None)
    for name in tuple(name for name in os.environ if name.upper().startswith("PG")):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv(migration_runner.CA_FINGERPRINT_ENV, raising=False)

    async def start_app():
        async with main.lifespan(main.app):
            pytest.fail("Application must not serve when production CA is invalid")

    with pytest.raises(RuntimeError, match="Production CA snapshot setup failed"):
        asyncio.run(start_app())


def test_local_configuration_does_not_install_production_ca_snapshot(monkeypatch):
    monkeypatch.setattr(main.settings, "app_env", "development")
    monkeypatch.setattr(main.settings, "order_simulator_enabled", False)
    monkeypatch.setattr(
        main,
        "install_runtime_ca_snapshot",
        lambda *_args, **_kwargs: pytest.fail("Local development must not create a production CA snapshot"),
    )

    assert main._runtime_ca_snapshot_if_required() is None


def test_production_startup_logs_safe_ca_diagnostics_before_validation(monkeypatch, caplog):
    monkeypatch.setattr(main.settings, "app_env", "production")
    monkeypatch.setattr(main.settings, "order_simulator_enabled", False)
    events = []
    diagnostic = {
        "file_exists": True,
        "file_readable": True,
        "regular_file": True,
        "sha256_match": False,
        "validation_category": "CA_PIN_MISMATCH",
    }
    monkeypatch.setattr(main, "production_ca_diagnostic", lambda: events.append("diagnostic") or diagnostic)
    monkeypatch.setattr(main, "validate_production_settings", lambda: events.append("validation"))
    monkeypatch.setattr(main, "_runtime_ca_snapshot_if_required", lambda: None)
    monkeypatch.setattr(main, "_order_simulator_should_start", lambda: False)
    caplog.set_level("INFO", logger="twiggy.main")

    async def start_app():
        async with main.lifespan(main.app):
            pass

    asyncio.run(start_app())

    assert events == ["diagnostic", "validation"]
    assert (
        "Production CA diagnostics file_exists=True readable=True regular_file=True "
        "sha256_match=False validation_category=CA_PIN_MISMATCH"
    ) in caplog.text
    for phase in ("ca_diagnostic", "production_validation", "runtime_ca_snapshot", "mcp_session_manager"):
        assert f"startup_phase={phase} status=complete duration_ms=" in caplog.text
