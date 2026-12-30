# Architecture Decision Records

Short records capturing why key technical choices were made.

---

## ADR-001: Use FastAPI for the gateway service

- **Context:** We need a Python web framework to proxy HTTP requests to LLM providers, validate JSON payloads, and expose clear API documentation.
- **Decision:** Use FastAPI with Uvicorn as the ASGI server.
- **Why:** First-class Pydantic v2 integration, native async support (important for waiting on slow upstream LLM HTTP calls), automatic OpenAPI/Swagger docs, and strong developer familiarity.
- **Trade-off:** Less built-in scaffolding than Django (no ORM or admin panel out of the box), so database, migrations, and auth will be wired explicitly later.

## ADR-002: Adopt an OpenAI-compatible API shape

- **Context:** Client apps should not have to learn a custom request/response format unique to this gateway.
- **Decision:** Future chat endpoints will follow the OpenAI chat completions contract (starting with `POST /v1/chat/completions`).
- **Why:** It is the de facto industry standard, so existing SDKs, curl examples, and frontend tools can point at this gateway by changing only the base URL and API key.
- **Trade-off:** Provider-specific features (e.g., unique Gemini or Ollama options) must be mapped or passed through cleanly without breaking the standard schema.

## ADR-003: Use an app factory and layered folder structure

- **Context:** The gateway will grow from a single `/health` endpoint into a multi-module service with config, logging, auth, routing, caching, and tests.
- **Decision:** Build the FastAPI instance inside `create_app()` in `app/main.py` and organize code into `app/api/`, `app/core/`, and `app/schemas/` (with future layers like `services/` and `providers/` added only when needed).
- **Why:** Keeps responsibilities separated, avoids hidden import-time side effects, and lets tests spin up fresh app instances with overridden settings or dependencies.
- **Trade-off:** Slightly more files and boilerplate on Day 1 compared to putting everything in a single `main.py`.

## ADR-004: Start with free-tier LLM providers first

- **Context:** This is a learning and resume project built with free tools only, and real LLM calls will begin in Day 2.
- **Decision:** Target Groq, Gemini (free tiers), and local Ollama before considering paid providers.
- **Why:** Zero upfront cost while still letting us practice multi-provider adapters, rate limits, latency differences, and fallback routing.
- **Trade-off:** Free tiers have stricter rate limits and occasional availability quirks, and local Ollama performance depends on the developer's hardware.

## ADR-005: Use shared `httpx.AsyncClient` via FastAPI `lifespan` for Groq calls

- **Context:** Day 2 adds `POST /v1/chat/completions` forwarding to Groq's OpenAI-compatible HTTP endpoint (`https://api.groq.com/openai/v1/chat/completions`).
- **Decision:** Use a thin async `GroqClient` backed by a single `httpx.AsyncClient` created and closed inside FastAPI's `lifespan` context manager (`app.state.http_client`), instead of adding the official OpenAI/Groq SDK or creating a new HTTP client per request.
- **Why:** Reuses TCP/TLS connections (connection pooling), keeps runtime dependencies minimal, gives explicit timeout and error-code mapping (`503`, `429`, `502`, `504`), and stays trivial to test via `httpx.MockTransport` without mocking SDK internals.
- **Trade-off:** We maintain our own small Pydantic request/response schemas and HTTP error handling instead of getting SDK helper methods automatically.

## ADR-006: Introduce `LLMProvider` Protocol and shared `OpenAICompatibleProvider` base

- **Context:** Day 3 adds Gemini alongside Groq. Both Groq and Google Gemini expose OpenAI-compatible `/chat/completions` endpoints using Bearer API-key authentication.
- **Decision:** Define a minimal `LLMProvider` `Protocol` in `app/providers/base.py`, extract shared HTTP/auth/error-mapping logic into `OpenAICompatibleProvider`, implement thin `GroqClient` and `GeminiClient` subclasses, and resolve them via `build_provider()` using the optional `X-Provider` header or `DEFAULT_PROVIDER` env setting.
- **Why:** Eliminates duplicated HTTP and error-handling code, keeps routes decoupled from concrete providers, makes adding future adapters (like Ollama) a few lines, and gives callers explicit provider selection before full Week 7 routing/fallback.
- **Trade-off:** Explicit `X-Provider` selection requires callers to know provider names today; automatic routing and fallback remain planned for Week 7. Non-OpenAI-compatible providers (if added later) will implement `LLMProvider` directly without inheriting `OpenAICompatibleProvider`.

