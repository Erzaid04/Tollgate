from collections.abc import AsyncIterator
from typing import Protocol

import httpx
from pydantic import ValidationError

from app.schemas.chat import ChatCompletionRequest, ChatCompletionResponse


class ProviderError(Exception):
    """Error raised when an upstream LLM provider call cannot be fulfilled."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class LLMProvider(Protocol):
    """Common interface implemented by every upstream LLM provider adapter."""

    name: str

    async def chat_completions(
        self, request: ChatCompletionRequest
    ) -> ChatCompletionResponse: ...

    async def stream_chat_completions(
        self, request: ChatCompletionRequest
    ) -> AsyncIterator[bytes]: ...


class OpenAICompatibleProvider:
    """Shared client for providers exposing OpenAI-compatible /chat/completions."""

    name: str
    api_key_env_name: str

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        api_key: str | None,
        base_url: str,
        default_model: str,
        timeout_seconds: float,
    ) -> None:
        self.http_client = http_client
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self.timeout_seconds = timeout_seconds

    def _require_api_key(self) -> str:
        if not self.api_key or not self.api_key.strip():
            raise ProviderError(
                status_code=503,
                detail=f"{self.api_key_env_name} is not configured.",
            )
        return self.api_key

    def _build_payload(
        self, request: ChatCompletionRequest, *, stream: bool
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "model": request.model or self.default_model,
            "messages": [msg.model_dump() for msg in request.messages],
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if stream:
            payload["stream"] = True
        return payload

    def _raise_for_upstream_status(self, response: httpx.Response) -> None:
        if response.status_code == 429:
            raise ProviderError(
                status_code=429,
                detail="Upstream LLM provider rate limit exceeded.",
            )
        if response.status_code >= 400:
            raise ProviderError(
                status_code=502,
                detail=f"Upstream LLM provider returned status {response.status_code}.",
            )

    async def chat_completions(
        self, request: ChatCompletionRequest
    ) -> ChatCompletionResponse:
        api_key = self._require_api_key()
        payload = self._build_payload(request, stream=False)
        url = f"{self.base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}

        try:
            response = await self.http_client.post(
                url,
                json=payload,
                headers=headers,
                timeout=self.timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                status_code=504,
                detail="Upstream LLM provider timed out.",
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderError(
                status_code=502,
                detail="Could not reach upstream LLM provider.",
            ) from exc

        self._raise_for_upstream_status(response)

        try:
            return ChatCompletionResponse.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise ProviderError(
                status_code=502,
                detail="Upstream LLM provider returned an invalid response.",
            ) from exc

    async def stream_chat_completions(
        self, request: ChatCompletionRequest
    ) -> AsyncIterator[bytes]:
        api_key = self._require_api_key()
        payload = self._build_payload(request, stream=True)
        url = f"{self.base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}

        # Open with send(stream=True) so status errors raise BEFORE StreamingResponse
        # commits HTTP 200 headers; the returned generator closes the stream in finally.
        http_request = self.http_client.build_request(
            "POST",
            url,
            json=payload,
            headers=headers,
            timeout=self.timeout_seconds,
        )
        try:
            response = await self.http_client.send(http_request, stream=True)
        except httpx.TimeoutException as exc:
            raise ProviderError(
                status_code=504,
                detail="Upstream LLM provider timed out.",
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderError(
                status_code=502,
                detail="Could not reach upstream LLM provider.",
            ) from exc

        if response.status_code >= 400:
            try:
                self._raise_for_upstream_status(response)
            finally:
                await response.aclose()

        async def _iter_chunks() -> AsyncIterator[bytes]:
            try:
                async for chunk in response.aiter_bytes():
                    if chunk:
                        yield chunk
            finally:
                await response.aclose()

        return _iter_chunks()
