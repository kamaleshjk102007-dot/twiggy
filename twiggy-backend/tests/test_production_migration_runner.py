from __future__ import annotations

import hashlib
import errno
import os
import socket
import ssl
import subprocess
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import psycopg
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.utils import CryptographyDeprecationWarning
from cryptography.x509.oid import NameOID

from scripts import run_production_migrations as runner


EXPECTED = runner.ExpectedTarget("ep-safe.us-east-2.aws.neon.tech", "twiggy_prod", 5432)
VALID_URL = (
    "postgresql+psycopg://migration_user:private-test-value@"
    "ep-safe.us-east-2.aws.neon.tech:5432/twiggy_prod?sslmode=verify-full"
)
MARKER = "postgresql://user:secret-marker@private-host/private-db?password=marker"


def _set_clean_environment(monkeypatch, url: str = VALID_URL) -> None:
    for name in tuple(os.environ):
        if name.upper().startswith("PG"):
            monkeypatch.delenv(name, raising=False)
    for name in (runner.CA_FINGERPRINT_ENV, "SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)


def _ca_bundle(path: Path) -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Twiggy test CA")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    contents = cert.public_bytes(serialization.Encoding.PEM)
    path.write_bytes(contents)
    return hashlib.sha256(contents).hexdigest(), contents.decode("ascii")


def _non_ca_bundle(path: Path) -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Twiggy test leaf")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    contents = cert.public_bytes(serialization.Encoding.PEM)
    path.write_bytes(contents)
    return hashlib.sha256(contents).hexdigest()


def _context(snapshot=None) -> runner._ValidatedExecutionContext:
    url = runner.validate_target_url(VALID_URL, EXPECTED)
    trust = (
        runner._TrustConfig("custom", str(snapshot.path), snapshot.fingerprint, str(snapshot.path))
        if snapshot is not None
        else runner._TrustConfig("system", "system", None)
    )
    child_environment = {
        "ALEMBIC_DATABASE_URL": VALID_URL,
        "DATABASE_URL": VALID_URL,
        "PGSSLROOTCERT": trust.rootcert,
    }
    if trust.fingerprint is not None:
        child_environment[runner.CA_FINGERPRINT_ENV] = trust.fingerprint
    return runner._ValidatedExecutionContext(
        target=EXPECTED,
        raw_url=VALID_URL,
        url=url,
        trust=trust,
        child_environment=child_environment,
        known_revisions=frozenset({runner.EXPECTED_FINAL_REVISION}),
        current_revision=None,
        libpq_version=180004,
        seal=runner._CONTEXT_SEAL,
        source_ca_value=None,
        source_ca_fingerprint=None,
        snapshot=snapshot,
    )


def _install_mock_preflight(monkeypatch, identity, heads, tables):
    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            pass

    class Script:
        @staticmethod
        def get_heads():
            return [runner.EXPECTED_FINAL_REVISION]

    monkeypatch.setattr(runner, "_require_system_trust_support", lambda: None)
    monkeypatch.setattr(runner.ScriptDirectory, "from_config", lambda _config: Script())
    monkeypatch.setattr(runner, "_revision_chain", lambda _script: frozenset({"e12f4a8c9d71", runner.EXPECTED_FINAL_REVISION}))
    monkeypatch.setattr(runner, "create_engine", lambda *_args, **_kwargs: Engine())
    monkeypatch.setattr(runner, "_read_tls_identity", lambda _connection: identity)
    monkeypatch.setattr(runner, "_read_current_heads", lambda _connection: heads)
    monkeypatch.setattr(
        runner,
        "inspect",
        lambda _connection: type("Inspector", (), {"get_table_names": lambda self, schema: tables})(),
    )


def test_valid_target_url_is_accepted_without_exposing_password():
    url = runner.validate_target_url(VALID_URL, EXPECTED)
    assert (url.host, url.database, url.port) == (EXPECTED.hostname, EXPECTED.database, EXPECTED.port)


@pytest.mark.parametrize("raw_url", [None, "", "not-a-url"])
def test_missing_or_invalid_url_fails_without_echoing_input(raw_url):
    with pytest.raises(runner.MigrationPreflightError) as error:
        runner.validate_target_url(raw_url, EXPECTED)
    assert "private-test-value" not in str(error.value)


@pytest.mark.parametrize(
    "raw_url",
    [
        VALID_URL.replace("ep-safe", "ep-other"),
        VALID_URL.replace("twiggy_prod", "other_db"),
        VALID_URL.replace(":5432/", ":5433/"),
        VALID_URL.replace(":5432/", ":not-a-port/"),
        *(VALID_URL.replace("verify-full", mode) for mode in ("disable", "allow", "prefer", "require", "verify-ca")),
        VALID_URL.replace("?sslmode=verify-full", ""),
        VALID_URL + "&host=localhost",
        VALID_URL + "&hostaddr=127.0.0.1",
        VALID_URL + "&dbname=twiggy_test",
        VALID_URL + "&port=51555",
        VALID_URL + "&service=attacker",
        VALID_URL + "&options=-csearch_path=other",
        VALID_URL + "&host=one&host=two",
        VALID_URL + "&sslmode=verify-full",
        VALID_URL.replace("sslmode", "%73slmode"),
        VALID_URL.replace("verify-full", "verify%2Dfull"),
        VALID_URL + "#fragment",
        VALID_URL.replace("private-test-value", "private-test-%ZZ"),
        VALID_URL.replace("migration_user:private-test-value", "migration_user:private:extra"),
        VALID_URL.replace("migration_user:private-test-value", "migration_user:private@extra"),
        VALID_URL.replace("migration_user:private-test-value", "migration_user:"),
        "postgresql+psycopg://user:password@127.0.0.1:5432/twiggy_prod?sslmode=verify-full",
        "postgresql+psycopg://user:password@localhost:5432/twiggy_prod?sslmode=verify-full",
        "postgresql+psycopg://user:password@ep-safe.us-east-2.aws.neon.tech:51555/twiggy_prod?sslmode=verify-full",
        "postgresql+psycopg://user:password@ep-safe.us-east-2.aws.neon.tech:51556/twiggy_prod?sslmode=verify-full",
        "postgresql+psycopg://user:password@ep-safe.us-east-2.aws.neon.tech:5432/twiggy_test?sslmode=verify-full",
        "postgresql+psycopg://user:password@ep-safe.us-east-2.aws.neon.tech:5432/twiggy_staging?sslmode=verify-full",
        "postgresql+psycopg://user:password@[::1]:5432/twiggy_prod?sslmode=verify-full",
    ],
)
def test_unsafe_target_url_is_rejected(raw_url):
    with pytest.raises(runner.MigrationPreflightError):
        runner.validate_target_url(raw_url, EXPECTED)


def test_percent_encoded_username_and_password_are_parsed_without_disclosure():
    encoded = VALID_URL.replace("migration_user:private-test-value", "migration%40user:private%40test")
    url = runner.validate_target_url(encoded, EXPECTED)
    assert url.username == "migration@user"
    assert url.password == "private@test"


@pytest.mark.parametrize("name", ["PGHOST", "PGHOSTADDR", "PGPORT", "PGDATABASE", "PGUSER", "PGSERVICE", "PGOPTIONS", "PGSSLMODE"])
def test_libpq_environment_overrides_are_rejected(name):
    with pytest.raises(runner.MigrationPreflightError, match=r"PG\* environment overrides"):
        runner.validate_libpq_environment({name: "not-printed"})


@pytest.mark.parametrize("name", ["SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF"])
def test_tls_environment_overrides_are_rejected(name):
    with pytest.raises(runner.MigrationPreflightError, match="TLS trust-store override"):
        runner.validate_libpq_environment({name: "untrusted"})


def test_system_trust_store_mode_is_selected_when_no_custom_ca_is_configured():
    trust = runner.validate_libpq_environment({})
    assert trust == runner._TrustConfig("system", "system", None)


def test_system_trust_rejects_fingerprint_without_custom_bundle():
    with pytest.raises(runner.MigrationPreflightError, match="only valid with a custom"):
        runner.validate_libpq_environment({runner.CA_FINGERPRINT_ENV: "a" * 64})


def test_system_trust_requires_supported_libpq(monkeypatch):
    monkeypatch.setattr(runner, "_libpq_version", lambda: 160000)
    with pytest.raises(runner.MigrationPreflightError, match="libpq 17"):
        runner._require_system_trust_support()


def test_system_trust_accepts_supported_runtime_libpq(monkeypatch):
    monkeypatch.setattr(runner, "_libpq_version", lambda: 180004)
    runner._require_system_trust_support()


def test_supported_system_trust_is_forwarded_with_verify_full(monkeypatch):
    captured = {}
    sentinel = object()
    monkeypatch.setattr(runner, "_libpq_version", lambda: 180004)
    monkeypatch.setattr(
        runner,
        "create_engine",
        lambda url, **kwargs: captured.update(url=url, kwargs=kwargs) or sentinel,
    )
    url = runner.validate_target_url(VALID_URL, EXPECTED)
    result = runner._engine_for(url, runner._TrustConfig("system", "system", None))
    assert result is sentinel
    assert captured["url"].query["sslmode"] == "verify-full"
    assert captured["kwargs"]["connect_args"]["sslrootcert"] == "system"


def test_engine_cannot_use_system_trust_with_unsupported_runtime(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "_libpq_version", lambda: 160000)
    monkeypatch.setattr(runner, "create_engine", lambda *_args, **_kwargs: calls.append(True))
    with pytest.raises(runner.MigrationPreflightError, match="libpq 17"):
        runner._engine_for(runner.validate_target_url(VALID_URL, EXPECTED), runner._TrustConfig("system", "system", None))
    assert calls == []


def test_preflight_only_rejects_unsupported_system_trust_before_connecting(monkeypatch):
    _set_clean_environment(monkeypatch)
    calls = []
    monkeypatch.setattr(runner, "_libpq_version", lambda: 160000)
    monkeypatch.setattr(runner, "create_engine", lambda *_args, **_kwargs: calls.append(True))
    with pytest.raises(runner.PreflightDiagnosticError) as raised:
        runner.preflight_only(EXPECTED)
    assert raised.value.category == "TLS_CONFIGURATION"
    assert calls == []


def test_valid_custom_ca_bundle_requires_and_accepts_matching_sha256_pin(tmp_path):
    path = tmp_path / "root-ca.pem"
    fingerprint, _ = _ca_bundle(path)
    trust = runner.validate_libpq_environment(
        {"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: fingerprint}
    )
    assert trust.mode == "custom"
    assert trust.rootcert == str(path.resolve())


def test_curl_style_ca_bundle_comments_and_blank_lines_are_accepted(tmp_path):
    first_path = tmp_path / "first-ca.pem"
    second_path = tmp_path / "second-ca.pem"
    _ca_bundle(first_path)
    _ca_bundle(second_path)
    path = tmp_path / "curl-style-bundle.pem"
    bundle = (
        b"## Bundle of CA Root Certificates\r\n"
        b"## Metadata header\r\n\r\n"
        + first_path.read_bytes()
        + b"\r\n## Second certificate metadata\r\n\r\n"
        + second_path.read_bytes()
        + b"\r\n# Footer metadata\r\n\r\n"
    )
    path.write_bytes(bundle)
    fingerprint = hashlib.sha256(bundle).hexdigest()

    trust = runner.validate_libpq_environment(
        {"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: fingerprint}
    )
    assert trust.mode == "custom"
    assert trust.fingerprint == fingerprint
    assert trust.rootcert == str(path.resolve())
    snapshot_trust, snapshot = runner._create_ca_snapshot(trust)
    assert snapshot is not None
    try:
        assert snapshot.path.read_bytes() == bundle
        assert hashlib.sha256(snapshot.path.read_bytes()).hexdigest() == fingerprint
        assert snapshot_trust.rootcert == str(snapshot.path)
    finally:
        snapshot.cleanup()


def test_ca_pem_diagnostic_reports_utf8_bom_without_showing_line_content():
    report = runner._inspect_ca_pem_bytes(b"\xef\xbb\xbf# header\r\n\r\n")
    assert report.utf8_bom is True
    assert report.crlf_count == 2
    assert report.lf_count == 0
    assert report.cr_count == 0
    assert report.blank_lines == 1
    assert report.comment_lines == 1
    assert report.rejected_lines == (
        (
            1,
            "CA_PEM_ENCODING_INVALID",
            ("UTF8_BOM", "NON_ASCII"),
            "COMMENT",
            "COLON=NO EQUALS=NO RECOGNIZED_PREFIX=COMMENT LEADING=NON_ASCII "
            "PUNCTUATION=OTHER_PUNCTUATION WHITESPACE=INTERNAL LENGTH=1_16 "
            "BEGINS_DASH=NO RESEMBLES=COMMENT POSITION=NO_CERTIFICATE_MARKERS",
        ),
    )


@pytest.mark.parametrize(
    ("newline", "newline_index"),
    [
        (b"\r\n", 0),
        (b"\n", 1),
        (b"\r", 2),
    ],
)
def test_ca_pem_diagnostic_reports_line_ending_kind(tmp_path, newline, newline_index):
    path = tmp_path / "line-ending-ca.pem"
    _ca_bundle(path)
    bundle = path.read_bytes().replace(b"\n", newline)
    report = runner._inspect_ca_pem_bytes(bundle)
    count = bundle.count(newline)
    expected_counts = tuple(count if index == newline_index else 0 for index in range(3))
    assert (report.crlf_count, report.lf_count, report.cr_count) == expected_counts
    assert report.structure_status == "PASS"
    assert report.certificate_parse_status == "PASS"
    assert report.rejected_lines == ()


def test_ca_pem_diagnostic_counts_comments_blanks_and_rejected_line_categories(tmp_path):
    path = tmp_path / "diagnostic-ca.pem"
    _ca_bundle(path)
    certificate = path.read_bytes()
    bundle = b"## header\r\n\r\n" + certificate + b"\r\n# footer\r\nunexpected ASCII text\r\n"
    report = runner._inspect_ca_pem_bytes(bundle)
    assert report.utf8_bom is False
    assert report.comment_lines == 2
    assert report.blank_lines == 2
    assert report.begin_markers == 1
    assert report.end_markers == 1
    rejected_line = len(bundle.splitlines())
    line = report.rejected_lines[0]
    assert line[:4] == (
        rejected_line,
        "CA_PEM_OUTSIDE_TEXT",
        ("ASCII_TEXT",),
        "UNKNOWN_NO_DELIMITER",
    )
    assert "COLON=NO EQUALS=NO RECOGNIZED_PREFIX=UNKNOWN" in line[4]
    assert "RESEMBLES=PLAIN_LABEL_SHAPE POSITION=AFTER_LAST_CERTIFICATE" in line[4]


def test_ca_pem_diagnostic_reproduces_paired_unknown_lines_around_certificates(tmp_path):
    first = tmp_path / "first-pair-ca.pem"
    second = tmp_path / "second-pair-ca.pem"
    _ca_bundle(first)
    _ca_bundle(second)
    bundle = (
        b"Plain label\nunknown=value\n"
        + first.read_bytes()
        + b"Another label\nsecond=value\n"
        + second.read_bytes()
    )
    report = runner._inspect_ca_pem_bytes(bundle)

    assert len(report.rejected_lines) == 4
    assert [item[3] for item in report.rejected_lines] == [
        "UNKNOWN_NO_DELIMITER",
        "UNKNOWN_EQUALS_ONLY",
        "UNKNOWN_NO_DELIMITER",
        "UNKNOWN_EQUALS_ONLY",
    ]
    assert [item[4] for item in report.rejected_lines] == [
        "COLON=NO EQUALS=NO RECOGNIZED_PREFIX=UNKNOWN LEADING=LETTER "
        "PUNCTUATION=NONE WHITESPACE=INTERNAL LENGTH=1_16 BEGINS_DASH=NO "
        "RESEMBLES=PLAIN_LABEL_SHAPE POSITION=BEFORE_FIRST_CERTIFICATE",
        "COLON=NO EQUALS=YES RECOGNIZED_PREFIX=UNKNOWN LEADING=LETTER "
        "PUNCTUATION=EQUALS_ONLY WHITESPACE=NONE LENGTH=1_16 BEGINS_DASH=NO "
        "RESEMBLES=GENERIC_KEY_VALUE_RECORD POSITION=BEFORE_FIRST_CERTIFICATE",
        "COLON=NO EQUALS=NO RECOGNIZED_PREFIX=UNKNOWN LEADING=LETTER "
        "PUNCTUATION=NONE WHITESPACE=INTERNAL LENGTH=1_16 BEGINS_DASH=NO "
        "RESEMBLES=PLAIN_LABEL_SHAPE POSITION=BETWEEN_CERTIFICATES",
        "COLON=NO EQUALS=YES RECOGNIZED_PREFIX=UNKNOWN LEADING=LETTER "
        "PUNCTUATION=EQUALS_ONLY WHITESPACE=NONE LENGTH=1_16 BEGINS_DASH=NO "
        "RESEMBLES=GENERIC_KEY_VALUE_RECORD POSITION=BETWEEN_CERTIFICATES",
    ]
    assert "metadata" not in repr(report).lower()
    assert "unknown=value" not in repr(report)
    assert "second=value" not in repr(report)


def test_ca_pem_diagnostic_measures_heading_underline_pairs_and_positions(tmp_path):
    cert_paths = [tmp_path / f"pair-{index}.pem" for index in range(3)]
    for path in cert_paths:
        _ca_bundle(path)
    headings = [
        b"First Certificate Label",
        b"Second Certificate Details",
        b"Third Certificate Metadata",
    ]
    underlines = [
        b"=" * len(headings[0]),
        b"=" * (len(headings[1]) + 2),
        b"=" * (len(headings[2]) - 1),
    ]
    bundle = (
        headings[0] + b"\n" + underlines[0] + b"\n" + cert_paths[0].read_bytes()
        + headings[1] + b"\n" + underlines[1] + b"\n" + cert_paths[1].read_bytes()
        + headings[2] + b"\n" + underlines[2] + b"\n" + cert_paths[2].read_bytes()
    )
    report = runner._inspect_ca_pem_bytes(bundle)

    assert report.heading_underline_pairs == 3
    assert report.heading_length_min == min(map(len, headings))
    assert report.heading_length_max == max(map(len, headings))
    assert report.underline_length_min == min(map(len, underlines))
    assert report.underline_length_max == max(map(len, underlines))
    assert report.underline_matches_count == 1
    assert report.underline_exceeds_count == 1
    assert report.underline_shorter_count == 1
    assert report.all_rejected_lines_paired is True
    assert len(report.matching_pair_line_numbers) == 1
    assert len(report.mismatched_pair_line_numbers) == 2
    positions = [item[4] for item in report.rejected_lines]
    assert sum("POSITION=BEFORE_FIRST_CERTIFICATE" in item for item in positions) == 0
    assert sum("POSITION=BETWEEN_CERTIFICATES" in item for item in positions) == 4
    assert "First Certificate Label" not in repr(report)
    assert "Second Certificate Details" not in repr(report)


def test_custom_ca_bundle_accepts_short_matching_label_underline_pair(tmp_path):
    path = tmp_path / "short-label-ca.pem"
    _ca_bundle(path)
    label = b"Short CA Root"
    bundle = label + b"\n" + b"=" * len(label) + b"\n" + path.read_bytes()

    certificates = runner._extract_pem_certificates(bundle)
    report = runner._inspect_ca_pem_bytes(bundle)

    assert certificates == [path.read_bytes()]
    assert report.structure_status == "PASS"
    assert report.certificate_parse_status == "PASS"
    assert report.heading_underline_pairs == 1
    assert len(report.matching_pair_line_numbers) == 1
    assert report.mismatched_pair_line_numbers == ()


def test_ca_pem_diagnostic_rejects_nonmatching_heading_underline_pairs(tmp_path):
    path = tmp_path / "nonmatching-pair-ca.pem"
    _ca_bundle(path)
    bundle = (
        b"Short Header\n=============\n"
        b"Longer Heading Without Equals\n----\n"
        b"Separated Heading\n\n=================\n"
        + path.read_bytes()
    )
    report = runner._inspect_ca_pem_bytes(bundle)

    assert report.heading_underline_pairs == 1
    assert report.heading_length_min == len(b"Short Header")
    assert report.heading_length_max == len(b"Short Header")
    assert report.underline_length_min == len(b"=" * 13)
    assert report.underline_length_max == len(b"=" * 13)
    assert report.underline_matches_count == 0
    assert report.underline_exceeds_count == 1
    assert report.underline_shorter_count == 0
    assert report.all_rejected_lines_paired is False


def test_ca_pem_diagnostic_classifies_subject_issuer_and_known_bag_metadata(tmp_path):
    first = tmp_path / "first-ca.pem"
    second = tmp_path / "second-ca.pem"
    _ca_bundle(first)
    _ca_bundle(second)
    bundle = (
        b"Bag Attributes\r\nsubject=CN = Hidden Subject One\r\nissuer=CN = Hidden Issuer One\r\n"
        + first.read_bytes()
        + b"Bag Attributes:\nsubject=CN = Hidden Subject Two \xc3\xa9\nissuer=CN = Hidden Issuer Two\n"
        + second.read_bytes()
    )
    report = runner._inspect_ca_pem_bytes(bundle)
    syntax_counts = {}
    for _line_number, _category, _characters, syntax, _structure in report.rejected_lines:
        syntax_counts[syntax] = syntax_counts.get(syntax, 0) + 1

    assert syntax_counts == {
        "PEM_METADATA_BAG_ATTRIBUTES": 2,
        "PEM_METADATA_SUBJECT_EQUALS": 2,
        "PEM_METADATA_ISSUER_EQUALS": 2,
    }
    non_ascii_subject = next(
        item for item in report.rejected_lines if item[3] == "PEM_METADATA_SUBJECT_EQUALS" and "NON_ASCII" in item[2]
    )
    assert non_ascii_subject[1] == "CA_PEM_OUTSIDE_TEXT"
    assert "Hidden Subject" not in repr(report)


def test_ca_pem_diagnostic_recognizes_bag_attributes_and_openssl_fields():
    report = runner._inspect_ca_pem_bytes(
        b"Bag Attributes\nCertificate:\nVersion: 3\nSignature Algorithm: sha256\n"
    )
    syntax_counts = {}
    for _line_number, _category, _characters, syntax, _structure in report.rejected_lines:
        syntax_counts[syntax] = syntax_counts.get(syntax, 0) + 1
    assert syntax_counts == {
        "OPENSSL_CERT_METADATA_FIELD": 3,
        "PEM_METADATA_BAG_ATTRIBUTES": 1,
    }
    assert all(category == "CA_PEM_OUTSIDE_TEXT" for _, category, _, _, _ in report.rejected_lines)


def test_ca_pem_diagnostic_classifies_unknown_delimiters_without_values():
    report = runner._inspect_ca_pem_bytes(
        b"OpaqueLabel: private-colon-value\n"
        b"MysteryLabel=private-equals-value\n"
        b"Unknown:=private-both-value\n"
    )
    assert [item[3] for item in report.rejected_lines] == [
        "UNKNOWN_COLON_ONLY",
        "UNKNOWN_EQUALS_ONLY",
        "UNKNOWN_COLON_AND_EQUALS",
    ]
    assert [item[4] for item in report.rejected_lines] == [
        "COLON=YES EQUALS=NO RECOGNIZED_PREFIX=UNKNOWN LEADING=LETTER "
        "PUNCTUATION=COLON_AND_OTHER WHITESPACE=INTERNAL LENGTH=17_64 "
        "BEGINS_DASH=NO RESEMBLES=GENERIC_LABEL_VALUE_RECORD POSITION=NO_CERTIFICATE_MARKERS",
        "COLON=NO EQUALS=YES RECOGNIZED_PREFIX=UNKNOWN LEADING=LETTER "
        "PUNCTUATION=EQUALS_AND_OTHER WHITESPACE=NONE LENGTH=17_64 "
        "BEGINS_DASH=NO RESEMBLES=GENERIC_KEY_VALUE_RECORD POSITION=NO_CERTIFICATE_MARKERS",
        "COLON=YES EQUALS=YES RECOGNIZED_PREFIX=UNKNOWN LEADING=LETTER "
        "PUNCTUATION=EQUALS_AND_OTHER WHITESPACE=NONE LENGTH=17_64 "
        "BEGINS_DASH=NO RESEMBLES=GENERIC_LABEL_VALUE_RECORD POSITION=NO_CERTIFICATE_MARKERS",
    ]
    assert "private-" not in repr(report)


@pytest.mark.parametrize(
    ("serial_number", "expected_count"),
    [(7, 0), (0, 1), (-7, 1)],
    ids=("positive", "zero", "negative"),
)
def test_ca_pem_diagnostic_reports_nonpositive_serial_subject_safely(
    monkeypatch, tmp_path, serial_number, expected_count
):
    path = tmp_path / "serial-diagnostic-ca.pem"
    _ca_bundle(path)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, "Synthetic Root CA"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Example Trust Org"),
            x509.NameAttribute(NameOID.EMAIL_ADDRESS, "private@example.invalid"),
        ]
    )
    template_certificate = x509.load_pem_x509_certificate(path.read_bytes())

    def load_certificate(_pem):
        if serial_number <= 0:
            warnings.warn(
                "Parsed a serial number which wasn't positive (i.e., it was negative or zero)",
                CryptographyDeprecationWarning,
                stacklevel=2,
            )
        return SimpleNamespace(
            serial_number=serial_number,
            subject=subject,
            issuer=subject,
            fingerprint=template_certificate.fingerprint,
            not_valid_before_utc=template_certificate.not_valid_before_utc,
            not_valid_after_utc=template_certificate.not_valid_after_utc,
            extensions=template_certificate.extensions,
        )

    monkeypatch.setattr(runner.x509, "load_pem_x509_certificate", load_certificate)
    bundle = path.read_bytes()
    if serial_number <= 0:
        with pytest.warns(CryptographyDeprecationWarning, match="serial number"):
            report = runner._inspect_ca_pem_bytes(bundle)
    else:
        report = runner._inspect_ca_pem_bytes(bundle)

    assert report.certificate_parse_status == "PASS"
    assert len(report.non_positive_serial_certificates) == expected_count
    if expected_count:
        index, subject_fields = report.non_positive_serial_certificates[0]
        assert index == 1
        assert subject_fields == (
            'CN="Synthetic Root CA"',
            'O="Example Trust Org"',
        )
        assert "private@example.invalid" not in repr(report)


def test_ca_pem_cli_keeps_serial_warning_visible_and_reports_sanitized_identity(
    monkeypatch, tmp_path, capsys
):
    path = tmp_path / "serial-cli-ca.pem"
    _ca_bundle(path)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, "Synthetic Root CA"),
            x509.NameAttribute(NameOID.EMAIL_ADDRESS, "private@example.invalid"),
        ]
    )
    template_certificate = x509.load_pem_x509_certificate(path.read_bytes())

    def load_certificate(_pem):
        warnings.warn(
            "Parsed a serial number which wasn't positive (i.e., it was negative or zero)",
            CryptographyDeprecationWarning,
            stacklevel=2,
        )
        return SimpleNamespace(
            serial_number=0,
            subject=subject,
            issuer=subject,
            fingerprint=template_certificate.fingerprint,
            not_valid_before_utc=template_certificate.not_valid_before_utc,
            not_valid_after_utc=template_certificate.not_valid_after_utc,
            extensions=template_certificate.extensions,
        )

    monkeypatch.setattr(runner.x509, "load_pem_x509_certificate", load_certificate)
    monkeypatch.setenv("PGSSLROOTCERT", str(path))

    with pytest.warns(CryptographyDeprecationWarning, match="serial number"):
        assert runner.main(["--diagnose-ca-pem"]) == 0
    output = capsys.readouterr()
    assert "NON_POSITIVE_SERIAL_CERTIFICATE_COUNT=1" in output.out
    assert (
        'CERTIFICATE_SERIAL_DIAGNOSTIC=INDEX=1 SERIAL_STATUS=NON_POSITIVE '
        'SUBJECT_FIELDS=CN="Synthetic Root CA"'
    ) in output.out
    assert "private@example.invalid" not in output.out
    assert "Parsed a serial number" not in output.out
    assert output.err == ""


