# AGENTS.md

Rules for any AI agent (or contributor) working in `llm-gateway`.

1. **Scope discipline:** Implement one feature or deliverable per task. Do not build future features, abstractions, or extra endpoints that were not requested.
2. **Explain before coding:** Before each step, briefly explain what you are building and why in plain language.
3. **Always add tests:** Every new behavior or endpoint ships with Pytest tests covering the happy path and key edge cases.
4. **No secrets in code:** Never hardcode API keys, tokens, or passwords. Read configuration through `app/core/config.py` and document new variables in `.env.example`.
5. **Conventional commits:** Use clear conventional commit prefixes (`feat:`, `fix:`, `test:`, `docs:`, `build:`, `chore:`, `refactor:`). Keep commits focused and ordered logically.
6. **Document design choices:** Add or update an entry in `docs/decisions.md` (`Context / Decision / Why / Trade-off`) whenever making an architectural, library, or protocol decision.
7. **Verify before finishing:** Run `ruff check .`, `ruff format --check .`, and `pytest`, and report real command output. Never hide or silently work around failures.
