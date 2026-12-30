import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.chat import get_http_client
from app.main import create_app


# These tests cover routing and provider logic, not auth.
# Bypass the auth dependency so no database key is needed.
@pytest.fixture(autouse=True)
def _bypass_auth(no_auth: None) -> None:  # noqa: PT004
    ...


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


def _make_app_with_handler(handler):
    app = create_app()
    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app.dependency_overrides[get_http_client] = lambda: mock_http
    return app


def test_chat_completion_happy_path_uses_default_provider_and_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json=FAKE_CHAT_RESPONSE)

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}]},
        )

    assert response.status_code == 200
    assert response.json() == FAKE_CHAT_RESPONSE
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["auth"] == "Bearer fake-groq-key"
    assert captured["body"] == {
        "model": "openai/gpt-oss-20b",
        "messages": [{"role": "user", "content": "Hi"}],
    }


def test_chat_completion_routes_gemini_prefix_and_strips_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200, json={**FAKE_CHAT_RESPONSE, "model": "gemini-2.5-flash"}
        )

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "gemini/gemini-2.5-flash",
                "messages": [{"role": "user", "content": "Hi Gemini"}],
            },
        )

    assert response.status_code == 200
    assert captured["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    )
    assert captured["auth"] == "Bearer fake-gemini-key"
    assert captured["body"] == {
        "model": "gemini-2.5-flash",
        "messages": [{"role": "user", "content": "Hi Gemini"}],
    }


def test_chat_completion_strips_only_first_slash_for_groq_prefixed_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "gemini")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json=FAKE_CHAT_RESPONSE)

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "groq/openai/gpt-oss-120b",
                "messages": [
                    {"role": "system", "content": "Be brief."},
                    {"role": "user", "content": "Say hi."},
                ],
                "temperature": 0.4,
                "max_tokens": 64,
            },
        )

    assert response.status_code == 200
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["body"] == {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "system", "content": "Be brief."},
            {"role": "user", "content": "Say hi."},
        ],
        "temperature": 0.4,
        "max_tokens": 64,
    }


def test_chat_completion_bare_slashed_model_uses_default_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    captured_body: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json=FAKE_CHAT_RESPONSE)

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "openai/gpt-oss-20b",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )

    assert response.status_code == 200
    assert captured_body["model"] == "openai/gpt-oss-20b"


def test_chat_completion_empty_model_after_provider_prefix_returns_400() -> None:
    with TestClient(create_app()) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "groq/",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )

    assert response.status_code == 400
    assert response.json()["error"]["type"] == "invalid_request_error"
    assert "cannot be empty" in response.json()["error"]["message"]


@pytest.mark.parametrize("api_key", ["", "   "])
def test_chat_completion_missing_api_key_returns_503(
    monkeypatch: pytest.MonkeyPatch, api_key: str
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", api_key)

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Upstream should not be called without an API key")

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}]},
        )

    assert response.status_code == 503
    assert response.json()["error"]["type"] == "service_unavailable"
    assert response.json()["error"]["code"] == "service_unavailable"
    assert "GROQ_API_KEY" in response.json()["error"]["message"]


def test_chat_completion_missing_gemini_key_returns_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "")

    with TestClient(create_app()) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "gemini/gemini-2.5-flash",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )

    assert response.status_code == 503
    assert response.json()["error"]["type"] == "service_unavailable"
    assert "GEMINI_API_KEY" in response.json()["error"]["message"]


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

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post("/v1/chat/completions", json=payload)

    assert response.status_code == 422


def test_chat_completion_timeout_returns_504(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Timed out", request=request)

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}]},
        )

    assert response.status_code == 504
    assert response.json()["error"]["type"] == "timeout_error"


def test_chat_completion_network_error_returns_502(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}]},
        )

    assert response.status_code == 502
    assert response.json()["error"]["type"] == "upstream_error"


def test_chat_completion_rate_limit_returns_429(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Rate limit hit"}})

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}]},
        )

    assert response.status_code == 429
    assert response.json()["error"]["type"] == "rate_limit_error"


def test_chat_completion_upstream_500_returns_502_without_leaking_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "gsk_super_secret_fake_key"
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", secret)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text=f"Internal error echoing {secret}")

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}]},
        )

    assert response.status_code == 502
    assert secret not in response.text


def test_chat_completion_invalid_upstream_response_returns_502(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": "shape"})

    with TestClient(_make_app_with_handler(handler)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}]},
        )

    assert response.status_code == 502


def test_chat_completion_invalid_default_provider_returns_400(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEFAULT_PROVIDER", "unknown-llm")

    with TestClient(create_app()) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hi"}]},
        )

    assert response.status_code == 400
    assert response.json()["error"]["type"] == "invalid_request_error"
    assert "Unsupported provider 'unknown-llm'" in response.json()["error"]["message"]
