"""Alembic environment — async-aware, reads DATABASE_URL from app settings.

Key design choices:
- Uses asyncio.run(run_async_migrations()) so Alembic (which is synchronous)
  can drive an async SQLAlchemy engine.
- Imports app.db.models so SQLAlchemy registers all table definitions in
  Base.metadata before autogenerate inspects it.
- Never reads the URL from alembic.ini; always reads from Settings so the
  real credentials stay in .env and out of version control.
"""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

# Import models so their tables are registered in Base.metadata.
import app.db.models  # noqa: F401
from app.core.config import get_settings
from app.db.base import Base

# Alembic Config object (gives access to alembic.ini values).
config = context.config

# Wire Python logging to alembic.ini's [loggers] section if present.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# The metadata Alembic compares against to detect schema drift.
target_metadata = Base.metadata


def _get_url() -> str:
    url = get_settings().DATABASE_URL
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Add it to .env before running alembic commands."
        )
    return url


def run_migrations_offline() -> None:
    """Emit raw SQL without connecting — useful for review or air-gapped deploys."""
    context.configure(
        url=_get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and run migrations inside a sync-bridge connection."""
    engine = create_async_engine(_get_url())
    # run_sync lets Alembic's synchronous migration code use the async connection.
    async with engine.connect() as conn:
        await conn.run_sync(_run_migrations_with_connection)
    await engine.dispose()


def _run_migrations_with_connection(sync_conn: object) -> None:
    context.configure(
        connection=sync_conn,  # type: ignore[arg-type]
        target_metadata=target_metadata,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Entry point for the normal 'alembic upgrade' workflow."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
