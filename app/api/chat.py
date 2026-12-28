import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.config import Settings, get_settings
from app.providers.groq import GroqClient, ProviderError
from app.schemas.chat import ChatCompletionRequest, ChatCompletionResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["chat"])


def get_groq_client(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> GroqClient:
    return GroqClient(
        http_client=request.app.state.http_client,
        api_key=settings.GROQ_API_KEY,
        base_url=settings.GROQ_BASE_URL,
        default_model=settings.GROQ_MODEL,
        timeout_seconds=settings.REQUEST_TIMEOUT_SECONDS,
    )


@router.post("/chat/completions", response_model=ChatCompletionResponse)
async def create_chat_completion(
    payload: ChatCompletionRequest,
    groq_client: Annotated[GroqClient, Depends(get_groq_client)],
) -> ChatCompletionResponse:
    started = time.perf_counter()
    try:
        result = await groq_client.chat_completions(payload)
    except ProviderError as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        logger.warning(
            "Chat completion failed status=%d latency_ms=%d detail=%s",
            exc.status_code,
            elapsed_ms,
            exc.detail,
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    total_tokens = result.usage.total_tokens if result.usage else None
    logger.info(
        "Chat completion succeeded model=%s latency_ms=%d total_tokens=%s",
        result.model,
        elapsed_ms,
        total_tokens,
    )
    return result
