from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.core.config import settings


def build_engine(url: str | None = None) -> Engine:
    database_url = url or settings.database_url
    kwargs: dict = {"pool_pre_ping": True, "echo": settings.database_echo}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_size"] = settings.db_pool_size
        kwargs["max_overflow"] = settings.db_max_overflow
    return create_engine(database_url, **kwargs)


engine: Engine = build_engine()
