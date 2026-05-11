"""Governance API routes — report template management with approval workflow."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from neoptio.api.dependencies import get_db
from neoptio.infrastructure.auth.middleware import CurrentUser, require_permission
from neoptio.modules.identity.domain.enums import Permission

from ..domain.cds_compliance import check_template_config
from ..domain.template_config import DEFAULT_TEMPLATE_CONFIG, TemplateConfig
from ..infrastructure.models import ReportTemplateModel, ReportTemplateVersionModel
from .schemas import (
    ComplianceReportSchema,
    CreateTemplateRequest,
    CreateVersionRequest,
    GovernanceSummary,
    PreviewRequest,
    PreviewResponse,
    ReviewRequest,
    StatusTransitionResponse,
    TemplateDetail,
    TemplateSummary,
    UpdateVersionRequest,
    VersionDetail,
    VersionSummary,
)

logger = logging.getLogger(__name__)
router = APIRouter()

# Cap on retries when racing two `create_version` calls for the same template.
_VERSION_CREATE_MAX_RETRIES = 5


# ── helpers ──────────────────────────────────────────────────────────────


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _derive_active_version(
    versions: list[ReportTemplateVersionModel],
) -> ReportTemplateVersionModel | None:
    """Pick the "active" version surfaced by the legacy template-list views.

    Per scope, "active" means: the latest approved, non-retired version.
    For listing purposes (no org context) we surface the **system-scope**
    active version — that is the platform default, the one every org sees
    unless they ship an explicit org-scope override. This makes the legacy
    "ACTIVE: vN" badge meaningful again instead of "whatever was approved
    last regardless of scope".
    """
    candidates = [
        v
        for v in versions
        if v.scope == "system"
        and v.status == "approved"
        and v.retired_at is None
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda v: v.version_number, reverse=True)
    return candidates[0]


def _template_summary(t: ReportTemplateModel, versions_count: int = 0) -> TemplateSummary:
    active = _derive_active_version(list(t.versions or []))
    return TemplateSummary(
        id=t.id,
        code=t.code,
        name=t.name,
        description=t.description,
        active_version_id=active.id if active else None,
        active_version=active.version if active else None,
        active_status=active.status if active else None,
        versions_count=versions_count,
        created_at=_iso(t.created_at),
    )


def _version_summary(v: ReportTemplateVersionModel) -> VersionSummary:
    return VersionSummary(
        id=v.id,
        template_id=v.template_id,
        version=v.version,
        version_number=v.version_number,
        template_type=v.template_type,
        category=v.category,
        status=v.status,
        content_type=v.content_type,
        theme_name=v.theme_name,
        scope=v.scope,
        org_id=v.org_id,
        submitted_at=_iso(v.submitted_at),
        submitted_by=v.submitted_by,
        reviewed_at=_iso(v.reviewed_at),
        reviewed_by=v.reviewed_by,
        created_by=v.created_by,
        created_at=_iso(v.created_at),
    )


def _version_detail(v: ReportTemplateVersionModel) -> VersionDetail:
    return VersionDetail(
        id=v.id,
        template_id=v.template_id,
        version=v.version,
        version_number=v.version_number,
        template_type=v.template_type,
        category=v.category,
        status=v.status,
        content_type=v.content_type,
        content_html=v.content_html,
        theme_name=v.theme_name,
        scope=v.scope,
        org_id=v.org_id,
        sections_json=v.sections_json,
        bindings_json=v.bindings_json,
        config_json=v.config_json,
        preview_snapshot_id=v.preview_snapshot_id,
        submitted_at=_iso(v.submitted_at),
        submitted_by=v.submitted_by,
        reviewed_at=_iso(v.reviewed_at),
        reviewed_by=v.reviewed_by,
        review_notes=v.review_notes,
        retired_at=_iso(v.retired_at),
        retired_by=v.retired_by,
        created_by=v.created_by,
        created_at=_iso(v.created_at),
        updated_at=_iso(v.updated_at),
    )


def _parse_config_or_400(config_json: dict[str, object] | None) -> TemplateConfig:
    """Strict parse for the create/update path.

    Unlike the resolver's `_safe_parse` (which falls back silently to keep
    rendering working in production), the API write path must reject bad
    config eagerly so authors see the schema error.
    """
    if not config_json:
        return DEFAULT_TEMPLATE_CONFIG
    try:
        return TemplateConfig.model_validate(config_json)
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid config_json: {exc}",
        )


async def _get_template_or_404(
    session: AsyncSession, template_id: uuid.UUID
) -> ReportTemplateModel:
    result = await session.execute(
        select(ReportTemplateModel)
        .options(selectinload(ReportTemplateModel.versions))
        .where(ReportTemplateModel.id == template_id)
    )
    t = result.scalar_one_or_none()
    if t is None:
        raise HTTPException(status_code=404, detail="Template not found")
    return t


async def _get_version_or_404(
    session: AsyncSession, version_id: uuid.UUID
) -> ReportTemplateVersionModel:
    result = await session.execute(
        select(ReportTemplateVersionModel).where(
            ReportTemplateVersionModel.id == version_id
        )
    )
    v = result.scalar_one_or_none()
    if v is None:
        raise HTTPException(status_code=404, detail="Template version not found")
    return v


def _validate_scope_payload(scope: str, org_id: uuid.UUID | None) -> None:
    if scope not in ("system", "org"):
        raise HTTPException(status_code=422, detail="scope must be 'system' or 'org'")
    if scope == "org" and org_id is None:
        raise HTTPException(status_code=422, detail="scope='org' requires org_id")
    if scope == "system" and org_id is not None:
        raise HTTPException(
            status_code=422, detail="scope='system' must not set org_id"
        )


# ── dashboard ────────────────────────────────────────────────────────────


@router.get(
    "/summary",
    response_model=GovernanceSummary,
    summary="Get governance dashboard counts",
)
async def get_summary(
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> GovernanceSummary:
    template_count = (
        await session.execute(
            select(func.count()).select_from(ReportTemplateModel)
        )
    ).scalar_one()

    pending_count = (
        await session.execute(
            select(func.count())
            .select_from(ReportTemplateVersionModel)
            .where(ReportTemplateVersionModel.status == "pending_review")
        )
    ).scalar_one()

    approved_count = (
        await session.execute(
            select(func.count())
            .select_from(ReportTemplateVersionModel)
            .where(ReportTemplateVersionModel.status == "approved")
        )
    ).scalar_one()

    draft_count = (
        await session.execute(
            select(func.count())
            .select_from(ReportTemplateVersionModel)
            .where(ReportTemplateVersionModel.status == "draft")
        )
    ).scalar_one()

    return GovernanceSummary(
        template_count=template_count,
        pending_count=pending_count,
        approved_count=approved_count,
        draft_count=draft_count,
    )


# ── templates CRUD ──────────────────────────────────────────────────────


@router.get(
    "/templates",
    response_model=list[TemplateSummary],
    summary="List all report templates",
)
async def list_templates(
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> list[TemplateSummary]:
    result = await session.execute(
        select(ReportTemplateModel)
        .options(selectinload(ReportTemplateModel.versions))
        .order_by(ReportTemplateModel.name)
    )
    templates = result.scalars().all()

    return [_template_summary(t, versions_count=len(t.versions)) for t in templates]


@router.post(
    "/templates",
    response_model=TemplateSummary,
    status_code=201,
    summary="Create a new report template",
)
async def create_template(
    body: CreateTemplateRequest,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> TemplateSummary:
    existing = await session.execute(
        select(ReportTemplateModel).where(ReportTemplateModel.code == body.code)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=409, detail=f"Template with code '{body.code}' already exists"
        )

    template = ReportTemplateModel(
        code=body.code,
        name=body.name,
        description=body.description,
        created_by=user.account_id,
    )
    session.add(template)
    await session.flush()
    await session.commit()

    return _template_summary(template, versions_count=0)


@router.get(
    "/templates/{template_id}",
    response_model=TemplateDetail,
    summary="Get template details with version list",
)
async def get_template(
    template_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> TemplateDetail:
    t = await _get_template_or_404(session, template_id)
    summary = _template_summary(t, versions_count=len(t.versions))

    return TemplateDetail(
        **summary.model_dump(),
        created_by=t.created_by,
        updated_at=_iso(t.updated_at),
    )


# ── template versions ───────────────────────────────────────────────────


@router.get(
    "/templates/{template_id}/versions",
    response_model=list[VersionSummary],
    summary="List all versions of a template",
)
async def list_versions(
    template_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> list[VersionSummary]:
    await _get_template_or_404(session, template_id)

    result = await session.execute(
        select(ReportTemplateVersionModel)
        .where(ReportTemplateVersionModel.template_id == template_id)
        .order_by(ReportTemplateVersionModel.version_number.desc())
    )
    versions = result.scalars().all()
    return [_version_summary(v) for v in versions]


@router.post(
    "/templates/{template_id}/versions",
    response_model=VersionDetail,
    status_code=201,
    summary="Create a new draft version",
)
async def create_version(
    template_id: uuid.UUID,
    body: CreateVersionRequest,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> VersionDetail:
    await _get_template_or_404(session, template_id)

    existing = await session.execute(
        select(ReportTemplateVersionModel).where(
            ReportTemplateVersionModel.template_id == template_id,
            ReportTemplateVersionModel.version == body.version,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail=f"Version '{body.version}' already exists for this template",
        )

    _validate_scope_payload(body.scope, body.org_id)

    cfg = _parse_config_or_400(body.config_json)

    last_error: IntegrityError | None = None
    for attempt in range(_VERSION_CREATE_MAX_RETRIES):
        max_num = (
            await session.execute(
                select(func.max(ReportTemplateVersionModel.version_number)).where(
                    ReportTemplateVersionModel.template_id == template_id
                )
            )
        ).scalar_one()
        next_num = (max_num or 0) + 1

        version = ReportTemplateVersionModel(
            template_id=template_id,
            version=body.version,
            version_number=next_num,
            template_type=body.template_type,
            category=body.category,
            content_type=body.content_type,
            content_html=body.content_html,
            theme_name=body.theme_name,
            sections_json=body.sections_json,
            bindings_json=body.bindings_json,
            scope=body.scope,
            org_id=body.org_id,
            config_json=cfg.model_dump(),
            preview_snapshot_id=body.preview_snapshot_id,
            status="draft",
            created_by=user.account_id,
        )
        session.add(version)
        try:
            await session.flush()
            await session.commit()
            return _version_detail(version)
        except IntegrityError as exc:
            await session.rollback()
            last_error = exc
            logger.warning(
                "create_version race for template %s on attempt %d/%d: %s",
                template_id,
                attempt + 1,
                _VERSION_CREATE_MAX_RETRIES,
                exc,
            )
            continue

    raise HTTPException(
        status_code=409,
        detail=(
            "Could not allocate a unique version_number after "
            f"{_VERSION_CREATE_MAX_RETRIES} attempts; another writer keeps "
            "winning the race. Retry."
        ),
    ) from last_error


@router.get(
    "/template-versions/{version_id}",
    response_model=VersionDetail,
    summary="Get version details including content",
)
async def get_version(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> VersionDetail:
    v = await _get_version_or_404(session, version_id)
    return _version_detail(v)


@router.put(
    "/template-versions/{version_id}",
    response_model=VersionDetail,
    summary="Update a draft version's content",
)
async def update_version(
    version_id: uuid.UUID,
    body: UpdateVersionRequest,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> VersionDetail:
    v = await _get_version_or_404(session, version_id)

    if v.status != "draft":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot edit version in '{v.status}' status — only drafts can be edited",
        )

    if body.content_html is not None:
        v.content_html = body.content_html
    if body.theme_name is not None:
        v.theme_name = body.theme_name
    if body.sections_json is not None:
        v.sections_json = body.sections_json
    if body.bindings_json is not None:
        v.bindings_json = body.bindings_json
    if body.config_json is not None:
        v.config_json = _parse_config_or_400(body.config_json).model_dump()
    if body.preview_snapshot_id is not None:
        v.preview_snapshot_id = body.preview_snapshot_id

    await session.commit()
    return _version_detail(v)


# ── lifecycle transitions ────────────────────────────────────────────────


@router.post(
    "/template-versions/{version_id}/submit",
    response_model=StatusTransitionResponse,
    summary=(
        "Submit a draft for review (draft → pending_review). "
        "Refuses non-compliant configs so reviewers don't waste cycles."
    ),
)
async def submit_for_review(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> StatusTransitionResponse:
    v = await _get_version_or_404(session, version_id)

    if v.status != "draft":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot submit version in '{v.status}' status — must be 'draft'",
        )

    cfg = _parse_config_or_400(v.config_json)
    compliance = check_template_config(cfg)
    if not compliance.ok:
        raise HTTPException(
            status_code=422,
            detail={
                "message": (
                    "Template fails CDS compliance checks. Fix the errors and "
                    "resubmit."
                ),
                "errors": compliance.errors,
                "warnings": compliance.warnings,
            },
        )

    now = datetime.now(timezone.utc)
    v.status = "pending_review"
    v.submitted_at = now
    v.submitted_by = user.account_id
    await session.commit()

    return StatusTransitionResponse(id=v.id, status="pending_review", transitioned_at=now.isoformat())


@router.post(
    "/template-versions/{version_id}/approve",
    response_model=StatusTransitionResponse,
    summary="Approve a version (pending_review → approved)",
)
async def approve_version(
    version_id: uuid.UUID,
    body: ReviewRequest | None = None,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> StatusTransitionResponse:
    v = await _get_version_or_404(session, version_id)

    if v.status != "pending_review":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot approve version in '{v.status}' status — must be 'pending_review'",
        )

    cfg = _parse_config_or_400(v.config_json)
    compliance = check_template_config(cfg)
    if not compliance.ok:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Template fails CDS compliance checks.",
                "errors": compliance.errors,
                "warnings": compliance.warnings,
            },
        )

    now = datetime.now(timezone.utc)
    v.status = "approved"
    v.reviewed_at = now
    v.reviewed_by = user.account_id
    if body and body.review_notes:
        v.review_notes = body.review_notes

    # NOTE: We deliberately no longer write `template.active_version_id`.
    # That field used to be "last approved regardless of scope/org", which is
    # misleading per-org and is never consulted by the resolver. The
    # `/templates` summary now derives it from the version list (latest
    # approved system-scope) on read.

    try:
        await session.commit()
    except IntegrityError as exc:
        # Partial unique index `uq_rtv_one_active_per_*` (system|org)
        # caught us — there is already an approved version for this
        # (template, scope[, org]). Surface a 409 so the caller knows to
        # retire the previous approved version first.
        await session.rollback()
        logger.warning(
            "approve_version conflict for version %s: %s", version_id, exc
        )
        raise HTTPException(
            status_code=409,
            detail=(
                "Another approved version already exists for this template "
                "in this scope. Retire it before approving a new one."
            ),
        ) from exc

    return StatusTransitionResponse(id=v.id, status="approved", transitioned_at=now.isoformat())


@router.post(
    "/template-versions/{version_id}/reject",
    response_model=StatusTransitionResponse,
    summary="Reject a version back to draft (pending_review → draft)",
)
async def reject_version(
    version_id: uuid.UUID,
    body: ReviewRequest | None = None,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> StatusTransitionResponse:
    v = await _get_version_or_404(session, version_id)

    if v.status != "pending_review":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot reject version in '{v.status}' status — must be 'pending_review'",
        )

    now = datetime.now(timezone.utc)
    v.status = "draft"
    v.reviewed_at = now
    v.reviewed_by = user.account_id
    v.submitted_at = None
    v.submitted_by = None
    if body and body.review_notes:
        v.review_notes = body.review_notes

    await session.commit()

    return StatusTransitionResponse(id=v.id, status="draft", transitioned_at=now.isoformat())


@router.post(
    "/template-versions/{version_id}/retire",
    response_model=StatusTransitionResponse,
    summary="Retire an approved version (approved → retired)",
)
async def retire_version(
    version_id: uuid.UUID,
    body: ReviewRequest | None = None,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> StatusTransitionResponse:
    v = await _get_version_or_404(session, version_id)

    if v.status != "approved":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot retire version in '{v.status}' status — must be 'approved'",
        )

    now = datetime.now(timezone.utc)
    v.status = "retired"
    v.retired_at = now
    v.retired_by = user.account_id
    if body and body.review_notes:
        v.review_notes = body.review_notes

    # See approve_version: `active_version_id` is derived, not stored.
    await session.commit()

    return StatusTransitionResponse(id=v.id, status="retired", transitioned_at=now.isoformat())


# ── review queue ─────────────────────────────────────────────────────────


@router.get(
    "/review-queue",
    response_model=list[VersionSummary],
    summary="List all versions pending review",
)
async def get_review_queue(
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> list[VersionSummary]:
    result = await session.execute(
        select(ReportTemplateVersionModel)
        .where(ReportTemplateVersionModel.status == "pending_review")
        .order_by(ReportTemplateVersionModel.submitted_at.asc())
    )
    versions = result.scalars().all()
    return [_version_summary(v) for v in versions]


# ── CDS compliance + preview ─────────────────────────────────────────────


@router.get(
    "/template-versions/{version_id}/compliance",
    response_model=ComplianceReportSchema,
    summary="Run CDS compliance checks against a version's config_json",
)
async def check_version_compliance(
    version_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> ComplianceReportSchema:
    v = await _get_version_or_404(session, version_id)
    cfg = _parse_config_or_400(v.config_json)
    report = check_template_config(cfg)
    return ComplianceReportSchema(ok=report.ok, errors=report.errors, warnings=report.warnings)


@router.post(
    "/template-versions/{version_id}/preview",
    response_model=PreviewResponse,
    summary=(
        "Return a snapshot+template bundle suitable for live preview. "
        "If snapshot_id is omitted, the version's preview_snapshot_id is used. "
        "If neither is available, a structurally-valid synthetic snapshot is "
        "returned so the builder can render every block."
    ),
)
async def preview_version(
    version_id: uuid.UUID,
    body: PreviewRequest | None = None,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_TEMPLATES.value)),
    session: AsyncSession = Depends(get_db),
) -> PreviewResponse:
    v = await _get_version_or_404(session, version_id)

    candidate_config_json = (
        body.config_json if (body and body.config_json is not None) else v.config_json
    )
    cfg = _parse_config_or_400(candidate_config_json)
    compliance = check_template_config(cfg)

    # Governance lives in `shared`; reports live in tenant schemas. Local
    # import keeps the cross-module SQLAlchemy metadata loose.
    from neoptio.modules.reporting.infrastructure.models import ReportModel

    snapshot_id = (body.snapshot_id if body else None) or v.preview_snapshot_id
    snapshot_data: dict[str, object] | None = None
    if snapshot_id is not None:
        row = await session.execute(
            select(ReportModel).where(ReportModel.id == snapshot_id)
        )
        report = row.scalar_one_or_none()
        if report is not None:
            snapshot_data = report.snapshot

    if snapshot_data is None:
        snapshot_data = _synthetic_preview_snapshot()

    return PreviewResponse(
        snapshot=snapshot_data,
        template=cfg.model_dump(),
        compliance=ComplianceReportSchema(
            ok=compliance.ok,
            errors=compliance.errors,
            warnings=compliance.warnings,
        ),
    )


def _synthetic_preview_snapshot() -> dict[str, object]:
    """Return a representative `ReportSnapshot` for builder previews.

    We round-trip through the Pydantic model so the shape is *guaranteed*
    to satisfy the FE renderer's strict block contracts (`kind`,
    `spec_driven`, `data`/`items`/`groups`). Loose hand-built dicts are a
    correctness trap — get one field name wrong and the whole renderer
    crashes when the user opens the builder.

    Values are obviously synthetic ("preview-…") so reviewers don't
    mistake the preview for real clinical data.

    The snapshot includes an entry for **every** id in `ALL_BLOCK_IDS`
    (CDS-required + 21-section parity catalogue) so the builder preview
    reflects any section the clinician toggles on. Real reports continue
    to ship only the blocks the Composer actually produces; this function
    is preview-only.
    """
    # Local imports so the governance module's import graph doesn't pull
    # in reporting domain types unconditionally.
    from neoptio.modules.reporting.domain.snapshot import (
        AboutReportBlock,
        AboutReportData,
        AdditionalPathwaysBlock,
        AlgorithmQueueingBlock,
        AppendixInterviewLogBlock,
        CheckItem,
        ClinicalCoherenceBlock,
        ClinicalImpressionsBlock,
        ClinicianConsiderationsBlock,
        ClinicianConsiderationsData,
        ClinicianThemesBlock,
        CompletenessCheckBlock,
        CoverageBlock,
        Demographics,
        DisclaimerBlock,
        DisclaimerData,
        Engagement,
        ExitConditionItem,
        ExitConditionsBlock,
        FactDictionaryBlock,
        FactItem,
        ImprovementRecommendation,
        IntegrityBlock,
        IntegrityData,
        ModelImprovementsBlock,
        PresentingSummaryBlock,
        PresentingSummaryData,
        QueuedAlgorithmItem,
        ReportSnapshot,
        SafetyBlock,
        SignalsBlock,
        SpecComplianceBlock,
        SubjectBlock,
        SubjectBlockData,
        SubjectRef,
        ThemeItem,
    )

    issued_at = datetime(2025, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

    sample_check = CheckItem(
        code="preview-check-1",
        label="Preview check (synthetic)",
        passed=True,
        severity="info",
        detail="Sample row shown only in builder previews.",
        related_node_ids=[],
    )

    snap = ReportSnapshot(
        blocks=[
            # ── CDS-required clinical blocks ──
            SubjectBlock(
                data=SubjectBlockData(
                    patient_id="preview-patient",
                    initials="A.B.",
                    demographics=Demographics(
                        age_years=34,
                        sex="F",
                        language_preference="en",
                    ),
                    episode=SubjectRef(
                        id="preview-episode",
                        code="EP-PREVIEW",
                        title="Preview episode",
                    ),
                    task=SubjectRef(
                        id="preview-task",
                        code="INTAKE",
                        title="Intake assessment (preview)",
                    ),
                    issued_at=issued_at,
                ),
            ),
            ClinicalImpressionsBlock(items=[]),
            AdditionalPathwaysBlock(items=[]),
            SignalsBlock(items=[]),
            SafetyBlock(items=[]),
            CoverageBlock(items=[]),
            IntegrityBlock(
                data=IntegrityData(
                    integrity_hash="preview-" + ("0" * 56),
                    model_version_id="preview-model",
                    ontology_version="preview-1.0",
                    run_fingerprint="preview-fingerprint",
                    schema_version="1",
                    snapshot_generated_at=issued_at,
                ),
            ),
            AppendixInterviewLogBlock(groups=[]),
            # ── 21-section parity blocks (preview placeholders) ──
            DisclaimerBlock(
                data=DisclaimerData(
                    title=None,
                    html=None,  # falls back to template.text_overrides.disclaimer_html
                ),
            ),
            PresentingSummaryBlock(
                data=PresentingSummaryData(
                    summary=(
                        "Preview only — the patient's presenting concerns and a "
                        "short narrative summary will appear here once the assessment "
                        "is completed."
                    ),
                    voice_excerpts=[
                        "I have been feeling overwhelmed at work for several weeks.",
                        "Most nights it takes me a long time to fall asleep.",
                    ],
                ),
            ),
            ClinicianThemesBlock(
                items=[
                    ThemeItem(
                        code="preview-theme-mood",
                        label="Low mood and reduced energy",
                        description="Preview theme — populated once the model identifies recurring patient signals.",
                        supporting_node_ids=[],
                        finding_codes=[],
                    ),
                    ThemeItem(
                        code="preview-theme-sleep",
                        label="Disrupted sleep",
                        description="Preview theme.",
                        supporting_node_ids=[],
                        finding_codes=[],
                    ),
                ],
            ),
            FactDictionaryBlock(
                items=[
                    FactItem(
                        node_id="preview-fact-age",
                        label="Age (self-reported)",
                        value="34",
                        source="patient_voice",
                        category="demographic",
                    ),
                    FactItem(
                        node_id="preview-fact-occupation",
                        label="Occupation",
                        value="Teacher",
                        source="intake",
                        category="history",
                    ),
                ],
            ),
            ClinicalCoherenceBlock(items=[sample_check]),
            CompletenessCheckBlock(items=[sample_check]),
            SpecComplianceBlock(items=[sample_check]),
            ExitConditionsBlock(
                items=[
                    ExitConditionItem(
                        assessment_code="PREVIEW",
                        reason="Preview row — no real exit triggered.",
                        detail="Shown only in the builder preview.",
                    ),
                ],
            ),
            ModelImprovementsBlock(
                items=[
                    ImprovementRecommendation(
                        code="preview-rec-1",
                        title="Preview recommendation",
                        rationale="Synthetic suggestion shown only in the builder.",
                        severity="low",
                    ),
                ],
            ),
            AlgorithmQueueingBlock(
                items=[
                    QueuedAlgorithmItem(
                        order=1,
                        algorithm_id="preview-algo-1",
                        assessment_code="PREVIEW",
                        triggered_by="preview",
                    ),
                ],
            ),
            ClinicianConsiderationsBlock(
                data=ClinicianConsiderationsData(html=None),
            ),
            AboutReportBlock(
                data=AboutReportData(html=None, generator_version="preview"),
            ),
        ],
        engagement=Engagement(
            narrative_responses_with_text=0,
            narrative_prompts_total=0,
        ),
    )
    return snap.model_dump(mode="json")
