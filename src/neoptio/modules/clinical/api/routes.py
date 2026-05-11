"""Clinical API routes — FastAPI router endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.api.dependencies import get_tenant_session
from neoptio.infrastructure.auth.middleware import (
    CurrentUser,
    require_permission,
)
from neoptio.shared_kernel.errors import ForbiddenError
from neoptio.modules.clinical.api.schemas import (
    AccessPolicyResponse,
    AddCareTeamMemberRequest,
    AddIdentifierRequest,
    UpdateIdentifierRequest,
    BreakGlassAccessLogResponse,
    BreakGlassGrantResponse,
    BreakGlassRequest,
    CarePlanResponse,
    CareTeamMemberResponse,
    CareTeamResponse,
    CreateCarePlanRequest,
    CreateEpisodeRequest,
    CreatePatientRequest,
    CreateTaskRequest,
    DocumentResponse,
    EpisodeResponse,
    IdentifierResponse,
    MessageResponse,
    MyCareTeamResponse,
    PatientListResponse,
    PatientResponse,
    TaskResponse,
    UpdateAccessPolicyRequest,
    UpdateCarePlanRequest,
    UpdateCarePlanStatusRequest,
    UpdateEpisodeStatusRequest,
    UpdatePatientRequest,
    UpdateTaskStatusRequest,
    UploadDocumentRequest,
)
from neoptio.modules.clinical.application.services import (
    AccessService,
    CarePlanService,
    CareTeamService,
    DocumentService,
    PatientService,
)

router = APIRouter()


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  Patients
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@router.post("/patients", response_model=PatientResponse)
async def create_patient(
    body: CreatePatientRequest,
    user: CurrentUser = Depends(require_permission("create_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = PatientService(session)
    dto = await svc.create_patient(
        first_name=body.first_name,
        last_name=body.last_name,
        created_by=user.provider_id or user.account_id,
        account_id=body.account_id,
        middle_name=body.middle_name,
        date_of_birth=body.date_of_birth,
        sex=body.sex,
        gender_identity=body.gender_identity,
        email=body.email,
        phone=body.phone,
        language_preference=body.language_preference,
        data_classification=body.data_classification,
        registration_status=body.registration_status,
    )
    return PatientResponse.from_dto(dto)


@router.get("/patients", response_model=PatientListResponse)
async def list_patients(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    q: str | None = None,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    from neoptio.modules.clinical.infrastructure.repository import SqlAlchemyPatientIdentifierRepository

    svc = PatientService(session)
    if q:
        patients = await svc.search_patients(q, limit=limit, offset=offset)
    else:
        patients = await svc.list_all_patients(limit=limit, offset=offset)

    id_repo = SqlAlchemyPatientIdentifierRepository(session)
    mrn_map = await id_repo.get_first_by_patients([p.id for p in patients])
    return PatientListResponse(
        items=[PatientResponse.from_dto(p, mrn=mrn_map.get(p.id)) for p in patients],
    )


@router.get("/patients/my-panel", response_model=PatientListResponse)
async def my_panel(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    from neoptio.modules.clinical.infrastructure.repository import SqlAlchemyPatientIdentifierRepository

    if user.provider_id is None:
        return PatientListResponse(items=[])
    svc = PatientService(session)
    patients = await svc.list_my_panel(user.provider_id, limit=limit, offset=offset)

    id_repo = SqlAlchemyPatientIdentifierRepository(session)
    mrn_map = await id_repo.get_first_by_patients([p.id for p in patients])
    return PatientListResponse(
        items=[PatientResponse.from_dto(p, mrn=mrn_map.get(p.id)) for p in patients],
    )


# ── Vignette Patients ──
# These routes MUST appear before /patients/{patient_id} to avoid path conflicts.


@router.get("/patients/vignette", response_model=PatientListResponse)
async def list_vignette_patients(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = PatientService(session)
    patients = await svc.list_vignette_patients(limit=limit, offset=offset)
    return PatientListResponse(
        items=[PatientResponse.from_dto(p) for p in patients],
    )


@router.get("/patients/vignette-mine", response_model=PatientListResponse)
async def list_my_vignette_patients(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    provider_id = user.provider_id or user.account_id
    svc = PatientService(session)
    patients = await svc.list_vignette_patients_by_provider(
        provider_id, limit=limit, offset=offset
    )
    return PatientListResponse(
        items=[PatientResponse.from_dto(p) for p in patients],
    )


# ── Single Patient CRUD ──


@router.get("/patients/{patient_id}", response_model=PatientResponse)
async def get_patient(
    patient_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = PatientService(session)
    has_access = await svc.check_patient_access(user.provider_id or user.account_id, patient_id)
    if not has_access:
        raise ForbiddenError("You are not on this patient's care team. Use break-glass if needed.")
    dto = await svc.get_patient(patient_id)
    return PatientResponse.from_dto(dto)


@router.patch("/patients/{patient_id}", response_model=PatientResponse)
async def update_patient(
    patient_id: uuid.UUID,
    body: UpdatePatientRequest,
    user: CurrentUser = Depends(require_permission("edit_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = PatientService(session)
    dto = await svc.update_patient(
        patient_id,
        first_name=body.first_name,
        last_name=body.last_name,
        middle_name=body.middle_name,
        date_of_birth=body.date_of_birth,
        sex=body.sex,
        email=body.email,
        phone=body.phone,
        language_preference=body.language_preference,
        registration_status=body.registration_status,
    )
    return PatientResponse.from_dto(dto)


@router.delete("/patients/{patient_id}", response_model=PatientResponse)
async def delete_patient(
    patient_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("delete_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = PatientService(session)
    dto = await svc.soft_delete_patient(patient_id)
    return PatientResponse.from_dto(dto)


# ── Patient Identifiers ──


@router.get("/patients/{patient_id}/identifiers", response_model=list[IdentifierResponse])
async def list_identifiers(
    patient_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = PatientService(session)
    ids = await svc.list_identifiers(patient_id)
    return [IdentifierResponse.from_dto(i) for i in ids]


@router.post("/patients/{patient_id}/identifiers", response_model=IdentifierResponse)
async def add_identifier(
    patient_id: uuid.UUID,
    body: AddIdentifierRequest,
    user: CurrentUser = Depends(require_permission("edit_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = PatientService(session)
    dto = await svc.add_identifier(patient_id, body.identifier_type_id, body.value)
    return IdentifierResponse.from_dto(dto)


@router.patch("/patients/{patient_id}/identifiers/{identifier_id}", response_model=IdentifierResponse)
async def update_identifier(
    patient_id: uuid.UUID,
    identifier_id: uuid.UUID,
    body: UpdateIdentifierRequest,
    user: CurrentUser = Depends(require_permission("edit_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = PatientService(session)
    dto = await svc.update_identifier(patient_id, identifier_id, body.value)
    return IdentifierResponse.from_dto(dto)


@router.delete("/patients/{patient_id}/identifiers/{identifier_id}", status_code=204)
async def delete_identifier(
    patient_id: uuid.UUID,
    identifier_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("edit_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = PatientService(session)
    await svc.delete_identifier(patient_id, identifier_id)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  Care Plans
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@router.post("/patients/{patient_id}/care-plans", response_model=CarePlanResponse)
async def create_care_plan(
    patient_id: uuid.UUID,
    body: CreateCarePlanRequest,
    user: CurrentUser = Depends(require_permission("manage_care_plans")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dto = await svc.create_care_plan(
        patient_id=patient_id,
        created_by=user.provider_id or user.account_id,
        title=body.title,
        description=body.description,
        primary_condition=body.primary_condition,
        severity=body.severity,
        vignette=body.vignette,
        care_team_lead_provider_id=body.care_team_lead_provider_id,
    )
    return CarePlanResponse.from_dto(dto)


@router.get("/patients/{patient_id}/care-plans", response_model=list[CarePlanResponse])
async def list_care_plans(
    patient_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dtos = await svc.list_care_plans(patient_id)
    return [CarePlanResponse.from_dto(cp) for cp in dtos]


@router.get("/care-plans/{care_plan_id}", response_model=CarePlanResponse)
async def get_care_plan(
    care_plan_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dto = await svc.get_care_plan(care_plan_id)
    return CarePlanResponse.from_dto(dto)


@router.patch("/care-plans/{care_plan_id}", response_model=CarePlanResponse)
async def update_care_plan(
    care_plan_id: uuid.UUID,
    body: UpdateCarePlanRequest,
    user: CurrentUser = Depends(require_permission("manage_care_plans")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dto = await svc.update_care_plan(
        care_plan_id,
        title=body.title,
        description=body.description,
        primary_condition=body.primary_condition,
        severity=body.severity,
        vignette=body.vignette,
        medical_history=body.medical_history,
        presenting_complaint=body.presenting_complaint,
        risk_factors=body.risk_factors,
        treatment_goals=body.treatment_goals,
        medications=body.medications,
        allergies=body.allergies,
        notes=body.notes,
    )
    return CarePlanResponse.from_dto(dto)


@router.patch("/care-plans/{care_plan_id}/status", response_model=CarePlanResponse)
async def update_care_plan_status(
    care_plan_id: uuid.UUID,
    body: UpdateCarePlanStatusRequest,
    user: CurrentUser = Depends(require_permission("manage_care_plans")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dto = await svc.update_care_plan_status(
        care_plan_id, body.status, user.provider_id or user.account_id
    )
    return CarePlanResponse.from_dto(dto)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  Episodes
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@router.post("/care-plans/{care_plan_id}/episodes", response_model=EpisodeResponse)
async def create_episode(
    care_plan_id: uuid.UUID,
    body: CreateEpisodeRequest,
    user: CurrentUser = Depends(require_permission("manage_episodes")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dto = await svc.create_episode(
        care_plan_id=care_plan_id,
        created_by=user.provider_id or user.account_id,
        title=body.title,
        description=body.description,
    )
    return EpisodeResponse.from_dto(dto)


@router.get("/care-plans/{care_plan_id}/episodes", response_model=list[EpisodeResponse])
async def list_episodes(
    care_plan_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dtos = await svc.list_episodes(care_plan_id)
    return [EpisodeResponse.from_dto(e) for e in dtos]


@router.get("/episodes/{episode_id}", response_model=EpisodeResponse)
async def get_episode(
    episode_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dto = await svc.get_episode(episode_id)
    return EpisodeResponse.from_dto(dto)


@router.patch("/episodes/{episode_id}/status", response_model=EpisodeResponse)
async def update_episode_status(
    episode_id: uuid.UUID,
    body: UpdateEpisodeStatusRequest,
    user: CurrentUser = Depends(require_permission("manage_episodes")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dto = await svc.update_episode_status(
        episode_id, body.status, user.provider_id or user.account_id
    )
    return EpisodeResponse.from_dto(dto)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  Tasks
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@router.post("/episodes/{episode_id}/tasks", response_model=TaskResponse)
async def create_task(
    episode_id: uuid.UUID,
    body: CreateTaskRequest,
    user: CurrentUser = Depends(require_permission("manage_tasks")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dto = await svc.create_task(
        episode_id=episode_id,
        created_by=user.provider_id or user.account_id,
        title=body.title,
        task_type=body.task_type,
        description=body.description,
        notes=body.notes,
        priority=body.priority,
        assigned_to=body.assigned_to,
        scheduled_at=body.scheduled_at,
        due_at=body.due_at,
    )
    return TaskResponse.from_dto(dto)


@router.get("/episodes/{episode_id}/tasks", response_model=list[TaskResponse])
async def list_tasks(
    episode_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dtos = await svc.list_tasks(episode_id)
    return [TaskResponse.from_dto(t) for t in dtos]


@router.get("/tasks/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dto = await svc.get_task(task_id)
    return TaskResponse.from_dto(dto)


@router.patch("/tasks/{task_id}/status", response_model=TaskResponse)
async def update_task_status(
    task_id: uuid.UUID,
    body: UpdateTaskStatusRequest,
    user: CurrentUser = Depends(require_permission("manage_tasks")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CarePlanService(session)
    dto = await svc.update_task_status(
        task_id, body.status, user.provider_id or user.account_id
    )
    return TaskResponse.from_dto(dto)


@router.get("/my-work", response_model=list[TaskResponse])
async def my_work(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    if user.provider_id is None:
        return []
    svc = CarePlanService(session)
    dtos = await svc.list_my_work(user.provider_id, limit=limit, offset=offset)
    return [TaskResponse.from_dto(t) for t in dtos]


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  My Care Teams (profile)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@router.get("/my-care-teams", response_model=list[MyCareTeamResponse])
async def my_care_teams(
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    if user.provider_id is None:
        return []
    svc = CareTeamService(session)
    dtos = await svc.list_my_care_teams(user.provider_id)
    return [MyCareTeamResponse.from_dto(d) for d in dtos]


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  Care Teams
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@router.get("/care-teams", response_model=list[CareTeamResponse])
async def list_care_teams(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    org_id: uuid.UUID | None = Query(None),
    user: CurrentUser = Depends(require_permission("manage_care_teams")),
    session: AsyncSession = Depends(get_tenant_session),
):
    effective_org_id = org_id or user.org_id
    svc = CareTeamService(session)
    dtos = await svc.list_all_care_teams(limit=limit, offset=offset, org_id=effective_org_id)
    return [CareTeamResponse.from_dto(d) for d in dtos]


@router.get("/care-teams/{care_team_id}", response_model=CareTeamResponse)
async def get_care_team_by_id(
    care_team_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CareTeamService(session)
    dto = await svc.get_care_team_by_id(care_team_id, org_id=user.org_id)
    if dto is None:
        raise HTTPException(status_code=404, detail="Care team not found")
    return CareTeamResponse.from_dto(dto)


@router.get("/care-plans/{care_plan_id}/care-team", response_model=CareTeamResponse | None)
async def get_care_team(
    care_plan_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CareTeamService(session)
    dto = await svc.get_care_team(care_plan_id, org_id=user.org_id)
    if dto is None:
        return None
    return CareTeamResponse.from_dto(dto)


@router.post("/care-plans/{care_plan_id}/care-team/members", response_model=CareTeamMemberResponse)
async def add_care_team_member(
    care_plan_id: uuid.UUID,
    body: AddCareTeamMemberRequest,
    user: CurrentUser = Depends(require_permission("manage_care_teams")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CareTeamService(session)
    dto = await svc.add_member(
        care_plan_id=care_plan_id,
        provider_id=body.provider_id,
        added_by=user.provider_id or user.account_id,
        role_in_team=body.role_in_team,
        is_lead=body.is_lead,
        responsibility=body.responsibility,
    )
    return CareTeamMemberResponse.from_dto(dto)


@router.delete("/care-plans/{care_plan_id}/care-team/members/{provider_id}", response_model=MessageResponse)
async def remove_care_team_member(
    care_plan_id: uuid.UUID,
    provider_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_care_teams")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = CareTeamService(session)
    await svc.remove_member(care_plan_id, provider_id)
    return MessageResponse(message="Member removed")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  Access Control & Break-Glass
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@router.get("/admin/access-policy", response_model=AccessPolicyResponse)
async def get_access_policy(
    user: CurrentUser = Depends(require_permission("manage_access_policies")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = AccessService(session)
    dto = await svc.get_policy()
    return AccessPolicyResponse.from_dto(dto)


@router.patch("/admin/access-policy", response_model=AccessPolicyResponse)
async def update_access_policy(
    body: UpdateAccessPolicyRequest,
    user: CurrentUser = Depends(require_permission("manage_access_policies")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = AccessService(session)
    dto = await svc.update_policy(
        access_model=body.access_model,
        break_glass_enabled=body.break_glass_enabled,
        require_reason=body.require_reason,
        break_glass_duration_hours=body.break_glass_duration_hours,
        notify_patient=body.notify_patient,
        allow_revoke=body.allow_revoke,
    )
    return AccessPolicyResponse.from_dto(dto)


@router.post("/break-glass", response_model=BreakGlassGrantResponse)
async def request_break_glass(
    body: BreakGlassRequest,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = AccessService(session)
    dto = await svc.request_break_glass(
        patient_id=body.patient_id,
        provider_id=user.provider_id or user.account_id,
        reason=body.reason,
    )
    return BreakGlassGrantResponse.from_dto(dto)


@router.get("/admin/break-glass-report", response_model=list[BreakGlassGrantResponse])
async def break_glass_report(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_permission("view_break_glass_log")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = AccessService(session)
    dtos = await svc.list_break_glass_grants(limit=limit, offset=offset)
    return [BreakGlassGrantResponse.from_dto(g) for g in dtos]


@router.post("/admin/break-glass/{grant_id}/revoke", response_model=BreakGlassGrantResponse)
async def revoke_break_glass(
    grant_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("revoke_break_glass")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = AccessService(session)
    dto = await svc.revoke_break_glass(grant_id, user.provider_id or user.account_id)
    return BreakGlassGrantResponse.from_dto(dto)


@router.get("/admin/break-glass/{grant_id}/access-log", response_model=list[BreakGlassAccessLogResponse])
async def break_glass_access_log(
    grant_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_permission("view_break_glass_log")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = AccessService(session)
    dtos = await svc.list_access_log(grant_id, limit=limit, offset=offset)
    return [BreakGlassAccessLogResponse.from_dto(log_entry) for log_entry in dtos]


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  Documents
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@router.post("/patients/{patient_id}/documents", response_model=DocumentResponse)
async def upload_document(
    patient_id: uuid.UUID,
    body: UploadDocumentRequest,
    user: CurrentUser = Depends(require_permission("upload_documents")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = DocumentService(session)
    dto = await svc.upload_document(
        patient_id=patient_id,
        uploaded_by=user.provider_id or user.account_id,
        filename=body.filename,
        file_type=body.file_type,
        storage_path=body.storage_path,
        document_hash=body.document_hash,
        document_type=body.document_type,
        care_plan_id=body.care_plan_id,
    )
    return DocumentResponse.from_dto(dto)


@router.get("/patients/{patient_id}/documents", response_model=list[DocumentResponse])
async def list_documents(
    patient_id: uuid.UUID,
    include_archived: bool = Query(False),
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = DocumentService(session)
    dtos = await svc.list_documents(patient_id, include_archived=include_archived)
    return [DocumentResponse.from_dto(d) for d in dtos]


@router.post("/documents/{document_id}/archive", response_model=DocumentResponse)
async def archive_document(
    document_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("upload_documents")),
    session: AsyncSession = Depends(get_tenant_session),
):
    svc = DocumentService(session)
    dto = await svc.archive_document(document_id, user.provider_id or user.account_id)
    return DocumentResponse.from_dto(dto)
