"""Assessment API routes."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from neoptio.api.dependencies import get_db, get_tenant_session
from neoptio.infrastructure.auth.middleware import CurrentUser, require_permission
from neoptio.modules.identity.domain.enums import Permission

from ..application.excel_parser import ExcelParseError, parse_workbook
from ..application.model_validator import validate_model
from ..application.model_writer import persist_model
from ..application import screening_service
from ..infrastructure.models import (
    ClinicalAlgorithmModel,
    ClinicalAssessmentModel,
    ClinicalEnumerationModel,
    ClinicalFindingModel,
    ClinicalFindingRelationshipModel,
    ClinicalModelVersionModel,
    ClinicalModuleModel,
)
from .schemas import (
    AlgorithmDetail,
    AlgorithmSummary,
    AssessmentQuestionGraph,
    AssessmentSummary,
    AssignAssessmentRequest,
    AssignAssessmentResponse,
    CatalogAssessment,
    CreateQueueRequest,
    CreateQueueResponse,
    EnumerationGroup,
    EnumerationItem,
    FindingRelationshipSummary,
    FindingSummary,
    ImportFailureResponse,
    ImportSuccessResponse,
    ImportSummaryResponse,
    ModelVersionDetail,
    ModelVersionSummary,
    ModuleSummary,
    QueueItemResponse,
    ScreeningSessionResponse,
    ScreeningSessionSummary,
    StatusTransitionResponse,
    ValidationErrorResponse,
)

router = APIRouter()


# ── helpers ──────────────────────────────────────────────────────────────


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


async def _get_version_or_404(
    session: AsyncSession, version_id: uuid.UUID
) -> ClinicalModelVersionModel:
    result = await session.execute(
        select(ClinicalModelVersionModel).where(ClinicalModelVersionModel.id == version_id)
    )
    mv = result.scalar_one_or_none()
    if mv is None:
        raise HTTPException(status_code=404, detail="Model version not found")
    return mv


# ── import ───────────────────────────────────────────────────────────────


@router.post(
    "/models/import",
    response_model=ImportSuccessResponse,
    responses={422: {"model": ImportFailureResponse}},
    summary="Import a clinical model from an Excel workbook",
)
async def import_clinical_model(
    file: UploadFile = File(..., description="Excel workbook (.xlsx)"),
    model_id: str = Form(..., description='Model identifier, e.g. "INSIGHT-CDS"'),
    version: str = Form(..., description='Version string, e.g. "1.0.3"'),
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> ImportSuccessResponse | ImportFailureResponse:  # type: ignore[return]
    if not file.filename or not file.filename.endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="File must be an .xlsx Excel workbook")

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    try:
        parsed = parse_workbook(file_bytes)
    except ExcelParseError as e:
        raise HTTPException(status_code=422, detail=str(e))

    validation = validate_model(parsed)

    warnings = [w.message for w in validation.warnings]

    if not validation.is_valid:
        error_responses = [
            ValidationErrorResponse(
                stage=e.stage,
                sheet=e.sheet,
                row=e.row,
                message=e.message,
                raw_value=e.raw_value,
                identifier=e.identifier,
            )
            for e in validation.errors
        ]
        raise HTTPException(
            status_code=422,
            detail={
                "status": "validation_failed",
                "errors": [er.model_dump() for er in error_responses],
                "warnings": warnings,
            },
        )

    summary = await persist_model(session, parsed, validation, model_id, version)
    await session.commit()

    return ImportSuccessResponse(
        model_version_id=summary.model_version_id,
        summary=ImportSummaryResponse(
            modules=summary.modules,
            assessments=summary.assessments,
            questions=summary.questions,
            enumerations=summary.enumerations,
            algorithms=summary.algorithms,
            findings=summary.findings,
            finding_relationships=summary.finding_relationships,
        ),
        warnings=warnings,
    )


# ── model management (list / get / publish / retire) ─────────────────────


@router.get(
    "/models",
    response_model=list[ModelVersionSummary],
    summary="List clinical model versions",
)
async def list_models(
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
    status: str | None = Query(None, description="Filter by status (draft, published, retired)"),
) -> list[ModelVersionSummary]:
    stmt = select(ClinicalModelVersionModel).order_by(
        ClinicalModelVersionModel.created_at.desc()
    )
    if status:
        stmt = stmt.where(ClinicalModelVersionModel.status == status)

    result = await session.execute(stmt)
    versions = result.scalars().all()

    summaries: list[ModelVersionSummary] = []
    for mv in versions:
        counts = await _get_counts(session, mv.id)
        summaries.append(
            ModelVersionSummary(
                id=mv.id,
                model_id=mv.model_id,
                model_name=mv.model_name,
                version=mv.version,
                status=mv.status,
                published_at=_iso(mv.published_at),
                created_at=_iso(mv.created_at),  # type: ignore[arg-type]
                **counts,
            )
        )
    return summaries


async def _get_counts(session: AsyncSession, version_id: uuid.UUID) -> dict[str, int]:
    mods = await session.execute(
        select(func.count()).select_from(ClinicalModuleModel).where(
            ClinicalModuleModel.model_version_id == version_id
        )
    )
    assns = await session.execute(
        select(func.count())
        .select_from(ClinicalAssessmentModel)
        .join(ClinicalModuleModel)
        .where(ClinicalModuleModel.model_version_id == version_id)
    )
    algos = await session.execute(
        select(func.count()).select_from(ClinicalAlgorithmModel).where(
            ClinicalAlgorithmModel.model_version_id == version_id
        )
    )
    finds = await session.execute(
        select(func.count()).select_from(ClinicalFindingModel).where(
            ClinicalFindingModel.model_version_id == version_id
        )
    )
    return {
        "modules_count": mods.scalar_one(),
        "assessments_count": assns.scalar_one(),
        "algorithms_count": algos.scalar_one(),
        "findings_count": finds.scalar_one(),
    }


@router.get(
    "/models/{version_id}",
    response_model=ModelVersionDetail,
    summary="Get clinical model version details",
)
async def get_model(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> ModelVersionDetail:
    mv = await _get_version_or_404(session, version_id)
    counts = await _get_counts(session, mv.id)

    enums_count = await session.execute(
        select(func.count()).select_from(ClinicalEnumerationModel).where(
            ClinicalEnumerationModel.model_version_id == mv.id
        )
    )
    rels_count = await session.execute(
        select(func.count()).select_from(ClinicalFindingRelationshipModel).where(
            ClinicalFindingRelationshipModel.model_version_id == mv.id
        )
    )

    return ModelVersionDetail(
        id=mv.id,
        model_id=mv.model_id,
        model_name=mv.model_name,
        version=mv.version,
        status=mv.status,
        questions_hash=mv.questions_hash,
        algorithms_hash=mv.algorithms_hash,
        enumerations_hash=mv.enumerations_hash,
        published_at=_iso(mv.published_at),
        created_at=_iso(mv.created_at),  # type: ignore[arg-type]
        enumerations_count=enums_count.scalar_one(),
        finding_relationships_count=rels_count.scalar_one(),
        **counts,
    )


@router.post(
    "/models/{version_id}/publish",
    response_model=StatusTransitionResponse,
    summary="Publish a draft model version",
)
async def publish_model(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> StatusTransitionResponse:
    mv = await _get_version_or_404(session, version_id)
    if mv.status != "draft":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot publish model in '{mv.status}' status (must be 'draft')",
        )
    now = datetime.now(timezone.utc)
    mv.status = "published"
    mv.published_at = now
    mv.published_by = user.account_id
    await session.commit()
    return StatusTransitionResponse(id=mv.id, status="published", transitioned_at=now.isoformat())


@router.post(
    "/models/{version_id}/retire",
    response_model=StatusTransitionResponse,
    summary="Retire a published model version",
)
async def retire_model(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> StatusTransitionResponse:
    mv = await _get_version_or_404(session, version_id)
    if mv.status != "published":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot retire model in '{mv.status}' status (must be 'published')",
        )
    now = datetime.now(timezone.utc)
    mv.status = "retired"
    await session.commit()
    return StatusTransitionResponse(id=mv.id, status="retired", transitioned_at=now.isoformat())


# ── sub-resource listings ────────────────────────────────────────────────


@router.get(
    "/models/{version_id}/modules",
    response_model=list[ModuleSummary],
    summary="List modules in a model version",
)
async def list_modules(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> list[ModuleSummary]:
    await _get_version_or_404(session, version_id)
    result = await session.execute(
        select(ClinicalModuleModel)
        .options(selectinload(ClinicalModuleModel.assessments))
        .where(ClinicalModuleModel.model_version_id == version_id)
        .order_by(ClinicalModuleModel.module_code)
    )
    modules = result.scalars().all()
    return [
        ModuleSummary(
            id=m.id,
            module_code=m.module_code,
            module_type=m.module_type,
            is_user_assignable=m.is_user_assignable,
            name=m.name,
            client_friendly_name=m.client_friendly_name,
            description=m.description,
            estimated_duration=m.estimated_duration,
            assessments_count=len(m.assessments),
        )
        for m in modules
    ]


@router.get(
    "/models/{version_id}/assessments",
    response_model=list[AssessmentSummary],
    summary="List assessments in a model version",
)
async def list_assessments(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> list[AssessmentSummary]:
    await _get_version_or_404(session, version_id)
    result = await session.execute(
        select(ClinicalAssessmentModel, ClinicalModuleModel.module_code)
        .join(ClinicalModuleModel)
        .where(ClinicalModuleModel.model_version_id == version_id)
        .order_by(ClinicalModuleModel.module_code, ClinicalAssessmentModel.assessment_code)
    )
    rows = result.all()
    return [
        AssessmentSummary(
            id=a.id,
            assessment_code=a.assessment_code,
            module_code=module_code,
            level=a.level,
            is_user_assignable=a.is_user_assignable,
            name=a.name,
            client_friendly_name=a.client_friendly_name,
            description=a.description,
            estimated_duration=a.estimated_duration,
            question_count=len(a.question_graph.get("nodes", [])) if isinstance(a.question_graph, dict) else 0,
        )
        for a, module_code in rows
    ]


@router.get(
    "/models/{version_id}/algorithms",
    response_model=list[AlgorithmSummary],
    summary="List algorithms in a model version (metadata only, no AST)",
)
async def list_algorithms(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> list[AlgorithmSummary]:
    await _get_version_or_404(session, version_id)
    result = await session.execute(
        select(ClinicalAlgorithmModel)
        .where(ClinicalAlgorithmModel.model_version_id == version_id)
        .order_by(ClinicalAlgorithmModel.algorithm_id)
    )
    algos = result.scalars().all()
    return [
        AlgorithmSummary(
            id=a.id,
            algorithm_id=a.algorithm_id,
            event=a.event,
            assessment_code=a.assessment_code,
            finding_code=a.finding_code,
            priority=a.priority,
            description=a.description,
            change_control=a.change_control,
        )
        for a in algos
    ]


@router.get(
    "/models/{version_id}/findings",
    response_model=list[FindingSummary],
    summary="List findings in a model version",
)
async def list_findings(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> list[FindingSummary]:
    await _get_version_or_404(session, version_id)
    result = await session.execute(
        select(ClinicalFindingModel)
        .where(ClinicalFindingModel.model_version_id == version_id)
        .order_by(ClinicalFindingModel.finding_code)
    )
    findings = result.scalars().all()
    return [
        FindingSummary(
            id=f.id,
            finding_code=f.finding_code,
            name=f.name,
            dsm5tr_disorder_name=f.dsm5tr_disorder_name,
            client_friendly_name=f.client_friendly_name,
            icd10_code=f.icd10_code,
            tags=f.tags,
        )
        for f in findings
    ]


@router.get(
    "/models/{version_id}/findings/{finding_code}/algorithms",
    response_model=list[AlgorithmDetail],
    summary="Get algorithms associated with a specific finding (includes full JSONB logic)",
)
async def get_finding_algorithms(
    version_id: uuid.UUID,
    finding_code: str,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> list[AlgorithmDetail]:
    await _get_version_or_404(session, version_id)
    result = await session.execute(
        select(ClinicalAlgorithmModel)
        .where(
            ClinicalAlgorithmModel.model_version_id == version_id,
            ClinicalAlgorithmModel.finding_code == finding_code,
        )
        .order_by(ClinicalAlgorithmModel.priority)
    )
    algos = result.scalars().all()
    return [
        AlgorithmDetail(
            id=a.id,
            algorithm_id=a.algorithm_id,
            event=a.event,
            assessment_code=a.assessment_code,
            finding_code=a.finding_code,
            priority=a.priority,
            description=a.description,
            change_control=a.change_control,
            algorithm=a.algorithm,
        )
        for a in algos
    ]


@router.get(
    "/models/{version_id}/enumerations",
    response_model=list[EnumerationGroup],
    summary="List enumerations in a model version, grouped by type",
)
async def list_enumerations(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> list[EnumerationGroup]:
    await _get_version_or_404(session, version_id)
    result = await session.execute(
        select(ClinicalEnumerationModel)
        .where(ClinicalEnumerationModel.model_version_id == version_id)
        .order_by(ClinicalEnumerationModel.enumeration_type, ClinicalEnumerationModel.seq)
    )
    enums = result.scalars().all()

    groups: dict[tuple[str, str], list[EnumerationItem]] = defaultdict(list)
    for e in enums:
        groups[(e.enumeration_type, e.language_code)].append(
            EnumerationItem(
                id=e.id,
                seq=e.seq,
                value=e.value,
                derived_value=e.derived_value,
                tags=e.tags,
            )
        )

    return [
        EnumerationGroup(enumeration_type=etype, language_code=lang, items=items)
        for (etype, lang), items in sorted(groups.items())
    ]


@router.get(
    "/models/{version_id}/finding-relationships",
    response_model=list[FindingRelationshipSummary],
    summary="List finding relationships in a model version",
)
async def list_finding_relationships(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> list[FindingRelationshipSummary]:
    await _get_version_or_404(session, version_id)
    result = await session.execute(
        select(ClinicalFindingRelationshipModel)
        .where(ClinicalFindingRelationshipModel.model_version_id == version_id)
        .order_by(
            ClinicalFindingRelationshipModel.source_finding_code,
            ClinicalFindingRelationshipModel.sequence,
        )
    )
    rels = result.scalars().all()
    return [
        FindingRelationshipSummary(
            id=r.id,
            source_finding_code=r.source_finding_code,
            target_finding_code=r.target_finding_code,
            sequence=r.sequence,
            relationship_type_code=r.relationship_type_code,
            descriptor=r.descriptor,
        )
        for r in rels
    ]


@router.get(
    "/modules/{module_id}/assessments",
    response_model=list[AssessmentSummary],
    summary="List assessments for a specific module",
)
async def list_module_assessments(
    module_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> list[AssessmentSummary]:
    mod = await session.get(ClinicalModuleModel, module_id)
    if not mod:
        raise HTTPException(status_code=404, detail="Module not found")
    result = await session.execute(
        select(ClinicalAssessmentModel)
        .where(ClinicalAssessmentModel.module_id == module_id)
        .order_by(ClinicalAssessmentModel.level, ClinicalAssessmentModel.assessment_code)
    )
    rows = result.scalars().all()
    return [
        AssessmentSummary(
            id=a.id,
            assessment_code=a.assessment_code,
            module_code=mod.module_code,
            level=a.level,
            is_user_assignable=a.is_user_assignable,
            name=a.name,
            client_friendly_name=a.client_friendly_name,
            description=a.description,
            estimated_duration=a.estimated_duration,
            question_count=len(a.question_graph.get("nodes", [])) if isinstance(a.question_graph, dict) else 0,
        )
        for a in rows
    ]


@router.get(
    "/assessments/{assessment_id}/question-graph",
    response_model=AssessmentQuestionGraph,
    summary="Get the question graph (DAG) for a specific assessment",
)
async def get_assessment_question_graph(
    assessment_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_CLINICAL_MODELS.value)),
    session: AsyncSession = Depends(get_db),
) -> AssessmentQuestionGraph:
    result = await session.execute(
        select(ClinicalAssessmentModel, ClinicalModuleModel.module_code)
        .join(ClinicalModuleModel, ClinicalAssessmentModel.module_id == ClinicalModuleModel.id)
        .where(ClinicalAssessmentModel.id == assessment_id)
    )
    row = result.one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Assessment not found")
    a, module_code = row
    return AssessmentQuestionGraph(
        id=a.id,
        assessment_code=a.assessment_code,
        name=a.name,
        module_code=module_code,
        question_graph=a.question_graph,
    )


# ── catalog (for providers) ─────────────────────────────────────────────


@router.get(
    "/catalog",
    response_model=list[CatalogAssessment],
    summary="List assignable assessments for a clinical model version",
)
async def get_catalog(
    model_version_id: uuid.UUID | None = Query(
        None,
        description=(
            "Clinical model version to source assessments from. "
            "When omitted, the latest published model is used, and if none exist "
            "the most recently created model (any status) is used as a fallback."
        ),
    ),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_PATIENTS.value)),
    session: AsyncSession = Depends(get_db),
) -> list[CatalogAssessment]:
    mv: ClinicalModelVersionModel | None = None

    if model_version_id is not None:
        result = await session.execute(
            select(ClinicalModelVersionModel).where(
                ClinicalModelVersionModel.id == model_version_id
            )
        )
        mv = result.scalar_one_or_none()
    else:
        published = await session.execute(
            select(ClinicalModelVersionModel)
            .where(ClinicalModelVersionModel.status == "published")
            .order_by(ClinicalModelVersionModel.published_at.desc())
            .limit(1)
        )
        mv = published.scalar_one_or_none()
        if mv is None:
            # Fallback: pick the most recently created model, regardless of status,
            # so the catalog is usable during authoring/pre-publish workflows.
            any_model = await session.execute(
                select(ClinicalModelVersionModel)
                .order_by(ClinicalModelVersionModel.created_at.desc())
                .limit(1)
            )
            mv = any_model.scalar_one_or_none()

    if mv is None:
        return []

    result = await session.execute(
        select(ClinicalAssessmentModel, ClinicalModuleModel.name, ClinicalModuleModel.module_code)
        .join(ClinicalModuleModel)
        .where(ClinicalModuleModel.model_version_id == mv.id)
        .order_by(ClinicalModuleModel.module_code, ClinicalAssessmentModel.assessment_code)
    )
    rows = result.all()
    return [
        CatalogAssessment(
            assessment_code=a.assessment_code,
            name=a.name,
            client_friendly_name=a.client_friendly_name,
            estimated_duration=a.estimated_duration,
            level=a.level,
            module_name=mod_name,
            module_code=mod_code,
        )
        for a, mod_name, mod_code in rows
    ]


# ── screening session management (Studio) ────────────────────────────────


@router.post(
    "/sessions",
    response_model=AssignAssessmentResponse,
    summary="Assign an assessment to a patient (creates Task + ScreeningSession)",
)
async def assign_assessment(
    body: AssignAssessmentRequest,
    user: CurrentUser = Depends(require_permission(Permission.ASSIGN_ASSESSMENTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> AssignAssessmentResponse:
    try:
        result = await screening_service.assign_assessment(
            session,
            patient_id=body.patient_id,
            episode_id=body.episode_id,
            assessment_code=body.assessment_code,
            model_version_id=body.model_version_id,
            assigned_by=user.provider_id or user.account_id,
        )
        await session.commit()
    except screening_service.ScreeningError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return AssignAssessmentResponse(
        session_id=result["session_id"],
        task_id=result["task_id"],
        token=result["token"],
        assessment_code=result["assessment_code"],
        status=result["status"],
        total_count=result.get("total_count"),
        portal_url=f"/a/{result['token']}/assessment",
    )


@router.post(
    "/queues",
    response_model=CreateQueueResponse,
    summary=(
        "Create an assessment queue: one shareable URL that walks the "
        "patient through an ordered list of assessments."
    ),
)
async def create_assessment_queue(
    body: CreateQueueRequest,
    user: CurrentUser = Depends(require_permission(Permission.ASSIGN_ASSESSMENTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> CreateQueueResponse:
    try:
        result = await screening_service.create_queue(
            session,
            patient_id=body.patient_id,
            episode_id=body.episode_id,
            items=[item.model_dump() for item in body.items],
            created_by=user.provider_id or user.account_id,
        )
        await session.commit()
    except screening_service.ScreeningError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return CreateQueueResponse(
        queue_id=result["queue_id"],
        queue_token=result["queue_token"],
        portal_url=f"/q/{result['queue_token']}",
        items=[QueueItemResponse(**item) for item in result["items"]],
    )


@router.get(
    "/sessions/{session_id}",
    response_model=ScreeningSessionResponse,
    summary="Get screening session details",
)
async def get_session_detail(
    session_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> ScreeningSessionResponse:
    try:
        detail = await screening_service.get_session_detail(session, session_id=session_id)
    except screening_service.ScreeningError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return ScreeningSessionResponse(**detail)


@router.get(
    "/patients/{patient_id}/sessions",
    response_model=list[ScreeningSessionSummary],
    summary="List screening sessions for a patient",
)
async def list_patient_sessions(
    patient_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> list[ScreeningSessionSummary]:
    sessions_list = await screening_service.list_patient_sessions(
        session, patient_id=patient_id
    )
    return [ScreeningSessionSummary(**s) for s in sessions_list]
