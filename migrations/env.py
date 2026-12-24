"""Configure Alembic to run synchronous migrations against application metadata."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlalchemy.engine import make_url

from escalane.config.settings import get_settings
from escalane.persistence import models as _models  # noqa: F401
from escalane.persistence.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _sync_db_url() -> str:
    """Convert async application URLs to drivers Alembic can use synchronously."""
    url = os.getenv("DATABASE_URL") or get_settings().database_url
    url = str(url)
    _DRIVER_MAP = {
        "postgresql+asyncpg://": "postgresql+psycopg://",
        "postgresql+psycopg2://": "postgresql+psycopg://",
    }
    for async_prefix, sync_prefix in _DRIVER_MAP.items():
        if url.startswith(async_prefix):
            return _with_sslmode(url.replace(async_prefix, sync_prefix, 1))
    return url


def _with_sslmode(url: str) -> str:
    """Rename the TLS option: asyncpg calls it ``ssl``, psycopg calls it ``sslmode``."""
    parsed = make_url(url)
    mode = parsed.query.get("ssl")
    if not isinstance(mode, str):
        return url
    return (
        parsed.difference_update_query(["ssl"])
        .update_query_dict({"sslmode": mode})
        .render_as_string(hide_password=False)
    )


def run_migrations_offline() -> None:
    """Render migrations without a database connection for review or tooling."""
    url = _sync_db_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Validate runtime settings and apply migrations through a live connection."""
    get_settings().validate_runtime_configuration()
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = _sync_db_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
