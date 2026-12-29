# 8-Week Roadmap — `llm-gateway`

Budget: **5–6 hours/week** alongside final-year project and DSA. Free tools only.
This file is the **single source of truth** for milestones, dependencies, cut order, and scope.

## Completed Foundation (Days 1–3)
- [x] FastAPI skeleton, `create_app()`, `pydantic-settings`, stdout logging, `GET /health`
- [x] Ruff lint/format, Pytest + `httpx.MockTransport`, GitHub Actions CI
- [x] Non-root `python:3.11-slim` Dockerfile with `HEALTHCHECK`
- [x] `POST /v1/chat/completions` with `LLMProvider` Protocol, Groq + Gemini adapters (both live verified: Groq `200 OK`, Gemini `200 OK`)
- [x] `docs/decisions.md` (ADR-001–006), `docs/architecture.md`, `docs/system-flow.md`, learning logs Day 1–3

## Remaining Milestones

### Week 3 — OpenAI-Compatible API Polish & Foundation Fixes (5–6h)
*Depends on: Days 1–3*
- [x] `SecretStr` for API keys, `gt=0` timeout + `LOG_LEVEL` validation, shared `tests/conftest.py`
- [x] `X-Request-ID` middleware
- [x] Standardized OpenAI error envelope (`{"error": {"message", "type", "code"}}`)
- [x] `provider/model` prefix parsing (splitting only on the first `/` and checking `SUPPORTED_PROVIDERS` so `openai/gpt-oss-20b` isn't misread), superseding `X-Provider` with ADR-009
- [x] `GET /v1/models` listing configured models
- [ ] Extract `app/services/chat_service.py` so `app/api/` routes stay thin
- [ ] Streaming (SSE) on `POST /v1/chat/completions` *(cut first after Ollama if behind)*

### Week 4 — PostgreSQL, API-Key Auth & Request Logging (6h)
*Depends on: Week 3*
- [ ] `docker-compose.yml` (gateway, PostgreSQL, Redis with health checks)
- [ ] SQLAlchemy 2.x + Alembic migrations: `api_keys` (hashed) and `request_logs`
- [ ] Bearer API-key authentication dependency + CLI script to create keys
- [ ] Persist request metadata (never raw API keys; prompts opt-in only) + tests

### Week 5 — Redis Rate Limiting & Token/Cost Tracking (5–6h)
*Depends on: Week 4*
- [ ] Per-key Redis rate limiter (`429` + rate-limit headers) + fail-open/closed ADR
- [ ] Configurable `config/pricing.yaml` + token/cost calculation service (never hardcoded)
- [ ] Monthly per-key budget enforcement + `GET /v1/usage` report + tests

### Week 6 — Routing, Safe Retries & Basic Guardrails (6h)
*Depends on: Weeks 4–5*
- [ ] Policy config (cheap vs strong model), explicit timeouts, bounded exponential backoff retries, provider fallback
- [ ] Duplicate-billing protection (no blind retries after ambiguous upstream timeouts/mid-stream errors)
- [ ] Deterministic request size limits + PII detection and masking
- [ ] Regex/heuristic prompt-injection detection (explicitly separated from deterministic checks; documented limits & false positives) + tests

### Week 7 — Parameter-Aware Semantic Cache (6h)
*Depends on: Week 5*
- [ ] Cache key scoped by `model`, `temperature`, `system` prompt, `max_tokens`, and other response-affecting parameters
- [ ] Embeddings + configurable similarity threshold + TTL + invalidation + bypass option (`Cache-Control: no-cache`)
- [ ] Hit/miss stats + tests proving different system prompts/temperatures never collide

### Week 8 — Benchmarks, Evaluation & Production Polish (6h)
*Depends on: Weeks 4–7*
- [ ] Small labeled dataset + evaluation script (guardrail block/FP rate, cache wrong-hit rate across thresholds)
- [ ] Reproducible benchmark script (avg & p95 latency, throughput, tokens, cost/request, savings vs always-strong baseline, fallback behavior) with hardware, config, and workload recorded
- [ ] Multi-stage `Dockerfile` (non-root user, health checks)
- [ ] Final README, architecture, ADR, and learning-log updates

## Cut Order (if behind)
1. **Ollama adapter** (optional in scope)
2. **SSE streaming** (can be added back after benchmarks)
3. **Semantic embeddings** (ship exact normalized parameter-aware cache first, keep interface ready for embeddings)
4. **All Optional Later items**

## Optional Later (only after all in-scope items are finished and verified)
- **One** observability tool (Prometheus metrics **OR** Langfuse, not both)
- Circuit breaker
- Admin endpoints and dashboard (separate `GatewayOps` React frontend)

## Out of Scope
Kubernetes, MCP, RAGAS, OpenTelemetry + Grafana stack, user-level permission/RBAC systems.
