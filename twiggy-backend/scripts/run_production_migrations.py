"""Run the manual, one-time Neon production migration after strict preflight.

Custom CA configuration uses PGSSLROOTCERT and TWIGGY_PGSSLROOTCERT_SHA256.
The latter is the SHA-256 fingerprint of the complete PEM bundle (hex only).
When no custom CA is supplied, libpq's system trust store is selected explicitly.
Custom bundles are copied into a private temporary directory: mode 0700/0600 on
POSIX, and an owner-only protected DACL on Windows. The snapshot protects the
validated bytes from other unprivileged local users; it does not protect
against malicious code running as the same user or an elevated administrator.
No credentials, connection URLs, CA contents, or CA paths are emitted.

The private execution context prevents accidental helper calls that skip the
orchestration preflight. Python privacy is not a security boundary against
malicious code running in this process.
"""
from __future__ import annotations

import argparse
import base64
import errno
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import stat
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import timezone
from pathlib import Path
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Callable, Mapping, Sequence, TypeVar
from urllib.parse import urlsplit

from alembic.config import Config
from alembic.script import ScriptDirectory
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import NameOID
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, make_url

ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_CONFIG = ROOT / "alembic.ini"
MIGRATIONS_DIR = ROOT / "migrations"
EXPECTED_FINAL_REVISION = "b19c0f82d4a6"
CA_DIAGNOSTIC_CERTIFICATE_INDICES = frozenset({6, 7, 8, 11, 36, 37})
EXPECTED_APPLICATION_TABLES = frozenset(
    {
        "users", "user_profiles", "refresh_tokens", "password_reset_tokens", "audit_logs",
        "restaurants", "dishes", "carts", "cart_items", "addresses", "orders", "order_items",
        "payments", "order_approvals", "order_confirmations", "external_identities",
        "oauth_link_transactions", "conversation_sessions", "conversation_messages",
    }
)
ALLOWED_QUERY = "sslmode=verify-full"
CA_FINGERPRINT_ENV = "TWIGGY_PGSSLROOTCERT_SHA256"
_RENDER_SECRET_PREFIX = "/etc/secrets/"
_RENDER_SECRETS_ROOT = Path("/etc/secrets")
_T = TypeVar("_T")
_CONTEXT_SEAL = object()
_SAFE_SQLSTATES = frozenset(
    {
        "28000", "28P01", "08000", "08001", "08003", "08004", "08006", "08007", "08P01",
        "57P01", "57P02", "57P03",
    }
)
_SAFE_EXCEPTION_LABELS = frozenset(
    {
        "SSL_CERT_VERIFICATION_ERROR", "SSL_ERROR", "SOCKET_GAIERROR", "SOCKET_HERROR", "TIMEOUT_ERROR",
        "CONNECTION_REFUSED_ERROR", "CONNECTION_RESET_ERROR", "CONNECTION_ABORTED_ERROR", "BROKEN_PIPE_ERROR",
        "PSYCOPG_OPERATIONAL_ERROR", "PSYCOPG_INTERFACE_ERROR", "PSYCOPG_CONNECTION_TIMEOUT",
        "PSYCOPG_INVALID_PASSWORD", "PSYCOPG_INVALID_AUTHORIZATION", "SQLALCHEMY_OPERATIONAL_ERROR",
        "SQLALCHEMY_INTERFACE_ERROR",
    }
)


class MigrationPreflightError(RuntimeError):
    """A safe, sanitized preflight or verification failure."""


_CA_CONFIGURATION_CATEGORIES = frozenset(
    {
        "CA_PATH_INVALID",
        "CA_PIN_INVALID",
        "CA_PIN_MISMATCH",
        "CA_PEM_INVALID",
        "CA_PEM_ENCODING_INVALID",
        "CA_PEM_OUTSIDE_TEXT",
        "CA_PEM_NESTED_BEGIN",
        "CA_PEM_END_INVALID",
        "CA_PEM_END_MISSING",
        "CA_PEM_EMPTY",
        "CA_PEM_CERT_PARSE_FAILED",
        "CA_PEM_COMMENT_IN_BLOCK",
        "CA_CERT_POLICY_INVALID",
        "CA_CONFIGURATION_UNEXPECTED",
    }
)


class _CaConfigurationError(MigrationPreflightError):
    """CA validation failure with an allowlisted diagnostic category."""

    def __init__(self, category: str, safe_message: str):
        if category not in _CA_CONFIGURATION_CATEGORIES:
            category = "CA_CONFIGURATION_UNEXPECTED"
        self.category = category
        # Callers pass constant text only; paths, pins, and raw errors are not
        # included in this exception and are never emitted by the CLI.
        super().__init__(safe_message)


class PreflightDiagnosticError(MigrationPreflightError):
    """A failure represented only by allowlisted diagnostic labels."""

    def __init__(
        self,
        category: str,
        subcategory: str | None = None,
        *,
        safe_exception_classes: Sequence[str] = (),
        safe_sqlstate: str | None = None,
    ):
        allowed_subcategories = {
            "AUTHENTICATION": {"AUTHENTICATION_REJECTED"},
            "TLS_CONFIGURATION": _CA_CONFIGURATION_CATEGORIES,
            "TLS_CONNECTION": {
                "TLS_CERTIFICATE_VERIFICATION", "TLS_CA_CHAIN_UNTRUSTED", "TLS_HOSTNAME_MISMATCH",
                "TLS_CERT_EXPIRED", "TLS_CERT_NOT_YET_VALID", "TLS_CERT_REVOKED", "TLS_HANDSHAKE",
                "TLS_NOT_ACTIVE",
            },
            "DATABASE_CONNECTION": {
                "DNS_RESOLUTION", "TIMEOUT", "CONNECTION_REFUSED", "NETWORK_UNREACHABLE",
                "CONNECTION_INTERRUPTED", "SERVER_CONNECTION_ERROR", "UNCLASSIFIED_CONNECTION",
            },
            "DATABASE_IDENTITY": {"DATABASE_NAME_MISMATCH", "DATABASE_PORT_MISMATCH"},
        }
        if category not in {
            "ENVIRONMENT",
            "TARGET_CONFIGURATION",
            "TLS_CONFIGURATION",
            "LIBPQ_RUNTIME",
            "MIGRATION_GRAPH",
            "AUTHENTICATION",
            "TLS_CONNECTION",
            "DATABASE_CONNECTION",
            "DATABASE_IDENTITY",
            "DATABASE_REVISION",
            "DATABASE_SCHEMA",
            "CA_SNAPSHOT",
            "PREFLIGHT_INTERNAL",
        }:
            category = "PREFLIGHT_INTERNAL"
            subcategory = None
        if subcategory not in allowed_subcategories.get(category, set()):
            subcategory = None
        self.category = category
        self.subcategory = subcategory
        self.safe_exception_classes = tuple(
            label for label in safe_exception_classes if label in _SAFE_EXCEPTION_LABELS
        )
        self.safe_sqlstate = (
            safe_sqlstate if isinstance(safe_sqlstate, str) and safe_sqlstate in _SAFE_SQLSTATES else None
        )
        super().__init__("Read-only production migration preflight failed")


class MigrationExecutionError(RuntimeError):
    def __init__(self, status: str, *, child_stopped: bool = True):
        self.status = status
        self.child_stopped = child_stopped
        super().__init__(f"Migration execution {status.lower()}; database state requires inspection")


@dataclass(frozen=True)
class ExpectedTarget:
    hostname: str
    database: str
    port: int


@dataclass(frozen=True)
class _TrustConfig:
    mode: str  # "system" or "custom"
    rootcert: str
    fingerprint: str | None
    source_path: str | None = None


@dataclass
class _CaSnapshot:
    directory: Path
    path: Path
    fingerprint: str
    cleaned: bool = False
    retain_for_active_child: bool = False

    def verify(self) -> None:
        try:
            info = self.path.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                raise MigrationPreflightError("CA snapshot is not a regular file")
            if getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
                raise MigrationPreflightError("CA snapshot path is not a regular file")
            contents = self.path.read_bytes()
        except MigrationPreflightError:
            raise
        except OSError:
            raise MigrationPreflightError("CA snapshot is unavailable") from None
        if not hmac.compare_digest(hashlib.sha256(contents).hexdigest(), self.fingerprint):
            raise MigrationPreflightError("CA snapshot fingerprint changed")

    def cleanup(self) -> None:
        if self.cleaned:
            return
        try:
            info = self.directory.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(
                stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400
            ):
                raise OSError
            shutil.rmtree(self.directory)
        except OSError:
            raise MigrationPreflightError("Private CA snapshot cleanup failed") from None
        self.cleaned = True


@dataclass(frozen=True)
class _ValidatedExecutionContext:
    target: ExpectedTarget
    raw_url: str
    url: URL
    trust: _TrustConfig
    child_environment: Mapping[str, str]
    known_revisions: frozenset[str]
    current_revision: str | None
    libpq_version: int
    seal: object
    source_ca_value: str | None
    source_ca_fingerprint: str | None
    snapshot: _CaSnapshot | None


@dataclass(frozen=True)
class _RevisionObservation:
    query_succeeded: bool
    category: str
    values: tuple[str, ...] = ()


def _safe_url(raw_url: str | None) -> URL:
    if not isinstance(raw_url, str) or not raw_url:
        raise MigrationPreflightError("ALEMBIC_DATABASE_URL is missing")
    try:
        if any(ord(ch) < 0x20 or ch.isspace() for ch in raw_url):
            raise ValueError
        split = urlsplit(raw_url)
        if split.fragment:
            raise MigrationPreflightError("Connection URL fragments are not allowed")
        if split.scheme.lower() != "postgresql+psycopg":
            raise ValueError
        if split.query != ALLOWED_QUERY:
            raise MigrationPreflightError("Connection URL must use exactly sslmode=verify-full")
        if split.netloc.count("@") != 1 or not split.username or split.password is None:
            raise MigrationPreflightError("Connection URL user information is malformed or ambiguous")
        userinfo = split.netloc.rsplit("@", 1)[0]
        if userinfo.count(":") != 1:
            raise MigrationPreflightError("Connection URL user information is malformed or ambiguous")
        if re.search(r"%(?![0-9A-Fa-f]{2})", raw_url):
            raise MigrationPreflightError("Connection URL contains malformed percent encoding")
        # The query is intentionally compared byte-for-byte above. This rejects
        # percent-encoded keys/values, duplicates, overrides, and extra options.
        parsed = make_url(raw_url)
        if parsed.host is None or parsed.database is None or parsed.port is None:
            raise ValueError
        return parsed
    except MigrationPreflightError:
        raise
    except Exception:
        raise MigrationPreflightError("ALEMBIC_DATABASE_URL is not a valid PostgreSQL URL") from None


def validate_target_url(raw_url: str | None, expected: ExpectedTarget) -> URL:
    url = _safe_url(raw_url)
    host = (url.host or "").lower()
    wanted = expected.hostname.lower()
    try:
        address = ipaddress.ip_address(host.strip("[]"))
        is_local = address.is_loopback or address.is_unspecified or address.is_link_local
    except ValueError:
        is_local = host == "localhost" or host.endswith(".localhost")
    if is_local:
        raise MigrationPreflightError("Local database targets are not allowed")
    if host != wanted:
        raise MigrationPreflightError("Database hostname does not match the expected target")
    if url.database != expected.database:
        raise MigrationPreflightError("Database name does not match the expected target")
    if url.port != expected.port:
        raise MigrationPreflightError("Database port does not match the expected target")
    if url.port in {51555, 51556}:
        raise MigrationPreflightError("Reserved local PostgreSQL ports are not allowed")
    if expected.database.lower() in {"twiggy", "twiggy_test", "twiggy_staging"} or "test" in expected.database.lower() or "staging" in expected.database.lower():
        raise MigrationPreflightError("Non-production database targets are not allowed")
    if not expected.hostname.lower().endswith(".neon.tech"):
        raise MigrationPreflightError("Expected database hostname must be a Neon hostname")
    if not url.username or url.password in (None, ""):
        raise MigrationPreflightError("Database credentials are required")
    return url


