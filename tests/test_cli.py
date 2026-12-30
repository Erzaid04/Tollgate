"""CLI tests.

Uses an in-memory SQLite database via the db_session fixture from conftest.
No real Postgres or Docker needed.  No real LLM calls.
"""

import uuid
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli import cmd_create_key, cmd_list_keys, cmd_revoke_key
from app.core.security import generate_api_key, hash_api_key
from app.db.repositories.api_keys import create_api_key_record, get_api_key_by_hash

# ── Helper: wire CLI commands to the in-memory test DB ────────────────────────


def _patch_factory(db_session: AsyncSession):  # type: ignore[no-untyped-def]
    """Return a context manager that makes CLI commands use db_session."""

    class _FakeFactory:
        def __call__(self):  # type: ignore[no-untyped-def]
            return db_session

        def __aenter__(self):  # type: ignore[no-untyped-def]
            return db_session.__aenter__()

        def __aexit__(self, *a):  # type: ignore[no-untyped-def]
            return db_session.__aexit__(*a)

    return patch("app.cli._get_session_factory", return_value=_FakeFactory())


# ── create-key ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_create_key_prints_plaintext_once(
    db_session: AsyncSession, capsys: pytest.CaptureFixture
) -> None:
    with _patch_factory(db_session):
        await cmd_create_key("my-app", None, None)

    captured = capsys.readouterr()
    # Key starts with "tg_"
    assert "tg_" in captured.out
    # Warning text is present
    assert "COPY" in captured.out or "again" in captured.out


@pytest.mark.asyncio
async def test_create_key_stores_hash_not_plaintext(
    db_session: AsyncSession, capsys: pytest.CaptureFixture
) -> None:
    with _patch_factory(db_session):
        await cmd_create_key("hash-check", None, None)

    captured = capsys.readouterr()
    # Extract the key from stdout (line containing "tg_")
    key_line = next(line for line in captured.out.splitlines() if "tg_" in line)
    plaintext = key_line.strip().split()[-1]  # last token on the line

    # Look up by hash — should exist
    record = await get_api_key_by_hash(db_session, hash_api_key(plaintext))
    assert record is not None, "Record not found by hash"
    assert record.name == "hash-check"

    # Ensure plaintext is NOT stored in the record
    assert plaintext not in str(record.__dict__)
    # key_hash must be the SHA-256 hex of the plaintext
    assert record.key_hash == hash_api_key(plaintext)


@pytest.mark.asyncio
async def test_create_key_with_limits(
    db_session: AsyncSession, capsys: pytest.CaptureFixture
) -> None:
    with _patch_factory(db_session):
        await cmd_create_key("limited", rate_limit=30, monthly_budget=5.0)

    captured = capsys.readouterr()
    key_line = next(line for line in captured.out.splitlines() if "tg_" in line)
    plaintext = key_line.strip().split()[-1]

    record = await get_api_key_by_hash(db_session, hash_api_key(plaintext))
    assert record is not None
    assert record.rate_limit_per_minute == 30
    assert float(record.monthly_budget_usd) == pytest.approx(5.0)


# ── list-keys ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_list_keys_never_shows_hash(
    db_session: AsyncSession, capsys: pytest.CaptureFixture
) -> None:
    _, prefix, digest = generate_api_key()
    await create_api_key_record(
        db_session, name="visible", key_prefix=prefix, key_hash=digest
    )

    with _patch_factory(db_session):
        await cmd_list_keys()

    captured = capsys.readouterr()
    assert digest not in captured.out, "Full hash must never appear in list-keys output"
    assert "visible" in captured.out
    assert prefix in captured.out


@pytest.mark.asyncio
async def test_list_keys_empty(
    db_session: AsyncSession, capsys: pytest.CaptureFixture
) -> None:
    with _patch_factory(db_session):
        await cmd_list_keys()

    captured = capsys.readouterr()
    assert "No API keys" in captured.out


# ── revoke-key ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_revoke_key_sets_revoked_at(
    db_session: AsyncSession, capsys: pytest.CaptureFixture
) -> None:
    _, prefix, digest = generate_api_key()
    record = await create_api_key_record(
        db_session, name="to-revoke", key_prefix=prefix, key_hash=digest
    )
    assert record.revoked_at is None
    record_id = record.id

    with _patch_factory(db_session):
        await cmd_revoke_key(str(record_id))

    # Re-query so we get the committed state, not a detached instance.
    from sqlalchemy import select

    result = await db_session.execute(
        select(type(record)).where(type(record).id == record_id)
    )
    updated = result.scalar_one()
    assert updated.revoked_at is not None
    assert updated.is_active is False
    assert "revoked" in capsys.readouterr().out.lower()


@pytest.mark.asyncio
async def test_revoke_key_then_auth_rejected(db_session: AsyncSession) -> None:
    """After revocation the key must be rejected by the auth dependency."""
    from fastapi.testclient import TestClient

    from app.db.engine import get_session
    from app.main import create_app

    plaintext, prefix, digest = generate_api_key()
    record = await create_api_key_record(
        db_session, name="pre-revoke", key_prefix=prefix, key_hash=digest
    )
    record_id = record.id

    # Revoke it via CLI command
    with _patch_factory(db_session):
        await cmd_revoke_key(str(record_id))

    # Re-query to verify revocation committed
    from sqlalchemy import select

    from app.db.models.api_key import ApiKey as _ApiKey

    result = await db_session.execute(select(_ApiKey).where(_ApiKey.id == record_id))
    updated = result.scalar_one()
    assert updated.revoked_at is not None

    # Now try to use the key — should get 401
    async def _override():  # type: ignore[return]
        yield db_session

    app = create_app()
    app.dependency_overrides[get_session] = _override
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(
            "/v1/models", headers={"Authorization": f"Bearer {plaintext}"}
        )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_revoke_nonexistent_key_exits_nonzero(
    db_session: AsyncSession,
) -> None:
    with _patch_factory(db_session), pytest.raises(SystemExit) as exc_info:
        await cmd_revoke_key(str(uuid.uuid4()))
    assert exc_info.value.code != 0


def test_revoke_invalid_uuid_exits_nonzero() -> None:
    with pytest.raises(SystemExit) as exc_info:
        # asyncio.run is not needed — uuid validation fails synchronously
        import asyncio

        asyncio.run(cmd_revoke_key("not-a-uuid"))
    assert exc_info.value.code != 0


# ── Argument parsing — bad args exit non-zero ──────────────────────────────────


def test_create_key_missing_name_exits_nonzero() -> None:
    """argparse prints an error and exits 2 when a required arg is missing."""
    from app.cli import build_parser

    parser = build_parser()
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["create-key"])  # missing --name
    assert exc_info.value.code != 0


def test_unknown_command_exits_nonzero() -> None:
    from app.cli import build_parser

    parser = build_parser()
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["not-a-command"])
    assert exc_info.value.code != 0


def test_revoke_key_missing_id_exits_nonzero() -> None:
    from app.cli import build_parser

    parser = build_parser()
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["revoke-key"])  # missing --id
    assert exc_info.value.code != 0
