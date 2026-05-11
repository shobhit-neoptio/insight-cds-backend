"""Appendix block — full per-session interview transcripts."""

from __future__ import annotations

from ...domain.snapshot import (
    AppendixInterviewLogBlock,
    InterviewGroup,
    InterviewRow,
)
from ._bundle import _SourceBundle


def _build_appendix_block(b: _SourceBundle) -> AppendixInterviewLogBlock:
    groups: list[InterviewGroup] = []
    for s in b.sessions:
        asmt = b.assessments.get(s.assessment_code)
        prompts: dict[str, str] = {}
        if asmt and isinstance(asmt.question_graph, dict):
            for n in asmt.question_graph.get("nodes", []):
                prompts[n["node_id"]] = n.get("node_text", "")
        elif asmt and isinstance(asmt.question_graph, list):
            for n in asmt.question_graph:
                if isinstance(n, dict) and "node_id" in n:
                    prompts[n["node_id"]] = n.get("node_text", "")

        rows: list[InterviewRow] = []
        for r in b.responses_by_session.get(s.id, []):
            rows.append(
                InterviewRow(
                    node_id=r.node_id,
                    question=prompts.get(r.node_id) or None,
                    answer=r.response_value,
                    score=int(r.score or 0),
                    narrative=r.response_value if r.data_type == "narrative" else None,
                    sequence=r.sequence,
                )
            )
        groups.append(
            InterviewGroup(
                assessment_code=s.assessment_code,
                assessment_name=asmt.name if asmt else None,
                session_id=str(s.id),
                rows=rows,
            )
        )
    return AppendixInterviewLogBlock(groups=groups)


__all__ = ["_build_appendix_block"]
