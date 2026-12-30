import json

import httpx
import pytest

from app.core.config import Settings
from app.providers.base import ProviderError
from app.schemas.chat import ChatCompletionRequest, ChatMessage
from app.services.chat_service import ChatMeta, ChatService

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
        result, meta = await service.create_chat_completion(payload)

    assert result.choices[0].message.content == "Service reply"
    assert captured_body["model"] == "gemini-2.5-flash"
    # Verify metadata is populated correctly.
    assert isinstance(meta, ChatMeta)
    assert meta.provider_name == "gemini"
    assert meta.upstream_model == "gemini-2.5-flash"
    assert meta.latency_ms >= 0
    assert meta.total_tokens == 8
    assert meta.prompt_tokens == 5
    assert meta.completion_tokens == 3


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


@pytest.mark.anyio
async def test_chat_service_stream_returns_meta() -> None:
    """stream_chat_completion returns (iterator, ChatMeta) with provider info."""

    chunks = [b"data: chunk1\n\n", b"data: chunk2\n\n", b"data: [DONE]\n\n"]
    chunk_iter = iter(chunks)

    class _FakeStream:
        def __aiter__(self):
            return self

        async def __anext__(self):
            try:
                return next(chunk_iter)
            except StopIteration:
                raise StopAsyncIteration from None

    settings = Settings(_env_file=None, GROQ_API_KEY="fake-groq")
    payload = ChatCompletionRequest(
        model="groq/openai/gpt-oss-20b",
        messages=[ChatMessage(role="user", content="Hi")],
    )

    from unittest.mock import AsyncMock, patch

    with patch(
        "app.providers.groq.GroqClient.stream_chat_completions",
        new=AsyncMock(return_value=_FakeStream()),
    ):
        async with httpx.AsyncClient() as http_client:
            service = ChatService(settings=settings, http_client=http_client)
            stream, meta = await service.stream_chat_completion(payload)

    assert isinstance(meta, ChatMeta)
    assert meta.provider_name == "groq"
    assert meta.upstream_model == "openai/gpt-oss-20b"
    # Consume the stream so latency_ms gets populated.
    collected = []
    async for chunk in stream:
        collected.append(chunk)
    assert collected == chunks
    assert meta.latency_ms >= 0
