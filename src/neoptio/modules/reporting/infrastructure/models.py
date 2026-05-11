"""Reporting infrastructure — SQLAlchemy tenant models (reports, report_addendums)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from neoptio.infrastructure.persistence.base_model import TenantBase


class ReportModel(TenantBase):
    """Immutable report row — holds the frozen ReportSnapshot payload."""

    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint(
            "status IN ('issued', 'superseded', 'revoked')",
            name="ck_reports_status",
        ),
        CheckConstraint(
            "issue_trigger IN ('auto', 'manual')",
            name="ck_reports_issue_trigger",
        ),
        Index("ix_reports_patient_id", "patient_id"),
        Index("ix_reports_root_session_id", "root_session_id"),
        Index("ix_reports_episode_id", "episode_id"),
        Index("ix_reports_status", "status"),
    )

    root_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("screening_sessions.id"), nullable=False
    )
    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("patients.id"), nullable=False
    )
    episode_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("episodes.id"), nullable=True
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=False
    )

    status: Mapped[str] = mapped_column(Text, nullable=False, default="issued")
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reports.id"), nullable=True
    )
    supersede_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Soft "stash" toggle, distinct from clinical revocation. Clinicians can
    # archive reports to tidy the default list; archived reports stay
    # intact (PDF / snapshot still resolvable by id) and can be restored
    # at any time. See ADR \u2014 reports.archived_at vs reports.status='revoked'.
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    archived_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    snapshot_schema_version: Mapped[str] = mapped_column(
        Text, nullable=False, default="1"
    )
    integrity_hash: Mapped[str] = mapped_column(Text, nullable=False)

    model_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ontology_version: Mapped[str] = mapped_column(Text, nullable=False)
    run_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)

    issued_by: Mapped[str] = mapped_column(Text, nullable=False, default="system")
    issue_trigger: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    addendums: Mapped[list[ReportAddendumModel]] = relationship(
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="ReportAddendumModel.signed_at",
    )


class ReportAddendumModel(TenantBase):
    """Append-only clinician note attached to a specific report."""

    __tablename__ = "report_addendums"
    __table_args__ = (
        Index("ix_report_addendums_report_id", "report_id"),
    )

    report_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reports.id", ondelete="CASCADE"),
        nullable=False,
    )
    author_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    author_display_name: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    signed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    integrity_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    report: Mapped[ReportModel] = relationship(back_populates="addendums")
