import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from app.core.config import Settings
from app.providers.base import LLMProvider, ProviderError
from app.providers.factory import build_provider, parse_model_target
from app.schemas.chat import ChatCompletionRequest, ChatCompletionResponse

logger = logging.getLogger(__name__)


@dataclass
class ChatMeta:
    """Metadata about a completed chat call, used by the route to write request_logs."""

    provider_name: str
    upstream_model: str | None  # None when the provider uses its configured default
    latency_ms: int
    # Token counts — None for streams (usage not parsed from raw SSE bytes yet).
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    # Set to the provider error status code when the call fails.
    error_status_code: int | None = None
    error_type: str | None = None


class ChatService:
    """Orchestrates chat completion requests independently of FastAPI HTTP details."""

    def __init__(self, settings: Settings, http_client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.http_client = http_client

    def _prepare(
        self, payload: ChatCompletionRequest
    ) -> tuple[LLMProvider, ChatCompletionRequest, str, str | None]:
        """Return (provider, upstream_payload, provider_name, upstream_model)."""
        provider_name, upstream_model = parse_model_target(
            payload.model, self.settings.DEFAULT_PROVIDER
        )
        provider = build_provider(
            provider_name=provider_name,
            http_client=self.http_client,
            settings=self.settings,
        )
        upstream_payload = payload.model_copy(update={"model": upstream_model})
        return provider, upstream_payload, provider_name, upstream_model

    async def create_chat_completion(
        self, payload: ChatCompletionRequest
    ) -> tuple[ChatCompletionResponse, ChatMeta]:
        """Return (response, metadata).  Raises ProviderError on failure."""
        provider, upstream_payload, provider_name, upstream_model = self._prepare(
            payload
        )

        started = time.perf_counter()
        try:
            result = await provider.chat_completions(upstream_payload)
        except ProviderError as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            logger.warning(
                "Chat completion failed provider=%s status=%d latency_ms=%d",
                provider_name,
                exc.status_code,
                elapsed_ms,
            )
            raise

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        meta = ChatMeta(
            provider_name=provider_name,
            upstream_model=upstream_model,
            latency_ms=elapsed_ms,
            prompt_tokens=result.usage.prompt_tokens if result.usage else None,
            completion_tokens=result.usage.completion_tokens if result.usage else None,
            total_tokens=result.usage.total_tokens if result.usage else None,
        )
        logger.info(
            "Chat completion succeeded provider=%s model=%s latency_ms=%d "
            "total_tokens=%s",
            provider_name,
            result.model,
            elapsed_ms,
            meta.total_tokens,
        )
        return result, meta

    async def stream_chat_completion(
        self, payload: ChatCompletionRequest
    ) -> tuple[AsyncIterator[bytes], ChatMeta]:
        """Return (byte_stream, metadata).  Raises ProviderError before streaming."""
        provider, upstream_payload, provider_name, upstream_model = self._prepare(
            payload
        )

        started = time.perf_counter()
        try:
            upstream_stream = await provider.stream_chat_completions(upstream_payload)
        except ProviderError as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            logger.warning(
                "Chat stream failed provider=%s status=%d latency_ms=%d",
                provider_name,
                exc.status_code,
                elapsed_ms,
            )
            raise

        logger.info(
            "Chat stream started provider=%s model=%s",
            provider_name,
            upstream_payload.model or "default",
        )

        # meta will be mutated once the stream finishes (latency_ms updated).
        meta = ChatMeta(
            provider_name=provider_name,
            upstream_model=upstream_model,
            latency_ms=0,  # updated inside _logged_stream when it closes
        )

        async def _logged_stream() -> AsyncIterator[bytes]:
            try:
                async for chunk in upstream_stream:
                    yield chunk
            finally:
                meta.latency_ms = int((time.perf_counter() - started) * 1000)
                logger.info(
                    "Chat stream finished provider=%s latency_ms=%d",
                    provider_name,
                    meta.latency_ms,
                )

        return _logged_stream(), meta
