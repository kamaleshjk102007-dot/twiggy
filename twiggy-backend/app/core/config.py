"""Application configuration loaded from environment / .env file."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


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
    ai_model: str = ""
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
    mcp_oauth_resource: str = "https://api.twiggy.app/mcp"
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


def validate_production_settings() -> None:
    """Reject unsafe defaults and incomplete network allowlists in production."""
    if settings.mcp_auth_mode.lower() not in {"local", "logto"}:
        raise RuntimeError("MCP_AUTH_MODE must be either 'local' or 'logto'")
    if not settings.is_production:
        return
    errors: list[str] = []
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
