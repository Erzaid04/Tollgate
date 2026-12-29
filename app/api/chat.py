import logging
import time
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.config import Settings, get_settings
from app.providers.base import ProviderError
from app.providers.factory import build_provider, parse_model_target
from app.schemas.chat import ChatCompletionRequest, ChatCompletionResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["chat"])


def get_http_client(request: Request) -> httpx.AsyncClient:
    return request.app.state.http_client


@router.post("/chat/completions", response_model=ChatCompletionResponse)
async def create_chat_completion(
    payload: ChatCompletionRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    http_client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> ChatCompletionResponse:
    try:
        provider_name, upstream_model = parse_model_target(
            payload.model, settings.DEFAULT_PROVIDER
        )
        provider = build_provider(
            provider_name=provider_name,
            http_client=http_client,
            settings=settings,
        )
    except ProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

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
