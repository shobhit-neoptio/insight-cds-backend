"""Assessment domain entities — shared + tenant schema objects."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from neoptio.shared_kernel.entity import BaseEntity, BaseRecord, new_uuid, utcnow

from .enums import AlgorithmEvent, DataType, ModelStatus, ModuleType, SessionStatus


@dataclass
class ClinicalModelVersion(BaseEntity):
    model_id: str = ""
    model_name: str = ""
    version: str = ""
    status: ModelStatus = ModelStatus.DRAFT
    questions_hash: str | None = None
    algorithms_hash: str | None = None
    enumerations_hash: str | None = None
    published_at: datetime | None = None
    published_by: uuid.UUID | None = None


@dataclass
class ClinicalModule(BaseRecord):
    model_version_id: uuid.UUID = field(default_factory=new_uuid)
    module_code: str = ""
    module_type: ModuleType = ModuleType.ASSESSMENT
    is_user_assignable: bool = False
    name: str = ""
    client_friendly_name: str | None = None
    description: str | None = None
    estimated_duration: str | None = None


@dataclass
class ClinicalAssessment(BaseRecord):
    module_id: uuid.UUID = field(default_factory=new_uuid)
    assessment_code: str = ""
    level: str = "L0"
    is_user_assignable: bool = False
    name: str = ""
    client_friendly_name: str | None = None
    description: str | None = None
    estimated_duration: str | None = None
    question_graph: list[dict] = field(default_factory=list)


@dataclass
class ResponseEntry:
    """One authored answer for an enumeration question.

    Replaces the legacy paired (`target`, `signal_codes`) cells in workbook
    v1.0.5 and earlier. The score is the canonical numeric value used by the
    v1.1.0 algorithm engine; boolean facts encode as 0 / 1.
    """

    target: str = ""
    signals: list[str] = field(default_factory=list)
    score: int = 0


@dataclass
class QuestionNode:
    """Value object representing a single node in the question DAG."""

    node_id: str
    fact_id: str
    fact_group: str | None
    node_text: str
    data_type: DataType
    is_deterministic: bool
    enumeration_type: str | None
    responses: dict[str, ResponseEntry]
    is_restart_point: bool
    sequence: int


@dataclass
class ClinicalEnumeration(BaseRecord):
    model_version_id: uuid.UUID = field(default_factory=new_uuid)
    enumeration_type: str = ""
    language_code: str = "en_CA"
    seq: int = 0
    value: str = ""
    derived_value: str | None = None
    tags: str | None = None


@dataclass
class ClinicalAlgorithm(BaseRecord):
    model_version_id: uuid.UUID = field(default_factory=new_uuid)
    algorithm_id: str = ""
    event: AlgorithmEvent = AlgorithmEvent.FINDING
    assessment_code: str | None = None
    finding_code: str | None = None
    priority: int | None = None
    algorithm: dict = field(default_factory=dict)
    change_control: str | None = None


@dataclass
class ClinicalFinding(BaseRecord):
    model_version_id: uuid.UUID = field(default_factory=new_uuid)
    finding_code: str = ""
    name: str = ""
    dsm5tr_disorder_name: str | None = None
    client_friendly_name: str | None = None
    icd10_code: str | None = None
    tags: str | None = None


@dataclass
class ClinicalFindingRelationship(BaseRecord):
    model_version_id: uuid.UUID = field(default_factory=new_uuid)
    source_finding_code: str = ""
    target_finding_code: str = ""
    sequence: int = 0
    relationship_type_code: str = ""
    descriptor: str | None = None


# ── Tenant-scoped screening entities ────────────────────────────────────


@dataclass
class ScreeningSession(BaseEntity):
    task_id: uuid.UUID = field(default_factory=new_uuid)
    model_version_id: uuid.UUID = field(default_factory=new_uuid)
    assessment_code: str = ""
    token: str = ""
    assigned_by: uuid.UUID = field(default_factory=new_uuid)
    parent_session_id: uuid.UUID | None = None
    status: SessionStatus = SessionStatus.ASSIGNED
    current_node_id: str | None = None
    answered_count: int = 0
    total_count: int | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    deleted_at: datetime | None = None


@dataclass
class ScreeningResponse(BaseRecord):
    session_id: uuid.UUID = field(default_factory=new_uuid)
    node_id: str = ""
    fact_id: str = ""
    fact_group: str | None = None
    data_type: str = ""
    response_value: str | None = None
    score: int = 0
    is_derived: bool = False
    derived_source: str | None = None
    sequence: int = 0
    responded_at: datetime = field(default_factory=utcnow)


@dataclass
class ScreeningResult(BaseRecord):
    session_id: uuid.UUID = field(default_factory=new_uuid)
    evaluations: dict = field(default_factory=dict)
    findings_positive: list[str] = field(default_factory=list)
    assessments_recommended: list[str] = field(default_factory=list)
    report: dict = field(default_factory=dict)
    evaluated_at: datetime = field(default_factory=utcnow)
