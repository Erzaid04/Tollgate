# System Flow & Interview Guide — `llm-gateway`

A deep-dive technical reference showing how `llm-gateway` works end-to-end: what runs **today (Day 1)**, how the **full planned architecture** handles real LLM traffic, how **PostgreSQL and Redis** fit together, and how to explain every design choice clearly in backend/GenAI interviews.

> **Honesty rule for interviews:** Always separate what is **already implemented** from what is **planned**. Today, Day 1 ships the production-style FastAPI skeleton, `GET /health`, tests, Docker, and CI. LLM calls, auth, rate limiting, caching, routing, guardrails, PostgreSQL, and Redis are **planned** for Weeks 2–8.

---

## 1. Implementation Status Matrix

| Component | Status | Location / Target | Purpose |
| :--- | :--- | :--- | :--- |
| Typed config (`pydantic-settings` + `lru_cache`) | **Implemented (Day 1)** | `app/core/config.py` | Single validated source for env vars and `.env` |
| Structured stdout logging | **Implemented (Day 1)** | `app/core/logging.py` | One-time setup (`timestamp \| level \| module \| message`) |
| App factory (`create_app()`) | **Implemented (Day 1)** | `app/main.py` | Builds FastAPI app without import-time side effects |
| Health schema & endpoint (`GET /health`) | **Implemented (Day 1)** | `app/schemas/health.py`, `app/api/health.py` | Liveness/readiness check using Pydantic response model |
| Automated tests & lint | **Implemented (Day 1)** | `tests/test_health.py`, `pyproject.toml` | Pytest + HTTPX + Ruff lint & format |
| Non-root container & `HEALTHCHECK` | **Implemented (Day 1)** | `Dockerfile`, `.dockerignore` | `python:3.11-slim`, user `appuser`, stdlib health probe |
| CI pipeline | **Implemented (Day 1)** | `.github/workflows/ci.yml` | Runs Ruff lint, format check, and Pytest on push/PR |
| Chat proxy (`POST /v1/chat/completions`) | Planned (Day 2 / Wk 2) | `app/api/`, `app/providers/` | OpenAI-compatible proxy to Groq, Gemini, Ollama |
| API-key authentication | Planned (Wk 4) | `app/core/`, DB | Validates hashed gateway API keys |
| Request logging (audit trail) | Planned (Wk 4) | PostgreSQL (`request_logs`) | Tracks latency, status, model, tokens, cache hit |
| Rate limiting | Planned (Wk 5) | Redis | Per-key sliding/fixed-window quotas |
| Semantic cache | Planned (Wk 6) | Redis / vector store | Reuses answers for identical or similar prompts |
| Model routing & fallback | Planned (Wk 7) | Router / provider layer | Chooses provider/model and fails over on errors |
| Input/output guardrails | Planned (Wk 7) | Guardrails layer | Safety, size, and policy checks |
| Streaming (SSE) & load testing | Planned (Wk 8) | API + tests | Low-TTFT streaming responses and perf validation |

---

## 2. Actual Day 1 Runtime Flow

### 2.1 Startup & Request Sequence

```mermaid
sequenceDiagram
    participant U as "Uvicorn (ASGI Server)"
    participant M as "app/main.py (create_app)"
    participant C as "app/core/config.py"
    participant L as "app/core/logging.py"
    participant R as "app/api/health.py"
    participant Cl as "Client / Docker HEALTHCHECK"

    U->>M: "Import app.main:app"
    M->>C: "get_settings() (lru_cache)"
    C-->>M: "Settings (parsed once from env/.env)"
    M->>L: "configure_logging(settings.LOG_LEVEL)"
    L-->>M: "Stdout handler attached (if none exist)"
    M->>M: "FastAPI() + include_router(health_router)"
    M->>L: "Log startup message"

    Cl->>U: "GET /health"
    U->>R: "Route to health_check()"
    R->>C: "Depends(get_settings) (cache hit)"
    C-->>R: "Settings"
    R-->>Cl: "200 OK HealthResponse JSON"
```

### 2.2 Layer Responsibilities

- **Server (`Uvicorn`):** Handles TCP/HTTP connections and speaks ASGI to FastAPI.
- **Entrypoint (`app/main.py`):** Exposes `create_app()` for clean test isolation and a module-level `app = create_app()` for Uvicorn.
- **Core (`app/core/`):** Cross-cutting infrastructure — typed config and logging.
- **API (`app/api/`):** Thin HTTP route handlers; no business logic or direct DB calls.
- **Schemas (`app/schemas/`):** Pydantic request/response contracts that validate payloads and power Swagger (`/docs`).

