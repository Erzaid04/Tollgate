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
