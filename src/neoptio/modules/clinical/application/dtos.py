"""Clinical application DTOs — data transfer between layers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from neoptio.modules.clinical.domain.entities import (
    BreakGlassAccessLog,
    BreakGlassGrant,
    CarePlan,
    CarePlanAccessPolicy,
    CareTeam,
    CareTeamMember,
    Document,
    Episode,
    Patient,
    PatientIdentifier,
    Task,
)


@dataclass
class PatientDTO:
    id: uuid.UUID
    account_id: uuid.UUID | None
    first_name: str
    last_name: str
    middle_name: str | None
    date_of_birth: datetime | None
    sex: str | None
    gender_identity: str | None
    email: str | None
    phone: str | None
    language_preference: str
    status: str
    is_deceased: bool
    registration_status: str
    data_classification: str
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime | None = None

    @classmethod
    def from_entity(cls, e: Patient) -> PatientDTO:
        return cls(
            id=e.id,
            account_id=e.account_id,
            first_name=e.first_name,
            last_name=e.last_name,
            middle_name=e.middle_name,
            date_of_birth=e.date_of_birth,
            sex=e.sex,
            gender_identity=e.gender_identity,
            email=e.email,
            phone=e.phone,
            language_preference=e.language_preference,
            status=e.status.value,
            is_deceased=e.is_deceased,
            registration_status=e.registration_status.value,
            data_classification=e.data_classification.value,
            created_by=e.created_by,
            created_at=e.created_at,
            updated_at=e.updated_at,
        )


@dataclass
class PatientIdentifierDTO:
    id: uuid.UUID
    patient_id: uuid.UUID
    identifier_type_id: uuid.UUID
    value: str

    @classmethod
    def from_entity(cls, e: PatientIdentifier) -> PatientIdentifierDTO:
        return cls(id=e.id, patient_id=e.patient_id, identifier_type_id=e.identifier_type_id, value=e.value)


@dataclass
class CarePlanDTO:
    id: uuid.UUID
    patient_id: uuid.UUID
    title: str
    description: dict | None
    primary_condition: str | None
    severity: str | None
    status: str
    vignette: bool
    period_start: datetime | None
    period_end: datetime | None
    medical_history: dict
    presenting_complaint: dict
    risk_factors: dict
    treatment_goals: list
    medications: list
    allergies: list
    notes: list
    created_by: uuid.UUID
    created_at: datetime

    @classmethod
    def from_entity(cls, e: CarePlan) -> CarePlanDTO:
        return cls(
            id=e.id,
            patient_id=e.patient_id,
            title=e.title,
            description=e.description,
            primary_condition=e.primary_condition,
            severity=e.severity,
            status=e.status.value,
            vignette=e.vignette,
            period_start=e.period_start,
            period_end=e.period_end,
            medical_history=e.medical_history,
            presenting_complaint=e.presenting_complaint,
            risk_factors=e.risk_factors,
            treatment_goals=e.treatment_goals,
            medications=e.medications,
            allergies=e.allergies,
            notes=e.notes,
            created_by=e.created_by,
            created_at=e.created_at,
        )


@dataclass
class EpisodeDTO:
    id: uuid.UUID
    care_plan_id: uuid.UUID
    title: str | None
    description: str | None
    status: str
    period_start: datetime | None
    period_end: datetime | None
    created_by: uuid.UUID
    created_at: datetime

    @classmethod
    def from_entity(cls, e: Episode) -> EpisodeDTO:
        return cls(
            id=e.id,
            care_plan_id=e.care_plan_id,
            title=e.title,
            description=e.description,
            status=e.status.value,
            period_start=e.period_start,
            period_end=e.period_end,
            created_by=e.created_by,
            created_at=e.created_at,
        )


@dataclass
class TaskDTO:
    id: uuid.UUID
    episode_id: uuid.UUID
    task_type: str
    title: str
    description: str | None
    notes: str | None
    status: str
    priority: str
    assigned_to: uuid.UUID | None
    assessment_instance_id: uuid.UUID | None
    scheduled_at: datetime | None
    started_at: datetime | None
    due_at: datetime | None
    completed_at: datetime | None
    created_by: uuid.UUID
    created_at: datetime
    care_plan_id: uuid.UUID | None = None
    patient_id: uuid.UUID | None = None

    @classmethod
    def from_entity(
        cls,
        e: Task,
        *,
        care_plan_id: uuid.UUID | None = None,
        patient_id: uuid.UUID | None = None,
    ) -> TaskDTO:
        return cls(
            id=e.id,
            episode_id=e.episode_id,
            task_type=e.task_type,
            title=e.title,
            description=e.description,
            notes=e.notes,
            status=e.status.value,
            priority=e.priority.value,
            assigned_to=e.assigned_to,
            assessment_instance_id=e.assessment_instance_id,
            scheduled_at=e.scheduled_at,
            started_at=e.started_at,
            due_at=e.due_at,
            completed_at=e.completed_at,
            created_by=e.created_by,
            created_at=e.created_at,
            care_plan_id=care_plan_id,
            patient_id=patient_id,
        )


@dataclass
class CareTeamDTO:
    id: uuid.UUID
    care_plan_id: uuid.UUID
    name: str
    status: str
    managing_provider_id: uuid.UUID
    members: list[CareTeamMemberDTO]
    created_at: datetime

    @classmethod
    def from_entity(
        cls,
        e: CareTeam,
        members: list[CareTeamMember] | None = None,
        *,
        provider_names: dict[uuid.UUID, str] | None = None,
        membership_ids: dict[uuid.UUID, uuid.UUID] | None = None,
    ) -> CareTeamDTO:
        names = provider_names or {}
        memberships = membership_ids or {}
        return cls(
            id=e.id,
            care_plan_id=e.care_plan_id,
            name=e.name,
            status=e.status.value,
            managing_provider_id=e.managing_provider_id,
            members=[
                CareTeamMemberDTO.from_entity(
                    m,
                    provider_name=names.get(m.provider_id),
                    membership_id=memberships.get(m.provider_id),
                )
                for m in (members or [])
            ],
            created_at=e.created_at,
        )


@dataclass
class CareTeamMemberDTO:
    id: uuid.UUID
    care_team_id: uuid.UUID
    provider_id: uuid.UUID
    role_in_team: str | None
    is_lead: bool
    responsibility: str | None
    period_start: datetime | None
    period_end: datetime | None
    provider_name: str | None = None
    membership_id: uuid.UUID | None = None

    @classmethod
    def from_entity(
        cls,
        e: CareTeamMember,
        *,
        provider_name: str | None = None,
        membership_id: uuid.UUID | None = None,
    ) -> CareTeamMemberDTO:
        return cls(
            id=e.id,
            care_team_id=e.care_team_id,
            provider_id=e.provider_id,
            role_in_team=e.role_in_team,
            is_lead=e.is_lead,
            responsibility=e.responsibility,
            period_start=e.period_start,
            period_end=e.period_end,
            provider_name=provider_name,
            membership_id=membership_id,
        )


@dataclass
class DocumentDTO:
    id: uuid.UUID
    patient_id: uuid.UUID
    care_plan_id: uuid.UUID | None
    filename: str
    file_type: str
    document_type: str
    status: str
    uploaded_by: uuid.UUID
    uploaded_at: datetime | None
    created_at: datetime

    @classmethod
    def from_entity(cls, e: Document) -> DocumentDTO:
        return cls(
            id=e.id,
            patient_id=e.patient_id,
            care_plan_id=e.care_plan_id,
            filename=e.filename,
            file_type=e.file_type,
            document_type=e.document_type.value if hasattr(e.document_type, "value") else e.document_type,
            status=e.status.value,
            uploaded_by=e.uploaded_by,
            uploaded_at=e.uploaded_at,
            created_at=e.created_at,
        )


@dataclass
class MyCareTeamDTO:
    care_team_id: uuid.UUID
    care_team_name: str
    care_team_status: str
    care_plan_id: uuid.UUID
    care_plan_title: str | None
    patient_id: uuid.UUID
    patient_name: str
    role_in_team: str | None
    managing_provider_id: uuid.UUID
    managing_provider_name: str | None


@dataclass
class AccessPolicyDTO:
    id: uuid.UUID
    care_plan_id: uuid.UUID | None
    access_model: str
    break_glass_enabled: bool
    require_reason: bool
    break_glass_duration_hours: int
    notify_patient: bool
    allow_revoke: bool

    @classmethod
    def from_entity(cls, e: CarePlanAccessPolicy) -> AccessPolicyDTO:
        return cls(
            id=e.id,
            care_plan_id=e.care_plan_id,
            access_model=e.access_model.value,
            break_glass_enabled=e.break_glass_enabled,
            require_reason=e.require_reason,
            break_glass_duration_hours=e.break_glass_duration_hours,
            notify_patient=e.notify_patient,
            allow_revoke=e.allow_revoke,
        )


@dataclass
class BreakGlassGrantDTO:
    id: uuid.UUID
    patient_id: uuid.UUID
    granted_to_id: uuid.UUID
    reason: str
    granted_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None
    is_active: bool

    @classmethod
    def from_entity(cls, e: BreakGlassGrant) -> BreakGlassGrantDTO:
        return cls(
            id=e.id,
            patient_id=e.patient_id,
            granted_to_id=e.granted_to_id,
            reason=e.reason,
            granted_at=e.granted_at,
            expires_at=e.expires_at,
            revoked_at=e.revoked_at,
            is_active=e.is_active,
        )


@dataclass
class BreakGlassAccessLogDTO:
    id: uuid.UUID
    grant_id: uuid.UUID
    requester_id: uuid.UUID
    session_start: datetime | None
    session_end: datetime | None
    access_count: int
    duration_seconds: int | None

    @classmethod
    def from_entity(cls, e: BreakGlassAccessLog) -> BreakGlassAccessLogDTO:
        return cls(
            id=e.id,
            grant_id=e.grant_id,
            requester_id=e.requester_id,
            session_start=e.session_start,
            session_end=e.session_end,
            access_count=e.access_count,
            duration_seconds=e.duration_seconds,
        )
