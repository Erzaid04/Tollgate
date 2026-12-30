"""Tests for request logging from the chat endpoint.

Uses in-memory SQLite (via db_session fixture) and mocked HTTP transports.
No real LLM calls, no real Postgres needed.
"""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.chat import get_http_client
from app.core.security import generate_api_key
from app.db.engine import get_session
from app.db.models.request_log import RequestLog
from app.db.repositories.api_keys import create_api_key_record
from app.main import create_app

FAKE_RESPONSE = {
    "id": "chatcmpl-log-1",
    "object": "chat.completion",
    "created": 1700000000,
    "model": "openai/gpt-oss-20b",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "hi"},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
}

CHAT_PAYLOAD = {"messages": [{"role": "user", "content": "hello"}]}


# ── Helpers ────────────────────────────────────────────────────────────────────


async def _make_client(
    db_session: AsyncSession,
    handler,
) -> tuple[TestClient, str]:
    """Seed a key, build a TestClient wired to db_session. Returns (client, key)."""
    plaintext, prefix, digest = generate_api_key()
    await create_api_key_record(
        db_session, name="log-test", key_prefix=prefix, key_hash=digest
    )

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def _session_override():
        yield db_session

    app = create_app()
    app.dependency_overrides[get_session] = _session_override
    app.dependency_overrides[get_http_client] = lambda: mock_http

    return TestClient(app, raise_server_exceptions=False), plaintext


async def _get_logs(session: AsyncSession) -> list[RequestLog]:
    result = await session.execute(select(RequestLog))
    return list(result.scalars().all())


# ── Happy path ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_successful_request_writes_log_row(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=FAKE_RESPONSE)

    client, key = await _make_client(db_session, handler)
    response = client.post(
        "/v1/chat/completions",
        json=CHAT_PAYLOAD,
        headers={"Authorization": f"Bearer {key}"},
    )
    assert response.status_code == 200

    # Give the background task time to complete.
    await asyncio.sleep(0.2)

    logs = await _get_logs(db_session)
    assert len(logs) == 1
    log = logs[0]
    assert log.provider == "groq"
    assert log.endpoint == "/v1/chat/completions"
    assert log.status_code == 200
    assert log.latency_ms >= 0
    assert log.stream is False
    assert log.cache_hit is False
    assert log.error_type is None


@pytest.mark.asyncio
async def test_log_captures_token_counts(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=FAKE_RESPONSE)

    client, key = await _make_client(db_session, handler)
    client.post(
        "/v1/chat/completions",
        json=CHAT_PAYLOAD,
        headers={"Authorization": f"Bearer {key}"},
    )
    await asyncio.sleep(0.2)

    logs = await _get_logs(db_session)
    assert len(logs) == 1
    assert logs[0].prompt_tokens == 10
    assert logs[0].completion_tokens == 5
    assert logs[0].total_tokens == 15


@pytest.mark.asyncio
async def test_log_links_to_api_key(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=FAKE_RESPONSE)

    client, key = await _make_client(db_session, handler)
    client.post(
        "/v1/chat/completions",
        json=CHAT_PAYLOAD,
        headers={"Authorization": f"Bearer {key}"},
    )
    await asyncio.sleep(0.2)

    logs = await _get_logs(db_session)
    assert len(logs) == 1
    assert logs[0].api_key_id is not None


@pytest.mark.asyncio
async def test_log_does_not_store_prompt_text(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")

    secret_prompt = "my very secret prompt content"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=FAKE_RESPONSE)

    client, key = await _make_client(db_session, handler)
    client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": secret_prompt}]},
        headers={"Authorization": f"Bearer {key}"},
    )
    await asyncio.sleep(0.2)

    logs = await _get_logs(db_session)
    assert len(logs) == 1
    log = logs[0]
    for col in RequestLog.__table__.columns:
        val = getattr(log, col.name, None)
        assert secret_prompt not in str(val), (
            f"Column '{col.name}' contains prompt text"
        )


@pytest.mark.asyncio
async def test_provider_error_still_writes_log(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "rate limit"}})

    client, key = await _make_client(db_session, handler)
    response = client.post(
        "/v1/chat/completions",
        json=CHAT_PAYLOAD,
        headers={"Authorization": f"Bearer {key}"},
    )
    assert response.status_code == 429

    await asyncio.sleep(0.2)

    logs = await _get_logs(db_session)
    assert len(logs) == 1
    assert logs[0].status_code == 429


@pytest.mark.asyncio
async def test_logging_db_failure_does_not_break_response(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A DB error writing the log must not turn a 200 into a 500."""
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=FAKE_RESPONSE)

    from unittest.mock import AsyncMock, patch

    from sqlalchemy.exc import OperationalError

    client, key = await _make_client(db_session, handler)
    with patch(
        "app.db.repositories.request_logs.create_request_log",
        new=AsyncMock(side_effect=OperationalError("db down", None, None)),
    ):
        response = client.post(
            "/v1/chat/completions",
            json=CHAT_PAYLOAD,
            headers={"Authorization": f"Bearer {key}"},
        )

    assert response.status_code == 200
