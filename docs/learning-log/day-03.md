# Learning Log — Day 3

## What I built
- Added `LLMProvider` (`Protocol`), shared `ProviderError`, and `OpenAICompatibleProvider` base class in `app/providers/base.py`.
- Simplified `app/providers/groq.py` into a thin `GroqClient` subclass and added `app/providers/gemini.py` (`GeminiClient`) targeting Gemini's OpenAI-compatible endpoint.
- Added `build_provider()` in `app/providers/factory.py` and Gemini/default-provider settings (`DEFAULT_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_BASE_URL`, `GEMINI_MODEL`) to `app/core/config.py` and `.env.example`.
- Updated `POST /v1/chat/completions` in `app/api/chat.py` to select the provider via optional `X-Provider` header (or `DEFAULT_PROVIDER`), return `400` for unsupported providers, and log `provider=<name>`.
- Updated `tests/test_chat.py`, added `tests/test_providers.py` (24 total mocked tests passing), and documented ADR-006 in `docs/decisions.md`.

## What I learned
- Because both Groq and Gemini expose OpenAI-compatible `/chat/completions` APIs, extracting `OpenAICompatibleProvider` removes duplicated HTTP, auth, timeout, and error-mapping code.
- A Python `Protocol` (`LLMProvider`) gives clean structural typing without forcing non-OpenAI-compatible providers to inherit HTTP logic they don't need.
- Translating `ProviderError` inside the `get_llm_provider` FastAPI dependency (not just inside the route body) ensures invalid `X-Provider` headers return `400` instead of an unhandled `500`.

## What broke and how I fixed it
- **Ollama not installed locally:** Only a leftover `PATH` entry existed on this machine, so we added Gemini (free Google AI Studio key) as the second provider instead.
- **Ruff format check:** One long `assert` in `tests/test_providers.py` wrapped differently than Ruff prefers; reformatted cleanly.
- **Retired Gemini model (`404 Not Found`):** Live test returned `404` for `gemini-2.0-flash`. Queried Gemini's `/v1beta/openai/models` endpoint, confirmed active Flash models (e.g., `gemini-2.5-flash`), and updated default `GEMINI_MODEL` to `gemini-2.5-flash`.

## One question I still have
- **Why use both Groq and Gemini API keys?** For fallback when one hits `429` or goes down, speed-vs-token trade-offs (Groq: `735ms` / `117` tokens vs Gemini: `1931ms` / `12` tokens in today's test), avoiding vendor lock-in when models retire, and picking the best model per task.

## Tomorrow's task
- Week 3 polish: align docs (`docs/roadmap.md`), add `SecretStr` + `X-Request-ID` + `conftest.py`, OpenAI error envelope, safe `provider/model` prefix parsing (superseding `X-Provider`), and `GET /v1/models`. *(Gemini and Groq were both verified live with `200 OK` on Day 3.)*
