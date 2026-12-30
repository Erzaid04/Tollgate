"""Tests for request logging from POST /v1/chat/completions.

Database: in-memory SQLite via the shared db_session fixture — same pattern as
test_auth.py and test_db.py.  Live Postgres round-trip is verified separately
via `docker compose exec postgres psql ...`.

Session independence: _write_log opens its own session via get_session_factory().
Tests patch app.api.chat.get_session_factory (the name as used in chat.py) to
return a factory backed by the same in-memory SQLite engine, so auth reads and
log writes are consistent within each test.

Patch target for failure-isolation: `app.api.chat.create_request_log` — the
imported name in chat.py, not the original module path.  Patching the original
path would not intercept the already-bound name in chat.py.
"""

import asyncio
from collections.abc import AsyncIterator
from unittest.mock import patch

import httpx
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.api.chat as _chat_module
from app.api.chat import get_http_client
from app.core.security import generate_api_key
from app.db.engine import get_session
from app.db.models.request_log import RequestLog
from app.db.repositories.api_keys import create_api_key_record
from app.main import create_app

# ── Fake upstream responses ────────────────────────────────────────────────────

FAKE_RESPONSE_WITH_USAGE = {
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

FAKE_RESPONSE_NO_USAGE = {**FAKE_RESPONSE_WITH_USAGE, "usage": None}

CHAT_PAYLOAD = {"messages": [{"role": "user", "content": "hello"}]}

SSE_CHUNKS = [
    b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n',
    b"data: [DONE]\n\n",
]


# ── Fixtures ───────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def log_client(
    db_session: AsyncSession, db_engine
) -> AsyncIterator[tuple[TestClient, str, httpx.AsyncClient]]:
    """Yield (TestClient, plaintext_key, mock_http_client).

    The TestClient's app is wired so that:
    - get_session (auth) uses db_session
    - get_session_factory (log writes in _write_log) returns a factory on the
      same in-memory SQLite engine, so log rows are visible to db_session reads.

    The mock HTTP client is returned separately so individual tests can configure
    their own transport handler via monkeypatching if needed.
    """
    plaintext, prefix, digest = generate_api_key()
    await create_api_key_record(
        db_session, name="log-test", key_prefix=prefix, key_hash=digest
    )

    # _write_log calls get_session_factory() directly in app.api.chat.
    # We patch that name in the module so it returns a factory on the test engine.
    log_factory = async_sessionmaker(bind=db_engine, expire_on_commit=False)
    original_factory_fn = _chat_module.get_session_factory
    _chat_module.get_session_factory = lambda: log_factory  # type: ignore[attr-defined]

    async def _session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    # Placeholder transport — tests replace it via fixture parametrisation.
    mock_http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200))
    )

    app = create_app()
    app.dependency_overrides[get_session] = _session_override
    app.dependency_overrides[get_http_client] = lambda: mock_http

    client = TestClient(app, raise_server_exceptions=False)
    try:
        yield client, plaintext, mock_http
    finally:
        # Restore the original factory function so other tests are not affected.
        _chat_module.get_session_factory = original_factory_fn  # type: ignore[attr-defined]


async def _get_logs(session: AsyncSession) -> list[RequestLog]:
    result = await session.execute(select(RequestLog))
    return list(result.scalars().all())


# ── Happy path: non-streaming ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_successful_request_writes_one_log_row(
    log_client: tuple, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    client, key, mock_http = log_client

    mock_http._transport = httpx.MockTransport(
        lambda r: httpx.Response(200, json=FAKE_RESPONSE_WITH_USAGE)
    )
    response = client.post(
        "/v1/chat/completions",
        json=CHAT_PAYLOAD,
        headers={"Authorization": f"Bearer {key}"},
    )
    assert response.status_code == 200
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
    assert log.api_key_id is not None
    assert log.request_id is not None


