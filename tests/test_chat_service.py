import json

import httpx
import pytest

from app.core.config import Settings
from app.providers.base import ProviderError
from app.schemas.chat import ChatCompletionRequest, ChatMessage
from app.services.chat_service import ChatService

FAKE_RESPONSE = {
    "id": "chatcmpl-svc-1",
    "object": "chat.completion",
    "created": 1700000000,
    "model": "gemini-2.5-flash",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "Service reply"},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
}


@pytest.mark.anyio
async def test_chat_service_strips_prefix_and_returns_response() -> None:
    captured_body: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json=FAKE_RESPONSE)

    settings = Settings(_env_file=None, GEMINI_API_KEY="fake-gemini")
    payload = ChatCompletionRequest(
        model="gemini/gemini-2.5-flash",
        messages=[ChatMessage(role="user", content="Hi")],
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        service = ChatService(settings=settings, http_client=http_client)
        result = await service.create_chat_completion(payload)

    assert result.choices[0].message.content == "Service reply"
    assert captured_body["model"] == "gemini-2.5-flash"


@pytest.mark.anyio
async def test_chat_service_raises_provider_error_when_key_missing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Upstream must not be called without a key")

    settings = Settings(_env_file=None, DEFAULT_PROVIDER="groq", GROQ_API_KEY="")
    payload = ChatCompletionRequest(
        messages=[ChatMessage(role="user", content="Hi")],
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        service = ChatService(settings=settings, http_client=http_client)
        with pytest.raises(ProviderError) as exc_info:
            await service.create_chat_completion(payload)

    assert exc_info.value.status_code == 503
    assert "GROQ_API_KEY" in exc_info.value.detail
