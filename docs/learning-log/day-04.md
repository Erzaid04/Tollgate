# Learning Log — Day 4 (Week 3)

## What I built
- Aligned documentation (`docs/roadmap.md`, `AGENTS.md`, `docs/architecture.md`, `README.md`, `docs/system-flow.md`, `docs/learning-log/day-03.md`) so there is one source of truth for scope and roadmap.
- Hardened `app/core/config.py`: switched `GROQ_API_KEY` and `GEMINI_API_KEY` to `SecretStr | None`, added case-insensitive `LOG_LEVEL` validation, and enforced `REQUEST_TIMEOUT_SECONDS > 0`.
- Updated `app/providers/factory.py` to unwrap secrets only at the boundary when building `GroqClient` and `GeminiClient`.
- Added shared `tests/conftest.py` with an `autouse` `get_settings` cache-clear fixture, closed `httpx.AsyncClient` cleanly in `tests/test_providers.py`, removed redundant `try/finally` cache clears in `tests/test_chat.py`, and added unit tests for secret masking and invalid config values.
- Logged **ADR-007** in `docs/decisions.md`.
- Added `X-Request-ID` middleware (`app/middleware/request_id.py`) with `ContextVar` + `RequestIDFilter` in `app/core/logging.py`, validating client IDs safely (`^[A-Za-z0-9._-]{1,64}$`).
- Added standardized OpenAI error envelope (`app/core/errors.py`) for `HTTPException`, `RequestValidationError` (`422`), and unhandled `Exception` (`500` safe generic message).
- Added `tests/test_middleware_and_errors.py`, updated `tests/test_chat.py` assertions to the new `error` envelope, and logged **ADR-008** in `docs/decisions.md`.
- Replaced `X-Provider` header with safe `provider/model` prefix parsing (`parse_model_target()` in `app/providers/factory.py`, splitting only on the first `/` so `openai/gpt-oss-20b` keeps working) and capped unknown provider names in `400` errors to 40 chars.
- Added `GET /v1/models` (`app/api/models.py`, `app/schemas/models.py`, `tests/test_models.py`), updated `tests/test_chat.py` and `tests/test_providers.py`, logged **ADR-009**, and updated `docs/beginner-guide.md`, `docs/architecture.md`, `docs/roadmap.md`, `README.md`, and `.env.example`.
- Extracted `app/services/chat_service.py` (`ChatService`) so `app/api/chat.py` is a thin HTTP handler (~33 lines), added `tests/test_chat_service.py` (testing service directly without FastAPI), and updated `docs/beginner-guide.md`, `docs/architecture.md`, and `docs/roadmap.md`.
- Added SSE streaming (`stream: true`) via `httpx` `send(stream=True)` with pre-header status/key validation and `finally: await response.aclose()` cleanup, added `tests/test_streaming.py`, logged **ADR-010**, and updated `docs/beginner-guide.md`, `docs/architecture.md`, `docs/roadmap.md`, and `README.md`. **Week 3 is 100% complete!**

## What I learned
- `SecretStr` ensures accidental `print(settings)`, logging, or tracebacks mask API keys as `**********` while still letting the provider factory call `.get_secret_value()` at the exact place the key is needed.
- Fail-fast Pydantic validation (`Literal` + `Field(gt=0)`) catches config typos at startup instead of causing subtle runtime bugs later.
- An `autouse` fixture in `tests/conftest.py` prevents cached settings from leaking across tests and keeps test functions shorter and cleaner.

## What broke and how I fixed it
- **`X-Request-ID` dropped on unhandled `500`:** Starlette's `ServerErrorMiddleware` sits outside `BaseHTTPMiddleware`, so `RequestIDMiddleware` didn't get to set the response header when a route crashed. Fixed by setting `response.headers["X-Request-ID"]` from `request.state.request_id` inside `unhandled_exception_handler`.
- **Test missing `lifespan`:** `test_validation_error_uses_openai_error_envelope` needed `with TestClient(create_app()) as client:` so `app.state.http_client` existed when FastAPI resolved `Depends(get_llm_provider)`.

## One question I still have
- _Add your own question here._

## Tomorrow's task
- **Week 4:** Add `docker-compose.yml` (gateway, PostgreSQL, Redis with health checks), SQLAlchemy 2.x + Alembic, hashed `api_keys`, and `request_logs`.