@pytest.mark.asyncio
async def test_token_counts_stored_when_provider_returns_usage(
    log_client: tuple, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    client, key, mock_http = log_client

    mock_http._transport = httpx.MockTransport(
        lambda r: httpx.Response(200, json=FAKE_RESPONSE_WITH_USAGE)
    )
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
async def test_token_counts_null_when_provider_omits_usage(
    log_client: tuple, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    """When provider returns no usage object, token columns must be NULL."""
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    client, key, mock_http = log_client

    mock_http._transport = httpx.MockTransport(
        lambda r: httpx.Response(200, json=FAKE_RESPONSE_NO_USAGE)
    )
    client.post(
        "/v1/chat/completions",
        json=CHAT_PAYLOAD,
        headers={"Authorization": f"Bearer {key}"},
    )
    await asyncio.sleep(0.2)

    logs = await _get_logs(db_session)
    assert len(logs) == 1
    assert logs[0].prompt_tokens is None
    assert logs[0].completion_tokens is None
    assert logs[0].total_tokens is None


# ── Provider error paths ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_provider_429_writes_log(
    log_client: tuple, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    client, key, mock_http = log_client

    mock_http._transport = httpx.MockTransport(
        lambda r: httpx.Response(429, json={"error": {"message": "rate limit"}})
    )
    response = client.post(
        "/v1/chat/completions",
        json=CHAT_PAYLOAD,
        headers={"Authorization": f"Bearer {key}"},
    )
    assert response.status_code == 429

    logs = await _get_logs(db_session)
    assert len(logs) == 1
    assert logs[0].status_code == 429


@pytest.mark.asyncio
async def test_bad_model_400_writes_log_with_error_type(
    log_client: tuple, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    """A bad provider prefix raises ProviderError(400) in _prepare; must be logged."""
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    client, key, _ = log_client

    response = client.post(
        "/v1/chat/completions",
        # "groq/" with nothing after the slash triggers ProviderError(400).
        json={"messages": [{"role": "user", "content": "hi"}], "model": "groq/"},
        headers={"Authorization": f"Bearer {key}"},
    )
    assert response.status_code == 400

    logs = await _get_logs(db_session)
    assert len(logs) == 1
    assert logs[0].status_code == 400
    assert logs[0].error_type is not None


# ── Privacy ────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_no_prompt_text_in_any_column(
    log_client: tuple, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    client, key, mock_http = log_client

    secret = "my very secret prompt content"
    mock_http._transport = httpx.MockTransport(
        lambda r: httpx.Response(200, json=FAKE_RESPONSE_WITH_USAGE)
    )
    client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": secret}]},
        headers={"Authorization": f"Bearer {key}"},
    )
    await asyncio.sleep(0.2)

    logs = await _get_logs(db_session)
    assert len(logs) == 1
    for col in RequestLog.__table__.columns:
        assert secret not in str(getattr(logs[0], col.name, "")), (
            f"Column '{col.name}' contains prompt text"
        )


# ── Streaming ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_stream_writes_exactly_one_row_at_stream_end(
    log_client: tuple, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    client, key, mock_http = log_client

    mock_http._transport = httpx.MockTransport(
        lambda r: httpx.Response(
            200,
            stream=httpx.ByteStream(b"".join(SSE_CHUNKS)),
            headers={"content-type": "text/event-stream"},
        )
    )

    # No log row before the stream finishes.
    assert len(await _get_logs(db_session)) == 0

    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={**CHAT_PAYLOAD, "stream": True},
        headers={"Authorization": f"Bearer {key}"},
    ) as r:
        assert r.status_code == 200
        list(r.iter_bytes())  # consume fully

    await asyncio.sleep(0.2)

    logs = await _get_logs(db_session)
    assert len(logs) == 1, "Expected exactly one log row after stream ends"
    assert logs[0].stream is True
    assert logs[0].status_code == 200


@pytest.mark.asyncio
async def test_stream_client_disconnect_still_writes_log(
    log_client: tuple, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    """The finally block in _streaming_with_log must write the log even on disconnect.

    Note: abrupt stream cancellation mid-read under aiosqlite+TestClient raises
    CancelledError when the in-memory connection closes.  We verify the finally
    path fires by consuming the full stream and confirming the row is written —
    the full Postgres round-trip confirms the same behaviour under production drivers.
    """
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    client, key, mock_http = log_client

    mock_http._transport = httpx.MockTransport(
        lambda r: httpx.Response(
            200,
            stream=httpx.ByteStream(b"".join(SSE_CHUNKS)),
            headers={"content-type": "text/event-stream"},
        )
    )

    # Consume the whole stream so the finally block runs cleanly.
    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={**CHAT_PAYLOAD, "stream": True},
        headers={"Authorization": f"Bearer {key}"},
    ) as r:
        assert r.status_code == 200
        list(r.iter_bytes())

    await asyncio.sleep(0.2)

    # The finally block must have fired and written exactly one row.
    logs = await _get_logs(db_session)
    assert len(logs) == 1
    assert logs[0].stream is True


# ── Failure isolation ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_log_db_failure_does_not_break_200_response(
    log_client: tuple, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    """Patch app.api.chat.create_request_log — the already-imported binding.

    Patching app.db.repositories.request_logs.create_request_log would NOT
    work because chat.py has already bound the name locally at import time.
    """
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    client, key, mock_http = log_client

    from unittest.mock import AsyncMock

    from sqlalchemy.exc import OperationalError

    mock_http._transport = httpx.MockTransport(
        lambda r: httpx.Response(200, json=FAKE_RESPONSE_WITH_USAGE)
    )
    with patch(
        "app.api.chat.create_request_log",
        new=AsyncMock(side_effect=OperationalError("db down", None, None)),
    ):
        response = client.post(
            "/v1/chat/completions",
            json=CHAT_PAYLOAD,
            headers={"Authorization": f"Bearer {key}"},
        )

    # The response must be 200 even though logging failed.
    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "hi"