def _reject_link_components(path: Path) -> None:
    # Reject symlinks and Windows reparse points in every path component.
    current = Path(path.anchor)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    for component in path.parts[1:]:
        current = current / component
        try:
            info = current.lstat()
        except OSError:
            raise MigrationPreflightError("Configured CA bundle is not accessible") from None
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & reparse_flag:
            raise MigrationPreflightError("Symlinked CA bundle paths are not allowed")


def _render_secret_filename(path_value: str) -> str | None:
    """Recognize only Render's documented, one-level secret-file path."""
    if not isinstance(path_value, str) or not path_value.startswith(_RENDER_SECRET_PREFIX):
        return None
    parsed = PurePosixPath(path_value)
    if parsed.as_posix() != path_value or len(parsed.parts) != 4:
        return None
    if parsed.parts[:3] != ("/", "etc", "secrets"):
        return None
    filename = parsed.parts[3]
    if filename in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}", filename):
        return None
    return filename


def _resolve_ca_bundle_path(path_value: str) -> Path:
    """Resolve a CA file, allowing only Render's in-root secret-file links.

    Ordinary configured paths retain the existing no-symlink rule. The single
    Render path form `/etc/secrets/<filename>` may resolve through a managed
    link only when its strict resolution remains inside `/etc/secrets`.
    """
    render_filename = _render_secret_filename(path_value)
    if render_filename is not None:
        try:
            root = _RENDER_SECRETS_ROOT
            _reject_link_components(root)
            resolved_root = root.resolve(strict=True)
            if not resolved_root.is_dir():
                raise OSError
            resolved = (root / render_filename).resolve(strict=True)
            resolved.relative_to(resolved_root)
            return resolved
        except Exception:
            raise _CaConfigurationError("CA_PATH_INVALID", "Configured Render CA secret is not accessible") from None
    if isinstance(path_value, str) and (
        path_value == "/etc/secrets" or path_value.startswith(_RENDER_SECRET_PREFIX)
    ):
        raise _CaConfigurationError("CA_PATH_INVALID", "Configured Render CA secret path is invalid")

    try:
        path = Path(path_value)
    except Exception:
        raise _CaConfigurationError("CA_PATH_INVALID", "Configured CA bundle path is invalid") from None
    if not path.is_absolute():
        raise _CaConfigurationError("CA_PATH_INVALID", "PGSSLROOTCERT must be an absolute CA bundle path")
    try:
        _reject_link_components(path)
        return path.resolve(strict=True)
    except Exception:
        raise _CaConfigurationError(
            "CA_PATH_INVALID", "Symlinked or inaccessible CA bundle paths are not allowed"
        ) from None


@dataclass(frozen=True)
class _CaCertificateDiagnostic:
    index: int
    fingerprint_sha256: str
    subject_fields: tuple[str, ...]
    issuer_fields: tuple[str, ...]
    not_before: str
    not_after: str
    ca_status: str
    self_issued: bool
    key_usage: str
    serial_status: str
    mozilla_match: str


@dataclass(frozen=True)
class _PemDiagnosticReport:
    utf8_bom: bool
    crlf_count: int
    lf_count: int
    cr_count: int
    blank_lines: int
    comment_lines: int
    begin_markers: int
    end_markers: int
    structure_status: str
    certificate_parse_status: str
    rejected_lines: tuple[tuple[int, str, tuple[str, ...], str, str], ...]
    heading_underline_pairs: int
    heading_length_min: int | None
    heading_length_max: int | None
    underline_length_min: int | None
    underline_length_max: int | None
    underline_matches_count: int
    underline_exceeds_count: int
    underline_shorter_count: int
    all_rejected_lines_paired: bool
    matching_pair_line_numbers: tuple[tuple[int, int], ...]
    mismatched_pair_line_numbers: tuple[tuple[int, int], ...]
    standalone_label_line_numbers: tuple[int, ...]
    standalone_underline_line_numbers: tuple[int, ...]
    non_positive_serial_certificates: tuple[tuple[int, tuple[str, ...]], ...] = ()
    selected_certificate_diagnostics: tuple[_CaCertificateDiagnostic, ...] = ()


def _line_character_categories(line: bytes) -> tuple[str, ...]:
    categories: list[str] = []
    if b"\xef\xbb\xbf" in line:
        categories.append("UTF8_BOM")
    if b"\x00" in line:
        categories.append("NUL_BYTE")
    if any(value > 0x7F for value in line):
        categories.append("NON_ASCII")
    if any(value < 0x20 and value not in (0x09, 0x0A, 0x0D) for value in line):
        categories.append("CONTROL_BYTE")
    if line.lstrip().startswith(b"#"):
        categories.append("COMMENT")
    if line.strip() and not categories:
        categories.append("ASCII_TEXT")
    return tuple(categories or ("WHITESPACE",))


def _line_syntax_category(line: bytes) -> str:
    """Classify syntax shape only; never return or log line text."""
    value = line.strip().lstrip(b"\xef\xbb\xbf").strip()
    if not value:
        return "BLANK"
    if value.startswith(b"#"):
        return "COMMENT"
    lowered_bytes = value.lower()
    if lowered_bytes.startswith(b"subject=") or lowered_bytes.startswith(b"subject "):
        if b"=" in lowered_bytes.splitlines()[0]:
            return "PEM_METADATA_SUBJECT_EQUALS"
    if lowered_bytes.startswith(b"issuer=") or lowered_bytes.startswith(b"issuer "):
        if b"=" in lowered_bytes.splitlines()[0]:
            return "PEM_METADATA_ISSUER_EQUALS"
    if lowered_bytes in (b"bag attributes", b"bag attributes:"):
        return "PEM_METADATA_BAG_ATTRIBUTES"
    if lowered_bytes.startswith((b"friendlyname:", b"friendlyname=")):
        return "PEM_METADATA_FRIENDLY_NAME"
    if lowered_bytes.startswith((b"localkeyid:", b"localkeyid=")):
        return "PEM_METADATA_LOCAL_KEY_ID"
    if lowered_bytes in (b"key attributes", b"key attributes:"):
        return "PEM_METADATA_KEY_ATTRIBUTES"
    try:
        text_value = value.decode("ascii").casefold()
    except UnicodeDecodeError:
        if b":" in value and b"=" in value:
            return "NON_ASCII_COLON_AND_EQUALS"
        if b"=" in value:
            return "NON_ASCII_EQUALS_ONLY"
        if b":" in value:
            return "NON_ASCII_COLON_ONLY"
        return "NON_ASCII_TEXT"

    if re.match(
        r"^(certificate|data|version|serial number|signature algorithm|issuer|validity|"
        r"not before|not after|subject|subject public key info|x509v3 [a-z0-9 ._-]+|"
        r"authority information access|basic constraints|key usage|extended key usage|"
        r"subject key identifier|authority key identifier|certificate policies|"
        r"crl distribution points|netscape cert type)\s*:",
        text_value,
    ):
        return "OPENSSL_CERT_METADATA_FIELD"
    if ":" in text_value and "=" in text_value:
        return "UNKNOWN_COLON_AND_EQUALS"
    if "=" in text_value:
        return "UNKNOWN_EQUALS_ONLY"
    if ":" in text_value:
        return "UNKNOWN_COLON_ONLY"
    return "UNKNOWN_NO_DELIMITER"


def _line_position_category(line_number: int, marker_lines: Sequence[tuple[int, str]]) -> str:
    previous = [kind for number, kind in marker_lines if number < line_number]
    following = [kind for number, kind in marker_lines if number > line_number]
    previous_kind = previous[-1] if previous else None
    following_kind = following[0] if following else None
    if previous_kind == "END" and following_kind == "BEGIN":
        return "BETWEEN_CERTIFICATES"
    if previous_kind is None and following_kind == "BEGIN":
        return "BEFORE_FIRST_CERTIFICATE"
    if previous_kind == "END" and following_kind is None:
        return "AFTER_LAST_CERTIFICATE"
    if previous_kind == "BEGIN" and following_kind == "END":
        return "INSIDE_CERTIFICATE_BLOCK"
    if not previous and not following:
        return "NO_CERTIFICATE_MARKERS"
    return "OTHER_MARKER_POSITION"


