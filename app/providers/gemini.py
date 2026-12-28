from app.providers.base import OpenAICompatibleProvider


class GeminiClient(OpenAICompatibleProvider):
    name = "gemini"
    api_key_env_name = "GEMINI_API_KEY"
