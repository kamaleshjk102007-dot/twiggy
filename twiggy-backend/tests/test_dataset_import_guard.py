from __future__ import annotations

import pytest
from sqlalchemy.dialects import postgresql

from scripts import import_dataset


STAGING_URL = "postgresql+psycopg://postgres:@127.0.0.1:51555/twiggy_staging"
DEVELOPMENT_URL = "postgresql+psycopg://postgres:@127.0.0.1:51555/twiggy"
TEST_URL = "postgresql+psycopg://postgres:@127.0.0.1:51556/twiggy_test"


def _configure_staging_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", STAGING_URL)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", STAGING_URL)
    monkeypatch.setattr(import_dataset.settings, "database_url", STAGING_URL)


def _configure_test_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", TEST_URL)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", TEST_URL)
    monkeypatch.setattr(import_dataset.settings, "database_url", TEST_URL)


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


def test_test_import_accepts_only_matching_local_test_urls(monkeypatch):
    _configure_test_target(monkeypatch)

    import_dataset._validate_test_import_target()


@pytest.mark.parametrize("missing_url_name", ["DATABASE_URL", "ALEMBIC_DATABASE_URL"])
def test_test_import_rejects_missing_process_url(monkeypatch, missing_url_name):
    _configure_test_target(monkeypatch)
    monkeypatch.delenv(missing_url_name)

    with pytest.raises(SystemExit, match="Test-only import requires"):
        import_dataset._validate_test_import_target()


@pytest.mark.parametrize("wrong_url_name", ["DATABASE_URL", "ALEMBIC_DATABASE_URL"])
@pytest.mark.parametrize(
    "wrong_url",
    [
        "postgresql+psycopg://postgres:@192.0.2.10:51556/twiggy_test",
        "postgresql+psycopg://postgres:@127.0.0.1:51557/twiggy_test",
        "postgresql+psycopg://postgres:@127.0.0.1:51556/twiggy_staging",
    ],
)
def test_test_import_rejects_wrong_process_database_target(monkeypatch, wrong_url_name, wrong_url):
    _configure_test_target(monkeypatch)
    monkeypatch.setenv(wrong_url_name, wrong_url)

    with pytest.raises(SystemExit, match="Test-only import requires"):
        import_dataset._validate_test_import_target()


def test_test_import_rejects_settings_cached_for_another_database(monkeypatch):
    _configure_test_target(monkeypatch)
    monkeypatch.setattr(
        import_dataset.settings,
        "database_url",
        "postgresql+psycopg://postgres:@127.0.0.1:51557/twiggy_test",
    )

    with pytest.raises(SystemExit, match="Test-only import requires"):
        import_dataset._validate_test_import_target()


def test_test_import_accepts_normalized_postgres_data_directory():
    import_dataset._validate_test_database_identity(
        (
            "twiggy_test",
            "C:/Users/ASUS/AppData/Local/Twiggy/pgdata-test-51556",
            "127.0.0.1",
            51556,
        ),
        r"C:\Users\ASUS\AppData\Local\Twiggy\pgdata-test-51556",
    )


def test_test_import_requires_local_app_data_for_expected_directory(monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    with pytest.raises(SystemExit, match="requires LOCALAPPDATA"):
        import_dataset._expected_test_data_directory()


@pytest.mark.parametrize(
    "row",
    [
        ("twiggy_staging", r"C:\Users\ASUS\AppData\Local\Twiggy\pgdata-test-51556", "127.0.0.1", 51556),
        ("twiggy_test", r"C:\Users\ASUS\AppData\Local\Twiggy\other-pgdata", "127.0.0.1", 51556),
        ("twiggy_test", r"C:\Users\ASUS\AppData\Local\Twiggy\pgdata-test-51556", "127.0.0.2", 51556),
        ("twiggy_test", r"C:\Users\ASUS\AppData\Local\Twiggy\pgdata-test-51556", "127.0.0.1", 51557),
    ],
)
def test_test_import_rejects_wrong_live_database_identity(row):
    with pytest.raises(SystemExit, match="identity does not match"):
        import_dataset._validate_test_database_identity(
            row,
            r"C:\Users\ASUS\AppData\Local\Twiggy\pgdata-test-51556",
        )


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


def test_test_only_insert_is_do_nothing_on_conflict():
    statement = import_dataset._dataset_insert_statement(
        import_dataset.Restaurant,
        [{"id": "R124", "name": "Test-only sample restaurant"}],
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