def test_ca_pem_cli_reports_six_certificate_details_and_mozilla_fingerprint_matches(
    monkeypatch, tmp_path, capsys
):
    path = tmp_path / "six-certificate-metadata-bundle.pem"
    _bundle_pin, _text = _ca_bundle(path)
    one_certificate = path.read_bytes()
    certificate_fingerprint = x509.load_pem_x509_certificate(one_certificate).fingerprint(hashes.SHA256()).hex()
    path.write_bytes(one_certificate * 37)
    monkeypatch.setenv("PGSSLROOTCERT", str(path))
    monkeypatch.setattr(
        runner,
        "_mozilla_reference_fingerprints",
        lambda: frozenset({certificate_fingerprint}),
    )

    assert runner.main(["--diagnose-ca-pem"]) == 0
    output = capsys.readouterr()
    detail_lines = [line for line in output.out.splitlines() if line.startswith("CA_CERTIFICATE_DETAIL ")]
    assert len(detail_lines) == 6
    assert [int(line.split("INDEX=", 1)[1].split(" ", 1)[0]) for line in detail_lines] == [6, 7, 8, 11, 36, 37]
    assert all(f"SHA256={certificate_fingerprint.upper()}" in line for line in detail_lines)
    assert all('SUBJECT=CN="Twiggy test CA"' in line for line in detail_lines)
    assert all('ISSUER=CN="Twiggy test CA"' in line for line in detail_lines)
    assert all("NOT_BEFORE=" in line and "NOT_AFTER=" in line for line in detail_lines)
    assert all("BASIC_CONSTRAINTS_CA=YES SELF_ISSUED=YES KEY_USAGE=ABSENT" in line for line in detail_lines)
    assert all("SERIAL_STATUS=POSITIVE MOZILLA_FINGERPRINT_MATCH=MATCH" in line for line in detail_lines)
    assert str(path) not in output.out
    assert "-----BEGIN CERTIFICATE-----" not in output.out
    assert output.err == ""


