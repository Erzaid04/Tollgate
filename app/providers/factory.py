import httpx

from app.core.config import Settings
from app.providers.base import LLMProvider, ProviderError
from app.providers.gemini import GeminiClient
from app.providers.groq import GroqClient

SUPPORTED_PROVIDERS = ("groq", "gemini")


def build_provider(
    provider_name: str,
    http_client: httpx.AsyncClient,
    settings: Settings,
) -> LLMProvider:
    normalized = provider_name.strip().lower()

    if normalized == "groq":
        return GroqClient(
            http_client=http_client,
            api_key=settings.GROQ_API_KEY,
            base_url=settings.GROQ_BASE_URL,
            default_model=settings.GROQ_MODEL,
            timeout_seconds=settings.REQUEST_TIMEOUT_SECONDS,
        )

    if normalized == "gemini":
        return GeminiClient(
            http_client=http_client,
            api_key=settings.GEMINI_API_KEY,
            base_url=settings.GEMINI_BASE_URL,
            default_model=settings.GEMINI_MODEL,
            timeout_seconds=settings.REQUEST_TIMEOUT_SECONDS,
        )

    supported = ", ".join(SUPPORTED_PROVIDERS)
    raise ProviderError(
        status_code=400,
        detail=f"Unsupported provider '{normalized}'. Supported: {supported}.",
    )
