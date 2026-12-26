"""Protected production CA snapshot lifecycle for the SQLAlchemy engine."""
from __future__ import annotations

import os
from collections.abc import Mapping

from sqlalchemy import event
from sqlalchemy.engine import Engine

from scripts.run_production_migrations import (
    _CaSnapshot,
    _create_ca_snapshot,
    validate_libpq_environment,
)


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
                event.remove(self._engine, "do_connect", self._listener)
            except Exception:
                failure = True
            finally:
                self._listener_installed = False

        try:
            self._engine.dispose()
        except Exception:
            failure = True

        try:
            self._snapshot.cleanup()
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
        source = validate_libpq_environment(active_environment)
        if source.mode != "custom":
            raise RuntimeError("Custom production CA is required")

        protected, snapshot = _create_ca_snapshot(source)
        if snapshot is None or protected.mode != "custom":
            raise RuntimeError("Protected production CA snapshot was not created")

        def use_snapshot(_dialect, _connection_record, _arguments, connection_parameters) -> None:
            snapshot.verify()
            connection_parameters["sslrootcert"] = str(snapshot.path)

        listener = use_snapshot
        event.listen(engine, "do_connect", listener)
        listener_installed = True
        snapshot.verify()
        return RuntimeCaSnapshot(engine, snapshot, listener)
    except BaseException as error:
        if listener_installed and listener is not None:
            try:
                event.remove(engine, "do_connect", listener)
            except Exception:
                pass
        if snapshot is not None:
            try:
                snapshot.cleanup()
            except Exception:
                pass
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        raise RuntimeError("Production CA snapshot setup failed") from None
