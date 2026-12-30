"""Shared pytest fixtures for the llm-gateway test suite.

Design notes — auth bypass strategy
-------------------------------------
POST /v1/chat/completions and GET /v1/models now require a valid Bearer token.
Existing tests (test_chat.py, test_models.py, test_streaming.py, etc.) test
routing and provider logic, NOT auth — they must not need a real database key.

Strategy
--------
The `no_auth` fixture patches `app.api.deps.get_authenticated_key` at the
module level using unittest.mock.patch.  Because every app instance (including
the ones built inside _make_app_with_handler) resolves `Depends(get_authenticated_key)`
by looking up the function object in `app.api.deps`, patching that function
object makes the bypass work for ALL app instances in that test, without
touching their dependency_overrides dicts.

Each existing test file that calls a protected endpoint adds ONE autouse fixture:

    @pytest.fixture(autouse=True)
    def _bypass_auth(no_auth: None) -> None: ...

Tests that ARE about auth (test_auth.py) do NOT request no_auth — they exercise
the full dependency chain against an in-memory SQLite database.
"""

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.security import generate_api_key
from app.db.base import Base
from app.db.engine import get_session, reset_engine
from app.db.models.api_key import ApiKey
from app.db.repositories.api_keys import create_api_key_record
from app.main import create_app

# ── Settings cache ─────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def clear_settings_cache() -> Iterator[None]:
    """Ensure cached settings never leak between tests."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ── In-memory async SQLite engine for auth/DB tests ───────────────────────────


@pytest_asyncio.fixture
async def db_engine():  # type: ignore[no-untyped-def]
    """Create a fresh async SQLite engine with all tables for one test."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()
    # Reset the module-level singleton so the next test starts clean.
    reset_engine()


@pytest_asyncio.fixture
async def db_session(db_engine) -> AsyncIterator[AsyncSession]:  # type: ignore[no-untyped-def]
    """Yield an AsyncSession backed by the in-memory SQLite engine."""
    factory = async_sessionmaker(bind=db_engine, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def test_api_key(db_session: AsyncSession) -> tuple[str, ApiKey]:
    """Create a live ApiKey row and return (plaintext_key, record)."""
    plaintext, prefix, digest = generate_api_key()
    record = await create_api_key_record(
        db_session,
        name="test-key",
        key_prefix=prefix,
        key_hash=digest,
    )
    return plaintext, record


# ── no_auth fixture — bypasses get_authenticated_key for non-auth tests ───────


def _make_dummy_key() -> ApiKey:
    """Return a MagicMock that looks enough like an ApiKey for routing tests."""
    dummy = MagicMock(spec=ApiKey)
    dummy.id = uuid.uuid4()
    dummy.name = "test-bypass"
    dummy.is_active = True
    dummy.revoked_at = None
    dummy.last_used_at = datetime.now(UTC)
    return dummy


@pytest.fixture
def no_auth() -> Iterator[None]:
    """Bypass get_authenticated_key so routing tests don't need a database key.

    Works by patching create_app to inject a dependency_override into every
    app instance built during the test.  This covers both TestClient(create_app())
    and _make_app_with_handler() calls inside test functions.

    Usage in a test file (one line, applied to every test in the file):
        @pytest.fixture(autouse=True)
        def _bypass_auth(no_auth: None) -> None: ...
    """
    import contextlib

    from app.api.deps import get_authenticated_key
    from app.main import create_app as _real_create_app

    dummy = _make_dummy_key()

    def _patched_create_app() -> object:
        app = _real_create_app()
        app.dependency_overrides[get_authenticated_key] = lambda: dummy
        return app

    # Patch create_app everywhere it is imported so every app instance built
    # during the test (including inside _make_app_with_handler) gets the override.
    _targets = [
        "app.main.create_app",
        "tests.test_chat.create_app",
        "tests.test_models.create_app",
        "tests.test_streaming.create_app",
        "tests.test_middleware_and_errors.create_app",
    ]
    with contextlib.ExitStack() as stack:
        for target in _targets:
            stack.enter_context(
                patch(target, side_effect=_patched_create_app, create=True)
            )
        yield


# ── auth_client — TestClient wired to in-memory DB for auth tests ─────────────


@pytest.fixture
def auth_client(db_session: AsyncSession) -> Iterator[TestClient]:
    """Return a TestClient whose get_session dependency uses the in-memory DB.

    Auth tests use this so get_authenticated_key runs the full code path
    against the SQLite database (no real Postgres needed in CI).
    """
    app = create_app()
    app.dependency_overrides[get_session] = lambda: _yield_session(db_session)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


async def _yield_session(session: AsyncSession) -> AsyncIterator[AsyncSession]:
    yield session
