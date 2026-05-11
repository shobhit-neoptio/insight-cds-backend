"""Screening service — orchestrates the full assessment session lifecycle.

Handles: assign, begin, respond, complete (with algorithm chaining),
         save-and-exit, resume, and abandon.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.modules.assessment.domain.dag_walker import (
    build_question_response,
    count_answerable_nodes,
    find_entry_node,
    find_node,
    resolve_next_node,
    score_for_answer,
)
from neoptio.modules.assessment.domain.enums import SessionStatus
from neoptio.modules.assessment.application.dsl_converter import extract_references
from neoptio.modules.assessment.domain.evaluator import evaluate
from neoptio.modules.assessment.infrastructure.models import (
    AssessmentQueueItemModel,
    AssessmentQueueModel,
    ClinicalAlgorithmModel,
    ClinicalAssessmentModel,
    ClinicalEnumerationModel,
    ClinicalModelVersionModel,
    ClinicalModuleModel,
    ScreeningResponseModel,
    ScreeningResultModel,
    ScreeningSessionModel,
)

from neoptio.modules.clinical.infrastructure.models import TaskModel
from neoptio.shared_kernel.events import DomainEvent, event_bus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ScreeningError(Exception):
    pass


# ── helpers ──────────────────────────────────────────────────────────────


async def _load_enumerations(
    session: AsyncSession, model_version_id: uuid.UUID
) -> dict[str, list[dict]]:
    """Load all enumerations for a model version, keyed by enumeration_type."""
    result = await session.execute(
        select(ClinicalEnumerationModel)
        .where(ClinicalEnumerationModel.model_version_id == model_version_id)
        .order_by(ClinicalEnumerationModel.enumeration_type, ClinicalEnumerationModel.seq)
    )
    enums: dict[str, list[dict]] = {}
    for e in result.scalars().all():
        enums.setdefault(e.enumeration_type, []).append(
            {"value": e.value, "derived_value": e.derived_value, "seq": e.seq}
        )
    return enums


async def _load_question_graph(
    session: AsyncSession, model_version_id: uuid.UUID, assessment_code: str
) -> list[dict]:
    """Load the question_graph JSONB for a specific assessment."""
    result = await session.execute(
        select(ClinicalAssessmentModel.question_graph)
        .join(ClinicalModuleModel)
        .where(
            ClinicalModuleModel.model_version_id == model_version_id,
            ClinicalAssessmentModel.assessment_code == assessment_code,
        )
    )
    graph = result.scalar_one_or_none()
    if graph is None:
        raise ScreeningError(f"Assessment '{assessment_code}' not found in model version")
    if isinstance(graph, dict):
        return graph.get("nodes", [])
    return graph


async def _get_session_or_raise(
    session: AsyncSession, session_id: uuid.UUID
) -> ScreeningSessionModel:
    result = await session.execute(
        select(ScreeningSessionModel).where(ScreeningSessionModel.id == session_id)
    )
    ss = result.scalar_one_or_none()
    if ss is None:
        raise ScreeningError("Screening session not found")
    return ss


async def _get_session_by_token_or_raise(
    session: AsyncSession, token: str
) -> ScreeningSessionModel:
    result = await session.execute(
        select(ScreeningSessionModel).where(ScreeningSessionModel.token == token)
    )
    ss = result.scalar_one_or_none()
    if ss is None:
        raise ScreeningError("Invalid or expired session token")
    return ss


async def _find_next_open_session_in_task(
    session: AsyncSession, *, task_id: uuid.UUID
) -> ScreeningSessionModel | None:
    """Return the next answerable session in the same task chain, if any.

    Used by legacy ``/a/<session_token>`` URLs that were minted before
    queues existed, so a single stable token URL can transparently
    advance the patient through every chained follow-up assessment that
    fired during ``complete_session``. We only consider sessions that
    are still capable of accepting input (assigned, in_progress, or
    interrupted); completed and abandoned ones are skipped. Ordering by
    ``created_at`` mirrors the order child sessions were enqueued in
    the chain, so the patient always lands on the oldest still-open
    assessment first.
    """
    open_statuses = [
        SessionStatus.ASSIGNED.value,
        SessionStatus.IN_PROGRESS.value,
        SessionStatus.INTERRUPTED.value,
    ]
    result = await session.execute(
        select(ScreeningSessionModel)
        .where(
            ScreeningSessionModel.task_id == task_id,
            ScreeningSessionModel.status.in_(open_statuses),
        )
        .order_by(ScreeningSessionModel.created_at, ScreeningSessionModel.id)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _find_next_open_session_in_queue(
    session: AsyncSession, *, queue_id: uuid.UUID
) -> ScreeningSessionModel | None:
    """Return the next answerable session in the queue, ordered by position.

    The queue is the canonical primitive for portal navigation: a
    clinician shares ``/q/<queue_token>`` and every visit lands the
    patient on the oldest still-open queue item. Completed and
    abandoned items are skipped; auto-recommended children appended by
    ``complete_session`` slot in at the end of the queue, so the
    patient continues straight into them once their parent is done.
    """
    open_statuses = [
        SessionStatus.ASSIGNED.value,
        SessionStatus.IN_PROGRESS.value,
        SessionStatus.INTERRUPTED.value,
    ]
    result = await session.execute(
        select(ScreeningSessionModel)
        .join(
            AssessmentQueueItemModel,
            AssessmentQueueItemModel.session_id == ScreeningSessionModel.id,
        )
        .where(
            AssessmentQueueItemModel.queue_id == queue_id,
            ScreeningSessionModel.status.in_(open_statuses),
        )
        .order_by(AssessmentQueueItemModel.position)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _get_queue_for_session(
    session: AsyncSession, session_id: uuid.UUID
) -> AssessmentQueueModel | None:
    """Return the queue this session belongs to, or None for legacy sessions."""
    result = await session.execute(
        select(AssessmentQueueModel)
        .join(
            AssessmentQueueItemModel,
            AssessmentQueueItemModel.queue_id == AssessmentQueueModel.id,
        )
        .where(AssessmentQueueItemModel.session_id == session_id)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _get_queue_position_for_session(
    session: AsyncSession, *, queue_id: uuid.UUID, session_id: uuid.UUID
) -> int | None:
    """Return the 1-based position of a session within its queue."""
    result = await session.execute(
        select(AssessmentQueueItemModel.position).where(
            AssessmentQueueItemModel.queue_id == queue_id,
            AssessmentQueueItemModel.session_id == session_id,
        )
    )
    return result.scalar_one_or_none()


async def _count_queue_items(
    session: AsyncSession, *, queue_id: uuid.UUID
) -> int:
    """Return the total number of items in a queue."""
    from sqlalchemy import func

    result = await session.execute(
        select(func.count(AssessmentQueueItemModel.id)).where(
            AssessmentQueueItemModel.queue_id == queue_id
        )
    )
    return int(result.scalar() or 0)


async def _next_queue_position(
    session: AsyncSession, *, queue_id: uuid.UUID
) -> int:
    """Return the next free position number for a queue (1-based)."""
    from sqlalchemy import func

    result = await session.execute(
        select(func.coalesce(func.max(AssessmentQueueItemModel.position), 0)).where(
            AssessmentQueueItemModel.queue_id == queue_id
        )
    )
    current_max = int(result.scalar() or 0)
    return current_max + 1


# ── public service methods ───────────────────────────────────────────────


async def assign_assessment(
    session: AsyncSession,
    *,
    patient_id: uuid.UUID,
    episode_id: uuid.UUID,
    assessment_code: str,
    model_version_id: uuid.UUID,
    assigned_by: uuid.UUID,
) -> dict[str, Any]:
    """Create a Task + ScreeningSession, return session with portal token."""
    now = _utcnow()

    task = TaskModel(
        id=uuid.uuid4(),
        episode_id=episode_id,
        task_type="assessment",
        title=f"Assessment: {assessment_code}",
        status="requested",
        priority="routine",
        created_by=assigned_by,
        created_at=now,
        updated_at=now,
    )
    session.add(task)
    await session.flush()

    token = secrets.token_urlsafe(32)
    graph = await _load_question_graph(session, model_version_id, assessment_code)
    total = count_answerable_nodes(graph)

    ss = ScreeningSessionModel(
        id=uuid.uuid4(),
        task_id=task.id,
        model_version_id=model_version_id,
        assessment_code=assessment_code,
        token=token,
        assigned_by=assigned_by,
        status=SessionStatus.ASSIGNED.value,
        total_count=total,
        created_at=now,
        updated_at=now,
    )
    session.add(ss)

    task.assessment_instance_id = ss.id
    await session.flush()

    return {
        "session_id": ss.id,
        "task_id": task.id,
        "token": token,
        "assessment_code": assessment_code,
        "status": ss.status,
        "total_count": total,
    }


async def create_queue(
    session: AsyncSession,
    *,
    patient_id: uuid.UUID,
    episode_id: uuid.UUID,
    items: list[dict[str, Any]],
    created_by: uuid.UUID,
) -> dict[str, Any]:
    """Create an assessment queue: one URL, many ordered sessions.

    ``items`` is a list of ``{"assessment_code": str, "model_version_id":
    UUID}`` dicts. For each item we materialise a fresh Task +
    ScreeningSession via ``assign_assessment``, then drop a queue_item
    row tying the session to the queue at its 1-based position. The
    returned ``queue_token`` is the only URL the clinician needs to
    share — the portal will resolve it on every visit and drop the
    patient on the next unanswered question of the next pending
    session in the queue.
    """
    if not items:
        raise ScreeningError("Cannot create an empty assessment queue")

    now = _utcnow()
    queue_token = secrets.token_urlsafe(32)
    queue = AssessmentQueueModel(
        id=uuid.uuid4(),
        patient_id=patient_id,
        episode_id=episode_id,
        token=queue_token,
        status="active",
        created_by=created_by,
        created_at=now,
        updated_at=now,
    )
    session.add(queue)
    await session.flush()

    queued_items: list[dict[str, Any]] = []
    for index, item in enumerate(items, start=1):
        assessment_code = item.get("assessment_code")
        model_version_id = item.get("model_version_id")
        if not assessment_code or model_version_id is None:
            raise ScreeningError(
                "Queue items require both assessment_code and model_version_id"
            )

        assigned = await assign_assessment(
            session,
            patient_id=patient_id,
            episode_id=episode_id,
            assessment_code=assessment_code,
            model_version_id=model_version_id,
            assigned_by=created_by,
        )

        queue_item = AssessmentQueueItemModel(
            id=uuid.uuid4(),
            queue_id=queue.id,
            session_id=assigned["session_id"],
            position=index,
            source="manual",
            created_at=now,
            updated_at=now,
        )
        session.add(queue_item)

        queued_items.append(
            {
                "position": index,
                "assessment_code": assessment_code,
                "session_id": assigned["session_id"],
                "session_token": assigned["token"],
                "status": assigned["status"],
            }
        )

    await session.flush()

    return {
        "queue_id": queue.id,
        "queue_token": queue_token,
        "items": queued_items,
    }


async def get_queue_info(
    session: AsyncSession, *, queue_token: str
) -> dict[str, Any]:
    """Resolve a queue token into the current active session + summary.

    Returns the queue, the next answerable session token (or null if
    nothing is open), the 1-based position of that active item within
    the queue, and a per-item rundown so the portal can render
    progress UI.
    """
    queue_row = await session.execute(
        select(AssessmentQueueModel).where(
            AssessmentQueueModel.token == queue_token
        )
    )
    queue = queue_row.scalar_one_or_none()
    if queue is None:
        raise ScreeningError("Invalid or expired queue token")

    items_result = await session.execute(
        select(AssessmentQueueItemModel, ScreeningSessionModel)
        .join(
            ScreeningSessionModel,
            ScreeningSessionModel.id == AssessmentQueueItemModel.session_id,
        )
        .where(AssessmentQueueItemModel.queue_id == queue.id)
        .order_by(AssessmentQueueItemModel.position)
    )
    rows = items_result.all()

    items_payload: list[dict[str, Any]] = []
    open_statuses = {
        SessionStatus.ASSIGNED.value,
        SessionStatus.IN_PROGRESS.value,
        SessionStatus.INTERRUPTED.value,
    }
    current_session_token: str | None = None
    current_position: int | None = None

    for queue_item, ss in rows:
        items_payload.append(
            {
                "position": queue_item.position,
                "assessment_code": ss.assessment_code,
                "session_id": ss.id,
                "session_token": ss.token,
                "status": ss.status,
                "source": queue_item.source,
            }
        )
        if current_session_token is None and ss.status in open_statuses:
            current_session_token = ss.token
            current_position = queue_item.position

    chain_complete = current_session_token is None

    return {
        "queue_id": queue.id,
        "queue_token": queue.token,
        "status": queue.status,
        "total": len(items_payload),
        "position": current_position,
        "current_session_token": current_session_token,
        "chain_complete": chain_complete,
        "items": items_payload,
    }


async def get_session_info(
    session: AsyncSession, *, token: str
) -> dict[str, Any]:
    """Load session info for the portal landing page.

    When the queried session is no longer answerable (completed or
    abandoned) we also surface the next open session in the same
    queue (or, for legacy non-queue sessions, the same task chain) so
    the portal can transparently redirect the patient to it. This lets
    clinicians share a single, stable link that walks the patient
    through every chained follow-up.

    We also surface ``queue_token`` / ``queue_position`` /
    ``queue_total`` whenever the session is part of a queue so the
    portal can paint an "Assessment N of M" banner inside
    ``AssessmentView``.
    """
    ss = await _get_session_by_token_or_raise(session, token)

    queue = await _get_queue_for_session(session, ss.id)
    queue_token: str | None = queue.token if queue else None
    queue_position: int | None = None
    queue_total: int | None = None
    if queue is not None:
        queue_position = await _get_queue_position_for_session(
            session, queue_id=queue.id, session_id=ss.id
        )
        queue_total = await _count_queue_items(session, queue_id=queue.id)

    next_token: str | None = None
    chain_complete = False
    closed_statuses = (
        SessionStatus.COMPLETED.value,
        SessionStatus.ABANDONED.value,
    )
    if ss.status in closed_statuses:
        if queue is not None:
            next_session = await _find_next_open_session_in_queue(
                session, queue_id=queue.id
            )
        else:
            next_session = await _find_next_open_session_in_task(
                session, task_id=ss.task_id
            )
        if next_session is not None and next_session.id != ss.id:
            next_token = next_session.token
        else:
            chain_complete = True

    return {
        "session_id": ss.id,
        "status": ss.status,
        "assessment_code": ss.assessment_code,
        "answered_count": ss.answered_count,
        "total_count": ss.total_count,
        "started_at": ss.started_at.isoformat() if ss.started_at else None,
        "next_token": next_token,
        "chain_complete": chain_complete,
        "queue_token": queue_token,
        "queue_position": queue_position,
        "queue_total": queue_total,
    }


async def begin_session(
    session: AsyncSession, *, token: str
) -> dict[str, Any]:
    """Start or resume an assessment — return the first/current question.

    Closed sessions (completed or abandoned) no longer raise. We instead
    return ``{complete: True, next_token, chain_complete}`` so the portal
    can send the patient onward through the chain on a single shared
    link without showing them an error page when they revisit a stale
    URL.
    """
    ss = await _get_session_by_token_or_raise(session, token)

    closed_statuses = (
        SessionStatus.COMPLETED.value,
        SessionStatus.ABANDONED.value,
    )
    if ss.status in closed_statuses:
        queue = await _get_queue_for_session(session, ss.id)
        if queue is not None:
            next_session = await _find_next_open_session_in_queue(
                session, queue_id=queue.id
            )
        else:
            next_session = await _find_next_open_session_in_task(
                session, task_id=ss.task_id
            )
        if next_session is not None and next_session.id != ss.id:
            return {
                "complete": True,
                "next_token": next_session.token,
                "chain_complete": False,
                "queue_token": queue.token if queue else None,
            }
        return {
            "complete": True,
            "next_token": None,
            "chain_complete": True,
            "queue_token": queue.token if queue else None,
        }

    # Orphan-finalize guard. A session can land here in ``in_progress``
    # with ``current_node_id is None`` if the patient answered the last
    # question but never confirmed via the explicit Submit click (eg
    # the network dropped or they closed the tab). Without this guard
    # ``find_entry_node`` would silently restart them from question #1.
    # We finalize inline and surface the standard chain/queue hints so
    # the portal can route them onward.
    if ss.current_node_id is None and ss.answered_count > 0:
        completion = await complete_session(session, token=token)
        return {
            "complete": True,
            "next_token": completion.get("next_token"),
            "chain_complete": completion.get("chain_complete", False),
            "queue_token": completion.get("queue_token"),
        }

    graph = await _load_question_graph(session, ss.model_version_id, ss.assessment_code)
    enums = await _load_enumerations(session, ss.model_version_id)

    if ss.current_node_id:
        node = find_node(graph, ss.current_node_id)
    else:
        node = find_entry_node(graph)

    if node is None:
        raise ScreeningError("Could not determine current question")

    now = _utcnow()
    ss.status = SessionStatus.IN_PROGRESS.value
    ss.current_node_id = node["node_id"]
    if ss.started_at is None:
        ss.started_at = now
    ss.updated_at = now
    await session.flush()

    total = ss.total_count or count_answerable_nodes(graph)
    return build_question_response(node, enums, ss.answered_count + 1, total)


async def get_current_question(
    session: AsyncSession, *, token: str
) -> dict[str, Any]:
    """Return the current question without advancing state."""
    ss = await _get_session_by_token_or_raise(session, token)

    if ss.status == SessionStatus.COMPLETED.value:
        return {"complete": True}

    if not ss.current_node_id:
        raise ScreeningError("Session has not been started")

    graph = await _load_question_graph(session, ss.model_version_id, ss.assessment_code)
    enums = await _load_enumerations(session, ss.model_version_id)

    node = find_node(graph, ss.current_node_id)
    if node is None:
        raise ScreeningError(f"Node '{ss.current_node_id}' not found in question graph")

    total = ss.total_count or count_answerable_nodes(graph)
    return build_question_response(node, enums, ss.answered_count + 1, total)


async def submit_response(
    session: AsyncSession,
    *,
    token: str,
    node_id: str,
    response_value: str,
) -> dict[str, Any]:
    """Record a patient response and navigate to the next question."""
    ss = await _get_session_by_token_or_raise(session, token)

    if ss.status != SessionStatus.IN_PROGRESS.value:
        raise ScreeningError(f"Session is not in progress (status: {ss.status})")
    if ss.current_node_id != node_id:
        raise ScreeningError(
            f"Expected answer for node '{ss.current_node_id}', got '{node_id}'"
        )

    graph = await _load_question_graph(session, ss.model_version_id, ss.assessment_code)
    enums = await _load_enumerations(session, ss.model_version_id)
    current_node = find_node(graph, node_id)
    if current_node is None:
        raise ScreeningError(f"Node '{node_id}' not found")

    now = _utcnow()
    data_type = current_node.get("data_type", "enumeration")
    fact_id = current_node.get("fact_id", node_id)
    fact_group = current_node.get("fact_group")

    score = score_for_answer(current_node, response_value, enums)

    resp = ScreeningResponseModel(
        id=uuid.uuid4(),
        session_id=ss.id,
        node_id=node_id,
        fact_id=fact_id,
        fact_group=fact_group,
        data_type=data_type,
        response_value=response_value,
        score=score,
        sequence=ss.answered_count + 1,
        responded_at=now,
        created_at=now,
    )
    session.add(resp)

    if data_type != "statement":
        ss.answered_count += 1

    # Navigate to next node
    next_id = resolve_next_node(current_node, response_value, graph, enums)

    if next_id is None or next_id == "EXIT":
        ss.current_node_id = None
        ss.updated_at = now
        await session.flush()
        # Auto-finalize the session on the last answer. This avoids an
        # orphan ``in_progress`` state where the patient has answered
        # everything but never clicked the explicit "Submit Responses"
        # button — without this, closing the browser at that moment
        # would send them back to question #1 on revisit because
        # ``current_node_id`` is now null. Surfacing the chain/queue
        # hints lets the portal land them on the next assessment (or
        # the completion page) immediately.
        completion = await complete_session(session, token=token)
        return {
            "complete": True,
            "session_id": ss.id,
            "next_token": completion.get("next_token"),
            "chain_complete": completion.get("chain_complete", False),
            "queue_token": completion.get("queue_token"),
        }

    next_node = find_node(graph, next_id)
    if next_node is None:
        ss.current_node_id = None
        ss.updated_at = now
        await session.flush()
        completion = await complete_session(session, token=token)
        return {
            "complete": True,
            "session_id": ss.id,
            "next_token": completion.get("next_token"),
            "chain_complete": completion.get("chain_complete", False),
            "queue_token": completion.get("queue_token"),
        }

    ss.current_node_id = next_id
    ss.updated_at = now
    await session.flush()

    total = ss.total_count or count_answerable_nodes(graph)
    question = build_question_response(next_node, enums, ss.answered_count + 1, total)
    question["complete"] = False
    return question


async def complete_session(
    session: AsyncSession, *, token: str
) -> dict[str, Any]:
    """Finalize session: run algorithms, build report, handle chaining.

    Idempotent: calling this on an already-completed session returns
    the same shape (findings, recommendations, queue_token, next_token,
    chain_complete) without re-running algorithms. This protects the
    portal from edge cases like double-clicks on Submit, network
    retries, or the patient closing their browser between the last
    answer and the explicit submit click — every code path can call
    ``/complete`` safely.
    """
    ss = await _get_session_by_token_or_raise(session, token)

    if ss.status == SessionStatus.COMPLETED.value:
        # Idempotent re-completion: re-resolve the queue/chain
        # navigation hints and return the existing results.
        existing_result = await session.execute(
            select(ScreeningResultModel).where(ScreeningResultModel.session_id == ss.id)
        )
        sr = existing_result.scalar_one_or_none()

        existing_queue = await _get_queue_for_session(session, ss.id)
        if existing_queue is not None:
            existing_next = await _find_next_open_session_in_queue(
                session, queue_id=existing_queue.id
            )
        else:
            existing_next = await _find_next_open_session_in_task(
                session, task_id=ss.task_id
            )
        existing_next_token: str | None = None
        existing_chain_complete = False
        if existing_next is not None and existing_next.id != ss.id:
            existing_next_token = existing_next.token
        else:
            existing_chain_complete = True

        return {
            "session_id": ss.id,
            "status": "completed",
            "findings_positive": list(sr.findings_positive or []) if sr else [],
            "assessments_recommended": list(sr.assessments_recommended or []) if sr else [],
            "answered_count": ss.answered_count,
            "next_token": existing_next_token,
            "chain_complete": existing_chain_complete,
            "queue_token": existing_queue.token if existing_queue else None,
        }

    now = _utcnow()

    # ── Cumulative response loading ────────────────────────────────────
    # Algorithms in v1.1.0 routinely reference facts from *upstream*
    # assessments in the same chain (eg ``DD_ALG_FINDING_MDD`` checks
    # ``L2_DD_Q011`` for an exclusion criterion). Loading only this
    # session's responses would leave those facts unanswered and \u2014
    # combined with the new vacuous-truth guard in the evaluator \u2014 cause
    # legitimate findings to silently drop. So we walk up the
    # ``parent_session_id`` chain and union every ancestor's responses
    # with this session's.
    chain_session_ids: list[uuid.UUID] = [ss.id]
    cursor = ss
    while cursor.parent_session_id is not None:
        parent = (await session.execute(
            select(ScreeningSessionModel).where(
                ScreeningSessionModel.id == cursor.parent_session_id
            )
        )).scalar_one_or_none()
        if parent is None:
            break
        chain_session_ids.append(parent.id)
        cursor = parent

    resp_result = await session.execute(
        select(ScreeningResponseModel)
        .where(ScreeningResponseModel.session_id.in_(chain_session_ids))
        .order_by(ScreeningResponseModel.responded_at)
    )
    chain_responses = resp_result.scalars().all()

    own_responses = [r for r in chain_responses if r.session_id == ss.id]

    # Build the v1.1.0 evaluator inputs:
    #   scores:   dict[fact_id -> int]      per-fact integer score
    #   groups:   dict[group_id -> set]     fact-group membership
    #   answered: set[fact_id]              facts touched anywhere in the
    #                                       chain. Drives the vacuous-truth
    #                                       guard so eg PHQ9_BAND_MINIMAL
    #                                       cannot fire on a chain that
    #                                       never ran LS_PHQ9.
    scores: dict[str, int] = {}
    groups: dict[str, set[str]] = {}
    answered: set[str] = set()
    # Subset of facts/groups answered by *this session itself* — used to
    # gate ASSESSMENT-event chaining algorithms so a downstream descendant
    # never re-fires a routing rule whose entire fact-set lives in an
    # ancestor. Without this guard you can drive an infinite chain like
    # ``LS_GAD7 → L3_ANX_GAD → L3_ANX_GAD → …`` because GAD7_RECOMMEND_FULL
    # keeps reading the parent's GAD7_ITEMS sum on every descendant.
    own_facts: set[str] = set()
    own_groups: set[str] = set()

    for r in chain_responses:
        if r.fact_id:
            scores[r.fact_id] = int(r.score or 0)
            answered.add(r.fact_id)
            if r.session_id == ss.id:
                own_facts.add(r.fact_id)
        if r.fact_group and r.fact_id:
            groups.setdefault(r.fact_group, set()).add(r.fact_id)
            if r.session_id == ss.id:
                own_groups.add(r.fact_group)

    # ``response_data`` (used to build this session's report snapshot)
    # remains scoped to *this* session's own answers \u2014 we don't want the
    # interview log on the L3 report to bleed in L1/L2 questions.
    response_data: list[dict] = []
    for r in own_responses:
        response_data.append({
            "node_id": r.node_id,
            "fact_id": r.fact_id,
            "response_value": r.response_value,
            "score": int(r.score or 0),
            "data_type": r.data_type,
        })

    # Load algorithms for this model version
    algo_result = await session.execute(
        select(ClinicalAlgorithmModel)
        .where(ClinicalAlgorithmModel.model_version_id == ss.model_version_id)
    )
    algorithms = algo_result.scalars().all()

    evaluations: list[dict] = []
    findings_positive: list[str] = []
    assessments_recommended: list[str] = []

    for algo in algorithms:
        try:
            result = evaluate(algo.algorithm, scores, groups, answered)
        except Exception:
            result = False

        eval_record = {
            "algorithm_id": algo.algorithm_id,
            "event": algo.event,
            "assessment_code": algo.assessment_code,
            "finding_code": algo.finding_code,
            "result": result,
            "algorithm_ast": algo.algorithm,
        }
        evaluations.append(eval_record)

        if result:
            if algo.event == "FINDING" and algo.finding_code:
                findings_positive.append(algo.finding_code)
            elif algo.event == "ASSESSMENT" and algo.assessment_code:
                # Session-ownership gate for chaining (Guard B). An
                # ASSESSMENT routing rule fires only when the current
                # session's *own* responses contributed at least one of
                # its referenced facts. A leaf session that merely
                # inherits a parent's GAD7 sum is not allowed to re-issue
                # the GAD7_RECOMMEND_FULL routing — that's the parent's
                # decision and was already taken at the moment the
                # parent completed.
                ref_facts, ref_groups = extract_references(algo.algorithm)
                if ref_facts or ref_groups:
                    if ref_facts.isdisjoint(own_facts) and ref_groups.isdisjoint(
                        own_groups
                    ):
                        continue
                assessments_recommended.append(algo.assessment_code)

    # Enrich responses with question text from the graph
    graph = await _load_question_graph(session, ss.model_version_id, ss.assessment_code)
    node_prompts = {n["node_id"]: n.get("node_text", "") for n in graph}
    for rd in response_data:
        rd["question_text"] = node_prompts.get(rd["node_id"], "")

    # Build frozen report snapshot
    report = {
        "session_id": str(ss.id),
        "assessment_code": ss.assessment_code,
        "model_version_id": str(ss.model_version_id),
        "completed_at": now.isoformat(),
        "responses": response_data,
        "evaluations": evaluations,
        "findings_positive": findings_positive,
        "assessments_recommended": assessments_recommended,
        "question_count": len(graph),
        "answered_count": ss.answered_count,
    }

    screening_result = ScreeningResultModel(
        id=uuid.uuid4(),
        session_id=ss.id,
        evaluations=evaluations,
        findings_positive=findings_positive,
        assessments_recommended=assessments_recommended,
        report=report,
        evaluated_at=now,
        created_at=now,
    )
    session.add(screening_result)

    # Handle assessment chaining — create child tasks + sessions.
    #
    # Guard A — chain-level dedup. A chaining rule must never queue an
    # assessment that already exists somewhere in this task's session
    # graph (ancestor, sibling, descendant, or even the current session
    # itself). Without this guard a sum/group rule that reads upstream
    # facts can re-fire on every descendant and you get an infinite
    # cascade like ``LS_GAD7 → L3_ANX_GAD → L3_ANX_GAD → …``. Guard B
    # above already prevents most of these cases by pinning routing
    # decisions to the session that owns the facts, but Guard A is the
    # belt-and-braces safety net: even a hand-authored algorithm with a
    # constant condition cannot loop the chain because the very first
    # child suppresses subsequent re-issues.
    existing_codes_in_task = await _existing_assessment_codes_in_task(
        session, task_id=ss.task_id
    )
    queue = await _get_queue_for_session(session, ss.id)
    queued_this_pass: set[str] = set()
    for rec_code in assessments_recommended:
        if rec_code in existing_codes_in_task or rec_code in queued_this_pass:
            continue
        try:
            child = await assign_assessment(
                session,
                patient_id=uuid.UUID("00000000-0000-0000-0000-000000000000"),  # derived from task
                episode_id=await _get_episode_id_for_session(session, ss),
                assessment_code=rec_code,
                model_version_id=ss.model_version_id,
                assigned_by=ss.assigned_by,
            )
            # Link the child session to this parent
            child_result = await session.execute(
                select(ScreeningSessionModel).where(ScreeningSessionModel.id == child["session_id"])
            )
            child_ss = child_result.scalar_one()
            child_ss.parent_session_id = ss.id

            # Append the new auto-recommended child onto the same queue
            # (when the parent belonged to one) so the patient continues
            # through it on the same /q/<token> URL without a fresh link.
            if queue is not None:
                next_position = await _next_queue_position(
                    session, queue_id=queue.id
                )
                session.add(
                    AssessmentQueueItemModel(
                        id=uuid.uuid4(),
                        queue_id=queue.id,
                        session_id=child_ss.id,
                        position=next_position,
                        source="auto_recommended",
                        created_at=now,
                        updated_at=now,
                    )
                )
                await session.flush()

            queued_this_pass.add(rec_code)
        except Exception:
            pass

    ss.status = SessionStatus.COMPLETED.value
    ss.completed_at = now
    ss.updated_at = now
    await session.flush()

    # ── Reporting hook ────────────────────────────────────────────────
    # If this is the root session and no siblings/descendants are still
    # pending, publish `screening.root_session_completed`. The reporting
    # module subscribes and enqueues an auto-compose that we run inline,
    # in the same transaction, so the commit of the screening completion
    # and the issued report land atomically.
    if ss.parent_session_id is None and await _has_no_open_descendants(session, ss.id):
        event_bus.publish(
            DomainEvent(
                event_type="screening.root_session_completed",
                aggregate_id=ss.id,
                payload={"task_id": str(ss.task_id)},
            )
        )
        await _drain_pending_report_compositions(session)

    # Resolve the next answerable assessment so the portal can advance
    # the patient straight into a follow-up if any were just queued (or
    # onto a sibling that was assigned earlier). Queue-aware sessions
    # use the queue's own ordering; legacy sessions fall back to the
    # task chain so old `/a/<session_token>` URLs still progress.
    next_token: str | None = None
    chain_complete = False
    if queue is not None:
        next_session = await _find_next_open_session_in_queue(
            session, queue_id=queue.id
        )
    else:
        next_session = await _find_next_open_session_in_task(
            session, task_id=ss.task_id
        )
    if next_session is not None and next_session.id != ss.id:
        next_token = next_session.token
    else:
        chain_complete = True

    # If the queue is now fully drained, mark it completed so we don't
    # ever resolve the queue token to an active session again.
    if queue is not None and chain_complete and queue.status == "active":
        queue.status = "completed"
        queue.updated_at = now
        await session.flush()

    return {
        "session_id": ss.id,
        "status": "completed",
        "findings_positive": findings_positive,
        "assessments_recommended": assessments_recommended,
        "answered_count": ss.answered_count,
        "next_token": next_token,
        "chain_complete": chain_complete,
        "queue_token": queue.token if queue else None,
    }


async def _existing_assessment_codes_in_task(
    session: AsyncSession, *, task_id: uuid.UUID
) -> set[str]:
    """Return every assessment_code already represented in this task's chain.

    Used by ``complete_session`` to dedupe chaining proposals. Also
    intentionally excludes ``abandoned`` sessions so a clinician can
    deliberately re-trigger a previously-cancelled branch via a fresh
    task, but ``in_progress``, ``completed`` and ``assigned`` rows all
    count as "already present" — re-queuing while one of those is open
    in the chain serves no clinical purpose and only loops the engine.
    """
    rows = await session.execute(
        select(ScreeningSessionModel.assessment_code).where(
            ScreeningSessionModel.task_id == task_id,
            ScreeningSessionModel.status != "abandoned",
        )
    )
    return {code for (code,) in rows.all() if code}


async def _has_no_open_descendants(
    session: AsyncSession, root_session_id: uuid.UUID
) -> bool:
    """Return True iff every child/descendant of this root is already completed.

    Since `assign_assessment` only creates fresh child sessions (status='assigned'
    not 'completed'), this effectively gates auto-compose until the patient
    works through the whole chain."""
    ids = [root_session_id]
    frontier = [root_session_id]
    while frontier:
        rows = await session.execute(
            select(ScreeningSessionModel).where(
                ScreeningSessionModel.parent_session_id.in_(frontier)
            )
        )
        children = rows.scalars().all()
        if any(c.status not in ("completed", "abandoned") for c in children):
            return False
        new_ids = [c.id for c in children]
        ids.extend(new_ids)
        frontier = new_ids
    return True


async def _drain_pending_report_compositions(session: AsyncSession) -> None:
    """Drain the reporting module's pending-compose queue and issue reports.

    Failures here are swallowed so that a composer regression can never
    block screening completion — but they must be surfaced via
    observability in production."""
    try:
        from neoptio.modules.reporting.event_handlers import PendingComposeQueue
        from neoptio.modules.reporting.application import reporting_service
    except ImportError:
        return

    for root_id in PendingComposeQueue.drain():
        try:
            await reporting_service.issue_report(
                session, root_session_id=root_id, trigger="auto"
            )
        except reporting_service.ReportingError:
            # Known domain problem (e.g. orphan session) — skip silently.
            continue
        except Exception:
            # Unknown failure — do not crash screening completion. A manual
            # re-issue via POST /reporting/reports/generate recovers.
            continue


async def _get_episode_id_for_session(
    session: AsyncSession, ss: ScreeningSessionModel
) -> uuid.UUID:
    """Look up the episode_id via the task linked to this session."""
    result = await session.execute(
        select(TaskModel.episode_id).where(TaskModel.id == ss.task_id)
    )
    eid = result.scalar_one_or_none()
    if eid is None:
        raise ScreeningError("Cannot determine episode for chained assessment")
    return eid


async def save_and_exit(
    session: AsyncSession, *, token: str
) -> dict[str, Any]:
    """Interrupt the session, preserving current position for resumption."""
    ss = await _get_session_by_token_or_raise(session, token)

    if ss.status not in (SessionStatus.IN_PROGRESS.value, SessionStatus.ASSIGNED.value):
        raise ScreeningError(f"Cannot save session in '{ss.status}' status")

    ss.status = SessionStatus.INTERRUPTED.value
    ss.updated_at = _utcnow()
    await session.flush()

    return {
        "session_id": ss.id,
        "status": "interrupted",
        "current_node_id": ss.current_node_id,
        "answered_count": ss.answered_count,
    }


async def resume_session(
    session: AsyncSession, *, token: str
) -> dict[str, Any]:
    """Resume an interrupted session from where the patient left off."""
    ss = await _get_session_by_token_or_raise(session, token)

    if ss.status not in (SessionStatus.INTERRUPTED.value, SessionStatus.IN_PROGRESS.value):
        raise ScreeningError(f"Cannot resume session in '{ss.status}' status")

    graph = await _load_question_graph(session, ss.model_version_id, ss.assessment_code)
    enums = await _load_enumerations(session, ss.model_version_id)

    if ss.current_node_id:
        node = find_node(graph, ss.current_node_id)
    else:
        node = find_entry_node(graph)

    if node is None:
        raise ScreeningError("Could not determine resume point")

    ss.status = SessionStatus.IN_PROGRESS.value
    ss.updated_at = _utcnow()
    await session.flush()

    total = ss.total_count or count_answerable_nodes(graph)
    return build_question_response(node, enums, ss.answered_count + 1, total)


async def abandon_session(
    session: AsyncSession, *, session_id: uuid.UUID
) -> dict[str, Any]:
    """Mark a session as abandoned (provider action)."""
    ss = await _get_session_or_raise(session, session_id)

    if ss.status == SessionStatus.COMPLETED.value:
        raise ScreeningError("Cannot abandon a completed session")

    ss.status = SessionStatus.ABANDONED.value
    ss.updated_at = _utcnow()
    await session.flush()

    return {"session_id": ss.id, "status": "abandoned"}


async def get_session_detail(
    session: AsyncSession, *, session_id: uuid.UUID
) -> dict[str, Any]:
    """Get full session details (provider view)."""
    ss = await _get_session_or_raise(session, session_id)

    result_row = await session.execute(
        select(ScreeningResultModel).where(ScreeningResultModel.session_id == ss.id)
    )
    sr = result_row.scalar_one_or_none()

    report = sr.report if sr else None

    # Backfill question_text and algorithm_ast for reports created before enrichment
    if report:
        if "responses" in report and any(
            not r.get("question_text") for r in report["responses"]
        ):
            try:
                graph = await _load_question_graph(
                    session, ss.model_version_id, ss.assessment_code
                )
                prompts = {n["node_id"]: n.get("node_text", "") for n in graph}
                for r in report["responses"]:
                    if not r.get("question_text"):
                        r["question_text"] = prompts.get(r["node_id"], "")
            except Exception:
                pass

        if "evaluations" in report and any(
            "algorithm_ast" not in e for e in report["evaluations"]
        ):
            try:
                algo_result = await session.execute(
                    select(ClinicalAlgorithmModel).where(
                        ClinicalAlgorithmModel.model_version_id == ss.model_version_id
                    )
                )
                algo_map = {
                    a.algorithm_id: a.algorithm
                    for a in algo_result.scalars().all()
                }
                for e in report["evaluations"]:
                    if "algorithm_ast" not in e:
                        e["algorithm_ast"] = algo_map.get(e["algorithm_id"])
            except Exception:
                pass

    return {
        "id": ss.id,
        "task_id": ss.task_id,
        "model_version_id": ss.model_version_id,
        "assessment_code": ss.assessment_code,
        "status": ss.status,
        "current_node_id": ss.current_node_id,
        "answered_count": ss.answered_count,
        "total_count": ss.total_count,
        "started_at": ss.started_at.isoformat() if ss.started_at else None,
        "completed_at": ss.completed_at.isoformat() if ss.completed_at else None,
        "findings_positive": sr.findings_positive if sr else None,
        "assessments_recommended": sr.assessments_recommended if sr else None,
        "report": report,
    }


async def list_patient_sessions(
    session: AsyncSession, *, patient_id: uuid.UUID
) -> list[dict[str, Any]]:
    """List all screening sessions for a patient with findings/evaluations."""
    from neoptio.modules.clinical.infrastructure.models import EpisodeModel, CarePlanModel

    result = await session.execute(
        select(
            ScreeningSessionModel,
            ScreeningResultModel,
            TaskModel.episode_id,
            EpisodeModel.care_plan_id,
        )
        .join(TaskModel, TaskModel.id == ScreeningSessionModel.task_id)
        .join(EpisodeModel, EpisodeModel.id == TaskModel.episode_id)
        .join(CarePlanModel, CarePlanModel.id == EpisodeModel.care_plan_id)
        .outerjoin(
            ScreeningResultModel,
            ScreeningResultModel.session_id == ScreeningSessionModel.id,
        )
        .where(CarePlanModel.patient_id == patient_id)
        .order_by(ScreeningSessionModel.created_at.desc())
    )
    rows = result.all()

    return [
        {
            "id": s.id,
            "assessment_code": s.assessment_code,
            "status": s.status,
            "answered_count": s.answered_count,
            "total_count": s.total_count,
            "started_at": s.started_at.isoformat() if s.started_at else None,
            "completed_at": s.completed_at.isoformat() if s.completed_at else None,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "model_version_id": s.model_version_id,
            "findings_positive": sr.findings_positive if sr else None,
            "assessments_recommended": sr.assessments_recommended if sr else None,
            "evaluations": sr.evaluations if sr else None,
            "task_id": s.task_id,
            "episode_id": episode_id,
            "care_plan_id": care_plan_id,
            "parent_session_id": s.parent_session_id,
        }
        for s, sr, episode_id, care_plan_id in rows
    ]