---

## 3. Full Planned Request Lifecycle (`POST /v1/chat/completions`)

Every chat request passes through a deliberate **ordered pipeline** — cheapest and fastest checks run **first** so invalid, abusive, or unsafe requests never hit a paid/rate-limited LLM provider.

```mermaid
flowchart TD
    A["Client App (OpenAI-compatible JSON)"] --> B{"1. Auth: Valid API key?"}
    B -->|"No"| E1["401 Unauthorized"]
    B -->|"Yes"| C{"2. Rate Limit: Within quota?"}
    C -->|"No"| E2["429 Too Many Requests"]
    C -->|"Yes"| D{"3. Input Guardrails: Safe & valid?"}
    D -->|"No"| E3["400 Policy / Validation Error"]
    D -->|"Yes"| F{"4. Semantic Cache: Match found?"}
    F -->|"HIT"| I["6. Output Guardrails"]
    F -->|"MISS"| G["5. Model Router (Groq / Gemini / Ollama)"]
    G -->|"Success"| H["Store Response in Cache (with TTL)"]
    G -->|"All providers failed"| E4["502 / 504 Upstream Error"]
    H --> I
    I --> J["7. Persist request_logs (PostgreSQL)"]
    E1 --> J
    E2 --> J
    E3 --> J
    E4 --> J
    J --> K["Return HTTP Response to Client"]
```

### Why This Exact Order Matters (Interview Gold)

1. **Auth before Rate Limit:** You cannot enforce per-key quotas until you know who the caller is.
2. **Rate Limit before Guardrails/Cache:** Blocks abusive floods with a cheap Redis counter (`O(1)`) before doing heavier text or embedding checks.
3. **Input Guardrails before Cache/LLM:** Stops prompt-injection or policy-violating prompts from polluting the cache or reaching an external provider.
4. **Cache before Model Router:** Turns a 500–3,000 ms LLM call into a single-digit millisecond lookup when a similar prompt was already answered.
5. **Audit Log on every outcome:** Logging both successes and errors (`401`, `429`, `400`, `502`, `504`) gives full visibility into latency, cost, abuse, and provider reliability.
6. **Health endpoint bypass:** `GET /health` skips auth, rate limiting, guardrails, and caching so Docker/orchestrators can probe liveness cleanly.

---

## 4. Provider Routing & Fallback Flow (Cache Miss)

```mermaid
sequenceDiagram
    participant Cl as "Client App"
    participant GW as "llm-gateway"
    participant RD as "Redis (Limits & Cache)"
    participant PG as "PostgreSQL (Keys & Logs)"
    participant G1 as "Primary: Groq"
    participant G2 as "Fallback: Gemini / Ollama"

    Cl->>GW: "POST /v1/chat/completions"
    GW->>PG: "Verify hashed API key"
    PG-->>GW: "Key valid + quota tier"
    GW->>RD: "Check & increment rate counter"
    RD-->>GW: "Allowed"
    GW->>RD: "Cache lookup (prompt hash / embedding)"
    RD-->>GW: "Cache MISS"

    GW->>G1: "Forward normalized request (with timeout)"
    alt "Primary succeeds"
        G1-->>GW: "200 Completion + token usage"
    else "Primary returns 429 or times out"
        G1-->>GW: "429 / Timeout"
        GW->>G2: "Retry on fallback provider"
        G2-->>GW: "200 Completion + token usage"
    end

    GW->>RD: "Write response to cache (TTL)"
    GW->>PG: "Insert row into request_logs"
    GW-->>Cl: "200 OpenAI-compatible JSON"
```

### Normalization Concept (Adapter Pattern)
Each provider speaks slightly different options, headers, or error formats. A thin **provider adapter** translates:
- **Inbound:** Gateway's standard OpenAI-style request -> provider API payload
- **Outbound:** Provider response + token usage + error code -> uniform gateway response schema

That lets the router swap **Groq <-> Gemini <-> Ollama** without changing client code.

---

## 5. Storage & Database Flow (PostgreSQL vs Redis)

The planned architecture intentionally uses **two specialized stores** instead of forcing one database to do everything:

