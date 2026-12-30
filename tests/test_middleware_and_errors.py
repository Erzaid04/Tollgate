import pytest
from fastapi.testclient import TestClient

from app.main import create_app


# Tests that call /v1/chat/completions (validation error test) bypass auth.
@pytest.fixture(autouse=True)
def _bypass_auth(no_auth: None) -> None:  # noqa: PT004
    ...


def test_request_id_generated_when_header_missing() -> None:
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    request_id = response.headers.get("X-Request-ID")
    assert request_id is not None
    assert len(request_id) == 32


def test_request_id_echoes_safe_client_header() -> None:
    client = TestClient(create_app())

    response = client.get("/health", headers={"X-Request-ID": "client-trace_01.a"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "client-trace_01.a"


def test_request_id_replaces_unsafe_or_oversized_header() -> None:
    client = TestClient(create_app())

    response = client.get("/health", headers={"X-Request-ID": "bad id! " * 20})

    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    assert "bad id" not in request_id
    assert len(request_id) == 32


def test_validation_error_uses_openai_error_envelope() -> None:
    with TestClient(create_app()) as client:
        response = client.post("/v1/chat/completions", json={"messages": []})

    assert response.status_code == 422
    assert "X-Request-ID" in response.headers
    body = response.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["type"] == "invalid_request_error"
    assert body["error"]["code"] == "validation_error"
    assert "body.messages" in body["error"]["message"]


def test_unhandled_exception_returns_safe_500_envelope() -> None:
    app = create_app()

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("sensitive internal database password")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/boom", headers={"X-Request-ID": "trace-500-check"})

    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "trace-500-check"
    assert response.json() == {
        "error": {
            "message": "Internal server error.",
            "type": "server_error",
            "code": "internal_error",
        }
    }
    assert "sensitive" not in response.text
