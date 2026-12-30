"""Auth dependency tests.

All tests run against an in-memory SQLite database (no real Postgres needed).
No real LLM calls are made — the chat route is never reached in auth tests
because auth runs before the route handler.
"""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import generate_api_key, hash_api_key
from app.db.engine import get_session
from app.db.repositories.api_keys import create_api_key_record
from app.main import create_app

# ── Helpers ────────────────────────────────────────────────────────────────────

_MODELS_URL = "/v1/models"
_HEALTH_URL = "/health"
_CHAT_URL = "/v1/chat/completions"
_CHAT_PAYLOAD = {"messages": [{"role": "user", "content": "hi"}]}


def _client_with_db(db_session: AsyncSession) -> TestClient:
    """Build a TestClient whose get_session is wired to the in-memory DB."""

    async def _override():  # type: ignore[return]
        yield db_session

    app = create_app()
    app.dependency_overrides[get_session] = _override
    # raise_server_exceptions=False so 5xx responses come back as responses,
    # not as exceptions inside the test.
    return TestClient(app, raise_server_exceptions=False)


# ── Happy path ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_valid_key_reaches_route(db_session: AsyncSession) -> None:
    plaintext, prefix, digest = generate_api_key()
    await create_api_key_record(
        db_session, name="valid", key_prefix=prefix, key_hash=digest
    )
    client = _client_with_db(db_session)
    response = client.get(_MODELS_URL, headers={"Authorization": f"Bearer {plaintext}"})
    # 200 means auth passed and the route ran.
    assert response.status_code == 200


# ── All 401 cases return the same generic message ──────────────────────────────


_GENERIC_MSG = "Invalid or missing API key."


@pytest.mark.asyncio
async def test_missing_header_returns_401(db_session: AsyncSession) -> None:
    client = _client_with_db(db_session)
    response = client.get(_MODELS_URL)
    assert response.status_code == 401
    assert response.json()["error"]["message"] == _GENERIC_MSG


@pytest.mark.asyncio
async def test_wrong_scheme_returns_401(db_session: AsyncSession) -> None:
    client = _client_with_db(db_session)
    response = client.get(_MODELS_URL, headers={"Authorization": "Basic dXNlcjpwYXNz"})
    assert response.status_code == 401
    assert response.json()["error"]["message"] == _GENERIC_MSG


@pytest.mark.asyncio
async def test_malformed_header_returns_401(db_session: AsyncSession) -> None:
    client = _client_with_db(db_session)
    # "Bearer" with no token after it
    response = client.get(_MODELS_URL, headers={"Authorization": "Bearer "})
    assert response.status_code == 401
    assert response.json()["error"]["message"] == _GENERIC_MSG


