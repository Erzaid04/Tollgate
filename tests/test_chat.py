import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.chat import get_llm_provider
from app.core.config import get_settings
from app.main import create_app
from app.providers.groq import GroqClient

FAKE_CHAT_RESPONSE = {
    "id": "chatcmpl-test-123",
    "object": "chat.completion",
    "created": 1700000000,
    "model": "openai/gpt-oss-20b",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "Hello from provider!"},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
}


def _make_client_with_handler(
    handler,
    *,
    api_key: str | None = "fake-test-key",
    default_model: str = "openai/gpt-oss-20b",
) -> TestClient:
    app = create_app()
    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    def override_provider() -> GroqClient:
        return GroqClient(
            http_client=mock_http,
            api_key=api_key,
            base_url="https://api.groq.com/openai/v1",
            default_model=default_model,
            timeout_seconds=5.0,
        )

    app.dependency_overrides[get_llm_provider] = override_provider
    return TestClient(app)


def test_chat_completion_happy_path_uses_default_model() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json=FAKE_CHAT_RESPONSE)

    client = _make_client_with_handler(handler)
    response = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Hi"}]},
    )

    assert response.status_code == 200
    assert response.json() == FAKE_CHAT_RESPONSE
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["auth"] == "Bearer fake-test-key"
    assert captured["body"] == {
        "model": "openai/gpt-oss-20b",
        "messages": [{"role": "user", "content": "Hi"}],
    }


def test_chat_completion_forwards_optional_fields() -> None:
    captured_body: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json=FAKE_CHAT_RESPONSE)

    client = _make_client_with_handler(handler)
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "openai/gpt-oss-120b",
            "messages": [
                {"role": "system", "content": "Be brief."},
                {"role": "user", "content": "Say hi."},
            ],
            "temperature": 0.4,
            "max_tokens": 64,
        },
    )

    assert response.status_code == 200
    assert captured_body == {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "system", "content": "Be brief."},
            {"role": "user", "content": "Say hi."},
        ],
        "temperature": 0.4,
        "max_tokens": 64,
    }


@pytest.mark.parametrize("api_key", [None, "", "   "])
def test_chat_completion_missing_api_key_returns_503(api_key: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Upstream should not be called without an API key")

    client = _make_client_with_handler(handler, api_key=api_key)
    response = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Hi"}]},
    )

    assert response.status_code == 503
    assert "GROQ_API_KEY" in response.json()["detail"]


@pytest.mark.parametrize(
    "payload",
    [
        {"messages": []},
        {"messages": [{"role": "tool", "content": "Hi"}]},
        {"messages": [{"role": "user", "content": "Hi"}], "temperature": 3.0},
    ],
)
def test_chat_completion_invalid_payload_returns_422(payload: dict) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Upstream should not be called for invalid payloads")

    client = _make_client_with_handler(handler)
    response = client.post("/v1/chat/completions", json=payload)

    assert response.status_code == 422


def test_chat_completion_timeout_returns_504() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Timed out", request=request)

    client = _make_client_with_handler(handler)
    response = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Hi"}]},
    )

    assert response.status_code == 504


def test_chat_completion_network_error_returns_502() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    client = _make_client_with_handler(handler)
    response = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Hi"}]},
    )

    assert response.status_code == 502


def test_chat_completion_rate_limit_returns_429() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Rate limit hit"}})

    client = _make_client_with_handler(handler)
    response = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Hi"}]},
    )

    assert response.status_code == 429


def test_chat_completion_upstream_500_returns_502_without_leaking_key() -> None:
    secret = "gsk_super_secret_fake_key"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text=f"Internal error echoing {secret}")

    client = _make_client_with_handler(handler, api_key=secret)
    response = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Hi"}]},
    )

    assert response.status_code == 502
    assert secret not in response.text


def test_chat_completion_invalid_upstream_response_returns_502() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": "shape"})

    client = _make_client_with_handler(handler)
    response = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Hi"}]},
    )

    assert response.status_code == 502


def test_chat_completion_reads_real_lifespan_and_returns_503_when_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Override env vars directly so an existing local .env does not leak into tests.
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            response = client.post(
                "/v1/chat/completions",
                json={"messages": [{"role": "user", "content": "Hi"}]},
            )
            assert response.status_code == 503
            assert "GROQ_API_KEY" in response.json()["detail"]
    finally:
        get_settings.cache_clear()


def test_chat_completion_routes_to_gemini_via_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={**FAKE_CHAT_RESPONSE, "model": "gemini-flash"})

    real_async_client = httpx.AsyncClient

    def make_mock_async_client() -> httpx.AsyncClient:
        return real_async_client(transport=httpx.MockTransport(handler))

    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setattr("app.main.httpx.AsyncClient", make_mock_async_client)
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            response = client.post(
                "/v1/chat/completions",
                headers={"X-Provider": " GeMiNi "},
                json={"messages": [{"role": "user", "content": "Hi Gemini"}]},
            )
            assert response.status_code == 200
            assert captured["url"] == (
                "https://generativelanguage.googleapis.com/v1beta/openai/"
                "chat/completions"
            )
            assert captured["auth"] == "Bearer fake-gemini-key"
            assert captured["body"] == {
                "model": "gemini-2.5-flash",
                "messages": [{"role": "user", "content": "Hi Gemini"}],
            }
    finally:
        get_settings.cache_clear()


def test_chat_completion_blank_provider_header_uses_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            response = client.post(
                "/v1/chat/completions",
                headers={"X-Provider": "   "},
                json={"messages": [{"role": "user", "content": "Hi"}]},
            )
            assert response.status_code == 503
            assert "GEMINI_API_KEY" in response.json()["detail"]
    finally:
        get_settings.cache_clear()


def test_chat_completion_unsupported_provider_header_returns_400() -> None:
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            response = client.post(
                "/v1/chat/completions",
                headers={"X-Provider": "unknown-llm"},
                json={"messages": [{"role": "user", "content": "Hi"}]},
            )
            assert response.status_code == 400
            assert "Unsupported provider 'unknown-llm'" in response.json()["detail"]
    finally:
        get_settings.cache_clear()
