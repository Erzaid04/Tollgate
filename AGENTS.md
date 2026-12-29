# AGENTS.md

Rules for any AI agent (or contributor) working in `llm-gateway`.

1. **Scope discipline:** Implement one small feature or deliverable per task. Do not build future features, abstractions, or extra endpoints that were not requested. Respect the IN / OPTIONAL / OUT OF SCOPE boundaries in `docs/roadmap.md`.
2. **Layer convention:** Keep `app/api/` as the routes layer (do not add a nested `app/api/routes/` folder). Keep provider adapters independent from business logic, and add `services/`, `models/`, `repositories/`, or `middleware/` only when the feature needs them.
3. **Explain before coding:** Before each feature, briefly explain the concept and why it is needed in plain language, and list the files to create or modify and each file's responsibility.
4. **Always add tests:** Every new behavior or endpoint ships with Pytest tests (mocked providers — no paid LLM calls) covering the happy path and key edge cases. Never remove tests or weaken assertions to make them pass.
5. **No secrets in code:** Never hardcode API keys, tokens, or passwords. Read configuration through `app/core/config.py` and document new variables in `.env.example`.
6. **Conventional commits & no push:** Use clear conventional commit prefixes (`feat:`, `fix:`, `test:`, `docs:`, `build:`, `chore:`, `refactor:`). Keep commits focused and ordered logically. **Do not push; the user pushes.**
7. **Document design choices & progress:** Log architectural, library, or protocol choices in `docs/decisions.md` (`Context / Decision / Why / Trade-off`). Update dependency files, `README.md`, `docs/architecture.md`, `docs/beginner-guide.md`, and `docs/learning-log/` after each feature.
8. **No invented metrics:** Never invent latency, cost, hit-rate, or resume numbers. Every benchmark number must come from a reproducible script documenting hardware, configuration, and workload.
9. **Verify before finishing:** Run `ruff check .`, `ruff format --check .`, and `pytest`, and report real command output. Never hide or silently work around failures.