def _line_safe_structure(line: bytes, position: str) -> str:
    """Return syntax-shape flags without exposing line text or metadata values."""
    value = line.strip().lstrip(b"\xef\xbb\xbf").strip()
    syntax = _line_syntax_category(value)
    recognized_prefixes = {
        "PEM_METADATA_SUBJECT_EQUALS": "SUBJECT_EQUALS",
        "PEM_METADATA_ISSUER_EQUALS": "ISSUER_EQUALS",
        "PEM_METADATA_BAG_ATTRIBUTES": "BAG_ATTRIBUTES",
        "PEM_METADATA_FRIENDLY_NAME": "FRIENDLY_NAME",
        "PEM_METADATA_LOCAL_KEY_ID": "LOCAL_KEY_ID",
        "PEM_METADATA_KEY_ATTRIBUTES": "KEY_ATTRIBUTES",
        "OPENSSL_CERT_METADATA_FIELD": "OPENSSL_METADATA_FIELD",
        "COMMENT": "COMMENT",
        "BLANK": "BLANK",
    }
    prefix = recognized_prefixes.get(syntax, "UNKNOWN")
    non_space = line.lstrip(b" \t")
    first = non_space[:1]
    if not first:
        leading = "EMPTY"
    elif first[0] > 0x7F:
        leading = "NON_ASCII"
    elif 65 <= first[0] <= 90 or 97 <= first[0] <= 122:
        leading = "LETTER"
    elif 48 <= first[0] <= 57:
        leading = "DIGIT"
    elif first == b"-":
        leading = "DASH"
    elif first == b"=":
        leading = "EQUALS"
    elif first == b":":
        leading = "COLON"
    else:
        leading = "OTHER_ASCII"

    punctuation = bytes(value for value in line if value in b"!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
    punctuation_set = set(punctuation)
    if not punctuation_set:
        punctuation_category = "NONE"
    elif punctuation_set == {ord("=")}:
        punctuation_category = "EQUALS_ONLY"
    elif punctuation_set == {ord(":")}:
        punctuation_category = "COLON_ONLY"
    elif punctuation_set == {ord("-")}:
        punctuation_category = "DASH_ONLY"
    elif ord("=") in punctuation_set:
        punctuation_category = "EQUALS_AND_OTHER"
    elif ord(":") in punctuation_set:
        punctuation_category = "COLON_AND_OTHER"
    else:
        punctuation_category = "OTHER_PUNCTUATION"

    has_leading_space = bool(line[:1] in (b" ", b"\t"))
    has_trailing_space = bool(line[-1:] in (b" ", b"\t"))
    inner = line.strip(b" \t")
    has_internal_space = b" " in inner or b"\t" in inner
    whitespace_parts = []
    if has_leading_space:
        whitespace_parts.append("LEADING")
    if has_internal_space:
        whitespace_parts.append("INTERNAL")
    if has_trailing_space:
        whitespace_parts.append("TRAILING")
    whitespace_pattern = "_AND_".join(whitespace_parts) if whitespace_parts else "NONE"

    byte_length = len(line)
    if byte_length == 0:
        length_bucket = "ZERO"
    elif byte_length <= 16:
        length_bucket = "1_16"
    elif byte_length <= 64:
        length_bucket = "17_64"
    elif byte_length <= 128:
        length_bucket = "65_128"
    else:
        length_bucket = "129_PLUS"

    resembles = prefix
    if prefix == "UNKNOWN":
        if b"=" in value and re.match(rb"^[A-Za-z][A-Za-z0-9_-]{0,40}\s*=", value):
            resembles = "GENERIC_KEY_VALUE_RECORD"
        elif b":" in value and re.match(rb"^[A-Za-z][A-Za-z0-9 _-]{0,40}\s*:", value):
            resembles = "GENERIC_LABEL_VALUE_RECORD"
        elif value and re.fullmatch(rb"[A-Za-z0-9][A-Za-z0-9 .,_-]{0,127}", value):
            resembles = "PLAIN_LABEL_SHAPE"
        else:
            resembles = "UNCLASSIFIED_TEXT"
    return (
        f"COLON={'YES' if b':' in value else 'NO'} "
        f"EQUALS={'YES' if b'=' in value else 'NO'} "
        f"RECOGNIZED_PREFIX={prefix} LEADING={leading} PUNCTUATION={punctuation_category} "
        f"WHITESPACE={whitespace_pattern} LENGTH={length_bucket} "
        f"BEGINS_DASH={'YES' if value.startswith(b'-') else 'NO'} "
        f"RESEMBLES={resembles} POSITION={position}"
    )


def _ca_bundle_label_length(line: bytes) -> int | None:
    """Return the code-point count for a safe printable UTF-8 curl CA label."""
    if not line or line != line.strip():
        return None
    try:
        label = line.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None
    if not 1 <= len(label) <= 64:
        return None
    if not label[0].isalnum():
        return None
    for character in label:
        category = unicodedata.category(character)
        if not character.isprintable() or category.startswith("C"):
            return None
        if character in ":=":
            return None
        if character != " " and not (
            character.isalnum() or category.startswith("M") or category.startswith("P")
        ):
            return None
    return len(label)


def _is_equals_underline(line: bytes) -> bool:
    return bool(line) and all(value == ord("=") for value in line)


def _pem_marker_lines(lines: Sequence[bytes]) -> list[tuple[int, str]]:
    begin = b"-----BEGIN CERTIFICATE-----"
    end = b"-----END CERTIFICATE-----"
    markers = []
    for line_number, line in enumerate(lines, 1):
        if line.strip() == begin:
            markers.append((line_number, "BEGIN"))
        elif line.strip() == end:
            markers.append((line_number, "END"))
    return markers


def _heading_underline_diagnostics(
    lines: Sequence[bytes],
    findings: Sequence[tuple[int, str, tuple[str, ...], str, str]],
    marker_lines: Sequence[tuple[int, str]],
) -> tuple[
    int,
    int | None,
    int | None,
    int | None,
    int | None,
    int,
    int,
    int,
    bool,
    tuple[tuple[int, int], ...],
    tuple[tuple[int, int], ...],
    tuple[int, ...],
    tuple[int, ...],
]:
    rejected = {line_number: category for line_number, category, *_ in findings}
    allowed_positions = {
        "BEFORE_FIRST_CERTIFICATE",
        "BETWEEN_CERTIFICATES",
        "AFTER_LAST_CERTIFICATE",
    }
    matching_pairs: list[tuple[int, int]] = []
    mismatched_pairs: list[tuple[int, int]] = []
    heading_lengths: list[int] = []
    underline_lengths: list[int] = []
    matches = exceeds = shorter = 0
    paired_lines: set[int] = set()
    candidate_labels: set[int] = set()
    candidate_underlines: set[int] = set()

    for line_number, line in enumerate(lines, 1):
        if _is_equals_underline(line) and _line_position_category(line_number, marker_lines) in allowed_positions:
            candidate_underlines.add(line_number)

    for index, raw_heading in enumerate(lines):
        heading_length = _ca_bundle_label_length(raw_heading)
        if heading_length is None:
            continue
        heading_line = index + 1
        heading_position = _line_position_category(heading_line, marker_lines)
        if heading_position not in allowed_positions:
            continue
        candidate_labels.add(heading_line)
        if index + 1 >= len(lines) or not _is_equals_underline(lines[index + 1]):
            continue
        underline_line = index + 2
        underline_position = _line_position_category(underline_line, marker_lines)
        if underline_position not in allowed_positions:
            continue
        underline_length = len(lines[index + 1])
        heading_lengths.append(heading_length)
        underline_lengths.append(underline_length)
        paired_lines.update((heading_line, underline_line))
        if underline_length == heading_length:
            matches += 1
            matching_pairs.append((heading_line, underline_line))
        elif underline_length > heading_length:
            exceeds += 1
            mismatched_pairs.append((heading_line, underline_line))
        else:
            shorter += 1
            mismatched_pairs.append((heading_line, underline_line))

    mismatched_line_numbers = {line for pair in mismatched_pairs for line in pair}
    all_rejected_paired = set(rejected) == mismatched_line_numbers
    standalone_labels = tuple(sorted(candidate_labels - paired_lines))
    standalone_underlines = tuple(sorted(candidate_underlines - paired_lines))
    return (
        len(matching_pairs) + len(mismatched_pairs),
        min(heading_lengths) if heading_lengths else None,
        max(heading_lengths) if heading_lengths else None,
        min(underline_lengths) if underline_lengths else None,
        max(underline_lengths) if underline_lengths else None,
        matches,
        exceeds,
        shorter,
        all_rejected_paired,
        tuple(matching_pairs),
        tuple(mismatched_pairs),
        standalone_labels,
        standalone_underlines,
    )


def _representative_rejected_findings(
    findings: Sequence[tuple[int, str, tuple[str, ...], str, str]],
    *,
    maximum: int = 32,
) -> tuple[tuple[int, str, tuple[str, ...], str, str], ...]:
    """Select one sanitized example per distinct rejected syntax shape."""
    representatives = []
    seen: set[tuple[tuple[str, ...], str, str]] = set()
    for finding in findings:
        _line_number, _category, characters, syntax_category, safe_structure = finding
        signature = (characters, syntax_category, safe_structure)
        if signature in seen:
            continue
        seen.add(signature)
        representatives.append(finding)
        if len(representatives) >= maximum:
            break
    return tuple(representatives)


def _sanitized_subject_fields(subject: x509.Name) -> tuple[str, ...]:
    """Return only bounded, allowlisted public-name fields from an X.509 subject."""
    allowed_fields = (
        (NameOID.COMMON_NAME, "CN"),
        (NameOID.ORGANIZATION_NAME, "O"),
        (NameOID.ORGANIZATIONAL_UNIT_NAME, "OU"),
        (NameOID.COUNTRY_NAME, "C"),
        (NameOID.STATE_OR_PROVINCE_NAME, "ST"),
        (NameOID.LOCALITY_NAME, "L"),
    )
    result = []
    for oid, label in allowed_fields:
        for attribute in subject.get_attributes_for_oid(oid):
            safe_value = "".join(
                character
                if character.isprintable() and not unicodedata.category(character).startswith("C")
                else "?"
                for character in attribute.value
            )
            if len(safe_value) > 96:
                safe_value = safe_value[:96] + "..."
            result.append(f"{label}={json.dumps(safe_value, ensure_ascii=True)}")
    return tuple(result) or ("NO_ALLOWLISTED_SUBJECT_FIELDS",)


def _certificate_utc_date(certificate: x509.Certificate, utc_name: str, legacy_name: str) -> str:
    if hasattr(certificate, utc_name):
        value = getattr(certificate, utc_name)
    else:
        value = getattr(certificate, legacy_name).replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _certificate_ca_status(certificate: x509.Certificate) -> str:
    try:
        constraints = certificate.extensions.get_extension_for_class(x509.BasicConstraints).value
    except x509.ExtensionNotFound:
        return "ABSENT"
    except Exception:
        return "UNAVAILABLE"
    return "YES" if constraints.ca else "NO"


def _certificate_key_usage(certificate: x509.Certificate) -> str:
    try:
        usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
    except x509.ExtensionNotFound:
        return "ABSENT"
    except Exception:
        return "UNAVAILABLE"
    usages = [
        name
        for name, enabled in (
            ("digitalSignature", usage.digital_signature),
            ("contentCommitment", usage.content_commitment),
            ("keyEncipherment", usage.key_encipherment),
            ("dataEncipherment", usage.data_encipherment),
            ("keyAgreement", usage.key_agreement),
            ("keyCertSign", usage.key_cert_sign),
            ("cRLSign", usage.crl_sign),
        )
        if enabled
    ]
    if usage.key_agreement:
        if usage.encipher_only:
            usages.append("encipherOnly")
        if usage.decipher_only:
            usages.append("decipherOnly")
    return ",".join(usages) if usages else "NONE"


def _certificate_diagnostic(
    certificate: x509.Certificate,
    index: int,
    serial_status: str,
    mozilla_fingerprints: frozenset[str] | None,
) -> _CaCertificateDiagnostic:
    fingerprint = certificate.fingerprint(hashes.SHA256()).hex().upper()
    if mozilla_fingerprints is None:
        mozilla_match = "UNAVAILABLE"
    else:
        mozilla_match = "MATCH" if fingerprint.lower() in mozilla_fingerprints else "NO_MATCH"
    return _CaCertificateDiagnostic(
        index=index,
        fingerprint_sha256=fingerprint,
        subject_fields=_sanitized_subject_fields(certificate.subject),
        issuer_fields=_sanitized_subject_fields(certificate.issuer),
        not_before=_certificate_utc_date(certificate, "not_valid_before_utc", "not_valid_before"),
        not_after=_certificate_utc_date(certificate, "not_valid_after_utc", "not_valid_after"),
        ca_status=_certificate_ca_status(certificate),
        self_issued=certificate.subject == certificate.issuer,
        key_usage=_certificate_key_usage(certificate),
        serial_status=serial_status,
        mozilla_match=mozilla_match,
    )


def _pem_der_sha256(pem: bytes) -> str:
    lines = pem.splitlines()
    if len(lines) < 3 or lines[0] != b"-----BEGIN CERTIFICATE-----" or lines[-1] != b"-----END CERTIFICATE-----":
        raise ValueError("invalid PEM boundaries")
    der = base64.b64decode(b"".join(lines[1:-1]), validate=True)
    if not der:
        raise ValueError("empty certificate DER")
    return hashlib.sha256(der).hexdigest().lower()


def _mozilla_reference_fingerprints() -> frozenset[str] | None:
    """Return fingerprints from the locally installed certifi Mozilla CA bundle."""
    try:
        import certifi

        reference_bundle = Path(certifi.where()).read_bytes()
        reference_certificates = _extract_pem_certificates(reference_bundle)
        return frozenset(_pem_der_sha256(pem) for pem in reference_certificates)
    except Exception:
        return None


def _inspect_ca_pem_bytes(
    bundle: bytes,
    *,
    mozilla_fingerprints: frozenset[str] | None = None,
) -> _PemDiagnosticReport:
    """Inspect bundle structure without returning any file or certificate content."""
    begin = b"-----BEGIN CERTIFICATE-----"
    end = b"-----END CERTIFICATE-----"
    crlf_count = bundle.count(b"\r\n")
    lf_count = bundle.count(b"\n") - crlf_count
    cr_count = bundle.count(b"\r") - crlf_count
    lines = bundle.splitlines()
    blank_lines = sum(not line.strip() for line in lines)
    comment_lines = sum(line.lstrip(b"\xef\xbb\xbf \t").startswith(b"#") for line in lines)
    begin_markers = bundle.count(begin)
    end_markers = bundle.count(end)
    findings: list[tuple[int, str, tuple[str, ...], str, str]] = []
    utf8_bom = b"\xef\xbb\xbf" in bundle
    marker_lines = _pem_marker_lines(lines)

    if bundle.startswith(b"\xef\xbb\xbf") or b"\x00" in bundle:
        for line_number, line in enumerate(lines, 1):
            if (line_number == 1 and bundle.startswith(b"\xef\xbb\xbf")) or b"\x00" in line:
                findings.append(
                    (
                        line_number,
                        "CA_PEM_ENCODING_INVALID",
                        _line_character_categories(line),
                        _line_syntax_category(line),
                        _line_safe_structure(line, _line_position_category(line_number, marker_lines)),
                    )
                )
        pair_metrics = _heading_underline_diagnostics(lines, findings, marker_lines)
        return _PemDiagnosticReport(
            utf8_bom, crlf_count, lf_count, cr_count, blank_lines, comment_lines,
            begin_markers, end_markers, "FAIL", "NOT_RUN", tuple(findings), *pair_metrics,
        )

    initial_pair_metrics = _heading_underline_diagnostics(lines, (), marker_lines)
    matching_metadata_lines = {
        line_number for pair in initial_pair_metrics[9] for line_number in pair
    }
    blocks: list[tuple[int, bytes]] = []
    block_start: int | None = None
    block: list[bytes] = []
    for line_number, raw_line in enumerate(lines, 1):
        line = raw_line.strip()
        if block_start is None:
            if line_number in matching_metadata_lines:
                continue
            if not line or line.startswith(b"#"):
                continue
            if line.startswith(b"-----END "):
                findings.append(
                    (
                        line_number,
                        "CA_PEM_END_INVALID",
                        _line_character_categories(raw_line),
                        _line_syntax_category(raw_line),
                        _line_safe_structure(
                            raw_line, _line_position_category(line_number, marker_lines)
                        ),
                    )
                )
                continue
            if line != begin:
                findings.append(
                    (
                        line_number,
                        "CA_PEM_OUTSIDE_TEXT",
                        _line_character_categories(raw_line),
                        _line_syntax_category(raw_line),
                        _line_safe_structure(
                            raw_line, _line_position_category(line_number, marker_lines)
                        ),
                    )
                )
                continue
            block_start = line_number
            block = [begin]
            continue

        if line == begin or line.startswith(b"-----BEGIN "):
            findings.append(
                (
                    line_number,
                    "CA_PEM_NESTED_BEGIN",
                    _line_character_categories(raw_line),
                    _line_syntax_category(raw_line),
                    _line_safe_structure(
                        raw_line, _line_position_category(line_number, marker_lines)
                    ),
                )
            )
            continue
        if line == end:
            block.append(end)
            blocks.append((block_start, b"\n".join(block) + b"\n"))
            block_start = None
            block = []
            continue
        if line.startswith(b"-----END "):
            findings.append(
                (
                    line_number,
                    "CA_PEM_END_INVALID",
                    _line_character_categories(raw_line),
                    _line_syntax_category(raw_line),
                        _line_safe_structure(
                            raw_line, _line_position_category(line_number, marker_lines)
                        ),
                )
            )
            continue
        if line.startswith(b"#"):
            findings.append(
                (
                    line_number,
                    "CA_PEM_COMMENT_IN_BLOCK",
                    _line_character_categories(raw_line),
                    _line_syntax_category(raw_line),
                    _line_safe_structure(
                        raw_line, _line_position_category(line_number, marker_lines)
                    ),
                )
            )
            continue
        if line:
            block.append(line)

    if block_start is not None:
        findings.append(
            (
                block_start,
                "CA_PEM_END_MISSING",
                ("PEM_BEGIN_MARKER",),
                "PEM_BEGIN_MARKER",
                "PREFIX=PEM_BEGIN POSITION=INSIDE_CERTIFICATE_BLOCK",
            )
        )
    elif not blocks and not findings:
        findings.append(
            (0, "CA_PEM_EMPTY", ("NO_CERTIFICATE_LINES",), "NO_CERTIFICATE_LINES", "PREFIX=NONE")
        )

    structure_invalid = any(
        category != "CA_PEM_CERT_PARSE_FAILED" for _, category, _, _, _ in findings
    )
    certificate_parse_status = "NOT_RUN"
    non_positive_serial_certificates: list[tuple[int, tuple[str, ...]]] = []
    selected_certificate_diagnostics: list[_CaCertificateDiagnostic] = []
    if not structure_invalid and blocks:
        parse_findings = []
        for certificate_index, (line_number, pem) in enumerate(blocks, 1):
            try:
                certificate = x509.load_pem_x509_certificate(pem)
                serial_number = certificate.serial_number
                serial_status = "NON_POSITIVE" if serial_number <= 0 else "POSITIVE"
                if serial_number <= 0:
                    non_positive_serial_certificates.append(
                        (certificate_index, _sanitized_subject_fields(certificate.subject))
                    )
                if certificate_index in CA_DIAGNOSTIC_CERTIFICATE_INDICES or serial_number <= 0:
                    selected_certificate_diagnostics.append(
                        _certificate_diagnostic(
                            certificate,
                            certificate_index,
                            serial_status,
                            mozilla_fingerprints,
                        )
                    )
            except Exception:
                parse_findings.append(
                    (
                        line_number,
                        "CA_PEM_CERT_PARSE_FAILED",
                        ("PEM_CERTIFICATE_BLOCK",),
                        "PEM_CERTIFICATE_BLOCK",
                        "PREFIX=PEM_CERTIFICATE_BLOCK POSITION=INSIDE_CERTIFICATE_BLOCK",
                    )
                )
        if parse_findings:
            findings.extend(parse_findings)
            certificate_parse_status = "FAIL"
        else:
            certificate_parse_status = "PASS"

    pair_metrics = _heading_underline_diagnostics(lines, findings, marker_lines)
    return _PemDiagnosticReport(
        utf8_bom, crlf_count, lf_count, cr_count, blank_lines, comment_lines,
        begin_markers, end_markers,
        "FAIL" if structure_invalid else "PASS",
        certificate_parse_status,
        tuple(sorted(findings, key=lambda item: (item[0], item[1]))),
        *pair_metrics,
        tuple(non_positive_serial_certificates),
        tuple(selected_certificate_diagnostics),
    )


def _extract_pem_certificates(bundle: bytes) -> list[bytes]:
    """Extract complete PEM blocks, allowing blank/comment lines only outside them."""
    begin = b"-----BEGIN CERTIFICATE-----"
    end = b"-----END CERTIFICATE-----"
    if bundle.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")) or b"\x00" in bundle:
        raise _CaConfigurationError("CA_PEM_ENCODING_INVALID", "Configured CA bundle encoding is invalid") from None
    certs: list[bytes] = []
    block: list[bytes] | None = None
    lines = bundle.splitlines()
    pair_metrics = _heading_underline_diagnostics(lines, (), _pem_marker_lines(lines))
    matching_metadata_lines = {
        line_number for pair in pair_metrics[9] for line_number in pair
    }

    for line_number, raw_line in enumerate(lines, 1):
        line = raw_line.strip()
        if block is None:
            if line_number in matching_metadata_lines:
                continue
            if not line or line.startswith(b"#"):
                continue
            if line.startswith(b"-----END "):
                raise _CaConfigurationError("CA_PEM_END_INVALID", "Configured CA bundle has an unmatched PEM end marker")
            if line != begin:
                raise _CaConfigurationError(
                    "CA_PEM_OUTSIDE_TEXT", "Configured CA bundle is not valid PEM (text outside certificate blocks)"
                )
            block = [begin]
            continue

        if line == begin or line.startswith(b"-----BEGIN "):
            raise _CaConfigurationError("CA_PEM_NESTED_BEGIN", "Configured CA bundle has a nested PEM block")
        if line == end:
            block.append(end)
            certs.append(b"\n".join(block) + b"\n")
            block = None
            continue
        if line.startswith(b"-----END "):
            raise _CaConfigurationError("CA_PEM_END_INVALID", "Configured CA bundle has a malformed PEM end marker")
        if line.startswith(b"#"):
            raise _CaConfigurationError("CA_PEM_COMMENT_IN_BLOCK", "Comments are allowed only outside PEM blocks")
        if line:
            block.append(line)

    if block is not None:
        raise _CaConfigurationError("CA_PEM_END_MISSING", "Configured CA bundle has an incomplete PEM block")
    if not certs:
        raise _CaConfigurationError("CA_PEM_EMPTY", "Configured CA bundle contains no certificates")
    return certs


def _read_validated_ca_bundle(path_value: str, fingerprint_value: str | None) -> tuple[Path, bytes, str]:
    resolved, bundle, expected_fingerprint = _read_pinned_ca_bundle(path_value, fingerprint_value)
    # Parse every PEM certificate and require each configured trust anchor to
    # be a currently valid CA. TLS chain and hostname verification remain the
    # responsibility of libpq's verify-full mode.
    certs = _extract_pem_certificates(bundle)
    validated_certificates: list[str] = []
    try:
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        for pem in certs:
            try:
                certificate = x509.load_pem_x509_certificate(pem)
            except Exception:
                raise _CaConfigurationError(
                    "CA_PEM_CERT_PARSE_FAILED", "Configured CA bundle contains an invalid certificate"
                ) from None
            try:
                constraints = certificate.extensions.get_extension_for_class(x509.BasicConstraints).value
            except Exception:
                raise _CaConfigurationError(
                    "CA_CERT_POLICY_INVALID", "Configured CA bundle contains an invalid or non-CA certificate"
                ) from None
            if not constraints.ca:
                raise _CaConfigurationError(
                    "CA_CERT_POLICY_INVALID", "Configured CA bundle contains an invalid or non-CA certificate"
                )
            # cryptography compatibility for both old and new versions.
            if hasattr(certificate, "not_valid_before_utc"):
                not_before = certificate.not_valid_before_utc
                not_after = certificate.not_valid_after_utc
            else:  # Older cryptography releases expose only naive UTC values.
                not_before = certificate.not_valid_before.replace(tzinfo=timezone.utc)
                not_after = certificate.not_valid_after.replace(tzinfo=timezone.utc)
            if now < not_before or now > not_after:
                raise _CaConfigurationError(
                    "CA_CERT_POLICY_INVALID", "Configured CA bundle contains an invalid or non-CA certificate"
                )
            validated_certificates.append(certificate.public_bytes(Encoding.PEM).decode("ascii"))

        # Creating a default context loads the system trust store. Do this once
        # per bundle, then ask OpenSSL to parse the complete validated CA set.
        context = ssl.create_default_context()
        context.load_verify_locations(cadata="".join(validated_certificates))
    except _CaConfigurationError:
        raise
    except Exception:
        raise _CaConfigurationError(
            "CA_CERT_POLICY_INVALID", "Configured CA bundle contains an invalid or non-CA certificate"
        ) from None
    return resolved, bundle, expected_fingerprint


def _read_pinned_ca_bundle(path_value: str, fingerprint_value: str | None) -> tuple[Path, bytes, str]:
    """Read the exact pinned bytes without repeating certificate parsing."""
    try:
        resolved = _resolve_ca_bundle_path(path_value)
        if not resolved.is_file():
            raise _CaConfigurationError("CA_PATH_INVALID", "Configured CA bundle is not a regular file")
        bundle = resolved.read_bytes()
    except _CaConfigurationError:
        raise
    except Exception:
        raise _CaConfigurationError("CA_PATH_INVALID", "Configured CA bundle is missing or unreadable") from None
    expected_fingerprint = (fingerprint_value or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_fingerprint):
        raise _CaConfigurationError(
            "CA_PIN_INVALID", f"{CA_FINGERPRINT_ENV} must contain a 64-character SHA-256 fingerprint"
        )
    actual_fingerprint = hashlib.sha256(bundle).hexdigest()
    if not hmac.compare_digest(actual_fingerprint, expected_fingerprint):
        raise _CaConfigurationError("CA_PIN_MISMATCH", "Configured CA fingerprint does not match the bundle")
    return resolved, bundle, expected_fingerprint


def _validate_ca_bundle(path_value: str, fingerprint_value: str | None) -> _TrustConfig:
    resolved, _bundle, fingerprint = _read_validated_ca_bundle(path_value, fingerprint_value)
    # Keep the configured path for subsequent pin rereads. Render's managed
    # secret path must be resolved through its dedicated in-root validation
    # again; storing the resolved target could send a nested target through the
    # stricter generic no-symlink path branch on the next read.
    return _TrustConfig("custom", str(resolved), fingerprint, path_value)


def _windows_current_user_sid() -> str:
    """Return the process token SID without relying on localized command output."""
    try:
        import ctypes
        from ctypes import wintypes

        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        token = wintypes.HANDLE()
        advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        advapi.OpenProcessToken.restype = wintypes.BOOL
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            raise OSError
        try:
            needed = wintypes.DWORD()
            advapi.GetTokenInformation.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
            ]
            advapi.GetTokenInformation.restype = wintypes.BOOL
            advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
            if not needed.value:
                raise OSError
            buffer = ctypes.create_string_buffer(needed.value)
            if not advapi.GetTokenInformation(token, 1, buffer, needed, ctypes.byref(needed)):
                raise OSError
            sid_pointer = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p)).contents.value
            sid_text = wintypes.LPWSTR()
            advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
            advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
            if not advapi.ConvertSidToStringSidW(sid_pointer, ctypes.byref(sid_text)):
                raise OSError
            try:
                return sid_text.value
            finally:
                kernel.LocalFree.argtypes = [ctypes.c_void_p]
                kernel.LocalFree(sid_text)
        finally:
            kernel.CloseHandle(token)
    except Exception:
        raise MigrationPreflightError("Unable to establish a private Windows CA snapshot ACL") from None


