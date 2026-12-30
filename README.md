# llm-gateway

Applications that integrate directly with LLM providers end up tightly coupled to provider-specific SDKs, API formats, rate limits, and failure modes. **llm-gateway** is a FastAPI proxy that sits between client apps and multiple LLM providers (Groq, Gemini, and optional Ollama), exposing one OpenAI-compatible API while centralizing authentication, rate limiting, cost tracking, logging, caching, routing, and guardrails.

> **Current status:** Week 3 complete — `GET /health`, `GET /v1/models`, `POST /v1/chat/completions` (JSON + SSE `stream: true`) for **Groq** and **Gemini** via `provider/model` prefix (or `DEFAULT_PROVIDER`), `ChatService`, `SecretStr` config, `X-Request-ID` middleware, OpenAI error envelope, mocked Pytest suite, Docker, and CI. No database, auth, rate limiting, cost tracking, or cache yet.

## Scope Summary

### In Scope (Must Have)
- OpenAI-compatible API: `POST /v1/chat/completions`, `GET /v1/models`, streaming (SSE), standardized error responses
- Multi-provider behind `LLMProvider` (Groq, Gemini; Ollama optional) with `provider/model` prefix + `DEFAULT_PROVIDER`
- API-key authentication (hashed keys) and request logging in PostgreSQL (SQLAlchemy + Alembic)
- Redis-backed per-key rate limiting and usage quotas
- Token/cost tracking via pricing config file, per-key reports, and monthly budget limit
- Parameter-aware semantic cache (embeddings, threshold, TTL, invalidation, bypass, stats)
- Model routing (cheap vs strong), timeouts, safe retries with backoff, provider fallback
- Basic guardrails (size limits, prompt-injection pattern detection, PII detection/masking)
- Mocked Pytest suite, Ruff lint/format, GitHub Actions CI
- Reproducible benchmarks and small labeled evaluation script
- Docker Compose (gateway, PostgreSQL, Redis), multi-stage non-root `Dockerfile`, health checks

### Optional Later *(only after all in-scope items are finished and verified)*
- One observability tool (Prometheus metrics **OR** Langfuse, not both)
- Circuit breaker
- Admin endpoints and dashboard (`GatewayOps` React frontend)

### Out of Scope
Kubernetes, MCP, RAGAS, OpenTelemetry + Grafana stack, user-level permission systems.

## Documentation

- **Plan & milestones:** [docs/roadmap.md](docs/roadmap.md) *(single source of truth)*
- **Architecture & component status:** [docs/architecture.md](docs/architecture.md)
- **System flows & interview guide:** [docs/system-flow.md](docs/system-flow.md)
- **Design decisions (ADRs):** [docs/decisions.md](docs/decisions.md)
- **Daily notes:** [docs/learning-log/](docs/learning-log/)

## Tech Stack

- **Language & runtime:** Python 3.11+ (tested locally on 3.12.5, built on `python:3.11-slim`)
- **API framework:** FastAPI + Uvicorn
- **HTTP client:** `httpx.AsyncClient` (shared via FastAPI `lifespan`)
- **Validation & config:** Pydantic v2 + `pydantic-settings`
- **Testing:** Pytest + HTTPX (`MockTransport` / `TestClient`)
- **Lint & format:** Ruff
- **Container & CI:** Docker + GitHub Actions
- **Planned infra:** PostgreSQL (SQLAlchemy + Alembic), Redis, optional Ollama

## Run with Docker Compose (gateway + PostgreSQL + Redis)

This is the recommended way to run the full stack locally from Week 4 onward.

1. Copy the example env file and fill in your API keys and passwords:
   ```powershell
   Copy-Item .env.example .env
   ```
   Edit `.env` and set at minimum `GROQ_API_KEY`. The Postgres defaults are fine for local dev.

2. Build and start all services:
   ```powershell
   docker compose up -d --build
   ```

3. Apply database migrations:
   ```powershell
   .venv\Scripts\python -m alembic upgrade head
   ```

4. Create your first API key (copy the printed value — shown **once only**):
   ```powershell
   .venv\Scripts\python -m app.cli create-key --name "my-app"
   ```

5. Check all services are healthy:
   ```powershell
   docker compose ps
   ```

6. Call a protected endpoint:
   ```powershell
   # Set KEY to the value printed by create-key
   Invoke-WebRequest -Uri http://localhost:8000/v1/models `
     -Headers @{Authorization="Bearer $KEY"} -UseBasicParsing
   ```

7. The health endpoint requires no key:
   ```powershell
   Invoke-WebRequest -Uri http://localhost:8000/health -UseBasicParsing
   ```

8. Stop the stack (data preserved):
   ```powershell
   docker compose down
   ```

9. Stop and delete all data:
   ```powershell
   docker compose down -v
   ```

> **Ports:** PostgreSQL (`5433`) and Redis (`6379`) are bound to `127.0.0.1` only.
> `DATABASE_URL` in `.env` uses `localhost:5433` for the CLI on your host; `docker-compose.yml` overrides it to `postgres:5432` for the gateway container.

## Key management CLI

```powershell
.venv\Scripts\python -m app.cli create-key --name "my-app" [--rate-limit 60] [--monthly-budget 10.0]
.venv\Scripts\python -m app.cli list-keys
.venv\Scripts\python -m app.cli revoke-key --id <uuid>
```

## Run Locally (without Compose)

1. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   *(macOS/Linux: `source .venv/bin/activate`)*

2. Install dev dependencies (includes runtime deps):
   ```powershell
   pip install -r requirements-dev.txt
   ```

3. Copy environment settings and add your free API keys to `.env` **only** — never commit or share them:
   ```powershell
   Copy-Item .env.example .env
   ```
   - `GROQ_API_KEY=...` (free key at https://console.groq.com)
   - `GEMINI_API_KEY=...` (optional, free key at https://aistudio.google.com)
   - `DEFAULT_PROVIDER=groq` (choose per request with `"model": "gemini/gemini-2.5-flash"` or `"model": "groq/openai/gpt-oss-20b"`; bare `"openai/gpt-oss-20b"` uses `DEFAULT_PROVIDER`)
   - `/health` works without any key; calling a provider without its key returns `503`.

4. Start the server:
   ```powershell
   uvicorn app.main:app --reload
   ```

5. Check endpoints:
   - Health check: `http://localhost:8000/health`
   - Swagger UI: `http://localhost:8000/docs`

## Run Tests & Lint

```powershell
pytest
ruff check .
ruff format --check .
```

## Run with Docker

```powershell
docker build -t llm-gateway:dev .
docker run --rm -p 8000:8000 --env-file .env llm-gateway:dev
```

*(You can omit `--env-file .env` to test `/health` without keys.)*

## Roadmap

See [docs/roadmap.md](docs/roadmap.md) for the full 8-week plan, dependencies, effort estimates, and cut order.
