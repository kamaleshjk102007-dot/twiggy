"""Run a local-only Logto CIMD access-token compatibility check.

This is a diagnostic runner, not production authentication code. It never
prints or writes OAuth codes, tokens, or claims. Run with --preflight to check
public metadata only, or --authorize to explicitly start the browser flow.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import secrets
import sys
import time
import unittest
import urllib.parse
import webbrowser
from typing import Any

import httpx
import jwt
from jwt import PyJWKClient


CLIENT_ID = "https://kamaleshjk102007-dot.github.io/twiggy-oauth-cimd/oauth/twiggy-mcp-client.json"
REDIRECT_URI = "http://127.0.0.1:8765/callback"
ISSUER = "https://c9neye.logto.app/oidc"
AUTHORIZATION_ENDPOINT = f"{ISSUER}/auth"
TOKEN_ENDPOINT = f"{ISSUER}/token"
JWKS_URI = f"{ISSUER}/jwks"
RESOURCE = "https://api.twiggy.app/mcp"
REQUESTED_SCOPE = "restaurants:read"
DIAGNOSTIC_ALGORITHMS = ("RS256", "ES384")
TIMEOUT_SECONDS = 8.0
CALLBACK_TIMEOUT_SECONDS = 300
OAUTH_ERROR_CODES = frozenset(
    {
        "access_denied",
        "invalid_client",
        "invalid_grant",
        "invalid_request",
        "invalid_scope",
        "invalid_target",
        "server_error",
        "temporarily_unavailable",
        "unauthorized_client",
        "unsupported_response_type",
    }
)
CALLBACK_CATEGORIES = frozenset(
    {
        "callback_timeout",
        "callback_state_missing_or_duplicate",
        "callback_state_mismatch",
        "oauth_error_unrecognized",
        "authorization_code_missing_or_duplicate",
        "callback_accepted",
    }
    | {f"oauth_error_{code}" for code in OAUTH_ERROR_CODES}
)


class SafeFailure(Exception):
    """A short safe failure code that contains no response or token data."""


def _classify_callback(
    params: dict[str, list[str]] | None,
    expected_state: str,
) -> tuple[str, str | None]:
    """Classify callback parameters without exposing their values."""
    if params is None:
        return "callback_timeout", None

    states = params.get("state", [])
    if len(states) != 1 or not states[0]:
        return "callback_state_missing_or_duplicate", None
    if not secrets.compare_digest(states[0], expected_state):
        return "callback_state_mismatch", None
    if "error" in params:
        errors = params.get("error", [])
        if len(errors) == 1 and errors[0] in OAUTH_ERROR_CODES:
            return f"oauth_error_{errors[0]}", None
        return "oauth_error_unrecognized", None

    codes = params.get("code", [])
    if len(codes) != 1 or not codes[0]:
        return "authorization_code_missing_or_duplicate", None
    return "callback_accepted", codes[0]


def _status(name: str, passed: bool) -> None:
    print(f"{name}={'PASS' if passed else 'FAIL'}")


def _get_json(url: str) -> tuple[dict[str, Any], str, int]:
    try:
        response = httpx.get(url, timeout=TIMEOUT_SECONDS, follow_redirects=False)
        status_code = response.status_code
        content_type = response.headers.get("content-type", "")
        if status_code != 200:
            raise SafeFailure("PUBLIC_METADATA_UNAVAILABLE")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SafeFailure("PUBLIC_METADATA_NOT_JSON") from exc
        if not isinstance(payload, dict):
            raise SafeFailure("PUBLIC_METADATA_INVALID")
        return payload, content_type, status_code
    except SafeFailure:
        raise
    except Exception as exc:  # no exception detail: keep output sanitized
        raise SafeFailure("PUBLIC_METADATA_UNAVAILABLE") from exc


def preflight() -> dict[str, str]:
    """Verify public client metadata and OIDC discovery without OAuth."""
    results: dict[str, str] = {}

    cimd, cimd_content_type, cimd_status = _get_json(CLIENT_ID)
    checks = {
        "cimd_http_200": cimd_status == 200,
        "cimd_json_content_type": "application/json" in cimd_content_type.lower(),
        "cimd_client_id_matches_url": cimd.get("client_id") == CLIENT_ID,
        "cimd_callback_matches": isinstance(cimd.get("redirect_uris"), list)
        and REDIRECT_URI in cimd["redirect_uris"],
        "cimd_public_client_none": cimd.get("token_endpoint_auth_method") == "none",
        "cimd_no_client_secret": "client_secret" not in cimd,
    }
    for name, passed in checks.items():
        _status(name, passed)
        results[name] = "PASS" if passed else "FAIL"
    if not all(checks.values()):
        raise SafeFailure("CIMD_PREFLIGHT_FAILED")

    discovery_url = f"{ISSUER}/.well-known/openid-configuration"
    discovery, _content_type, _status_code = _get_json(discovery_url)
    oidc_checks = {
        "oidc_issuer_matches": discovery.get("issuer") == ISSUER,
        "oidc_authorization_endpoint_matches": discovery.get("authorization_endpoint") == AUTHORIZATION_ENDPOINT,
        "oidc_token_endpoint_matches": discovery.get("token_endpoint") == TOKEN_ENDPOINT,
        "oidc_jwks_uri_matches": discovery.get("jwks_uri") == JWKS_URI,
        "oidc_pkce_s256": isinstance(discovery.get("code_challenge_methods_supported"), list)
        and "S256" in discovery["code_challenge_methods_supported"],
        "oidc_cimd_supported": discovery.get("client_id_metadata_document_supported") is True,
        "oidc_public_client_auth_none": isinstance(discovery.get("token_endpoint_auth_methods_supported"), list)
        and "none" in discovery["token_endpoint_auth_methods_supported"],
        "oidc_authorization_code_supported": isinstance(discovery.get("grant_types_supported"), list)
        and "authorization_code" in discovery["grant_types_supported"],
    }
    for name, passed in oidc_checks.items():
        _status(name, passed)
        results[name] = "PASS" if passed else "FAIL"
    if not all(oidc_checks.values()):
        raise SafeFailure("OIDC_PREFLIGHT_FAILED")
    return results


class _CallbackServer(http.server.HTTPServer):
    def __init__(self, state: str):
        self.expected_state = state
        self.authorization_code: str | None = None
        self.callback_category: str | None = None
        super().__init__(("127.0.0.1", 8765), _CallbackHandler)
        self.timeout = CALLBACK_TIMEOUT_SECONDS


class _CallbackHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, _format: str, *_args: Any) -> None:
        # BaseHTTPRequestHandler logs the callback path, which contains code
        # and state query values. Suppress access logs completely.
        return

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path != "/callback":
            self.send_error(404)
            return
        params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        server: _CallbackServer = self.server  # type: ignore[assignment]
        server.callback_category, server.authorization_code = _classify_callback(
            params, server.expected_state
        )
        if server.callback_category == "callback_accepted":
            message = "Authorization response received. You may close this tab."
        else:
            message = "Authorization response rejected. You may close this tab."

        body = (
            "<!doctype html><meta charset=utf-8>"
            "<meta name=referrer content=no-referrer>"
            "<title>Twiggy OAuth test</title>"
            f"<p>{message}</p>"
            "<script>history.replaceState(null,'',location.pathname)</script>"
        ).encode("utf-8")
        self.send_response(200 if server.callback_category == "callback_accepted" else 400)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(body)


def _verify_access_token(access_token: str, token_scope: str | None) -> None:
    """Verify an in-memory token against a fixed diagnostic allowlist."""
    try:
        header = jwt.get_unverified_header(access_token)
        algorithm = header.get("alg")
        kid = header.get("kid")
        if algorithm not in DIAGNOSTIC_ALGORITHMS or not isinstance(kid, str) or not kid:
            raise SafeFailure("TOKEN_ALGORITHM_OR_KID_UNSUPPORTED")

        jwks = PyJWKClient(JWKS_URI, cache_keys=False, cache_jwk_set=True, lifespan=120, timeout=TIMEOUT_SECONDS)
        signing_jwk = jwks.get_signing_key(kid)
        if (
            signing_jwk.key_id != kid
            or signing_jwk.algorithm_name != algorithm
            or signing_jwk.public_key_use not in (None, "sig")
        ):
            raise SafeFailure("JWKS_KEY_MISMATCH")

        key = signing_jwk.key
        if algorithm == "RS256":
            key_profile_ok = signing_jwk.key_type == "RSA" and getattr(key, "key_size", 0) >= 2048
            key_profile = "RSA-2048+"
        else:
            key_profile_ok = (
                signing_jwk.key_type == "EC"
                and getattr(getattr(key, "curve", None), "name", None) == "secp384r1"
            )
            key_profile = "EC-P-384"
        if not key_profile_ok:
            raise SafeFailure("JWKS_KEY_PROFILE_MISMATCH")

        claims = jwt.decode(
            access_token,
            key,
            algorithms=[algorithm],
            issuer=ISSUER,
            audience=RESOURCE,
            options={"require": ["iss", "sub", "aud", "exp", "iat"]},
        )
        if claims.get("iss") != ISSUER:
            raise SafeFailure("ISSUER_MISMATCH")
        audience = claims.get("aud")
        audience_ok = audience == RESOURCE or audience == [RESOURCE]
        if not audience_ok:
            raise SafeFailure("AUDIENCE_MISMATCH")
        scope_claim = claims.get("scope")
        if not isinstance(scope_claim, str) or set(scope_claim.split()) != {REQUESTED_SCOPE}:
            raise SafeFailure("GRANTED_SCOPE_MISMATCH")
        if token_scope is not None and set(token_scope.split()) != {REQUESTED_SCOPE}:
            raise SafeFailure("TOKEN_RESPONSE_SCOPE_MISMATCH")
    except SafeFailure:
        raise
    except Exception as exc:  # no exception detail: it may contain token data
        raise SafeFailure("TOKEN_VERIFICATION_FAILED") from exc

    # Print only non-personal verification outcomes; never print kid or claims.
    print(f"access_token_algorithm={algorithm}")
    print(f"jwks_key_profile={key_profile}")
    print("kid_match=PASS")
    print("signature=PASS")
    print("issuer=PASS")
    print("audience=PASS")
    print("expiry_and_time_claims=PASS")
    print("scope_exactly_restaurants_read=PASS")
    print(f"production_validator_rs256_compatible={'PASS' if algorithm == 'RS256' else 'FAIL'}")


def authorize() -> None:
    preflight()
    print("preflight=PASS")
    confirmation = input("Type START-OAUTH to open the Logto authorization page: ")
    if confirmation != "START-OAUTH":
        print("oauth_started=NO")
        return

    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    query = urllib.parse.urlencode(
        {
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": REQUESTED_SCOPE,
            "resource": RESOURCE,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "state": state,
        }
    )
    authorization_url = f"{AUTHORIZATION_ENDPOINT}?{query}"

    try:
        server = _CallbackServer(state)
    except OSError as exc:
        raise SafeFailure("LOOPBACK_BIND_FAILED") from exc

    try:
        print("callback_listener=127.0.0.1:8765")
        opened = webbrowser.open(authorization_url, new=1, autoraise=True)
        if not opened:
            raise SafeFailure("BROWSER_OPEN_FAILED")
        deadline = time.monotonic() + CALLBACK_TIMEOUT_SECONDS
        while server.callback_category is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                server.callback_category = "callback_timeout"
                break
            server.timeout = remaining
            server.handle_request()
        if server.callback_category != "callback_accepted" or not server.authorization_code:
            raise SafeFailure(server.callback_category or "callback_timeout")
        print("callback_accepted")

        try:
            response = httpx.post(
                TOKEN_ENDPOINT,
                data={
                    "grant_type": "authorization_code",
                    "client_id": CLIENT_ID,
                    "code": server.authorization_code,
                    "redirect_uri": REDIRECT_URI,
                    "code_verifier": verifier,
                    "resource": RESOURCE,
                },
                headers={"Accept": "application/json"},
                timeout=TIMEOUT_SECONDS,
                follow_redirects=False,
            )
            if response.status_code != 200:
                raise SafeFailure("TOKEN_EXCHANGE_FAILED")
            token_response = response.json()
        except SafeFailure:
            raise
        except Exception as exc:
            raise SafeFailure("TOKEN_EXCHANGE_FAILED") from exc

        if not isinstance(token_response, dict) or not isinstance(token_response.get("access_token"), str):
            raise SafeFailure("ACCESS_TOKEN_NOT_RETURNED")
        access_token = token_response.pop("access_token")
        granted_scope = token_response.get("scope")
        if granted_scope is not None and not isinstance(granted_scope, str):
            raise SafeFailure("TOKEN_RESPONSE_SCOPE_INVALID")
        # Any unexpected refresh or ID token is discarded without inspection.
        token_response.clear()
        del token_response
        _verify_access_token(access_token, granted_scope)
        del access_token
        server.authorization_code = None
        verifier = ""
        print("oauth_test=PASS")
    finally:
        server.server_close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--preflight", action="store_true", help="Check public metadata only; no OAuth request.")
    modes.add_argument("--authorize", action="store_true", help="After preflight, require confirmation and start OAuth.")
    modes.add_argument("--self-test", action="store_true", help="Test callback classification only; no network or OAuth.")
    args = parser.parse_args()
    try:
        if args.preflight:
            preflight()
            print("preflight=PASS")
        elif args.self_test:
            _CallbackClassificationTests.run_tests()
        else:
            authorize()
        return 0
    except SafeFailure as exc:
        category = str(exc)
        if category in CALLBACK_CATEGORIES:
            print(category)
        else:
            print(f"test_status=BLOCKED ({category})")
        return 1
    except KeyboardInterrupt:
        print("test_status=STOPPED")
        return 130


class _CallbackClassificationTests(unittest.TestCase):
    def test_callback_timeout(self) -> None:
        self.assertEqual(_classify_callback(None, "expected-state"), ("callback_timeout", None))

    def test_state_missing_or_duplicate(self) -> None:
        self.assertEqual(
            _classify_callback({"code": ["synthetic"]}, "expected-state"),
            ("callback_state_missing_or_duplicate", None),
        )
        self.assertEqual(
            _classify_callback(
                {"state": ["expected-state", "expected-state"], "code": ["synthetic"]},
                "expected-state",
            ),
            ("callback_state_missing_or_duplicate", None),
        )

    def test_state_mismatch(self) -> None:
        self.assertEqual(
            _classify_callback({"state": ["different-state"], "code": ["synthetic"]}, "expected-state"),
            ("callback_state_mismatch", None),
        )

    def test_recognized_oauth_error_code(self) -> None:
        self.assertEqual(
            _classify_callback(
                {"state": ["expected-state"], "error": ["invalid_scope"]},
                "expected-state",
            ),
            ("oauth_error_invalid_scope", None),
        )

    def test_unknown_oauth_error_code_is_not_returned(self) -> None:
        self.assertEqual(
            _classify_callback(
                {
                    "state": ["expected-state"],
                    "error": ["untrusted-private-value"],
                    "error_description": ["synthetic private description"],
                },
                "expected-state",
            ),
            ("oauth_error_unrecognized", None),
        )
        self.assertEqual(
            _classify_callback(
                {"state": ["expected-state"], "error": ["invalid_scope", "access_denied"]},
                "expected-state",
            ),
            ("oauth_error_unrecognized", None),
        )

    def test_authorization_code_missing_or_duplicate(self) -> None:
        self.assertEqual(
            _classify_callback({"state": ["expected-state"]}, "expected-state"),
            ("authorization_code_missing_or_duplicate", None),
        )
        self.assertEqual(
            _classify_callback(
                {"state": ["expected-state"], "code": ["synthetic", "synthetic"]},
                "expected-state",
            ),
            ("authorization_code_missing_or_duplicate", None),
        )

    def test_callback_accepted(self) -> None:
        self.assertEqual(
            _classify_callback({"state": ["expected-state"], "code": ["synthetic"]}, "expected-state"),
            ("callback_accepted", "synthetic"),
        )

    @classmethod
    def run_tests(cls) -> None:
        result = unittest.TextTestRunner(stream=_QuietStream()).run(unittest.defaultTestLoader.loadTestsFromTestCase(cls))
        if not result.wasSuccessful():
            raise SafeFailure("CALLBACK_DIAGNOSTIC_TESTS_FAILED")
        print("callback_diagnostic_tests=PASS")


class _QuietStream:
    """Discard unittest detail so test data and callback values are never echoed."""

    def write(self, _text: str) -> None:
        return

    def flush(self) -> None:
        return


if __name__ == "__main__":
    sys.exit(main())
