"""Observatory API routes — analytics endpoints for the Pattern Recognition Engine."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.api.dependencies import get_tenant_session
from neoptio.infrastructure.auth.middleware import CurrentUser, require_permission
from neoptio.modules.identity.domain.enums import Permission

from ..application import analytics_service
from ..application.ontology_service import load_ontology
from .schemas import (
    BridgeSignalResponse,
    ClusterProfileResponse,
    ClusterSummaryResponse,
    ComorbidityResponse,
    ComputeRequest,
    ComputeResponse,
    FindingPairResponse,
    GraphEdgeResponse,
    GraphNodeResponse,
    NetworkGraphResponse,
    PatientProfileResponse,
    SignalImportanceResponse,
    SnapshotSummary,
)

router = APIRouter()


# ── Compute ───────────────────────────────────────────────────────────────


@router.post("/compute", response_model=ComputeResponse)
async def compute_analytics(
    body: ComputeRequest,
    db: AsyncSession = Depends(get_tenant_session),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS)),
):
    mv_id = uuid.UUID(body.model_version_id) if body.model_version_id else None
    snapshot = await analytics_service.run_analytics(
        db,
        model_version_id=mv_id,
        window_start=body.window_start,
        window_end=body.window_end,
    )
    await db.commit()
    return ComputeResponse(
        snapshot_id=str(snapshot.id),
        patient_count=snapshot.patient_count,
        finding_count=snapshot.finding_count,
        computed_at=snapshot.computed_at,
    )


# ── Snapshots ─────────────────────────────────────────────────────────────


@router.get("/snapshots", response_model=list[SnapshotSummary])
async def list_analytics_snapshots(
    db: AsyncSession = Depends(get_tenant_session),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS)),
):
    models = await analytics_service.list_snapshots(db)
    return [
        SnapshotSummary(
            id=str(m.id),
            model_version_id=str(m.model_version_id) if m.model_version_id else None,
            time_window_start=m.time_window_start,
            time_window_end=m.time_window_end,
            patient_count=m.patient_count,
            signal_count=m.signal_count,
            finding_count=m.finding_count,
            computed_at=m.computed_at,
        )
        for m in models
    ]


# ── Layer 1: Comorbidity ──────────────────────────────────────────────────


@router.get("/snapshots/{snapshot_id}/comorbidity", response_model=ComorbidityResponse)
async def get_comorbidity(
    snapshot_id: uuid.UUID,
    min_lift: float = Query(0.0, description="Minimum lift to include"),
    db: AsyncSession = Depends(get_tenant_session),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS)),
):
    model = await analytics_service.get_snapshot(db, snapshot_id)
    if not model or not model.comorbidity_results:
        raise HTTPException(404, "Snapshot not found or no comorbidity data")

    data = model.comorbidity_results
    pairs = [
        FindingPairResponse(**p)
        for p in data["pairs"]
        if p["lift"] >= min_lift
    ]
    return ComorbidityResponse(
        patient_count=data["patient_count"],
        finding_prevalence=data["finding_prevalence"],
        pairs=pairs,
    )


@router.get("/snapshots/{snapshot_id}/comorbidity/network", response_model=NetworkGraphResponse)
async def get_comorbidity_network(
    snapshot_id: uuid.UUID,
    min_lift: float = Query(1.2, description="Minimum lift for edge inclusion"),
    db: AsyncSession = Depends(get_tenant_session),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS)),
):
    model = await analytics_service.get_snapshot(db, snapshot_id)
    if not model or not model.comorbidity_results:
        raise HTTPException(404, "Snapshot not found or no comorbidity data")

    data = model.comorbidity_results
    prevalence = data["finding_prevalence"]
    ontology = await load_ontology(db, model.model_version_id)

    finding_codes_in_data = set(prevalence.keys())
    nodes = []
    for fc in sorted(finding_codes_in_data):
        label = fc
        finding_signals = ontology.finding_to_signals.get(fc, [])
        if finding_signals:
            sig = ontology.signals.get(finding_signals[0])
            if sig:
                label = f"{fc}"
        nodes.append(
            GraphNodeResponse(
                id=fc,
                label=label,
                type="finding",
                weight=prevalence.get(fc, 0),
            )
        )

    edges = []
    for p in data["pairs"]:
        if p["lift"] >= min_lift and p["n_both"] > 0:
            edges.append(
                GraphEdgeResponse(
                    source=p["finding_a"],
                    target=p["finding_b"],
                    weight=p["lift"],
                    type="comorbidity",
                )
            )

    return NetworkGraphResponse(nodes=nodes, edges=edges)


# ── Layer 2: Signal Analysis ──────────────────────────────────────────────


@router.get(
    "/snapshots/{snapshot_id}/signals/{finding_code}",
    response_model=list[SignalImportanceResponse],
)
async def get_signal_importance(
    snapshot_id: uuid.UUID,
    finding_code: str,
    db: AsyncSession = Depends(get_tenant_session),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS)),
):
    model = await analytics_service.get_snapshot(db, snapshot_id)
    if not model or not model.signal_analysis_results:
        raise HTTPException(404, "Snapshot not found or no signal analysis data")

    data = model.signal_analysis_results
    importances = data.get("importance_by_finding", {}).get(finding_code)
    if importances is None:
        raise HTTPException(404, f"No signal data for finding {finding_code}")

    return [
        SignalImportanceResponse(finding_code=finding_code, **imp)
        for imp in importances
    ]


@router.get("/snapshots/{snapshot_id}/signals/bridges", response_model=list[BridgeSignalResponse])
async def get_bridge_signals(
    snapshot_id: uuid.UUID,
    min_findings: int = Query(2, description="Minimum connected findings"),
    db: AsyncSession = Depends(get_tenant_session),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS)),
):
    model = await analytics_service.get_snapshot(db, snapshot_id)
    if not model or not model.signal_analysis_results:
        raise HTTPException(404, "Snapshot not found or no signal analysis data")

    bridges = model.signal_analysis_results.get("bridge_signals", [])
    return [
        BridgeSignalResponse(**b)
        for b in bridges
        if b["finding_count"] >= min_findings
    ]


# ── Layer 3: Patient Profiling ────────────────────────────────────────────


@router.get("/snapshots/{snapshot_id}/clusters", response_model=ClusterSummaryResponse)
async def get_clusters(
    snapshot_id: uuid.UUID,
    db: AsyncSession = Depends(get_tenant_session),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS)),
):
    model = await analytics_service.get_snapshot(db, snapshot_id)
    if not model or not model.profiling_results:
        raise HTTPException(404, "Snapshot not found or no profiling data")

    data = model.profiling_results
    return ClusterSummaryResponse(
        optimal_k=data["optimal_k"],
        silhouette_score=data["silhouette_score"],
        clusters=[
            ClusterProfileResponse(
                cluster_id=c["cluster_id"],
                size=c["size"],
                top_signals=c["top_signals"],
                finding_distribution=c["finding_distribution"],
            )
            for c in data["clusters"]
        ],
    )


@router.get(
    "/snapshots/{snapshot_id}/clusters/{cluster_id}/patients",
    response_model=list[PatientProfileResponse],
)
async def get_cluster_patients(
    snapshot_id: uuid.UUID,
    cluster_id: int,
    db: AsyncSession = Depends(get_tenant_session),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS)),
):
    model = await analytics_service.get_snapshot(db, snapshot_id)
    if not model or not model.profiling_results or not model.patient_vectors:
        raise HTTPException(404, "Snapshot not found")

    assignments = model.profiling_results.get("assignments", [])
    cluster_patient_ids = {
        a["patient_id"] for a in assignments if a["cluster_id"] == cluster_id
    }

    vectors_by_patient = {v["patient_id"]: v for v in model.patient_vectors}

    results = []
    for a in assignments:
        if a["patient_id"] not in cluster_patient_ids:
            continue
        vec = vectors_by_patient.get(a["patient_id"], {})
        results.append(
            PatientProfileResponse(
                patient_id=a["patient_id"],
                cluster_id=a["cluster_id"],
                distance=a["distance"],
                is_anomaly=a["is_anomaly"],
                signals=vec.get("signals", {}),
                findings_positive=vec.get("findings_positive", []),
                coverage_depth=vec.get("coverage_depth", 0),
            )
        )

    return results


@router.get(
    "/snapshots/{snapshot_id}/patients/{patient_id}/profile",
    response_model=PatientProfileResponse,
)
async def get_patient_profile(
    snapshot_id: uuid.UUID,
    patient_id: uuid.UUID,
    db: AsyncSession = Depends(get_tenant_session),
    user: CurrentUser = Depends(require_permission(Permission.VIEW_SCREENING_RESULTS)),
):
    model = await analytics_service.get_snapshot(db, snapshot_id)
    if not model or not model.profiling_results or not model.patient_vectors:
        raise HTTPException(404, "Snapshot not found")

    pid_str = str(patient_id)
    assignments = model.profiling_results.get("assignments", [])
    assignment = next((a for a in assignments if a["patient_id"] == pid_str), None)
    vector = next((v for v in model.patient_vectors if v["patient_id"] == pid_str), None)

    if not assignment or not vector:
        raise HTTPException(404, f"Patient {patient_id} not found in snapshot")

    return PatientProfileResponse(
        patient_id=pid_str,
        cluster_id=assignment["cluster_id"],
        distance=assignment["distance"],
        is_anomaly=assignment["is_anomaly"],
        signals=vector.get("signals", {}),
        findings_positive=vector.get("findings_positive", []),
        coverage_depth=vector.get("coverage_depth", 0),
    )
