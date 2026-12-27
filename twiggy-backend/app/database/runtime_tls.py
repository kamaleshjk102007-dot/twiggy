"""Protected production CA snapshot lifecycle for the SQLAlchemy engine."""
from __future__ import annotations

import os
import logging
from collections.abc import Mapping
from typing import Callable, TypeVar

from sqlalchemy import event
from sqlalchemy.engine import Engine

from scripts.run_production_migrations import (
    _CA_CONFIGURATION_CATEGORIES,
    _CaConfigurationError,
    _CaSnapshot,
    _create_ca_snapshot,
    MigrationPreflightError,
    validate_libpq_environment,
)

logger = logging.getLogger("twiggy.runtime_tls")
_STAGES = frozenset(
    {
        "SOURCE_REVALIDATION",
        "SNAPSHOT_READ_PIN",
        "SNAPSHOT_CREATE_WRITE",
        "SNAPSHOT_VERIFY",
        "ENGINE_LISTENER",
        "CLEANUP",
    }
)
_T = TypeVar("_T")


def _safe_error_category(error: BaseException) -> str:
    if isinstance(error, _CaConfigurationError):
        return error.category if error.category in _CA_CONFIGURATION_CATEGORIES else "CA_CONFIGURATION_UNEXPECTED"
    if isinstance(error, MigrationPreflightError):
        return "MIGRATION_PREFLIGHT_ERROR"
    if isinstance(error, PermissionError):
        return "PERMISSION_ERROR"
    if isinstance(error, FileNotFoundError):
        return "FILE_NOT_FOUND"
    if isinstance(error, OSError):
        return "FILESYSTEM_ERROR"
    if isinstance(error, KeyboardInterrupt):
        return "INTERRUPTED"
    if isinstance(error, SystemExit):
        return "SYSTEM_EXIT"
    if isinstance(error, TypeError):
        return "TYPE_ERROR"
    if isinstance(error, ValueError):
        return "VALUE_ERROR"
    if isinstance(error, RuntimeError):
        return "RUNTIME_ERROR"
    return "UNEXPECTED_ERROR"


def _run_stage(stage: str, operation: Callable[[], _T]) -> _T:
    if stage not in _STAGES:
        raise ValueError("Unknown runtime TLS stage")
    logger.info("runtime_ca_snapshot stage=%s status=started", stage)
    try:
        result = operation()
    except BaseException as error:
        logger.warning(
            "runtime_ca_snapshot stage=%s status=failed error_category=%s",
            stage,
            _safe_error_category(error),
        )
        raise
    logger.info("runtime_ca_snapshot stage=%s status=complete", stage)
    return result


class RuntimeCaSnapshot:
    """Keep a pinned private CA snapshot installed for an engine's lifetime."""

    def __init__(self, engine: Engine, snapshot: _CaSnapshot, listener) -> None:
        self._engine = engine
        self._snapshot = snapshot
        self._listener = listener
        self._listener_installed = True
        self._closed = False

    @property
    def path(self) -> str:
        return str(self._snapshot.path)

    def close(self) -> None:
        if self._closed:
            return

        failure = False
        if self._listener_installed:
            try:
                _run_stage("CLEANUP", lambda: event.remove(self._engine, "do_connect", self._listener))
            except Exception:
                failure = True
            finally:
                self._listener_installed = False

        try:
            _run_stage("CLEANUP", self._engine.dispose)
        except Exception:
            failure = True

        try:
            _run_stage("CLEANUP", self._snapshot.cleanup)
        except Exception:
            failure = True

        self._closed = True
        if failure:
            raise RuntimeError("Production CA snapshot cleanup failed") from None


def install_runtime_ca_snapshot(
    engine: Engine,
    environment: Mapping[str, str] | None = None,
) -> RuntimeCaSnapshot:
    """Validate, snapshot, and bind the production CA to new engine connects.

    The private snapshot ACL protects it from other unprivileged local users.
    A fingerprint check runs immediately before every new DBAPI connection.
    As with the migration runner, this does not defend against malicious code
    running with the application process's own filesystem privileges.
    """
    active_environment = os.environ if environment is None else environment
    snapshot: _CaSnapshot | None = None
    listener = None
    listener_installed = False
    try:
        def validate_source():
            source_config = validate_libpq_environment(active_environment)
            if source_config.mode != "custom":
                raise RuntimeError("Custom production CA is required")
            return source_config

        source = _run_stage("SOURCE_REVALIDATION", validate_source)

        protected, snapshot = _run_stage(
            "SNAPSHOT_CREATE_WRITE",
            lambda: _create_ca_snapshot(source, stage_runner=_run_stage),
        )

        def verify_snapshot_setup():
            if snapshot is None or protected.mode != "custom":
                raise RuntimeError("Protected production CA snapshot was not created")
            return snapshot

        snapshot = _run_stage("SNAPSHOT_CREATE_WRITE", verify_snapshot_setup)

        def use_snapshot(_dialect, _connection_record, _arguments, connection_parameters) -> None:
            snapshot.verify()
            connection_parameters["sslrootcert"] = str(snapshot.path)

        listener = use_snapshot
        _run_stage("ENGINE_LISTENER", lambda: event.listen(engine, "do_connect", listener))
        listener_installed = True
        _run_stage("SNAPSHOT_VERIFY", snapshot.verify)
        return _run_stage(
            "SNAPSHOT_VERIFY",
            lambda: RuntimeCaSnapshot(engine, snapshot, listener),
        )
    except BaseException as error:
        if listener_installed and listener is not None:
            try:
                _run_stage("CLEANUP", lambda: event.remove(engine, "do_connect", listener))
            except Exception:
                pass
        if snapshot is not None:
            try:
                _run_stage("CLEANUP", snapshot.cleanup)
            except Exception:
                pass
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        logger.warning(
            "runtime_ca_snapshot stage=SNAPSHOT_CREATE_WRITE status=failed error_category=%s",
            _safe_error_category(error),
        )
        raise RuntimeError("Production CA snapshot setup failed") from None