## ADR-007: Harden configuration with `SecretStr` and fail-fast validation

- **Context:** During the Week 3 repository audit, upstream API keys were stored as plain `str | None` in `Settings`, `LOG_LEVEL` silently fell back to `INFO` on typos, and `REQUEST_TIMEOUT_SECONDS` allowed zero or negative values.
- **Decision:** Type `GROQ_API_KEY` and `GEMINI_API_KEY` as `SecretStr | None` (unwrapping only at the provider factory boundary), validate `LOG_LEVEL` against standard Python levels (case-insensitive), enforce `REQUEST_TIMEOUT_SECONDS > 0`, and share an `autouse` settings cache-clear fixture in `tests/conftest.py`.
- **Why:** Prevents accidental secret leakage via `str(settings)` / `repr(settings)` / tracebacks, catches misconfiguration immediately at startup, and removes repeated cache-cleanup boilerplate across test files.
- **Trade-off:** Callers reading secret fields from `Settings` must explicitly call `.get_secret_value()`, and typos in `LOG_LEVEL` now crash startup instead of quietly defaulting.

## ADR-008: Add `X-Request-ID` middleware and OpenAI-style error envelope

- **Context:** Logs had no correlation ID to trace a request end-to-end, and FastAPI's default `{"detail": "..."}` error bodies did not match OpenAI's `{"error": {"message", "type", "code"}}` format.
- **Decision:** Add `RequestIDMiddleware` (`app/middleware/request_id.py`) backed by a `ContextVar` and a logging filter (`req=%(request_id)s`), accepting client-provided IDs only when matching `^[A-Za-z0-9._-]{1,64}$`. Register centralized exception handlers (`app/core/errors.py`) for `HTTPException`, `RequestValidationError`, and unhandled `Exception`.
- **Why:** Enables tracing every request across logs and responses without passing `request_id` through every function signature, protects against log/header injection, prevents leaking tracebacks on `500` errors, and makes error shapes consistent with OpenAI-compatible SDKs.
- **Trade-off:** `BaseHTTPMiddleware` adds slight per-request overhead compared to a raw ASGI middleware, which is negligible at this gateway's scale and far easier to read and maintain.

## ADR-009: Select providers via `provider/model` prefix and add `GET /v1/models` *(supersedes `X-Provider` in ADR-006)*

- **Context:** Standard OpenAI SDKs do not send custom headers like `X-Provider` — they choose models via the JSON `model` field. Meanwhile, Groq model IDs already contain slashes (e.g., `openai/gpt-oss-20b`), so naive `split("/")` parsing breaks them.
- **Decision:** Remove `X-Provider` and select providers via `parse_model_target(model, default_provider)` in `app/providers/factory.py`. Split on the **first** `/` only and treat the prefix as a provider *only* if it is in `SUPPORTED_PROVIDERS` (`groq`, `gemini`), stripping that prefix before calling upstream; otherwise fall back to `DEFAULT_PROVIDER` with the full model string intact. Expose `GET /v1/models` returning OpenAI's list format using those exact `provider/model` IDs.
- **Why:** Works cleanly with standard OpenAI clients, eliminates two competing provider-selection mechanisms, handles slashed model names safely, and makes `GET /v1/models` output directly usable in `POST /v1/chat/completions`.
- **Trade-off:** Removes the `X-Provider` header (callers must pass `model: "gemini/gemini-2.5-flash"` instead). Invalid/unknown model names without a known prefix pass through to `DEFAULT_PROVIDER`, which fails upstream instead of failing locally.

