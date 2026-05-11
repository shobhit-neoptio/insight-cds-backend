"""Pure computation engines for Layers 1-3.

No I/O, no DB access — just math on in-memory data structures.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from itertools import combinations

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score

from .entities import (
    BridgeSignal,
    ClusterProfile,
    ComorbidityResult,
    ConfidenceLevel,
    FindingPairStats,
    PatientClusterAssignment,
    PatientProfilingResult,
    PatientSignalVector,
    SignalAnalysisResult,
    SignalImportance,
    SignalState,
)


# ---------------------------------------------------------------------------
# Layer 1: Comorbidity
# ---------------------------------------------------------------------------

MIN_N_COOCCURRENCE = 10
MIN_N_LIFT = 20


def compute_comorbidity(vectors: list[PatientSignalVector]) -> ComorbidityResult:
    """Build co-occurrence matrix and lift for every finding pair."""

    finding_sets: dict[str, set[int]] = defaultdict(set)
    for idx, v in enumerate(vectors):
        for fc in v.findings_positive:
            finding_sets[fc].add(idx)

    finding_codes = sorted(finding_sets.keys())
    prevalence = {fc: len(finding_sets[fc]) for fc in finding_codes}
    n = len(vectors)
    pairs: list[FindingPairStats] = []

    for fa, fb in combinations(finding_codes, 2):
        set_a = finding_sets[fa]
        set_b = finding_sets[fb]
        n_both = len(set_a & set_b)
        n_a = len(set_a)
        n_b = len(set_b)
        n_total = n

        if n_total == 0:
            continue

        p_ab = n_both / n_total
        p_a = n_a / n_total
        p_b = n_b / n_total

        lift = p_ab / (p_a * p_b) if (p_a * p_b) > 0 else 0.0

        if n_total >= MIN_N_LIFT:
            conf = ConfidenceLevel.HIGH if n_both >= 5 else ConfidenceLevel.MODERATE
        elif n_total >= MIN_N_COOCCURRENCE:
            conf = ConfidenceLevel.MODERATE
        elif n_total >= 3:
            conf = ConfidenceLevel.PRELIMINARY
        else:
            conf = ConfidenceLevel.INSUFFICIENT

        pairs.append(
            FindingPairStats(
                finding_a=fa,
                finding_b=fb,
                n_both=n_both,
                n_a=n_a,
                n_b=n_b,
                n_total=n_total,
                co_occurrence=p_ab,
                lift=lift,
                confidence=conf,
            )
        )

    return ComorbidityResult(pairs=pairs, finding_prevalence=prevalence, patient_count=n)


# ---------------------------------------------------------------------------
# Layer 2: Signal Analysis
# ---------------------------------------------------------------------------


def compute_signal_analysis(
    vectors: list[PatientSignalVector],
    finding_to_signals: dict[str, list[str]],
    signal_defs: dict[str, "SignalDefinition"],
    signal_to_findings: dict[str, list[str]],
) -> SignalAnalysisResult:
    from .entities import SignalDefinition  # local to avoid circular at module level

    importance_by_finding: dict[str, list[SignalImportance]] = {}

    all_findings: set[str] = set()
    for v in vectors:
        all_findings.update(v.findings_positive)

    for finding_code in sorted(all_findings):
        related_signals = finding_to_signals.get(finding_code, [])
        importances: list[SignalImportance] = []

        for sig_code in related_signals:
            tp = fp = fn = tn = 0
            for v in vectors:
                sig_state = v.signals.get(sig_code, SignalState.NOT_ASSESSED)
                if sig_state == SignalState.NOT_ASSESSED:
                    continue
                sig_present = sig_state == SignalState.PRESENT
                finding_present = finding_code in v.findings_positive

                if sig_present and finding_present:
                    tp += 1
                elif sig_present and not finding_present:
                    fp += 1
                elif not sig_present and finding_present:
                    fn += 1
                else:
                    tn += 1

            odds_ratio = _safe_odds_ratio(tp, fp, fn, tn)
            info_gain = _information_gain(tp, fp, fn, tn)

            importances.append(
                SignalImportance(
                    signal_code=sig_code,
                    finding_code=finding_code,
                    odds_ratio=odds_ratio,
                    information_gain=info_gain,
                    tp=tp,
                    fp=fp,
                    fn=fn,
                    tn=tn,
                )
            )

        importances.sort(key=lambda x: x.information_gain, reverse=True)
        for rank, imp in enumerate(importances, 1):
            imp.rank = rank
        importance_by_finding[finding_code] = importances

    bridges = _compute_bridge_signals(vectors, signal_defs, signal_to_findings)

    return SignalAnalysisResult(
        importance_by_finding=importance_by_finding,
        bridge_signals=bridges,
    )


def _safe_odds_ratio(tp: int, fp: int, fn: int, tn: int) -> float:
    numerator = (tp + 0.5) * (tn + 0.5)
    denominator = (fp + 0.5) * (fn + 0.5)
    return numerator / denominator if denominator > 0 else 0.0


def _information_gain(tp: int, fp: int, fn: int, tn: int) -> float:
    total = tp + fp + fn + tn
    if total == 0:
        return 0.0

    h_parent = _entropy_binary((tp + fn) / total)

    n_pos = tp + fp
    n_neg = fn + tn
    if n_pos == 0 or n_neg == 0:
        return 0.0

    h_pos = _entropy_binary(tp / n_pos)
    h_neg = _entropy_binary(fn / n_neg)

    return h_parent - (n_pos / total) * h_pos - (n_neg / total) * h_neg


def _entropy_binary(p: float) -> float:
    if p <= 0 or p >= 1:
        return 0.0
    return -(p * math.log2(p) + (1 - p) * math.log2(1 - p))


def _compute_bridge_signals(
    vectors: list[PatientSignalVector],
    signal_defs: dict,
    signal_to_findings: dict[str, list[str]],
) -> list[BridgeSignal]:
    """Identify bridge vs discriminator signals using observed data."""

    signal_finding_observed: dict[str, set[str]] = defaultdict(set)
    for v in vectors:
        for sig_code, state in v.signals.items():
            if state == SignalState.PRESENT:
                for fc in v.findings_positive:
                    if fc in signal_to_findings.get(sig_code, []):
                        signal_finding_observed[sig_code].add(fc)

    if not signal_finding_observed:
        for sig_code, finding_codes in signal_to_findings.items():
            signal_finding_observed[sig_code] = set(finding_codes)

    all_signals = set(signal_finding_observed.keys())
    all_findings = set()
    for fcs in signal_finding_observed.values():
        all_findings.update(fcs)

    centrality: dict[str, float] = {}
    for sig_code in all_signals:
        connected = signal_finding_observed[sig_code]
        centrality[sig_code] = len(connected) / max(len(all_findings), 1)

    bridges: list[BridgeSignal] = []
    for sig_code in sorted(all_signals, key=lambda s: centrality.get(s, 0), reverse=True):
        sig_def = signal_defs.get(sig_code)
        if not sig_def:
            continue
        connected = sorted(signal_finding_observed[sig_code])
        bridges.append(
            BridgeSignal(
                signal_code=sig_code,
                label=sig_def.label,
                domain=sig_def.domain,
                connected_findings=connected,
                finding_count=len(connected),
                betweenness_centrality=centrality[sig_code],
                is_discriminator=len(connected) == 1,
            )
        )

    return bridges


# ---------------------------------------------------------------------------
# Layer 3: Patient Profiling
# ---------------------------------------------------------------------------

K_MIN = 2
K_MAX = 10


def compute_patient_profiles(
    vectors: list[PatientSignalVector],
    signal_codes: list[str],
) -> PatientProfilingResult:
    """K-means clustering on patient signal vectors."""

    if len(vectors) < K_MIN:
        return PatientProfilingResult(
            clusters=[], assignments=[], optimal_k=0, silhouette_score=0.0
        )

    matrix, population_means = _build_matrix(vectors, signal_codes)

    k_max = min(K_MAX, len(vectors) - 1)
    if k_max < K_MIN:
        k_max = K_MIN

    best_k = K_MIN
    best_score = -1.0
    best_model: KMeans | None = None

    for k in range(K_MIN, k_max + 1):
        model = KMeans(n_clusters=k, n_init=10, random_state=42)
        labels = model.fit_predict(matrix)
        if len(set(labels)) < 2:
            continue
        score = float(silhouette_score(matrix, labels))
        if score > best_score:
            best_score = score
            best_k = k
            best_model = model

    if best_model is None:
        best_model = KMeans(n_clusters=K_MIN, n_init=10, random_state=42)
        best_model.fit(matrix)
        best_score = 0.0

    labels = best_model.predict(matrix)
    centroids = best_model.cluster_centers_

    distances = np.linalg.norm(matrix - centroids[labels], axis=1)
    dist_mean = float(np.mean(distances))
    dist_std = float(np.std(distances)) if len(distances) > 1 else 0.0
    anomaly_threshold = dist_mean + 2 * dist_std

    cluster_profiles: list[ClusterProfile] = []
    for cluster_id in range(best_k):
        mask = labels == cluster_id
        cluster_vectors = [v for v, m in zip(vectors, mask) if m]
        centroid = centroids[cluster_id]

        centroid_dict = {sc: float(centroid[i]) for i, sc in enumerate(signal_codes)}
        top_signals = sorted(centroid_dict, key=centroid_dict.get, reverse=True)[:10]

        finding_dist: Counter[str] = Counter()
        for v in cluster_vectors:
            for fc in v.findings_positive:
                finding_dist[fc] += 1

        cluster_profiles.append(
            ClusterProfile(
                cluster_id=cluster_id,
                size=int(mask.sum()),
                centroid=centroid_dict,
                top_signals=top_signals,
                finding_distribution=dict(finding_dist),
            )
        )

    assignments: list[PatientClusterAssignment] = []
    for i, v in enumerate(vectors):
        assignments.append(
            PatientClusterAssignment(
                patient_id=v.patient_id,
                cluster_id=int(labels[i]),
                distance=float(distances[i]),
                is_anomaly=float(distances[i]) > anomaly_threshold,
            )
        )

    return PatientProfilingResult(
        clusters=cluster_profiles,
        assignments=assignments,
        optimal_k=best_k,
        silhouette_score=best_score,
    )


def _build_matrix(
    vectors: list[PatientSignalVector],
    signal_codes: list[str],
) -> tuple[np.ndarray, dict[str, float]]:
    """Build numeric matrix from signal vectors.

    NOT_ASSESSED values are imputed with the population mean for that signal.
    """
    n = len(vectors)
    m = len(signal_codes)
    raw = np.full((n, m), np.nan)

    code_to_idx = {sc: i for i, sc in enumerate(signal_codes)}
    for row, v in enumerate(vectors):
        for sig_code, state in v.signals.items():
            col = code_to_idx.get(sig_code)
            if col is None:
                continue
            if state == SignalState.PRESENT:
                raw[row, col] = 1.0
            elif state == SignalState.ABSENT:
                raw[row, col] = 0.0

    col_means = np.nanmean(raw, axis=0)
    col_means = np.where(np.isnan(col_means), 0.0, col_means)
    population_means = {sc: float(col_means[i]) for i, sc in enumerate(signal_codes)}

    for col in range(m):
        mask = np.isnan(raw[:, col])
        raw[mask, col] = col_means[col]

    return raw, population_means
