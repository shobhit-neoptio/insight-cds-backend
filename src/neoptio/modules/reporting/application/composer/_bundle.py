"""Source bundle — everything the composer needs, loaded once per compose call.

The composer is a pure function over this bundle; loading happens here so
nothing downstream issues additional DB queries (and so we can fingerprint
the exact source set we composed against).
"""

from __future__ import annotations

import uuid
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.modules.assessment.infrastructure.models import (
    ClinicalAlgorithmModel,
    ClinicalAssessmentModel,
    ClinicalFindingModel,
    ClinicalFindingRelationshipModel,
    ClinicalModelVersionModel,
    ClinicalModuleModel,
    ScreeningResponseModel,
    ScreeningResultModel,
    ScreeningSessionModel,
)
from neoptio.modules.clinical.infrastructure.models import (
    EpisodeModel,
    PatientModel,
    TaskModel,
)


class ComposerError(Exception):
    """Raised for known, recoverable failures inside the composer."""


class _SourceBundle:
    """A plain container for everything the composer needs — no behaviour."""

    root_session: ScreeningSessionModel
    sessions: list[ScreeningSessionModel]
    responses_by_session: dict[uuid.UUID, list[ScreeningResponseModel]]
    results_by_session: dict[uuid.UUID, ScreeningResultModel]
    patient: PatientModel
    episode: EpisodeModel | None
    task: TaskModel
    model_version_id: uuid.UUID
    ontology_version: str
    assessments: dict[str, ClinicalAssessmentModel]
    findings: dict[str, ClinicalFindingModel]
    algorithms_by_id: dict[str, ClinicalAlgorithmModel]
    relationships_by_source: dict[str, list[ClinicalFindingRelationshipModel]]


async def _load_bundle(
    session: AsyncSession, root_session_id: uuid.UUID
) -> _SourceBundle:
    root = await session.get(ScreeningSessionModel, root_session_id)
    if root is None:
        raise ComposerError(f"Root session {root_session_id} not found")

    # Walk descendants (BFS). One report per root-assignment contains all
    # child sessions that were queued by algorithms.
    ids = [root.id]
    frontier = [root.id]
    while frontier:
        rows = await session.execute(
            select(ScreeningSessionModel).where(
                ScreeningSessionModel.parent_session_id.in_(frontier)
            )
        )
        children = rows.scalars().all()
        new_ids = [c.id for c in children]
        ids.extend(new_ids)
        frontier = new_ids

    rows = await session.execute(
        select(ScreeningSessionModel)
        .where(ScreeningSessionModel.id.in_(ids))
        .order_by(ScreeningSessionModel.created_at)
    )
    sessions = list(rows.scalars().all())

    resp_rows = await session.execute(
        select(ScreeningResponseModel)
        .where(ScreeningResponseModel.session_id.in_(ids))
        .order_by(ScreeningResponseModel.session_id, ScreeningResponseModel.sequence)
    )
    responses_by_session: dict[uuid.UUID, list[ScreeningResponseModel]] = defaultdict(list)
    for r in resp_rows.scalars().all():
        responses_by_session[r.session_id].append(r)

    res_rows = await session.execute(
        select(ScreeningResultModel).where(ScreeningResultModel.session_id.in_(ids))
    )
    results_by_session = {r.session_id: r for r in res_rows.scalars().all()}

    task = await session.get(TaskModel, root.task_id)
    if task is None:
        raise ComposerError(f"Task {root.task_id} not found")
    episode = await session.get(EpisodeModel, task.episode_id) if task.episode_id else None

    patient: PatientModel | None = None
    if episode is not None:
        from neoptio.modules.clinical.infrastructure.models import CarePlanModel

        cp = await session.get(CarePlanModel, episode.care_plan_id)
        if cp is not None:
            patient = await session.get(PatientModel, cp.patient_id)
    if patient is None:
        raise ComposerError("Could not resolve patient for report")

    mv = await session.get(ClinicalModelVersionModel, root.model_version_id)
    if mv is None:
        raise ComposerError(f"Clinical model version {root.model_version_id} not found")

    assess_rows = await session.execute(
        select(ClinicalAssessmentModel)
        .join(ClinicalModuleModel)
        .where(ClinicalModuleModel.model_version_id == mv.id)
    )
    assessments = {a.assessment_code: a for a in assess_rows.scalars().all()}

    find_rows = await session.execute(
        select(ClinicalFindingModel).where(
            ClinicalFindingModel.model_version_id == mv.id
        )
    )
    findings = {f.finding_code: f for f in find_rows.scalars().all()}

    algo_rows = await session.execute(
        select(ClinicalAlgorithmModel).where(
            ClinicalAlgorithmModel.model_version_id == mv.id
        )
    )
    algorithms_by_id = {a.algorithm_id: a for a in algo_rows.scalars().all()}

    rel_rows = await session.execute(
        select(ClinicalFindingRelationshipModel).where(
            ClinicalFindingRelationshipModel.model_version_id == mv.id
        )
    )
    relationships_by_source: dict[str, list[ClinicalFindingRelationshipModel]] = defaultdict(list)
    for rel in rel_rows.scalars().all():
        relationships_by_source[rel.source_finding_code].append(rel)
    for rel_list in relationships_by_source.values():
        rel_list.sort(key=lambda r: (r.sequence, r.target_finding_code))

    bundle = _SourceBundle()
    bundle.root_session = root
    bundle.sessions = sessions
    bundle.responses_by_session = responses_by_session
    bundle.results_by_session = results_by_session
    bundle.patient = patient
    bundle.episode = episode
    bundle.task = task
    bundle.model_version_id = mv.id
    bundle.ontology_version = f"{mv.model_id}@{mv.version}"
    bundle.assessments = assessments
    bundle.findings = findings
    bundle.algorithms_by_id = algorithms_by_id
    bundle.relationships_by_source = dict(relationships_by_source)
    return bundle


__all__ = ["ComposerError", "_SourceBundle", "_load_bundle"]
