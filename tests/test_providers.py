import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.providers.base import ProviderError
from app.providers.factory import build_provider
from app.providers.gemini import GeminiClient
from app.providers.groq import GroqClient
from app.schemas.chat import ChatCompletionRequest, ChatMessage


@pytest.mark.anyio
async def test_build_provider_returns_groq_client() -> None:
    settings = Settings(_env_file=None, GROQ_API_KEY="fake-groq")
    async with httpx.AsyncClient() as client:
        provider = build_provider("GROQ", client, settings)

    assert isinstance(provider, GroqClient)
    assert provider.name == "groq"
    assert provider.base_url == "https://api.groq.com/openai/v1"
    assert provider.api_key == "fake-groq"


@pytest.mark.anyio
async def test_build_provider_returns_gemini_client() -> None:
    settings = Settings(_env_file=None, GEMINI_API_KEY="fake-gemini")
    async with httpx.AsyncClient() as client:
        provider = build_provider("gemini", client, settings)

    assert isinstance(provider, GeminiClient)
    assert provider.name == "gemini"
    assert (
        provider.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    )
    assert provider.api_key == "fake-gemini"


@pytest.mark.anyio
async def test_build_provider_rejects_unknown_provider() -> None:
    settings = Settings(_env_file=None)
    async with httpx.AsyncClient() as client:
        with pytest.raises(ProviderError) as exc_info:
            build_provider("cohere", client, settings)

    assert exc_info.value.status_code == 400
    assert "cohere" in exc_info.value.detail


@pytest.mark.anyio
async def test_gemini_client_missing_key_names_gemini_env_var() -> None:
    async with httpx.AsyncClient() as client:
        provider = GeminiClient(
            http_client=client,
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


def test_settings_masks_api_keys_in_str_and_repr() -> None:
    groq_secret = "gsk_very_secret_value"
    gemini_secret = "AIza_very_secret_value"
    settings = Settings(
        _env_file=None,
        GROQ_API_KEY=groq_secret,
        GEMINI_API_KEY=gemini_secret,
    )

    assert groq_secret not in str(settings)
    assert groq_secret not in repr(settings)
    assert gemini_secret not in str(settings)
    assert gemini_secret not in repr(settings)
    assert settings.GROQ_API_KEY is not None
    assert settings.GROQ_API_KEY.get_secret_value() == groq_secret


def test_settings_normalizes_lowercase_log_level() -> None:
    settings = Settings(_env_file=None, LOG_LEVEL="  debug ")

    assert settings.LOG_LEVEL == "DEBUG"


def test_settings_rejects_invalid_log_level() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, LOG_LEVEL="VERBOSE")


@pytest.mark.parametrize("timeout", [0, -1, -0.5])
def test_settings_rejects_non_positive_timeout(timeout: float) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, REQUEST_TIMEOUT_SECONDS=timeout)
