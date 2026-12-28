import httpx
import pytest

from app.core.config import Settings
from app.providers.base import ProviderError
from app.providers.factory import build_provider
from app.providers.gemini import GeminiClient
from app.providers.groq import GroqClient
from app.schemas.chat import ChatCompletionRequest, ChatMessage


def test_build_provider_returns_groq_client() -> None:
    settings = Settings(_env_file=None, GROQ_API_KEY="fake-groq")
    client = httpx.AsyncClient()

    provider = build_provider("GROQ", client, settings)

    assert isinstance(provider, GroqClient)
    assert provider.name == "groq"
    assert provider.base_url == "https://api.groq.com/openai/v1"


def test_build_provider_returns_gemini_client() -> None:
    settings = Settings(_env_file=None, GEMINI_API_KEY="fake-gemini")
    client = httpx.AsyncClient()

    provider = build_provider("gemini", client, settings)

    assert isinstance(provider, GeminiClient)
    assert provider.name == "gemini"
    assert (
        provider.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    )


def test_build_provider_rejects_unknown_provider() -> None:
    settings = Settings(_env_file=None)
    client = httpx.AsyncClient()

    with pytest.raises(ProviderError) as exc_info:
        build_provider("cohere", client, settings)

    assert exc_info.value.status_code == 400
    assert "cohere" in exc_info.value.detail


@pytest.mark.anyio
async def test_gemini_client_missing_key_names_gemini_env_var() -> None:
    provider = GeminiClient(
        http_client=httpx.AsyncClient(),
        api_key="",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        default_model="gemini-2.5-flash",
        timeout_seconds=5.0,
    )
    request = ChatCompletionRequest(
        messages=[ChatMessage(role="user", content="Hello")]
    )

    with pytest.raises(ProviderError) as exc_info:
        await provider.chat_completions(request)

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "GEMINI_API_KEY is not configured."
