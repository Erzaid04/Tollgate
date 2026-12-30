# Architecture

This document is the **single source of truth** for component status in `llm-gateway`. See [roadmap.md](roadmap.md) for the 8-week schedule and [system-flow.md](system-flow.md) for detailed runtime/database flows and interview Q&A.

```text
+--------+      +---------------------------------------------------+      +----------------+
| Client | ---> |                 llm-gateway (FastAPI)             | ---> | LLM Providers  |
|  App   |      |  [GET /health]                                    |      | Groq / Gemini  |
+--------+      |  [auth] -> [rate limit] -> [guardrails]           |      | / Ollama (opt) |
                |            -> [semantic cache] -> [model router]  |      +----------------+
                +-----------------------+---------------------------+
                                        |
                              +---------+---------+
                              |                   |
                              v                   v
                        +------------+      +-----------+
                        | PostgreSQL |      |   Redis   |
                        | (keys/logs/|      | (limits / |
                        |   usage)   |      |   cache)  |
                        +------------+      +-----------+
```

## Components

- **Health endpoint (`GET /health`) — implemented (Day 1):** Returns service status, name, version, and environment from typed settings.
- **Chat completions proxy (`POST /v1/chat/completions`) — implemented (Day 2–4):** Validates OpenAI-compatible payloads, parses `provider/model` prefixes safely (falling back to `DEFAULT_PROVIDER`), strips the prefix, supports both JSON and SSE streaming (`stream: true`), and forwards to Groq or Gemini using a shared async `httpx` client.
- **Models endpoint (`GET /v1/models`) — implemented (Week 3):** Lists configured models in OpenAI's `{"object": "list", "data": [...]}` format using `provider/model` IDs.
- **Provider interface & factory (`app/providers/`) — implemented (Day 3–4):** Common `LLMProvider` `Protocol`, shared `OpenAICompatibleProvider` base, thin `GroqClient` and `GeminiClient` adapters, `parse_model_target()`, and `build_provider()` lookup.
- **Groq & Gemini adapters — implemented (Day 2–3):** Live-verified OpenAI-compatible upstream inference adapters (`openai/gpt-oss-20b` on Groq, `gemini-2.5-flash` on Gemini).
- **Ollama adapter — planned (optional):** Local inference backend if time permits after in-scope milestones.
- **Service orchestration (`app/services/chat_service.py`) — implemented (Week 3):** Holds chat orchestration (prefix parsing, provider selection, timing, metadata logging) independently of FastAPI so `app/api/` routes stay thin.
- **Request ID middleware (`app/middleware/request_id.py`) — implemented (Week 3):** Validates/generates `X-Request-ID`, exposes it via `ContextVar` + response header, and attaches `req=<id>` to structured logs.
- **OpenAI error envelope (`app/core/errors.py`) — implemented (Week 3):** Centralized exception handlers returning `{"error": {"message", "type", "code"}}` without leaking internal tracebacks.
- **API-key auth (`app/api/deps.py`) — implemented (Wk 4):** `get_authenticated_key` FastAPI dependency reads the `Authorization: Bearer <key>` header, hashes the key with SHA-256, looks it up in `api_keys`, checks active/revoked status, throttles `last_used_at` writes to once per minute. Returns 401 with a generic message for all failure cases (no enumeration leak), 503 on DB failure. Wired into `POST /v1/chat/completions` and `GET /v1/models`; `GET /health` stays public.
- **Key management CLI (`app/cli.py`) — implemented (Wk 4):** `python -m app.cli create-key/list-keys/revoke-key`. Plaintext key printed once and never stored. Runs against `DATABASE_URL` from `.env`.
- **Request logger (`request_logs`) — implemented (Wk 4):** Every authenticated `POST /v1/chat/completions` writes one row: `request_id`, `api_key_id`, `provider`, `model`, `endpoint`, `status_code`, `latency_ms`, `stream`, `error_type`, token counts (NULL for streams and when provider omits usage), `cache_hit` false, `cost_usd` NULL. Logged for successes and all handled errors (400, 429, 502, 503, 504). Log writes use an independent session from `get_session_factory()` — never the request auth session. Write failures are caught and logged as warnings; they never alter the HTTP response.
- **Rate limiter & quotas — planned (Wk 5):** Redis-backed per-key request/usage limits.
- **Token & cost tracking — planned (Wk 5):** Configurable pricing file, per-key cost/usage reports, and monthly budget limits.
- **Model router & fallback — planned (Wk 6):** Cheap vs strong policy config, timeouts, safe bounded retries with backoff, and provider fallback.
- **Guardrails — planned (Wk 6):** Deterministic request size limits and PII masking, plus heuristic prompt-injection detection with documented limits.
- **Semantic cache — planned (Wk 7):** Parameter-aware cache (model, temperature, system prompt, etc.) with embeddings, similarity threshold, TTL, invalidation, bypass, and stats.
- **Benchmarks & eval script — planned (Wk 8):** Reproducible latency/throughput/cost/cache/guardrail measurement with a small labeled dataset.
- **PostgreSQL — container running (Wk 4):** `postgres:16-alpine` service in `docker-compose.yml`, data persisted in named volume `postgres_data`, port bound to `127.0.0.1:5433`. Schema created: `api_keys` (hashed keys) and `request_logs` (metadata only, no prompt text) via SQLAlchemy 2.x async + Alembic migration `0001`.
- **Redis — container running (Wk 4/5):** `redis:7-alpine` service in `docker-compose.yml`, optional AUTH password via `REDIS_PASSWORD`, port bound to `127.0.0.1:6379`. Rate-limit counters and cache metadata planned for Weeks 5 and 7.
