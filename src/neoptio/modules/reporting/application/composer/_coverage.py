"""Coverage block — one row per session in the run."""

from __future__ import annotations

from ...domain.snapshot import CoverageBlock, CoverageItem
from ._bundle import _SourceBundle


def _build_coverage_block(b: _SourceBundle) -> CoverageBlock:
    items: list[CoverageItem] = []
    for s in b.sessions:
        responses = b.responses_by_session.get(s.id, [])
        result = b.results_by_session.get(s.id)
        produced = list(result.findings_positive or []) if result else []
        asmt = b.assessments.get(s.assessment_code)
        if asmt and isinstance(asmt.question_graph, dict):
            asked = len(asmt.question_graph.get("nodes", []))
        elif asmt and isinstance(asmt.question_graph, list):
            asked = len(asmt.question_graph)
        else:
            asked = s.total_count or 0
        items.append(
            CoverageItem(
                assessment_code=s.assessment_code,
                assessment_name=asmt.name if asmt else None,
                level=asmt.level if asmt else "L0",
                asked=asked,
                answered=len(responses),
                produced_findings=produced,
                session_id=str(s.id),
                parent_session_id=str(s.parent_session_id) if s.parent_session_id else None,
                status=s.status,
                # exit_reason is left at its schema default; the screening
                # engine does not yet record an early-exit reason on the
                # session row.
            )
        )
    return CoverageBlock(items=items)


__all__ = ["_build_coverage_block"]
