"""Calibration Bay tables: experiments and their runs. Same fields the SQLite store had."""

from __future__ import annotations

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from memory.models.base import Base


class CalibrationExperiment(Base):
    __tablename__ = "prompt_calibration_experiments"

    id = Column(String(64), primary_key=True)
    # The number people see ("Experiment 12"); never reused.
    number = Column(Integer, nullable=False, unique=True)

    # Who started it. Optional: experiments from before roles existed have no owner.
    user_id = Column(String(64), ForeignKey("users.id"), nullable=True, index=True)

    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    status = Column(String(32), nullable=False)
    settings = Column(JSONB, nullable=False)
    prompt_hash = Column(String(128), nullable=False)
    fixture_hash = Column(String(128), nullable=False)
    summary = Column(JSONB, nullable=False, server_default="{}")

    runs = relationship(
        "CalibrationTest",
        back_populates="experiment",
        order_by="CalibrationTest.run_number",
        cascade="all, delete-orphan",
    )


class CalibrationTest(Base):
    __tablename__ = "prompt_calibration_tests"
    __table_args__ = (
        PrimaryKeyConstraint("experiment_id", "run_number", name="pk_prompt_calibration_tests"),
        Index("idx_prompt_calibration_tests_experiment", "experiment_id"),
    )

    experiment_id = Column(
        String(64), ForeignKey("prompt_calibration_experiments.id", ondelete="CASCADE"), nullable=False
    )
    run_number = Column(Integer, nullable=False)
    status = Column(String(32), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    raw_response = Column(Text, nullable=True)
    evaluation = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)

    experiment = relationship("CalibrationExperiment", back_populates="runs")
