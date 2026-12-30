from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "llm-gateway"
    ENVIRONMENT: str = "development"
    LOG_LEVEL: LogLevel = "INFO"
    APP_VERSION: str = "0.1.0"

    # Fallback provider when "model" omits a known provider/ prefix.
    DEFAULT_PROVIDER: str = "groq"

    # Upstream Groq config (keep real keys only in local .env / secrets manager).
    GROQ_API_KEY: SecretStr | None = None
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    GROQ_MODEL: str = "openai/gpt-oss-20b"

    # Upstream Gemini OpenAI-compatible config (free key at https://aistudio.google.com).
    GEMINI_API_KEY: SecretStr | None = None
    GEMINI_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    GEMINI_MODEL: str = "gemini-2.5-flash"

    REQUEST_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0)

    # Async SQLAlchemy connection URL.
    # Set in .env for local dev; left None so tests run without a real database.
    # Format: postgresql+asyncpg://user:password@host:port/dbname
    DATABASE_URL: str | None = None

    @field_validator("LOG_LEVEL", mode="before")
    @classmethod
    def normalize_log_level(cls, value: object) -> object:
        # Allow lowercase env values like "debug" before Literal validation runs.
        return value.strip().upper() if isinstance(value, str) else value


@lru_cache
def get_settings() -> Settings:
    # Cache so env vars and .env are parsed once per process.
    return Settings()
