"""Reporting API routes — list, get, generate, revoke, addendums, PDF."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.api.dependencies import get_tenant, get_tenant_session
from neoptio.infrastructure.auth.middleware import CurrentUser, require_permission
from neoptio.modules.identity.application.display_name import resolve_account_display_name
from neoptio.modules.identity.domain.enums import Permission
from neoptio.shared_kernel.types import TenantContext

from neoptio.modules.governance.application.template_resolution import (
    resolve_active_template,
)

from ..application import addendum_service, pdf_renderer, reporting_service
from .schemas import (
    AddAddendumRequest,
    GenerateReportRequest,
    ReportAddendumResponse,
    ReportDetailResponse,
    ReportListResponse,
    ReportResponse,
    RevokeReportRequest,
)

router = APIRouter()


@router.get(
    "/reports",
    response_model=ReportListResponse,
    summary="List reports (filter by patient / episode / status)",
)
async def list_reports(
    patient_id: uuid.UUID | None = Query(None),
    episode_id: uuid.UUID | None = Query(None),
    status: str | None = Query(None, pattern="^(issued|superseded|revoked)$"),
    archived: str | None = Query(
        "false",
        pattern="^(true|false|all)$",
        description=(
            "Filter by soft-stash bucket. "
            "'false' (default) = active only, 'true' = stashed only, "
            "'all' = both buckets."
        ),
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> ReportListResponse:
    offset = (page - 1) * page_size
    archived_filter: bool | None
    if archived == "true":
        archived_filter = True
    elif archived == "all":
        archived_filter = None
    else:
        archived_filter = False
    rows = await reporting_service.list_reports(
        session,
        patient_id=patient_id,
        episode_id=episode_id,
        status=status,
        archived=archived_filter,
        limit=page_size,
        offset=offset,
    )
    total = await reporting_service.count_reports(
        session,
        patient_id=patient_id,
        episode_id=episode_id,
        status=status,
        archived=archived_filter,
    )
    return ReportListResponse(
        items=[ReportResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/reports/{report_id}",
    response_model=ReportDetailResponse,
    summary="Get a report + resolved active template + addendums",
)
async def get_report(
    report_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
    tenant: TenantContext = Depends(get_tenant),
) -> ReportDetailResponse:
    try:
        r = await reporting_service.get_report(session, report_id=report_id)
    except reporting_service.ReportingError as e:
        raise HTTPException(status_code=404, detail=str(e))

    resolved = await resolve_active_template(session, org_id=tenant.org_id)
    addendums = await addendum_service.list_addendums(session, report_id=report_id)

    return ReportDetailResponse(
        report=ReportResponse.model_validate(r),
        snapshot=r.snapshot,
        template=resolved.config.model_dump(mode="json"),
        template_version_id=resolved.template_version_id,
        template_source=resolved.source,
        addendums=[ReportAddendumResponse.model_validate(a) for a in addendums],
    )


@router.post(
    "/reports/generate",
    response_model=ReportResponse,
    status_code=201,
    summary="Manually compose (or re-issue) a report for a root session",
)
async def generate_report(
    body: GenerateReportRequest,
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> ReportResponse:
    try:
        r = await reporting_service.issue_report(
            session,
            root_session_id=body.root_session_id,
            trigger="manual",
            issued_by=user.account_id,
        )
        await session.commit()
    except reporting_service.ReportingError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ReportResponse.model_validate(r)


@router.post(
    "/reports/{report_id}/revoke",
    response_model=ReportResponse,
    summary="Revoke a report (admin only)",
)
async def revoke_report(
    report_id: uuid.UUID,
    body: RevokeReportRequest,
    user: CurrentUser = Depends(require_permission(Permission.MANAGE_ORG.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> ReportResponse:
    try:
        r = await reporting_service.revoke_report(
            session,
            report_id=report_id,
            revoked_by=user.account_id,
            reason=body.reason,
        )
        await session.commit()
    except reporting_service.ReportingError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ReportResponse.model_validate(r)


@router.post(
    "/reports/{report_id}/archive",
    response_model=ReportResponse,
    summary='Stash a report (soft hide; reversible, no clinical retraction)',
)
async def archive_report(
    report_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> ReportResponse:
    try:
        r = await reporting_service.archive_report(
            session,
            report_id=report_id,
            archived_by=user.account_id,
        )
        await session.commit()
    except reporting_service.ReportingError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return ReportResponse.model_validate(r)


@router.post(
    "/reports/{report_id}/unarchive",
    response_model=ReportResponse,
    summary="Restore a stashed report back to the active list",
)
async def unarchive_report(
    report_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> ReportResponse:
    try:
        r = await reporting_service.unarchive_report(
            session,
            report_id=report_id,
        )
        await session.commit()
    except reporting_service.ReportingError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return ReportResponse.model_validate(r)


@router.get(
    "/reports/{report_id}/addendums",
    response_model=list[ReportAddendumResponse],
    summary="List addendums for a report",
)
async def list_addendums(
    report_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> list[ReportAddendumResponse]:
    rows = await addendum_service.list_addendums(session, report_id=report_id)
    return [ReportAddendumResponse.model_validate(a) for a in rows]


@router.post(
    "/reports/{report_id}/addendums",
    response_model=ReportAddendumResponse,
    status_code=201,
    summary="Add a clinician addendum to a report",
)
async def add_addendum(
    report_id: uuid.UUID,
    body: AddAddendumRequest,
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
) -> ReportAddendumResponse:
    display = await resolve_account_display_name(
        session, account_id=user.account_id, provider_id=user.provider_id
    )
    try:
        a = await addendum_service.add_addendum(
            session,
            report_id=report_id,
            author_id=user.account_id,
            author_display_name=display,
            body=body.body,
        )
        await session.commit()
    except addendum_service.AddendumError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ReportAddendumResponse.model_validate(a)


@router.get(
    "/reports/{report_id}/pdf",
    summary="Render a report to PDF (WeasyPrint)",
    responses={200: {"content": {"application/pdf": {}}}},
)
async def get_report_pdf(
    report_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
    tenant: TenantContext = Depends(get_tenant),
) -> Response:
    try:
        r = await reporting_service.get_report(session, report_id=report_id)
    except reporting_service.ReportingError as e:
        raise HTTPException(status_code=404, detail=str(e))

    resolved = await resolve_active_template(session, org_id=tenant.org_id)
    try:
        pdf_bytes = pdf_renderer.render(
            snapshot=r.snapshot,
            template=resolved.config.model_dump(mode="json"),
            integrity_hash=r.integrity_hash,
            template_version_id=(
                str(resolved.template_version_id) if resolved.template_version_id else None
            ),
        )
    except RuntimeError as e:
        raise HTTPException(status_code=501, detail=str(e))
    filename = f"report-{report_id}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.get(
    "/reports/{report_id}/html",
    summary="Render a report as a self-contained HTML snapshot",
    responses={200: {"content": {"text/html": {}}}},
)
async def get_report_html(
    report_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS.value)),
    session: AsyncSession = Depends(get_tenant_session),
    tenant: TenantContext = Depends(get_tenant),
) -> Response:
    """Return the snapshot rendered as a standalone HTML document.

    The HTML uses the same TemplateConfig (block order, enabled blocks,
    theme, text overrides) as the in-app viewer and the PDF download, so
    the saved file is an exact, immutable snapshot of the report content
    that can be opened offline in any browser. Unlike /pdf, this endpoint
    has no native dependency on WeasyPrint.
    """
    try:
        r = await reporting_service.get_report(session, report_id=report_id)
    except reporting_service.ReportingError as e:
        raise HTTPException(status_code=404, detail=str(e))

    resolved = await resolve_active_template(session, org_id=tenant.org_id)
    html_body = pdf_renderer.render_html(
        snapshot=r.snapshot,
        template=resolved.config.model_dump(mode="json"),
        integrity_hash=r.integrity_hash,
        template_version_id=(
            str(resolved.template_version_id) if resolved.template_version_id else None
        ),
    )
    filename = f"report-{report_id}.html"
    return Response(
        content=html_body,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
