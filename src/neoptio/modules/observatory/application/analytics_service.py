"""Orchestrates the full analytics pipeline: snapshot → vectors → Layers 1-3."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.modules.observatory.application.ontology_service import OntologyIndex, load_ontology
from neoptio.modules.observatory.application.pipeline_service import (
    build_signal_vectors,
    select_snapshots,
)
from neoptio.modules.observatory.domain.engines import (
    compute_comorbidity,
    compute_patient_profiles,
    compute_signal_analysis,
)
from neoptio.modules.observatory.domain.entities import (
    AnalyticsSnapshot,
    PatientSignalVector,
)
from neoptio.modules.observatory.infrastructure.models import (
    AnalyticsSnapshotModel,
)


async def run_analytics(
    db: AsyncSession,
    *,
    model_version_id: uuid.UUID | None = None,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
) -> AnalyticsSnapshot:
    """Run the full pattern recognition pipeline and persist results."""

    ontology = await load_ontology(db, model_version_id)

    snapshots = await select_snapshots(
        db,
        ontology,
        model_version_id=model_version_id,
        window_start=window_start,
        window_end=window_end,
    )

    vectors = await build_signal_vectors(db, ontology, snapshots)

    comorbidity = compute_comorbidity(vectors)

    signal_analysis = compute_signal_analysis(
        vectors,
        finding_to_signals=dict(ontology.finding_to_signals),
        signal_defs=ontology.signals,
        signal_to_findings=dict(ontology.signal_to_findings),
    )

    profiling = compute_patient_profiles(vectors, ontology.signal_codes)

    result = AnalyticsSnapshot(
        model_version_id=model_version_id,
        time_window_start=window_start,
        time_window_end=window_end,
        patient_count=len(vectors),
        signal_count=len(ontology.signal_codes),
        finding_count=len(comorbidity.finding_prevalence),
        comorbidity=comorbidity,
        signal_analysis=signal_analysis,
        patient_profiling=profiling,
        computed_at=datetime.now(timezone.utc),
    )

    await _persist_snapshot(db, result, vectors)
    return result


async def _persist_snapshot(
    db: AsyncSession,
    snapshot: AnalyticsSnapshot,
    vectors: list[PatientSignalVector],
) -> None:
    """Write analytics results to the tenant schema."""

    comorbidity_json = None
    if snapshot.comorbidity:
        comorbidity_json = {
            "patient_count": snapshot.comorbidity.patient_count,
            "finding_prevalence": snapshot.comorbidity.finding_prevalence,
            "pairs": [
                {
                    "finding_a": p.finding_a,
                    "finding_b": p.finding_b,
                    "n_both": p.n_both,
                    "n_a": p.n_a,
                    "n_b": p.n_b,
                    "n_total": p.n_total,
                    "co_occurrence": p.co_occurrence,
                    "lift": p.lift,
                    "confidence": p.confidence.value,
                }
                for p in snapshot.comorbidity.pairs
            ],
        }

    signal_analysis_json = None
    if snapshot.signal_analysis:
        signal_analysis_json = {
            "importance_by_finding": {
                fc: [
                    {
                        "signal_code": imp.signal_code,
                        "odds_ratio": imp.odds_ratio,
                        "information_gain": imp.information_gain,
                        "tp": imp.tp,
                        "fp": imp.fp,
                        "fn": imp.fn,
                        "tn": imp.tn,
                        "rank": imp.rank,
                    }
                    for imp in imps
                ]
                for fc, imps in snapshot.signal_analysis.importance_by_finding.items()
            },
            "bridge_signals": [
                {
                    "signal_code": b.signal_code,
                    "label": b.label,
                    "domain": b.domain,
                    "connected_findings": b.connected_findings,
                    "finding_count": b.finding_count,
                    "betweenness_centrality": b.betweenness_centrality,
                    "is_discriminator": b.is_discriminator,
                }
                for b in snapshot.signal_analysis.bridge_signals
            ],
        }

    profiling_json = None
    if snapshot.patient_profiling and snapshot.patient_profiling.clusters:
        profiling_json = {
            "optimal_k": snapshot.patient_profiling.optimal_k,
            "silhouette_score": snapshot.patient_profiling.silhouette_score,
            "clusters": [
                {
                    "cluster_id": c.cluster_id,
                    "size": c.size,
                    "centroid": c.centroid,
                    "top_signals": c.top_signals,
                    "finding_distribution": c.finding_distribution,
                }
                for c in snapshot.patient_profiling.clusters
            ],
            "assignments": [
                {
                    "patient_id": str(a.patient_id),
                    "cluster_id": a.cluster_id,
                    "distance": a.distance,
                    "is_anomaly": a.is_anomaly,
                }
                for a in snapshot.patient_profiling.assignments
            ],
        }

    patient_vectors_json = [
        {
            "patient_id": str(v.patient_id),
            "signals": {k: s.value for k, s in v.signals.items()},
            "findings_positive": sorted(v.findings_positive),
            "coverage_depth": v.coverage_depth,
            "assessment_codes": v.assessment_codes,
        }
        for v in vectors
    ]

    model = AnalyticsSnapshotModel(
        id=snapshot.id,
        model_version_id=snapshot.model_version_id,
        time_window_start=snapshot.time_window_start,
        time_window_end=snapshot.time_window_end,
        patient_count=snapshot.patient_count,
        signal_count=snapshot.signal_count,
        finding_count=snapshot.finding_count,
        comorbidity_results=comorbidity_json,
        signal_analysis_results=signal_analysis_json,
        profiling_results=profiling_json,
        patient_vectors=patient_vectors_json,
        computed_at=snapshot.computed_at,
    )
    db.add(model)
    await db.flush()


async def get_snapshot(db: AsyncSession, snapshot_id: uuid.UUID) -> AnalyticsSnapshotModel | None:
    result = await db.get(AnalyticsSnapshotModel, snapshot_id)
    return result


async def list_snapshots(db: AsyncSession) -> list[AnalyticsSnapshotModel]:
    stmt = (
        AnalyticsSnapshotModel.__table__
        .select()
        .order_by(AnalyticsSnapshotModel.computed_at.desc())
    )
    from sqlalchemy import select as sa_select

    stmt = sa_select(AnalyticsSnapshotModel).order_by(AnalyticsSnapshotModel.computed_at.desc())
    result = await db.execute(stmt)
    return list(result.scalars().all())
