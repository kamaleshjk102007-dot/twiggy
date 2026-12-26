"""No-query TLS diagnostic using Twiggy's active Psycopg/libpq binary.

The diagnostic sends only a PostgreSQL startup handshake using a dummy role,
does not submit SQL, and never uses the application connection URL or password.
It requires the same binary libpq build as the affected environment and keeps
all native error text in memory solely to map it to fixed labels.
"""
from __future__ import annotations

import errno
import os
import socket
import ssl
import sys
from typing import Callable, Mapping

import psycopg
from psycopg import pq

EXPECTED_LIBPQ_VERSION = 180004
EXPECTED_HOST = "ep-morning-bread-bilsl59e-pooler.c-5.ap-southeast-1.aws.neon.tech"
EXPECTED_PORT = 5432
EXPECTED_DATABASE = "neondb"
_DUMMY_USER = "twiggy_tls_probe"
_SAFE_LABELS = frozenset(
    {
        "TLS_CA_CHAIN_UNTRUSTED",
        "TLS_HOSTNAME_MISMATCH",
        "TLS_CERT_EXPIRED",
        "TLS_CERT_NOT_YET_VALID",
        "TLS_CERT_REVOKED",
        "TLS_OTHER_VERIFICATION_FAILURE",
        "TLS_HANDSHAKE_FAILURE",
        "TLS_VERIFICATION_PASSED",
        "TLS_NOT_ACTIVE",
        "DNS_FAILURE",
        "CONNECTION_TIMEOUT",
        "CONNECTION_REFUSED",
        "NETWORK_UNREACHABLE",
        "CONNECTION_FAILURE",
        "ENVIRONMENT_BLOCKED",
        "RUNTIME_MISMATCH",
        "RUNTIME_LIMITATION",
        "INTERRUPTED",
    }
)
_TLS_ENVIRONMENT_OVERRIDES = frozenset({"SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF"})


def _runtime_matches(pq_module) -> bool:
    implementation = pq_module.__impl__
    if isinstance(implementation, bytes):
        implementation = implementation.decode("ascii", "ignore")
    try:
        version = int(pq_module.version())
    except Exception:
        return False
    return implementation == "binary" and version == EXPECTED_LIBPQ_VERSION


def _environment_is_isolated(environment: Mapping[str, str]) -> bool:
    return not any(
        name.upper().startswith("PG") or name.upper() in _TLS_ENVIRONMENT_OVERRIDES
        for name in environment
    )


def _private_error_text(error: BaseException) -> str:
    """Read libpq text for in-memory matching; never return it to output."""
    chunks = [part for part in error.args if isinstance(part, str)]
    if isinstance(error, psycopg.Error):
        try:
            pgconn = error.pgconn
            getter = getattr(pgconn, "get_error_message", None) if pgconn is not None else None
            if callable(getter):
                native_message = getter()
                if isinstance(native_message, str):
                    chunks.append(native_message)
                elif isinstance(native_message, bytes):
                    chunks.append(native_message.decode("utf-8", "replace"))
        except BaseException:
            pass
    return " ".join(chunks).lower()


def _classify(error: BaseException) -> str:
    text = _private_error_text(error)
    if any(
        marker in text
        for marker in (
            "does not match host name", "hostname mismatch", "host name mismatch",
            "doesn't match host name", "host name does not match",
        )
    ):
        return "TLS_HOSTNAME_MISMATCH"
    if any(marker in text for marker in ("certificate has expired", "certificate expired", "certificate is expired")):
        return "TLS_CERT_EXPIRED"
    if any(marker in text for marker in ("certificate is not yet valid", "certificate not yet valid")):
        return "TLS_CERT_NOT_YET_VALID"
    if "certificate revoked" in text or "certificate has been revoked" in text:
        return "TLS_CERT_REVOKED"
    if any(
        marker in text
        for marker in (
            "unable to get local issuer certificate", "unable to get issuer certificate",
            "self-signed certificate", "self signed certificate", "unable to verify the first certificate",
            "unable to verify leaf signature", "certificate is not trusted", "invalid ca certificate",
            "root certificate",
        )
    ):
        return "TLS_CA_CHAIN_UNTRUSTED"
    if any(marker in text for marker in ("certificate verify failed", "certificate validation failed")):
        return "TLS_OTHER_VERIFICATION_FAILURE"
    if isinstance(error, (ssl.SSLError, ssl.SSLCertVerificationError)) or any(
        marker in text
        for marker in (
            "ssl error", "ssl syscall error", "ssl handshake", "tls error", "tls handshake",
            "unexpected eof while reading", "protocol version",
        )
    ):
        return "TLS_HANDSHAKE_FAILURE"
    if isinstance(error, (socket.gaierror, socket.herror)) or any(
        marker in text
        for marker in (
            "could not translate host name", "temporary failure in name resolution", "name or service not known",
            "getaddrinfo failed", "nodename nor servname provided",
        )
    ):
        return "DNS_FAILURE"
    if isinstance(error, (TimeoutError, socket.timeout)) or any(
        marker in text for marker in ("connection timed out", "timeout expired", "timed out")
    ):
        return "CONNECTION_TIMEOUT"
    if isinstance(error, ConnectionRefusedError) or "connection refused" in text:
        return "CONNECTION_REFUSED"
    if isinstance(error, OSError) and error.errno in {errno.EHOSTUNREACH, errno.ENETUNREACH}:
        return "NETWORK_UNREACHABLE"
    return "CONNECTION_FAILURE"


def diagnose(
    *,
    pq_module=pq,
    connect_fn: Callable[..., object] | None = None,
    environment: Mapping[str, str] | None = None,
) -> str:
    """Attempt TLS and PostgreSQL startup only; issue no SQL and return one label."""
    if not _runtime_matches(pq_module):
        return "RUNTIME_MISMATCH"
    if not _environment_is_isolated(os.environ if environment is None else environment):
        return "ENVIRONMENT_BLOCKED"

    if connect_fn is None:
        connect_fn = psycopg.connect
    try:
        connection = connect_fn(
            host=EXPECTED_HOST,
            port=EXPECTED_PORT,
            dbname=EXPECTED_DATABASE,
            user=_DUMMY_USER,
            password="",
            passfile=os.devnull,
            sslmode="verify-full",
            sslrootcert="system",
            gssencmode="disable",
            connect_timeout=8,
        )
    except BaseException as error:
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            return "INTERRUPTED"
        # A completed TLS handshake under verify-full proves both chain and
        # hostname validation succeeded, even if dummy-role authentication fails.
        try:
            pgconn = error.pgconn if isinstance(error, psycopg.Error) else None
            if pgconn is not None and bool(pgconn.ssl_in_use):
                return "TLS_VERIFICATION_PASSED"
        except BaseException:
            pass
        return _classify(error)

    try:
        try:
            pgconn = connection.pgconn
            return "TLS_VERIFICATION_PASSED" if bool(pgconn.ssl_in_use) else "TLS_NOT_ACTIVE"
        except BaseException:
            return "RUNTIME_LIMITATION"
    finally:
        try:
            connection.close()
        except BaseException:
            pass


def main() -> int:
    try:
        label = diagnose()
    except KeyboardInterrupt:
        label = "INTERRUPTED"
    except BaseException:
        label = "RUNTIME_LIMITATION"
    if label not in _SAFE_LABELS:
        label = "RUNTIME_LIMITATION"
    print(f"TLS_DIAGNOSTIC={label}")
    return 0 if label == "TLS_VERIFICATION_PASSED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
