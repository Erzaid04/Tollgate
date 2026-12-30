import logging
from typing import Annotated

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_authenticated_key
from app.core.config import Settings, get_settings
from app.db.engine import get_session
from app.db.models.api_key import ApiKey
from app.db.repositories.request_logs import create_request_log
from app.middleware.request_id import get_request_id
from app.providers.base import ProviderError
from app.schemas.chat import ChatCompletionRequest, ChatCompletionResponse
from app.services.chat_service import ChatMeta, ChatService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["chat"])


def get_http_client(request: Request) -> httpx.AsyncClient:
    return request.app.state.http_client


def get_chat_service(
    settings: Annotated[Settings, Depends(get_settings)],
    http_client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> ChatService:
    return ChatService(settings=settings, http_client=http_client)


async def _write_log(
    session: AsyncSession,
    *,
    api_key: ApiKey,
    meta: ChatMeta,
    status_code: int,
    endpoint: str,
    stream: bool,
) -> None:
    """Write one request_log row.  Never raises — failures are logged and swallowed."""
    try:
        await create_request_log(
            session,
            request_id=get_request_id(),
            api_key_id=api_key.id,
            provider=meta.provider_name,
            # Use upstream_model when known; fall back to provider default label.
            model=meta.upstream_model or meta.provider_name,
            endpoint=endpoint,
            status_code=status_code,
            latency_ms=meta.latency_ms,
            prompt_tokens=meta.prompt_tokens,
            completion_tokens=meta.completion_tokens,
            total_tokens=meta.total_tokens,
            stream=stream,
            error_type=meta.error_type,
        )
    except Exception as exc:  # noqa: BLE001
        # Logging must never break the API response.
        logger.warning("Failed to write request_log: %s", exc.__class__.__name__)


@router.post("/chat/completions", response_model=None)
async def create_chat_completion(
    payload: ChatCompletionRequest,
    background_tasks: BackgroundTasks,
    chat_service: Annotated[ChatService, Depends(get_chat_service)],
    api_key: Annotated[ApiKey, Depends(get_authenticated_key)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ChatCompletionResponse | StreamingResponse:
    endpoint = "/v1/chat/completions"

    # ── Streaming path ────────────────────────────────────────────────────────
    if payload.stream:
        try:
            stream, meta = await chat_service.stream_chat_completion(payload)
        except ProviderError as exc:
            # Stream failed before any bytes were sent — log it now, not in background.
            meta = ChatMeta(
                provider_name=exc.detail,
                upstream_model=None,
                latency_ms=0,
                error_type=type(exc).__name__,
            )
            background_tasks.add_task(
                _write_log,
                session,
                api_key=api_key,
                meta=meta,
                status_code=exc.status_code,
                endpoint=endpoint,
                stream=True,
            )
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

        # Wrap the stream so we log AFTER the last byte is delivered.
        async def _streaming_with_log():  # type: ignore[return]
            async for chunk in stream:
                yield chunk
            # Stream finished — meta.latency_ms is now populated by ChatService.
            await _write_log(
                session,
                api_key=api_key,
                meta=meta,
                status_code=200,
                endpoint=endpoint,
                stream=True,
            )

        return StreamingResponse(
            _streaming_with_log(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    # ── Non-streaming path ────────────────────────────────────────────────────
    try:
        result, meta = await chat_service.create_chat_completion(payload)
    except ProviderError as exc:
        meta = ChatMeta(
            provider_name=exc.detail,
            upstream_model=None,
            latency_ms=0,
            error_type=type(exc).__name__,
        )
        # Write the error log immediately (not via BackgroundTasks) so it
        # is committed before the HTTPException propagates.
        await _write_log(
            session,
            api_key=api_key,
            meta=meta,
            status_code=exc.status_code,
            endpoint=endpoint,
            stream=False,
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    background_tasks.add_task(
        _write_log,
        session,
        api_key=api_key,
        meta=meta,
        status_code=200,
        endpoint=endpoint,
        stream=False,
    )
    return result
