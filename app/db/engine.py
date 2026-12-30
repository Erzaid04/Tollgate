"""Async SQLAlchemy engine and session factory.

The engine is created lazily (only when get_engine() is first called) so that
importing the app module does NOT require a live DATABASE_URL.  This keeps all
52 existing tests working without any database connection.
"""

from collections.abc import AsyncIterator

from fastapi import Depends
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings

# Module-level singletons; None until first call to get_engine().
_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine(settings: Settings | None = None) -> AsyncEngine:
    """Return (and lazily create) the shared async engine.

    Pass a Settings instance explicitly in tests that need to override the URL.
    """
    global _engine, _session_factory
    if _engine is None:
        cfg = settings or get_settings()
        if not cfg.DATABASE_URL:
            raise RuntimeError(
                "DATABASE_URL is not set. "
                "Add it to .env or pass it as an environment variable."
            )
        # pool_pre_ping=True: test the connection before handing it to a session,
        # so stale connections after a Postgres restart are recycled automatically.
        _engine = create_async_engine(
            cfg.DATABASE_URL,
            pool_pre_ping=True,
            echo=False,  # set True temporarily to log all SQL during debugging
        )
        _session_factory = async_sessionmaker(
            bind=_engine,
            expire_on_commit=False,  # keep ORM objects usable after commit
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the session factory, initialising the engine if needed."""
    get_engine()
    assert _session_factory is not None
    return _session_factory


def reset_engine() -> None:
    """Reset the module-level engine and session factory singletons.

    Call this in tests that substitute a different DATABASE_URL so the next
    call to get_engine() picks up the new URL instead of reusing the old one.
    """
    global _engine, _session_factory
    _engine = None
    _session_factory = None


async def get_session(
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency that yields one AsyncSession per request.

    Usage in a route:
        async def my_route(session: AsyncSession = Depends(get_session)): ...
    """
    factory = get_session_factory()
    async with factory() as session:
        yield session
