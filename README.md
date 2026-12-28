# llm-gateway

Applications that integrate directly with LLM providers end up tightly coupled to provider-specific SDKs, API formats, rate limits, and failure modes. **llm-gateway** is a FastAPI proxy that sits between client apps and multiple LLM providers (Groq, Gemini, and Ollama), exposing one consistent API while centralizing authentication, rate limiting, logging, caching, routing, and guardrails.

> **Current status:** Day 2 complete — `GET /health`, OpenAI-compatible `POST /v1/chat/completions` forwarding to Groq, tests (17 passing), Docker, and CI. No database, auth, rate limiting, or cache yet.

## Planned Features

### MVP
- OpenAI-compatible `POST /v1/chat/completions` proxy endpoint
- Provider adapters for Groq, Gemini, and local Ollama
- API-key authentication for gateway clients
- Request logging and latency/token tracking in PostgreSQL
- Basic per-key rate limiting with Redis

### Later
- Semantic response cache (reduce cost and latency for similar prompts)
- Model routing and fallback policies across providers
- Input/output guardrails (prompt/response checks and safety rules)
- Streaming responses (SSE) and Prometheus-style metrics

## Architecture

```text
+--------+      +---------------------------------------------------+      +----------------+
| Client | ---> |                 llm-gateway (FastAPI)             | ---> | LLM Providers  |
|  App   |      |  [auth] -> [rate limit] -> [guardrails]           |      | Groq / Gemini  |
+--------+      |            -> [semantic cache] -> [model router]  |      | / Ollama       |
                +-----------------------+---------------------------+      +----------------+
                                        |
                              +---------+---------+
                              |                   |
                              v                   v
                        +------------+      +-----------+
                        | PostgreSQL |      |   Redis   |
                        | (logs/keys)|      | (limits / |
                        +------------+      |   cache)  |
                                            +-----------+
```

See [docs/architecture.md](docs/architecture.md) for component status and descriptions.

## Tech Stack

- **Language & runtime:** Python 3.11+ (tested locally on 3.12.5, built on `python:3.11-slim`)
- **API framework:** FastAPI + Uvicorn
- **Validation & config:** Pydantic v2 + `pydantic-settings`
- **Testing:** Pytest + HTTPX (`TestClient`)
- **Lint & format:** Ruff
- **Container & CI:** Docker + GitHub Actions
- **Planned infra:** PostgreSQL, Redis, Groq / Gemini / Ollama

## Run Locally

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

3. Copy environment settings and add your free Groq API key (from https://console.groq.com) to `.env` **only** — never commit or share it:
   ```powershell
   Copy-Item .env.example .env
   ```
   *(Set `GROQ_API_KEY=...` inside `.env`. `/health` works without it; `/v1/chat/completions` returns `503` until set.)*

4. Start the server:
   ```powershell
   uvicorn app.main:app --reload
   ```

5. Check the endpoints:
   - Health check: `http://localhost:8000/health`
   - Swagger UI: `http://localhost:8000/docs`

Expected `/health` response:
```json
{
  "status": "ok",
  "service": "llm-gateway",
  "version": "0.1.0",
  "environment": "development"
}
```

## Run Tests & Lint

```powershell
pytest
ruff check .
ruff format --check .
```

## Run with Docker

```powershell
docker build -t llm-gateway:dev .
docker run --rm -p 8000:8000 llm-gateway:dev
```

Then probe `http://localhost:8000/health`.

## 8-Week Roadmap

- [x] **Week 1:** Project skeleton, config, logging, `/health`, tests, Docker, CI, docs
- [x] **Week 2 (Day 2):** `POST /v1/chat/completions` forwarding to Groq (`httpx.AsyncClient` + mocked tests)
- [ ] **Week 3:** Provider abstraction + Gemini and Ollama adapters
- [ ] **Week 4:** PostgreSQL setup, API-key authentication, and request logging
- [ ] **Week 5:** Redis-backed rate limiting and basic usage quotas
- [ ] **Week 6:** Semantic caching for repeated or similar prompts
- [ ] **Week 7:** Model routing, fallback chains, and input/output guardrails
- [ ] **Week 8:** Streaming support, end-to-end tests, load testing, and polish
