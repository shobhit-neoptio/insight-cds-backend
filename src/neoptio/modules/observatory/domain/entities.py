"""Observatory domain entities — pure data containers for analytics."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from .enums import ConfidenceLevel, SignalState


@dataclass(frozen=True)
class SignalDefinition:
    code: str
    label: str
    domain: str
    display_order: int


@dataclass(frozen=True)
class SignalFindingEdge:
    signal_code: str
    finding_code: str


@dataclass
class PatientSnapshot:
    """One patient's deepest screening chain within a time window."""

    patient_id: uuid.UUID
    session_ids: list[uuid.UUID]
    assessment_codes: list[str]
    completed_at: datetime | None
    depth: int  # count of distinct assessment levels


@dataclass
class PatientSignalVector:
    patient_id: uuid.UUID
    signals: dict[str, SignalState]  # signal_code -> state
    findings_positive: set[str]  # finding_codes
    coverage_depth: int
    assessment_codes: list[str]


@dataclass
class FindingPairStats:
    finding_a: str
    finding_b: str
    n_both: int
    n_a: int
    n_b: int
    n_total: int
    co_occurrence: float
    lift: float
    confidence: ConfidenceLevel


@dataclass
class ComorbidityResult:
    pairs: list[FindingPairStats]
    finding_prevalence: dict[str, int]  # finding_code -> patient count
    patient_count: int


@dataclass
class SignalImportance:
    signal_code: str
    finding_code: str
    odds_ratio: float
    information_gain: float
    tp: int
    fp: int
    fn: int
    tn: int
    rank: int = 0


@dataclass
class BridgeSignal:
    signal_code: str
    label: str
    domain: str
    connected_findings: list[str]
    finding_count: int
    betweenness_centrality: float
    is_discriminator: bool  # True if high OR for exactly one finding


@dataclass
class SignalAnalysisResult:
    importance_by_finding: dict[str, list[SignalImportance]]
    bridge_signals: list[BridgeSignal]


@dataclass
class ClusterProfile:
    cluster_id: int
    size: int
    centroid: dict[str, float]  # signal_code -> mean value
    top_signals: list[str]  # most characteristic signals
    finding_distribution: dict[str, int]  # finding_code -> count
    label: str = ""


@dataclass
class PatientClusterAssignment:
    patient_id: uuid.UUID
    cluster_id: int
    distance: float
    is_anomaly: bool


@dataclass
class PatientProfilingResult:
    clusters: list[ClusterProfile]
    assignments: list[PatientClusterAssignment]
    optimal_k: int
    silhouette_score: float


@dataclass
class AnalyticsSnapshot:
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    model_version_id: uuid.UUID | None = None
    time_window_start: datetime | None = None
    time_window_end: datetime | None = None
    patient_count: int = 0
    signal_count: int = 0
    finding_count: int = 0
    comorbidity: ComorbidityResult | None = None
    signal_analysis: SignalAnalysisResult | None = None
    patient_profiling: PatientProfilingResult | None = None
    computed_at: datetime | None = None