## ADR-010: Forward SSE streaming with pre-header validation via `httpx` `send(stream=True)`

- **Context:** Week 3 requires Server-Sent Events (`stream: true`) on `POST /v1/chat/completions` so clients receive tokens incrementally without waiting for full generation.
- **Decision:** Open upstream streams using `http_client.build_request(...)` + `send(..., stream=True)`, verify API key and upstream HTTP status *before* returning FastAPI's `StreamingResponse` (`text/event-stream`, `Cache-Control: no-cache`, `X-Accel-Buffering: no`), and close the upstream response in `finally` inside the byte generator.
- **Why:** Ensures errors before streaming begins (`503`, `429`, `502`, `504`) still return a clean JSON OpenAI error envelope instead of a broken `200 text/event-stream`, prevents connection leaks on early client disconnects, and avoids unsafe mid-stream retries that could duplicate tokens or billing.
- **Trade-off:** Because chunks are forwarded as raw bytes for low latency, streaming responses do not yet parse final `usage` token counts (cost/usage tracking for streams will be handled explicitly when Week 5 adds token/cost tracking).

## ADR-011: Docker Compose with pinned images, localhost-only ports, named volume, and healthcheck-based startup

- **Context:** Week 4 adds PostgreSQL (for API-key auth and request logging) and Redis (for rate limiting and semantic cache). Running each service by hand with separate `docker run` commands is error-prone; the gateway must not start before its dependencies are ready.
- **Decision:** Add `docker-compose.yml` with three services (`gateway`, `postgres:16-alpine`, `redis:7-alpine`), healthchecks on both data stores, `depends_on: condition: service_healthy` on the gateway, and a named volume (`postgres_data`) for Postgres.
- **Why pinned tags (`postgres:16-alpine`, `redis:7-alpine`):** Floating `:latest` tags can silently pull a breaking major version. Pinning to a minor-version stream gives automatic patch updates while preventing surprise upgrades.
- **Why localhost-only ports (`127.0.0.1:5432`, `127.0.0.1:6379`):** Publishing on `0.0.0.0` would expose the database and cache to every interface on the developer's machine, including LAN and VPN. Restricting to `127.0.0.1` limits access to the local machine, reducing accidental exposure without breaking any local workflow.
- **Why a named volume:** A bind-mount would require the host path to exist and would scatter data files around the developer's filesystem. A named Docker volume is managed entirely by Docker, survives `docker compose down`, and is deleted explicitly with `docker compose down -v`.
- **Why `depends_on: condition: service_healthy`:** `depends_on` without a condition only waits for the container process to start, not for the service inside it to be ready. Postgres needs several seconds to initialise its data directory on first boot; starting the gateway before `pg_isready` passes would cause connection errors that are hard to debug.
- **Trade-off:** Healthcheck polling adds a few seconds to cold-start time. The `start_period` on Postgres (10s) prevents false negatives during first-boot initialisation.

## Open questions

- **Streaming token usage (needed for Week 5):** Check whether Groq and Gemini return token usage (`usage` field) in the final SSE chunk (`data: [DONE]` or the last `data:` chunk before it). The current streaming code forwards raw bytes and does not parse chunks, so cost tracking for streamed responses will require deciding: (a) parse the final chunk in the byte generator, (b) buffer and count tokens client-side, or (c) make a separate non-streaming call for cost estimation. Resolve this before implementing Week 5 cost tracking.

## ADR-012: SQLAlchemy async, Alembic migrations, no prompt storage, SHA-256 for API keys

