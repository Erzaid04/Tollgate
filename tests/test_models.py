import pytest
from fastapi.testclient import TestClient

from app.main import create_app


# These tests cover the models listing shape, not auth.
@pytest.fixture(autouse=True)
def _bypass_auth(no_auth: None) -> None:  # noqa: PT004
    ...


def test_list_models_returns_openai_shape_with_provider_prefixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")

    client = TestClient(create_app())
    response = client.get("/v1/models")

    assert response.status_code == 200
    assert response.json() == {
        "object": "list",
        "data": [
            {
                "id": "groq/openai/gpt-oss-20b",
                "object": "model",
                "owned_by": "groq",
            },
            {
                "id": "gemini/gemini-2.5-flash",
                "object": "model",
                "owned_by": "gemini",
            },
        ],
    }
