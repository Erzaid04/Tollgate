# Beginner's Guide — How `llm-gateway` Works Right Now

If the codebase started feeling overwhelming, **that's totally normal**. This guide ignores future plans (Postgres, Redis, cache, routing) and walks through **only the real code running on your PC today**, in plain English.

---

## 1. The Big Picture (3 Sentences)

Think of `llm-gateway` as a **smart receptionist** standing between your app (the client) and AI providers (Groq, Gemini).
Instead of your app talking directly to Groq or Gemini with different keys and formats, it sends one standard request to `llm-gateway`.
`llm-gateway` tags the request with a tracking number, checks that it looks valid, forwards it to Groq or Gemini using your secret key from `.env`, cleans up any errors, and hands the reply back.

---

## 2. File-by-File Map (What It Does & Why It Exists)

### App Code (`app/`)

| File | What it does | Why it exists (what breaks without it) |
| :--- | :--- | :--- |
| `app/main.py` | Creates the FastAPI app (`create_app()`), opens **one** shared HTTP client (`lifespan`), plugs in middleware, error handlers, and routes. | The "wiring board" that connects every piece together. Without it, nothing starts. |
| `app/core/config.py` | Reads `.env` and environment variables into a typed `Settings` object, validates them (`LOG_LEVEL`, `timeout > 0`), hides API keys with `SecretStr`, and caches it (`@lru_cache`). | One safe place for config. Without it, `os.getenv()` gets scattered everywhere, typos go unnoticed, and secrets can leak in logs. |
| `app/core/logging.py` | Sets up how logs look: `time \| level \| module \| req=<id> \| message`. | Makes every log line readable and traceable to one exact request. |
| `app/core/errors.py` | Converts every error (`400`, `422`, `429`, `502`, `503`, `504`, `500`) into OpenAI's standard JSON shape: `{"error": {"message", "type", "code"}}`. | Clients get one predictable error format, and `500` crashes never leak Python tracebacks or secrets. |
| `app/middleware/request_id.py` | Runs on **every** request first: creates a tracking ID (or keeps a safe client `X-Request-ID`), saves it in `ContextVar` + `request.state`, and echoes it in the response header. | Lets you grep one ID in logs to follow a single request from start to finish. |
| `app/schemas/health.py` | Defines the exact JSON shape returned by `GET /health` (`HealthResponse`). | Guarantees `/health` always returns the right fields and documents it in `/docs`. |
| `app/schemas/chat.py` | Defines the exact JSON shape for chat requests (`ChatCompletionRequest`, including `stream: bool = False`) and responses (`ChatCompletionResponse`). | Automatically rejects bad inputs (like empty `messages: []`) with `422` before wasting time calling Groq/Gemini. |
| `app/schemas/models.py` | Defines the JSON shape returned by `GET /v1/models` (`ModelInfo`, `ModelListResponse`). | Guarantees `/v1/models` matches OpenAI's standard `{"object": "list", "data": [...]}` format. |
| `app/api/health.py` | Handles `GET /health` and returns status, name, version, and environment from `Settings`. | Lets you and Docker check if the server is alive. |
| `app/api/models.py` | Handles `GET /v1/models` and lists `groq/<model>` and `gemini/<model>` from `Settings`. | Lets clients discover the exact `provider/model` names the gateway accepts. |
| `app/api/chat.py` | Thin HTTP handler for `POST /v1/chat/completions`: hands requests to `ChatService`, returns JSON or `StreamingResponse` (`text/event-stream` when `stream: true`), and turns `ProviderError` into an HTTP error. | Keeps web/HTTP details separate from business logic. |
| `app/services/chat_service.py` | Orchestrates chat calls (`ChatService`): parses `provider/model`, picks the provider, strips the prefix, handles both JSON and SSE streaming, times requests, and logs metadata safely. | Ready for Weeks 4–7 (auth, rate limits, guardrails, cache, routing) without turning `app/api/chat.py` into one giant function. |
| `app/providers/base.py` | Defines: (1) `ProviderError`, (2) `LLMProvider` (the common "contract"), and (3) `OpenAICompatibleProvider` (shared payload/auth/status helpers for both JSON and SSE streaming). | Avoids copy-pasting the same HTTP code for every provider and keeps error checks *before* streaming starts. |
| `app/providers/groq.py` | `GroqClient` — 4 lines inheriting from `OpenAICompatibleProvider` with `name = "groq"` and `api_key_env_name = "GROQ_API_KEY"`. | Labels Groq clearly in logs and error messages. |
| `app/providers/gemini.py` | `GeminiClient` — 4 lines inheriting from `OpenAICompatibleProvider` with `name = "gemini"` and `api_key_env_name = "GEMINI_API_KEY"`. | Same for Gemini. |
| `app/providers/factory.py` | Contains `parse_model_target()` (splits only on the **first** `/` so `openai/gpt-oss-20b` still works!) and `build_provider()` (unwraps `SecretStr` and returns the right client or `400`). | Keeps `app/api/chat.py` clean — it doesn't need `if/else` provider wiring inside the route. |