| Concern | Store | Access Pattern | Why This Store Fits |
| :--- | :--- | :--- | :--- |
| API keys (`api_keys`) | **PostgreSQL** | Read on auth (optional short Redis cache); write on create/revoke | Needs durability, constraints, unique index on hash |
| Audit & usage logs (`request_logs`) | **PostgreSQL** | Append-only write per request; SQL read for analytics | Relational queries, aggregations (cost, p95 latency, errors) |
| Rate-limit counters | **Redis** | Atomic `INCR` + `EXPIRE` on every chat request | Sub-millisecond in-memory ops, automatic TTL cleanup |
| Response cache | **Redis** | `GET` on lookup; `SETEX` on cache miss | Fast reads, easy eviction (LRU / TTL), no DB bloat |

### Planned PostgreSQL Schema (Conceptual ER Diagram)

```mermaid
erDiagram
    API_KEYS ||--o{ REQUEST_LOGS : "generates"

    API_KEYS {
        uuid id PK
        string name
        string key_hash UK "SHA-256 or HMAC hash (never plaintext)"
        string key_prefix "Short prefix for debugging (e.g. gw_live_abc1)"
        int rate_limit_per_min
        boolean is_active
        timestamp created_at
    }

    REQUEST_LOGS {
        uuid id PK
        uuid api_key_id FK "Nullable if 401 invalid key"
        string request_id "Correlation ID for tracing"
        string provider "groq, gemini, ollama"
        string model
        int prompt_tokens
        int completion_tokens
        int latency_ms
        boolean cache_hit
        int status_code
        string error_code "Nullable"
        timestamp created_at
    }
```

### Key Database Design Principles
- **Never store plaintext API keys:** Store a cryptographic hash (`key_hash`) plus a short non-secret `key_prefix` so operators can identify a key without ever seeing it again.
- **Avoid logging raw prompts by default:** Storing full prompts/responses raises privacy and storage risks — log metadata (tokens, latency, model, status) and make payload logging opt-in if ever added.
- **Redis keys use clean namespaces + TTL:** e.g., `rate:<api_key_id>:<minute_bucket>` (expires in 60s) and `cache:<model>:<prompt_hash_or_vec>` (expires in e.g. 1h).
- **Non-blocking logging later:** In production, writing `request_logs` via FastAPI background tasks or a lightweight queue prevents a slow DB write from delaying the client's response.

---

## 6. Development, Docker & CI/CD Workflow

This workflow is **active right now** on Day 1:

```mermaid
flowchart LR
    A["Local Code Edit"] --> B["Ruff Lint & Format"]
    B --> C["Pytest (TestClient)"]
    C --> D["Conventional Git Commit"]
    D --> E["git push origin main"]
    E --> F["GitHub Actions CI (Python 3.11)"]
    F --> G["ruff check ."]
    G --> H["ruff format --check ."]
    H --> I["pytest"]
    D --> J["Docker Build (python:3.11-slim)"]
    J --> K["Non-root appuser + HEALTHCHECK"]
```

### What Makes the Day 1 `Dockerfile` Production-Style
- **Small base image:** `python:3.11-slim` keeps attack surface and image size low.
- **`.dockerignore` hygiene:** Build context is ~9 KB (excludes `.venv`, `.env`, `.git`, `tests`, `docs`).
- **Layer caching:** Copies and installs `requirements.txt` *before* copying `app/`, so code edits rebuild in seconds.
- **Non-root execution:** Runs as system user `appuser` (verified with `docker exec ... whoami`).
- **Zero-extra-package `HEALTHCHECK`:** Uses Python's stdlib `urllib.request.urlopen` instead of installing `curl`.
- **Unbuffered logs:** `PYTHONUNBUFFERED=1` ensures logs stream immediately to `docker logs`.

---

## 7. Failure Modes & How the System Handles Them

| Failure Scenario | Expected Behavior | Why It Matters |
| :--- | :--- | :--- |
| Upstream LLM times out | Explicit per-request timeout -> retry/fallback to next provider -> `504` if all fail | Prevents hung workers from exhausting server capacity |
| Upstream provider returns `429` | Route to fallback provider (e.g., Groq -> Gemini) and record provider error | Free/tiered LLM APIs hit rate limits frequently |
| Invalid or missing gateway API key | Return `401` immediately before touching rate limit, cache, or LLM | Protects upstream budget and blocks unauthorized access |
| Redis is temporarily unavailable | Fail **open** (bypass cache) and either fail open or use local fallback for rate limits (explicit policy decision) | Prevents a cache outage from taking down the entire gateway |
| PostgreSQL write fails on `request_logs` | Log error to stdout and still return the LLM response (fail gracefully on telemetry) | Observability should not break a valid user response |
| Stale or wrong semantic cache hit | Similarity threshold tuned carefully + TTL + opt-out header (`Cache-Control: no-cache`) | Prevents returning an answer meant for a different question |
| Duplicate log lines in tests | `configure_logging()` checks `if root_logger.handlers: return` | Keeps test output and multi-app setups clean |
| Secret accidentally committed | `.env` in `.gitignore` & `.dockerignore`, config read only via `Settings`, `.env.example` holds placeholders | Prevents credential leaks in Git history or container images |

