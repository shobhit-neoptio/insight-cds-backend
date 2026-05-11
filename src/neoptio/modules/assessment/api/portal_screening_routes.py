"""Portal screening routes — token-authenticated endpoints for patient assessments.

No JWT required. The session token in the URL path authenticates the patient
and resolves the tenant schema.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.infrastructure.persistence.database import get_session
from neoptio.infrastructure.persistence.tenant_middleware import set_tenant_search_path
from neoptio.shared_kernel.types import TenantContext

from ..application import screening_service
from ..application.screening_service import ScreeningError
from .schemas import (
    CompletionResponse,
    PortalSessionInfo,
    QueueInfoResponse,
    QueueItemResponse,
    QuestionResponse,
    SaveExitResponse,
    SubmitAnswerRequest,
)

router = APIRouter(prefix="/screening", tags=["portal-screening"])


async def _resolve_tenant_for_token(
    token: str, session: AsyncSession
) -> None:
    """Find which tenant schema owns this token and set the search_path.

    Iterates tenant schemas to find the screening_sessions row.
    """
    schemas = await session.execute(
        text(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name LIKE 'tenant_%' ORDER BY schema_name"
        )
    )
    for (schema_name,) in schemas.fetchall():
        row = await session.execute(
            text(f'SELECT id FROM "{schema_name}".screening_sessions WHERE token = :token'),
            {"token": token},
        )
        if row.scalar_one_or_none() is not None:
            ctx = TenantContext(
                org_id=None,  # type: ignore[arg-type]
                schema_name=schema_name,
            )
            await set_tenant_search_path(session, ctx)
            return

    raise HTTPException(status_code=404, detail="Invalid session token")


async def _resolve_tenant_for_queue_token(
    token: str, session: AsyncSession
) -> None:
    """Find which tenant schema owns this queue token and set search_path.

    Mirrors ``_resolve_tenant_for_token`` but searches the
    ``assessment_queues`` table instead. Used by the queue landing
    endpoint so a clinician-shared ``/q/<token>`` URL can be resolved
    without the patient knowing which tenant they belong to.
    """
    schemas = await session.execute(
        text(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name LIKE 'tenant_%' ORDER BY schema_name"
        )
    )
    for (schema_name,) in schemas.fetchall():
        row = await session.execute(
            text(
                f'SELECT id FROM "{schema_name}".assessment_queues WHERE token = :token'
            ),
            {"token": token},
        )
        if row.scalar_one_or_none() is not None:
            ctx = TenantContext(
                org_id=None,  # type: ignore[arg-type]
                schema_name=schema_name,
            )
            await set_tenant_search_path(session, ctx)
            return

    raise HTTPException(status_code=404, detail="Invalid queue token")


@router.get(
    "/queue/{queue_token}",
    response_model=QueueInfoResponse,
    summary=(
        "Resolve a queue token: returns the next active session and "
        "summary so the portal can land the patient on the right page."
    ),
)
async def get_queue_info(
    queue_token: str,
    session: AsyncSession = Depends(get_session),
):
    await _resolve_tenant_for_queue_token(queue_token, session)
    try:
        info = await screening_service.get_queue_info(session, queue_token=queue_token)
    except ScreeningError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return QueueInfoResponse(
        queue_id=info["queue_id"],
        queue_token=info["queue_token"],
        status=info["status"],
        total=info["total"],
        position=info["position"],
        current_session_token=info["current_session_token"],
        chain_complete=info["chain_complete"],
        items=[QueueItemResponse(**item) for item in info["items"]],
    )


@router.get(
    "/{token}/session",
    response_model=PortalSessionInfo,
    summary="Get session info for the portal landing page",
)
async def get_session_info(
    token: str,
    session: AsyncSession = Depends(get_session),
):
    await _resolve_tenant_for_token(token, session)
    try:
        info = await screening_service.get_session_info(session, token=token)
    except ScreeningError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return PortalSessionInfo(**info)


@router.post(
    "/{token}/begin",
    response_model=QuestionResponse,
    summary="Start or resume an assessment — returns first/current question",
)
async def begin_assessment(
    token: str,
    session: AsyncSession = Depends(get_session),
):
    await _resolve_tenant_for_token(token, session)
    try:
        question = await screening_service.begin_session(session, token=token)
        await session.commit()
    except ScreeningError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if question.get("complete"):
        return QuestionResponse(
            id="",
            text="",
            responseType="",
            complete=True,
            next_token=question.get("next_token"),
            chain_complete=question.get("chain_complete", False),
            queue_token=question.get("queue_token"),
        )
    return QuestionResponse(**question)


@router.get(
    "/{token}/question",
    response_model=QuestionResponse,
    summary="Get the current question without advancing",
)
async def get_current_question(
    token: str,
    session: AsyncSession = Depends(get_session),
):
    await _resolve_tenant_for_token(token, session)
    try:
        question = await screening_service.get_current_question(session, token=token)
    except ScreeningError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if question.get("complete"):
        return QuestionResponse(id="", text="", responseType="", complete=True)
    return QuestionResponse(**question)


@router.post(
    "/{token}/answer",
    response_model=QuestionResponse,
    summary="Submit an answer and get the next question",
)
async def submit_answer(
    token: str,
    body: SubmitAnswerRequest,
    session: AsyncSession = Depends(get_session),
):
    await _resolve_tenant_for_token(token, session)
    try:
        result = await screening_service.submit_response(
            session,
            token=token,
            node_id=body.node_id,
            response_value=body.response_value,
        )
        await session.commit()
    except ScreeningError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if result.get("complete"):
        return QuestionResponse(
            id="",
            text="",
            responseType="",
            complete=True,
            progress={"session_id": str(result["session_id"])},
            next_token=result.get("next_token"),
            chain_complete=result.get("chain_complete", False),
            queue_token=result.get("queue_token"),
        )
    return QuestionResponse(**result)


@router.post(
    "/{token}/complete",
    response_model=CompletionResponse,
    summary="Finalize the session — run algorithms and return findings",
)
async def complete_assessment(
    token: str,
    session: AsyncSession = Depends(get_session),
):
    await _resolve_tenant_for_token(token, session)
    try:
        result = await screening_service.complete_session(session, token=token)
        await session.commit()
    except ScreeningError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return CompletionResponse(**result)


@router.post(
    "/{token}/save",
    response_model=SaveExitResponse,
    summary="Save progress and exit (interrupts session for later resumption)",
)
async def save_and_exit(
    token: str,
    session: AsyncSession = Depends(get_session),
):
    await _resolve_tenant_for_token(token, session)
    try:
        result = await screening_service.save_and_exit(session, token=token)
        await session.commit()
    except ScreeningError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return SaveExitResponse(**result)
