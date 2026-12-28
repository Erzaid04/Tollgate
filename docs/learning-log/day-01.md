# Learning Log — Day 1

## What I built
- Project skeleton (`app/api/`, `app/core/`, `app/schemas/`, `tests/`) with `.venv` (Python 3.12.5), pinned `requirements.txt` and `requirements-dev.txt`, `pyproject.toml`, `.env.example`, and `.gitignore`.
- Typed settings (`app/core/config.py` using `pydantic-settings` + `lru_cache`) and one-time stdout logging (`app/core/logging.py`).
- App factory (`create_app()` in `app/main.py`), `HealthResponse` schema, and `GET /health` endpoint verified live with Uvicorn and Swagger (`/docs`).
- 3 Pytest tests in `tests/test_health.py` covering HTTP 200, JSON shape, default settings, and custom env overrides; passed `ruff check .` and `ruff format --check .`.
- Non-root `python:3.11-slim` `Dockerfile` (`appuser`, stdlib `HEALTHCHECK`), `.dockerignore`, and YAML-validated GitHub Actions CI (`.github/workflows/ci.yml`).
- Documentation (`README.md`, `AGENTS.md`, `docs/decisions.md`, `docs/architecture.md`, `docs/learning-log/day-01.md`) and 5 conventional commits pushed to `origin/main`.

## What I learned
- An app factory (`create_app()`) avoids import-time side effects and lets tests create fresh app instances with overridden config or dependencies.
- `pydantic-settings` validates and centralizes environment variables in one place; `lru_cache` avoids re-parsing `.env` on every request.
- Checking `root_logger.handlers` before adding a handler prevents duplicate log lines when `create_app()` runs multiple times in tests.
- Running containers as a non-root user (`appuser`) limits damage if the app is compromised, and `urllib.request` gives a zero-extra-package `HEALTHCHECK` on `python:3.11-slim`.
- Copying `requirements.txt` before `app/` in a `Dockerfile` caches the slow dependency install layer across code edits.

## What broke and how I fixed it
- **Stale `py` launcher:** `py -0p` pointed to a missing path (`C:\setup paths\python.exe`). Fixed by creating `.venv` directly with `C:\Users\Asus\python\python.exe` (Python 3.12.5).
- **Docker helper not on `PATH`:** First `docker build` failed with `exec: "docker-credential-desktop": executable file not found in %PATH%` because the existing shell cached the old `PATH` before Docker Desktop was installed. Fixed by prepending `C:\Users\Asus\AppData\Local\Programs\DockerDesktop\resources\bin` to `PATH` (a terminal/IDE restart fixes it permanently).
- **Starlette deprecation warning:** `pytest` passed with a warning recommending `httpx2` instead of `httpx` for `TestClient`; kept `httpx` for Day 1 and noted it for later.

## One question I still have
- _Add your own question here._

## Tomorrow's task
- Day 2: build POST /v1/chat/completions that forwards to Groq.