def _create_private_snapshot_directory() -> Path:
    if os.name != "nt":
        directory: Path | None = None
        try:
            directory = Path(tempfile.mkdtemp(prefix="twiggy-prod-ca-"))
            return directory
        except BaseException as error:
            if directory is not None:
                try:
                    shutil.rmtree(directory)
                except BaseException:
                    raise MigrationPreflightError("Private CA snapshot directory cleanup failed") from None
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            raise MigrationPreflightError("Unable to create a private CA snapshot directory") from None
    created_directory: Path | None = None
    try:
        import ctypes
        from ctypes import wintypes

        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        sid = _windows_current_user_sid()
        sddl = f"O:{sid}G:{sid}D:P(A;OICI;FA;;;{sid})"
        descriptor = ctypes.c_void_p()
        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)
        ]
        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None):
            raise OSError

        class SecurityAttributes(ctypes.Structure):
            _fields_ = [
                ("nLength", wintypes.DWORD),
                ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL),
            ]

        attributes = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
        kernel.CreateDirectoryW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(SecurityAttributes)]
        kernel.CreateDirectoryW.restype = wintypes.BOOL
        try:
            parent = Path(tempfile.gettempdir())
            for _ in range(8):
                directory = parent / f"twiggy-prod-ca-{secrets.token_hex(16)}"
                if kernel.CreateDirectoryW(str(directory), ctypes.byref(attributes)):
                    created_directory = directory
                    return directory
                if ctypes.get_last_error() != 183:
                    raise OSError
            raise OSError
        finally:
            kernel.LocalFree.argtypes = [ctypes.c_void_p]
            kernel.LocalFree(descriptor)
    except BaseException as error:
        if created_directory is not None:
            try:
                shutil.rmtree(created_directory)
            except BaseException:
                raise MigrationPreflightError("Private CA snapshot directory cleanup failed") from None
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        raise MigrationPreflightError("Unable to create a private Windows CA snapshot directory") from None


