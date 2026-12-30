"""Key management CLI for llm-gateway.

Run as:  python -m app.cli <command> [options]

Commands
--------
  create-key  --name NAME [--rate-limit N] [--monthly-budget USD]
  list-keys
  revoke-key  --id UUID

The plaintext key is printed ONCE at creation and never stored or logged.
"""

import argparse
import asyncio
import sys
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.security import generate_api_key
from app.db.base import Base  # noqa: F401 — imported to register metadata
from app.db.models.api_key import ApiKey  # noqa: F401
from app.db.repositories.api_keys import (
    create_api_key_record,
)

# ── Database session helper ────────────────────────────────────────────────────


def _get_session_factory() -> async_sessionmaker[AsyncSession]:
    settings = get_settings()
    if not settings.DATABASE_URL:
        print("ERROR: DATABASE_URL is not set. Add it to .env.", file=sys.stderr)
        sys.exit(1)
    engine = create_async_engine(settings.DATABASE_URL)
    return async_sessionmaker(bind=engine, expire_on_commit=False)


# ── Commands ───────────────────────────────────────────────────────────────────


async def cmd_create_key(
    name: str,
    rate_limit: int | None,
    monthly_budget: float | None,
) -> None:
    if not name.strip():
        print("ERROR: --name cannot be empty.", file=sys.stderr)
        sys.exit(1)

    factory = _get_session_factory()
    async with factory() as session:
        plaintext, prefix, digest = generate_api_key()
        await create_api_key_record(
            session,
            name=name.strip(),
            key_prefix=prefix,
            key_hash=digest,
            rate_limit_per_minute=rate_limit,
            monthly_budget_usd=monthly_budget,
        )

    # Print the key ONCE with a prominent warning.
    # After this point the plaintext is not stored anywhere.
    print()
    print("=" * 60)
    print("  API key created successfully.")
    print()
    print(f"  Key:  {plaintext}")
    print()
    print("  !! COPY THIS KEY NOW — it will NOT be shown again. !!")
    print("=" * 60)
    print()


async def cmd_list_keys() -> None:
    factory = _get_session_factory()
    async with factory() as session:
        from sqlalchemy import select

        result = await session.execute(select(ApiKey).order_by(ApiKey.created_at))
        keys = result.scalars().all()

    if not keys:
        print("No API keys found.")
        return

    # Never print key_hash or the full plaintext — prefix only.
    header = (
        f"{'ID':<36}  {'Name':<20}  {'Prefix':<8}  "
        f"{'Active':<6}  {'Created':<20}  Last used"
    )
    print(header)
    print("-" * len(header))
    for k in keys:
        created = k.created_at.strftime("%Y-%m-%d %H:%M") if k.created_at else "-"
        last_used = (
            k.last_used_at.strftime("%Y-%m-%d %H:%M") if k.last_used_at else "never"
        )
        active = "yes" if k.is_active else "no"
        row = (
            f"{str(k.id):<36}  {k.name:<20}  {k.key_prefix:<8}  "
            f"{active:<6}  {created:<20}  {last_used}"
        )
        print(row)


async def cmd_revoke_key(key_id_str: str) -> None:
    try:
        key_id = uuid.UUID(key_id_str)
    except ValueError:
        print(f"ERROR: '{key_id_str}' is not a valid UUID.", file=sys.stderr)
        sys.exit(1)

    factory = _get_session_factory()
    async with factory() as session:
        from sqlalchemy import select

        result = await session.execute(select(ApiKey).where(ApiKey.id == key_id))
        record = result.scalar_one_or_none()

        if record is None:
            print(f"ERROR: No key found with id={key_id_str}.", file=sys.stderr)
            sys.exit(1)

        if record.revoked_at is not None:
            print(f"Key '{record.name}' (id={key_id_str}) is already revoked.")
            return

        record.is_active = False
        record.revoked_at = datetime.now(UTC)
        session.add(record)
        await session.commit()

    print(f"Key '{record.name}' (id={key_id_str}) has been revoked.")


# ── Argument parser ────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="llm-gateway key management CLI",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.required = True

    # create-key
    p_create = sub.add_parser("create-key", help="Generate and store a new API key")
    p_create.add_argument(
        "--name", required=True, help="Human-readable label for the key"
    )
    p_create.add_argument(
        "--rate-limit",
        type=int,
        default=None,
        metavar="N",
        help="Max requests per minute (omit to use the global default)",
    )
    p_create.add_argument(
        "--monthly-budget",
        type=float,
        default=None,
        metavar="USD",
        help="Monthly spend cap in USD (omit for unlimited)",
    )

    # list-keys
    sub.add_parser("list-keys", help="List all API keys (never shows the full key)")

    # revoke-key
    p_revoke = sub.add_parser("revoke-key", help="Revoke an API key by its UUID")
    p_revoke.add_argument(
        "--id", required=True, dest="key_id", help="UUID of the key to revoke"
    )

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "create-key":
        asyncio.run(cmd_create_key(args.name, args.rate_limit, args.monthly_budget))
    elif args.command == "list-keys":
        asyncio.run(cmd_list_keys())
    elif args.command == "revoke-key":
        asyncio.run(cmd_revoke_key(args.key_id))


if __name__ == "__main__":
    main()
