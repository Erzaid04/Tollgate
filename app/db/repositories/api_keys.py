"""Repository functions for the api_keys table.

No business logic here — only raw database reads and writes.
Callers (services, CLI scripts) own the business rules.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.api_key import ApiKey


async def create_api_key_record(
    session: AsyncSession,
    *,
    name: str,
    key_prefix: str,
    key_hash: str,
    rate_limit_per_minute: int | None = None,
    monthly_budget_usd: float | None = None,
) -> ApiKey:
    """Insert a new ApiKey row and return it.

    The caller must have already hashed the plaintext key.
    The plaintext key is not accepted here deliberately.
    """
    record = ApiKey(
        name=name,
        key_prefix=key_prefix,
        key_hash=key_hash,
        rate_limit_per_minute=rate_limit_per_minute,
        monthly_budget_usd=monthly_budget_usd,
    )
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return record


async def get_api_key_by_hash(
    session: AsyncSession,
    key_hash: str,
) -> ApiKey | None:
    """Return the ApiKey row matching key_hash, or None if not found."""
    result = await session.execute(select(ApiKey).where(ApiKey.key_hash == key_hash))
    return result.scalar_one_or_none()
