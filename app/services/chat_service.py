import logging
import time

import httpx

from app.core.config import Settings
from app.providers.base import ProviderError
from app.providers.factory import build_provider, parse_model_target
from app.schemas.chat import ChatCompletionRequest, ChatCompletionResponse

logger = logging.getLogger(__name__)


class ChatService:
    """Orchestrates chat completion requests independently of FastAPI HTTP details."""

    def __init__(self, settings: Settings, http_client: httpx.AsyncClient) -> None:
        self.settings = settings
        self.http_client = http_client

    async def create_chat_completion(
        self, payload: ChatCompletionRequest
    ) -> ChatCompletionResponse:
        provider_name, upstream_model = parse_model_target(
            payload.model, self.settings.DEFAULT_PROVIDER
        )
        provider = build_provider(
            provider_name=provider_name,
            http_client=self.http_client,
            settings=self.settings,
        )

        # Strip the gateway's provider/ prefix before forwarding to the upstream API.
        upstream_payload = payload.model_copy(update={"model": upstream_model})

        started = time.perf_counter()
        try:
            result = await provider.chat_completions(upstream_payload)
        except ProviderError as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            logger.warning(
                "Chat completion failed provider=%s status=%d latency_ms=%d detail=%s",
                provider.name,
                exc.status_code,
                elapsed_ms,
                exc.detail,
            )
            raise

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        total_tokens = result.usage.total_tokens if result.usage else None
        logger.info(
            "Chat completion succeeded provider=%s model=%s latency_ms=%d "
            "total_tokens=%s",
            provider.name,
            result.model,
            elapsed_ms,
            total_tokens,
        )
        return result
