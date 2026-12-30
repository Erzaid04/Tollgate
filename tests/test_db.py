"""Tests for security helpers and the repository layer.

The repository tests use an in-memory SQLite async database via aiosqlite so
they run without a real Postgres instance — no Docker required for CI.

We set asyncio_mode in the pytest mark so pytest-asyncio manages the event loop.
"""

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.security import generate_api_key, hash_api_key
from app.db.base import Base
from app.db.repositories.api_keys import create_api_key_record, get_api_key_by_hash
from app.db.repositories.request_logs import create_request_log

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture(scope="function")
async def async_session() -> AsyncSession:  # type: ignore[misc]
    """Yield a fresh AsyncSession backed by an in-memory SQLite database.

    We use SQLite here (not Postgres) to avoid needing a running container in CI.
    aiosqlite is the async driver for SQLite; it ships with SQLAlchemy extras.
    """
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        # SQLite doesn't support UUID natively; we store them as strings.
        connect_args={"check_same_thread": False},
    )
    # Create all tables from metadata before each test.
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with factory() as session:
        yield session

    # Tear down tables after each test so they don't bleed into the next.
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


# ── Security helpers ──────────────────────────────────────────────────────────


def test_generate_api_key_returns_three_parts() -> None:
    plaintext, prefix, digest = generate_api_key()
    assert plaintext, "plaintext must not be empty"
    assert prefix, "prefix must not be empty"
    assert digest, "hash must not be empty"


def test_key_starts_with_tg_prefix() -> None:
    plaintext, _, _ = generate_api_key()
    assert plaintext.startswith("tg_"), f"expected 'tg_' prefix, got: {plaintext[:5]}"


def test_prefix_is_first_8_chars() -> None:
    plaintext, prefix, _ = generate_api_key()
    assert prefix == plaintext[:8]


def test_hash_is_sha256_hex() -> None:
    _, _, digest = generate_api_key()
    # SHA-256 hex digest is always exactly 64 characters.
    assert len(digest) == 64
    assert all(c in "0123456789abcdef" for c in digest)


def test_hash_is_deterministic() -> None:
    plaintext, _, digest = generate_api_key()
    # Hashing the same key twice must produce the same digest.
    assert hash_api_key(plaintext) == digest


def test_two_keys_have_different_hashes() -> None:
    _, _, hash1 = generate_api_key()
    _, _, hash2 = generate_api_key()
    assert hash1 != hash2, "two independently generated keys must not collide"


def test_plaintext_not_in_hash() -> None:
    # The hash must not contain the plaintext (would indicate no hashing happened).
    plaintext, _, digest = generate_api_key()
    assert plaintext not in digest


# ── Repository: api_keys ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_create_and_retrieve_api_key(async_session: AsyncSession) -> None:
    plaintext, prefix, digest = generate_api_key()

    record = await create_api_key_record(
        async_session, name="test-key", key_prefix=prefix, key_hash=digest
    )
    assert record.id is not None
    assert record.name == "test-key"
    assert record.key_prefix == prefix
    assert record.key_hash == digest
    assert record.is_active is True
    # Plaintext must not appear anywhere in the stored record.
    assert plaintext not in str(record.__dict__)


@pytest.mark.asyncio
async def test_get_api_key_by_hash_found(async_session: AsyncSession) -> None:
    _, prefix, digest = generate_api_key()
    await create_api_key_record(
        async_session, name="lookup-test", key_prefix=prefix, key_hash=digest
    )
    found = await get_api_key_by_hash(async_session, digest)
    assert found is not None
    assert found.key_hash == digest


@pytest.mark.asyncio
async def test_get_api_key_by_hash_not_found(async_session: AsyncSession) -> None:
    result = await get_api_key_by_hash(async_session, "nonexistent_hash")
    assert result is None


@pytest.mark.asyncio
async def test_create_api_key_with_limits(async_session: AsyncSession) -> None:
    _, prefix, digest = generate_api_key()
    record = await create_api_key_record(
        async_session,
        name="limited-key",
        key_prefix=prefix,
        key_hash=digest,
        rate_limit_per_minute=60,
        monthly_budget_usd=10.0,
    )
    assert record.rate_limit_per_minute == 60
    assert float(record.monthly_budget_usd) == pytest.approx(10.0)


# ── Repository: request_logs ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_create_request_log_minimal(async_session: AsyncSession) -> None:
    log = await create_request_log(
        async_session,
        request_id="req-abc-123",
        provider="groq",
        model="openai/gpt-oss-20b",
        endpoint="/v1/chat/completions",
        status_code=200,
        latency_ms=312.5,
    )
    assert log.id is not None
    assert log.request_id == "req-abc-123"
    assert log.provider == "groq"
    assert log.status_code == 200
    assert log.latency_ms == pytest.approx(312.5)
    assert log.cache_hit is False
    assert log.stream is False
    assert log.api_key_id is None
    assert log.cost_usd is None


@pytest.mark.asyncio
async def test_create_request_log_with_tokens(async_session: AsyncSession) -> None:
    log = await create_request_log(
        async_session,
        request_id="req-token-test",
        provider="gemini",
        model="gemini-2.5-flash",
        endpoint="/v1/chat/completions",
        status_code=200,
        latency_ms=450.0,
        prompt_tokens=100,
        completion_tokens=50,
        total_tokens=150,
        cost_usd=0.000075,
        stream=True,
    )
    assert log.prompt_tokens == 100
    assert log.completion_tokens == 50
    assert log.total_tokens == 150
    assert float(log.cost_usd) == pytest.approx(0.000075)
    assert log.stream is True


@pytest.mark.asyncio
async def test_request_log_does_not_store_prompt_text(
    async_session: AsyncSession,
) -> None:
    """Confirm the model has no prompt/response text columns."""
    from app.db.models.request_log import RequestLog

    column_names = {c.name for c in RequestLog.__table__.columns}
    assert "prompt" not in column_names
    assert "response" not in column_names
    assert "messages" not in column_names