def test_ca_certificate_diagnostic_reports_no_match_and_unavailable_reference(tmp_path):
    path = tmp_path / "certificate-reference-status.pem"
    _ca_bundle(path)
    bundle = path.read_bytes() * 6

    no_match = runner._inspect_ca_pem_bytes(bundle, mozilla_fingerprints=frozenset())
    unavailable = runner._inspect_ca_pem_bytes(bundle)

    assert no_match.selected_certificate_diagnostics[0].mozilla_match == "NO_MATCH"
    assert unavailable.selected_certificate_diagnostics[0].mozilla_match == "UNAVAILABLE"


def test_ca_pem_cli_reports_all_six_nonpositive_certificates_once_each(
    monkeypatch, tmp_path, capsys
):
    path = tmp_path / "six-nonpositive-serials.pem"
    _ca_bundle(path)
    one_certificate = path.read_bytes()
    path.write_bytes(one_certificate * 37)
    monkeypatch.setenv("PGSSLROOTCERT", str(path))

    affected = {6: 0, 7: -7, 8: -2, 11: 0, 36: -3, 37: -1}
    serial_reads = []

    class Extensions:
        def get_extension_for_class(self, extension_type):
            if extension_type is x509.BasicConstraints:
                return SimpleNamespace(value=SimpleNamespace(ca=True))
            if extension_type is x509.KeyUsage:
                return SimpleNamespace(
                    value=SimpleNamespace(
                        digital_signature=True,
                        content_commitment=False,
                        key_encipherment=False,
                        data_encipherment=False,
                        key_agreement=False,
                        key_cert_sign=True,
                        crl_sign=True,
                        encipher_only=False,
                        decipher_only=False,
                    )
                )
            raise x509.ExtensionNotFound("missing", extension_type)

    class Certificate:
        def __init__(self, index, serial_number):
            self.index = index
            self._serial_number = serial_number
            self.subject = x509.Name(
                [x509.NameAttribute(NameOID.COMMON_NAME, f"Synthetic Root {index}")]
            )
            self.issuer = self.subject
            self.not_valid_before_utc = datetime(2015, 1, 1, tzinfo=timezone.utc)
            self.not_valid_after_utc = datetime(2040, 1, 1, tzinfo=timezone.utc)
            self.extensions = Extensions()
            self.fingerprint_bytes = hashlib.sha256(f"synthetic-{index}".encode()).digest()

        @property
        def serial_number(self):
            serial_reads.append(self.index)
            return self._serial_number

        def fingerprint(self, _algorithm):
            return self.fingerprint_bytes

    next_index = 0

    def load_certificate(_pem):
        nonlocal next_index
        next_index += 1
        serial_number = affected.get(next_index, next_index)
        certificate = Certificate(next_index, serial_number)
        if serial_number <= 0:
            warnings.warn(
                "Parsed a serial number which wasn't positive (i.e., it was negative or zero)",
                CryptographyDeprecationWarning,
                stacklevel=2,
            )
        return certificate

    monkeypatch.setattr(runner.x509, "load_pem_x509_certificate", load_certificate)
    monkeypatch.setattr(
        runner,
        "_mozilla_reference_fingerprints",
        lambda: frozenset(
            hashlib.sha256(f"synthetic-{index}".encode()).hexdigest()
            for index in affected
        ),
    )

    with pytest.warns(CryptographyDeprecationWarning) as captured:
        assert runner.main(["--diagnose-ca-pem"]) == 0
    assert len(captured) == 6
    output = capsys.readouterr()
    detail_lines = [line for line in output.out.splitlines() if line.startswith("CA_CERTIFICATE_DETAIL ")]
    assert len(detail_lines) == 6
    assert [int(line.split("INDEX=", 1)[1].split(" ", 1)[0]) for line in detail_lines] == [6, 7, 8, 11, 36, 37]
    assert all("SERIAL_STATUS=NON_POSITIVE MOZILLA_FINGERPRINT_MATCH=MATCH" in line for line in detail_lines)
    assert all("BASIC_CONSTRAINTS_CA=YES SELF_ISSUED=YES" in line for line in detail_lines)
    assert all("KEY_USAGE=digitalSignature,keyCertSign,cRLSign" in line for line in detail_lines)
    assert serial_reads == list(range(1, 38))
    assert "-----BEGIN CERTIFICATE-----" not in output.out
    assert str(path) not in output.out
    assert output.err == ""


def test_mozilla_reference_bundle_incomplete_is_reported_unavailable(monkeypatch, tmp_path):
    import certifi

    incomplete_reference = tmp_path / "incomplete-mozilla-reference.pem"
    incomplete_reference.write_bytes(b"-----BEGIN CERTIFICATE-----\nYWJj\n")
    monkeypatch.setattr(certifi, "where", lambda: str(incomplete_reference))

    assert runner._mozilla_reference_fingerprints() is None


def test_ca_certificate_diagnostic_reports_key_usage_when_present():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Key Usage Test CA")])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )

    assert runner._certificate_key_usage(certificate) == "digitalSignature,keyCertSign,cRLSign"


def test_ca_pem_diagnostic_cli_does_not_print_path_pin_or_certificate_data(monkeypatch, tmp_path, capsys):
    path = tmp_path / "private-path-marker-ca.pem"
    _ca_bundle(path)
    pin_marker = "private-fingerprint-marker"
    monkeypatch.setenv("PGSSLROOTCERT", str(path))
    monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, pin_marker)

    assert runner.main(["--diagnose-ca-pem"]) == 0
    output = capsys.readouterr()
    assert "UTF8_BOM=NO" in output.out
    assert "PEM_STRUCTURE=PASS" in output.out
    assert "CERTIFICATE_PARSE=PASS" in output.out
    assert "DATABASE_CONNECTION=NOT_ATTEMPTED" in output.out
    assert str(path) not in output.out
    assert pin_marker not in output.out
    assert path.read_text(encoding="ascii") not in output.out
    assert output.err == ""


def test_ca_pem_diagnostic_cli_reports_rejected_line_without_its_contents(monkeypatch, tmp_path, capsys):
    path = tmp_path / "diagnostic-private-path.pem"
    _ca_bundle(path)
    bundle = path.read_bytes() + b"unexpected marker line\r\n"
    path.write_bytes(bundle)
    monkeypatch.setenv("PGSSLROOTCERT", str(path))
    monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, "fingerprint-marker")
    monkeypatch.setattr(runner, "create_engine", lambda *_args, **_kwargs: pytest.fail("database access attempted"))

    assert runner.main(["--diagnose-ca-pem"]) == 1
    output = capsys.readouterr()
    rejected_line = len(bundle.splitlines())
    assert (
        f"REJECTED_LINE={rejected_line} CATEGORY=CA_PEM_OUTSIDE_TEXT "
        "SYNTAX=UNKNOWN_NO_DELIMITER CHARS=ASCII_TEXT STRUCTURE=COLON=NO EQUALS=NO "
        "RECOGNIZED_PREFIX=UNKNOWN LEADING=LETTER PUNCTUATION=NONE WHITESPACE=INTERNAL "
        "LENGTH=17_64 BEGINS_DASH=NO RESEMBLES=PLAIN_LABEL_SHAPE POSITION=AFTER_LAST_CERTIFICATE"
    ) in output.out
    assert "unexpected marker line" not in output.out
    assert str(path) not in output.out
    assert "fingerprint-marker" not in output.out
    assert "DATABASE_CONNECTION=NOT_ATTEMPTED" in output.out
    assert output.err == ""


def test_ca_pem_diagnostic_cli_reports_aggregate_metadata_counts_only(monkeypatch, tmp_path, capsys):
    path = tmp_path / "metadata-private-path.pem"
    _ca_bundle(path)
    path.write_bytes(
        b"subject=Private Subject\nissuer=Private Issuer\n" + path.read_bytes()
    )
    monkeypatch.setenv("PGSSLROOTCERT", str(path))
    monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, "private-fingerprint-value")

    assert runner.main(["--diagnose-ca-pem"]) == 1
    output = capsys.readouterr()
    assert "REJECTED_SYNTAX=PEM_METADATA_ISSUER_EQUALS COUNT=1" in output.out
    assert "REJECTED_SYNTAX=PEM_METADATA_SUBJECT_EQUALS COUNT=1" in output.out
    assert "COLON=NO EQUALS=YES RECOGNIZED_PREFIX=ISSUER_EQUALS" in output.out
    assert "COLON=NO EQUALS=YES RECOGNIZED_PREFIX=SUBJECT_EQUALS" in output.out
    assert "Private Subject" not in output.out
    assert "Private Issuer" not in output.out
    assert "private-fingerprint-value" not in output.out
    assert str(path) not in output.out


def test_ca_pem_diagnostic_cli_reports_representative_structure_without_line_contents(
    monkeypatch, tmp_path, capsys
):
    path = tmp_path / "representative-private-path.pem"
    _ca_bundle(path)
    heading = b"Example Certificate Label"
    underline = b"=" * len(heading)
    path.write_bytes(heading + b"\n" + underline + b"\n" + path.read_bytes())
    monkeypatch.setenv("PGSSLROOTCERT", str(path))

    assert runner.main(["--diagnose-ca-pem"]) == 0
    output = capsys.readouterr()
    assert "PEM_STRUCTURE=PASS" in output.out
    assert "HEADING_UNDERLINE_MATCHING_PAIRS=1" in output.out
    assert "MATCHING_PAIR_LINE_NUMBERS=1-2" in output.out
    assert "REJECTED_LINE_COUNT=0" in output.out
    assert heading.decode("ascii") not in output.out
    assert str(path) not in output.out
    assert output.err == ""


def test_custom_ca_bundle_accepts_only_exact_adjacent_label_underline_pairs(tmp_path):
    first_path = tmp_path / "first-positive-ca.pem"
    second_path = tmp_path / "second-positive-ca.pem"
    _ca_bundle(first_path)
    _ca_bundle(second_path)
    first_label = "Example Root Certificate Authority One"
    second_label = "NetLock Arany (Class Gold) Főtanúsítvány"
    bundle = (
        first_label.encode("utf-8") + b"\n" + b"=" * len(first_label) + b"\n"
        + first_path.read_bytes()
        + second_label.encode("utf-8") + b"\n" + b"=" * len(second_label) + b"\n"
        + second_path.read_bytes()
    )

    certificates = runner._extract_pem_certificates(bundle)
    assert len(certificates) == 2
    assert certificates[0] == first_path.read_bytes()
    assert certificates[1] == second_path.read_bytes()
    report = runner._inspect_ca_pem_bytes(bundle)
    assert report.structure_status == "PASS"
    assert report.certificate_parse_status == "PASS"
    assert len(report.matching_pair_line_numbers) == 2
    assert report.mismatched_pair_line_numbers == ()


def test_custom_ca_bundle_accepts_reported_izenpe_and_accvraiz_labels(tmp_path):
    first_path = tmp_path / "izenpe-ca.pem"
    second_path = tmp_path / "accvraiz-ca.pem"
    _ca_bundle(first_path)
    _ca_bundle(second_path)
    first_label = b"Izenpe.com"
    second_label = b"ACCVRAIZ1"
    bundle = (
        first_label + b"\n" + b"=" * len(first_label) + b"\n" + first_path.read_bytes()
        + second_label + b"\n" + b"=" * len(second_label) + b"\n" + second_path.read_bytes()
    )

    certificates = runner._extract_pem_certificates(bundle)
    report = runner._inspect_ca_pem_bytes(bundle)

    assert len(certificates) == 2
    assert report.structure_status == "PASS"
    assert report.certificate_parse_status == "PASS"
    assert len(report.matching_pair_line_numbers) == 2
    assert report.matching_pair_line_numbers[0] == (1, 2)


def test_netlock_unicode_heading_uses_exact_python_code_point_length(tmp_path):
    path = tmp_path / "netlock-unicode-ca.pem"
    _ca_bundle(path)
    supplied_rendering = "NetLock Arany (Class Gold) FÅ‘tanÃºsÃ­tvÃ¡ny"
    valid_utf8_label = "NetLock Arany (Class Gold) Főtanúsítvány"

    assert len(supplied_rendering) == 44
    assert len(valid_utf8_label) == 40
    assert len("=" * 40) == 40

    # The displayed mojibake form is not normalized or rewritten; its Python
    # code-point length is 44, so a 40-character underline must be rejected.
    mismatched = supplied_rendering.encode("utf-8") + b"\n" + b"=" * 40 + b"\n" + path.read_bytes()
    with pytest.raises(runner._CaConfigurationError) as raised:
        runner._extract_pem_certificates(mismatched)
    assert raised.value.category == "CA_PEM_OUTSIDE_TEXT"

    correctly_decoded = valid_utf8_label.encode("utf-8") + b"\n" + b"=" * 40 + b"\n" + path.read_bytes()
    assert runner._extract_pem_certificates(correctly_decoded) == [path.read_bytes()]


@pytest.mark.parametrize(
    "outside",
    [
        b"Example Root Certificate Authority\n" + b"=" * 35 + b"\n",
        b"Example Root Certificate Authority\n",
        b"==============================\n",
        b"arbitrary text outside certificate blocks\n",
    ],
    ids=("incorrect-length", "missing-underline", "standalone-equals", "arbitrary-text"),
)
def test_custom_ca_bundle_rejects_unmatched_or_unrelated_outside_text(tmp_path, outside):
    certificate_path = tmp_path / "negative-ca.pem"
    _ca_bundle(certificate_path)
    bundle = outside + certificate_path.read_bytes()

    with pytest.raises(runner._CaConfigurationError) as raised:
        runner._extract_pem_certificates(bundle)
    assert raised.value.category == "CA_PEM_OUTSIDE_TEXT"


@pytest.mark.parametrize(
    "label",
    [
        "Trusted CA \u202eRoot",  # right-to-left override
        "Trusted CA \u200bRoot",  # zero-width format character
        "Trusted CA \x01Root",  # control character
    ],
    ids=("bidi-control", "format-control", "control-character"),
)
def test_custom_ca_bundle_rejects_unicode_controls_in_labels(tmp_path, label):
    certificate_path = tmp_path / "unicode-control-ca.pem"
    _ca_bundle(certificate_path)
    label_bytes = label.encode("utf-8")
    bundle = label_bytes + b"\n" + b"=" * len(label) + b"\n" + certificate_path.read_bytes()

    with pytest.raises(runner._CaConfigurationError) as raised:
        runner._extract_pem_certificates(bundle)
    assert raised.value.category == "CA_PEM_OUTSIDE_TEXT"