def _create_ca_snapshot(
    source: _TrustConfig,
    *,
    stage_runner: Callable[[str, Callable[[], _T]], _T] | None = None,
) -> tuple[_TrustConfig, _CaSnapshot | None]:
    def run_stage(name: str, operation: Callable[[], _T]) -> _T:
        return stage_runner(name, operation) if stage_runner is not None else operation()

    if source.mode == "system":
        return source, None
    if source.source_path is None or source.fingerprint is None:
        raise MigrationPreflightError("Custom CA snapshot configuration is incomplete")
    # The caller has just validated this source. Re-read and verify the pinned
    # bytes before snapshotting so a file replacement is rejected without
    # re-parsing the whole bundle a second time.
    _resolved, original_bytes, fingerprint = run_stage(
        "SNAPSHOT_READ_PIN", lambda: _read_pinned_ca_bundle(source.source_path, source.fingerprint)
    )

    def create_and_write_snapshot() -> _CaSnapshot:
        directory = _create_private_snapshot_directory()
        snapshot_path = directory / "root-ca.pem"
        snapshot = _CaSnapshot(directory, snapshot_path, fingerprint)
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | (getattr(os, "O_BINARY", 0) if os.name == "nt" else 0)
            descriptor = os.open(snapshot_path, flags, 0o600)
            with os.fdopen(descriptor, "wb") as snapshot_file:
                snapshot_file.write(original_bytes)
                snapshot_file.flush()
                os.fsync(snapshot_file.fileno())
            return snapshot
        except BaseException as error:
            try:
                run_stage("CLEANUP", snapshot.cleanup)
            except BaseException:
                raise MigrationPreflightError("Private CA snapshot creation and cleanup failed") from None
            if stage_runner is not None:
                raise
            if isinstance(error, (MigrationPreflightError, KeyboardInterrupt, SystemExit)):
                raise
            raise MigrationPreflightError("Unable to create or validate the private CA snapshot") from None

    snapshot = run_stage("SNAPSHOT_CREATE_WRITE", create_and_write_snapshot)
    try:
        run_stage("SNAPSHOT_VERIFY", snapshot.verify)
    except BaseException as error:
        try:
            run_stage("CLEANUP", snapshot.cleanup)
        except BaseException:
            raise MigrationPreflightError("Private CA snapshot verification and cleanup failed") from None
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        if stage_runner is None and not isinstance(error, MigrationPreflightError):
            raise MigrationPreflightError("Unable to create or validate the private CA snapshot") from None
        raise
    return _TrustConfig("custom", str(snapshot.path), fingerprint, source.source_path), snapshot


def _get_trust_config(environment: Mapping[str, str]) -> _TrustConfig:
    configured = environment.get("PGSSLROOTCERT")
    fingerprint = environment.get(CA_FINGERPRINT_ENV)
    if configured in (None, "", "system"):
        if CA_FINGERPRINT_ENV in environment:
            raise _CaConfigurationError(
                "CA_PIN_INVALID", "A CA fingerprint is only valid with a custom PGSSLROOTCERT"
            )
        return _TrustConfig("system", "system", None)
    return _validate_ca_bundle(configured, fingerprint)


def _validate_libpq_overrides(environment: Mapping[str, str]) -> None:
    unexpected = sorted(
        key for key in environment
        if key.upper().startswith("PG") and key != "PGSSLROOTCERT"
    )
    if unexpected:
        raise MigrationPreflightError("PG* environment overrides are not allowed")
    if any(name in environment for name in ("SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF")):
        raise MigrationPreflightError("TLS trust-store override environment variables are not allowed")


def validate_libpq_environment(environment: Mapping[str, str]) -> _TrustConfig:
    _validate_libpq_overrides(environment)
    return _get_trust_config(environment)


def _require_system_trust_support() -> None:
    version = _get_libpq_version()
    if version < 170000:
        raise MigrationPreflightError("System trust-store mode requires libpq 17 or newer")


def _libpq_version() -> int:
    from psycopg import pq

    return pq.version()


def _get_libpq_version() -> int:
    try:
        version = int(_libpq_version())
    except Exception:
        raise MigrationPreflightError("Unable to verify the actual Psycopg/libpq runtime") from None
    if version <= 0:
        raise MigrationPreflightError("Unable to verify the actual Psycopg/libpq runtime")
    return version


def _exception_chain(error: BaseException):
    pending: list[BaseException] = [error]
    seen: set[int] = set()
    while pending:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        for related in (
            getattr(current, "orig", None),
            getattr(current, "__cause__", None),
            getattr(current, "__context__", None),
        ):
            if isinstance(related, BaseException):
                pending.append(related)


def _safe_sqlstate_for_exception(error: BaseException) -> str | None:
    """Read only allowlisted SQLSTATE fields; never inspect diagnostic messages."""
    try:
        value = getattr(error, "sqlstate", None) or getattr(error, "pgcode", None)
    except BaseException:
        value = None
    if isinstance(value, str) and value in _SAFE_SQLSTATES:
        return value
    try:
        diagnostic = getattr(error, "diag", None)
        value = getattr(diagnostic, "sqlstate", None) if diagnostic is not None else None
    except BaseException:
        value = None
    return value if isinstance(value, str) and value in _SAFE_SQLSTATES else None


def _safe_exception_class_labels(error: BaseException) -> tuple[str, ...]:
    """Map known exception types to fixed labels, never emitting arbitrary names."""
    labels: list[str] = []
    for item in _exception_chain(error):
        if isinstance(item, ssl.SSLCertVerificationError):
            label = "SSL_CERT_VERIFICATION_ERROR"
        elif isinstance(item, ssl.SSLError):
            label = "SSL_ERROR"
        elif isinstance(item, socket.gaierror):
            label = "SOCKET_GAIERROR"
        elif isinstance(item, socket.herror):
            label = "SOCKET_HERROR"
        elif isinstance(item, TimeoutError):
            label = "TIMEOUT_ERROR"
        elif isinstance(item, ConnectionRefusedError):
            label = "CONNECTION_REFUSED_ERROR"
        elif isinstance(item, ConnectionResetError):
            label = "CONNECTION_RESET_ERROR"
        elif isinstance(item, ConnectionAbortedError):
            label = "CONNECTION_ABORTED_ERROR"
        elif isinstance(item, BrokenPipeError):
            label = "BROKEN_PIPE_ERROR"
        else:
            name = type(item).__name__
            module = type(item).__module__
            if module in {"psycopg", "psycopg.errors"}:
                label = {
                    "OperationalError": "PSYCOPG_OPERATIONAL_ERROR",
                    "InterfaceError": "PSYCOPG_INTERFACE_ERROR",
                    "ConnectionTimeout": "PSYCOPG_CONNECTION_TIMEOUT",
                    "InvalidPassword": "PSYCOPG_INVALID_PASSWORD",
                    "InvalidAuthorizationSpecification": "PSYCOPG_INVALID_AUTHORIZATION",
                }.get(name)
            elif module == "sqlalchemy.exc":
                label = {
                    "OperationalError": "SQLALCHEMY_OPERATIONAL_ERROR",
                    "InterfaceError": "SQLALCHEMY_INTERFACE_ERROR",
                }.get(name)
            else:
                label = None
        if label in _SAFE_EXCEPTION_LABELS and label not in labels:
            labels.append(label)
    return tuple(labels)


def _private_connection_error_text(error: BaseException) -> str:
    """Read approved driver text for in-memory classification only; never return it to output."""
    chunks: list[str] = []
    for part in getattr(error, "args", ()):
        if isinstance(part, str):
            chunks.append(part)
        elif isinstance(part, bytes):
            chunks.append(part.decode("utf-8", "replace"))

    if type(error).__module__ == "psycopg" and type(error).__name__ in {
        "OperationalError", "InterfaceError", "ConnectionTimeout",
    }:
        try:
            pgconn = getattr(error, "pgconn", None)
            get_error_message = getattr(pgconn, "get_error_message", None) if pgconn is not None else None
            if callable(get_error_message):
                native_message = get_error_message()
                if isinstance(native_message, str):
                    chunks.append(native_message)
                elif isinstance(native_message, bytes):
                    chunks.append(native_message.decode("utf-8", "replace"))
        except BaseException:
            pass

    return " ".join(chunks).lower()


def _safe_tls_subcategory(error: BaseException) -> str:
    """Classify only a fixed set of TLS signatures; never return their text."""
    fallback = (
        "TLS_CERTIFICATE_VERIFICATION"
        if isinstance(error, ssl.SSLCertVerificationError)
        else "TLS_HANDSHAKE"
    )
    private_text = _private_connection_error_text(error)
    if any(marker in private_text for marker in ("does not match host name", "hostname mismatch", "host name mismatch")):
        return "TLS_HOSTNAME_MISMATCH"
    if any(marker in private_text for marker in ("certificate has expired", "certificate expired", "certificate is expired")):
        return "TLS_CERT_EXPIRED"
    if any(marker in private_text for marker in ("certificate is not yet valid", "certificate not yet valid")):
        return "TLS_CERT_NOT_YET_VALID"
    if "certificate revoked" in private_text or "certificate has been revoked" in private_text:
        return "TLS_CERT_REVOKED"
    if any(
        marker in private_text
        for marker in (
            "unable to get local issuer certificate", "unable to get issuer certificate",
            "self-signed certificate", "self signed certificate", "unable to verify the first certificate",
            "unable to verify leaf signature", "certificate is not trusted", "invalid ca certificate",
            "root certificate",
        )
    ):
        return "TLS_CA_CHAIN_UNTRUSTED"
    if any(marker in private_text for marker in ("certificate verify failed", "certificate validation failed", "certificate does not match")):
        return "TLS_CERTIFICATE_VERIFICATION"
    return fallback