- **Context:** Week 4 adds a PostgreSQL-backed persistence layer for hashed API keys and request metadata. Several design questions arise: how to integrate async SQLAlchemy with FastAPI, whether to store prompt text, and which hashing algorithm to use for API keys.
- **Decision (async SQLAlchemy):** Use `AsyncSession` with a lazily-created `AsyncEngine` stored in a module-level singleton (`app/db/engine.py`). The engine is only built on first use so importing the app module does not require `DATABASE_URL` to be set — this keeps all 52+ existing tests working without a database.
- **Decision (Alembic):** Manage all schema changes through numbered Alembic migration scripts (`migrations/versions/`). `env.py` reads `DATABASE_URL` from `Settings` so credentials never appear in `alembic.ini` or version control. Every migration has a working `downgrade()`.
- **Decision (no prompt/response storage):** `request_logs` records metadata only (latency, tokens, cost, status). Prompt and response text are intentionally excluded. Reasons: (1) prompts may contain PII that the gateway should not retain; (2) a single high-volume conversation can be kilobytes — storing every message would make the table grow extremely fast; (3) prompt logging can be added as an opt-in feature later with explicit consent controls.
- **Decision (SHA-256 for API keys):** Gateway API keys are generated with `secrets.token_urlsafe(32)` — 256 bits of cryptographic randomness. At that entropy level, finding the plaintext from its SHA-256 hash is computationally infeasible (2²⁵⁶ preimage search space). SHA-256 is therefore safe here. It would NOT be safe for user-chosen passwords: passwords have low entropy and SHA-256 is fast, so an attacker with the hash file can try billions of guesses per second. Passwords need a slow, salted algorithm such as bcrypt or Argon2.
- **Why:** Keeps the architecture simple (no extra hashing library), gives fast constant-time key lookup by hash, and correctly separates the concerns of key identification (`key_prefix`) from key verification (`key_hash`).
- **Trade-off:** If a key is compromised, the user must revoke it and generate a new one — there is no way to recover or rotate the plaintext after initial display. This is the correct behaviour for API keys and is documented in the key-creation flow.

## ADR-013: Bearer auth as a FastAPI dependency, generic 401 message, last_used_at throttling, CLI over admin HTTP

- **Context:** Week 4 adds API-key authentication. Several design questions need explicit decisions: how to integrate auth with FastAPI, what error messages to return, how to avoid a DB write on every request, and how operators create and revoke keys.

- **Decision (FastAPI dependency):** Implement auth as `get_authenticated_key` in `app/api/deps.py` using `Depends()`. Routes that require auth declare it as a parameter; `/health` does not. This keeps route handlers free of auth logic and makes the protection visible at the function signature.
- **Why:** FastAPI's dependency system is the idiomatic way to share cross-cutting concerns. Using `Depends` means: (a) auth runs before the route body, (b) a single test fixture (`dependency_overrides`) bypasses auth cleanly for non-auth tests, (c) adding auth to a new route is one line.
- **Trade-off:** FastAPI resolves `Depends` at request time, so the dependency function must be declared with the exact function object — patching it in tests requires patching `create_app` to inject `dependency_overrides`, not patching the function name in its module.

