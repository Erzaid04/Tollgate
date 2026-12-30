import logging
import uuid
from typing import Annotated

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.api.deps import get_authenticated_key
from app.core.config import Settings, get_settings
from app.db.engine import get_session_factory
from app.db.models.api_key import ApiKey
from app.db.repositories.request_logs import create_request_log
from app.middleware.request_id import get_request_id
from app.providers.base import ProviderError
from app.providers.factory import parse_model_target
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
    *,
    api_key_id: uuid.UUID,
    meta: ChatMeta,
    status_code: int,
    endpoint: str,
    stream: bool,
    request_id: str,
) -> None:
    """Write one request_log row using its own independent session.

    Opens a fresh session from the factory so the log write is fully independent
    of the request's auth/dependency session.  Never raises — failures are
    swallowed so they can never change the HTTP response.
    """
    try:
        factory = get_session_factory()
        async with factory() as log_session:
            await create_request_log(
                log_session,
                request_id=request_id,
                api_key_id=api_key_id,
                provider=meta.provider_name,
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
        # A logging failure must never alter the HTTP response.
        logger.warning("Failed to write request_log: %s", exc.__class__.__name__)


@router.post("/chat/completions", response_model=None)
async def create_chat_completion(
    payload: ChatCompletionRequest,
    background_tasks: BackgroundTasks,
    chat_service: Annotated[ChatService, Depends(get_chat_service)],
    api_key: Annotated[ApiKey, Depends(get_authenticated_key)],
) -> ChatCompletionResponse | StreamingResponse:
    endpoint = "/v1/chat/completions"
    request_id = get_request_id()

    # Pre-parse the provider/model so error log rows have a real provider name.
    # This can itself raise ProviderError (e.g. "groq/" with empty model).
    try:
        _provider_name, _upstream_model = parse_model_target(
            payload.model, get_settings().DEFAULT_PROVIDER
        )
    except ProviderError as exc:
        err_meta = ChatMeta(
            provider_name=get_settings().DEFAULT_PROVIDER,
            upstream_model=payload.model,
            latency_ms=0,
            error_type=type(exc).__name__,
        )
        await _write_log(
            api_key_id=api_key.id,
            meta=err_meta,
            status_code=exc.status_code,
            endpoint=endpoint,
            stream=payload.stream,
            request_id=request_id,
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    # ── Streaming path ────────────────────────────────────────────────────────
    if payload.stream:
        try:
            stream, meta = await chat_service.stream_chat_completion(payload)
        except ProviderError as exc:
            # Stream never started — log synchronously before raising.
            err_meta = ChatMeta(
                provider_name=_provider_name,
                upstream_model=_upstream_model,
                latency_ms=0,
                error_type=type(exc).__name__,
            )
            await _write_log(
                api_key_id=api_key.id,
                meta=err_meta,
                status_code=exc.status_code,
                endpoint=endpoint,
                stream=True,
                request_id=request_id,
            )
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

        # Wrap the stream: log exactly one row after the final byte (or on error).
        async def _streaming_with_log():  # type: ignore[return]
            try:
                async for chunk in stream:
                    yield chunk
            finally:
                # meta.latency_ms is set by ChatService when the inner stream ends.
                await _write_log(
                    api_key_id=api_key.id,
                    meta=meta,
                    status_code=200,
                    endpoint=endpoint,
                    stream=True,
                    request_id=request_id,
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
        err_meta = ChatMeta(
            provider_name=_provider_name,
            upstream_model=_upstream_model,
            latency_ms=0,
            error_type=type(exc).__name__,
        )
        # Log synchronously so the row exists before the exception propagates.
        # _write_log is wrapped in try/except so it cannot mask the ProviderError.
        await _write_log(
            api_key_id=api_key.id,
            meta=err_meta,
            status_code=exc.status_code,
            endpoint=endpoint,
            stream=False,
            request_id=request_id,
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    # Success — log in a background task so it doesn't add to response latency.
    background_tasks.add_task(
        _write_log,
        api_key_id=api_key.id,
        meta=meta,
        status_code=200,
        endpoint=endpoint,
        stream=False,
        request_id=request_id,
    )
    return result
