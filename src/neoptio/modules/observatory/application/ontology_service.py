"""DB-backed CDS signal ontology loader for the Observatory module.

Reads `clinical_signals` (per `model_version_id`) and reconstructs the
question -> signal map by walking `clinical_assessments.question_graph`
JSONB. Signal<->finding edges are derived on demand from
`clinical_algorithms.algorithm`. Backfill (inferring signals from findings
when the transcript is empty) is intentionally NOT implemented; coverage
gaps surface as authoring warnings.

Replaces the previous bundled JSON loader (signals.json,
question_signal_map.json, signal_finding_map.json) which is deprecated;
the legacy files have been moved to test fixtures.

Bug fix (v1.1): the question -> signal map is now `dict[str, list[str]]`
(see `OntologyIndex.question_to_signals`). The previous shape collapsed
multi-signal questions to whichever code happened to be loaded last.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.modules.assessment.application.signal_derivation import (
    _load_algorithm_index,
    load_signal_index,
)
from neoptio.modules.assessment.infrastructure.models import (
    ClinicalModelVersionModel,
    ClinicalSignalModel,
)
from neoptio.modules.observatory.domain.entities import (
    SignalDefinition,
    SignalFindingEdge,
)


_DOMAIN_MAP_PATH = Path(__file__).resolve().parent.parent / "ontology" / "domain_map.json"


@dataclass
class OntologyIndex:
    """In-memory lookup tables for a single model version.

    `question_to_signals` is a list of every signal a question may fire
    across all of its answer values. `expected_by_question` mirrors
    `_SignalIndex.expected_by_question` and is the source of truth for
    pipeline_service's per-answer matching logic.
    """

    model_version_id: uuid.UUID | None = None
    signals: dict[str, SignalDefinition] = field(default_factory=dict)
    signal_codes: list[str] = field(default_factory=list)
    question_to_signals: dict[str, list[str]] = field(default_factory=dict)
    expected_by_question: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    signal_to_findings: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    finding_to_signals: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    signal_finding_edges: list[SignalFindingEdge] = field(default_factory=list)
    domain_map: dict[str, str | None] = field(default_factory=dict)

    @property
    def all_finding_codes(self) -> list[str]:
        return sorted(self.finding_to_signals.keys())


async def load_ontology(
    session: AsyncSession, model_version_id: uuid.UUID | None
) -> OntologyIndex:
    """Build a fresh OntologyIndex from the DB for `model_version_id`.

    If `model_version_id` is None, falls back to the most recently published
    clinical model. If none has been published, returns an empty index so
    callers don't crash mid-pipeline.
    """
    idx = OntologyIndex(model_version_id=model_version_id)
    idx.domain_map = _load_domain_map()

    mv_id = model_version_id or await _resolve_default_model_version(session)
    if mv_id is None:
        return idx
    idx.model_version_id = mv_id

    sig_rows = await session.execute(
        select(ClinicalSignalModel).where(
            ClinicalSignalModel.model_version_id == mv_id
        )
    )
    for row in sig_rows.scalars().all():
        idx.signals[row.signal_code] = SignalDefinition(
            code=row.signal_code,
            label=row.label,
            domain=row.domain,
            display_order=row.display_order or 0,
        )
    idx.signal_codes = sorted(
        idx.signals.keys(), key=lambda c: (idx.signals[c].display_order, c)
    )

    sig_index = await load_signal_index(session, mv_id)
    idx.expected_by_question = {
        nid: {av: list(codes) for av, codes in per_answer.items()}
        for nid, per_answer in sig_index.expected_by_question.items()
    }
    for nid, per_answer in sig_index.expected_by_question.items():
        codes: set[str] = set()
        for code_list in per_answer.values():
            codes.update(code_list)
        if codes:
            idx.question_to_signals[nid] = sorted(codes)

    await _populate_signal_finding_edges(session, mv_id, idx)
    return idx


async def _resolve_default_model_version(
    session: AsyncSession,
) -> uuid.UUID | None:
    stmt = (
        select(ClinicalModelVersionModel.id)
        .where(ClinicalModelVersionModel.status == "published")
        .order_by(ClinicalModelVersionModel.published_at.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    row = result.scalar_one_or_none()
    if row is not None:
        return row
    fallback = await session.execute(
        select(ClinicalModelVersionModel.id)
        .order_by(ClinicalModelVersionModel.created_at.desc())
        .limit(1)
    )
    return fallback.scalar_one_or_none()


async def _populate_signal_finding_edges(
    session: AsyncSession,
    model_version_id: uuid.UUID,
    idx: OntologyIndex,
) -> None:
    """Derive signal->finding edges from clinical_algorithms JSONB.

    Edge exists when the algorithm of `finding_code` references a question
    that fires `signal_code` (for any answer value). No persistence;
    computed once per request.
    """
    algo_index = await _load_algorithm_index(session, model_version_id)
    if not idx.question_to_signals or not algo_index.references_by_finding:
        return

    seen: set[tuple[str, str]] = set()
    for finding_code, refs in algo_index.references_by_finding.items():
        for nid in refs:
            sig_codes = idx.question_to_signals.get(nid) or []
            for sig_code in sig_codes:
                key = (sig_code, finding_code)
                if key in seen:
                    continue
                seen.add(key)
                idx.signal_finding_edges.append(
                    SignalFindingEdge(signal_code=sig_code, finding_code=finding_code)
                )
                idx.signal_to_findings[sig_code].append(finding_code)
                idx.finding_to_signals[finding_code].append(sig_code)

    for codes in idx.signal_to_findings.values():
        codes.sort()
    for codes in idx.finding_to_signals.values():
        codes.sort()


def _load_domain_map() -> dict[str, str | None]:
    """The domain map (signal-domain -> coverage-domain) is still authored
    as a small static JSON because it's UI-only and never changes per
    clinical-model version. Empty dict if missing — UI falls back to the
    domain string verbatim.
    """
    try:
        with open(_DOMAIN_MAP_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {str(k): (None if v is None else str(v)) for k, v in data.items()}
    except FileNotFoundError:
        pass
    except json.JSONDecodeError:
        pass
    return {}


def empty_ontology() -> OntologyIndex:
    return OntologyIndex()
