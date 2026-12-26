from __future__ import annotations

import socket
import ssl
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg

from scripts import diagnose_neon_tls as diagnostic


def _pq_runtime(*, implementation: str = "binary", version: int = 180004):
    return SimpleNamespace(__impl__=implementation, version=lambda: version)


def _clean_environment():
    return {"PATH": "safe-path"}


def _connect_error(message: str, *, ssl_in_use: bool = False):
    pgconn = SimpleNamespace(
        get_error_message=lambda: message,
        ssl_in_use=ssl_in_use,
    )

    class NativeOperationalError(psycopg.OperationalError):
        def __init__(self):
            super().__init__("private marker must never be printed")

        @property
        def pgconn(self):
            return pgconn

    return NativeOperationalError()


def test_runtime_mismatch_fails_before_connecting():
    connect = Mock()
    result = diagnostic.diagnose(
        pq_module=_pq_runtime(version=180003),
        connect_fn=connect,
        environment=_clean_environment(),
    )
    assert result == "RUNTIME_MISMATCH"
    connect.assert_not_called()


def test_ambient_postgres_or_tls_overrides_fail_closed():
    for name in ("PGHOST", "PGSSLROOTCERT", "SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF"):
        connect = Mock()
        result = diagnostic.diagnose(
            pq_module=_pq_runtime(),
            connect_fn=connect,
            environment={name: "private-value"},
        )
        assert result == "ENVIRONMENT_BLOCKED"
        connect.assert_not_called()


def test_probe_uses_exact_runtime_and_tls_verified_parameters_and_closes():
    connection = SimpleNamespace(
        pgconn=SimpleNamespace(ssl_in_use=True),
        close=Mock(),
    )
    connect = Mock(return_value=connection)
    result = diagnostic.diagnose(
        pq_module=_pq_runtime(), connect_fn=connect, environment=_clean_environment()
    )
    assert result == "TLS_VERIFICATION_PASSED"
    kwargs = connect.call_args.kwargs
    assert kwargs == {
        "host": diagnostic.EXPECTED_HOST,
        "port": 5432,
        "dbname": "neondb",
        "user": "twiggy_tls_probe",
        "password": "",
        "passfile": diagnostic.os.devnull,
        "sslmode": "verify-full",
        "sslrootcert": "system",
        "gssencmode": "disable",
        "connect_timeout": 8,
    }
    connection.close.assert_called_once_with()


def test_tls_inactive_connection_is_not_reported_as_verified():
    connection = SimpleNamespace(
        pgconn=SimpleNamespace(ssl_in_use=False), close=Mock()
    )
    result = diagnostic.diagnose(
        pq_module=_pq_runtime(),
        connect_fn=Mock(return_value=connection),
        environment=_clean_environment(),
    )
    assert result == "TLS_NOT_ACTIVE"
    connection.close.assert_called_once_with()


def test_certificate_failure_signatures_map_to_fixed_categories():
    cases = {
        "unable to get local issuer certificate": "TLS_CA_CHAIN_UNTRUSTED",
        "self-signed certificate in certificate chain": "TLS_CA_CHAIN_UNTRUSTED",
        "hostname mismatch; certificate does not match host name": "TLS_HOSTNAME_MISMATCH",
        "certificate has expired": "TLS_CERT_EXPIRED",
        "certificate is not yet valid": "TLS_CERT_NOT_YET_VALID",
        "certificate has been revoked": "TLS_CERT_REVOKED",
        "certificate verify failed: opaque native reason": "TLS_OTHER_VERIFICATION_FAILURE",
        "SSL handshake failure": "TLS_HANDSHAKE_FAILURE",
    }
    for native_message, expected in cases.items():
        assert diagnostic._classify(_connect_error(native_message)) == expected


def test_dns_timeout_and_network_errors_are_separated():
    assert diagnostic._classify(socket.gaierror("private dns detail")) == "DNS_FAILURE"
    assert diagnostic._classify(TimeoutError("private timeout detail")) == "CONNECTION_TIMEOUT"
    assert diagnostic._classify(ConnectionRefusedError("private refusal detail")) == "CONNECTION_REFUSED"


def test_completed_verified_tls_is_reported_even_if_authentication_fails():
    result = diagnostic.diagnose(
        pq_module=_pq_runtime(),
        connect_fn=Mock(return_value=None, side_effect=_connect_error("authentication denied", ssl_in_use=True)),
        environment=_clean_environment(),
    )
    assert result == "TLS_VERIFICATION_PASSED"


def test_output_contains_only_safe_fixed_label(monkeypatch, capsys):
    monkeypatch.setattr(diagnostic, "diagnose", lambda: "TLS_CA_CHAIN_UNTRUSTED")
    assert diagnostic.main() == 1
    output = capsys.readouterr()
    assert output.out == "TLS_DIAGNOSTIC=TLS_CA_CHAIN_UNTRUSTED\n"
    assert output.err == ""
    assert "private" not in output.out


def test_unexpected_exception_details_are_never_printed(monkeypatch, capsys):
    def raise_sensitive_error():
        raise RuntimeError("secret-password connection-string certificate-pem")

    monkeypatch.setattr(diagnostic, "diagnose", raise_sensitive_error)
    assert diagnostic.main() == 1
    output = capsys.readouterr()
    assert output.out == "TLS_DIAGNOSTIC=RUNTIME_LIMITATION\n"
    assert output.err == ""
    assert "secret-password" not in output.out
    assert "connection-string" not in output.out
    assert "certificate-pem" not in output.out


def test_python_ssl_exception_categories_are_fixed():
    error = ssl.SSLCertVerificationError("private certificate details")
    assert diagnostic._classify(error) == "TLS_HANDSHAKE_FAILURE"