---

## 8. Interview Cheat Sheet (Q&A)

### Q1: Why build a gateway instead of calling Groq/Gemini directly from each app?
> Direct calls couple every client app to provider SDKs, formats, keys, and failure modes. Centralizing them behind one OpenAI-compatible gateway lets you swap providers, enforce rate limits, track token usage, add caching/guardrails, and protect upstream API keys in one place — without redeploying clients.

### Q2: Why an OpenAI-compatible API shape?
> It's the industry standard. Any client, SDK, or frontend expecting OpenAI's `/v1/chat/completions` contract can integrate by changing only `base_url` and the API key. The trade-off is mapping provider-specific options cleanly behind our adapters.

### Q3: Why use an app factory (`create_app()`) instead of creating `app` directly with everything at import time?
> It avoids hidden import-time side effects and lets tests create fresh, isolated FastAPI instances with overridden settings or dependencies (e.g., testing custom `APP_NAME` / `ENVIRONMENT` values). We still expose `app = create_app()` at module scope so `uvicorn app.main:app` works cleanly.

### Q4: Why `pydantic-settings` + `lru_cache` instead of `os.getenv()` everywhere?
> `pydantic-settings` centralizes, type-checks, and validates all config at startup (fail fast if a required variable is missing or malformed) and seamlessly reads `.env` in dev and real env vars in Docker/CI. Caching with `lru_cache` ensures `.env` is parsed once per process instead of on every request, while `Depends(get_settings)` keeps it easy to override in tests.

### Q5: Why run Docker as a non-root user (`appuser`)?
> Principle of least privilege. If an attacker ever finds a vulnerability in the app or a dependency, running as `appuser` limits what they can modify inside the container and reduces container-escape blast radius.

### Q6: Why both PostgreSQL and Redis?
> Different workloads need different guarantees. Redis excels at high-frequency, short-lived state with automatic TTL expiration (rate-limit counters, response cache). PostgreSQL excels at durable, relational, queryable data (API keys and permanent request audit logs).

### Q7: What is the biggest risk of **semantic** caching vs exact-match caching?
> **False positives** — two prompts can look similar in embedding space while needing opposite answers (e.g., *"What is the capital of France?"* vs *"What is the capital of Germany?"* or prompts with negations/dates). Mitigations include high similarity thresholds, excluding time-sensitive or personalized prompts, short TTLs, and exact-match caching first.

### Q8: How would you scale `llm-gateway` horizontally?
> The FastAPI app itself is **stateless** — all shared state lives in Redis (rate limits, cache) and PostgreSQL (API keys, logs). You can run multiple container replicas behind a load balancer, add async HTTP connection pooling (`httpx.AsyncClient` managed via FastAPI `lifespan`), use PgBouncer/connection pooling for Postgres, and offload `request_logs` inserts to a background worker/queue if write latency becomes a bottleneck.

---

## 9. 2-Minute Spoken Interview Pitch

> "I'm building `llm-gateway`, a stateless FastAPI proxy that sits between client apps and multiple LLM providers — starting with free-tier Groq, Gemini, and local Ollama. Instead of each app integrating directly with different SDKs, it exposes one OpenAI-compatible API and centralizes cross-cutting concerns: API-key auth, Redis-backed rate limiting, input/output guardrails, semantic caching, provider routing with fallback, and PostgreSQL audit logging.
>
> I structured it with clean separation of concerns — an app factory, typed config via `pydantic-settings` cached with `lru_cache`, one-time structured logging, and Pydantic schemas — so it's easy to test and extend. Today, Day 1 is complete with the skeleton, `/health` endpoint, Pytest suite, Ruff lint/format checks, a non-root `python:3.11-slim` Docker image with a built-in `HEALTHCHECK`, and GitHub Actions CI. Next up is implementing `POST /v1/chat/completions` against Groq, then layering in multi-provider fallback, Postgres auth/logging, Redis rate limiting, semantic caching, and guardrails."

---

*Related docs:* [README.md](../README.md) · [architecture.md](architecture.md) · [decisions.md](decisions.md) · [day-01.md](learning-log/day-01.md)
