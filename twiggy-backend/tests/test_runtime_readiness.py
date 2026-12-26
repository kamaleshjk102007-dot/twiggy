from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import main


def test_health_remains_a_database_independent_liveness_endpoint():
    assert main.health()["status"] == "ok"


def test_database_readiness_executes_only_select_one(monkeypatch):
    statements = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, statement):
            statements.append(str(statement))
            return SimpleNamespace(scalar_one=lambda: 1)

    monkeypatch.setattr(main, "engine", SimpleNamespace(connect=lambda: Connection()))

    response = main.database_readiness()

    assert response == {"status": "ready"}
    assert statements == ["SELECT 1"]


def test_database_readiness_returns_safe_unavailable_response(monkeypatch):
    def fail_connection():
        raise RuntimeError("private connection detail")

    monkeypatch.setattr(main, "engine", SimpleNamespace(connect=fail_connection))
    response = main.database_readiness()

    assert response.status_code == 503
    assert response.body == b'{"status":"unavailable"}'
    assert b"private connection detail" not in response.body


def test_order_simulator_cannot_start_when_production_enabled(monkeypatch):
    monkeypatch.setattr(main.settings, "app_env", "production")
    monkeypatch.setattr(main.settings, "order_simulator_enabled", True)

    with pytest.raises(RuntimeError, match="ORDER_SIMULATOR_ENABLED must be false"):
        main._order_simulator_should_start()


def test_local_order_simulator_behavior_is_preserved(monkeypatch):
    monkeypatch.setattr(main.settings, "app_env", "development")
    monkeypatch.setattr(main.settings, "order_simulator_enabled", True)

    assert main._order_simulator_should_start() is True