- **Decision (generic 401 message):** Every 401 failure — missing header, wrong scheme, unknown key, inactive key, revoked key — returns the identical message: `"Invalid or missing API key."` The real reason is logged internally at INFO/WARNING level without logging the key or its hash.
- **Why:** Returning different messages for different failure cases lets an attacker enumerate which keys exist ("key not found" vs "key revoked"). A generic message leaks nothing. Logging the reason internally still gives operators full visibility.
- **Trade-off:** Slightly harder to debug for legitimate users who get a 401 (they can't tell if their key is wrong vs revoked). Acceptable: operators have CLI `list-keys` and `revoke-key` to inspect state.

- **Decision (last_used_at throttling):** `last_used_at` is updated only when the previous value is `None` or more than 1 minute old.
- **Why:** High-traffic keys could generate one Postgres write per request — hundreds per second. `last_used_at` is a monitoring field, not a billing field; minute-level granularity is sufficient. Throttling reduces DB load with no meaningful loss of information.
- **Trade-off:** `last_used_at` can be up to 1 minute stale. Acceptable for its purpose (last-seen-active reporting).

- **Decision (CLI over admin HTTP endpoints):** Key creation, listing, and revocation are exposed as a CLI (`python -m app.cli`) using only stdlib `argparse`, not as HTTP admin endpoints.
- **Why:** Admin HTTP endpoints require their own auth layer, rate limiting, and audit trail — scope that belongs in a later milestone. The CLI runs locally with direct DB access and no network exposure. It stays in scope for Week 4 while keeping the HTTP surface minimal.
- **Trade-off:** No remote key management without DB access. Acceptable until an admin API is explicitly scoped.

- **Decision (Docker DATABASE_URL override):** `docker-compose.yml` sets `DATABASE_URL` and `REDIS_URL` in the gateway's `environment` block to use Docker service names (`postgres:5432`, `redis:6379`), overriding the `localhost:5433` values in `.env`.
- **Why:** `localhost` inside a Docker container means the container itself, not the host machine. The gateway container must reach Postgres by its Docker service name. The `.env` values remain correct for the CLI running on the host (connecting via the mapped `5433` port).
- **Trade-off:** Two URLs for the same logical DB — one for the container, one for the host. Documented clearly in `.env.example` and `docker-compose.yml` comments.

## ADR-014: Request logging — what is logged, session independence, failure isolation, streaming

- **Context:** Week 4 adds a `request_logs` row for every authenticated `POST /v1/chat/completions`. Several design questions arise: where to place the log write, what fields to record, how to ensure a log failure never breaks the response, and when to write the row for streaming responses.

- **Decision (what is logged):** Each row records `request_id`, `api_key_id`, `provider`, `model`, `endpoint`, `status_code`, `latency_ms`, `stream`, `error_type`, token counts (`prompt_tokens`, `completion_tokens`, `total_tokens`), `cache_hit` (always false until Week 7), and `cost_usd` (always NULL until Week 5). Prompt text, response text, request headers, API keys, and key hashes are explicitly excluded.
- **Why no prompt text:** (1) Prompts may contain PII or confidential data the gateway has no right to retain. (2) At high volume, storing every message would cause the table to grow extremely fast. (3) Logging can be added as an opt-in feature later with explicit consent controls. See ADR-012 for the original decision.

- **Decision (session independence):** `_write_log` opens its own `AsyncSession` via `get_session_factory()` rather than using the request's auth session from `Depends(get_session)`.
- **Why:** The auth session may be mid-transaction or could be rolled back after the route returns. Using the same session would mean the log row disappears if the session is rolled back for any reason. An independent session commits atomically and independently of request lifecycle.

- **Decision (failure isolation):** `_write_log` wraps the entire write in `try/except Exception` and logs a `WARNING` on failure. It never re-raises.
- **Why:** A monitoring write must not change the observable result of a business operation. If the database is temporarily unavailable, the user's LLM response must still be delivered. The tradeoff is that some rows may be missing during DB downtime — acceptable for observability data.

- **Decision (error-path log timing):** For non-streaming ProviderErrors, the log is written synchronously (with `await`) before `raise HTTPException`. For streaming ProviderErrors (pre-flight failures), the same approach is used. For successful non-streaming responses, the log is written via `BackgroundTasks` after the response is returned (doesn't add to response latency).
- **Why synchronous on error:** `BackgroundTasks` only runs after the response is sent. For error paths in tests (and in production), the background task would run after the test client has already returned, making the row invisible to assertions. Writing synchronously on the error path guarantees the row exists before the caller sees the error. The `_write_log` try/except ensures it cannot mask the original `ProviderError`.

- **Decision (streaming log timing):** The log row is written inside a `finally` block at the end of the `_streaming_with_log` async generator — after the last byte is yielded or when the generator closes (including on client disconnect).
- **Why at stream end:** The latency should represent the full stream duration, not just the first byte. Token counts are unavailable until the stream completes (providers do not send usage in mid-stream chunks). Writing at stream end gives the most complete and accurate row. The `finally` guarantees the write fires even if the client disconnects mid-stream.
- **Trade-off:** If the server process crashes mid-stream, the row is lost. This is acceptable for observability data; billing-critical cost tracking (Week 5) will add more robust handling.
