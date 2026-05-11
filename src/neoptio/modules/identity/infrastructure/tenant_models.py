"""Identity infrastructure — tenant-scoped SQLAlchemy models.

Models in this file use TenantBase and live in per-tenant schemas
(tenant_{slug}). They are created automatically by
create_tenant_schema() alongside clinical tables.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from neoptio.infrastructure.persistence.base_model import TenantBase


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TenantAuditLogModel(TenantBase):
    """Org-scoped audit trail stored in tenant_{slug}.audit_log.

    No org_id column — tenant isolation makes it structurally redundant.
    """

    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_tenant_audit_type_created", "event_type", "created_at"),
        Index("ix_tenant_audit_account_created", "account_id", "created_at"),
    )

    account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.accounts.id", use_alter=True), nullable=True
    )
    care_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    patient_visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ip_address: Mapped[str | None] = mapped_column(INET, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
