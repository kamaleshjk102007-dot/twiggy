"""Application configuration loaded from environment / .env file."""
from __future__ import annotations

import hashlib
import hmac
import os
import stat
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
PRODUCTION_DATABASE_HOST = "ep-morning-bread-bilsl59e-pooler.c-5.ap-southeast-1.aws.neon.tech"
PRODUCTION_DATABASE_NAME = "neondb"
PRODUCTION_DATABASE_PORT = 5432
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Twiggy API"
    app_env: str = "development"
    api_version: str = "2.0.0"

    database_url: str = "postgresql+psycopg://postgres:@127.0.0.1:51555/twiggy"
    database_echo: bool = False
    db_pool_size: int = 8
    db_max_overflow: int = 12

    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""

    jwt_secret: str = "dev-only-secret-change-me-in-production-please-0123456789"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30

    ai_provider: str = "gemini"
    # Deprecated compatibility setting. Providers intentionally ignore AI_MODEL;
    # use the independent provider-specific model variables below.
    ai_model: str = ""
    gemini_model: str = DEFAULT_GEMINI_MODEL
    groq_model: str = DEFAULT_GROQ_MODEL
    gemini_api_key: str = ""
    groq_api_key: str = ""
    ai_max_tool_rounds: int = Field(default=12)
    ai_timeout_seconds: float = 45.0
    ai_max_output_tokens: int = 1200

    frontend_url: str = "http://localhost:3000"
    public_base_url: str = "http://localhost:8000"
    cors_origins: str = ""
    mcp_allowed_hosts_csv: str = Field(default="", alias="MCP_ALLOWED_HOSTS")
    mcp_allowed_origins_csv: str = Field(default="", alias="MCP_ALLOWED_ORIGINS")
    # Local mode preserves the existing Twiggy JWT workflow in development/tests.
    # Production startup requires Logto mode so HS256 tokens cannot bypass OAuth.
    mcp_auth_mode: str = "local"
    logto_issuer: str = "https://c9neye.logto.app/oidc"
    logto_jwks_uri: str = "https://c9neye.logto.app/oidc/jwks"
    logto_client_id: str = ""
    logto_client_secret: SecretStr = SecretStr("")
    logto_redirect_uri: str = ""
    logto_link_scopes: str = "openid"
    mcp_oauth_resource: str = "https://twiggy-backend-n1g5.onrender.com/mcp"
    logto_jwks_cache_seconds: int = 300
    logto_jwks_timeout_seconds: float = 5.0

    approval_threshold: int = 2000
    confirmation_ttl_minutes: int = 10
    tax_rate: float = 0.05
    discount_threshold: int = 600
    discount_percent: float = 0.10
    discount_cap: int = 100

    order_simulator_enabled: bool = True
    order_time_scale: float = 12.0
    order_simulator_interval_seconds: float = 1.5

    eval_token_secret: str = ""
    auth_rate_limit_per_minute: int = 60
    mcp_auth_rate_limit_per_minute: int = 120
    mcp_read_rate_limit_per_minute: int = 60
    mcp_write_rate_limit_per_minute: int = 20
    mcp_order_rate_limit_per_minute: int = 5

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    @property
    def allowed_origins(self) -> list[str]:
        origins = {self.frontend_url.rstrip("/")}
        for extra in self.cors_origins.split(","):
            if extra.strip():
                origins.add(extra.strip().rstrip("/"))
        # Local development conveniences
        if not self.is_production:
            origins.update({"http://localhost:3000", "http://127.0.0.1:3000"})
        return sorted(origins)

    @property
    def mcp_allowed_hosts(self) -> list[str]:
        configured = [host.strip() for host in self.mcp_allowed_hosts_csv.split(",") if host.strip()]
        if configured:
            return configured
        if not self.is_production:
            return ["localhost:8000", "127.0.0.1:8000", "testserver"]
        return []

    @property
    def mcp_allowed_origins(self) -> list[str]:
        configured = [origin.strip().rstrip("/") for origin in self.mcp_allowed_origins_csv.split(",") if origin.strip()]
        if configured:
            return configured
        if not self.is_production:
            return ["http://localhost:3000", "http://127.0.0.1:3000"]
        return []

    @property
    def mcp_oauth_scopes(self) -> list[str]:
        return [
            "restaurants:read",
            "cart:read",
            "cart:write",
            "orders:preview",
            "orders:approve",
            "orders:place",
            "orders:track",
            "orders:cancel",
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


def production_ca_diagnostic(environment: Mapping[str, str] | None = None) -> dict[str, bool | str]:
    """Return sanitized CA-file facts for startup diagnosis without changing validation.

    Only booleans and fixed category labels are returned. The configured path,
    pin, certificate bytes, and underlying exception details are never exposed.
    """
    active_environment = os.environ if environment is None else environment
    path_value = active_environment.get("PGSSLROOTCERT", "")
    pin_value = active_environment.get("TWIGGY_PGSSLROOTCERT_SHA256", "").lower()
    file_exists = False
    file_readable = False
    regular_file = False
    sha256_match = False
    bundle: bytes | None = None

    if path_value:
        try:
            from scripts import run_production_migrations as migration_runner

            path = migration_runner._resolve_ca_bundle_path(path_value)
            file_info = path.lstat()
            file_exists = True
            is_reparse_point = bool(
                getattr(file_info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            )
            regular_file = (
                stat.S_ISREG(file_info.st_mode)
                and not stat.S_ISLNK(file_info.st_mode)
                and not is_reparse_point
            )
            if regular_file:
                bundle = path.read_bytes()
                file_readable = True
        except Exception:
            pass

    if bundle is not None and len(pin_value) == 64:
        try:
            int(pin_value, 16)
            sha256_match = hmac.compare_digest(hashlib.sha256(bundle).hexdigest(), pin_value)
        except (ValueError, TypeError):
            sha256_match = False

    if not path_value or not file_exists or not regular_file or not file_readable:
        category = "CA_PATH_INVALID"
    elif len(pin_value) != 64:
        category = "CA_PIN_INVALID"
    else:
        try:
            int(pin_value, 16)
        except (ValueError, TypeError):
            category = "CA_PIN_INVALID"
        else:
            if not sha256_match:
                category = "CA_PIN_MISMATCH"
            else:
                # This startup log is intentionally a cheap diagnostic. The
                # mandatory production validator below performs full PEM and
                # certificate-policy validation before serving requests.
                category = "CA_PIN_MATCHED_PENDING_VALIDATION"

    return {
        "file_exists": file_exists,
        "file_readable": file_readable,
        "regular_file": regular_file,
        "sha256_match": sha256_match,
        "validation_category": category,
    }


def _production_database_configuration_errors(
    database_url: str,
    environment: Mapping[str, str] | None = None,
) -> list[str]:
    """Check the production DB target and its libpq TLS trust configuration.

    The migration runner owns the canonical URL and CA validation rules. Reuse
    those validators so the runtime and the manual migration path fail closed
    under the same conditions. Only constant, sanitized errors leave this
    function; validator exceptions can contain local paths or other details.
    """
    from scripts.run_production_migrations import (
        ExpectedTarget,
        validate_libpq_environment,
        validate_target_url,
    )

    errors: list[str] = []
    target = ExpectedTarget(
        PRODUCTION_DATABASE_HOST,
        PRODUCTION_DATABASE_NAME,
        PRODUCTION_DATABASE_PORT,
    )
    try:
        validate_target_url(database_url, target)
    except Exception:
        errors.append(
            "DATABASE_URL must use the approved Neon host, database, port, and sslmode=verify-full"
        )

    try:
        trust = validate_libpq_environment(os.environ if environment is None else environment)
        if trust.mode != "custom":
            errors.append("PGSSLROOTCERT must point to a pinned production CA bundle")
    except Exception:
        errors.append("PGSSLROOTCERT and TWIGGY_PGSSLROOTCERT_SHA256 must validate a production CA bundle")
    return errors


def validate_production_settings() -> None:
    """Reject unsafe defaults and incomplete network allowlists in production."""
    if settings.mcp_auth_mode.lower() not in {"local", "logto"}:
        raise RuntimeError("MCP_AUTH_MODE must be either 'local' or 'logto'")
    if not settings.is_production:
        return
    errors: list[str] = []
    errors.extend(_production_database_configuration_errors(settings.database_url))
    if settings.order_simulator_enabled:
        errors.append("ORDER_SIMULATOR_ENABLED must be false in production")
    if settings.mcp_auth_mode.lower() != "logto":
        errors.append("MCP_AUTH_MODE must be 'logto' in production")
    if not settings.logto_issuer.startswith("https://"):
        errors.append("LOGTO_ISSUER must use HTTPS in production")
    if not settings.logto_jwks_uri.startswith("https://"):
        errors.append("LOGTO_JWKS_URI must use HTTPS in production")
    if not settings.logto_client_id.strip():
        errors.append("LOGTO_CLIENT_ID is required for account linking in production")
    if not settings.logto_client_secret.get_secret_value():
        errors.append("LOGTO_CLIENT_SECRET is required for account linking in production")
    redirect_url = urlparse(settings.logto_redirect_uri)
    if redirect_url.scheme.lower() != "https" or not redirect_url.netloc:
        errors.append("LOGTO_REDIRECT_URI must be an HTTPS callback URL in production")
    elif redirect_url.path != "/api/auth/connections/chatgpt/callback":
        errors.append("LOGTO_REDIRECT_URI must use /api/auth/connections/chatgpt/callback")
    elif public_host := urlparse(settings.public_base_url).netloc:
        if redirect_url.netloc.lower() != public_host.lower():
            errors.append("LOGTO_REDIRECT_URI host must match PUBLIC_BASE_URL")
    if "openid" not in settings.logto_link_scopes.split():
        errors.append("LOGTO_LINK_SCOPES must include openid")
    resource_url = urlparse(settings.mcp_oauth_resource)
    if resource_url.scheme != "https" or not resource_url.netloc or resource_url.path != "/mcp":
        errors.append("MCP_OAUTH_RESOURCE must be the canonical HTTPS MCP URL ending in /mcp")
    if settings.jwt_secret == "dev-only-secret-change-me-in-production-please-0123456789" or len(settings.jwt_secret) < 32:
        errors.append("JWT_SECRET must be a strong production secret of at least 32 characters")
    public_url = urlparse(settings.public_base_url)
    if public_url.scheme.lower() != "https" or not public_url.netloc:
        errors.append("PUBLIC_BASE_URL must use HTTPS in production")
    frontend_url = urlparse(settings.frontend_url)
    if frontend_url.scheme.lower() != "https" or not frontend_url.netloc:
        errors.append("FRONTEND_URL must use HTTPS in production")
    if any(urlparse(origin).scheme.lower() != "https" for origin in settings.allowed_origins):
        errors.append("Allowed browser origins must use HTTPS in production")
    if public_url.netloc and resource_url.netloc.lower() != public_url.netloc.lower():
        errors.append("MCP_OAUTH_RESOURCE host must match PUBLIC_BASE_URL")
    if not settings.mcp_allowed_hosts:
        errors.append("MCP_ALLOWED_HOSTS must list the production MCP host")
    elif public_url.netloc and public_url.netloc.lower() not in {host.lower() for host in settings.mcp_allowed_hosts}:
        errors.append("MCP_ALLOWED_HOSTS must include the host configured in PUBLIC_BASE_URL")
    if not settings.mcp_allowed_origins:
        errors.append("MCP_ALLOWED_ORIGINS must list the allowed production web origins")
    elif any(not origin.lower().startswith("https://") for origin in settings.mcp_allowed_origins):
        errors.append("MCP_ALLOWED_ORIGINS must use HTTPS origins in production")
    if errors:
        raise RuntimeError("Unsafe Twiggy production configuration: " + "; ".join(errors))