### Tests (`tests/`)

| File | What it tests |
| :--- | :--- |
| `tests/conftest.py` | Clears cached `Settings` before and after **every** test automatically so tests never affect each other. |
| `tests/test_health.py` | Checks `/health` returns `200`, the right JSON keys, and reads values from `Settings`. |
| `tests/test_chat.py` | Checks `/v1/chat/completions` with fake/mocked replies (happy path, `gemini/` prefix stripping, `groq/openai/...` first-slash rule, bare model fallback, `groq/` empty-model `400`, bad input `422`, missing key `503`, timeout `504`, rate limit `429`, upstream `500` no key leak). |
| `tests/test_chat_service.py` | Tests `ChatService` directly without FastAPI/`TestClient` (prefix stripping, missing-key `ProviderError`). |
| `tests/test_models.py` | Checks `GET /v1/models` returns OpenAI's list format with `groq/...` and `gemini/...` IDs. |
| `tests/test_streaming.py` | Checks SSE streaming (`stream: true`), `text/event-stream` headers, pre-stream JSON errors (`503`/`429`/`502`/`504`), and stream `aclose()` cleanup. |
| `tests/test_providers.py` | Checks `parse_model_target()`, `build_provider()`, capped error message length, `SecretStr` masking, `LOG_LEVEL` validation, and `timeout > 0`. |
| `tests/test_middleware_and_errors.py` | Checks `X-Request-ID` generation/validation, `422` OpenAI error format, and safe `500` response (still includes `X-Request-ID`!). |

### Project Files (root folder)

