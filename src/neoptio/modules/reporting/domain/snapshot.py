"""ReportSnapshot v1 — the canonical content contract.

A ReportSnapshot is produced by the Composer from immutable source data
(screening session + responses + results + clinical model) and is persisted
verbatim in `clinical.reports.snapshot`. Every renderer (Vue web, Jinja PDF,
future FHIR exporter) consumes the same snapshot; nothing downstream
re-derives clinical facts.

Contract:
  - Purely structured; never contains heuristic prose.
  - Every block is versioned together via `schema_version`.
  - Every block carries `spec_driven: bool` so renderers can explicitly
    badge heuristic content if it ever appears.
  - Canonical JSON serialization (sorted keys, no whitespace) is hashed
    with SHA-256 to produce the `integrity_hash` stored on the report row.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

SNAPSHOT_SCHEMA_VERSION = "1"


# ── Block ids ──────────────────────────────────────────────────────────

# ── Catalogue ──
#
# Block-id taxonomy. CORE_BLOCK_IDS are the CDS-mandatory clinical content;
# OPTIONAL_BLOCK_IDS round out the 21-section catalogue derived from the
# legacy simulation-system audit report so a clinician can build out a
# report identical to the one the validation studio produces.
#
# Adding a new block here automatically:
#   • flows it into the renderer's _DEFAULT_ORDER (pdf_renderer.py),
#   • is picked up by the governance template builder catalogue (FE),
#   • round-trips through ReportSnapshot.model_validate.
#
# It does **not** auto-wire a Composer producer — blocks without composer
# output are simply absent from the snapshot and the renderer skips them.

BlockId = Literal[
    # ── Cover & disclaimer ──
    "disclaimer",
    # ── Subject & narrative ──
    "subject",
    "presenting_summary",
    "clinician_themes",
    # ── Spec-driven clinical evidence ──
    "clinical_impressions",
    "additional_pathways",
    "signals",
    "safety",
    # ── Provenance & coverage ──
    "coverage",
    "appendix_interview_log",
    "fact_dictionary",
    "integrity",
    # ── Research / algorithm telemetry ──
    "research_metrics",
    "reasoning_trace",
    # ── QA / model diagnostics ──
    "qa_checks",
    "clinical_coherence",
    "completeness_check",
    "spec_compliance",
    "exit_conditions",
    "model_improvements",
    "algorithm_queueing",
    # ── Clinician guidance & meta ──
    "clinician_considerations",
    "about_report",
]

CORE_BLOCK_IDS: tuple[BlockId, ...] = (
    "subject",
    "clinical_impressions",
    "additional_pathways",
    "signals",
    "safety",
    "coverage",
    "integrity",
    "appendix_interview_log",
)

# Optional blocks. Composer fills these only when source data is present;
# the renderer silently drops missing entries.  Order here is the canonical
# 21-section catalogue order from the simulation system.
OPTIONAL_BLOCK_IDS: tuple[BlockId, ...] = (
    "disclaimer",
    "presenting_summary",
    "clinician_themes",
    "fact_dictionary",
    "research_metrics",
    "reasoning_trace",
    "qa_checks",
    "clinical_coherence",
    "completeness_check",
    "spec_compliance",
    "exit_conditions",
    "model_improvements",
    "algorithm_queueing",
    "clinician_considerations",
    "about_report",
)

ALL_BLOCK_IDS: tuple[BlockId, ...] = CORE_BLOCK_IDS + OPTIONAL_BLOCK_IDS


# ── Common primitives ─────────────────────────────────────────────────


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ── Block: subject ────────────────────────────────────────────────────


class Demographics(_Strict):
    date_of_birth: str | None = None  # ISO-8601 date, never a live query
    age_years: int | None = None
    sex: str | None = None
    gender_identity: str | None = None
    language_preference: str | None = None


class SubjectRef(_Strict):
    id: str
    code: str | None = None
    title: str | None = None


class SubjectBlockData(_Strict):
    patient_id: str
    initials: str
    demographics: Demographics
    episode: SubjectRef | None = None
    task: SubjectRef
    issued_at: datetime


class SubjectBlock(_Strict):
    id: Literal["subject"] = "subject"
    kind: Literal["subject"] = "subject"
    spec_driven: bool = True
    data: SubjectBlockData


# ── Block: clinical_impressions ───────────────────────────────────────


class CriterionComponent(_Strict):
    node_id: str
    question_text: str | None = None
    answer: str | None = None
    score: int | None = None
    narrative_present: bool = False
    narrative: str | None = None  # present only when non-empty; renderers treat as illustrative
    # Optional structured fields (rich algorithms)
    symptom_label: str | None = None
    dsm_text: str | None = None
    is_core: bool = False


class CriterionEvidence(_Strict):
    label: str  # e.g. "A", "B", "C" — from clinical model
    description: str | None = None
    rule_type: Literal["boolean", "symptom_count", "other"] = "other"
    threshold: int | None = None  # e.g. "N of M"
    symptom_count: int | None = None
    met: bool
    components: list[CriterionComponent] = Field(default_factory=list)
    # When the spec tracks core vs non-core symptoms separately (DSM-style maps)
    core_symptom_count: int | None = None
    core_symptom_threshold: int | None = None


class FindingRelationshipRef(_Strict):
    """Structured finding-to-finding edge from the clinical model (spec-driven)."""

    relationship_type_code: str
    target_finding_code: str
    target_name: str | None = None
    descriptor: str | None = None


class FindingEvidence(_Strict):
    finding_code: str
    name: str
    icd10: str | None = None
    dsm5tr_disorder_name: str | None = None
    assessment_code: str | None = None
    criteria: list[CriterionEvidence] = Field(default_factory=list)
    relationships: list[FindingRelationshipRef] = Field(default_factory=list)


class ClinicalImpressionsBlock(_Strict):
    id: Literal["clinical_impressions"] = "clinical_impressions"
    kind: Literal["criteria_met"] = "criteria_met"
    spec_driven: bool = True
    items: list[FindingEvidence] = Field(default_factory=list)


# ── Block: additional_pathways ────────────────────────────────────────


Verdict = Literal["not_met", "partial", "screened", "insufficient_info", "rule_out"]


class PathwayEvidence(_Strict):
    finding_code: str | None = None
    assessment_code: str
    name: str
    icd10: str | None = None
    verdict: Verdict
    criteria: list[CriterionEvidence] = Field(default_factory=list)
    relationships: list[FindingRelationshipRef] = Field(default_factory=list)


class AdditionalPathwaysBlock(_Strict):
    id: Literal["additional_pathways"] = "additional_pathways"
    kind: Literal["criteria_evaluated"] = "criteria_evaluated"
    spec_driven: bool = True
    items: list[PathwayEvidence] = Field(default_factory=list)


# ── Block: signals ────────────────────────────────────────────────────


class Signal(_Strict):
    code: str
    label: str
    domain: str  # e.g. "mood", "anxiety", "sleep", "cognition", "trauma", "safety", "substance", "function"
    sources: list[str] = Field(default_factory=list)  # node_ids
    finding_codes: list[str] = Field(default_factory=list)


class SignalsBlock(_Strict):
    id: Literal["signals"] = "signals"
    kind: Literal["signal_grid"] = "signal_grid"
    spec_driven: bool = True
    items: list[Signal] = Field(default_factory=list)


# ── Block: safety ─────────────────────────────────────────────────────


Severity = Literal["low", "medium", "high", "critical"]


class SafetyItem(_Strict):
    code: str
    label: str
    severity: Severity
    source: Literal["signal", "flagged_node"]
    node_ids: list[str] = Field(default_factory=list)
    detail_struct: dict[str, str] = Field(default_factory=dict)


class SafetyBlock(_Strict):
    id: Literal["safety"] = "safety"
    kind: Literal["safety_panel"] = "safety_panel"
    spec_driven: bool = True
    items: list[SafetyItem] = Field(default_factory=list)


# ── Block: coverage ───────────────────────────────────────────────────


class CoverageItem(_Strict):
    assessment_code: str
    assessment_name: str | None = None
    level: str
    asked: int
    answered: int
    produced_findings: list[str] = Field(default_factory=list)
    session_id: str
    parent_session_id: str | None = None
    status: str
    exit_reason: str | None = None


class CoverageBlock(_Strict):
    id: Literal["coverage"] = "coverage"
    kind: Literal["module_coverage"] = "module_coverage"
    spec_driven: bool = True
    items: list[CoverageItem] = Field(default_factory=list)


# ── Block: integrity ──────────────────────────────────────────────────


class IntegrityData(_Strict):
    integrity_hash: str
    model_version_id: str
    ontology_version: str
    run_fingerprint: str
    schema_version: str
    snapshot_generated_at: datetime
    template_version_id: str | None = None  # filled by renderer at read time


class IntegrityBlock(_Strict):
    id: Literal["integrity"] = "integrity"
    kind: Literal["metadata"] = "metadata"
    spec_driven: bool = True
    data: IntegrityData


# ── Block: appendix_interview_log ─────────────────────────────────────


class InterviewRow(_Strict):
    node_id: str
    question: str | None = None
    answer: str | None = None
    score: int | None = None
    narrative: str | None = None
    sequence: int


class InterviewGroup(_Strict):
    assessment_code: str
    assessment_name: str | None = None
    session_id: str
    rows: list[InterviewRow] = Field(default_factory=list)


class AppendixInterviewLogBlock(_Strict):
    id: Literal["appendix_interview_log"] = "appendix_interview_log"
    kind: Literal["appendix"] = "appendix"
    spec_driven: bool = True
    groups: list[InterviewGroup] = Field(default_factory=list)


# ── Optional blocks ───────────────────────────────────────────────────


class ResearchMetricsData(_Strict):
    questions_total: int
    questions_answered: int
    words_total: int
    narrative_engagement: float  # 0..1


class ResearchMetricsBlock(_Strict):
    id: Literal["research_metrics"] = "research_metrics"
    kind: Literal["metrics"] = "metrics"
    spec_driven: bool = True
    data: ResearchMetricsData


class ReasoningTraceEntry(_Strict):
    algorithm_id: str
    event: str
    assessment_code: str | None = None
    finding_code: str | None = None
    result: bool
    ast: dict = Field(default_factory=dict)


class ReasoningTraceBlock(_Strict):
    id: Literal["reasoning_trace"] = "reasoning_trace"
    kind: Literal["reasoning"] = "reasoning"
    spec_driven: bool = True
    algorithms: list[ReasoningTraceEntry] = Field(default_factory=list)


class QaChecksData(_Strict):
    coherence: dict = Field(default_factory=dict)
    completeness: dict = Field(default_factory=dict)
    spec_compliance: dict = Field(default_factory=dict)
    exit_conditions: list[dict] = Field(default_factory=list)


class QaChecksBlock(_Strict):
    id: Literal["qa_checks"] = "qa_checks"
    kind: Literal["qa"] = "qa"
    spec_driven: bool = True
    data: QaChecksData


# ── 21-section parity blocks ──────────────────────────────────────────
#
# The blocks below mirror the discrete sections produced by the legacy
# simulation-system audit report. Every block ships a minimal, strictly
# typed payload; the Composer is free to populate them progressively.
# When source data is unavailable the block simply does not appear in
# the snapshot and the renderer skips it (see `_order_blocks`).

# ── Block: disclaimer (free text overlay positioned in the flow) ──────


class DisclaimerData(_Strict):
    title: str | None = None
    html: str | None = None  # falls back to template.text_overrides.disclaimer_html


class DisclaimerBlock(_Strict):
    id: Literal["disclaimer"] = "disclaimer"
    kind: Literal["text_panel"] = "text_panel"
    spec_driven: bool = True
    data: DisclaimerData


# ── Block: presenting_summary ─────────────────────────────────────────


class PresentingSummaryData(_Strict):
    summary: str | None = None
    voice_excerpts: list[str] = Field(default_factory=list)


class PresentingSummaryBlock(_Strict):
    id: Literal["presenting_summary"] = "presenting_summary"
    kind: Literal["narrative"] = "narrative"
    spec_driven: bool = True
    data: PresentingSummaryData


# ── Block: clinician_themes ───────────────────────────────────────────


class ThemeItem(_Strict):
    code: str
    label: str
    description: str | None = None
    supporting_node_ids: list[str] = Field(default_factory=list)
    finding_codes: list[str] = Field(default_factory=list)


class ClinicianThemesBlock(_Strict):
    id: Literal["clinician_themes"] = "clinician_themes"
    kind: Literal["theme_list"] = "theme_list"
    spec_driven: bool = True
    items: list[ThemeItem] = Field(default_factory=list)


# ── Block: fact_dictionary (patient-self-reported structured facts) ───


class FactItem(_Strict):
    node_id: str
    label: str
    value: str | None = None
    source: str | None = None  # e.g. assessment_code or "patient_voice"
    category: str | None = None  # e.g. "demographic", "history", "behavior"


class FactDictionaryBlock(_Strict):
    id: Literal["fact_dictionary"] = "fact_dictionary"
    kind: Literal["fact_table"] = "fact_table"
    spec_driven: bool = True
    items: list[FactItem] = Field(default_factory=list)


# ── QA-section blocks: shared check primitives ────────────────────────


class CheckItem(_Strict):
    """Generic QA / coherence / completeness check row."""

    code: str
    label: str
    passed: bool
    severity: Literal["info", "warning", "error"] = "info"
    detail: str | None = None
    related_node_ids: list[str] = Field(default_factory=list)


class ClinicalCoherenceBlock(_Strict):
    id: Literal["clinical_coherence"] = "clinical_coherence"
    kind: Literal["check_list"] = "check_list"
    spec_driven: bool = True
    items: list[CheckItem] = Field(default_factory=list)


class CompletenessCheckBlock(_Strict):
    id: Literal["completeness_check"] = "completeness_check"
    kind: Literal["check_list"] = "check_list"
    spec_driven: bool = True
    items: list[CheckItem] = Field(default_factory=list)


class SpecComplianceBlock(_Strict):
    id: Literal["spec_compliance"] = "spec_compliance"
    kind: Literal["check_list"] = "check_list"
    spec_driven: bool = True
    items: list[CheckItem] = Field(default_factory=list)


class ExitConditionItem(_Strict):
    assessment_code: str
    reason: str
    detail: str | None = None
    triggered_node_id: str | None = None


class ExitConditionsBlock(_Strict):
    id: Literal["exit_conditions"] = "exit_conditions"
    kind: Literal["exit_list"] = "exit_list"
    spec_driven: bool = True
    items: list[ExitConditionItem] = Field(default_factory=list)


# ── Model improvement / queueing telemetry (research) ─────────────────


class ImprovementRecommendation(_Strict):
    code: str
    title: str
    rationale: str | None = None
    severity: Literal["low", "medium", "high"] = "medium"


class ModelImprovementsBlock(_Strict):
    id: Literal["model_improvements"] = "model_improvements"
    kind: Literal["recommendation_list"] = "recommendation_list"
    spec_driven: bool = True
    items: list[ImprovementRecommendation] = Field(default_factory=list)


class QueuedAlgorithmItem(_Strict):
    order: int
    algorithm_id: str
    assessment_code: str | None = None
    finding_code: str | None = None
    triggered_by: str | None = None
    notes: str | None = None


class AlgorithmQueueingBlock(_Strict):
    id: Literal["algorithm_queueing"] = "algorithm_queueing"
    kind: Literal["queue_list"] = "queue_list"
    spec_driven: bool = True
    items: list[QueuedAlgorithmItem] = Field(default_factory=list)


# ── Free-text guidance blocks (clinician-authored copy) ───────────────


class ClinicianConsiderationsData(_Strict):
    html: str | None = None  # rendered as trusted clinician copy


class ClinicianConsiderationsBlock(_Strict):
    id: Literal["clinician_considerations"] = "clinician_considerations"
    kind: Literal["text_panel"] = "text_panel"
    spec_driven: bool = True
    data: ClinicianConsiderationsData


class AboutReportData(_Strict):
    html: str | None = None
    generator_version: str | None = None


class AboutReportBlock(_Strict):
    id: Literal["about_report"] = "about_report"
    kind: Literal["text_panel"] = "text_panel"
    spec_driven: bool = True
    data: AboutReportData


# ── Engagement & snapshot envelope ────────────────────────────────────


class Engagement(_Strict):
    narrative_responses_with_text: int = 0
    narrative_prompts_total: int = 0


AnyBlock = Annotated[
    Union[
        SubjectBlock,
        ClinicalImpressionsBlock,
        AdditionalPathwaysBlock,
        SignalsBlock,
        SafetyBlock,
        CoverageBlock,
        IntegrityBlock,
        AppendixInterviewLogBlock,
        ResearchMetricsBlock,
        ReasoningTraceBlock,
        QaChecksBlock,
        # 21-section catalogue parity blocks
        DisclaimerBlock,
        PresentingSummaryBlock,
        ClinicianThemesBlock,
        FactDictionaryBlock,
        ClinicalCoherenceBlock,
        CompletenessCheckBlock,
        SpecComplianceBlock,
        ExitConditionsBlock,
        ModelImprovementsBlock,
        AlgorithmQueueingBlock,
        ClinicianConsiderationsBlock,
        AboutReportBlock,
    ],
    Field(discriminator="id"),
]


class ReportSnapshot(_Strict):
    """Top-level snapshot envelope — frozen payload persisted on the report row."""

    report_schema_version: str = SNAPSHOT_SCHEMA_VERSION
    blocks: list[AnyBlock] = Field(default_factory=list)
    engagement: Engagement = Field(default_factory=Engagement)


__all__ = [
    "SNAPSHOT_SCHEMA_VERSION",
    "BlockId",
    "CORE_BLOCK_IDS",
    "OPTIONAL_BLOCK_IDS",
    "ALL_BLOCK_IDS",
    "Demographics",
    "SubjectRef",
    "SubjectBlockData",
    "SubjectBlock",
    "CriterionComponent",
    "CriterionEvidence",
    "FindingRelationshipRef",
    "FindingEvidence",
    "ClinicalImpressionsBlock",
    "PathwayEvidence",
    "AdditionalPathwaysBlock",
    "Verdict",
    "Signal",
    "SignalsBlock",
    "SafetyItem",
    "SafetyBlock",
    "Severity",
    "CoverageItem",
    "CoverageBlock",
    "IntegrityData",
    "IntegrityBlock",
    "InterviewRow",
    "InterviewGroup",
    "AppendixInterviewLogBlock",
    "ResearchMetricsData",
    "ResearchMetricsBlock",
    "ReasoningTraceEntry",
    "ReasoningTraceBlock",
    "QaChecksData",
    "QaChecksBlock",
    # 21-section catalogue parity exports
    "DisclaimerData",
    "DisclaimerBlock",
    "PresentingSummaryData",
    "PresentingSummaryBlock",
    "ThemeItem",
    "ClinicianThemesBlock",
    "FactItem",
    "FactDictionaryBlock",
    "CheckItem",
    "ClinicalCoherenceBlock",
    "CompletenessCheckBlock",
    "SpecComplianceBlock",
    "ExitConditionItem",
    "ExitConditionsBlock",
    "ImprovementRecommendation",
    "ModelImprovementsBlock",
    "QueuedAlgorithmItem",
    "AlgorithmQueueingBlock",
    "ClinicianConsiderationsData",
    "ClinicianConsiderationsBlock",
    "AboutReportData",
    "AboutReportBlock",
    "Engagement",
    "AnyBlock",
    "ReportSnapshot",
]
