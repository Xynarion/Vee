"""Tracer tables: one row per turn, one row per operation that actually ran."""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from memory.models.base import Base


class TraceTurn(Base):
    __tablename__ = "trace_turns"
    __table_args__ = (Index("idx_trace_turns_user_started", "user_id", "started_at"),)

    id = Column(String(64), primary_key=True)

    user_id = Column(String(64), ForeignKey("users.id"), nullable=False)
    # The message that started the turn.
    message_id = Column(String(64), ForeignKey("messages.id"), nullable=True)

    platform = Column(String(32), nullable=False)
    # A short preview of what the founder said, never the whole message.
    preview = Column(String(160), nullable=False, default="")

    # ok | silent | validation_failed | plan_failed | send_failed | inference_failed | error
    status = Column(String(32), nullable=False)
    # The labelled arrows this turn took, in order.
    path = Column(JSONB, nullable=False, server_default="[]")

    started_at = Column(DateTime(timezone=True), nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    duration_ms = Column(Integer, nullable=True)
    input_tokens = Column(BigInteger, nullable=True)
    output_tokens = Column(BigInteger, nullable=True)
    # NULL when tokens are unknown. Never invented.
    cost_usd = Column(Numeric(14, 8), nullable=True)
    operation_count = Column(Integer, nullable=False, default=0)

    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    operations = relationship(
        "TraceOperation",
        back_populates="turn",
        order_by="TraceOperation.seq",
        cascade="all, delete-orphan",
    )


class TraceOperation(Base):
    __tablename__ = "trace_operations"
    __table_args__ = (UniqueConstraint("turn_id", "seq", name="uq_trace_operations_turn_seq"),)

    id = Column(String(64), primary_key=True)

    turn_id = Column(
        String(64), ForeignKey("trace_turns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq = Column(Integer, nullable=False)

    # mechanics | intelligence
    kind = Column(String(16), nullable=False)
    name = Column(String(64), nullable=False)
    # ok | error
    status = Column(String(16), nullable=False)
    # The label on the arrow into this operation (NULL for the first operation).
    edge_in = Column(String(32), nullable=True)

    started_at = Column(DateTime(timezone=True), nullable=False)
    duration_ms = Column(Integer, nullable=True)

    input = Column(JSONB, nullable=True)
    logs = Column(JSONB, nullable=True)
    output = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)
    # True when input, logs, or output was cut to the size cap.
    truncated = Column(Boolean, nullable=False, default=False)

    # Intelligence operation only.
    input_tokens = Column(BigInteger, nullable=True)
    output_tokens = Column(BigInteger, nullable=True)
    cost_usd = Column(Numeric(14, 8), nullable=True)

    turn = relationship("TraceTurn", back_populates="operations")
