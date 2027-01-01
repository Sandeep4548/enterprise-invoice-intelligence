"""Alembic migration environment reading `DATABASE_URL` securely from AppSettings."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool

from invoice_intel.core.config import get_settings
from invoice_intel.core.exceptions import ConfigurationError
from invoice_intel.repositories import Base  # noqa: F401 - imports all M2 models

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _get_database_url() -> str:
    configured = config.get_main_option("sqlalchemy.url")
    if configured:
        return configured
    settings = get_settings()
    if settings.database_url is None:
        raise ConfigurationError(
            "DATABASE_URL is not set. Copy .env.example to .env and configure PostgreSQL URL."
        )
    return settings.database_url.get_secret_value()


def run_migrations_offline() -> None:
    """Run migrations without opening a live DB connection."""
    url = _get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations using a live SQLAlchemy engine."""
    from sqlalchemy import create_engine

    connectable = create_engine(_get_database_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