| File | What it does |
| :--- | :--- |
| `.env` *(private, ignored by Git)* | Holds your **real** `GROQ_API_KEY` and `GEMINI_API_KEY`. Never shared or committed. |
| `.env.example` | Safe template showing which env variables exist (with blank secrets). |
| `requirements.txt` | Exact Python packages needed to **run** the server (`fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `httpx`). |
| `requirements-dev.txt` | Adds developer tools (`pytest`, `ruff`) on top of `requirements.txt`. |
| `pyproject.toml` | Rules for Ruff (code style) and Pytest (where tests live). |
| `Dockerfile` & `.dockerignore` | Recipe to pack `app/` into a small, non-root (`appuser`) container without `.env`, tests, or `.venv`. |
| `.github/workflows/ci.yml` | Automatically runs Ruff lint, format check, and Pytest on GitHub when you push. |

---

## 3. Who Connects to Whom (Import Map)

```mermaid
flowchart LR
    Main["app/main.py"] --> Config["app/core/config.py"]
    Main --> Logging["app/core/logging.py"]
    Main --> Errors["app/core/errors.py"]
    Main --> ReqID["app/middleware/request_id.py"]
    Main --> HealthAPI["app/api/health.py"]
    Main --> ModelsAPI["app/api/models.py"]
    Main --> ChatAPI["app/api/chat.py"]

    Logging --> ReqID
    Errors --> ReqID

    HealthAPI --> Config
    HealthAPI --> HealthSchema["app/schemas/health.py"]

    ModelsAPI --> Config
    ModelsAPI --> ModelsSchema["app/schemas/models.py"]

    ChatAPI --> Config
    ChatAPI --> ChatSchema["app/schemas/chat.py"]
    ChatAPI --> ChatService["app/services/chat_service.py"]
    ChatAPI --> Base["app/providers/base.py"]

    ChatService --> Config
    ChatService --> ChatSchema
    ChatService --> Factory["app/providers/factory.py"]
    ChatService --> Base

    Factory --> Groq["app/providers/groq.py"]
    Factory --> Gemini["app/providers/gemini.py"]
    Factory --> Base
    Factory --> Config

    Groq --> Base
    Gemini --> Base
    Base --> ChatSchema
```

Notice the clean **one-way flow**: routes (`api/`) talk to `providers/` and `schemas/`. Providers **never** import routes or FastAPI!

---

## 4. Step-by-Step Trace #1: When You Start the Server

When you run `uvicorn app.main:app --reload`:

1. Uvicorn loads `app/main.py`, which runs `app = create_app()`.
2. `create_app()` calls `get_settings()` (`app/core/config.py`) → reads `.env`, checks `LOG_LEVEL` and `timeout > 0`, wraps API keys in `SecretStr`, and caches the result.
3. `create_app()` calls `configure_logging()` (`app/core/logging.py`) → sets log format with `req=%(request_id)s`.
4. `create_app()` plugs in:
   - `RequestIDMiddleware` (`app/middleware/request_id.py`)
   - `register_exception_handlers()` (`app/core/errors.py`)
   - `health_router` (`GET /health`)
   - `models_router` (`GET /v1/models`)
   - `chat_router` (`POST /v1/chat/completions`)
5. Logs: `Starting llm-gateway v0.1.0 in development mode`.
6. FastAPI runs `lifespan()` → opens **one** shared `httpx.AsyncClient` and stores it at `app.state.http_client`. (When you press `Ctrl+C`, it closes cleanly.)

---

## 5. Step-by-Step Trace #2: A Real Chat Request (`POST /v1/chat/completions`)

Follow one request like a parcel moving down a conveyor belt:

```mermaid
flowchart TD
    A["1. Client sends POST /v1/chat/completions + JSON (optional model: 'provider/model')"] --> B["2. RequestIDMiddleware (app/middleware/request_id.py)"]
    B -->|"Assigns X-Request-ID"| C["3. FastAPI validates JSON (app/schemas/chat.py)"]
    C -->|"Invalid -> 422"| ERR["errors.py returns OpenAI error JSON"]
    C -->|"Valid"| CS["4. ChatService (app/services/chat_service.py)"]
    CS --> D["5. parse_model_target() (app/providers/factory.py)"]
    D -->|"'groq/' empty -> 400"| ERR
    D -->|"Splits first / only"| E["6. build_provider() (app/providers/factory.py)"]
    E -->|"Unknown name -> 400"| ERR
    E -->|"Unwraps SecretStr key"| F["7. GroqClient or GeminiClient (app/providers/base.py)"]
    F -->|"Key missing -> 503"| ERR
    F -->|"POST via shared AsyncClient"| G["8. Groq / Gemini API"]
    G -->|"Timeout -> 504 / 429 -> 429 / 5xx -> 502"| ERR
    G -->|"200 JSON"| H["9. Validates ChatCompletionResponse"]
    H --> I["10. ChatService logs provider, model, latency_ms, tokens"]
    I --> J["11. RequestIDMiddleware adds X-Request-ID header"]
    J --> K["12. Client receives 200 OK JSON"]
```

**In plain words:**
1. Your client sends JSON like `{"messages": [{"role": "user", "content": "Hi"}]}`.
2. **`request_id.py`** stamps it with a tracking ID (say `abc123...`).
3. **`schemas/chat.py`** checks the JSON has at least 1 message, valid role (`system`/`user`/`assistant`), and valid `temperature`.
4. **`providers/factory.py` (`parse_model_target`)** checks `payload.model`:
   - `"gemini/gemini-2.5-flash"` → provider = `gemini`, model sent to Gemini = `"gemini-2.5-flash"` (prefix stripped!).
   - `"groq/openai/gpt-oss-20b"` → provider = `groq`, model sent to Groq = `"openai/gpt-oss-20b"` (**only first slash** stripped!).
   - `"openai/gpt-oss-20b"` → `"openai"` is not a gateway provider, so it uses `DEFAULT_PROVIDER` (`groq`) and keeps `"openai/gpt-oss-20b"` intact.
   - Omitted / blank → uses `DEFAULT_PROVIDER` and its default model.
5. **`providers/factory.py` (`build_provider`)** picks `GeminiClient` or `GroqClient` and pulls the real key string out of `SecretStr`.
6. **`providers/base.py`** makes sure the key isn't blank, builds the JSON payload, adds `Authorization: Bearer <key>`, and calls the AI provider using the shared `httpx.AsyncClient`.
7. **Groq/Gemini** replies with `200 OK`.
8. **`schemas/chat.py`** double-checks the reply matches `ChatCompletionResponse`.
9. **`api/chat.py`** logs metadata (`provider`, `model`, `latency_ms`, `total_tokens`) — **never** your API key or message text!
10. **`request_id.py`** adds `X-Request-ID: abc123...` to the HTTP response headers.
11. Your client gets the clean JSON reply back!

---

## 6. Step-by-Step Trace #3: When Something Goes Wrong

| Problem | What catches it | What client sees |
| :--- | :--- | :--- |
| Client sends `{"messages": []}` | `RequestValidationError` in `app/core/errors.py` | `422` + `{"error": {"message": "body.messages: ...", "type": "invalid_request_error", "code": "validation_error"}}` |
| Client sends `"model": "groq/"` | `parse_model_target()` → `ProviderError(400)` → `HTTPException` handler | `400` + `{"error": {"message": "Model name cannot be empty after provider prefix 'groq/'.", "type": "invalid_request_error", "code": "invalid_request_error"}}` |
| `GROQ_API_KEY` is blank in `.env` | `OpenAICompatibleProvider` → `ProviderError(503)` | `503` + `{"error": {"message": "GROQ_API_KEY is not configured.", "type": "service_unavailable", "code": "service_unavailable"}}` |
| Groq/Gemini is too slow | `httpx.TimeoutException` → `ProviderError(504)` | `504` + `{"error": {"message": "Upstream LLM provider timed out.", "type": "timeout_error", "code": "timeout_error"}}` |
| Bug crashes inside a route | `unhandled_exception_handler` in `app/core/errors.py` | `500` + `{"error": {"message": "Internal server error.", "type": "server_error", "code": "internal_error"}}` **+ `X-Request-ID` header still attached!** (full traceback goes only to your server logs) |

---

## 7. Quick Glossary (7 Words That Sound Scary, Explained Simply)

- **`lifespan`:** Startup & shutdown hooks in FastAPI. We use it to open **one** `httpx.AsyncClient` when the server starts and close it when it stops.
- **Connection pooling (`AsyncClient`):** Reusing the same open network connection to Groq/Gemini instead of dialing a new phone call for every single request.
- **`Depends(...)`:** FastAPI's way of saying *"before running this route, run this helper and pass me the result."* Makes swapping real providers for fake ones in tests effortless.
- **`Protocol` (`LLMProvider`):** A Python "checklist" saying *"any provider must have a `name` and an `async def chat_completions(...)` method."*
- **`SecretStr`:** A Pydantic wrapper that hides a password/key as `**********` if printed or logged, until code explicitly asks for `.get_secret_value()`.
- **`ContextVar`:** Like a sticky note attached to the current request only (safe even when 100 requests run at the same time asynchronously).
- **`MockTransport`:** A fake internet for `httpx` inside Pytest — lets us run our *real* `GroqClient`/`GeminiClient` code without calling real Groq/Gemini or spending quota.
- **SSE (Server-Sent Events):** Sending an AI reply piece-by-piece (`data: {...}\n\n`, ending with `data: [DONE]\n\n`) over one open HTTP connection so users see words appear right away instead of waiting for the full answer.

---

## 8. Best 5-File Reading Order (10 Minutes)

If you want the whole project to click in one sitting, open these 5 files in order:
1. [config.py](file:///d:/llm-gateway/app/core/config.py) — what settings exist
2. [main.py](file:///d:/llm-gateway/app/main.py) — how the app is assembled
3. [request_id.py](file:///d:/llm-gateway/app/middleware/request_id.py) — what wraps every request
4. [chat.py](file:///d:/llm-gateway/app/api/chat.py) — what happens on a chat call
5. [base.py](file:///d:/llm-gateway/app/providers/base.py) — how Groq/Gemini are actually called

*(Related docs: [architecture.md](architecture.md) · [roadmap.md](roadmap.md) · [system-flow.md](system-flow.md) · [decisions.md](decisions.md))*
