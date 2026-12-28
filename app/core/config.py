from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "llm-gateway"
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"
    APP_VERSION: str = "0.1.0"

    # Provider selection (used when client omits X-Provider header).
    DEFAULT_PROVIDER: str = "groq"

    # Upstream Groq config (keep real keys only in local .env / secrets manager).
    GROQ_API_KEY: str | None = None
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    GROQ_MODEL: str = "openai/gpt-oss-20b"

    # Upstream Gemini OpenAI-compatible config (free key at https://aistudio.google.com).
    GEMINI_API_KEY: str | None = None
    GEMINI_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    GEMINI_MODEL: str = "gemini-2.5-flash"

    REQUEST_TIMEOUT_SECONDS: float = 30.0


@lru_cache
def get_settings() -> Settings:
    # Cache so env vars and .env are parsed once per process.
    return Settings()
