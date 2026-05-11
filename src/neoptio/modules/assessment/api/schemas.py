"""Pydantic schemas for the assessment API."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


# ── Import pipeline ──────────────────────────────────────────────────────


class ImportSummaryResponse(BaseModel):
    modules: int
    assessments: int
    questions: int
    enumerations: int
    algorithms: int
    findings: int
    finding_relationships: int


class ValidationErrorResponse(BaseModel):
    stage: str
    sheet: str
    row: int | None = None
    message: str
    raw_value: str = ""
    identifier: str = ""


class ImportSuccessResponse(BaseModel):
    status: str = "success"
    model_version_id: uuid.UUID
    summary: ImportSummaryResponse
    warnings: list[str] = Field(default_factory=list)


class ImportFailureResponse(BaseModel):
    status: str = "validation_failed"
    errors: list[ValidationErrorResponse]
    warnings: list[str] = Field(default_factory=list)


# ── Model management ────────────────────────────────────────────────────


class ModelVersionSummary(BaseModel):
    id: uuid.UUID
    model_id: str
    model_name: str
    version: str
    status: str
    modules_count: int = 0
    assessments_count: int = 0
    algorithms_count: int = 0
    findings_count: int = 0
    published_at: str | None = None
    created_at: str


class ModelVersionDetail(ModelVersionSummary):
    questions_hash: str | None = None
    algorithms_hash: str | None = None
    enumerations_hash: str | None = None
    enumerations_count: int = 0
    finding_relationships_count: int = 0


class ModuleSummary(BaseModel):
    id: uuid.UUID
    module_code: str
    module_type: str
    is_user_assignable: bool
    name: str
    client_friendly_name: str | None = None
    description: str | None = None
    estimated_duration: str | None = None
    assessments_count: int = 0


class AssessmentSummary(BaseModel):
    id: uuid.UUID
    assessment_code: str
    module_code: str
    level: str
    is_user_assignable: bool
    name: str
    client_friendly_name: str | None = None
    description: str | None = None
    estimated_duration: str | None = None
    question_count: int = 0


class AlgorithmSummary(BaseModel):
    id: uuid.UUID
    algorithm_id: str
    event: str
    assessment_code: str | None = None
    finding_code: str | None = None
    priority: int | None = None
    description: str | None = None
    change_control: str | None = None


class FindingSummary(BaseModel):
    id: uuid.UUID
    finding_code: str
    name: str
    dsm5tr_disorder_name: str | None = None
    client_friendly_name: str | None = None
    icd10_code: str | None = None
    tags: str | None = None


class EnumerationItem(BaseModel):
    """Authored option for an enumerationType.

    `derived_value` is preserved for legacy display only — the engine no
    longer reads it. Per-answer numeric weight lives on the question graph
    node's `responses[value].score` instead.
    """

    id: uuid.UUID
    seq: int
    value: str
    derived_value: str | None = None
    tags: str | None = None


class EnumerationGroup(BaseModel):
    enumeration_type: str
    language_code: str
    items: list[EnumerationItem]


class FindingRelationshipSummary(BaseModel):
    id: uuid.UUID
    source_finding_code: str
    target_finding_code: str
    sequence: int
    relationship_type_code: str
    descriptor: str | None = None


class AssessmentQuestionGraph(BaseModel):
    id: uuid.UUID
    assessment_code: str
    name: str
    module_code: str
    question_graph: list | dict


class AlgorithmDetail(BaseModel):
    id: uuid.UUID
    algorithm_id: str
    event: str
    assessment_code: str | None = None
    finding_code: str | None = None
    priority: int | None = None
    description: str | None = None
    change_control: str | None = None
    algorithm: list | dict


class StatusTransitionResponse(BaseModel):
    id: uuid.UUID
    status: str
    transitioned_at: str


# ── Catalog ──────────────────────────────────────────────────────────────


class CatalogAssessment(BaseModel):
    assessment_code: str
    name: str
    client_friendly_name: str | None = None
    estimated_duration: str | None = None
    level: str
    module_name: str
    module_code: str


# ── Screening ────────────────────────────────────────────────────────────


class AssignAssessmentRequest(BaseModel):
    patient_id: uuid.UUID
    episode_id: uuid.UUID
    assessment_code: str
    model_version_id: uuid.UUID


class AssignAssessmentResponse(BaseModel):
    session_id: uuid.UUID
    task_id: uuid.UUID
    token: str
    assessment_code: str
    status: str
    total_count: int | None = None
    portal_url: str | None = None


class ScreeningSessionResponse(BaseModel):
    id: uuid.UUID
    task_id: uuid.UUID | None = None
    model_version_id: uuid.UUID | None = None
    assessment_code: str
    status: str
    current_node_id: str | None = None
    answered_count: int = 0
    total_count: int | None = None
    started_at: str | None = None
    completed_at: str | None = None
    created_at: str | None = None
    findings_positive: list[str] | None = None
    assessments_recommended: list[str] | None = None
    report: dict | None = None


class ScreeningSessionSummary(BaseModel):
    id: uuid.UUID
    assessment_code: str
    status: str
    answered_count: int = 0
    total_count: int | None = None
    started_at: str | None = None
    completed_at: str | None = None
    created_at: str | None = None
    model_version_id: uuid.UUID | None = None
    findings_positive: list[str] | None = None
    assessments_recommended: list[str] | None = None
    evaluations: list[dict] | None = None
    task_id: uuid.UUID | None = None
    episode_id: uuid.UUID | None = None
    care_plan_id: uuid.UUID | None = None
    parent_session_id: uuid.UUID | None = None


class PortalSessionInfo(BaseModel):
    session_id: uuid.UUID
    status: str
    assessment_code: str
    answered_count: int = 0
    total_count: int | None = None
    started_at: str | None = None
    # When the queried session is closed but another session in the same
    # task chain is still open, ``next_token`` carries that session's
    # portal token so the patient's original link transparently advances
    # them through follow-ups. ``chain_complete`` is True only when the
    # whole chain is done and there is nothing left to answer.
    next_token: str | None = None
    chain_complete: bool = False
    # Queue context — present only when this session belongs to a
    # clinician-curated assessment queue (the ``/q/<token>`` flow).
    # Drives the "Assessment N of M" banner inside ``AssessmentView``.
    queue_token: str | None = None
    queue_position: int | None = None
    queue_total: int | None = None


class QuestionResponse(BaseModel):
    id: str
    text: str
    responseType: str
    options: list[dict] = Field(default_factory=list)
    progress: dict = Field(default_factory=dict)
    factId: str | None = None
    factGroup: str | None = None
    complete: bool = False
    next_token: str | None = None
    chain_complete: bool = False
    queue_token: str | None = None


class SubmitAnswerRequest(BaseModel):
    node_id: str
    response_value: str


class CompletionResponse(BaseModel):
    session_id: uuid.UUID
    status: str
    findings_positive: list[str] = Field(default_factory=list)
    assessments_recommended: list[str] = Field(default_factory=list)
    answered_count: int = 0
    next_token: str | None = None
    chain_complete: bool = False
    queue_token: str | None = None


class SaveExitResponse(BaseModel):
    session_id: uuid.UUID
    status: str
    current_node_id: str | None = None
    answered_count: int = 0


# ── Assessment queues ───────────────────────────────────────────────────


class QueueItemRequest(BaseModel):
    assessment_code: str
    model_version_id: uuid.UUID


class CreateQueueRequest(BaseModel):
    patient_id: uuid.UUID
    episode_id: uuid.UUID
    items: list[QueueItemRequest]


class QueueItemResponse(BaseModel):
    position: int
    assessment_code: str
    session_id: uuid.UUID
    session_token: str
    status: str
    source: str = "manual"


class CreateQueueResponse(BaseModel):
    queue_id: uuid.UUID
    queue_token: str
    portal_url: str
    items: list[QueueItemResponse] = Field(default_factory=list)


class QueueInfoResponse(BaseModel):
    queue_id: uuid.UUID
    queue_token: str
    status: str
    total: int = 0
    # 1-based position of the current active item (the next session the
    # patient should answer); null when the queue is fully complete.
    position: int | None = None
    current_session_token: str | None = None
    chain_complete: bool = False
    items: list[QueueItemResponse] = Field(default_factory=list)
