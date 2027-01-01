"""Lazy SQLAlchemy 2.0 engine and session management.

No database connection is opened at module import time so unit tests and CLI
utilities can run cleanly without a live PostgreSQL server.
"""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from invoice_intel.core.config import get_settings
from invoice_intel.core.exceptions import ConfigurationError


class Base(DeclarativeBase):
    """Shared SQLAlchemy declarative base for all ORM models."""


def create_engine_from_url(database_url: str, *, echo: bool = False) -> Engine:
    """Create a SQLAlchemy engine tuned for low-overhead local execution."""
    kwargs: dict[str, Any] = {"echo": echo, "future": True}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 3
        kwargs["max_overflow"] = 2
        kwargs["connect_args"] = {"connect_timeout": 3}
    return create_engine(database_url, **kwargs)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Return process-wide cached SQLAlchemy engine configured from `DATABASE_URL`."""
    settings = get_settings()
    if settings.database_url is None:
        raise ConfigurationError(
            "DATABASE_URL is not configured. Copy .env.example to .env and set DATABASE_URL."
        )
    return create_engine_from_url(
        settings.database_url.get_secret_value(),
        echo=settings.db_echo,
    )


def get_session_factory() -> sessionmaker[Session]:
    """Return a session factory bound to the configured engine."""
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped DB session."""
    session_local = get_session_factory()
    session = session_local()
    try:
        yield session
    finally:
        session.close()


def check_db_connection(engine: Engine | None = None) -> str:
    """Check DB connectivity without leaking credentials or internal tracebacks."""
    try:
        target = engine or get_engine()
    except ConfigurationError:
        return "unconfigured"
    try:
        with target.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "connected"
    except Exception:
        return "unavailable"
