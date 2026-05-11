"""Engagement + research metrics + reasoning trace.

Engagement is summarised twice — once on the snapshot envelope (the
``engagement`` field) and once inside the research_metrics block — but a
single pass over the responses populates both so the work isn't doubled.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...domain.snapshot import (
    Engagement,
    ReasoningTraceBlock,
    ReasoningTraceEntry,
    ResearchMetricsBlock,
    ResearchMetricsData,
)
from ._bundle import _SourceBundle
from ._findings import _facts_referenced_by_algorithm


@dataclass(frozen=True)
class _ResponseSummary:
    """Single-pass aggregation over every response in the run."""

    questions_total: int
    questions_answered: int
    words_total: int
    narrative_prompts_total: int
    narrative_responses_with_text: int


def _summarise_responses(b: _SourceBundle) -> _ResponseSummary:
    questions_total = 0
    questions_answered = 0
    words_total = 0
    narrative_prompts = 0
    narrative_with_text = 0
    for s in b.sessions:
        asmt = b.assessments.get(s.assessment_code)
        if asmt and isinstance(asmt.question_graph, dict):
            questions_total += len(asmt.question_graph.get("nodes", []))
        for r in b.responses_by_session.get(s.id, []):
            questions_answered += 1
            if r.response_value:
                words_total += len(r.response_value.split())
            if r.data_type == "narrative":
                narrative_prompts += 1
                if (r.response_value or "").strip():
                    narrative_with_text += 1
    return _ResponseSummary(
        questions_total=questions_total,
        questions_answered=questions_answered,
        words_total=words_total,
        narrative_prompts_total=narrative_prompts,
        narrative_responses_with_text=narrative_with_text,
    )


def _build_engagement(b: _SourceBundle) -> Engagement:
    s = _summarise_responses(b)
    return Engagement(
        narrative_prompts_total=s.narrative_prompts_total,
        narrative_responses_with_text=s.narrative_responses_with_text,
    )


def _build_research_metrics(b: _SourceBundle) -> ResearchMetricsBlock:
    s = _summarise_responses(b)
    engagement = (
        s.narrative_responses_with_text / s.narrative_prompts_total
        if s.narrative_prompts_total
        else 0.0
    )
    return ResearchMetricsBlock(
        data=ResearchMetricsData(
            questions_total=s.questions_total,
            questions_answered=s.questions_answered,
            words_total=s.words_total,
            narrative_engagement=round(engagement, 4),
        )
    )


def _build_reasoning_trace(b: _SourceBundle) -> ReasoningTraceBlock:
    """Per-algorithm reasoning trace, deduplicated across the chain.

    In a multi-session chain the same algorithm is evaluated by every
    session whose ``complete_session`` runs (so that v1.1.0 cross-
    assessment criteria like ``DD_ALG_FINDING_MDD`` can read facts from
    upstream sessions). If we naively emit one entry per (session, eval)
    pair the trace shows every algorithm twice, three times, etc., and
    the duplicates are confusing to clinicians reviewing the audit log.

    Resolution rule, in order of preference:
      1. Keep the entry from the session whose own fact-set actually
         contains at least one of the algorithm's referenced facts
         (``ref_facts ∪ ref_groups`` overlap with that session's
         responses). That session is the algorithm's natural "home" and
         its evaluation is the one composed against complete data.
      2. If multiple sessions qualify, prefer ``result=True`` over
         ``result=False`` (a positive firing is the canonical event).
      3. Fall back to the first session in chain order.

    Algorithms with no fact references (constants) are emitted once,
    keyed by algorithm_id, again preferring positive results.
    """
    # Map algorithm_id -> (entry, score) where score encodes the
    # preference rule above. Higher score wins.
    best: dict[str, tuple[ReasoningTraceEntry, int]] = {}

    for chain_idx, s in enumerate(b.sessions):
        result = b.results_by_session.get(s.id)
        if result is None:
            continue

        session_facts: set[str] = set()
        session_groups: set[str] = set()
        for r in b.responses_by_session.get(s.id, []):
            if r.fact_id:
                session_facts.add(r.fact_id)
            if r.fact_group:
                session_groups.add(r.fact_group)

        for ev in result.evaluations or []:
            algo_id = str(ev.get("algorithm_id") or "")
            if not algo_id:
                continue
            algo = b.algorithms_by_id.get(algo_id)
            algo_ast = algo.algorithm if algo else ev.get("algorithm_ast")

            ref_facts, ref_groups = _facts_referenced_by_algorithm(algo_ast)
            owns_facts = bool(
                (ref_facts and not ref_facts.isdisjoint(session_facts))
                or (ref_groups and not ref_groups.isdisjoint(session_groups))
            )

            # 4 = owns + positive; 3 = owns + negative;
            # 2 = no-ref-or-disjoint + positive; 1 = no-ref-or-disjoint + negative.
            # Tie-break via descending chain order so the first qualifying
            # session at each tier wins.
            base = (4 if owns_facts else 2) if bool(ev.get("result")) else (3 if owns_facts else 1)
            score = base * 1_000_000 - chain_idx

            entry = ReasoningTraceEntry(
                algorithm_id=algo_id,
                event=str(ev.get("event") or ""),
                assessment_code=ev.get("assessment_code"),
                finding_code=ev.get("finding_code"),
                result=bool(ev.get("result")),
                ast=algo_ast if isinstance(algo_ast, dict) else {},
            )

            prev = best.get(algo_id)
            if prev is None or score > prev[1]:
                best[algo_id] = (entry, score)

    entries = [e for e, _ in best.values()]
    entries.sort(key=lambda e: (e.event, e.algorithm_id))
    return ReasoningTraceBlock(algorithms=entries)


__all__ = [
    "_build_engagement",
    "_build_research_metrics",
    "_build_reasoning_trace",
]
