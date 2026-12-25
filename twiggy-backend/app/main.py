"""Twiggy FastAPI application entry point."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import account_connections, auth, cart, genie, orders, profile, restaurants
from app.core.config import settings, validate_production_settings
from app.core.exceptions import register_exception_handlers
from app.workers.order_simulator import run_order_simulator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("twiggy.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.mcp.server import mcp

    validate_production_settings()
    simulator_task: asyncio.Task | None = None
    async with mcp.session_manager.run():
        if settings.order_simulator_enabled:
            simulator_task = asyncio.create_task(run_order_simulator())
        try:
            yield
        finally:
            if simulator_task is not None:
                simulator_task.cancel()
                with suppress(asyncio.CancelledError):
                    await simulator_task


app = FastAPI(
    title=settings.app_name,
    version=settings.api_version,
    description="Twiggy Phase 2 backend: catalog, cart, orders, Genie agent and MCP server.",
    lifespan=lifespan,
)

register_exception_handlers(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)


@app.get("/health", tags=["meta"])
def health():
    return {"status": "ok", "service": settings.app_name, "version": settings.api_version}


@app.get("/api/meta", tags=["meta"])
def meta():
    return {
        "version": settings.api_version,
        "approvalThreshold": settings.approval_threshold,
        "confirmationTtlMinutes": settings.confirmation_ttl_minutes,
        "orderTimeScale": settings.order_time_scale,
        "aiProvider": settings.ai_provider,
    }


def _oauth_protected_resource_metadata() -> dict:
    """Public RFC 9728 metadata; this describes OAuth but exposes no tool data."""
    return {
        "resource": settings.mcp_oauth_resource,
        "authorization_servers": [settings.logto_issuer],
        "scopes_supported": settings.mcp_oauth_scopes,
        "bearer_methods_supported": ["header"],
    }


@app.get("/.well-known/oauth-protected-resource/mcp", include_in_schema=False)
def oauth_protected_resource_metadata_for_mcp():
    return _oauth_protected_resource_metadata()


@app.get("/.well-known/oauth-protected-resource", include_in_schema=False)
def oauth_protected_resource_metadata_root():
    # Root fallback for clients that probe the origin-level RFC 9728 URI.
    return _oauth_protected_resource_metadata()


app.include_router(auth.router)
app.include_router(auth.eval_router)
app.include_router(account_connections.router)
app.include_router(profile.router)
app.include_router(restaurants.router)
app.include_router(restaurants.media_router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(genie.router)

# MCP Streamable HTTP endpoint at POST /mcp (mounted last so REST routes win).
from app.mcp.server import mcp_http_app  # noqa: E402

app.mount("/", mcp_http_app)
