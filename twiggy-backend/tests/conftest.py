"""Pytest configuration.

Environment variables are set BEFORE any app module is imported so the test
suite uses the dedicated twiggy_test database and the deterministic rules
provider (no external API calls in tests).
"""
from __future__ import annotations

import os

from sqlalchemy.engine import make_url


TEST_DATABASE_URL = "postgresql+psycopg://postgres:@127.0.0.1:51556/twiggy_test"
_test_database = make_url(TEST_DATABASE_URL)
if (
    _test_database.drivername != "postgresql+psycopg"
    or _test_database.host != "127.0.0.1"
    or _test_database.port != 51556
    or _test_database.database != "twiggy_test"
    or _test_database.username != "postgres"
    or _test_database.password != ""
    or _test_database.query
):
    raise RuntimeError(
        "Tests may only use the isolated PostgreSQL target "
        "127.0.0.1:51556/twiggy_test"
    )

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["MCP_AUTH_MODE"] = "local"
os.environ["AI_PROVIDER"] = "rules"
os.environ["ORDER_SIMULATOR_ENABLED"] = "false"
os.environ["AUTH_RATE_LIMIT_PER_MINUTE"] = "1000"
os.environ["EVAL_TOKEN_SECRET"] = ""
os.environ["JWT_SECRET"] = "pytest-only-secret-not-used-in-production-0123456789"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def client():
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from app.core.rate_limit import limiter

    limiter.reset()
    yield
    limiter.reset()
