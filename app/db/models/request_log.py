"""RequestLog model — one row per proxied LLM request.

Prompt text and response text are intentionally NOT stored here.
See ADR-012 in docs/decisions.md for the privacy and storage-cost reasoning.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RequestLog(Base):
    __tablename__ = "request_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Correlates with the X-Request-ID header; useful for joining logs.
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # Nullable: requests before auth is wired up won't have a key yet.
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("api_keys.id", ondelete="SET NULL"),
        nullable=True,
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    # The endpoint path, e.g. "/v1/chat/completions".
    endpoint: Mapped[str] = mapped_column(String(128), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    # Wall-clock latency from request receipt to first byte (or full response).
    latency_ms: Mapped[float] = mapped_column(nullable=False)
    # Token counts — nullable because streaming responses don't always return usage.
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Calculated cost in USD; NUMERIC for exact decimal arithmetic.
    cost_usd: Mapped[float | None] = mapped_column(Numeric(10, 6), nullable=True)
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    stream: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Short error class name when the request failed (e.g. "ProviderError").
    error_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        # Fast range queries: "show me all logs from today"
        Index("ix_request_logs_created_at", "created_at"),
        # Fast per-key usage reports: "show me logs for key X in date range"
        Index("ix_request_logs_api_key_id_created_at", "api_key_id", "created_at"),
        # Fast lookup by correlation ID across logs and traces
        Index("ix_request_logs_request_id", "request_id"),
    )
