"""Simulation API routes."""

from __future__ import annotations

import json
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.api.dependencies import get_tenant_session
from neoptio.infrastructure.auth.middleware import CurrentUser, require_permission
from neoptio.modules.simulation.api.schemas import (
    GeneratePersonaRequest,
    RunSimulationRequest,
    SimulationRunResponse,
)
from neoptio.modules.simulation.application.simulation_service import (
    run_simulation,
    run_simulation_stream,
)
from neoptio.modules.simulation.infrastructure.persona_generator import (
    get_llm,
    stream_persona,
)

logger = logging.getLogger("neoptio.simulation")

router = APIRouter()


@router.post("/generate-persona")
async def generate_persona(
    body: GeneratePersonaRequest,
    user: CurrentUser = Depends(require_permission("view_patients")),
):
    llm = get_llm(
        body.llm_model,
        temperature=body.temperature,
        top_p=body.top_p,
    )

    async def event_stream():
        try:
            async for token in stream_persona(
                llm,
                demographics=body.demographics,
                clinical_profile=body.clinical_profile,
                psychosocial=body.psychosocial,
                treatment_history=body.treatment_history,
                presentation_style=body.presentation_style,
                behavioral_cues=body.behavioral_cues,
                custom_notes=body.custom_notes,
            ):
                yield f"data: {json.dumps({'token': token})}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as exc:
            logger.exception("Persona generation streaming failed")
            yield f"data: {json.dumps({'error': str(exc)})}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/run-stream")
async def start_simulation_stream(
    body: RunSimulationRequest,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    """SSE endpoint that streams each Q&A pair as it happens."""

    async def event_stream():
        try:
            async for event in run_simulation_stream(
                session,
                patient_id=body.patient_id,
                care_plan_id=body.care_plan_id,
                vignette_key=body.vignette_key,
                assessment_code=body.assessment_code,
                model_version_id=body.model_version_id,
                provider_id=user.provider_id or user.account_id,
                llm_model=body.llm_model,
            ):
                yield f"data: {json.dumps(event)}\n\n"
            yield "data: [DONE]\n\n"
        except ValueError as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"
        except Exception as exc:
            logger.exception("Simulation streaming failed")
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/run", response_model=SimulationRunResponse)
async def start_simulation(
    body: RunSimulationRequest,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    try:
        result = await run_simulation(
            session,
            patient_id=body.patient_id,
            care_plan_id=body.care_plan_id,
            vignette_key=body.vignette_key,
            assessment_code=body.assessment_code,
            model_version_id=body.model_version_id,
            provider_id=user.provider_id or user.account_id,
            llm_model=body.llm_model,
        )
        return SimulationRunResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("Simulation run failed")
        raise HTTPException(status_code=500, detail=f"Simulation failed: {e}")


@router.get("/runs/{session_id}")
async def get_simulation_run(
    session_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("view_patients")),
    session: AsyncSession = Depends(get_tenant_session),
):
    from neoptio.modules.assessment.application.screening_service import get_session_detail
    try:
        detail = await get_session_detail(session, session_id=session_id)
        return detail
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))
