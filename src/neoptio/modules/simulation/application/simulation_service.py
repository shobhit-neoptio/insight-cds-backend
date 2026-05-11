"""Simulation service — orchestrates AI persona through assessment sessions.

Supports multi-level chaining: after completing an assessment (e.g. L1),
child sessions created by the algorithmic reasoning engine are automatically
picked up and run through the same AI persona (L2, L3, ...).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.modules.assessment.application.screening_service import (
    assign_assessment,
    begin_session,
    complete_session,
    submit_response,
)
from neoptio.modules.assessment.infrastructure.models import ScreeningSessionModel
from neoptio.modules.clinical.infrastructure.models import (
    CarePlanModel,
    EpisodeModel,
)
from neoptio.modules.simulation.infrastructure.persona_chain import build_persona_chain

logger = logging.getLogger("neoptio.simulation")

# Hard cap so a hung LLM provider cannot stall the SSE stream indefinitely.
_LLM_ANSWER_TIMEOUT_SEC = 180.0


def _get_llm(model_name: str = "gpt-4o"):
    """Instantiate a LangChain chat model by name."""
    if model_name.startswith("claude"):
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=model_name, temperature=0.7, max_tokens=512)
    else:
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=model_name, temperature=0.7, max_tokens=512)


async def _run_single_assessment(
    db: AsyncSession,
    chain: Any,
    token: str,
    assessment_code: str,
    global_seq: int,
    depth: int,
) -> AsyncGenerator[dict[str, Any], None]:
    """Run one assessment session through the AI persona, yielding events.

    Returns via the ``global_seq`` counter so that question numbering is
    continuous across chained assessments.
    """
    question = await begin_session(db, token=token)
    await db.flush()

    max_iterations = 300

    for _ in range(max_iterations):
        if question.get("complete"):
            break

        node_id = question.get("id") or question.get("node_id")
        if not node_id:
            break

        global_seq += 1
        q_text = question.get("text", question.get("question_text", ""))
        q_type = question.get("responseType", question.get("data_type"))
        q_options = question.get("options")

        yield {
            "type": "question",
            "sequence": global_seq,
            "nodeId": node_id,
            "questionText": q_text,
            "dataType": q_type,
            "options": q_options,
            "assessmentCode": assessment_code,
            "depth": depth,
        }

        try:
            answer = await asyncio.wait_for(
                chain.answer_question(question),
                timeout=_LLM_ANSWER_TIMEOUT_SEC,
            )
        except asyncio.TimeoutError:
            raise ValueError(
                f"LLM did not respond within {_LLM_ANSWER_TIMEOUT_SEC:.0f}s "
                f"(node {node_id}). Check API keys (OPENAI_API_KEY / ANTHROPIC_API_KEY) "
                "and provider connectivity."
            ) from None

        yield {
            "type": "answer",
            "sequence": global_seq,
            "nodeId": node_id,
            "questionText": q_text,
            "dataType": q_type,
            "options": q_options,
            "aiAnswer": answer,
            "assessmentCode": assessment_code,
            "depth": depth,
        }

        logger.info(
            "Sim [%s] Q%d: %s -> %s",
            assessment_code, global_seq, (q_text or "")[:60], answer,
        )

        question = await submit_response(
            db, token=token, node_id=node_id, response_value=answer,
        )
        await db.flush()

    # Complete this assessment — runs algorithms, creates child sessions
    completion = await complete_session(db, token=token)
    await db.flush()

    yield {
        "type": "level_complete",
        "assessmentCode": assessment_code,
        "depth": depth,
        "questionsInLevel": global_seq,
        "findingsPositive": completion.get("findings_positive", []),
        "assessmentsRecommended": completion.get("assessments_recommended", []),
    }


async def run_simulation_stream(
    session: AsyncSession,
    *,
    patient_id: uuid.UUID,
    care_plan_id: uuid.UUID,
    vignette_key: str,
    assessment_code: str,
    model_version_id: uuid.UUID,
    provider_id: uuid.UUID,
    llm_model: str = "gpt-4o",
) -> AsyncGenerator[dict[str, Any], None]:
    """Run full multi-level simulation, yielding events for each step."""

    # 1. Load the care plan and extract persona prompt
    cp_result = await session.execute(
        select(CarePlanModel).where(CarePlanModel.id == care_plan_id)
    )
    care_plan = cp_result.scalar_one_or_none()
    if care_plan is None:
        raise ValueError(f"Care plan {care_plan_id} not found")
    if not care_plan.vignette:
        raise ValueError("Care plan is not marked as a vignette")

    desc = care_plan.description or {}
    persona_prompt = desc.get(vignette_key)
    if not persona_prompt:
        raise ValueError(f"Vignette key '{vignette_key}' not found in care plan description")

    # 2. Find or create an episode
    episode_id = await _get_or_create_episode(session, care_plan_id, provider_id)

    # 3. Assign the root assessment
    assign_result = await assign_assessment(
        session,
        patient_id=patient_id,
        episode_id=episode_id,
        assessment_code=assessment_code,
        model_version_id=model_version_id,
        assigned_by=provider_id,
    )
    await session.flush()

    root_token = assign_result["token"]
    root_session_id = assign_result["session_id"]

    yield {
        "type": "init",
        "sessionId": str(root_session_id),
        "token": root_token,
        "assessmentCode": assessment_code,
        "llmModel": llm_model,
        "vignetteKey": vignette_key,
        "patientId": str(patient_id),
        "carePlanId": str(care_plan_id),
    }

    # 4. Set up LangChain persona (shared across all levels)
    llm = _get_llm(llm_model)
    chain = build_persona_chain(persona_prompt, llm)

    # 5. BFS through assessment levels
    all_findings: list[str] = []
    all_recommended: list[str] = []
    global_seq = 0
    pending_sessions: list[tuple[str, str, int]] = [
        (root_token, assessment_code, 0),
    ]

    while pending_sessions:
        token, code, depth = pending_sessions.pop(0)

        yield {
            "type": "level_start",
            "assessmentCode": code,
            "depth": depth,
        }

        parent_session_id: uuid.UUID | None = None

        # Look up this session's id for finding children later
        ss_result = await session.execute(
            select(ScreeningSessionModel.id)
            .where(ScreeningSessionModel.token == token)
        )
        parent_session_id = ss_result.scalar_one_or_none()

        async for event in _run_single_assessment(
            session, chain, token, code, global_seq, depth,
        ):
            if event["type"] == "answer":
                global_seq = event["sequence"]
            if event["type"] == "level_complete":
                all_findings.extend(event.get("findingsPositive", []))
                all_recommended.extend(event.get("assessmentsRecommended", []))
            yield event

        # Find child sessions created by complete_session's chaining logic
        if parent_session_id:
            children_result = await session.execute(
                select(ScreeningSessionModel)
                .where(
                    ScreeningSessionModel.parent_session_id == parent_session_id,
                    ScreeningSessionModel.status == "assigned",
                )
            )
            children = children_result.scalars().all()
            for child_ss in children:
                pending_sessions.append(
                    (child_ss.token, child_ss.assessment_code, depth + 1)
                )

    # 6. Final commit and completion event
    await session.commit()

    yield {
        "type": "complete",
        "sessionId": str(root_session_id),
        "totalQuestions": global_seq,
        "findingsPositive": list(dict.fromkeys(all_findings)),
        "assessmentsRecommended": list(dict.fromkeys(all_recommended)),
        "status": "completed",
        "completedAt": datetime.now(timezone.utc).isoformat(),
    }


async def run_simulation(
    session: AsyncSession, **kwargs: Any,
) -> dict[str, Any]:
    """Non-streaming wrapper — collects all events and returns final result."""
    transcript: list[dict[str, Any]] = []
    init_data: dict[str, Any] = {}
    complete_data: dict[str, Any] = {}

    async for event in run_simulation_stream(session, **kwargs):
        if event["type"] == "init":
            init_data = event
        elif event["type"] == "answer":
            transcript.append({
                "sequence": event["sequence"],
                "node_id": event["nodeId"],
                "question_text": event["questionText"],
                "data_type": event["dataType"],
                "options": event.get("options"),
                "ai_answer": event["aiAnswer"],
            })
        elif event["type"] == "complete":
            complete_data = event

    return {
        "session_id": init_data.get("sessionId", ""),
        "token": init_data.get("token", ""),
        "assessment_code": init_data.get("assessmentCode", ""),
        "llm_model": init_data.get("llmModel", ""),
        "vignette_key": init_data.get("vignetteKey", ""),
        "patient_id": init_data.get("patientId", ""),
        "care_plan_id": init_data.get("carePlanId", ""),
        "transcript": transcript,
        "total_questions": complete_data.get("totalQuestions", len(transcript)),
        "findings_positive": complete_data.get("findingsPositive", []),
        "assessments_recommended": complete_data.get("assessmentsRecommended", []),
        "status": complete_data.get("status", "completed"),
        "completed_at": complete_data.get("completedAt"),
    }


async def _get_or_create_episode(
    session: AsyncSession,
    care_plan_id: uuid.UUID,
    provider_id: uuid.UUID,
) -> uuid.UUID:
    """Find an active episode for simulation, or create one."""
    result = await session.execute(
        select(EpisodeModel)
        .where(
            EpisodeModel.care_plan_id == care_plan_id,
            EpisodeModel.status == "active",
            EpisodeModel.deleted_at.is_(None),
        )
        .order_by(EpisodeModel.created_at.desc())
        .limit(1)
    )
    episode = result.scalar_one_or_none()

    if episode:
        return episode.id

    now = datetime.now(timezone.utc)
    new_episode = EpisodeModel(
        id=uuid.uuid4(),
        care_plan_id=care_plan_id,
        title="Simulation Episode",
        status="active",
        period_start=now,
        created_by=provider_id,
        created_at=now,
        updated_at=now,
    )
    session.add(new_episode)
    await session.flush()
    return new_episode.id
