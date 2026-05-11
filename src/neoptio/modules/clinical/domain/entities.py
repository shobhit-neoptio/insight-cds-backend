"""Clinical domain entities — pure Python, no framework dependencies."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from neoptio.modules.clinical.domain.enums import (
    AccessModel,
    CarePlanStatus,
    CareTeamStatus,
    DataClassification,
    DocumentStatus,
    DocumentType,
    EpisodeStatus,
    PatientStatus,
    RegistrationStatus,
    TaskPriority,
    TaskStatus,
)
from neoptio.shared_kernel.entity import BaseEntity, BaseRecord


@dataclass
class Patient(BaseEntity):
    account_id: uuid.UUID | None = None
    first_name: str = ""
    last_name: str = ""
    middle_name: str | None = None
    date_of_birth: datetime | None = None
    sex: str | None = None
    gender_identity: str | None = None
    email: str | None = None
    phone: str | None = None
    language_preference: str = "en"
    status: PatientStatus = PatientStatus.ACTIVE
    is_deceased: bool = False
    deceased_at: datetime | None = None
    registration_status: RegistrationStatus = RegistrationStatus.UNREGISTERED
    data_classification: DataClassification = DataClassification.PRODUCTION
    created_by: uuid.UUID = field(default_factory=uuid.uuid4)
    deleted_at: datetime | None = None

    @property
    def full_name(self) -> str:
        parts = [self.first_name, self.middle_name, self.last_name]
        return " ".join(p for p in parts if p)

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None


@dataclass
class PatientIdentifier(BaseEntity):
    patient_id: uuid.UUID = field(default_factory=uuid.uuid4)
    identifier_type_id: uuid.UUID = field(default_factory=uuid.uuid4)
    value: str = ""


@dataclass
class CarePlan(BaseEntity):
    """Central clinical entity — the patient-condition document."""

    patient_id: uuid.UUID = field(default_factory=uuid.uuid4)
    title: str = ""
    description: dict | None = None
    primary_condition: str | None = None
    severity: str | None = None
    vignette: bool = False
    status: CarePlanStatus = CarePlanStatus.DRAFT
    period_start: datetime | None = None
    period_end: datetime | None = None
    medical_history: dict = field(default_factory=dict)
    presenting_complaint: dict = field(default_factory=dict)
    risk_factors: dict = field(default_factory=dict)
    treatment_goals: list = field(default_factory=list)
    medications: list = field(default_factory=list)
    allergies: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    created_by: uuid.UUID = field(default_factory=uuid.uuid4)
    deleted_at: datetime | None = None

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None


@dataclass
class Episode(BaseEntity):
    care_plan_id: uuid.UUID = field(default_factory=uuid.uuid4)
    title: str | None = None
    description: str | None = None
    status: EpisodeStatus = EpisodeStatus.ACTIVE
    period_start: datetime | None = None
    period_end: datetime | None = None
    created_by: uuid.UUID = field(default_factory=uuid.uuid4)
    deleted_at: datetime | None = None

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None


@dataclass
class Task(BaseEntity):
    """Activity within an episode — assessments, sessions, exercises, homework."""

    episode_id: uuid.UUID = field(default_factory=uuid.uuid4)
    task_type: str = "general"
    title: str = ""
    description: str | None = None
    notes: str | None = None
    status: TaskStatus = TaskStatus.DRAFT
    priority: TaskPriority = TaskPriority.ROUTINE
    assigned_to: uuid.UUID | None = None
    assessment_instance_id: uuid.UUID | None = None
    scheduled_at: datetime | None = None
    started_at: datetime | None = None
    due_at: datetime | None = None
    completed_at: datetime | None = None
    created_by: uuid.UUID = field(default_factory=uuid.uuid4)
    deleted_at: datetime | None = None

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None


@dataclass
class CareTeam(BaseEntity):
    care_plan_id: uuid.UUID = field(default_factory=uuid.uuid4)
    name: str = ""
    status: CareTeamStatus = CareTeamStatus.ACTIVE
    managing_provider_id: uuid.UUID = field(default_factory=uuid.uuid4)
    period_start: datetime | None = None
    period_end: datetime | None = None
    created_by: uuid.UUID = field(default_factory=uuid.uuid4)


@dataclass
class CareTeamMember(BaseRecord):
    care_team_id: uuid.UUID = field(default_factory=uuid.uuid4)
    provider_id: uuid.UUID = field(default_factory=uuid.uuid4)
    role_in_team: str | None = None
    is_lead: bool = False
    responsibility: str | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None
    added_by: uuid.UUID = field(default_factory=uuid.uuid4)
    added_at: datetime | None = None


@dataclass
class Document(BaseEntity):
    patient_id: uuid.UUID = field(default_factory=uuid.uuid4)
    care_plan_id: uuid.UUID | None = None
    filename: str = ""
    file_type: str = ""
    storage_path: str = ""
    document_hash: str | None = None
    document_type: DocumentType = DocumentType.CLINICAL_RECORD
    status: DocumentStatus = DocumentStatus.PENDING
    document_source: str = "upload"
    uploaded_by: uuid.UUID = field(default_factory=uuid.uuid4)
    uploaded_at: datetime | None = None
    archived_at: datetime | None = None
    archived_by: uuid.UUID | None = None


@dataclass
class CarePlanAccessPolicy(BaseEntity):
    care_plan_id: uuid.UUID | None = None
    access_model: AccessModel = AccessModel.ORG_WIDE
    break_glass_enabled: bool = True
    require_reason: bool = True
    break_glass_duration_hours: int = 24
    notify_patient: bool = False
    allow_revoke: bool = True


@dataclass
class BreakGlassGrant(BaseRecord):
    patient_id: uuid.UUID = field(default_factory=uuid.uuid4)
    granted_to_id: uuid.UUID = field(default_factory=uuid.uuid4)
    reason: str = ""
    granted_at: datetime | None = None
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    revoked_by: uuid.UUID | None = None

    @property
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        from datetime import timezone
        return datetime.now(timezone.utc) > self.expires_at

    @property
    def is_revoked(self) -> bool:
        return self.revoked_at is not None

    @property
    def is_active(self) -> bool:
        return not self.is_expired and not self.is_revoked


@dataclass
class BreakGlassAccessLog(BaseRecord):
    """Session-level tracking of activity during a break-glass grant."""

    grant_id: uuid.UUID = field(default_factory=uuid.uuid4)
    requester_id: uuid.UUID = field(default_factory=uuid.uuid4)
    session_start: datetime | None = None
    session_end: datetime | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    resources_accessed: list = field(default_factory=list)
    access_count: int = 0
    duration_seconds: int | None = None