def test_custom_ca_bundle_rejects_malformed_utf8_label(tmp_path):
    certificate_path = tmp_path / "malformed-utf8-ca.pem"
    _ca_bundle(certificate_path)
    malformed_label = b"Trusted CA \xff Root"
    bundle = malformed_label + b"\n" + b"=" * len(malformed_label) + b"\n" + certificate_path.read_bytes()

    with pytest.raises(runner._CaConfigurationError) as raised:
        runner._extract_pem_certificates(bundle)
    assert raised.value.category == "CA_PEM_OUTSIDE_TEXT"


def test_custom_ca_bundle_rejects_unrelated_text_between_certificates(tmp_path):
    first_path = tmp_path / "between-first-ca.pem"
    second_path = tmp_path / "between-second-ca.pem"
    _ca_bundle(first_path)
    _ca_bundle(second_path)
    bundle = first_path.read_bytes() + b"unrelated interstitial text\n" + second_path.read_bytes()

    with pytest.raises(runner._CaConfigurationError) as raised:
        runner._extract_pem_certificates(bundle)
    assert raised.value.category == "CA_PEM_OUTSIDE_TEXT"


def test_ca_pem_diagnostic_counts_matching_mismatched_standalone_and_unrelated_lines(tmp_path):
    first_path = tmp_path / "diagnostic-first-ca.pem"
    second_path = tmp_path / "diagnostic-second-ca.pem"
    _ca_bundle(first_path)
    _ca_bundle(second_path)
    matched_label = b"Example Root Certificate Authority"
    mismatched_label = b"Another Root Certificate Authority"
    standalone_label = b"Unmatched Root Certificate Label"
    bundle = (
        matched_label + b"\n" + b"=" * len(matched_label) + b"\n"
        + first_path.read_bytes()
        + mismatched_label + b"\n" + b"=" * (len(mismatched_label) + 1) + b"\n"
        + b"unmatched: structural marker\n"
        + b"=" * len(standalone_label) + b"\n"
        + standalone_label + b"\n"
        + second_path.read_bytes()
    )
    report = runner._inspect_ca_pem_bytes(bundle)

    assert len(report.matching_pair_line_numbers) == 1
    assert len(report.mismatched_pair_line_numbers) == 1
    assert len(report.standalone_label_line_numbers) == 1
    assert len(report.standalone_underline_line_numbers) == 1
    assert report.heading_underline_pairs == 2
    assert report.underline_matches_count == 1
    assert report.underline_exceeds_count == 1
    assert report.all_rejected_lines_paired is False
    assert all(
        line not in repr(report)
        for line in (matched_label.decode(), mismatched_label.decode(), standalone_label.decode())
    )


def test_custom_ca_bundle_rejects_arbitrary_text_outside_certificate_blocks(tmp_path):
    certificate_path = tmp_path / "valid-ca.pem"
    _ca_bundle(certificate_path)
    path = tmp_path / "text-outside-block.pem"
    bundle = b"unrecognized text\n" + certificate_path.read_bytes()
    path.write_bytes(bundle)
    fingerprint = hashlib.sha256(bundle).hexdigest()

    with pytest.raises(runner._CaConfigurationError) as raised:
        runner.validate_libpq_environment(
            {"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: fingerprint}
        )
    assert raised.value.category == "CA_PEM_OUTSIDE_TEXT"


@pytest.mark.parametrize(
    ("bundle", "message", "category"),
    [
        (b"-----BEGIN CERTIFICATE-----\nYWJj\n", "incomplete PEM block", "CA_PEM_END_MISSING"),
        (
            b"-----BEGIN CERTIFICATE-----\n-----BEGIN CERTIFICATE-----\nYWJj\n"
            b"-----END CERTIFICATE-----\n",
            "nested PEM block",
            "CA_PEM_NESTED_BEGIN",
        ),
        (
            b"-----BEGIN CERTIFICATE-----\nnot-base64\n-----END CERTIFICATE-----\n",
            "invalid certificate",
            "CA_PEM_CERT_PARSE_FAILED",
        ),
        (b"# comments only\n\n", "contains no certificates", "CA_PEM_EMPTY"),
        (
            b"-----BEGIN CERTIFICATE-----\nYWJj\n-----END CERTIFICATE----- trailing\n",
            "malformed PEM end marker",
            "CA_PEM_END_INVALID",
        ),
        (
            b"-----BEGIN CERTIFICATE-----\n# comment inside block\n-----END CERTIFICATE-----\n",
            "only outside PEM blocks",
            "CA_PEM_COMMENT_IN_BLOCK",
        ),
        (b"\xef\xbb\xbf-----BEGIN CERTIFICATE-----\n", "encoding is invalid", "CA_PEM_ENCODING_INVALID"),
    ],
)
def test_custom_ca_bundle_rejects_malformed_or_empty_pem(tmp_path, bundle, message, category):
    path = tmp_path / "malformed-ca.pem"
    path.write_bytes(bundle)
    fingerprint = hashlib.sha256(bundle).hexdigest()

    with pytest.raises(runner._CaConfigurationError, match=message) as raised:
        runner.validate_libpq_environment(
            {"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: fingerprint}
        )
    assert raised.value.category == category


@pytest.mark.skipif(os.name != "nt", reason="Exercises Windows CA snapshot ACL creation")
def test_windows_custom_ca_configuration_uses_pinned_private_snapshot(monkeypatch, tmp_path):
    _set_clean_environment(monkeypatch)
    bundle_path = tmp_path / "mozilla-ca-bundle.pem"
    expected_pin, bundle_text = _ca_bundle(bundle_path)
    monkeypatch.setenv("PGSSLROOTCERT", str(bundle_path))
    monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, expected_pin)

    trust = runner.validate_libpq_environment(dict(os.environ))
    assert trust.mode == "custom"
    assert trust.rootcert == str(bundle_path.resolve())
    assert trust.fingerprint == expected_pin

    snapshot_trust, snapshot = runner._create_ca_snapshot(trust)
    assert snapshot is not None
    try:
        snapshot.verify()
        assert snapshot.path.read_bytes() == bundle_text.encode("ascii")
        assert snapshot_trust.mode == "custom"
        assert snapshot_trust.rootcert == str(snapshot.path)
        assert snapshot_trust.fingerprint == expected_pin
        assert snapshot.path != bundle_path
    finally:
        snapshot.cleanup()
    assert not snapshot.path.exists()


@pytest.mark.parametrize(
    ("failure", "expected_subcategory"),
    [
        ("path", "CA_PATH_INVALID"),
        ("pin", "CA_PIN_INVALID"),
        ("mismatch", "CA_PIN_MISMATCH"),
        ("pem", "CA_PEM_OUTSIDE_TEXT"),
        ("encoding", "CA_PEM_ENCODING_INVALID"),
        ("certificate-parse", "CA_PEM_CERT_PARSE_FAILED"),
        ("missing-end", "CA_PEM_END_MISSING"),
        ("nested", "CA_PEM_NESTED_BEGIN"),
        ("policy", "CA_CERT_POLICY_INVALID"),
        ("unexpected", "CA_CONFIGURATION_UNEXPECTED"),
    ],
)
def test_ca_configuration_failures_emit_only_fixed_subcategories(
    monkeypatch, tmp_path, capsys, failure, expected_subcategory
):
    _set_clean_environment(monkeypatch)
    if failure == "path":
        bundle = tmp_path / "missing-ca.pem"
        monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
        monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, "a" * 64)
    elif failure == "pin":
        bundle = tmp_path / "valid-ca.pem"
        _ca_bundle(bundle)
        monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
    elif failure == "mismatch":
        bundle = tmp_path / "valid-ca.pem"
        _ca_bundle(bundle)
        monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
        monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, "0" * 64)
    elif failure == "pem":
        bundle = tmp_path / "invalid-ca.pem"
        bundle.write_bytes(b"not a PEM certificate")
        monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
        monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, hashlib.sha256(bundle.read_bytes()).hexdigest())
    elif failure == "encoding":
        bundle = tmp_path / "invalid-encoding-ca.pem"
        bundle.write_bytes(b"\xef\xbb\xbf-----BEGIN CERTIFICATE-----\n")
        monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
        monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, hashlib.sha256(bundle.read_bytes()).hexdigest())
    elif failure == "certificate-parse":
        bundle = tmp_path / "invalid-certificate-ca.pem"
        bundle.write_bytes(b"-----BEGIN CERTIFICATE-----\nnot-base64\n-----END CERTIFICATE-----\n")
        monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
        monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, hashlib.sha256(bundle.read_bytes()).hexdigest())
    elif failure == "missing-end":
        bundle = tmp_path / "missing-end-ca.pem"
        bundle.write_bytes(b"-----BEGIN CERTIFICATE-----\nYWJj\n")
        monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
        monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, hashlib.sha256(bundle.read_bytes()).hexdigest())
    elif failure == "nested":
        bundle = tmp_path / "nested-ca.pem"
        bundle.write_bytes(
            b"-----BEGIN CERTIFICATE-----\n-----BEGIN CERTIFICATE-----\nYWJj\n"
            b"-----END CERTIFICATE-----\n"
        )
        monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
        monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, hashlib.sha256(bundle.read_bytes()).hexdigest())
    elif failure == "policy":
        bundle = tmp_path / "leaf-ca.pem"
        pin = _non_ca_bundle(bundle)
        monkeypatch.setenv("PGSSLROOTCERT", str(bundle))
        monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, pin)
    else:
        monkeypatch.setattr(
            runner,
            "_get_trust_config",
            lambda _environment: (_ for _ in ()).throw(RuntimeError(MARKER)),
        )

    result = runner.main(
        [
            "--expected-host", EXPECTED.hostname,
            "--expected-database", EXPECTED.database,
            "--expected-port", str(EXPECTED.port),
            "--preflight-only",
            "--diagnostic-details",
        ]
    )
    output = capsys.readouterr()
    assert result == 1
    assert output.out == ""
    assert output.err.strip() == (
        "PREFLIGHT_STATUS=FAIL CATEGORY=TLS_CONFIGURATION "
        f"SUBCATEGORY={expected_subcategory} EXCEPTION_CLASSES=UNAVAILABLE SQLSTATE=NONE"
    )
    assert MARKER not in output.err


def test_custom_ca_bundle_requires_explicit_fingerprint(tmp_path):
    path = tmp_path / "root-ca.pem"
    _ca_bundle(path)
    with pytest.raises(runner.MigrationPreflightError, match=runner.CA_FINGERPRINT_ENV):
        runner.validate_libpq_environment({"PGSSLROOTCERT": str(path)})


