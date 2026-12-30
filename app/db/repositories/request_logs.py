"""Repository functions for the request_logs table.

No business logic here — only raw database writes.
Token/cost calculation belongs in the service layer (Week 5).
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.request_log import RequestLog


async def create_request_log(
    session: AsyncSession,
    *,
    request_id: str,
    provider: str,
    model: str,
    endpoint: str,
    status_code: int,
    latency_ms: float,
    api_key_id: uuid.UUID | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    total_tokens: int | None = None,
    cost_usd: float | None = None,
    cache_hit: bool = False,
    stream: bool = False,
    error_type: str | None = None,
) -> RequestLog:
    """Insert a new RequestLog row and return it."""
    record = RequestLog(
        request_id=request_id,
        api_key_id=api_key_id,
        provider=provider,
        model=model,
        endpoint=endpoint,
        status_code=status_code,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        cost_usd=cost_usd,
        cache_hit=cache_hit,
        stream=stream,
        error_type=error_type,
    )
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return record
