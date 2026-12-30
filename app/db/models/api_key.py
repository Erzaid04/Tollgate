"""ApiKey model — stores hashed gateway API keys.

The plaintext key is NEVER stored here; only the SHA-256 hash and the first
8 characters (key_prefix) for display purposes.
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Numeric, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Human-readable label for the key (e.g. "ci-runner", "my-app").
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # First 8 characters of the plaintext key — shown in the dashboard for
    # identification without revealing the secret.
    key_prefix: Mapped[str] = mapped_column(String(8), nullable=False)
    # SHA-256 hex digest of the full plaintext key.  Unique so lookups are fast
    # and duplicate keys are impossible.
    key_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Optional per-key rate limit; None means "use the global default".
    rate_limit_per_minute: Mapped[int | None] = mapped_column(nullable=True)
    # Optional monthly spend cap in USD (NUMERIC for exact decimal arithmetic).
    monthly_budget_usd: Mapped[float | None] = mapped_column(
        Numeric(10, 4), nullable=True
    )
    # Timestamps — stored as UTC, timezone-aware.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Column-level index declared above on key_hash; table-level index below.
    __table_args__ = (Index("ix_api_keys_is_active", "is_active"),)
