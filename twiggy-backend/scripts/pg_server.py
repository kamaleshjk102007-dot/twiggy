"""Start and verify the existing local PostgreSQL cluster on port 51555.

The initialized cluster lives in .pgdata. This helper never runs initdb and
never creates, drops, or migrates a database. The helper stays attached to
PostgreSQL, verifies a real read-only database connection, and requests a
fast clean shutdown when interrupted.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PGDATA = ROOT / ".pgdata"
PORT = 51555

try:
    import pgserver
except ImportError:
    print("pgserver is not installed. Install it with: pip install pgserver")
    sys.exit(1)

BIN = Path(pgserver.__file__).resolve().parent / "pginstall" / "bin"
PG_CTL = BIN / ("pg_ctl.exe" if sys.platform == "win32" else "pg_ctl")
POSTGRES = BIN / ("postgres.exe" if sys.platform == "win32" else "postgres")


def _pg_ctl(*args: str, timeout: float = 15) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(PG_CTL), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _port_is_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=1):
            return True
    except OSError:
        return False


def _database_status(timeout: float = 2) -> tuple[bool, str]:
    try:
        import psycopg

        with psycopg.connect(
            host="127.0.0.1",
            port=PORT,
            user="postgres",
            dbname="postgres",
            connect_timeout=int(timeout),
            options="-c default_transaction_read_only=on",
        ) as connection:
            row = connection.execute(
                "SELECT current_database(), inet_server_port()"
            ).fetchone()
            # The connection is explicitly opened to 127.0.0.1:PORT; checking
            # current_database plus PostgreSQL's listening port avoids relying
            # on platform-specific inet_server_addr text formatting.
            if row == ("postgres", PORT):
                return True, "PASS"
            return False, "CONNECTED_TO_UNEXPECTED_DATABASE_OR_PORT"
    except Exception as exc:  # never include connection strings or credentials
        return False, type(exc).__name__


def _pid_process_exists(pid: int) -> bool:
    if sys.platform == "win32":
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        output = result.stdout.lower()
        return result.returncode == 0 and "no tasks are running" not in output and str(pid) in output
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _remove_confirmed_stale_pid() -> bool:
    pid_file = PGDATA / "postmaster.pid"
    if not pid_file.exists():
        return True
    try:
        pid = int(pid_file.read_text(encoding="ascii").splitlines()[0].strip())
    except (OSError, ValueError, IndexError):
        print("POSTGRES=ERROR_INVALID_PID_FILE; left unchanged")
        return False
    if _pid_process_exists(pid):
        print("POSTGRES=ERROR_PID_OWNER_EXISTS; left unchanged")
        return False
    try:
        pid_file.unlink()
    except OSError:
        print("POSTGRES=ERROR_STALE_PID_CLEANUP_FAILED")
        return False
    return True


def _wait_for_database(process: subprocess.Popen, timeout: float = 90) -> tuple[bool, str]:
    deadline = time.monotonic() + timeout
    last_reason = "CONNECTION_NOT_READY"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False, "POSTGRES_PROCESS_EXITED"
        ready, reason = _database_status()
        if ready:
            return True, "PASS"
        last_reason = reason
        time.sleep(0.5)
    return False, last_reason


def _safe_stop_started_cluster(process: subprocess.Popen) -> None:
    stopped = _pg_ctl("stop", "-D", str(PGDATA), "-m", "fast", "-w", timeout=30)
    if stopped.returncode != 0 and process.poll() is None:
        print("POSTGRES=ERROR_SAFE_SHUTDOWN_FAILED; no forced process termination was attempted", flush=True)


def main() -> int:
    if not PGDATA.is_dir() or not (PGDATA / "PG_VERSION").is_file():
        print("POSTGRES=ERROR_INITIALIZED_CLUSTER_NOT_FOUND; no cluster was created")
        return 1

    status = _pg_ctl("status", "-D", str(PGDATA))
    if status.returncode == 0:
        ready, reason = _database_status()
        if ready:
            print(f"POSTGRES=READY host=127.0.0.1 port={PORT} database=postgres")
            return 0
        print(f"POSTGRES=ERROR_RUNNING_BUT_DATABASE_CONNECTION_FAILED reason={reason}")
        return 1

    # Never start a second server over an occupied port, even if that server
    # belongs to another data directory or pg_ctl cannot inspect it.
    if _port_is_open():
        print(f"POSTGRES=ERROR_PORT_IN_USE port={PORT}; existing listener was not changed")
        return 1
    if not _remove_confirmed_stale_pid():
        return 1

    process: subprocess.Popen | None = None
    try:
        process = subprocess.Popen(
            [str(POSTGRES), "-D", str(PGDATA), "-h", "127.0.0.1", "-p", str(PORT)],
            cwd=ROOT,
        )
    except OSError:
        print("POSTGRES=ERROR_PROCESS_START_FAILED")
        return 1

    try:
        ready, reason = _wait_for_database(process)
        if not ready:
            print(f"POSTGRES=ERROR_START_DID_NOT_PASS_DATABASE_CONNECTION_CHECK reason={reason}")
            _safe_stop_started_cluster(process)
            return 1

        print(f"POSTGRES=READY host=127.0.0.1 port={PORT} database=postgres", flush=True)
        while process.poll() is None:
            time.sleep(1)
            ready, reason = _database_status()
            if not ready:
                print(f"POSTGRES=ERROR_RUNTIME_DATABASE_CONNECTION_LOST reason={reason}", flush=True)
                _safe_stop_started_cluster(process)
                return 1
        print(f"POSTGRES=ERROR_SERVER_EXITED code={process.returncode}")
        return 1
    except KeyboardInterrupt:
        _safe_stop_started_cluster(process)
        print("POSTGRES=STOPPED_CLEANLY")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
