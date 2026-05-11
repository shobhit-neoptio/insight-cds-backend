"""Deterministic CDS signal derivation runtime — clinical-model v1.1.0.

Signals (`SIG_*`) are a parallel semantic layer to findings: stable,
clinician-readable flags fired when specific patient answers to specific
questions match the per-answer signal list inside the unified ``responses``
JSONB on each question_graph node.

DB layout
---------
The Q -> SIG map lives directly inside ``clinical_assessments.question_graph``
on each node as ``responses[answer_value].signals``. The legacy
``signal_codes`` column / ``clinical_question_signals`` table is gone.

Contract:
  * Pure: same ``(model_version_id, responses)`` always produces the same output.
  * No DB writes; only reads from ``clinical_signals`` and
    ``clinical_assessments.question_graph`` (both shared, version-scoped).
  * Returns a sorted list of present-only signals.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..infrastructure.models import (
    ClinicalAlgorithmModel,
    ClinicalAssessmentModel,
    ClinicalModuleModel,
    ClinicalSignalModel,
    ScreeningResponseModel,
)


@dataclass(frozen=True)
class DerivedSignal:
    """One signal that fired during this transcript."""

    code: str
    label: str
    domain: str
    description: str | None
    display_order: int | None
    source_questions: tuple[str, ...]


@dataclass
class _SignalIndex:
    """Per-version cache of the signal dictionary + Q->SIG-by-answer map."""

    model_version_id: uuid.UUID
    signals_by_code: dict[str, ClinicalSignalModel] = field(default_factory=dict)
    expected_by_question: dict[str, dict[str, list[str]]] = field(
        default_factory=lambda: defaultdict(dict)
    )
    questions_by_signal: dict[str, list[str]] = field(
        default_factory=lambda: defaultdict(list)
    )
    enum_options_by_type: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    enum_type_by_question: dict[str, str] = field(default_factory=dict)


async def load_signal_index(
    session: AsyncSession, model_version_id: uuid.UUID
) -> _SignalIndex:
    """Load signals + per-answer signal maps for a single model version.

    The Q->SIG map is reconstructed by walking
    ``clinical_assessments.question_graph[].responses[answer].signals``.
    """
    idx = _SignalIndex(model_version_id=model_version_id)

    sig_rows = await session.execute(
        select(ClinicalSignalModel).where(
            ClinicalSignalModel.model_version_id == model_version_id
        )
    )
    for sig in sig_rows.scalars().all():
        idx.signals_by_code[sig.signal_code] = sig

    asmt_rows = await session.execute(
        select(ClinicalAssessmentModel)
        .join(ClinicalModuleModel)
        .where(ClinicalModuleModel.model_version_id == model_version_id)
    )
    questions_by_signal: dict[str, set[str]] = defaultdict(set)
    for asmt in asmt_rows.scalars().all():
        for node in _iter_graph_nodes(asmt.question_graph):
            nid = node.get("node_id") or node.get("id")
            if not isinstance(nid, str) or not nid:
                continue
            responses = node.get("responses")
            if not isinstance(responses, dict) or not responses:
                continue
            cleaned: dict[str, list[str]] = {}
            for answer_value, body in responses.items():
                if not isinstance(answer_value, str) or not isinstance(body, dict):
                    continue
                codes_raw = body.get("signals") or []
                if not isinstance(codes_raw, list):
                    continue
                codes = [c for c in codes_raw if isinstance(c, str) and c]
                if not codes:
                    continue
                cleaned[answer_value] = codes
                for c in codes:
                    questions_by_signal[c].add(nid)
            if cleaned:
                idx.expected_by_question[nid] = cleaned
            et = node.get("enumeration_type")
            if isinstance(et, str) and et:
                idx.enum_type_by_question[nid] = et

    for code, qids in questions_by_signal.items():
        idx.questions_by_signal[code] = sorted(qids)

    return idx


def _iter_graph_nodes(graph: Any) -> Iterable[dict[str, Any]]:
    if isinstance(graph, dict):
        nodes = graph.get("nodes")
        if isinstance(nodes, list):
            for n in nodes:
                if isinstance(n, dict):
                    yield n
        return
    if isinstance(graph, list):
        for n in graph:
            if isinstance(n, dict):
                yield n


async def derive_signals(
    session: AsyncSession,
    model_version_id: uuid.UUID,
    responses: Iterable[ScreeningResponseModel],
    *,
    index: _SignalIndex | None = None,
) -> list[DerivedSignal]:
    """Return present-only signals fired by the supplied responses."""
    if index is None:
        index = await load_signal_index(session, model_version_id)

    if not index.expected_by_question:
        return []

    fired: dict[str, set[str]] = defaultdict(set)
    for r in responses:
        nid = r.node_id
        if nid is None:
            continue
        per_answer = index.expected_by_question.get(nid)
        if not per_answer:
            continue
        codes = _lookup_codes_for_response(per_answer, r)
        if not codes:
            continue
        for code in codes:
            fired[code].add(nid)

    out: list[DerivedSignal] = []
    for code in fired:
        sig = index.signals_by_code.get(code)
        if sig is None:
            continue
        out.append(
            DerivedSignal(
                code=code,
                label=sig.label,
                domain=sig.domain,
                description=sig.description,
                display_order=sig.display_order,
                source_questions=tuple(sorted(fired[code])),
            )
        )

    out.sort(
        key=lambda s: (
            s.display_order if s.display_order is not None else 1_000_000,
            s.domain,
            s.code,
        )
    )
    return out


def _lookup_codes_for_response(
    per_answer: dict[str, list[str]], r: ScreeningResponseModel
) -> list[str]:
    """Resolve a response's signal codes via direct, then case-insensitive lookup.

    The screener stores ``response_value`` (the canonical enum value the
    patient picked); v1.0.5 also tracked ``derived_value`` but that field
    is gone in v1.1.0. We try the value verbatim first and a
    case-insensitive fallback second.
    """
    value = getattr(r, "response_value", None)
    if not isinstance(value, str) or not value:
        return []
    codes = per_answer.get(value)
    if codes:
        return codes
    v_lower = value.strip().lower()
    for key, codes in per_answer.items():
        if key.strip().lower() == v_lower:
            return codes
    return []


# ── Signal <-> Finding (derived on demand, never stored) ───────────────────


@dataclass
class _AlgorithmIdIndex:
    model_version_id: uuid.UUID
    references_by_finding: dict[str, set[str]] = field(default_factory=dict)


async def _load_algorithm_index(
    session: AsyncSession, model_version_id: uuid.UUID
) -> _AlgorithmIdIndex:
    idx = _AlgorithmIdIndex(model_version_id=model_version_id)

    fact_to_node: dict[str, str] = {}
    asmt_rows = await session.execute(
        select(ClinicalAssessmentModel)
        .join(ClinicalModuleModel)
        .where(ClinicalModuleModel.model_version_id == model_version_id)
    )
    for asmt in asmt_rows.scalars().all():
        for n in _iter_graph_nodes(asmt.question_graph):
            nid = n.get("node_id") or n.get("id")
            fid = n.get("fact_id")
            if isinstance(nid, str) and isinstance(fid, str):
                fact_to_node[fid] = nid

    algo_rows = await session.execute(
        select(ClinicalAlgorithmModel).where(
            ClinicalAlgorithmModel.model_version_id == model_version_id,
            ClinicalAlgorithmModel.event == "FINDING",
        )
    )
    for algo in algo_rows.scalars().all():
        finding_code = algo.finding_code
        if not finding_code:
            continue
        refs = _collect_algorithm_node_ids(algo.algorithm)
        resolved: set[str] = set()
        for r in refs:
            resolved.add(fact_to_node.get(r, r))
        existing = idx.references_by_finding.get(finding_code)
        if existing is None:
            idx.references_by_finding[finding_code] = resolved
        else:
            existing.update(resolved)

    return idx


def _collect_algorithm_node_ids(algo: Any) -> set[str]:
    """Best-effort walker for the v1.1.0 ``expr`` AST.

    Returns a flat set of fact_ids and group_ids referenced by the algorithm.
    Used only by the signal/finding cross-derivation; full reference
    extraction lives in ``dsl_converter.extract_references`` for hot paths.
    """
    out: set[str] = set()
    if algo is None:
        return out
    if isinstance(algo, str):
        # Backwards-compat for any DSL strings encountered in the wild.
        for m in re.finditer(r"score\s*\(\s*'([^']+)'\s*\)", algo):
            out.add(m.group(1).strip())
        for m in re.finditer(r"sum_group\s*\(\s*'([^']+)'\s*\)", algo):
            out.add(m.group(1).strip())
        for m in re.finditer(r"count_group\s*\(\s*'([^']+)'\s*\)", algo):
            out.add(m.group(1).strip())
        return out
    _walk_for_ids(algo, out)
    return out


def _walk_for_ids(node: Any, acc: set[str]) -> None:
    if isinstance(node, dict):
        if node.get("type") == "expr":
            op = node.get("op")
            if op == "score":
                fid = node.get("fact_id")
                if isinstance(fid, str):
                    acc.add(fid)
            elif op == "sum":
                for f in node.get("facts") or []:
                    if isinstance(f, str):
                        acc.add(f)
            elif op == "wsum":
                for f in (node.get("weights") or {}).keys():
                    if isinstance(f, str):
                        acc.add(f)
            elif op in ("sum_group", "count_group"):
                gid = node.get("group_id")
                if isinstance(gid, str):
                    acc.add(gid)
            elif op in ("count", "count_of"):
                for p in node.get("predicates") or []:
                    _walk_for_ids(p, acc)
        if "conditions" in node:
            for c in node.get("conditions") or []:
                _walk_for_ids(c, acc)
    elif isinstance(node, list):
        for item in node:
            _walk_for_ids(item, acc)


async def signals_for_finding(
    session: AsyncSession, model_version_id: uuid.UUID, finding_code: str
) -> list[str]:
    """Signals fired from any question referenced by ``finding_code``'s algorithm."""
    sig_index = await load_signal_index(session, model_version_id)
    algo_index = await _load_algorithm_index(session, model_version_id)
    refs = algo_index.references_by_finding.get(finding_code, set())
    if not refs:
        return []
    out: set[str] = set()
    for nid in refs:
        per_answer = sig_index.expected_by_question.get(nid)
        if not per_answer:
            continue
        for codes in per_answer.values():
            out.update(codes)
    return sorted(out)


async def findings_for_signal(
    session: AsyncSession, model_version_id: uuid.UUID, signal_code: str
) -> list[str]:
    """Findings whose algorithm cites a question that fires ``signal_code``."""
    sig_index = await load_signal_index(session, model_version_id)
    qids = set(sig_index.questions_by_signal.get(signal_code) or [])
    if not qids:
        return []
    algo_index = await _load_algorithm_index(session, model_version_id)
    out: set[str] = set()
    for finding_code, refs in algo_index.references_by_finding.items():
        if refs & qids:
            out.add(finding_code)
    return sorted(out)
