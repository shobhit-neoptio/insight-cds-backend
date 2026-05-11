"""Data pipeline: Snapshot Selector + Signal Vector Builder.

Queries tenant screening data and transforms it into clean signal vectors.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from neoptio.modules.assessment.application.signal_derivation import (
    _SignalIndex,
    derive_signals,
    load_signal_index,
)
from neoptio.modules.assessment.infrastructure.models import (
    ScreeningResponseModel,
    ScreeningResultModel,
    ScreeningSessionModel,
)
from neoptio.modules.clinical.infrastructure.models import (
    CarePlanModel,
    EpisodeModel,
    TaskModel,
)
from neoptio.modules.observatory.application.ontology_service import OntologyIndex
from neoptio.modules.observatory.domain.entities import (
    PatientSignalVector,
    PatientSnapshot,
)
from neoptio.modules.observatory.domain.enums import SignalState


async def select_snapshots(
    session: AsyncSession,
    ontology: OntologyIndex,
    *,
    model_version_id: uuid.UUID | None = None,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
) -> list[PatientSnapshot]:
    """Select the deepest completed session chain per patient within the time window."""

    stmt = (
        select(
            ScreeningSessionModel.id,
            ScreeningSessionModel.task_id,
            ScreeningSessionModel.model_version_id,
            ScreeningSessionModel.assessment_code,
            ScreeningSessionModel.parent_session_id,
            ScreeningSessionModel.status,
            ScreeningSessionModel.completed_at,
            TaskModel.episode_id,
            EpisodeModel.care_plan_id,
            CarePlanModel.patient_id,
        )
        .join(TaskModel, ScreeningSessionModel.task_id == TaskModel.id)
        .join(EpisodeModel, TaskModel.episode_id == EpisodeModel.id)
        .join(CarePlanModel, EpisodeModel.care_plan_id == CarePlanModel.id)
        .where(ScreeningSessionModel.status == "completed")
        .where(ScreeningSessionModel.deleted_at.is_(None))
    )

    if model_version_id:
        stmt = stmt.where(ScreeningSessionModel.model_version_id == model_version_id)
    if window_start:
        stmt = stmt.where(ScreeningSessionModel.completed_at >= window_start)
    if window_end:
        stmt = stmt.where(ScreeningSessionModel.completed_at <= window_end)

    rows = (await session.execute(stmt)).all()

    sessions_by_id: dict[uuid.UUID, dict] = {}
    for row in rows:
        sessions_by_id[row[0]] = {
            "id": row[0],
            "task_id": row[1],
            "model_version_id": row[2],
            "assessment_code": row[3],
            "parent_session_id": row[4],
            "status": row[5],
            "completed_at": row[6],
            "patient_id": row[9],
        }

    chains = _build_chains(sessions_by_id)
    best_per_patient = _select_deepest_per_patient(chains)
    return best_per_patient


def _build_chains(
    sessions_by_id: dict[uuid.UUID, dict],
) -> list[list[dict]]:
    """Group sessions into chains using parent_session_id links."""

    child_map: dict[uuid.UUID | None, list[uuid.UUID]] = defaultdict(list)
    for sid, s in sessions_by_id.items():
        child_map[s["parent_session_id"]].append(sid)

    roots = [sid for sid, s in sessions_by_id.items() if s["parent_session_id"] is None]

    chains: list[list[dict]] = []
    for root_id in roots:
        chain: list[dict] = []
        _walk_chain(root_id, sessions_by_id, child_map, chain)
        if chain:
            chains.append(chain)

    orphans = set(sessions_by_id.keys()) - {s["id"] for chain in chains for s in chain}
    for sid in orphans:
        chains.append([sessions_by_id[sid]])

    return chains


def _walk_chain(
    sid: uuid.UUID,
    sessions_by_id: dict[uuid.UUID, dict],
    child_map: dict[uuid.UUID | None, list[uuid.UUID]],
    chain: list[dict],
) -> None:
    if sid not in sessions_by_id:
        return
    chain.append(sessions_by_id[sid])
    for child_id in child_map.get(sid, []):
        _walk_chain(child_id, sessions_by_id, child_map, chain)


def _select_deepest_per_patient(chains: list[list[dict]]) -> list[PatientSnapshot]:
    """For each patient, pick the chain with the most assessment depth."""

    patient_chains: dict[uuid.UUID, list[list[dict]]] = defaultdict(list)
    for chain in chains:
        patient_id = chain[0]["patient_id"]
        patient_chains[patient_id].append(chain)

    snapshots: list[PatientSnapshot] = []
    for patient_id, pchains in patient_chains.items():
        best_chain = max(
            pchains,
            key=lambda c: (
                _chain_depth(c),
                max((s["completed_at"] or datetime.min for s in c), default=datetime.min),
            ),
        )
        snapshots.append(
            PatientSnapshot(
                patient_id=patient_id,
                session_ids=[s["id"] for s in best_chain],
                assessment_codes=[s["assessment_code"] for s in best_chain],
                completed_at=max(
                    (s["completed_at"] for s in best_chain if s["completed_at"]),
                    default=None,
                ),
                depth=_chain_depth(best_chain),
            )
        )

    return snapshots


def _chain_depth(chain: list[dict]) -> int:
    """Count distinct assessment levels (L0, L1, L2, L3) in a chain."""
    levels: set[str] = set()
    for s in chain:
        code = s["assessment_code"]
        if code.startswith("L3"):
            levels.add("L3")
        elif code.startswith("L2"):
            levels.add("L2")
        elif code.startswith("L1"):
            levels.add("L1")
        else:
            levels.add("L0")
    return len(levels)


async def build_signal_vectors(
    session: AsyncSession,
    ontology: OntologyIndex,
    snapshots: list[PatientSnapshot],
) -> list[PatientSignalVector]:
    """Build PRESENT/ABSENT/NOT_ASSESSED signal vectors per patient snapshot.

    Routes through `signal_derivation.derive_signals` for the PRESENT set
    so this stays bug-compatible with the reporting composer (which uses
    the same function). The previous independent matcher diverged from
    `derive_signals` because it ignored `derived_value`; that's gone.

    State semantics:
      * PRESENT     — at least one response on a question that fired this
                      signal under the per-answer signal_codes map.
      * ABSENT      — at least one response on a question that *can* fire
                      this signal, but the answer didn't match.
      * NOT_ASSESSED — no answered response exists for any question that
                      could fire this signal.
    """

    all_session_ids = [sid for snap in snapshots for sid in snap.session_ids]
    if not all_session_ids:
        return []

    resp_stmt = (
        select(ScreeningResponseModel)
        .where(ScreeningResponseModel.session_id.in_(all_session_ids))
    )
    responses = (await session.execute(resp_stmt)).scalars().all()

    result_stmt = (
        select(ScreeningResultModel)
        .where(ScreeningResultModel.session_id.in_(all_session_ids))
    )
    results = (await session.execute(result_stmt)).scalars().all()

    responses_by_session: dict[uuid.UUID, list[ScreeningResponseModel]] = defaultdict(list)
    for r in responses:
        responses_by_session[r.session_id].append(r)

    results_by_session: dict[uuid.UUID, ScreeningResultModel] = {}
    for r in results:
        results_by_session[r.session_id] = r

    sig_index: _SignalIndex | None = None
    if ontology.model_version_id is not None and ontology.expected_by_question:
        sig_index = await load_signal_index(session, ontology.model_version_id)

    vectors: list[PatientSignalVector] = []
    for snap in snapshots:
        signals: dict[str, SignalState] = {
            sc: SignalState.NOT_ASSESSED for sc in ontology.signal_codes
        }
        findings: set[str] = set()

        snap_responses: list[ScreeningResponseModel] = []
        for sid in snap.session_ids:
            snap_responses.extend(responses_by_session.get(sid, []))

        if sig_index is not None and snap_responses:
            present = await derive_signals(
                session,
                ontology.model_version_id,  # type: ignore[arg-type]
                snap_responses,
                index=sig_index,
            )
            present_codes = {ds.code for ds in present}
            for code in present_codes:
                if code in signals:
                    signals[code] = SignalState.PRESENT

            for resp in snap_responses:
                candidates = ontology.question_to_signals.get(resp.node_id)
                if not candidates:
                    continue
                for code in candidates:
                    if code not in signals:
                        continue
                    if signals[code] == SignalState.PRESENT:
                        continue
                    signals[code] = SignalState.ABSENT

        for sid in snap.session_ids:
            result = results_by_session.get(sid)
            if result and result.findings_positive:
                findings.update(result.findings_positive)

        vectors.append(
            PatientSignalVector(
                patient_id=snap.patient_id,
                signals=signals,
                findings_positive=findings,
                coverage_depth=snap.depth,
                assessment_codes=snap.assessment_codes,
            )
        )

    return vectors
