"""Clinical infrastructure — SQLAlchemy models (12 tables in tenant schema)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from neoptio.infrastructure.persistence.base_model import TenantBase, TimestampMixin
from neoptio.modules.clinical.domain.enums import (
    AccessModel,
    CarePlanStatus,
    CareTeamStatus,
    DataClassification,
    DocumentStatus,
    EpisodeStatus,
    PatientStatus,
    RegistrationStatus,
    TaskPriority,
    TaskStatus,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ── Table 1: patients ──


class PatientModel(TenantBase, TimestampMixin):
    __tablename__ = "patients"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in PatientStatus)})",
            name="ck_patients_status",
        ),
        CheckConstraint(
            f"registration_status IN ({', '.join(repr(s.value) for s in RegistrationStatus)})",
            name="ck_patients_registration_status",
        ),
        CheckConstraint(
            f"data_classification IN ({', '.join(repr(s.value) for s in DataClassification)})",
            name="ck_patients_data_classification",
        ),
    )

    account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.accounts.id", use_alter=True), nullable=True
    )
    first_name: Mapped[str] = mapped_column(Text, nullable=False)
    last_name: Mapped[str] = mapped_column(Text, nullable=False)
    middle_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    sex: Mapped[str | None] = mapped_column(String(20), nullable=True)
    gender_identity: Mapped[str | None] = mapped_column(Text, nullable=True)
    email: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    language_preference: Mapped[str] = mapped_column(Text, nullable=False, default="en")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    is_deceased: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deceased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    registration_status: Mapped[str] = mapped_column(String(20), nullable=False, default="unregistered")
    data_classification: Mapped[str] = mapped_column(String(20), nullable=False, default="production")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ── Table 2: patient_identifiers ──


class PatientIdentifierModel(TenantBase, TimestampMixin):
    __tablename__ = "patient_identifiers"
    __table_args__ = (
        UniqueConstraint("patient_id", "identifier_type_id"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("patients.id"), nullable=False
    )
    identifier_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.identifier_types.id", use_alter=True), nullable=False
    )
    value: Mapped[str] = mapped_column(Text, nullable=False)


# ── Table 3: care_plans ──


class CarePlanModel(TenantBase, TimestampMixin):
    __tablename__ = "care_plans"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in CarePlanStatus)})",
            name="ck_care_plans_status",
        ),
        Index("ix_care_plans_patient_id", "patient_id"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("patients.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    primary_condition: Mapped[str | None] = mapped_column(Text, nullable=True)
    vignette: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    severity: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    medical_history: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    presenting_complaint: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    risk_factors: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    treatment_goals: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    medications: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    allergies: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    notes: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ── Table 4: episodes ──


class EpisodeModel(TenantBase, TimestampMixin):
    __tablename__ = "episodes"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in EpisodeStatus)})",
            name="ck_episodes_status",
        ),
        Index("ix_episodes_care_plan_id", "care_plan_id"),
    )

    care_plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("care_plans.id"), nullable=False
    )
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ── Table 5: tasks ──


class TaskModel(TenantBase, TimestampMixin):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in TaskStatus)})",
            name="ck_tasks_status",
        ),
        CheckConstraint(
            f"priority IN ({', '.join(repr(s.value) for s in TaskPriority)})",
            name="ck_tasks_priority",
        ),
        Index("ix_tasks_episode_id", "episode_id"),
        Index("ix_tasks_assigned_to", "assigned_to"),
    )

    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("episodes.id"), nullable=False
    )
    task_type: Mapped[str] = mapped_column(String(50), nullable=False, default="general")
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="routine")
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    assessment_instance_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ── Table 6: care_teams ──


class CareTeamModel(TenantBase, TimestampMixin):
    __tablename__ = "care_teams"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in CareTeamStatus)})",
            name="ck_care_teams_status",
        ),
        Index("ix_care_teams_care_plan_id", "care_plan_id"),
    )

    care_plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("care_plans.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    managing_provider_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)


# ── Table 7: care_team_members ──


class CareTeamMemberModel(TenantBase):
    __tablename__ = "care_team_members"
    __table_args__ = (
        UniqueConstraint("care_team_id", "provider_id"),
    )

    care_team_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("care_teams.id"), nullable=False
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    role_in_team: Mapped[str | None] = mapped_column(String(50), nullable=True)
    is_lead: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    responsibility: Mapped[str | None] = mapped_column(Text, nullable=True)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    added_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


# ── Table 8: documents ──


class DocumentModel(TenantBase, TimestampMixin):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in DocumentStatus)})",
            name="ck_documents_status",
        ),
        Index("ix_documents_patient_id", "patient_id"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("patients.id"), nullable=False
    )
    care_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("care_plans.id"), nullable=True
    )
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str] = mapped_column(String(30), nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    document_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    document_type: Mapped[str] = mapped_column(String(30), nullable=False, default="clinical_record")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    document_source: Mapped[str] = mapped_column(String(20), nullable=False, default="upload")
    uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)


# ── Table 9: care_plan_access_policies ──


class CarePlanAccessPolicyModel(TenantBase, TimestampMixin):
    __tablename__ = "care_plan_access_policies"
    __table_args__ = (
        CheckConstraint(
            f"access_model IN ({', '.join(repr(s.value) for s in AccessModel)})",
            name="ck_care_plan_access_policies_access_model",
        ),
    )

    care_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("care_plans.id"), nullable=True
    )
    access_model: Mapped[str] = mapped_column(String(20), nullable=False, default="org_wide")
    break_glass_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    require_reason: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    break_glass_duration_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    notify_patient: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_revoke: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


# ── Table 10: break_glass_grants ──


class BreakGlassGrantModel(TenantBase):
    __tablename__ = "break_glass_grants"
    __table_args__ = (
        Index("ix_break_glass_grants_patient_id", "patient_id"),
        Index("ix_break_glass_grants_granted_to_id", "granted_to_id"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("patients.id"), nullable=False
    )
    granted_to_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


# ── Table 11: break_glass_access_log ──


class BreakGlassAccessLogModel(TenantBase):
    __tablename__ = "break_glass_access_log"
    __table_args__ = (
        Index("ix_break_glass_access_log_grant_id", "grant_id"),
        Index("ix_break_glass_access_log_requester_id", "requester_id"),
    )

    grant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("break_glass_grants.id"), nullable=False
    )
    requester_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    session_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    session_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(INET, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    resources_accessed: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    access_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
