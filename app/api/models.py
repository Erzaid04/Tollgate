from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_authenticated_key
from app.core.config import Settings, get_settings
from app.db.models.api_key import ApiKey
from app.schemas.models import ModelInfo, ModelListResponse

router = APIRouter(prefix="/v1", tags=["models"])


@router.get("/models", response_model=ModelListResponse)
def list_models(
    settings: Annotated[Settings, Depends(get_settings)],
    _api_key: Annotated[ApiKey, Depends(get_authenticated_key)],
) -> ModelListResponse:
    return ModelListResponse(
        data=[
            ModelInfo(id=f"groq/{settings.GROQ_MODEL}", owned_by="groq"),
            ModelInfo(id=f"gemini/{settings.GEMINI_MODEL}", owned_by="gemini"),
        ]
    )
