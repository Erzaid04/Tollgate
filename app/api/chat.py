from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.config import Settings, get_settings
from app.providers.base import ProviderError
from app.schemas.chat import ChatCompletionRequest, ChatCompletionResponse
from app.services.chat_service import ChatService

router = APIRouter(prefix="/v1", tags=["chat"])


def get_http_client(request: Request) -> httpx.AsyncClient:
    return request.app.state.http_client


def get_chat_service(
    settings: Annotated[Settings, Depends(get_settings)],
    http_client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> ChatService:
    return ChatService(settings=settings, http_client=http_client)


@router.post("/chat/completions", response_model=ChatCompletionResponse)
async def create_chat_completion(
    payload: ChatCompletionRequest,
    chat_service: Annotated[ChatService, Depends(get_chat_service)],
) -> ChatCompletionResponse:
    try:
        return await chat_service.create_chat_completion(payload)
    except ProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
