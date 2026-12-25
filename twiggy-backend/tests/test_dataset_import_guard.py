from __future__ import annotations

import pytest
from sqlalchemy.dialects import postgresql

from scripts import import_dataset


STAGING_URL = "postgresql+psycopg://postgres:@127.0.0.1:51555/twiggy_staging"
DEVELOPMENT_URL = "postgresql+psycopg://postgres:@127.0.0.1:51555/twiggy"


def _configure_staging_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", STAGING_URL)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", STAGING_URL)
    monkeypatch.setattr(import_dataset.settings, "database_url", STAGING_URL)


def test_staging_import_accepts_only_matching_local_staging_urls(monkeypatch):
    _configure_staging_target(monkeypatch)

    import_dataset._validate_staging_import_target()


@pytest.mark.parametrize("wrong_url_name", ["DATABASE_URL", "ALEMBIC_DATABASE_URL"])
def test_staging_import_rejects_non_staging_process_url(monkeypatch, wrong_url_name):
    _configure_staging_target(monkeypatch)
    monkeypatch.setenv(wrong_url_name, DEVELOPMENT_URL)

    with pytest.raises(SystemExit, match="local twiggy_staging"):
        import_dataset._validate_staging_import_target()


def test_staging_import_rejects_settings_cached_for_another_database(monkeypatch):
    _configure_staging_target(monkeypatch)
    monkeypatch.setattr(import_dataset.settings, "database_url", DEVELOPMENT_URL)

    with pytest.raises(SystemExit, match="local twiggy_staging"):
        import_dataset._validate_staging_import_target()


def test_staging_insert_is_do_nothing_on_conflict():
    statement = import_dataset._dataset_insert_statement(
        import_dataset.Restaurant,
        [{"id": "R123", "name": "Sample restaurant"}],
        update_fields=("name",),
        insert_only=True,
    )
    sql = str(statement.compile(dialect=postgresql.dialect()))

    assert "ON CONFLICT (id) DO NOTHING" in sql
    assert "DO UPDATE" not in sql


def test_regular_import_retains_existing_upsert_behavior():
    statement = import_dataset._dataset_insert_statement(
        import_dataset.Restaurant,
        [{"id": "R123", "name": "Sample restaurant"}],
        update_fields=("name",),
        insert_only=False,
    )
    sql = str(statement.compile(dialect=postgresql.dialect()))

    assert "ON CONFLICT (id) DO UPDATE" in sql