def _safe_connection_diagnostic(error: BaseException) -> tuple[str, str]:
    """Return an allowlisted category/subcategory; raw exception text is never emitted."""
    chain = tuple(_exception_chain(error))
    for item in chain:
        if isinstance(item, ssl.SSLCertVerificationError):
            return "TLS_CONNECTION", _safe_tls_subcategory(item)
        if isinstance(item, ssl.SSLError):
            return "TLS_CONNECTION", _safe_tls_subcategory(item)
        if isinstance(item, (socket.gaierror, socket.herror)):
            return "DATABASE_CONNECTION", "DNS_RESOLUTION"
        if isinstance(item, (TimeoutError, socket.timeout)):
            return "DATABASE_CONNECTION", "TIMEOUT"
        if isinstance(item, ConnectionRefusedError):
            return "DATABASE_CONNECTION", "CONNECTION_REFUSED"
        if isinstance(item, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return "DATABASE_CONNECTION", "CONNECTION_INTERRUPTED"
        if isinstance(item, OSError) and item.errno in {
            errno.EHOSTUNREACH,
            errno.ENETUNREACH,
            getattr(errno, "EHOSTDOWN", -1),
            getattr(errno, "ENETDOWN", -1),
        }:
            return "DATABASE_CONNECTION", "NETWORK_UNREACHABLE"

        sqlstate = _safe_sqlstate_for_exception(item)
        if sqlstate in {"28000", "28P01"}:
            return "AUTHENTICATION", "AUTHENTICATION_REJECTED"
        if sqlstate in {"08000", "08001", "08003", "08004", "08006", "08007", "08P01", "57P01", "57P02", "57P03"}:
            return "DATABASE_CONNECTION", "SERVER_CONNECTION_ERROR"

        name = type(item).__name__
        module = type(item).__module__
        if module in {"psycopg", "psycopg.errors"} and name in {
            "InvalidPassword",
            "InvalidAuthorizationSpecification",
        }:
            return "AUTHENTICATION", "AUTHENTICATION_REJECTED"

    # libpq often reports DNS/TLS/network conditions as psycopg OperationalError
    # without SQLSTATE. Match only known driver exception types and return a
    # fixed label; never print or store their message.
    for item in chain:
        module = type(item).__module__
        name = type(item).__name__
        if not (
            (module in {"psycopg", "psycopg.errors"} and name in {"OperationalError", "InterfaceError"})
            or (module == "sqlalchemy.exc" and name in {"OperationalError", "InterfaceError"})
        ):
            continue
        private_text = _private_connection_error_text(item)
        patterns = (
            ("AUTHENTICATION", "AUTHENTICATION_REJECTED", (
                "password authentication failed", "authentication failed", "invalid password", "no password supplied",
            )),
            ("TLS_CONNECTION", "TLS_CERTIFICATE_VERIFICATION", (
                "certificate verify failed", "certificate validation failed", "certificate does not match",
                "does not match host name", "hostname mismatch", "host name mismatch", "root certificate",
                "unable to get local issuer certificate", "unable to get issuer certificate",
                "self-signed certificate", "unable to verify the first certificate", "certificate has expired",
                "certificate is not yet valid", "certificate revoked", "certificate has been revoked",
            )),
            ("TLS_CONNECTION", "TLS_HANDSHAKE", (
                "ssl error", "ssl syscall error", "ssl handshake", "tls error", "tls handshake",
                "could not accept ssl connection", "ssl is required",
            )),
            ("DATABASE_CONNECTION", "DNS_RESOLUTION", (
                "could not translate host name", "temporary failure in name resolution", "name or service not known",
                "getaddrinfo failed", "nodename nor servname provided",
            )),
            ("DATABASE_CONNECTION", "TIMEOUT", (
                "connection timed out", "timeout expired", "timed out",
            )),
            ("DATABASE_CONNECTION", "CONNECTION_REFUSED", ("connection refused",)),
            ("DATABASE_CONNECTION", "NETWORK_UNREACHABLE", (
                "network is unreachable", "no route to host", "network unreachable",
            )),
            ("DATABASE_CONNECTION", "CONNECTION_INTERRUPTED", (
                "connection reset by peer", "server closed the connection unexpectedly", "broken pipe",
            )),
        )
        for category, subcategory, markers in patterns:
            if any(marker in private_text for marker in markers):
                if category == "TLS_CONNECTION" and subcategory == "TLS_CERTIFICATE_VERIFICATION":
                    return category, _safe_tls_subcategory(item)
                return category, subcategory
    return "DATABASE_CONNECTION", "UNCLASSIFIED_CONNECTION"


def _safe_connection_category(error: BaseException) -> str:
    """Compatibility wrapper for callers that only need the broad category."""
    return _safe_connection_diagnostic(error)[0]


def _preflight_connection_error(error: BaseException) -> PreflightDiagnosticError:
    category, subcategory = _safe_connection_diagnostic(error)
    safe_sqlstate = next(
        (candidate for item in _exception_chain(error) if (candidate := _safe_sqlstate_for_exception(item))),
        None,
    )
    return PreflightDiagnosticError(
        category,
        subcategory,
        safe_exception_classes=_safe_exception_class_labels(error),
        safe_sqlstate=safe_sqlstate,
    )


def validate_live_identity(database: str, port: int, tls: bool, expected: ExpectedTarget) -> None:
    if database != expected.database:
        raise MigrationPreflightError("Connected database name does not match the expected target")
    if port != expected.port:
        raise MigrationPreflightError("Connected database port does not match the expected target")
    if tls is not True:
        raise MigrationPreflightError("TLS is not active on the database connection")


def validate_current_revision(revisions: Sequence[str], known_revisions: set[str] | frozenset[str]) -> str | None:
    if len(revisions) > 1:
        raise MigrationPreflightError("Database has multiple Alembic heads")
    if not revisions:
        return None
    revision = revisions[0]
    if revision not in known_revisions:
        raise MigrationPreflightError("Database revision is unknown to this migration set")
    return revision


def validate_unversioned_schema(revision: str | None, public_tables: Sequence[str]) -> None:
    if revision is None and public_tables:
        raise MigrationPreflightError("Unversioned public schema is not empty")


def validate_expected_tables(tables: set[str] | frozenset[str]) -> None:
    missing = EXPECTED_APPLICATION_TABLES - set(tables)
    if missing:
        raise MigrationPreflightError("Expected application tables are missing")


def _revision_chain(script: ScriptDirectory) -> frozenset[str]:
    return frozenset(revision.revision for revision in script.walk_revisions())


def _client_tls_active(connection) -> bool:
    """Read TLS state from Psycopg/libpq, not the Neon compute-side backend view."""
    try:
        driver_connection = connection.connection.driver_connection
        return driver_connection.pgconn.ssl_in_use is True
    except Exception:
        raise PreflightDiagnosticError("TLS_CONNECTION", "TLS_NOT_ACTIVE") from None


def _read_tls_identity(connection) -> tuple[str, int, bool]:
    # Neon terminates TLS at its proxy. On pooled connections, pg_stat_ssl
    # describes the proxy-to-compute hop and can report false even when the
    # client-to-proxy connection uses verified TLS.
    row = connection.execute(text("SELECT current_database(), inet_server_port()")).one()
    return str(row[0]), int(row[1]), _client_tls_active(connection)


def _read_current_heads(connection) -> list[str]:
    exists = connection.execute(text("SELECT to_regclass('public.alembic_version')")).scalar_one()
    if exists is None:
        return []
    result = connection.execute(text("SELECT version_num FROM alembic_version"))
    return [str(row[0]) for row in result]


def _engine_for(url: URL, trust: _TrustConfig):
    if trust.mode == "system":
        _require_system_trust_support()
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 10, "sslrootcert": trust.rootcert},
    )


def _read_revision_on_context(
    context: _ValidatedExecutionContext, expected: ExpectedTarget
) -> list[str]:
    _validate_context(context, expected)
    engine = _engine_for(context.url, context.trust)
    try:
        with engine.connect() as connection:
            identity = _read_tls_identity(connection)
            validate_live_identity(*identity, context.target)
            return _read_current_heads(connection)
    finally:
        engine.dispose()


def _new_context(expected: ExpectedTarget) -> _ValidatedExecutionContext:
    env = dict(os.environ)
    try:
        _validate_libpq_overrides(env)
    except Exception:
        raise PreflightDiagnosticError("ENVIRONMENT") from None
    try:
        source_trust = _get_trust_config(env)
    except _CaConfigurationError as error:
        raise PreflightDiagnosticError("TLS_CONFIGURATION", error.category) from None
    except Exception:
        raise PreflightDiagnosticError("TLS_CONFIGURATION", "CA_CONFIGURATION_UNEXPECTED") from None
    try:
        libpq_version = _get_libpq_version()
    except Exception:
        raise PreflightDiagnosticError("LIBPQ_RUNTIME") from None
    if source_trust.mode == "system":
        if libpq_version < 170000:
            raise PreflightDiagnosticError("TLS_CONFIGURATION")
    raw_url = env.get("ALEMBIC_DATABASE_URL")
    try:
        url = validate_target_url(raw_url, expected)
    except Exception:
        raise PreflightDiagnosticError("TARGET_CONFIGURATION") from None
    try:
        config = Config(str(ALEMBIC_CONFIG))
        config.set_main_option("script_location", str(MIGRATIONS_DIR).replace("%", "%%"))
        script = ScriptDirectory.from_config(config)
        known = _revision_chain(script)
        if script.get_heads() != [EXPECTED_FINAL_REVISION] or EXPECTED_FINAL_REVISION not in known:
            raise MigrationPreflightError("Repository migration graph does not have the expected single head")
    except Exception:
        raise PreflightDiagnosticError("MIGRATION_GRAPH") from None
    try:
        trust, snapshot = _create_ca_snapshot(source_trust)
    except Exception:
        raise PreflightDiagnosticError("CA_SNAPSHOT") from None
    try:
        try:
            engine = _engine_for(url, trust)
        except Exception as error:
            raise _preflight_connection_error(error) from None
        primary_failure = False
        try:
            with engine.connect() as connection:
                identity = None
                try:
                    identity = _read_tls_identity(connection)
                    if identity[2] is not True:
                        raise PreflightDiagnosticError("TLS_CONNECTION", "TLS_NOT_ACTIVE")
                    validate_live_identity(*identity, expected)
                except PreflightDiagnosticError:
                    raise
                except MigrationPreflightError:
                    if identity is not None and identity[0] != expected.database:
                        raise PreflightDiagnosticError("DATABASE_IDENTITY", "DATABASE_NAME_MISMATCH") from None
                    if identity is not None and identity[1] != expected.port:
                        raise PreflightDiagnosticError("DATABASE_IDENTITY", "DATABASE_PORT_MISMATCH") from None
                    raise PreflightDiagnosticError("DATABASE_IDENTITY") from None
                except Exception:
                    raise PreflightDiagnosticError("DATABASE_IDENTITY") from None
                try:
                    heads = _read_current_heads(connection)
                    current = validate_current_revision(heads, known)
                except Exception:
                    raise PreflightDiagnosticError("DATABASE_REVISION") from None
                try:
                    tables = set(inspect(connection).get_table_names(schema="public"))
                    validate_unversioned_schema(current, tables)
                except Exception:
                    raise PreflightDiagnosticError("DATABASE_SCHEMA") from None
        except PreflightDiagnosticError:
            primary_failure = True
            raise
        except KeyboardInterrupt:
            primary_failure = True
            raise
        except Exception as error:
            primary_failure = True
            raise _preflight_connection_error(error) from None
        finally:
            try:
                engine.dispose()
            except BaseException:
                if not primary_failure:
                    raise PreflightDiagnosticError("DATABASE_CONNECTION") from None
        child_env = dict(env)
        child_env["ALEMBIC_DATABASE_URL"] = raw_url
        child_env["DATABASE_URL"] = raw_url
        child_env["PGSSLROOTCERT"] = trust.rootcert
        if trust.fingerprint is not None:
            child_env[CA_FINGERPRINT_ENV] = trust.fingerprint
        return _ValidatedExecutionContext(
            expected,
            raw_url,
            url,
            trust,
            MappingProxyType(child_env),
            known,
            current,
            libpq_version,
            _CONTEXT_SEAL,
            env.get("PGSSLROOTCERT"),
            env.get(CA_FINGERPRINT_ENV),
            snapshot,
        )
    except BaseException:
        if snapshot is not None:
            try:
                snapshot.cleanup()
            except BaseException:
                raise PreflightDiagnosticError("CA_SNAPSHOT") from None
        raise


