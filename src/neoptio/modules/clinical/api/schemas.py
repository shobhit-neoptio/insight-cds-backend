"""Clinical API schemas — Pydantic request/response models with camelCase aliases."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from neoptio.modules.clinical.application.dtos import (
    AccessPolicyDTO,
    BreakGlassAccessLogDTO,
    BreakGlassGrantDTO,
    CarePlanDTO,
    CareTeamDTO,
    CareTeamMemberDTO,
    DocumentDTO,
    EpisodeDTO,
    MyCareTeamDTO,
    PatientDTO,
    PatientIdentifierDTO,
    TaskDTO,
)


class CamelModel(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        alias_generator=lambda s: "".join(
            w.capitalize() if i else w for i, w in enumerate(s.split("_"))
        ),
    )


# ── Generic ──


class MessageResponse(CamelModel):
    message: str


class PaginationParams(CamelModel):
    limit: int = Field(50, ge=1, le=200)
    offset: int = Field(0, ge=0)


# ── Patient ──


class CreatePatientRequest(CamelModel):
    first_name: str = Field(alias="firstName")
    last_name: str = Field(alias="lastName")
    account_id: uuid.UUID | None = Field(None, alias="accountId")
    middle_name: str | None = Field(None, alias="middleName")
    date_of_birth: datetime | None = Field(None, alias="dateOfBirth")
    sex: str | None = None
    gender_identity: str | None = Field(None, alias="genderIdentity")
    email: str | None = None
    phone: str | None = None
    language_preference: str = Field("en", alias="languagePreference")
    data_classification: str = Field("production", alias="dataClassification")
    registration_status: str = Field("unregistered", alias="registrationStatus")


class UpdatePatientRequest(CamelModel):
    first_name: str | None = Field(None, alias="firstName")
    last_name: str | None = Field(None, alias="lastName")
    middle_name: str | None = Field(None, alias="middleName")
    date_of_birth: datetime | None = Field(None, alias="dateOfBirth")
    sex: str | None = None
    email: str | None = None
    phone: str | None = None
    language_preference: str | None = Field(None, alias="languagePreference")
    registration_status: str | None = Field(None, alias="registrationStatus")


class PatientResponse(CamelModel):
    id: uuid.UUID
    account_id: uuid.UUID | None = Field(alias="accountId")
    first_name: str = Field(alias="firstName")
    last_name: str = Field(alias="lastName")
    middle_name: str | None = Field(alias="middleName")
    date_of_birth: datetime | None = Field(alias="dateOfBirth")
    sex: str | None
    gender_identity: str | None = Field(alias="genderIdentity")
    email: str | None
    phone: str | None
    mrn: str | None = None
    language_preference: str = Field(alias="languagePreference")
    status: str
    is_deceased: bool = Field(alias="isDeceased")
    registration_status: str = Field(alias="registrationStatus")
    data_classification: str = Field(alias="dataClassification")
    created_by: uuid.UUID = Field(alias="createdBy")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime | None = Field(None, alias="updatedAt")

    @classmethod
    def from_dto(cls, dto: PatientDTO, mrn: str | None = None) -> PatientResponse:
        return cls(
            id=dto.id, accountId=dto.account_id,
            firstName=dto.first_name, lastName=dto.last_name,
            middleName=dto.middle_name, dateOfBirth=dto.date_of_birth,
            sex=dto.sex, genderIdentity=dto.gender_identity,
            email=dto.email, phone=dto.phone,
            mrn=mrn,
            languagePreference=dto.language_preference, status=dto.status,
            isDeceased=dto.is_deceased, registrationStatus=dto.registration_status,
            dataClassification=dto.data_classification,
            createdBy=dto.created_by, createdAt=dto.created_at,
            updatedAt=dto.updated_at,
        )


class PatientListResponse(CamelModel):
    items: list[PatientResponse]
    total: int | None = None


# ── Patient Identifier ──


class AddIdentifierRequest(CamelModel):
    identifier_type_id: uuid.UUID = Field(alias="identifierTypeId")
    value: str


class UpdateIdentifierRequest(CamelModel):
    value: str


class IdentifierResponse(CamelModel):
    id: uuid.UUID
    patient_id: uuid.UUID = Field(alias="patientId")
    identifier_type_id: uuid.UUID = Field(alias="identifierTypeId")
    value: str

    @classmethod
    def from_dto(cls, dto: PatientIdentifierDTO) -> IdentifierResponse:
        return cls(id=dto.id, patientId=dto.patient_id, identifierTypeId=dto.identifier_type_id, value=dto.value)


# ── Care Plan ──


class CreateCarePlanRequest(CamelModel):
    title: str
    description: dict | None = None
    primary_condition: str | None = Field(None, alias="primaryCondition")
    severity: str | None = None
    vignette: bool = False
    care_team_lead_provider_id: uuid.UUID | None = Field(None, alias="careTeamLeadProviderId")


class UpdateCarePlanRequest(CamelModel):
    title: str | None = None
    description: dict | None = None
    primary_condition: str | None = Field(None, alias="primaryCondition")
    severity: str | None = None
    vignette: bool | None = None
    medical_history: dict | None = Field(None, alias="medicalHistory")
    presenting_complaint: dict | None = Field(None, alias="presentingComplaint")
    risk_factors: dict | None = Field(None, alias="riskFactors")
    treatment_goals: list | None = Field(None, alias="treatmentGoals")
    medications: list | None = None
    allergies: list | None = None
    notes: list | None = None


class UpdateCarePlanStatusRequest(CamelModel):
    status: str


class CarePlanResponse(CamelModel):
    id: uuid.UUID
    patient_id: uuid.UUID = Field(alias="patientId")
    title: str
    description: dict | None
    primary_condition: str | None = Field(alias="primaryCondition")
    severity: str | None
    status: str
    vignette: bool
    period_start: datetime | None = Field(alias="periodStart")
    period_end: datetime | None = Field(alias="periodEnd")
    medical_history: dict = Field(alias="medicalHistory")
    presenting_complaint: dict = Field(alias="presentingComplaint")
    risk_factors: dict = Field(alias="riskFactors")
    treatment_goals: list = Field(alias="treatmentGoals")
    medications: list
    allergies: list
    notes: list
    created_by: uuid.UUID = Field(alias="createdBy")
    created_at: datetime = Field(alias="createdAt")

    @classmethod
    def from_dto(cls, dto: CarePlanDTO) -> CarePlanResponse:
        return cls(
            id=dto.id, patientId=dto.patient_id, title=dto.title,
            description=dto.description, primaryCondition=dto.primary_condition,
            severity=dto.severity, status=dto.status, vignette=dto.vignette,
            periodStart=dto.period_start, periodEnd=dto.period_end,
            medicalHistory=dto.medical_history,
            presentingComplaint=dto.presenting_complaint,
            riskFactors=dto.risk_factors, treatmentGoals=dto.treatment_goals,
            medications=dto.medications, allergies=dto.allergies,
            notes=dto.notes, createdBy=dto.created_by, createdAt=dto.created_at,
        )


# ── Episode ──


class CreateEpisodeRequest(CamelModel):
    title: str | None = None
    description: str | None = None


class UpdateEpisodeStatusRequest(CamelModel):
    status: str


class EpisodeResponse(CamelModel):
    id: uuid.UUID
    care_plan_id: uuid.UUID = Field(alias="carePlanId")
    title: str | None
    description: str | None
    status: str
    period_start: datetime | None = Field(alias="periodStart")
    period_end: datetime | None = Field(alias="periodEnd")
    created_by: uuid.UUID = Field(alias="createdBy")
    created_at: datetime = Field(alias="createdAt")

    @classmethod
    def from_dto(cls, dto: EpisodeDTO) -> EpisodeResponse:
        return cls(
            id=dto.id, carePlanId=dto.care_plan_id, title=dto.title,
            description=dto.description, status=dto.status,
            periodStart=dto.period_start, periodEnd=dto.period_end,
            createdBy=dto.created_by, createdAt=dto.created_at,
        )


# ── Task ──


class CreateTaskRequest(CamelModel):
    title: str
    task_type: str = Field("general", alias="taskType")
    description: str | None = None
    notes: str | None = None
    priority: str = "routine"
    assigned_to: uuid.UUID | None = Field(None, alias="assignedTo")
    scheduled_at: datetime | None = Field(None, alias="scheduledAt")
    due_at: datetime | None = Field(None, alias="dueAt")


class UpdateTaskStatusRequest(CamelModel):
    status: str


class TaskResponse(CamelModel):
    id: uuid.UUID
    episode_id: uuid.UUID = Field(alias="episodeId")
    care_plan_id: uuid.UUID | None = Field(None, alias="carePlanId")
    patient_id: uuid.UUID | None = Field(None, alias="patientId")
    task_type: str = Field(alias="taskType")
    title: str
    description: str | None
    notes: str | None
    status: str
    priority: str
    assigned_to: uuid.UUID | None = Field(alias="assignedTo")
    assessment_instance_id: uuid.UUID | None = Field(None, alias="assessmentInstanceId")
    scheduled_at: datetime | None = Field(None, alias="scheduledAt")
    started_at: datetime | None = Field(None, alias="startedAt")
    due_at: datetime | None = Field(alias="dueAt")
    completed_at: datetime | None = Field(alias="completedAt")
    created_by: uuid.UUID = Field(alias="createdBy")
    created_at: datetime = Field(alias="createdAt")

    @classmethod
    def from_dto(cls, dto: TaskDTO) -> TaskResponse:
        return cls(
            id=dto.id, episodeId=dto.episode_id,
            carePlanId=dto.care_plan_id, patientId=dto.patient_id,
            taskType=dto.task_type,
            title=dto.title, description=dto.description, notes=dto.notes,
            status=dto.status, priority=dto.priority,
            assignedTo=dto.assigned_to,
            assessmentInstanceId=dto.assessment_instance_id,
            scheduledAt=dto.scheduled_at, startedAt=dto.started_at,
            dueAt=dto.due_at, completedAt=dto.completed_at,
            createdBy=dto.created_by, createdAt=dto.created_at,
        )


# ── Care Team ──


class AddCareTeamMemberRequest(CamelModel):
    provider_id: uuid.UUID = Field(alias="providerId")
    role_in_team: str | None = Field(None, alias="roleInTeam")
    is_lead: bool = Field(False, alias="isLead")
    responsibility: str | None = None


class CareTeamMemberResponse(CamelModel):
    id: uuid.UUID
    care_team_id: uuid.UUID = Field(alias="careTeamId")
    provider_id: uuid.UUID = Field(alias="providerId")
    provider_name: str | None = Field(None, alias="providerName")
    membership_id: uuid.UUID | None = Field(None, alias="membershipId")
    role_in_team: str | None = Field(alias="roleInTeam")
    is_lead: bool = Field(alias="isLead")
    responsibility: str | None
    period_start: datetime | None = Field(alias="periodStart")
    period_end: datetime | None = Field(alias="periodEnd")

    @classmethod
    def from_dto(cls, dto: CareTeamMemberDTO) -> CareTeamMemberResponse:
        return cls(
            id=dto.id, careTeamId=dto.care_team_id, providerId=dto.provider_id,
            providerName=dto.provider_name, membershipId=dto.membership_id,
            roleInTeam=dto.role_in_team, isLead=dto.is_lead,
            responsibility=dto.responsibility,
            periodStart=dto.period_start, periodEnd=dto.period_end,
        )


class CareTeamResponse(CamelModel):
    id: uuid.UUID
    care_plan_id: uuid.UUID = Field(alias="carePlanId")
    name: str
    status: str
    managing_provider_id: uuid.UUID = Field(alias="managingProviderId")
    members: list[CareTeamMemberResponse]
    created_at: datetime = Field(alias="createdAt")

    @classmethod
    def from_dto(cls, dto: CareTeamDTO) -> CareTeamResponse:
        return cls(
            id=dto.id, carePlanId=dto.care_plan_id, name=dto.name, status=dto.status,
            managingProviderId=dto.managing_provider_id,
            members=[CareTeamMemberResponse.from_dto(m) for m in dto.members],
            createdAt=dto.created_at,
        )


# ── My Care Teams ──


class MyCareTeamResponse(CamelModel):
    care_team_id: uuid.UUID = Field(alias="careTeamId")
    care_team_name: str = Field(alias="careTeamName")
    care_team_status: str = Field(alias="careTeamStatus")
    care_plan_id: uuid.UUID = Field(alias="carePlanId")
    care_plan_title: str | None = Field(None, alias="carePlanTitle")
    patient_id: uuid.UUID = Field(alias="patientId")
    patient_name: str = Field(alias="patientName")
    role_in_team: str | None = Field(None, alias="roleInTeam")
    managing_provider_id: uuid.UUID = Field(alias="managingProviderId")
    managing_provider_name: str | None = Field(None, alias="managingProviderName")

    @classmethod
    def from_dto(cls, dto: MyCareTeamDTO) -> MyCareTeamResponse:
        return cls(
            careTeamId=dto.care_team_id,
            careTeamName=dto.care_team_name,
            careTeamStatus=dto.care_team_status,
            carePlanId=dto.care_plan_id,
            carePlanTitle=dto.care_plan_title,
            patientId=dto.patient_id,
            patientName=dto.patient_name,
            roleInTeam=dto.role_in_team,
            managingProviderId=dto.managing_provider_id,
            managingProviderName=dto.managing_provider_name,
        )


# ── Access Control ──


class AccessPolicyResponse(CamelModel):
    id: uuid.UUID
    care_plan_id: uuid.UUID | None = Field(None, alias="carePlanId")
    access_model: str = Field(alias="accessModel")
    break_glass_enabled: bool = Field(alias="breakGlassEnabled")
    require_reason: bool = Field(alias="requireReason")
    break_glass_duration_hours: int = Field(alias="breakGlassDurationHours")
    notify_patient: bool = Field(alias="notifyPatient")
    allow_revoke: bool = Field(alias="allowRevoke")

    @classmethod
    def from_dto(cls, dto: AccessPolicyDTO) -> AccessPolicyResponse:
        return cls(
            id=dto.id, carePlanId=dto.care_plan_id,
            accessModel=dto.access_model,
            breakGlassEnabled=dto.break_glass_enabled,
            requireReason=dto.require_reason,
            breakGlassDurationHours=dto.break_glass_duration_hours,
            notifyPatient=dto.notify_patient,
            allowRevoke=dto.allow_revoke,
        )


class UpdateAccessPolicyRequest(CamelModel):
    access_model: str | None = Field(None, alias="accessModel")
    break_glass_enabled: bool | None = Field(None, alias="breakGlassEnabled")
    require_reason: bool | None = Field(None, alias="requireReason")
    break_glass_duration_hours: int | None = Field(None, alias="breakGlassDurationHours")
    notify_patient: bool | None = Field(None, alias="notifyPatient")
    allow_revoke: bool | None = Field(None, alias="allowRevoke")


class BreakGlassRequest(CamelModel):
    patient_id: uuid.UUID = Field(alias="patientId")
    reason: str


class BreakGlassGrantResponse(CamelModel):
    id: uuid.UUID
    patient_id: uuid.UUID = Field(alias="patientId")
    granted_to_id: uuid.UUID = Field(alias="grantedToId")
    reason: str
    granted_at: datetime | None = Field(alias="grantedAt")
    expires_at: datetime | None = Field(alias="expiresAt")
    revoked_at: datetime | None = Field(alias="revokedAt")
    is_active: bool = Field(alias="isActive")

    @classmethod
    def from_dto(cls, dto: BreakGlassGrantDTO) -> BreakGlassGrantResponse:
        return cls(
            id=dto.id, patientId=dto.patient_id, grantedToId=dto.granted_to_id,
            reason=dto.reason, grantedAt=dto.granted_at, expiresAt=dto.expires_at,
            revokedAt=dto.revoked_at, isActive=dto.is_active,
        )


class BreakGlassAccessLogResponse(CamelModel):
    id: uuid.UUID
    grant_id: uuid.UUID = Field(alias="grantId")
    requester_id: uuid.UUID = Field(alias="requesterId")
    session_start: datetime | None = Field(alias="sessionStart")
    session_end: datetime | None = Field(alias="sessionEnd")
    access_count: int = Field(alias="accessCount")
    duration_seconds: int | None = Field(alias="durationSeconds")

    @classmethod
    def from_dto(cls, dto: BreakGlassAccessLogDTO) -> BreakGlassAccessLogResponse:
        return cls(
            id=dto.id, grantId=dto.grant_id, requesterId=dto.requester_id,
            sessionStart=dto.session_start, sessionEnd=dto.session_end,
            accessCount=dto.access_count, durationSeconds=dto.duration_seconds,
        )


# ── Document ──


class UploadDocumentRequest(CamelModel):
    filename: str
    file_type: str = Field(alias="fileType")
    storage_path: str = Field(alias="storagePath")
    document_hash: str | None = Field(None, alias="documentHash")
    document_type: str = Field("clinical_record", alias="documentType")
    care_plan_id: uuid.UUID | None = Field(None, alias="carePlanId")


class DocumentResponse(CamelModel):
    id: uuid.UUID
    patient_id: uuid.UUID = Field(alias="patientId")
    care_plan_id: uuid.UUID | None = Field(alias="carePlanId")
    filename: str
    file_type: str = Field(alias="fileType")
    document_type: str = Field(alias="documentType")
    status: str
    uploaded_by: uuid.UUID = Field(alias="uploadedBy")
    uploaded_at: datetime | None = Field(alias="uploadedAt")
    created_at: datetime = Field(alias="createdAt")

    @classmethod
    def from_dto(cls, dto: DocumentDTO) -> DocumentResponse:
        return cls(
            id=dto.id, patientId=dto.patient_id, carePlanId=dto.care_plan_id,
            filename=dto.filename, fileType=dto.file_type,
            documentType=dto.document_type, status=dto.status,
            uploadedBy=dto.uploaded_by, uploadedAt=dto.uploaded_at,
            createdAt=dto.created_at,
        )
