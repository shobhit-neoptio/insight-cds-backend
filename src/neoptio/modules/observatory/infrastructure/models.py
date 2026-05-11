"""Observatory infrastructure — SQLAlchemy models for analytics tables (tenant-scoped)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from neoptio.infrastructure.persistence.base_model import TenantBase, TimestampMixin


class AnalyticsSnapshotModel(TenantBase, TimestampMixin):
    __tablename__ = "analytics_snapshots"

    model_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    time_window_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    time_window_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    patient_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    signal_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    finding_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    comorbidity_results: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    signal_analysis_results: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    profiling_results: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    patient_vectors: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
