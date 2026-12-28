from app.providers.base import OpenAICompatibleProvider


class GroqClient(OpenAICompatibleProvider):
    name = "groq"
    api_key_env_name = "GROQ_API_KEY"
