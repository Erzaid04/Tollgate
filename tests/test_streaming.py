import json
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.chat import get_http_client
from app.main import create_app


# These tests cover SSE streaming logic, not auth.
@pytest.fixture(autouse=True)
def _bypass_auth(no_auth: None) -> None:  # noqa: PT004
    ...


class _TrackingAsyncStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


def _make_app_with_handler(handler):
    app = create_app()
    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app.dependency_overrides[get_http_client] = lambda: mock_http
    return app


def test_stream_chat_completion_forwards_sse_chunks_and_closes_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")

    sse_chunks = [
        b'data: {"id":"1","choices":[{"delta":{"content":"Hi"}}]}\n\n',
        b'data: {"id":"1","choices":[{"delta":{"content":"!"}}]}\n\n',
        b"data: [DONE]\n\n",
    ]
    tracking_stream = _TrackingAsyncStream(sse_chunks)
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=tracking_stream,
        )

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "gemini/gemini-2.5-flash",
                "messages": [{"role": "user", "content": "Say hi"}],
                "stream": True,
            },
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    assert "X-Request-ID" in response.headers
    assert response.content == b"".join(sse_chunks)
    assert tracking_stream.closed is True
    assert captured["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    )
    assert captured["auth"] == "Bearer fake-gemini-key"
    assert captured["body"] == {
        "model": "gemini-2.5-flash",
        "messages": [{"role": "user", "content": "Say hi"}],
        "stream": True,
    }


def test_stream_missing_api_key_returns_json_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Upstream must not be called without a key")

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}], "stream": True},
        )

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["type"] == "service_unavailable"


def test_stream_upstream_429_returns_json_429_and_closes_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    tracking_stream = _TrackingAsyncStream([b'{"error":"rate limited"}'])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, stream=tracking_stream)

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}], "stream": True},
        )

    assert response.status_code == 429
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["type"] == "rate_limit_error"
    assert tracking_stream.closed is True


def test_stream_upstream_500_returns_json_502_without_leaking_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "gsk_super_secret_stream_key"
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", secret)
    tracking_stream = _TrackingAsyncStream([f"boom {secret}".encode()])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, stream=tracking_stream)

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}], "stream": True},
        )

    assert response.status_code == 502
    assert response.headers["content-type"].startswith("application/json")
    assert secret not in response.text
    assert tracking_stream.closed is True


def test_stream_timeout_returns_json_504(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Timed out", request=request)

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}], "stream": True},
        )

    assert response.status_code == 504
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["type"] == "timeout_error"
