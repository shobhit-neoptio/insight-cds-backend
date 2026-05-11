"""Simulation API schemas."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class CamelModel(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        alias_generator=lambda s: "".join(
            w.capitalize() if i else w for i, w in enumerate(s.split("_"))
        ),
    )


class GeneratePersonaRequest(CamelModel):
    demographics: dict[str, Any] | None = None
    clinical_profile: dict[str, Any] | None = Field(None, alias="clinicalProfile")
    psychosocial: dict[str, Any] | None = None
    treatment_history: dict[str, Any] | None = Field(None, alias="treatmentHistory")
    presentation_style: dict[str, Any] | None = Field(None, alias="presentationStyle")
    behavioral_cues: dict[str, Any] | None = Field(None, alias="behavioralCues")
    custom_notes: str | None = Field(None, alias="customNotes")
    llm_model: str = Field("claude-3.5-sonnet", alias="llmModel")
    temperature: float = Field(0.7, ge=0.0, le=2.0)
    top_p: float = Field(1.0, ge=0.0, le=1.0, alias="topP")


class RunSimulationRequest(CamelModel):
    patient_id: uuid.UUID = Field(alias="patientId")
    care_plan_id: uuid.UUID = Field(alias="carePlanId")
    vignette_key: str = Field(alias="vignetteKey")
    assessment_code: str = Field(alias="assessmentCode")
    model_version_id: uuid.UUID = Field(alias="modelVersionId")
    llm_model: str = Field("claude-3.5-sonnet", alias="llmModel")


class SimulationRunResponse(CamelModel):
    session_id: str = Field(alias="sessionId")
    token: str
    assessment_code: str = Field(alias="assessmentCode")
    llm_model: str = Field(alias="llmModel")
    vignette_key: str = Field(alias="vignetteKey")
    patient_id: str = Field(alias="patientId")
    care_plan_id: str = Field(alias="carePlanId")
    transcript: list[dict[str, Any]]
    total_questions: int = Field(alias="totalQuestions")
    findings_positive: list[str] = Field(alias="findingsPositive")
    assessments_recommended: list[str] = Field(alias="assessmentsRecommended")
    status: str
    completed_at: str | None = Field(None, alias="completedAt")
