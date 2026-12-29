import httpx
from pydantic import SecretStr

from app.core.config import Settings
from app.providers.base import LLMProvider, ProviderError
from app.providers.gemini import GeminiClient
from app.providers.groq import GroqClient

SUPPORTED_PROVIDERS = ("groq", "gemini")


def _unwrap_secret(secret: SecretStr | None) -> str | None:
    return secret.get_secret_value() if secret is not None else None


def parse_model_target(
    model: str | None, default_provider: str
) -> tuple[str, str | None]:
    """Return (provider_name, upstream_model) from an optional provider/model string.

    Only splits on the first slash AND only treats the prefix as a provider if it is in
    SUPPORTED_PROVIDERS, so model IDs like 'openai/gpt-oss-20b' fall back safely to
    default_provider instead of failing with 'unsupported provider openai'.
    """
    fallback_provider = default_provider.strip().lower()
    if not model or not model.strip():
        return fallback_provider, None

    cleaned = model.strip()
    if "/" in cleaned:
        prefix, rest = cleaned.split("/", 1)
        normalized_prefix = prefix.strip().lower()
        if normalized_prefix in SUPPORTED_PROVIDERS:
            upstream_model = rest.strip()
            if not upstream_model:
                raise ProviderError(
                    status_code=400,
                    detail=(
                        f"Model name cannot be empty after provider prefix "
                        f"'{normalized_prefix}/'."
                    ),
                )
            return normalized_prefix, upstream_model

    return fallback_provider, cleaned


def build_provider(
    provider_name: str,
    http_client: httpx.AsyncClient,
    settings: Settings,
) -> LLMProvider:
    normalized = provider_name.strip().lower()

    if normalized == "groq":
        return GroqClient(
            http_client=http_client,
            api_key=_unwrap_secret(settings.GROQ_API_KEY),
            base_url=settings.GROQ_BASE_URL,
            default_model=settings.GROQ_MODEL,
            timeout_seconds=settings.REQUEST_TIMEOUT_SECONDS,
        )

    if normalized == "gemini":
        return GeminiClient(
            http_client=http_client,
            api_key=_unwrap_secret(settings.GEMINI_API_KEY),
            base_url=settings.GEMINI_BASE_URL,
            default_model=settings.GEMINI_MODEL,
            timeout_seconds=settings.REQUEST_TIMEOUT_SECONDS,
        )

    supported = ", ".join(SUPPORTED_PROVIDERS)
    safe_name = normalized[:40]
    raise ProviderError(
        status_code=400,
        detail=f"Unsupported provider '{safe_name}'. Supported: {supported}.",
    )
