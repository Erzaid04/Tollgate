"""FastAPI dependencies shared across routes.

Currently provides:
  get_authenticated_key — validates a Bearer API key and returns the ApiKey record.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_api_key
from app.db.engine import get_session
from app.db.models.api_key import ApiKey
from app.db.repositories.api_keys import get_api_key_by_hash

logger = logging.getLogger(__name__)

# Generic message used for every 401 — never leak which condition failed.
_AUTH_ERROR_MSG = "Invalid or missing API key."

# Throttle last_used_at writes: only update if the gap since the last write
# is larger than this, to avoid one DB write per request.
_LAST_USED_UPDATE_INTERVAL = timedelta(minutes=1)


def _extract_bearer_token(request: Request) -> str | None:
    """Return the raw token from 'Authorization: Bearer <token>', or None.

    Returns None for a missing header, wrong scheme, or malformed value.
    """
    header = request.headers.get("Authorization")
    if not header:
        return None
    parts = header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token if token else None


def _auth_401() -> HTTPException:
    """Build a 401 HTTPException with the WWW-Authenticate header."""
    return HTTPException(
        status_code=401,
        detail=_AUTH_ERROR_MSG,
        # RFC 7235: 401 responses MUST include WWW-Authenticate.
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_authenticated_key(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ApiKey:
    """Dependency: validate the Bearer token and return the active ApiKey record.

    Raises:
      401 — missing header, wrong scheme, unknown key, inactive key, revoked key.
            Always uses the same generic message so attackers can't enumerate keys.
      503 — database is unreachable.

    The raw token and its hash are NEVER logged.
    """
    token = _extract_bearer_token(request)
    if token is None:
        logger.info("Auth rejected: missing or malformed Authorization header")
        raise _auth_401()

    # Hash the incoming token and look it up — never compare plaintexts.
    try:
        key_hash = hash_api_key(token)
        record = await get_api_key_by_hash(session, key_hash)
    except SQLAlchemyError as exc:
        # Database is down — return 503, not 500 with a stack trace.
        logger.error("Database error during auth lookup: %s", exc.__class__.__name__)
        raise HTTPException(
            status_code=503,
            detail="Service temporarily unavailable. Please retry shortly.",
            headers={"Retry-After": "10"},
        ) from exc

    if record is None:
        logger.info("Auth rejected: key hash not found in database")
        raise _auth_401()

    if record.revoked_at is not None:
        logger.info("Auth rejected: key id=%s is revoked", record.id)
        raise _auth_401()

    if not record.is_active:
        logger.info("Auth rejected: key id=%s is inactive", record.id)
        raise _auth_401()

    # Update last_used_at at most once per minute to avoid a DB write per request.
    now = datetime.now(UTC)
    should_update = record.last_used_at is None or (
        now - record.last_used_at.replace(tzinfo=UTC) > _LAST_USED_UPDATE_INTERVAL
    )
    if should_update:
        try:
            record.last_used_at = now
            session.add(record)
            await session.commit()
            await session.refresh(record)
        except SQLAlchemyError as exc:
            # Non-fatal: log and continue — the request itself is authenticated.
            logger.warning(
                "Failed to update last_used_at for key id=%s: %s",
                record.id,
                exc.__class__.__name__,
            )
            await session.rollback()

    return record