def test_custom_ca_pin_covers_exact_complete_bundle_bytes(tmp_path):
    path = tmp_path / "root-ca.pem"
    original_pin, original_text = _ca_bundle(path)

    # Adding valid outside-block bundle comments preserves the certificate but
    # changes the complete file bytes, so the original pin must no longer pass.
    path.write_bytes(original_text.encode("ascii") + b"\n# local bundle metadata\n")
    with pytest.raises(runner._CaConfigurationError) as raised:
        runner.validate_libpq_environment(
            {"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: original_pin}
        )
    assert raised.value.category == "CA_PIN_MISMATCH"


def test_custom_ca_pin_accepts_uppercase_sha256_and_uses_constant_time_compare(
    monkeypatch, tmp_path
):
    path = tmp_path / "root-ca.pem"
    fingerprint, _ = _ca_bundle(path)
    observed_comparisons = []
    compare_digest = runner.hmac.compare_digest

    def record_compare_digest(actual, expected):
        observed_comparisons.append((actual, expected))
        return compare_digest(actual, expected)

    monkeypatch.setattr(runner.hmac, "compare_digest", record_compare_digest)
    trust = runner.validate_libpq_environment(
        {"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: fingerprint.upper()}
    )

    assert trust.fingerprint == fingerprint
    assert observed_comparisons == [(fingerprint, fingerprint)]


@pytest.mark.parametrize(
    "invalid_pin",
    [None, "", "a" * 63, "a" * 65, "g" * 64, " " + "a" * 64, "a" * 64 + "\n"],
)
def test_custom_ca_rejects_malformed_sha256_pin(tmp_path, invalid_pin):
    path = tmp_path / "root-ca.pem"
    _ca_bundle(path)
    environment = {"PGSSLROOTCERT": str(path)}
    if invalid_pin is not None:
        environment[runner.CA_FINGERPRINT_ENV] = invalid_pin

    with pytest.raises(runner._CaConfigurationError) as raised:
        runner.validate_libpq_environment(environment)
    assert raised.value.category == "CA_PIN_INVALID"


def test_custom_ca_rejects_missing_file_and_directory(tmp_path):
    fingerprint = "a" * 64
    for path in (tmp_path / "missing.pem", tmp_path):
        with pytest.raises(runner.MigrationPreflightError):
            runner.validate_libpq_environment(
                {"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: fingerprint}
            )


def test_custom_ca_rejects_relative_path():
    with pytest.raises(runner.MigrationPreflightError, match="absolute CA bundle"):
        runner.validate_libpq_environment(
            {"PGSSLROOTCERT": "root-ca.pem", runner.CA_FINGERPRINT_ENV: "a" * 64}
        )


def test_custom_ca_rejects_invalid_pem_bundle(tmp_path):
    path = tmp_path / "invalid.pem"
    path.write_text("not a certificate", encoding="ascii")
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(runner.MigrationPreflightError, match="valid PEM"):
        runner.validate_libpq_environment({"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: pin})


def test_custom_ca_rejects_valid_certificate_that_is_not_a_ca(tmp_path):
    path = tmp_path / "leaf.pem"
    pin = _non_ca_bundle(path)
    with pytest.raises(runner.MigrationPreflightError, match="invalid or non-CA"):
        runner.validate_libpq_environment({"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: pin})


def test_custom_ca_rejects_unreadable_file(monkeypatch, tmp_path):
    path = tmp_path / "root.pem"
    path.write_text("file", encoding="ascii")
    original = Path.read_bytes

    def denied(self):
        if self == path:
            raise PermissionError("private path marker")
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", denied)
    with pytest.raises(runner.MigrationPreflightError, match="missing or unreadable") as error:
        runner.validate_libpq_environment({"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: "a" * 64})
    assert "private path marker" not in str(error.value)


def test_custom_ca_rejects_symlink(tmp_path):
    real = tmp_path / "real.pem"
    _ca_bundle(real)
    link = tmp_path / "link.pem"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable")
    fingerprint = hashlib.sha256(real.read_bytes()).hexdigest()
    with pytest.raises(runner.MigrationPreflightError, match="Symlinked"):
        runner.validate_libpq_environment({"PGSSLROOTCERT": str(link), runner.CA_FINGERPRINT_ENV: fingerprint})


def _render_secret_fixture(tmp_path, monkeypatch, filename="mozilla-cacert.pem"):
    root = tmp_path / "render-secrets"
    root.mkdir()
    monkeypatch.setattr(runner, "_RENDER_SECRETS_ROOT", root)
    path = root / filename
    fingerprint, _ = _ca_bundle(path)
    return root, path, f"/etc/secrets/{filename}", fingerprint


def test_render_secret_file_path_is_allowed_and_still_pinned(tmp_path, monkeypatch):
    _root, path, configured_path, fingerprint = _render_secret_fixture(tmp_path, monkeypatch)

    trust = runner.validate_libpq_environment(
        {"PGSSLROOTCERT": configured_path, runner.CA_FINGERPRINT_ENV: fingerprint}
    )

    assert trust.mode == "custom"
    assert Path(trust.rootcert) == path.resolve()


def test_render_secret_path_accepts_link_only_when_resolved_target_stays_inside_root(tmp_path, monkeypatch):
    root, _target, configured_path, _fingerprint = _render_secret_fixture(tmp_path, monkeypatch)
    nested = root / "managed"
    nested.mkdir()
    target = nested / "bundle-target.pem"
    fingerprint, _ = _ca_bundle(target)
    link = root / "mozilla-cacert.pem"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable")

    trust = runner.validate_libpq_environment(
        {"PGSSLROOTCERT": configured_path, runner.CA_FINGERPRINT_ENV: fingerprint}
    )

    # Initial validation resolves the managed link for libpq, while retaining
    # the approved logical path for the snapshot's second pinned read.
    assert Path(trust.rootcert) == target.resolve()
    assert trust.source_path == configured_path

    snapshot_trust, snapshot = runner._create_ca_snapshot(trust)
    try:
        assert snapshot is not None
        assert snapshot.path.read_bytes() == target.read_bytes()
        assert snapshot_trust.source_path == configured_path
    finally:
        if snapshot is not None:
            snapshot.cleanup()


def test_render_secret_path_rejects_symlink_escape(tmp_path, monkeypatch):
    root = tmp_path / "render-secrets"
    root.mkdir()
    monkeypatch.setattr(runner, "_RENDER_SECRETS_ROOT", root)
    outside = tmp_path / "outside.pem"
    fingerprint, _ = _ca_bundle(outside)
    link = root / "mozilla-cacert.pem"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable")

    with pytest.raises(runner._CaConfigurationError) as error:
        runner.validate_libpq_environment(
            {"PGSSLROOTCERT": "/etc/secrets/mozilla-cacert.pem", runner.CA_FINGERPRINT_ENV: fingerprint}
        )
    assert error.value.category == "CA_PATH_INVALID"


def test_render_secret_path_rejects_missing_and_nested_paths(tmp_path, monkeypatch):
    root = tmp_path / "render-secrets"
    root.mkdir()
    monkeypatch.setattr(runner, "_RENDER_SECRETS_ROOT", root)
    pin = "a" * 64

    for configured_path in (
        "/etc/secrets/missing.pem",
        "/etc/secrets/nested/mozilla-cacert.pem",
        "/etc/secrets/../outside.pem",
    ):
        with pytest.raises(runner.MigrationPreflightError):
            runner.validate_libpq_environment(
                {"PGSSLROOTCERT": configured_path, runner.CA_FINGERPRINT_ENV: pin}
            )


def test_render_secret_path_rejects_unreadable_file(tmp_path, monkeypatch):
    _root, path, configured_path, fingerprint = _render_secret_fixture(tmp_path, monkeypatch)
    original_read_bytes = Path.read_bytes

    def denied(candidate):
        if candidate == path.resolve():
            raise PermissionError("sensitive path marker")
        return original_read_bytes(candidate)

    monkeypatch.setattr(Path, "read_bytes", denied)
    with pytest.raises(runner._CaConfigurationError) as error:
        runner.validate_libpq_environment(
            {"PGSSLROOTCERT": configured_path, runner.CA_FINGERPRINT_ENV: fingerprint}
        )
    assert error.value.category == "CA_PATH_INVALID"
    assert "sensitive path marker" not in str(error.value)


def test_render_secret_path_rejects_pin_mismatch(tmp_path, monkeypatch):
    _root, _path, configured_path, _fingerprint = _render_secret_fixture(tmp_path, monkeypatch)

    with pytest.raises(runner._CaConfigurationError) as error:
        runner.validate_libpq_environment(
            {"PGSSLROOTCERT": configured_path, runner.CA_FINGERPRINT_ENV: "0" * 64}
        )
    assert error.value.category == "CA_PIN_MISMATCH"


def test_custom_ca_rejects_pin_mismatch(tmp_path):
    path = tmp_path / "root.pem"
    _ca_bundle(path)
    with pytest.raises(runner.MigrationPreflightError, match="fingerprint does not match"):
        runner.validate_libpq_environment({"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: "0" * 64})


def test_ca_bundle_uses_one_ssl_context_for_all_certificates(monkeypatch, tmp_path):
    path = tmp_path / "multi-ca.pem"
    _fingerprint, certificate = _ca_bundle(path)
    contents = certificate.encode("ascii") * 3
    path.write_bytes(contents)
    fingerprint = hashlib.sha256(contents).hexdigest()
    created_contexts = []
    loaded_ca_sets = []

    class ValidationContext:
        def load_verify_locations(self, *, cadata):
            loaded_ca_sets.append(cadata)

    def create_context():
        context = ValidationContext()
        created_contexts.append(context)
        return context

    monkeypatch.setattr(runner.ssl, "create_default_context", create_context)

    runner.validate_libpq_environment(
        {"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: fingerprint}
    )

    assert len(created_contexts) == 1
    assert len(loaded_ca_sets) == 1
    assert loaded_ca_sets[0].count("-----BEGIN CERTIFICATE-----") == 3


def test_snapshot_rechecks_pinned_bytes_without_reparsing_validated_certificates(monkeypatch, tmp_path):
    source_path = tmp_path / "original-ca.pem"
    fingerprint, source_contents = _ca_bundle(source_path)
    source = runner.validate_libpq_environment(
        {"PGSSLROOTCERT": str(source_path), runner.CA_FINGERPRINT_ENV: fingerprint}
    )
    monkeypatch.setattr(
        runner,
        "_read_validated_ca_bundle",
        lambda *_args, **_kwargs: pytest.fail("Snapshot must not repeat full certificate validation"),
    )

    _protected, snapshot = runner._create_ca_snapshot(source)

    assert snapshot is not None
    assert snapshot.path.read_bytes() == source_contents.encode("ascii")
    snapshot.cleanup()


def test_snapshot_creation_failure_fails_closed(monkeypatch, tmp_path):
    path = tmp_path / "root.pem"
    pin, _ = _ca_bundle(path)
    source = runner.validate_libpq_environment({"PGSSLROOTCERT": str(path), runner.CA_FINGERPRINT_ENV: pin})
    monkeypatch.setattr(
        runner,
        "_create_private_snapshot_directory",
        lambda: (_ for _ in ()).throw(runner.MigrationPreflightError("private failure marker")),
    )
    with pytest.raises(runner.MigrationPreflightError, match="private failure marker"):
        runner._create_ca_snapshot(source)


def test_validated_ca_snapshot_is_exact_and_survives_original_replacement(monkeypatch, tmp_path):
    _set_clean_environment(monkeypatch)
    original = tmp_path / "root.pem"
    fingerprint, original_text = _ca_bundle(original)
    source = runner.validate_libpq_environment(
        {"PGSSLROOTCERT": str(original), runner.CA_FINGERPRINT_ENV: fingerprint}
    )
    snapshot_trust, snapshot = runner._create_ca_snapshot(source)
    assert snapshot is not None
    try:
        assert snapshot.path.read_bytes() == original_text.encode("ascii")
        assert hashlib.sha256(snapshot.path.read_bytes()).hexdigest() == fingerprint
        # Replace the source after validation/snapshot creation. The snapshot is
        # the path that SQLAlchemy and Alembic must continue to consume.
        replacement = tmp_path / "replacement.pem"
        _ca_bundle(replacement)
        original.write_bytes(replacement.read_bytes())

        monkeypatch.setenv("PGSSLROOTCERT", str(original))
        monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, fingerprint)
        context = runner._ValidatedExecutionContext(
            target=EXPECTED,
            raw_url=VALID_URL,
            url=runner.validate_target_url(VALID_URL, EXPECTED),
            trust=snapshot_trust,
            child_environment={
                "ALEMBIC_DATABASE_URL": VALID_URL,
                "DATABASE_URL": VALID_URL,
                "PGSSLROOTCERT": str(snapshot.path),
                runner.CA_FINGERPRINT_ENV: fingerprint,
            },
            known_revisions=frozenset({runner.EXPECTED_FINAL_REVISION}),
            current_revision=None,
            libpq_version=180004,
            seal=runner._CONTEXT_SEAL,
            source_ca_value=str(original),
            source_ca_fingerprint=fingerprint,
            snapshot=snapshot,
        )

        engine_kwargs = []
        monkeypatch.setattr(runner, "create_engine", lambda url, **kwargs: engine_kwargs.append(kwargs))
        runner._engine_for(context.url, context.trust)
        assert engine_kwargs[-1]["connect_args"]["sslrootcert"] == str(snapshot.path)

        _set_clean_environment(monkeypatch, VALID_URL)
        monkeypatch.setenv("PGSSLROOTCERT", str(original))
        monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, fingerprint)
        process_kwargs = []

        class Process:
            returncode = 0

            def communicate(self):
                return "", ""

        monkeypatch.setattr(
            runner.subprocess,
            "Popen",
            lambda _command, **kwargs: process_kwargs.append(kwargs) or Process(),
        )
        runner._run_alembic_upgrade(context, EXPECTED)
        assert process_kwargs[-1]["env"]["PGSSLROOTCERT"] == str(snapshot.path)
        assert snapshot.path.read_bytes() == original_text.encode("ascii")
    finally:
        snapshot.cleanup()


def test_context_uses_snapshot_for_preflight_sqlalchemy_and_alembic(monkeypatch, tmp_path):
    _set_clean_environment(monkeypatch)
    real_engine_for = runner._engine_for
    original = tmp_path / "root.pem"
    fingerprint, original_text = _ca_bundle(original)
    replacement = tmp_path / "replacement.pem"
    _ca_bundle(replacement)
    replacement_bytes = replacement.read_bytes()
    assert hashlib.sha256(replacement_bytes).hexdigest() != fingerprint
    monkeypatch.setenv("PGSSLROOTCERT", str(original))
    monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, fingerprint)

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            pass

    class Script:
        @staticmethod
        def get_heads():
            return [runner.EXPECTED_FINAL_REVISION]

    preflight_paths = []

    def engine_for(_url, trust):
        preflight_paths.append(trust.rootcert)
        # Simulate replacing the configured CA after the private snapshot has
        # been created but before the preflight connection is opened.
        original.write_bytes(replacement_bytes)
        return Engine()

    monkeypatch.setattr(runner.ScriptDirectory, "from_config", lambda _config: Script())
    monkeypatch.setattr(runner, "_revision_chain", lambda _script: frozenset({runner.EXPECTED_FINAL_REVISION}))
    monkeypatch.setattr(runner, "_engine_for", engine_for)
    monkeypatch.setattr(runner, "_read_tls_identity", lambda _connection: (EXPECTED.database, EXPECTED.port, True))
    monkeypatch.setattr(runner, "_read_current_heads", lambda _connection: [])
    monkeypatch.setattr(
        runner,
        "inspect",
        lambda _connection: type("Inspector", (), {"get_table_names": lambda self, schema: set()})(),
    )

    context = runner._new_context(EXPECTED)
    assert context.snapshot is not None
    try:
        assert original.read_bytes() == replacement_bytes
        assert context.snapshot.path.read_bytes() == original_text.encode("ascii")
        assert hashlib.sha256(context.snapshot.path.read_bytes()).hexdigest() == fingerprint
        assert preflight_paths == [str(context.snapshot.path)]
        assert context.child_environment["PGSSLROOTCERT"] == str(context.snapshot.path)

        engine_arguments = []
        monkeypatch.setattr(runner, "create_engine", lambda url, **kwargs: engine_arguments.append(kwargs))
        real_engine_for(context.url, context.trust)
        assert engine_arguments[-1]["connect_args"]["sslrootcert"] == str(context.snapshot.path)

        process_arguments = []

        class Process:
            returncode = 0

            def communicate(self):
                return "", ""

        monkeypatch.setattr(
            runner.subprocess,
            "Popen",
            lambda _command, **kwargs: process_arguments.append(kwargs) or Process(),
        )
        runner._run_alembic_upgrade(context, EXPECTED)
        assert process_arguments[-1]["env"]["PGSSLROOTCERT"] == str(context.snapshot.path)
    finally:
        context.snapshot.cleanup()


def test_live_database_identity_checks_database_port_and_tls():
    runner.validate_live_identity("twiggy_prod", 5432, True, EXPECTED)
    for args in (("other_db", 5432, True), ("twiggy_prod", 5433, True), ("twiggy_prod", 5432, False)):
        with pytest.raises(runner.MigrationPreflightError):
            runner.validate_live_identity(*args, EXPECTED)


def test_current_revision_accepts_base_and_known_revisions():
    chain = {"7fda90a9423b", "af80f4ce152c", "c816b92e341a", "e12f4a8c9d71", runner.EXPECTED_FINAL_REVISION}
    assert runner.validate_current_revision([], chain) is None
    assert runner.validate_current_revision(["e12f4a8c9d71"], chain) == "e12f4a8c9d71"
    assert runner.validate_current_revision([runner.EXPECTED_FINAL_REVISION], chain) == runner.EXPECTED_FINAL_REVISION


@pytest.mark.parametrize("revisions", [["unknown"], ["7fda90a9423b", runner.EXPECTED_FINAL_REVISION]])
def test_current_revision_rejects_unknown_or_multiple_heads(revisions):
    with pytest.raises(runner.MigrationPreflightError):
        runner.validate_current_revision(revisions, {"7fda90a9423b", runner.EXPECTED_FINAL_REVISION})


def test_repository_migration_graph_has_expected_single_head():
    config = runner.Config(str(runner.ALEMBIC_CONFIG))
    config.set_main_option("script_location", str(runner.MIGRATIONS_DIR).replace("%", "%%"))
    script = runner.ScriptDirectory.from_config(config)
    assert script.get_heads() == [runner.EXPECTED_FINAL_REVISION]
    assert runner._revision_chain(script) == {
        "7fda90a9423b", "af80f4ce152c", "c816b92e341a", "e12f4a8c9d71", runner.EXPECTED_FINAL_REVISION
    }


def test_unversioned_nonempty_schema_is_rejected_and_empty_schema_allowed():
    with pytest.raises(runner.MigrationPreflightError, match="not empty"):
        runner.validate_unversioned_schema(None, ["users"])
    runner.validate_unversioned_schema(None, [])


def test_all_19_application_tables_are_required():
    assert len(runner.EXPECTED_APPLICATION_TABLES) == 19
    with pytest.raises(runner.MigrationPreflightError):
        runner.validate_expected_tables(runner.EXPECTED_APPLICATION_TABLES - {"users"})
    runner.validate_expected_tables(runner.EXPECTED_APPLICATION_TABLES)


def test_migration_helper_requires_validated_context(monkeypatch):
    called = []
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *args, **kwargs: called.append(True))
    with pytest.raises(runner.MigrationPreflightError, match="validated preflight context"):
        runner._run_alembic_upgrade(None, EXPECTED)
    assert called == []


def test_migration_helper_rejects_context_with_mismatched_target_or_tls(monkeypatch):
    _set_clean_environment(monkeypatch)
    calls = []
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *args, **kwargs: calls.append(True))
    original = _context()
    context = runner._ValidatedExecutionContext(
        **{**original.__dict__, "child_environment": {**original.child_environment, "DATABASE_URL": "unexpected"}}
    )
    with pytest.raises(runner.MigrationPreflightError, match="subprocess database target"):
        runner._run_alembic_upgrade(context, EXPECTED)
    assert calls == []


def test_migration_helper_rejects_context_url_and_expected_target_drift(monkeypatch):
    _set_clean_environment(monkeypatch)
    calls = []
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *args, **kwargs: calls.append(True))
    context = _context()
    other_target = runner.ExpectedTarget("ep-other.us-east-2.aws.neon.tech", "twiggy_prod", 5432)
    with pytest.raises(runner.MigrationPreflightError, match="requested target"):
        runner._run_alembic_upgrade(context, other_target)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", VALID_URL.replace("twiggy_prod", "other_prod"))
    with pytest.raises(runner.MigrationPreflightError, match="changed after preflight"):
        runner._run_alembic_upgrade(context, EXPECTED)
    assert calls == []


def test_migration_helper_rejects_libpq_runtime_drift(monkeypatch):
    _set_clean_environment(monkeypatch)
    calls = []
    monkeypatch.setattr(runner, "_libpq_version", lambda: 170000)
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *args, **kwargs: calls.append(True))
    with pytest.raises(runner.MigrationPreflightError, match="runtime changed"):
        runner._run_alembic_upgrade(_context(), EXPECTED)
    assert calls == []


def test_runner_uses_exact_target_and_environment_for_alembic(monkeypatch):
    _set_clean_environment(monkeypatch)
    calls = []

    class Process:
        returncode = 0

        def communicate(self):
            return "", "INFO harmless"

    monkeypatch.setattr(runner.subprocess, "Popen", lambda command, **kwargs: calls.append((command, kwargs)) or Process())
    runner._run_alembic_upgrade(_context(), EXPECTED)
    command, kwargs = calls[0]
    assert command == [runner.sys.executable, "-m", "alembic", "-c", str(runner.ALEMBIC_CONFIG), "upgrade", "head"]
    assert kwargs["cwd"] == runner.ROOT
    assert kwargs["env"]["ALEMBIC_DATABASE_URL"] == VALID_URL
    assert kwargs["env"]["DATABASE_URL"] == VALID_URL
    assert kwargs["stdout"] is runner.subprocess.PIPE and kwargs["stderr"] is runner.subprocess.PIPE
    assert VALID_URL not in command


def test_successful_migration_does_not_print_subprocess_output(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    marker = "token-marker-not-for-output"

    class Process:
        returncode = 0

        def communicate(self):
            return marker, marker

    monkeypatch.setattr(runner.subprocess, "Popen", lambda *_args, **_kwargs: Process())
    runner._run_alembic_upgrade(_context(), EXPECTED)
    captured = capsys.readouterr()
    assert marker not in captured.out + captured.err


@pytest.mark.parametrize("returncode", [1, 7, -15])
def test_nonzero_migration_exit_is_sanitized_and_not_retried(monkeypatch, returncode):
    _set_clean_environment(monkeypatch)
    calls = []

    class Process:
        def __init__(self):
            self.returncode = returncode

        def communicate(self):
            return MARKER, MARKER

    monkeypatch.setattr(runner.subprocess, "Popen", lambda *args, **kwargs: calls.append(1) or Process())
    with pytest.raises(runner.MigrationExecutionError) as error:
        runner._run_alembic_upgrade(_context(), EXPECTED)
    assert error.value.status == "FAILED"
    assert len(calls) == 1
    assert MARKER not in str(error.value)


def test_keyboard_interrupt_terminates_child_and_is_reported(monkeypatch):
    _set_clean_environment(monkeypatch)

    class Process:
        returncode = None
        terminated = False

        def communicate(self):
            raise KeyboardInterrupt

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            self.returncode = -15
            return self.returncode

    process = Process()
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *args, **kwargs: process)
    with pytest.raises(runner.MigrationExecutionError) as error:
        runner._run_alembic_upgrade(_context(), EXPECTED)
    assert error.value.status == "INTERRUPTED"
    assert process.terminated is True


def test_keyboard_interrupt_retains_snapshot_if_child_cannot_be_stopped(monkeypatch):
    _set_clean_environment(monkeypatch)

    class Snapshot:
        path = Path("snapshot-path-for-unit-test")
        fingerprint = "a" * 64
        retain_for_active_child = False

        def cleanup(self):
            raise AssertionError("snapshot must be retained while child may still use it")

    class Process:
        returncode = None

        def communicate(self):
            raise KeyboardInterrupt

        def terminate(self):
            raise OSError("cannot terminate")

        def kill(self):
            raise OSError("cannot kill")

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("alembic", timeout)

        def poll(self):
            return None

    snapshot = Snapshot()
    context = _context(snapshot)
    monkeypatch.setattr(runner, "_validate_context", lambda *_args: None)
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *_args, **_kwargs: Process())
    with pytest.raises(runner.MigrationExecutionError) as error:
        runner._run_alembic_upgrade(context, EXPECTED)
    assert error.value.child_stopped is False
    assert snapshot.retain_for_active_child is True


def test_subprocess_launch_failure_is_sanitized(monkeypatch):
    _set_clean_environment(monkeypatch)
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError(MARKER)))
    with pytest.raises(runner.MigrationExecutionError) as error:
        runner._run_alembic_upgrade(_context(), EXPECTED)
    assert MARKER not in str(error.value)
    assert error.value.__cause__ is None


def test_failure_revision_preserves_expected_unexpected_and_multiple_heads(monkeypatch):
    context = _context()
    cases = [
        ([runner.EXPECTED_FINAL_REVISION], "EXPECTED", (runner.EXPECTED_FINAL_REVISION,)),
        (["newrevision123"], "UNEXPECTED", ("newrevision123",)),
        (["revA_1", "revB_2"], "MULTIPLE_HEADS", ("revA_1", "revB_2")),
        ([], "UNEXPECTED", ("base",)),
    ]
    for revisions, category, values in cases:
        monkeypatch.setattr(runner, "_read_revision_on_context", lambda _ctx, _expected, revisions=revisions: revisions)
        observation = runner._failure_revision(context, EXPECTED)
        assert observation.query_succeeded is True
        assert observation.category == category
        assert observation.values == values


@pytest.mark.parametrize("revisions", [["unrecognized_revision"], ["rev_one", "rev_two"]])
def test_revision_retrieval_preserves_unaccepted_values(monkeypatch, revisions):
    _set_clean_environment(monkeypatch)

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            pass

    monkeypatch.setattr(runner, "_engine_for", lambda *_args: Engine())
    monkeypatch.setattr(runner, "_read_tls_identity", lambda _connection: (EXPECTED.database, EXPECTED.port, True))
    monkeypatch.setattr(runner, "_read_current_heads", lambda _connection: revisions)
    assert runner._read_revision_on_context(_context(), EXPECTED) == revisions


def test_failure_revision_query_failure_is_distinct_from_unexpected_revision(monkeypatch):
    monkeypatch.setattr(
        runner,
        "_read_revision_on_context",
        lambda _context, _expected: (_ for _ in ()).throw(RuntimeError(MARKER)),
    )
    observation = runner._failure_revision(_context(), EXPECTED)
    assert observation.query_succeeded is False
    assert observation.category == "UNKNOWN"
    assert observation.values == ()


@pytest.mark.parametrize(
    ("observation", "expected_fragment"),
    [
        (runner._RevisionObservation(True, "EXPECTED", (runner.EXPECTED_FINAL_REVISION,)), "REVISION_STATUS=EXPECTED OBSERVED_REVISIONS=b19c0f82d4a6"),
        (runner._RevisionObservation(True, "UNEXPECTED", ("newrevision123",)), "REVISION_STATUS=UNEXPECTED OBSERVED_REVISIONS=newrevision123"),
        (runner._RevisionObservation(True, "MULTIPLE_HEADS", ("revA_1", "revB_2")), "REVISION_STATUS=MULTIPLE_HEADS OBSERVED_REVISIONS=revA_1,revB_2"),
        (runner._RevisionObservation(False, "UNKNOWN"), "REVISION_QUERY=FAILED REVISION_STATUS=UNKNOWN OBSERVED_REVISIONS=unknown"),
    ],
)
def test_failed_migration_reports_sanitized_revision_observation(monkeypatch, capsys, observation, expected_fragment):
    _set_clean_environment(monkeypatch)
    context = _context()
    monkeypatch.setattr(runner, "_new_context", lambda _expected: context)
    monkeypatch.setattr(runner, "_run_alembic_upgrade", lambda *_args: (_ for _ in ()).throw(runner.MigrationExecutionError("FAILED")))
    monkeypatch.setattr(runner, "_failure_revision", lambda _ctx, _expected: observation)
    with pytest.raises(runner.MigrationPreflightError):
        runner.run(EXPECTED)
    captured = capsys.readouterr().err
    assert "MIGRATION_STATUS=FAILED DATABASE_STATE=UNKNOWN" in captured
    assert expected_fragment in captured
    assert "MANUAL_INSPECTION_REQUIRED=YES" in captured


def test_failure_revision_output_does_not_leak_unsafe_identifier(monkeypatch, capsys):
    monkeypatch.setattr(runner, "_read_revision_on_context", lambda _ctx, _expected: ["revision with secret"])
    monkeypatch.setattr(runner, "_new_context", lambda _expected: _context())
    monkeypatch.setattr(runner, "_run_alembic_upgrade", lambda *_args: (_ for _ in ()).throw(runner.MigrationExecutionError("FAILED")))
    with pytest.raises(runner.MigrationPreflightError):
        runner.run(EXPECTED)
    output = capsys.readouterr().err
    assert "OBSERVED_REVISIONS=[invalid]" in output
    assert "revision with secret" not in output


def test_failure_report_does_not_retry_or_downgrade(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    calls = []
    monkeypatch.setattr(runner, "_new_context", lambda _expected: _context())
    monkeypatch.setattr(runner, "_run_alembic_upgrade", lambda *_args: calls.append("upgrade") or (_ for _ in ()).throw(runner.MigrationExecutionError("FAILED")))
    monkeypatch.setattr(runner, "_failure_revision", lambda *_args: runner._RevisionObservation(False, "UNKNOWN"))
    with pytest.raises(runner.MigrationPreflightError):
        runner.run(EXPECTED)
    output = capsys.readouterr().err
    assert calls == ["upgrade"]
    assert "DATABASE_STATE=UNKNOWN" in output
    assert "REVISION_QUERY=FAILED" in output
    assert "MANUAL_INSPECTION_REQUIRED=YES" in output
    assert "downgrade" not in output.lower()


@pytest.mark.parametrize("outcome", ["success", "failure", "interrupt"])
def test_snapshot_cleanup_runs_after_success_failure_and_interrupt(monkeypatch, capsys, outcome):
    _set_clean_environment(monkeypatch)

    class Snapshot:
        path = Path("snapshot-path-for-unit-test")
        fingerprint = "a" * 64
        cleanup_calls = 0
        retain_for_active_child = False

        def cleanup(self):
            self.cleanup_calls += 1

    snapshot = Snapshot()
    context = _context(snapshot)
    monkeypatch.setattr(runner, "_new_context", lambda _expected: context)
    monkeypatch.setattr(
        runner,
        "_failure_revision",
        lambda *_args: runner._RevisionObservation(True, "UNEXPECTED", ("e12f4a8c9d71",)),
    )

    def execute(*_args):
        if outcome == "failure":
            raise runner.MigrationExecutionError("FAILED")
        if outcome == "interrupt":
            raise KeyboardInterrupt

    monkeypatch.setattr(runner, "_run_alembic_upgrade", execute)
    monkeypatch.setattr(runner, "_inspect_final_state", lambda *_args: None)
    if outcome == "success":
        runner.run(EXPECTED)
    else:
        with pytest.raises(runner.MigrationPreflightError):
            runner.run(EXPECTED)
    assert snapshot.cleanup_calls == 1
    if outcome != "success":
        assert "DATABASE_STATE=UNKNOWN" in capsys.readouterr().err


def test_snapshot_cleanup_failure_prevents_success_report(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)

    class Snapshot:
        path = Path("snapshot-path-for-unit-test")
        fingerprint = "a" * 64
        retain_for_active_child = False

        def cleanup(self):
            raise OSError("private path marker")

    context = _context(Snapshot())
    monkeypatch.setattr(runner, "_new_context", lambda _expected: context)
    monkeypatch.setattr(runner, "_run_alembic_upgrade", lambda *_args: None)
    monkeypatch.setattr(runner, "_inspect_final_state", lambda *_args: None)
    with pytest.raises(runner.MigrationPreflightError) as error:
        runner.run(EXPECTED)
    output = capsys.readouterr().err
    assert "CA_SNAPSHOT_CLEANUP=FAILED" in output
    assert "MIGRATION_STATUS=COMPLETED" not in output
    assert "private path marker" not in str(error.value) + output


def test_snapshot_is_retained_if_interrupted_child_cannot_be_stopped(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)

    class Snapshot:
        path = Path("snapshot-path-for-unit-test")
        fingerprint = "a" * 64
        cleanup_calls = 0
        retain_for_active_child = False

        def cleanup(self):
            self.cleanup_calls += 1

    snapshot = Snapshot()
    context = _context(snapshot)
    monkeypatch.setattr(runner, "_new_context", lambda _expected: context)

    def active_child(*_args):
        snapshot.retain_for_active_child = True
        raise runner.MigrationExecutionError("INTERRUPTED", child_stopped=False)

    monkeypatch.setattr(runner, "_run_alembic_upgrade", active_child)
    with pytest.raises(runner.MigrationPreflightError):
        runner.run(EXPECTED)
    output = capsys.readouterr().err
    assert snapshot.cleanup_calls == 0
    assert "REVISION_QUERY=SKIPPED" in output
    assert "CA_SNAPSHOT_CLEANUP=DEFERRED_ACTIVE_CHILD=YES" in output


def test_unexpected_exception_during_migration_is_failed_and_inspected(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    context = _context()
    calls = []
    monkeypatch.setattr(runner, "_new_context", lambda _expected: context)
    monkeypatch.setattr(runner, "_run_alembic_upgrade", lambda *_args: (_ for _ in ()).throw(RuntimeError(MARKER)))
    monkeypatch.setattr(
        runner,
        "_failure_revision",
        lambda *_args: calls.append("inspect") or runner._RevisionObservation(True, "UNEXPECTED", ("e12f4a8c9d71",)),
    )
    with pytest.raises(runner.MigrationPreflightError) as error:
        runner.run(EXPECTED)
    output = capsys.readouterr().err
    assert calls == ["inspect"]
    assert "MIGRATION_STATUS=FAILED" in output
    assert "DATABASE_STATE=UNKNOWN" in output
    assert MARKER not in str(error.value) + output


def test_run_sanitizes_database_exception_during_preflight(monkeypatch, capsys):
    monkeypatch.setattr(runner, "_new_context", lambda _expected: (_ for _ in ()).throw(RuntimeError(MARKER)))
    with pytest.raises(runner.MigrationPreflightError) as error:
        runner.run(EXPECTED)
    assert MARKER not in str(error.value)
    assert error.value.__cause__ is None
    captured = capsys.readouterr()
    assert MARKER not in captured.out + captured.err


def test_preflight_failure_never_runs_migration(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "_new_context", lambda _expected: (_ for _ in ()).throw(runner.MigrationPreflightError("blocked")))
    monkeypatch.setattr(runner, "_run_alembic_upgrade", lambda *_args: calls.append("upgrade"))
    with pytest.raises(runner.MigrationPreflightError):
        runner.run(EXPECTED)
    assert calls == []


def test_run_successfully_orchestrates_preflight_migration_and_final_check(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    _install_mock_preflight(monkeypatch, (EXPECTED.database, EXPECTED.port, True), [], set())
    calls = []
    monkeypatch.setattr(runner, "_run_alembic_upgrade", lambda context, _expected: calls.append(context))
    monkeypatch.setattr(runner, "_inspect_final_state", lambda context, _expected: calls.append(context))
    runner.run(EXPECTED)
    assert len(calls) == 2
    assert calls[0] is calls[1]
    assert "MIGRATION_STATUS=COMPLETED" in capsys.readouterr().out


def test_preflight_only_uses_mocked_read_queries_and_never_starts_migration(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    statements = []

    class Result:
        def one(self):
            return (EXPECTED.database, EXPECTED.port)

        def scalar_one(self):
            return None

    class Pgconn:
        ssl_in_use = True

    class DriverConnection:
        pgconn = Pgconn()

    class PoolConnection:
        driver_connection = DriverConnection()

    class Connection:
        connection = PoolConnection()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, statement):
            statements.append(str(statement).strip())
            return Result()

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            pass

    class Script:
        @staticmethod
        def get_heads():
            return [runner.EXPECTED_FINAL_REVISION]

    monkeypatch.setattr(runner.ScriptDirectory, "from_config", lambda _config: Script())
    monkeypatch.setattr(runner, "_revision_chain", lambda _script: frozenset({runner.EXPECTED_FINAL_REVISION}))
    monkeypatch.setattr(runner, "create_engine", lambda *_args, **_kwargs: Engine())
    monkeypatch.setattr(runner, "inspect", lambda _connection: type("Inspector", (), {"get_table_names": lambda self, schema: set()})())
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *_args, **_kwargs: pytest.fail("migration subprocess invoked"))

    runner.preflight_only(EXPECTED)
    output = capsys.readouterr().out
    assert "PREFLIGHT_STATUS=PASS LIBPQ_VERSION=180004 CURRENT_REVISION=base MIGRATION_ELIGIBLE=YES" in output
    assert statements
    assert all(statement.lstrip().upper().startswith("SELECT") for statement in statements)


def test_main_preflight_only_dispatches_without_calling_migration_runner(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    _install_mock_preflight(monkeypatch, (EXPECTED.database, EXPECTED.port, True), [], set())
    monkeypatch.setattr(runner, "run", lambda *_args: pytest.fail("migration runner invoked"))
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *_args, **_kwargs: pytest.fail("migration subprocess invoked"))
    result = runner.main(
        [
            "--expected-host", EXPECTED.hostname,
            "--expected-database", EXPECTED.database,
            "--expected-port", str(EXPECTED.port),
            "--preflight-only",
        ]
    )
    assert result == 0
    assert "MIGRATION_ELIGIBLE=YES" in capsys.readouterr().out


def test_tls_connectivity_only_executes_select_one_under_verify_full(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    monkeypatch.setattr(runner, "_get_libpq_version", lambda: 180004)
    statements = []
    captured = {}

    class Result:
        def scalar_one(self):
            return 1

    class Pgconn:
        ssl_in_use = True

    class DriverConnection:
        pgconn = Pgconn()

    class PoolConnection:
        driver_connection = DriverConnection()

    class Connection:
        connection = PoolConnection()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, statement):
            statements.append(str(statement).strip())
            return Result()

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            pass

    def create_engine(url, **kwargs):
        captured.update(url=url, kwargs=kwargs)
        return Engine()

    monkeypatch.setattr(runner, "create_engine", create_engine)
    monkeypatch.setattr(
        runner.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("migration subprocess invoked"),
    )

    runner.tls_connectivity_only(EXPECTED)

    assert statements == ["SELECT 1"]
    assert captured["url"].query["sslmode"] == "verify-full"
    assert captured["kwargs"]["connect_args"]["sslrootcert"] == "system"
    assert capsys.readouterr().out.strip() == "TLS_CONNECTIVITY=PASS TLS=VERIFY_FULL SELECT_1=PASS"


def test_active_psycopg_libpq_exposes_ssl_in_use_property():
    assert hasattr(psycopg.pq.PGconn, "ssl_in_use")


def test_main_dispatches_tls_connectivity_only_without_migration(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    calls = []
    monkeypatch.setattr(
        runner,
        "tls_connectivity_only",
        lambda expected: (calls.append(expected), print("TLS_CONNECTIVITY=PASS TLS=VERIFY_FULL SELECT_1=PASS")),
    )
    monkeypatch.setattr(runner, "run", lambda *_args: pytest.fail("migration runner invoked"))
    monkeypatch.setattr(
        runner.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("migration subprocess invoked"),
    )

    result = runner.main(
        [
            "--expected-host", EXPECTED.hostname,
            "--expected-database", EXPECTED.database,
            "--expected-port", str(EXPECTED.port),
            "--tls-connectivity-only",
        ]
    )

    assert result == 0
    assert calls == [EXPECTED]
    assert "TLS_CONNECTIVITY=PASS" in capsys.readouterr().out


def test_tls_connectivity_only_uses_and_cleans_pinned_ca_snapshot(monkeypatch, tmp_path):
    _set_clean_environment(monkeypatch)
    monkeypatch.setattr(runner, "_get_libpq_version", lambda: 180004)
    bundle_path = tmp_path / "test-ca.pem"
    pin, _ = _ca_bundle(bundle_path)
    monkeypatch.setenv("PGSSLROOTCERT", str(bundle_path))
    monkeypatch.setenv(runner.CA_FINGERPRINT_ENV, pin)
    observed = {}

    class Result:
        def scalar_one(self):
            return 1

    class Pgconn:
        ssl_in_use = True

    class DriverConnection:
        pgconn = Pgconn()

    class PoolConnection:
        driver_connection = DriverConnection()

    class Connection:
        connection = PoolConnection()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, statement):
            observed["statement"] = str(statement).strip()
            observed["snapshot_exists_during_query"] = Path(observed["snapshot_path"]).is_file()
            return Result()

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            pass

    def create_engine(url, **kwargs):
        observed["sslmode"] = url.query["sslmode"]
        observed["snapshot_path"] = kwargs["connect_args"]["sslrootcert"]
        observed["snapshot_pin"] = hashlib.sha256(Path(observed["snapshot_path"]).read_bytes()).hexdigest()
        return Engine()

    monkeypatch.setattr(runner, "create_engine", create_engine)
    runner.tls_connectivity_only(EXPECTED)

    assert observed["statement"] == "SELECT 1"
    assert observed["snapshot_exists_during_query"] is True
    assert observed["snapshot_pin"] == pin
    assert observed["sslmode"] == "verify-full"
    assert not Path(observed["snapshot_path"]).exists()


def test_main_tls_connectivity_only_sanitizes_connection_failure(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    monkeypatch.setattr(runner, "_get_libpq_version", lambda: 180004)
    monkeypatch.setattr(
        runner,
        "create_engine",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            psycopg.OperationalError(f"SSL certificate verify failed: {MARKER}")
        ),
    )
    monkeypatch.setattr(
        runner.subprocess,
        "Popen",
        lambda *_args, **_kwargs: pytest.fail("migration subprocess invoked"),
    )

    result = runner.main(
        [
            "--expected-host", EXPECTED.hostname,
            "--expected-database", EXPECTED.database,
            "--expected-port", str(EXPECTED.port),
            "--tls-connectivity-only",
            "--diagnostic-details",
        ]
    )

    output = capsys.readouterr()
    assert result == 1
    assert output.err.strip() == (
        "PREFLIGHT_STATUS=FAIL CATEGORY=TLS_CONNECTION SUBCATEGORY=TLS_CERTIFICATE_VERIFICATION "
        "EXCEPTION_CLASSES=PSYCOPG_OPERATIONAL_ERROR SQLSTATE=NONE"
    )
    assert MARKER not in output.out + output.err


@pytest.mark.parametrize(
    "url",
    [
        VALID_URL.replace("ep-safe", "ep-other"),
        VALID_URL.replace("twiggy_prod", "other_prod"),
        VALID_URL.replace(":5432/", ":5433/"),
    ],
)
def test_preflight_only_rejects_wrong_target_before_connection(monkeypatch, url):
    _set_clean_environment(monkeypatch, url)
    connection_attempts = []
    monkeypatch.setattr(runner, "create_engine", lambda *_args, **_kwargs: connection_attempts.append(True))
    with pytest.raises(runner.MigrationPreflightError):
        runner.preflight_only(EXPECTED)
    assert connection_attempts == []


@pytest.mark.parametrize(
    ("identity", "heads", "tables", "category"),
    [
        ((EXPECTED.database, EXPECTED.port, False), [], set(), "TLS_CONNECTION"),
        ((EXPECTED.database, EXPECTED.port, True), ["newrevision123"], set(), "DATABASE_REVISION"),
        ((EXPECTED.database, EXPECTED.port, True), ["rev_one", "rev_two"], set(), "DATABASE_REVISION"),
    ],
)
def test_preflight_only_rejects_tls_or_revision_failures_before_success_output(
    monkeypatch, capsys, identity, heads, tables, category
):
    _set_clean_environment(monkeypatch)
    _install_mock_preflight(monkeypatch, identity, heads, tables)
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *_args, **_kwargs: pytest.fail("migration subprocess invoked"))
    with pytest.raises(runner.PreflightDiagnosticError) as raised:
        runner.preflight_only(EXPECTED)
    assert raised.value.category == category
    assert "PREFLIGHT_STATUS=PASS" not in capsys.readouterr().out


def test_preflight_only_reports_recognized_revision(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    _install_mock_preflight(
        monkeypatch,
        (EXPECTED.database, EXPECTED.port, True),
        ["e12f4a8c9d71"],
        {"users"},
    )
    runner.preflight_only(EXPECTED)
    assert "CURRENT_REVISION=e12f4a8c9d71 MIGRATION_ELIGIBLE=YES" in capsys.readouterr().out


def test_read_tls_identity_uses_client_state_when_neon_server_view_is_unencrypted():
    statements = []

    class Result:
        def one(self):
            return EXPECTED.database, EXPECTED.port

    class Pgconn:
        ssl_in_use = True

    class DriverConnection:
        pgconn = Pgconn()

    class PoolConnection:
        driver_connection = DriverConnection()

    class Connection:
        # Neon documents that pg_stat_ssl on the compute-side backend can be
        # false because TLS terminates at the proxy. The runner must use the
        # client's libpq connection state instead.
        server_side_ssl = False
        connection = PoolConnection()

        def execute(self, statement):
            statements.append(str(statement).strip())
            return Result()

    identity = runner._read_tls_identity(Connection())

    assert identity == (EXPECTED.database, EXPECTED.port, True)
    assert statements == ["SELECT current_database(), inet_server_port()"]
    assert all("pg_stat_ssl" not in statement for statement in statements)


def test_read_tls_identity_reports_inactive_client_tls():
    class Result:
        def one(self):
            return EXPECTED.database, EXPECTED.port

    class Pgconn:
        ssl_in_use = False

    class DriverConnection:
        pgconn = Pgconn()

    class PoolConnection:
        driver_connection = DriverConnection()

    class Connection:
        connection = PoolConnection()

        def execute(self, _statement):
            return Result()

    assert runner._read_tls_identity(Connection()) == (EXPECTED.database, EXPECTED.port, False)


def test_client_tls_probe_failure_is_sanitized():
    class DriverConnection:
        @property
        def pgconn(self):
            raise RuntimeError(MARKER)

    class PoolConnection:
        driver_connection = DriverConnection()

    class Connection:
        connection = PoolConnection()

    with pytest.raises(runner.PreflightDiagnosticError) as raised:
        runner._client_tls_active(Connection())

    assert raised.value.category == "TLS_CONNECTION"
    assert raised.value.subcategory == "TLS_NOT_ACTIVE"
    assert MARKER not in str(raised.value)


def test_preflight_only_sanitizes_database_exceptions(monkeypatch, capsys):
    monkeypatch.setattr(
        runner,
        "_new_context",
        lambda _expected: (_ for _ in ()).throw(RuntimeError(MARKER)),
    )
    with pytest.raises(runner.MigrationPreflightError) as error:
        runner.preflight_only(EXPECTED)
    output = capsys.readouterr()
    assert MARKER not in str(error.value) + output.out + output.err


def test_psycopg_client_error_sqlstate_and_diagnostics_are_absent_without_server_result():
    error = psycopg.OperationalError(MARKER)
    assert runner._safe_sqlstate_for_exception(error) is None
    assert error.diag.sqlstate is None
    assert runner._safe_exception_class_labels(error) == ("PSYCOPG_OPERATIONAL_ERROR",)


def test_safe_sqlstate_reads_only_allowlisted_diag_sqlstate():
    class Diagnostic:
        sqlstate = "28P01"

        @property
        def message_primary(self):
            raise AssertionError("raw diagnostic message must not be accessed")

    class ServerError(Exception):
        sqlstate = None
        diag = Diagnostic()

    error = ServerError(MARKER)
    assert runner._safe_sqlstate_for_exception(error) == "28P01"
    assert runner._safe_exception_class_labels(error) == ()


@pytest.mark.parametrize(
    ("native_error", "subcategory"),
    [
        ("certificate verify failed: unable to get local issuer certificate", "TLS_CA_CHAIN_UNTRUSTED"),
        ("certificate verify failed: self-signed certificate in certificate chain", "TLS_CA_CHAIN_UNTRUSTED"),
        ("certificate verify failed: certificate has expired", "TLS_CERT_EXPIRED"),
        ("certificate verify failed: certificate is not yet valid", "TLS_CERT_NOT_YET_VALID"),
        ("server certificate does not match host name", "TLS_HOSTNAME_MISMATCH"),
        ("certificate verify failed: unspecified verify failure", "TLS_CERTIFICATE_VERIFICATION"),
    ],
)
def test_classifier_reads_native_pgconn_error_privately(native_error, subcategory):
    error = psycopg.OperationalError("certificate verify failed")

    class NativeConnection:
        def get_error_message(self):
            return f"{native_error}: {MARKER}"

    error._pgconn = NativeConnection()
    category, actual_subcategory = runner._safe_connection_diagnostic(error)
    assert category == "TLS_CONNECTION"
    assert actual_subcategory == subcategory
    diagnostic = runner._preflight_connection_error(error)
    assert MARKER not in str(diagnostic)


def test_exception_diagnostic_metadata_rejects_unallowlisted_values():
    class CredentialBearingException(Exception):
        __module__ = "untrusted.module"

    error = CredentialBearingException(MARKER)
    diagnostic = runner.PreflightDiagnosticError(
        "TLS_CONNECTION",
        "TLS_CERTIFICATE_VERIFICATION",
        safe_exception_classes=runner._safe_exception_class_labels(error) + (MARKER,),
        safe_sqlstate=MARKER,
    )
    assert diagnostic.safe_exception_classes == ()
    assert diagnostic.safe_sqlstate is None
    assert MARKER not in str(diagnostic)


def test_opt_in_cli_reports_only_safe_exception_labels_sqlstate_and_category(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)

    def fail_preflight(_expected):
        raise runner._preflight_connection_error(
            psycopg.OperationalError(f"certificate verify failed: {MARKER}")
        )

    monkeypatch.setattr(runner, "preflight_only", fail_preflight)
    result = runner.main(
        [
            "--expected-host", EXPECTED.hostname,
            "--expected-database", EXPECTED.database,
            "--expected-port", str(EXPECTED.port),
            "--preflight-only",
            "--diagnostic-details",
        ]
    )
    output = capsys.readouterr()
    assert result == 1
    assert output.err.strip() == (
        "PREFLIGHT_STATUS=FAIL CATEGORY=TLS_CONNECTION SUBCATEGORY=TLS_CERTIFICATE_VERIFICATION "
        "EXCEPTION_CLASSES=PSYCOPG_OPERATIONAL_ERROR SQLSTATE=NONE"
    )
    assert MARKER not in output.out + output.err


def test_opt_in_diagnostic_details_require_preflight_only(monkeypatch):
    _set_clean_environment(monkeypatch)
    with pytest.raises(SystemExit) as raised:
        runner.main(
            [
                "--expected-host", EXPECTED.hostname,
                "--expected-database", EXPECTED.database,
                "--expected-port", str(EXPECTED.port),
                "--diagnostic-details",
            ]
        )
    assert raised.value.code == 2


def test_preflight_only_cleans_ca_snapshot(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)

    class Snapshot:
        path = Path("snapshot-path-for-unit-test")
        fingerprint = "a" * 64
        retain_for_active_child = False
        cleanup_calls = 0

        def cleanup(self):
            self.cleanup_calls += 1

    snapshot = Snapshot()
    context = _context(snapshot)
    monkeypatch.setattr(runner, "_new_context", lambda _expected: context)
    runner.preflight_only(EXPECTED)
    assert snapshot.cleanup_calls == 1
    assert "PREFLIGHT_STATUS=PASS" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("error", "category", "subcategory"),
    [
        (type("AuthenticationFailure", (Exception,), {"sqlstate": "28P01"})(MARKER), "AUTHENTICATION", "AUTHENTICATION_REJECTED"),
        (type("ConnectionFailure", (Exception,), {"sqlstate": "08001"})(MARKER), "DATABASE_CONNECTION", "SERVER_CONNECTION_ERROR"),
        (ssl.SSLCertVerificationError(MARKER), "TLS_CONNECTION", "TLS_CERTIFICATE_VERIFICATION"),
        (ssl.SSLCertVerificationError(f"hostname mismatch: {MARKER}"), "TLS_CONNECTION", "TLS_HOSTNAME_MISMATCH"),
        (ssl.SSLError(f"certificate verify failed: {MARKER}"), "TLS_CONNECTION", "TLS_CERTIFICATE_VERIFICATION"),
        (ssl.SSLError(MARKER), "TLS_CONNECTION", "TLS_HANDSHAKE"),
        (psycopg.OperationalError(f"SSL certificate verify failed: {MARKER}"), "TLS_CONNECTION", "TLS_CERTIFICATE_VERIFICATION"),
        (psycopg.OperationalError(f"certificate verify failed: unable to get local issuer certificate: {MARKER}"), "TLS_CONNECTION", "TLS_CA_CHAIN_UNTRUSTED"),
        (psycopg.OperationalError(f"certificate does not match host name: {MARKER}"), "TLS_CONNECTION", "TLS_HOSTNAME_MISMATCH"),
        (psycopg.OperationalError(f"certificate has expired: {MARKER}"), "TLS_CONNECTION", "TLS_CERT_EXPIRED"),
        (psycopg.OperationalError(f"certificate is not yet valid: {MARKER}"), "TLS_CONNECTION", "TLS_CERT_NOT_YET_VALID"),
        (psycopg.OperationalError(f"certificate revoked: {MARKER}"), "TLS_CONNECTION", "TLS_CERT_REVOKED"),
        (psycopg.OperationalError(f"SSL SYSCALL error: EOF detected: {MARKER}"), "TLS_CONNECTION", "TLS_HANDSHAKE"),
        (psycopg.OperationalError(f"password authentication failed: {MARKER}"), "AUTHENTICATION", "AUTHENTICATION_REJECTED"),
        (socket.gaierror(socket.EAI_NONAME, MARKER), "DATABASE_CONNECTION", "DNS_RESOLUTION"),
        (psycopg.OperationalError(f"could not translate host name: {MARKER}"), "DATABASE_CONNECTION", "DNS_RESOLUTION"),
        (TimeoutError(MARKER), "DATABASE_CONNECTION", "TIMEOUT"),
        (psycopg.OperationalError(f"connection timeout expired: {MARKER}"), "DATABASE_CONNECTION", "TIMEOUT"),
        (ConnectionRefusedError(MARKER), "DATABASE_CONNECTION", "CONNECTION_REFUSED"),
        (psycopg.OperationalError(f"connection refused: {MARKER}"), "DATABASE_CONNECTION", "CONNECTION_REFUSED"),
        (OSError(errno.ENETUNREACH, MARKER), "DATABASE_CONNECTION", "NETWORK_UNREACHABLE"),
        (ConnectionResetError(MARKER), "DATABASE_CONNECTION", "CONNECTION_INTERRUPTED"),
        (psycopg.OperationalError(f"connection reset by peer: {MARKER}"), "DATABASE_CONNECTION", "CONNECTION_INTERRUPTED"),
        (psycopg.OperationalError(MARKER), "DATABASE_CONNECTION", "UNCLASSIFIED_CONNECTION"),
        (RuntimeError(f"SSL certificate verify failed: {MARKER}"), "DATABASE_CONNECTION", "UNCLASSIFIED_CONNECTION"),
    ],
)
def test_new_context_classifies_connection_failures_without_leaking_details(
    monkeypatch, error, category, subcategory
):
    _set_clean_environment(monkeypatch)
    _install_mock_preflight(monkeypatch, (EXPECTED.database, EXPECTED.port, True), [], set())
    monkeypatch.setattr(runner, "_get_libpq_version", lambda: 180004)
    monkeypatch.setattr(runner, "_create_ca_snapshot", lambda trust: (trust, None))

    class Engine:
        def connect(self):
            raise error

        def dispose(self):
            pass

    monkeypatch.setattr(runner, "create_engine", lambda *_args, **_kwargs: Engine())
    with pytest.raises(runner.PreflightDiagnosticError) as raised:
        runner._new_context(EXPECTED)
    assert raised.value.category == category
    assert raised.value.subcategory == subcategory
    assert MARKER not in str(raised.value)


def test_new_context_classifies_environment_override(monkeypatch):
    _set_clean_environment(monkeypatch)
    monkeypatch.setenv("PGHOST", "unexpected-host")
    with pytest.raises(runner.PreflightDiagnosticError) as raised:
        runner._new_context(EXPECTED)
    assert raised.value.category == "ENVIRONMENT"


def test_new_context_classifies_database_identity_mismatch(monkeypatch):
    _set_clean_environment(monkeypatch)
    _install_mock_preflight(monkeypatch, ("unexpected_database", EXPECTED.port, True), [], set())
    monkeypatch.setattr(runner, "_get_libpq_version", lambda: 180004)
    monkeypatch.setattr(runner, "_create_ca_snapshot", lambda trust: (trust, None))
    with pytest.raises(runner.PreflightDiagnosticError) as raised:
        runner._new_context(EXPECTED)
    assert raised.value.category == "DATABASE_IDENTITY"
    assert raised.value.subcategory == "DATABASE_NAME_MISMATCH"


def test_new_context_classifies_inactive_tls_separately(monkeypatch):
    _set_clean_environment(monkeypatch)
    _install_mock_preflight(monkeypatch, (EXPECTED.database, EXPECTED.port, False), [], set())
    monkeypatch.setattr(runner, "_get_libpq_version", lambda: 180004)
    monkeypatch.setattr(runner, "_create_ca_snapshot", lambda trust: (trust, None))
    with pytest.raises(runner.PreflightDiagnosticError) as raised:
        runner._new_context(EXPECTED)
    assert raised.value.category == "TLS_CONNECTION"
    assert raised.value.subcategory == "TLS_NOT_ACTIVE"


def test_cli_reports_tls_subcategory_without_driver_details(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)

    def fail_preflight(_expected):
        raise runner.PreflightDiagnosticError("TLS_CONNECTION", "TLS_CERTIFICATE_VERIFICATION")

    monkeypatch.setattr(runner, "preflight_only", fail_preflight)
    result = runner.main(
        [
            "--expected-host", EXPECTED.hostname,
            "--expected-database", EXPECTED.database,
            "--expected-port", str(EXPECTED.port),
            "--preflight-only",
        ]
    )
    output = capsys.readouterr()
    assert result == 1
    assert output.err.strip() == (
        "PREFLIGHT_STATUS=FAIL CATEGORY=TLS_CONNECTION "
        "SUBCATEGORY=TLS_CERTIFICATE_VERIFICATION"
    )
    assert MARKER not in output.out + output.err


@pytest.mark.parametrize(
    "category",
    ["AUTHENTICATION", "TLS_CONNECTION", "DATABASE_CONNECTION", "ENVIRONMENT", "DATABASE_IDENTITY"],
)
def test_cli_reports_only_preflight_category(monkeypatch, capsys, category):
    _set_clean_environment(monkeypatch)

    def fail_preflight(_expected):
        raise runner.PreflightDiagnosticError(category)

    monkeypatch.setattr(runner, "preflight_only", fail_preflight)
    result = runner.main(
        [
            "--expected-host", EXPECTED.hostname,
            "--expected-database", EXPECTED.database,
            "--expected-port", str(EXPECTED.port),
            "--preflight-only",
        ]
    )
    captured = capsys.readouterr()
    assert result == 1
    assert captured.err.strip() == f"PREFLIGHT_STATUS=FAIL CATEGORY={category}"
    assert MARKER not in captured.out + captured.err


@pytest.mark.parametrize(
    ("identity", "heads", "tables", "category"),
    [
        (("wrong_db", EXPECTED.port, True), [], set(), "DATABASE_IDENTITY"),
        ((EXPECTED.database, 51555, True), [], set(), "DATABASE_IDENTITY"),
        ((EXPECTED.database, EXPECTED.port, False), [], set(), "TLS_CONNECTION"),
        ((EXPECTED.database, EXPECTED.port, True), ["unknown"], set(), "DATABASE_REVISION"),
        ((EXPECTED.database, EXPECTED.port, True), [], {"users"}, "DATABASE_SCHEMA"),
    ],
)
def test_preflight_safety_failures_never_execute_migration(monkeypatch, identity, heads, tables, category):
    _set_clean_environment(monkeypatch)
    _install_mock_preflight(monkeypatch, identity, heads, tables)
    calls = []
    monkeypatch.setattr(runner, "_run_alembic_upgrade", lambda *_args: calls.append("upgrade"))
    with pytest.raises(runner.PreflightDiagnosticError) as raised:
        runner.run(EXPECTED)
    assert raised.value.category == category
    assert calls == []


def test_run_failure_revision_inspection_failure_is_sanitized(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    context = _context()
    monkeypatch.setattr(runner, "_new_context", lambda _expected: context)
    monkeypatch.setattr(runner, "_run_alembic_upgrade", lambda *_args: (_ for _ in ()).throw(runner.MigrationExecutionError("INTERRUPTED")))
    monkeypatch.setattr(runner, "_failure_revision", lambda *_args: runner._RevisionObservation(False, "UNKNOWN"))
    with pytest.raises(runner.MigrationPreflightError):
        runner.run(EXPECTED)
    output = capsys.readouterr().err
    assert "MIGRATION_STATUS=INTERRUPTED" in output
    assert "REVISION_QUERY=FAILED REVISION_STATUS=UNKNOWN OBSERVED_REVISIONS=unknown" in output
    assert MARKER not in output


def test_final_target_mismatch_fails_after_upgrade_and_does_not_report_success(monkeypatch, capsys):
    _set_clean_environment(monkeypatch)
    context = _context()
    calls = []
    monkeypatch.setattr(runner, "_new_context", lambda _expected: context)
    monkeypatch.setattr(runner, "_run_alembic_upgrade", lambda *_args: calls.append("upgrade"))
    monkeypatch.setattr(runner, "_inspect_final_state", lambda *_args: (_ for _ in ()).throw(runner.MigrationPreflightError("target mismatch")))
    monkeypatch.setattr(runner, "_failure_revision", lambda *_args: runner._RevisionObservation(True, "UNEXPECTED", ("e12f4a8c9d71",)))
    with pytest.raises(runner.MigrationPreflightError):
        runner.run(EXPECTED)
    assert calls == ["upgrade"]
    output = capsys.readouterr().err
    assert "MIGRATION_STATUS=FAILED" in output
    assert "MIGRATION_STATUS=COMPLETED" not in output


def test_final_verification_uses_context_target_and_rejects_wrong_live_identity(monkeypatch):
    _set_clean_environment(monkeypatch)
    context = _context()
    seen = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class Engine:
        def connect(self):
            return Connection()

        def dispose(self):
            pass

    def engine_for(url, trust):
        seen.append((url, trust))
        return Engine()

    monkeypatch.setattr(runner, "_engine_for", engine_for)
    monkeypatch.setattr(runner, "_read_tls_identity", lambda _connection: ("wrong_db", EXPECTED.port, True))
    with pytest.raises(runner.MigrationPreflightError, match="database name"):
        runner._inspect_final_state(context, EXPECTED)
    assert seen == [(context.url, context.trust)]


def test_main_sanitizes_unexpected_exceptions_and_returns_nonzero(monkeypatch, capsys):
    monkeypatch.setattr(runner, "run", lambda _expected: (_ for _ in ()).throw(RuntimeError(MARKER)))
    result = runner.main(["--expected-host", EXPECTED.hostname, "--expected-database", EXPECTED.database, "--expected-port", "5432"])
    captured = capsys.readouterr()
    assert result == 1
    assert MARKER not in captured.out + captured.err