def tls_connectivity_only(expected: ExpectedTarget) -> None:
    """Validate TLS configuration and run only a harmless SELECT 1."""
    env = dict(os.environ)
    try:
        _validate_libpq_overrides(env)
    except Exception:
        raise PreflightDiagnosticError("ENVIRONMENT") from None
    try:
        source_trust = _get_trust_config(env)
    except _CaConfigurationError as error:
        raise PreflightDiagnosticError("TLS_CONFIGURATION", error.category) from None
    except Exception:
        raise PreflightDiagnosticError("TLS_CONFIGURATION", "CA_CONFIGURATION_UNEXPECTED") from None
    try:
        libpq_version = _get_libpq_version()
    except Exception:
        raise PreflightDiagnosticError("LIBPQ_RUNTIME") from None
    if source_trust.mode == "system" and libpq_version < 170000:
        raise PreflightDiagnosticError("TLS_CONFIGURATION")

    try:
        url = validate_target_url(env.get("ALEMBIC_DATABASE_URL"), expected)
    except Exception:
        raise PreflightDiagnosticError("TARGET_CONFIGURATION") from None
    try:
        trust, snapshot = _create_ca_snapshot(source_trust)
    except Exception:
        raise PreflightDiagnosticError("CA_SNAPSHOT") from None

    engine = None
    primary_failure = False
    cleanup_failure: str | None = None
    try:
        try:
            engine = _engine_for(url, trust)
            with engine.connect() as connection:
                try:
                    tls_active = _client_tls_active(connection)
                except PreflightDiagnosticError:
                    raise
                if not tls_active:
                    raise PreflightDiagnosticError("TLS_CONNECTION", "TLS_NOT_ACTIVE")
                result = connection.execute(text("SELECT 1")).scalar_one()
                if result != 1:
                    raise PreflightDiagnosticError("DATABASE_CONNECTION", "UNCLASSIFIED_CONNECTION")
        except PreflightDiagnosticError:
            primary_failure = True
            raise
        except KeyboardInterrupt:
            primary_failure = True
            raise
        except Exception as error:
            primary_failure = True
            raise _preflight_connection_error(error) from None
    finally:
        if engine is not None:
            try:
                engine.dispose()
            except BaseException:
                cleanup_failure = "DATABASE_CONNECTION"
        if snapshot is not None:
            try:
                snapshot.cleanup()
            except BaseException:
                cleanup_failure = "CA_SNAPSHOT"
        if cleanup_failure is not None and not primary_failure:
            if cleanup_failure == "CA_SNAPSHOT":
                raise PreflightDiagnosticError("CA_SNAPSHOT") from None
            raise PreflightDiagnosticError("DATABASE_CONNECTION", "UNCLASSIFIED_CONNECTION") from None

    print("TLS_CONNECTIVITY=PASS TLS=VERIFY_FULL SELECT_1=PASS")


def _validate_context(context: _ValidatedExecutionContext, expected: ExpectedTarget) -> None:
    if not isinstance(context, _ValidatedExecutionContext) or context.seal is not _CONTEXT_SEAL:
        raise MigrationPreflightError("Alembic execution requires a validated preflight context")
    if context.target != expected:
        raise MigrationPreflightError("Validated migration target does not match the requested target")
    if _get_libpq_version() != context.libpq_version:
        raise MigrationPreflightError("Psycopg/libpq runtime changed after preflight")
    if context.trust.mode == "system" and context.libpq_version < 170000:
        raise MigrationPreflightError("System trust-store mode requires libpq 17 or newer")
    if os.environ.get("ALEMBIC_DATABASE_URL") != context.raw_url:
        raise MigrationPreflightError("Validated migration target changed after preflight")
    if validate_target_url(context.raw_url, expected) != context.url:
        raise MigrationPreflightError("Validated migration target context is inconsistent")
    _validate_libpq_overrides(os.environ)
    if os.environ.get("PGSSLROOTCERT") != context.source_ca_value:
        raise MigrationPreflightError("Validated CA source setting changed after preflight")
    if os.environ.get(CA_FINGERPRINT_ENV) != context.source_ca_fingerprint:
        raise MigrationPreflightError("Validated CA fingerprint setting changed after preflight")
    if context.snapshot is not None:
        if (
            context.trust.mode != "custom"
            or context.trust.rootcert != str(context.snapshot.path)
            or context.trust.fingerprint != context.snapshot.fingerprint
        ):
            raise MigrationPreflightError("Validated CA snapshot context is inconsistent")
        context.snapshot.verify()
    elif context.trust.mode != "system":
        raise MigrationPreflightError("Custom CA trust requires a validated snapshot")
    else:
        _require_system_trust_support()
    if context.child_environment.get("ALEMBIC_DATABASE_URL") != context.raw_url:
        raise MigrationPreflightError("Validated Alembic subprocess target is inconsistent")
    if context.child_environment.get("DATABASE_URL") != context.raw_url:
        raise MigrationPreflightError("Validated subprocess database target is inconsistent")
    if context.child_environment.get("PGSSLROOTCERT") != context.trust.rootcert:
        raise MigrationPreflightError("Validated subprocess TLS configuration is inconsistent")
    if context.child_environment.get(CA_FINGERPRINT_ENV) != context.trust.fingerprint:
        raise MigrationPreflightError("Validated subprocess CA fingerprint is inconsistent")


