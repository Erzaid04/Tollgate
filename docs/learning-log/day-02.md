# Learning Log — Day 2

## What I built
- Moved `httpx==0.29.0` from `requirements-dev.txt` into `requirements.txt` because it is now a runtime dependency for calling Groq.
- Added Groq configuration (`GROQ_API_KEY`, `GROQ_BASE_URL`, `GROQ_MODEL`, `REQUEST_TIMEOUT_SECONDS`) to `app/core/config.py` and documented them in `.env.example`.
- Added OpenAI-compatible Pydantic v2 schemas in `app/schemas/chat.py`.
- Added a thin async `GroqClient` in `app/providers/groq.py` that maps missing keys (`503`), rate limits (`429`), timeouts (`504`), and network/upstream/invalid-response errors (`502`) cleanly without leaking API keys.
- Added `POST /v1/chat/completions` in `app/api/chat.py` and a FastAPI `lifespan` in `app/main.py` sharing one `httpx.AsyncClient` for connection pooling.
- Added 14 mocked tests in `tests/test_chat.py` using `httpx.MockTransport` (no real API key or network call required) and documented ADR-005 in `docs/decisions.md`.

## What I learned
- Sharing one `httpx.AsyncClient` via FastAPI `lifespan` reuses HTTP connections instead of opening a new TCP/TLS socket on every request.
- `httpx.MockTransport` lets tests run the real `GroqClient` serialization, header building, and error handling end-to-end without hitting the real Groq API.
- Treating empty string `GROQ_API_KEY=""` the same as `None` prevents confusing upstream `401` errors when someone copies `.env.example` without filling in a key yet.
- Upstream error bodies should never be echoed blindly back to clients — map status codes cleanly and keep secrets out of logs and error responses.

## What broke and how I fixed it
- **Ruff `E501` line length:** One comment in `app/core/config.py` was 90 characters (limit 88). Shortened the comment and re-ran Ruff.
- **Retired Groq model (`404 Not Found`):** Live test against Groq returned `404` for `llama-3.1-8b-instant`. Queried `GET /openai/v1/models` with the live key, saw active chat models (including `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`), and switched default `GROQ_MODEL` to `openai/gpt-oss-20b`.
- **Test leaking local `.env`:** Once `.env` had a real `GROQ_API_KEY`, `monkeypatch.delenv("GROQ_API_KEY")` still let `pydantic-settings` load the key from `.env` and call Groq during `pytest`. Fixed by using `monkeypatch.setenv("GROQ_API_KEY", "")` (env vars override `.env`).

## One question I still have
- _Add your own question here._

## Tomorrow's task
- Day 3: test `POST /v1/chat/completions` live with a real `GROQ_API_KEY` in `.env`, then introduce a clean provider interface and add Gemini or Ollama.
