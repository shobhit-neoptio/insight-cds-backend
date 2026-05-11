"""Observatory API response schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


# ── Snapshot ──────────────────────────────────────────────────────────────


class SnapshotSummary(BaseModel):
    id: str
    model_version_id: str | None
    time_window_start: datetime | None
    time_window_end: datetime | None
    patient_count: int
    signal_count: int
    finding_count: int
    computed_at: datetime


class ComputeRequest(BaseModel):
    model_version_id: str | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None


class ComputeResponse(BaseModel):
    snapshot_id: str
    patient_count: int
    finding_count: int
    computed_at: datetime


# ── Layer 1: Comorbidity ──────────────────────────────────────────────────


class FindingPairResponse(BaseModel):
    finding_a: str
    finding_b: str
    n_both: int
    n_a: int
    n_b: int
    n_total: int
    co_occurrence: float
    lift: float
    confidence: str


class ComorbidityResponse(BaseModel):
    patient_count: int
    finding_prevalence: dict[str, int]
    pairs: list[FindingPairResponse]


class GraphNodeResponse(BaseModel):
    id: str
    label: str
    type: str
    weight: float | None = None


class GraphEdgeResponse(BaseModel):
    source: str
    target: str
    weight: float
    type: str | None = None


class NetworkGraphResponse(BaseModel):
    nodes: list[GraphNodeResponse]
    edges: list[GraphEdgeResponse]


# ── Layer 2: Signal Analysis ──────────────────────────────────────────────


class SignalImportanceResponse(BaseModel):
    signal_code: str
    finding_code: str
    odds_ratio: float
    information_gain: float
    tp: int
    fp: int
    fn: int
    tn: int
    rank: int


class BridgeSignalResponse(BaseModel):
    signal_code: str
    label: str
    domain: str
    connected_findings: list[str]
    finding_count: int
    betweenness_centrality: float
    is_discriminator: bool


# ── Layer 3: Patient Profiling ────────────────────────────────────────────


class ClusterProfileResponse(BaseModel):
    cluster_id: int
    size: int
    top_signals: list[str]
    finding_distribution: dict[str, int]


class ClusterSummaryResponse(BaseModel):
    optimal_k: int
    silhouette_score: float
    clusters: list[ClusterProfileResponse]


class PatientProfileResponse(BaseModel):
    patient_id: str
    cluster_id: int
    distance: float
    is_anomaly: bool
    signals: dict[str, str]
    findings_positive: list[str]
    coverage_depth: int