def _run_alembic_upgrade(context: _ValidatedExecutionContext, expected: ExpectedTarget) -> None:
    _validate_context(context, expected)
    command_line = [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_CONFIG), "upgrade", "head"]
    child_env = dict(context.child_environment)
    try:
        process = subprocess.Popen(
            command_line,
            cwd=ROOT,
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            _stdout, _stderr = process.communicate()
        except KeyboardInterrupt:
            if not _stop_child_process(process):
                if context.snapshot is not None:
                    context.snapshot.retain_for_active_child = True
                raise MigrationExecutionError("INTERRUPTED", child_stopped=False) from None
            raise MigrationExecutionError("INTERRUPTED", child_stopped=True) from None
        if process.returncode != 0:
            raise MigrationExecutionError("FAILED")
    except MigrationExecutionError:
        raise
    except KeyboardInterrupt:
        raise MigrationExecutionError("INTERRUPTED") from None
    except Exception:
        raise MigrationExecutionError("FAILED") from None


def _stop_child_process(process: subprocess.Popen) -> bool:
    try:
        process.terminate()
    except BaseException:
        pass
    try:
        process.wait(timeout=5)
        return True
    except BaseException:
        pass
    try:
        process.kill()
    except BaseException:
        pass
    try:
        process.wait(timeout=5)
        return True
    except BaseException:
        try:
            return process.poll() is not None
        except BaseException:
            return False


def _sanitize_revision(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        return value
    return "[invalid]"


def _failure_revision(
    context: _ValidatedExecutionContext, expected: ExpectedTarget
) -> _RevisionObservation:
    try:
        values = _read_revision_on_context(context, expected)
    except Exception:
        return _RevisionObservation(False, "UNKNOWN")
    sanitized = tuple(_sanitize_revision(value) for value in values)
    if len(sanitized) > 1:
        return _RevisionObservation(True, "MULTIPLE_HEADS", sanitized)
    if len(sanitized) == 1 and sanitized[0] == EXPECTED_FINAL_REVISION:
        return _RevisionObservation(True, "EXPECTED", sanitized)
    return _RevisionObservation(True, "UNEXPECTED", sanitized or ("base",))


def _report_failed_state(
    status: str,
    context: _ValidatedExecutionContext,
    expected: ExpectedTarget,
    *,
    query_child_active: bool = False,
) -> None:
    if query_child_active:
        print(
            f"MIGRATION_STATUS={status} DATABASE_STATE=UNKNOWN REVISION_QUERY=SKIPPED "
            "REVISION_STATUS=UNKNOWN OBSERVED_REVISIONS=unknown MANUAL_INSPECTION_REQUIRED=YES",
            file=sys.stderr,
        )
        return
    observed = _failure_revision(context, expected)
    query_status = "SUCCEEDED" if observed.query_succeeded else "FAILED"
    values = ",".join(observed.values) if observed.values else "unknown"
    print(
        f"MIGRATION_STATUS={status} DATABASE_STATE=UNKNOWN REVISION_QUERY={query_status} "
        f"REVISION_STATUS={observed.category} OBSERVED_REVISIONS={values} MANUAL_INSPECTION_REQUIRED=YES",
        file=sys.stderr,
    )


def _inspect_final_state(context: _ValidatedExecutionContext, expected: ExpectedTarget) -> None:
    _validate_context(context, expected)
    engine = _engine_for(context.url, context.trust)
    try:
        with engine.connect() as connection:
            validate_live_identity(*_read_tls_identity(connection), context.target)
            revision = validate_current_revision(_read_current_heads(connection), context.known_revisions)
            if revision != EXPECTED_FINAL_REVISION:
                raise MigrationPreflightError("Final Alembic revision does not match the expected head")
            validate_expected_tables(set(inspect(connection).get_table_names(schema="public")))
    finally:
        engine.dispose()


def run(expected: ExpectedTarget) -> None:
    try:
        context = _new_context(expected)
    except MigrationPreflightError:
        raise
    except Exception:
        raise MigrationPreflightError("Preflight database verification failed") from None
    failure: MigrationPreflightError | None = None
    try:
        try:
            _run_alembic_upgrade(context, expected)
        except MigrationPreflightError as error:
            failure = error
        except MigrationExecutionError as error:
            _report_failed_state(
                error.status, context, expected, query_child_active=not error.child_stopped
            )
            failure = MigrationPreflightError(
                "Migration did not complete successfully; no retry or downgrade was attempted"
            )
        except KeyboardInterrupt:
            _report_failed_state("INTERRUPTED", context, expected)
            failure = MigrationPreflightError("Migration was interrupted; no retry or downgrade was attempted")
        except Exception:
            _report_failed_state("FAILED", context, expected)
            failure = MigrationPreflightError("Migration execution failed; database state requires manual inspection")

        if failure is None:
            try:
                _inspect_final_state(context, expected)
            except KeyboardInterrupt:
                _report_failed_state("INTERRUPTED", context, expected)
                failure = MigrationPreflightError("Migration verification was interrupted; inspect the database manually")
            except Exception:
                _report_failed_state("FAILED", context, expected)
                failure = MigrationPreflightError("Migration verification failed; database state requires manual inspection")
    finally:
        if context.snapshot is not None:
            if context.snapshot.retain_for_active_child:
                print("CA_SNAPSHOT_CLEANUP=DEFERRED_ACTIVE_CHILD=YES MANUAL_CLEANUP_REQUIRED=YES", file=sys.stderr)
                if failure is None:
                    failure = MigrationPreflightError("Migration child could not be stopped; database and snapshot require manual inspection")
            else:
                try:
                    context.snapshot.cleanup()
                except BaseException:
                    print("CA_SNAPSHOT_CLEANUP=FAILED MANUAL_CLEANUP_REQUIRED=YES", file=sys.stderr)
                    if failure is None:
                        failure = MigrationPreflightError(
                            "Private CA snapshot cleanup failed; inspect migration state and remove the protected temporary file manually"
                        )
    if failure is not None:
        raise failure from None
    print(f"MIGRATION_STATUS=COMPLETED REVISION={EXPECTED_FINAL_REVISION} TABLES={len(EXPECTED_APPLICATION_TABLES)}")


def diagnose_ca_pem() -> int:
    """Read the configured CA bundle locally and emit structure-only diagnostics."""
    try:
        configured = os.environ.get("PGSSLROOTCERT")
        if configured in (None, "", "system"):
            raise MigrationPreflightError("Configured custom CA bundle is unavailable")
        path = Path(configured)
        if not path.is_absolute():
            raise MigrationPreflightError("Configured custom CA bundle is unavailable")
        _reject_link_components(path)
        resolved = path.resolve(strict=True)
        if not resolved.is_file():
            raise MigrationPreflightError("Configured custom CA bundle is unavailable")
        bundle = resolved.read_bytes()
    except Exception:
        print("CA_PEM_DIAGNOSTIC=FAIL REASON=CA_BUNDLE_UNAVAILABLE")
        return 1

    mozilla_fingerprints = _mozilla_reference_fingerprints()
    report = _inspect_ca_pem_bytes(bundle, mozilla_fingerprints=mozilla_fingerprints)
    print("CA_PEM_DIAGNOSTIC=START")
    print(f"UTF8_BOM={'YES' if report.utf8_bom else 'NO'}")
    print(f"LINE_ENDINGS=CRLF:{report.crlf_count},LF:{report.lf_count},CR:{report.cr_count}")
    print(f"BLANK_LINES={report.blank_lines}")
    print(f"COMMENT_LINES={report.comment_lines}")
    print(f"CERT_BEGIN_MARKERS={report.begin_markers}")
    print(f"CERT_END_MARKERS={report.end_markers}")
    print(f"PEM_STRUCTURE={report.structure_status}")
    print(f"CERTIFICATE_PARSE={report.certificate_parse_status}")
    print(f"NON_POSITIVE_SERIAL_CERTIFICATE_COUNT={len(report.non_positive_serial_certificates)}")
    for certificate_index, subject_fields in report.non_positive_serial_certificates:
        print(
            f"CERTIFICATE_SERIAL_DIAGNOSTIC=INDEX={certificate_index} "
            "SERIAL_STATUS=NON_POSITIVE "
            f"SUBJECT_FIELDS={';'.join(subject_fields)}"
        )
    print(
        "MOZILLA_REFERENCE_BUNDLE="
        f"{'CERTIFI_LOCAL' if mozilla_fingerprints is not None else 'UNAVAILABLE'}"
    )
    for diagnostic in report.selected_certificate_diagnostics:
        print(
            f"CA_CERTIFICATE_DETAIL INDEX={diagnostic.index} "
            f"SHA256={diagnostic.fingerprint_sha256} "
            f"SUBJECT={';'.join(diagnostic.subject_fields)} "
            f"ISSUER={';'.join(diagnostic.issuer_fields)} "
            f"NOT_BEFORE={diagnostic.not_before} NOT_AFTER={diagnostic.not_after} "
            f"BASIC_CONSTRAINTS_CA={diagnostic.ca_status} "
            f"SELF_ISSUED={'YES' if diagnostic.self_issued else 'NO'} "
            f"KEY_USAGE={diagnostic.key_usage} SERIAL_STATUS={diagnostic.serial_status} "
            f"MOZILLA_FINGERPRINT_MATCH={diagnostic.mozilla_match}"
        )
    print("SHA256_PIN_CHECK=NOT_PERFORMED DIAGNOSTIC_ONLY=YES DATABASE_CONNECTION=NOT_ATTEMPTED")
    print(f"HEADING_UNDERLINE_PAIRS_TOTAL={report.heading_underline_pairs}")
    print(f"HEADING_UNDERLINE_MATCHING_PAIRS={len(report.matching_pair_line_numbers)}")
    print(f"HEADING_UNDERLINE_MISMATCHED_PAIRS={len(report.mismatched_pair_line_numbers)}")
    matching_lines = ",".join(f"{heading}-{underline}" for heading, underline in report.matching_pair_line_numbers)
    mismatched_lines = ",".join(f"{heading}-{underline}" for heading, underline in report.mismatched_pair_line_numbers)
    standalone_labels = ",".join(map(str, report.standalone_label_line_numbers))
    standalone_underlines = ",".join(map(str, report.standalone_underline_line_numbers))
    print(f"MATCHING_PAIR_LINE_NUMBERS={matching_lines or 'NONE'}")
    print(f"MISMATCHED_PAIR_LINE_NUMBERS={mismatched_lines or 'NONE'}")
    print(f"STANDALONE_LABEL_COUNT={len(report.standalone_label_line_numbers)}")
    print(f"STANDALONE_LABEL_LINE_NUMBERS={standalone_labels or 'NONE'}")
    print(f"STANDALONE_UNDERLINE_COUNT={len(report.standalone_underline_line_numbers)}")
    print(f"STANDALONE_UNDERLINE_LINE_NUMBERS={standalone_underlines or 'NONE'}")
    pair_lines = {
        line for pair in (*report.matching_pair_line_numbers, *report.mismatched_pair_line_numbers)
        for line in pair
    }
    standalone_lines = set(report.standalone_label_line_numbers) | set(report.standalone_underline_line_numbers)
    unrelated_outside_lines = tuple(
        line_number
        for line_number, category, *_ in report.rejected_lines
        if category == "CA_PEM_OUTSIDE_TEXT" and line_number not in pair_lines | standalone_lines
    )
    print(f"UNRELATED_OUTSIDE_TEXT_COUNT={len(unrelated_outside_lines)}")
    print(f"UNRELATED_OUTSIDE_TEXT_LINE_NUMBERS={','.join(map(str, unrelated_outside_lines)) or 'NONE'}")
    heading_range = (
        f"{report.heading_length_min}-{report.heading_length_max}"
        if report.heading_length_min is not None
        else "NONE"
    )
    underline_range = (
        f"{report.underline_length_min}-{report.underline_length_max}"
        if report.underline_length_min is not None
        else "NONE"
    )
    print(f"HEADING_LENGTH_RANGE={heading_range}")
    print(f"EQUALS_UNDERLINE_LENGTH_RANGE={underline_range}")
    print(
        "UNDERLINE_LENGTH_RELATION="
        f"MATCHES:{report.underline_matches_count},"
        f"EXCEEDS:{report.underline_exceeds_count},"
        f"SHORTER:{report.underline_shorter_count}"
    )
    print(f"ALL_REJECTED_LINES_IN_MATCHING_PAIRS={'YES' if report.all_rejected_lines_paired else 'NO'}")
    print(f"REJECTED_LINE_COUNT={len(report.rejected_lines)}")
    syntax_counts: dict[str, int] = {}
    structure_counts: dict[str, int] = {}
    for _line_number, _category, _characters, syntax_category, safe_structure in report.rejected_lines:
        syntax_counts[syntax_category] = syntax_counts.get(syntax_category, 0) + 1
        structure_counts[safe_structure] = structure_counts.get(safe_structure, 0) + 1
    for syntax_category, count in sorted(syntax_counts.items()):
        print(f"REJECTED_SYNTAX={syntax_category} COUNT={count}")
    for safe_structure, count in sorted(structure_counts.items()):
        print(f"REJECTED_STRUCTURE={safe_structure} COUNT={count}")
    representatives = _representative_rejected_findings(report.rejected_lines, maximum=33)
    for line_number, category, character_categories, syntax_category, safe_structure in representatives[:32]:
        categories = ",".join(character_categories)
        print(
            f"REJECTED_REPRESENTATIVE_LINE={line_number} CATEGORY={category} "
            f"SYNTAX={syntax_category} CHARS={categories} STRUCTURE={safe_structure}"
        )
    if len(representatives) > 32:
        print("REJECTED_REPRESENTATIVES=TRUNCATED")
    maximum_details = 256
    for line_number, category, character_categories, syntax_category, safe_structure in report.rejected_lines[:maximum_details]:
        categories = ",".join(character_categories)
        print(
            f"REJECTED_LINE={line_number} CATEGORY={category} "
            f"SYNTAX={syntax_category} CHARS={categories} STRUCTURE={safe_structure}"
        )
    if len(report.rejected_lines) > maximum_details:
        print("REJECTED_LINE_DETAILS=TRUNCATED")
    print("CA_PEM_DIAGNOSTIC=END")
    return 1 if report.rejected_lines else 0


def preflight_only(expected: ExpectedTarget) -> None:
    """Perform target/TLS/revision checks and always clean a custom CA snapshot."""
    try:
        context = _new_context(expected)
    except MigrationPreflightError:
        raise
    except Exception:
        raise PreflightDiagnosticError("PREFLIGHT_INTERNAL") from None
    cleanup_failed = False
    try:
        if context.current_revision is not None:
            try:
                validate_current_revision([context.current_revision], context.known_revisions)
            except Exception:
                raise PreflightDiagnosticError("DATABASE_REVISION") from None
    finally:
        if context.snapshot is not None:
            try:
                context.snapshot.cleanup()
            except BaseException:
                cleanup_failed = True
    if cleanup_failed:
        raise PreflightDiagnosticError("CA_SNAPSHOT") from None
    revision = context.current_revision or "base"
    print(
        f"PREFLIGHT_STATUS=PASS LIBPQ_VERSION={context.libpq_version} "
        f"CURRENT_REVISION={revision} MIGRATION_ELIGIBLE=YES"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manually apply Twiggy production Alembic migrations")
    parser.add_argument("--expected-host")
    parser.add_argument("--expected-database")
    parser.add_argument("--expected-port", type=int)
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--tls-connectivity-only", action="store_true")
    parser.add_argument(
        "--diagnose-ca-pem",
        action="store_true",
        help="inspect the configured CA bundle locally without connecting to a database",
    )
    parser.add_argument(
        "--diagnostic-details",
        action="store_true",
        help="include allowlisted exception class and SQLSTATE labels on preflight failure",
    )
    args = parser.parse_args(argv)
    if args.diagnose_ca_pem:
        if args.preflight_only or args.tls_connectivity_only or args.diagnostic_details or any(
            value is not None for value in (args.expected_host, args.expected_database, args.expected_port)
        ):
            parser.error("--diagnose-ca-pem cannot be combined with migration or target options")
        return diagnose_ca_pem()
    if args.preflight_only and args.tls_connectivity_only:
        parser.error("--preflight-only and --tls-connectivity-only cannot be combined")
    if args.expected_host is None or args.expected_database is None or args.expected_port is None:
        parser.error("--expected-host, --expected-database, and --expected-port are required")
    if args.diagnostic_details and not (args.preflight_only or args.tls_connectivity_only):
        parser.error("--diagnostic-details requires a non-mutating diagnostic mode")
    try:
        expected = ExpectedTarget(args.expected_host, args.expected_database, args.expected_port)
        if args.tls_connectivity_only:
            tls_connectivity_only(expected)
        elif args.preflight_only:
            preflight_only(expected)
        else:
            run(expected)
    except PreflightDiagnosticError as error:
        output = f"PREFLIGHT_STATUS=FAIL CATEGORY={error.category}"
        if error.subcategory is not None:
            output += f" SUBCATEGORY={error.subcategory}"
        if args.diagnostic_details:
            classes = ",".join(error.safe_exception_classes) or "UNAVAILABLE"
            sqlstate = error.safe_sqlstate or "NONE"
            output += f" EXCEPTION_CLASSES={classes} SQLSTATE={sqlstate}"
        print(output, file=sys.stderr)
        return 1
    except MigrationPreflightError:
        print("PREFLIGHT_STATUS=FAIL CATEGORY=SAFETY_CHECK", file=sys.stderr)
        return 1
    except BaseException:
        print("Migration runner stopped unexpectedly; inspect the database manually", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
