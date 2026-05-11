"""Governance infrastructure — SQLAlchemy models for report template management."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from neoptio.infrastructure.persistence.base_model import SharedBase, TimestampMixin


class ReportTemplateModel(SharedBase, TimestampMixin):
    __tablename__ = "report_templates"
    __table_args__ = (
        UniqueConstraint("code", name="uq_report_templates_code"),
    )

    code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # DEPRECATED: kept for legacy Studio template list views. The "active"
    # version is now derived on read from the version list (see
    # `neoptio.modules.governance.api.routes._derive_active_version`); the
    # lifecycle handlers no longer write to this column. Slated for removal
    # in Phase 5 alongside the legacy template views.
    active_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    versions: Mapped[list[ReportTemplateVersionModel]] = relationship(
        back_populates="template",
        cascade="all, delete-orphan",
        order_by="ReportTemplateVersionModel.version_number.desc()",
    )


class ReportTemplateVersionModel(SharedBase, TimestampMixin):
    __tablename__ = "report_template_versions"
    __table_args__ = (
        UniqueConstraint(
            "template_id", "version", name="uq_report_template_versions_template_version"
        ),
        UniqueConstraint(
            "template_id", "version_number", name="uq_rtv_template_version_number"
        ),
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'approved', 'retired')",
            name="valid_status",
        ),
        CheckConstraint(
            "scope IN ('system', 'org')",
            name="scope_valid",
        ),
        CheckConstraint(
            "(scope = 'system' AND org_id IS NULL) OR (scope = 'org' AND org_id IS NOT NULL)",
            name="org_scope",
        ),
    )

    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shared.report_templates.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[str] = mapped_column(Text, nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)

    template_type: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(Text, nullable=True)

    # DEPRECATED legacy content fields. They predate the v1 Reporting
    # presentation contract (`config_json` + `TemplateConfig`) and are kept
    # only so the legacy Studio template views keep working. The renderer
    # never reads them. They will be dropped in a Phase-5 migration once
    # those views are retired.
    content_type: Mapped[str] = mapped_column(Text, nullable=False, default="jinja2")
    content_html: Mapped[str | None] = mapped_column(Text, nullable=True)
    theme_name: Mapped[str | None] = mapped_column(Text, nullable=True, default="default")
    sections_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    bindings_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Layer-4 presentation config (Reporting module v1) + scoping
    scope: Mapped[str] = mapped_column(Text, nullable=False, default="system")
    org_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    config_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    preview_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft")

    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    template: Mapped[ReportTemplateModel] = relationship(back_populates="versions")
