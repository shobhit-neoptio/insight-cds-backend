"""Assessment infrastructure — SQLAlchemy models for shared + tenant tables."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from neoptio.infrastructure.persistence.base_model import SharedBase, TenantBase, TimestampMixin


class ClinicalModelVersionModel(SharedBase, TimestampMixin):
    __tablename__ = "clinical_model_versions"
    __table_args__ = (
        UniqueConstraint("model_id", "version", name="uq_clinical_model_versions_model_id_version"),
    )

    model_id: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft")
    questions_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    algorithms_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    enumerations_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[str | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    modules: Mapped[list[ClinicalModuleModel]] = relationship(
        back_populates="model_version", cascade="all, delete-orphan"
    )
    enumerations: Mapped[list[ClinicalEnumerationModel]] = relationship(
        back_populates="model_version", cascade="all, delete-orphan"
    )
    algorithms: Mapped[list[ClinicalAlgorithmModel]] = relationship(
        back_populates="model_version", cascade="all, delete-orphan"
    )
    findings: Mapped[list[ClinicalFindingModel]] = relationship(
        back_populates="model_version", cascade="all, delete-orphan"
    )
    finding_relationships: Mapped[list[ClinicalFindingRelationshipModel]] = relationship(
        back_populates="model_version", cascade="all, delete-orphan"
    )
    signals: Mapped[list[ClinicalSignalModel]] = relationship(
        back_populates="model_version", cascade="all, delete-orphan"
    )


class ClinicalModuleModel(SharedBase):
    __tablename__ = "clinical_modules"
    __table_args__ = (
        UniqueConstraint(
            "model_version_id", "module_code", name="uq_clinical_modules_version_code"
        ),
    )

    model_version_id: Mapped[str] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shared.clinical_model_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    module_code: Mapped[str] = mapped_column(Text, nullable=False)
    module_type: Mapped[str] = mapped_column(Text, nullable=False, default="assessment")
    is_user_assignable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    client_friendly_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    estimated_duration: Mapped[str | None] = mapped_column(Text, nullable=True)

    model_version: Mapped[ClinicalModelVersionModel] = relationship(back_populates="modules")
    assessments: Mapped[list[ClinicalAssessmentModel]] = relationship(
        back_populates="module", cascade="all, delete-orphan"
    )


class ClinicalAssessmentModel(SharedBase):
    __tablename__ = "clinical_assessments"
    __table_args__ = (
        UniqueConstraint(
            "module_id", "assessment_code", name="uq_clinical_assessments_module_code"
        ),
    )

    module_id: Mapped[str] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shared.clinical_modules.id", ondelete="CASCADE"),
        nullable=False,
    )
    assessment_code: Mapped[str] = mapped_column(Text, nullable=False)
    level: Mapped[str] = mapped_column(Text, nullable=False)
    is_user_assignable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    client_friendly_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    estimated_duration: Mapped[str | None] = mapped_column(Text, nullable=True)
    question_graph: Mapped[dict] = mapped_column(JSONB, nullable=False)

    module: Mapped[ClinicalModuleModel] = relationship(back_populates="assessments")


class ClinicalEnumerationModel(SharedBase):
    __tablename__ = "clinical_enumerations"
    __table_args__ = (
        UniqueConstraint(
            "model_version_id",
            "enumeration_type",
            "language_code",
            "seq",
            name="uq_clinical_enumerations_type_lang_seq",
        ),
    )

    model_version_id: Mapped[str] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shared.clinical_model_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    enumeration_type: Mapped[str] = mapped_column(Text, nullable=False)
    language_code: Mapped[str] = mapped_column(Text, nullable=False, default="en_CA")
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    derived_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)

    model_version: Mapped[ClinicalModelVersionModel] = relationship(
        back_populates="enumerations"
    )


class ClinicalAlgorithmModel(SharedBase):
    __tablename__ = "clinical_algorithms"
    __table_args__ = (
        UniqueConstraint(
            "model_version_id", "algorithm_id", name="uq_clinical_algorithms_version_algo"
        ),
    )

    model_version_id: Mapped[str] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shared.clinical_model_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    algorithm_id: Mapped[str] = mapped_column(Text, nullable=False)
    event: Mapped[str] = mapped_column(Text, nullable=False)
    assessment_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    finding_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[int | None] = mapped_column(Integer, nullable=True)
    algorithm: Mapped[dict] = mapped_column(JSONB, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    change_control: Mapped[str | None] = mapped_column(Text, nullable=True)

    model_version: Mapped[ClinicalModelVersionModel] = relationship(back_populates="algorithms")


class ClinicalFindingModel(SharedBase):
    __tablename__ = "clinical_findings"
    __table_args__ = (
        UniqueConstraint(
            "model_version_id", "finding_code", name="uq_clinical_findings_version_code"
        ),
    )

    model_version_id: Mapped[str] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shared.clinical_model_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    finding_code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    dsm5tr_disorder_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_friendly_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    icd10_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)

    model_version: Mapped[ClinicalModelVersionModel] = relationship(back_populates="findings")


class ClinicalFindingRelationshipModel(SharedBase):
    __tablename__ = "clinical_finding_relationships"
    __table_args__ = (
        UniqueConstraint(
            "model_version_id",
            "source_finding_code",
            "target_finding_code",
            name="uq_clinical_finding_rels_src_tgt",
        ),
    )

    model_version_id: Mapped[str] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shared.clinical_model_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_finding_code: Mapped[str] = mapped_column(Text, nullable=False)
    target_finding_code: Mapped[str] = mapped_column(Text, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    relationship_type_code: Mapped[str] = mapped_column(Text, nullable=False)
    descriptor: Mapped[str | None] = mapped_column(Text, nullable=True)

    model_version: Mapped[ClinicalModelVersionModel] = relationship(
        back_populates="finding_relationships"
    )


class ClinicalSignalModel(SharedBase):
    """A version-scoped CDS ontology signal (SIG_*).

    Signals are a parallel semantic layer alongside findings: deterministic
    flags fired by specific patient answers to specific questions, used for
    summaries, surveillance and analytics. They are NOT part of the
    diagnostic chain (Question → Criterion → Finding).
    """

    __tablename__ = "clinical_signals"
    __table_args__ = (
        UniqueConstraint(
            "model_version_id", "signal_code", name="uq_clinical_signals_version_code"
        ),
        Index("ix_clinical_signals_model_version_id", "model_version_id"),
    )

    model_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shared.clinical_model_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    signal_code: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    display_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    replaces: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)

    model_version: Mapped[ClinicalModelVersionModel] = relationship(
        back_populates="signals"
    )


# ── Tenant-scoped screening tables ─────────────────────────────────────


class ScreeningSessionModel(TenantBase, TimestampMixin):
    __tablename__ = "screening_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('assigned', 'in_progress', 'completed', 'interrupted', 'abandoned')",
            name="ck_screening_sessions_status",
        ),
        Index("ix_screening_sessions_token", "token", unique=True),
        Index("ix_screening_sessions_task_id", "task_id"),
    )

    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=False)
    model_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    assessment_code: Mapped[str] = mapped_column(Text, nullable=False)
    token: Mapped[str] = mapped_column(Text, nullable=False)
    assigned_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    parent_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("screening_sessions.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="assigned")
    current_node_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    answered_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    responses: Mapped[list[ScreeningResponseModel]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )
    result: Mapped[ScreeningResultModel | None] = relationship(
        back_populates="session", uselist=False, cascade="all, delete-orphan"
    )


class ScreeningResponseModel(TenantBase):
    __tablename__ = "screening_responses"
    __table_args__ = (
        UniqueConstraint("session_id", "node_id", name="uq_screening_responses_session_node"),
        Index("ix_screening_responses_session_id", "session_id"),
    )

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("screening_sessions.id"), nullable=False
    )
    node_id: Mapped[str] = mapped_column(Text, nullable=False)
    fact_id: Mapped[str] = mapped_column(Text, nullable=False)
    fact_group: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_type: Mapped[str] = mapped_column(String(20), nullable=False)
    response_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_derived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    derived_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    responded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    session: Mapped[ScreeningSessionModel] = relationship(back_populates="responses")


class ScreeningResultModel(TenantBase):
    __tablename__ = "screening_results"
    __table_args__ = (
        UniqueConstraint("session_id", name="uq_screening_results_session"),
    )

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("screening_sessions.id"), nullable=False
    )
    evaluations: Mapped[dict] = mapped_column(JSONB, nullable=False)
    findings_positive: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    assessments_recommended: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    report: Mapped[dict] = mapped_column(JSONB, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    session: Mapped[ScreeningSessionModel] = relationship(back_populates="result")


# ── Tenant-scoped assessment queue tables ─────────────────────────────


class AssessmentQueueModel(TenantBase, TimestampMixin):
    __tablename__ = "assessment_queues"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'completed', 'cancelled')",
            name="ck_assessment_queues_status",
        ),
        Index("ix_assessment_queues_token", "token", unique=True),
        Index("ix_assessment_queues_patient_id", "patient_id"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("patients.id"), nullable=False
    )
    episode_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("episodes.id"), nullable=False
    )
    token: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    items: Mapped[list[AssessmentQueueItemModel]] = relationship(
        back_populates="queue",
        cascade="all, delete-orphan",
        order_by="AssessmentQueueItemModel.position",
    )


class AssessmentQueueItemModel(TenantBase, TimestampMixin):
    __tablename__ = "assessment_queue_items"
    __table_args__ = (
        UniqueConstraint("session_id", name="uq_assessment_queue_items_session_id"),
        UniqueConstraint(
            "queue_id", "position", name="uq_assessment_queue_items_queue_position"
        ),
        CheckConstraint(
            "source IN ('manual', 'auto_recommended')",
            name="ck_assessment_queue_items_source",
        ),
        Index("ix_assessment_queue_items_queue_id", "queue_id", "position"),
    )

    queue_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assessment_queues.id"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("screening_sessions.id"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)

    queue: Mapped[AssessmentQueueModel] = relationship(back_populates="items")
    session: Mapped[ScreeningSessionModel] = relationship()
