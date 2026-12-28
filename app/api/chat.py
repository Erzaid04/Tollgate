import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from app.core.config import Settings, get_settings
from app.providers.base import LLMProvider, ProviderError
from app.providers.factory import build_provider
from app.schemas.chat import ChatCompletionRequest, ChatCompletionResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["chat"])


def get_llm_provider(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    x_provider: Annotated[str | None, Header(alias="X-Provider")] = None,
) -> LLMProvider:
    # Blank or omitted header falls back to the configured DEFAULT_PROVIDER.
    provider_name = (
        x_provider.strip()
        if x_provider and x_provider.strip()
        else settings.DEFAULT_PROVIDER
    )
    try:
        return build_provider(
            provider_name=provider_name,
            http_client=request.app.state.http_client,
            settings=settings,
        )
    except ProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/chat/completions", response_model=ChatCompletionResponse)
async def create_chat_completion(
    payload: ChatCompletionRequest,
    provider: Annotated[LLMProvider, Depends(get_llm_provider)],
) -> ChatCompletionResponse:
    started = time.perf_counter()
    try:
        result = await provider.chat_completions(payload)
    except ProviderError as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        logger.warning(
            "Chat completion failed provider=%s status=%d latency_ms=%d detail=%s",
            provider.name,
            exc.status_code,
            elapsed_ms,
            exc.detail,
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    total_tokens = result.usage.total_tokens if result.usage else None
    logger.info(
        "Chat completion succeeded provider=%s model=%s latency_ms=%d total_tokens=%s",
        provider.name,
        result.model,
        elapsed_ms,
        total_tokens,
    )
    return result
