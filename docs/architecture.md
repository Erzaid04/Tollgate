# Architecture

This diagram shows the planned architecture for `llm-gateway`. **Health endpoint (`GET /health`)** and **Groq chat forwarding (`POST /v1/chat/completions`)** are implemented; everything else is **planned**.

```text
+--------+      +---------------------------------------------------+      +----------------+
| Client | ---> |                 llm-gateway (FastAPI)             | ---> | LLM Providers  |
|  App   |      |  [GET /health]                                    |      | Groq / Gemini  |
+--------+      |  [auth] -> [rate limit] -> [guardrails]           |      | / Ollama       |
                |            -> [semantic cache] -> [model router]  |      +----------------+
                +-----------------------+---------------------------+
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

## Components

- **Health endpoint (`GET /health`) — implemented (Day 1):** Returns service status, name, version, and environment from typed settings.
- **Chat completions proxy (`POST /v1/chat/completions` -> Groq) — implemented (Day 2):** Validates OpenAI-compatible payloads, forwards to Groq using a shared async `httpx` client, and maps upstream timeouts/errors safely.
- **Client App — planned:** Any app or script sending OpenAI-compatible HTTP requests to the gateway.
- **Auth layer — planned:** Validates gateway API keys and attaches caller identity to each request.
- **Rate limiter — planned:** Enforces per-key request/token limits to protect quotas and prevent abuse.
- **Guardrails — planned:** Checks prompts and responses against safety and policy rules before returning output.
- **Semantic cache — planned:** Reuses responses for identical or semantically similar prompts to cut latency and cost.
- **Model router — planned:** Selects the target provider/model and handles fallbacks when a provider fails or rate-limits.
- **Request logger — planned:** Records request metadata, latency, status, and token usage for debugging and analytics.
- **LLM Providers (Groq / Gemini / Ollama) — planned:** External and local upstream inference backends behind a common adapter interface.
- **PostgreSQL — planned:** Stores gateway API keys and structured request logs.
- **Redis — planned:** Stores fast-changing rate-limit counters and cache entries.