@pytest.mark.asyncio
async def test_unknown_key_returns_401(db_session: AsyncSession) -> None:
    client = _client_with_db(db_session)
    response = client.get(
        _MODELS_URL, headers={"Authorization": "Bearer tg_notareakey123"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["message"] == _GENERIC_MSG


@pytest.mark.asyncio
async def test_revoked_key_returns_401(db_session: AsyncSession) -> None:
    plaintext, prefix, digest = generate_api_key()
    record = await create_api_key_record(
        db_session, name="to-revoke", key_prefix=prefix, key_hash=digest
    )
    record.revoked_at = datetime.now(UTC)
    db_session.add(record)
    await db_session.commit()

    client = _client_with_db(db_session)
    response = client.get(_MODELS_URL, headers={"Authorization": f"Bearer {plaintext}"})
    assert response.status_code == 401
    assert response.json()["error"]["message"] == _GENERIC_MSG


@pytest.mark.asyncio
async def test_inactive_key_returns_401(db_session: AsyncSession) -> None:
    plaintext, prefix, digest = generate_api_key()
    record = await create_api_key_record(
        db_session, name="inactive", key_prefix=prefix, key_hash=digest
    )
    record.is_active = False
    db_session.add(record)
    await db_session.commit()

    client = _client_with_db(db_session)
    response = client.get(_MODELS_URL, headers={"Authorization": f"Bearer {plaintext}"})
    assert response.status_code == 401
    assert response.json()["error"]["message"] == _GENERIC_MSG


# ── All 401 responses share the same message (no enumeration leak) ─────────────


@pytest.mark.asyncio
async def test_all_401_failures_return_same_message(db_session: AsyncSession) -> None:
    plaintext, prefix, digest = generate_api_key()
    await create_api_key_record(
        db_session, name="multi", key_prefix=prefix, key_hash=digest
    )
    # Also create revoked and inactive variants
    revoked_pt, r_prefix, r_digest = generate_api_key()
    r_record = await create_api_key_record(
        db_session, name="rev", key_prefix=r_prefix, key_hash=r_digest
    )
    r_record.revoked_at = datetime.now(UTC)
    db_session.add(r_record)
    inactive_pt, i_prefix, i_digest = generate_api_key()
    i_record = await create_api_key_record(
        db_session, name="inact", key_prefix=i_prefix, key_hash=i_digest
    )
    i_record.is_active = False
    db_session.add(i_record)
    await db_session.commit()

    client = _client_with_db(db_session)
    cases = [
        {},  # missing header
        {"Authorization": "Basic abc"},  # wrong scheme
        {"Authorization": "Bearer tg_nonexistent"},  # unknown key
        {"Authorization": f"Bearer {revoked_pt}"},  # revoked
        {"Authorization": f"Bearer {inactive_pt}"},  # inactive
    ]
    messages = set()
    for headers in cases:
        r = client.get(_MODELS_URL, headers=headers)
        assert r.status_code == 401
        messages.add(r.json()["error"]["message"])

    assert messages == {_GENERIC_MSG}, f"Got different messages: {messages}"


# ── WWW-Authenticate header ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_401_includes_www_authenticate_header(db_session: AsyncSession) -> None:
    client = _client_with_db(db_session)
    response = client.get(_MODELS_URL)
    assert response.status_code == 401
    assert response.headers.get("WWW-Authenticate") == "Bearer"


# ── /health stays public ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_health_requires_no_key(db_session: AsyncSession) -> None:
    client = _client_with_db(db_session)
    response = client.get(_HEALTH_URL)
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


# ── last_used_at throttling ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_last_used_at_is_set_on_first_use(db_session: AsyncSession) -> None:
    plaintext, prefix, digest = generate_api_key()
    record = await create_api_key_record(
        db_session, name="used", key_prefix=prefix, key_hash=digest
    )
    assert record.last_used_at is None

    client = _client_with_db(db_session)
    client.get(_MODELS_URL, headers={"Authorization": f"Bearer {plaintext}"})

    await db_session.refresh(record)
    assert record.last_used_at is not None


@pytest.mark.asyncio
async def test_last_used_at_not_rewritten_within_one_minute(
    db_session: AsyncSession,
) -> None:
    plaintext, prefix, digest = generate_api_key()
    record = await create_api_key_record(
        db_session, name="throttle", key_prefix=prefix, key_hash=digest
    )
    # Pre-set last_used_at to 10 seconds ago (within the 1-minute window).
    recent_time = datetime.now(UTC) - timedelta(seconds=10)
    record.last_used_at = recent_time
    db_session.add(record)
    await db_session.commit()

    client = _client_with_db(db_session)
    client.get(_MODELS_URL, headers={"Authorization": f"Bearer {plaintext}"})

    await db_session.refresh(record)
    # last_used_at must NOT have changed (still within the 1-minute window).
    assert record.last_used_at is not None
    # Compare as naive UTC for SQLite compatibility.
    stored = (
        record.last_used_at.replace(tzinfo=None)
        if record.last_used_at.tzinfo
        else record.last_used_at
    )
    expected = recent_time.replace(tzinfo=None)
    diff = abs((stored - expected).total_seconds())
    assert diff < 2, (
        f"last_used_at was updated when it should not have been (diff={diff}s)"
    )


# ── Key/hash never appear in responses or logs ─────────────────────────────────


@pytest.mark.asyncio
async def test_key_not_in_error_response(db_session: AsyncSession) -> None:
    presented_key = "tg_this_should_not_appear_in_response"
    client = _client_with_db(db_session)
    response = client.get(
        _MODELS_URL, headers={"Authorization": f"Bearer {presented_key}"}
    )
    assert response.status_code == 401
    assert presented_key not in response.text
    assert hash_api_key(presented_key) not in response.text


@pytest.mark.asyncio
async def test_key_not_in_logs(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    presented_key = "tg_secret_should_not_be_logged"
    client = _client_with_db(db_session)
    with caplog.at_level(logging.DEBUG, logger="app"):
        client.get(_MODELS_URL, headers={"Authorization": f"Bearer {presented_key}"})
    assert presented_key not in caplog.text
    assert hash_api_key(presented_key) not in caplog.text


# ── Database failure returns 503 ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_db_failure_returns_503(db_session: AsyncSession) -> None:
    from unittest.mock import AsyncMock, patch

    from sqlalchemy.exc import OperationalError

    # Patch get_api_key_by_hash to simulate a database failure.
    with patch(
        "app.api.deps.get_api_key_by_hash",
        new=AsyncMock(side_effect=OperationalError("conn failed", None, None)),
    ):
        client = _client_with_db(db_session)
        response = client.get(
            _MODELS_URL,
            headers={"Authorization": "Bearer tg_anykeyvalue"},
        )

    assert response.status_code == 503
    assert response.json()["error"]["type"] == "service_unavailable"
