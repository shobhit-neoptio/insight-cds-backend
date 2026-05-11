"""DAG Walker — clinical-model v1.1.0 question-graph traversal.

Each question_graph node carries a single ``responses`` JSONB map that fully
encodes target routing, fired signals and per-answer score::

    responses = {
      "Yes": { "target": "L0_INTRO_Q002", "signals": [], "score": 1 },
      "No":  { "target": "L0_CONSENT_DECLINED", "signals": [], "score": 0 }
    }

Or, for non-enum nodes (statement / conversation / integer)::

    responses = { "*": { "target": "L0_INTRO_Q001" } }

Resolution rules:
  1. Empty / missing ``responses`` -> sequential fallback.
  2. ``responses[answer].target`` matches via canonical enum value first,
     raw answer second. Wildcard ``*`` is the unconditional path on
     non-enum nodes.
  3. Empty target string -> sequential fallback.
  4. ``"EXIT"`` (case-insensitive) -> end the run.
"""

from __future__ import annotations

import logging
from typing import Any


logger = logging.getLogger(__name__)


class DAGWalkerError(Exception):
    pass


def find_entry_node(question_graph: list[dict]) -> dict:
    if not question_graph:
        raise DAGWalkerError("Empty question graph")
    return question_graph[0]


def find_node(question_graph: list[dict], node_id: str) -> dict | None:
    for node in question_graph:
        if node.get("node_id") == node_id:
            return node
    return None


def count_answerable_nodes(question_graph: list[dict]) -> int:
    return sum(1 for n in question_graph if n.get("data_type") != "statement")


def resolve_next_node(
    current_node: dict,
    answer: str,
    question_graph: list[dict],
    enumerations: dict[str, list[dict]],
) -> str | None:
    """Determine the next node_id for the patient's answer."""
    responses = current_node.get("responses")

    if not responses or not isinstance(responses, dict):
        return _sequential_next(current_node, question_graph)

    canonical = _canonical_answer_value(
        answer, current_node.get("enumeration_type"), enumerations
    )

    body: dict[str, Any] | None = None
    if canonical is not None and canonical in responses:
        body = responses[canonical]
    elif isinstance(answer, str) and answer in responses:
        body = responses[answer]
    elif "*" in responses:
        body = responses["*"]

    if not isinstance(body, dict):
        logger.info(
            "dag_walker: node %r has no response body for answer %r "
            "(keys=%r); falling back to sequential ordering",
            current_node.get("node_id"),
            answer,
            sorted(responses.keys()),
        )
        return _sequential_next(current_node, question_graph)

    dest = str(body.get("target") or "").strip()
    if not dest:
        return _sequential_next(current_node, question_graph)
    if dest.upper() == "EXIT":
        return "EXIT"
    return dest


def signals_for_answer(
    current_node: dict,
    answer: str,
    enumerations: dict[str, list[dict]],
) -> list[str]:
    """Return the signal codes the patient's answer fires for this node."""
    responses = current_node.get("responses")
    if not isinstance(responses, dict):
        return []
    canonical = _canonical_answer_value(
        answer, current_node.get("enumeration_type"), enumerations
    )
    body = None
    if canonical is not None and canonical in responses:
        body = responses[canonical]
    elif isinstance(answer, str) and answer in responses:
        body = responses[answer]
    if not isinstance(body, dict):
        return []
    raw = body.get("signals") or []
    return [c for c in raw if isinstance(c, str) and c]


def score_for_answer(
    current_node: dict,
    answer: str,
    enumerations: dict[str, list[dict]],
) -> int:
    """Return the integer score the patient's answer records for this node."""
    responses = current_node.get("responses")
    if not isinstance(responses, dict):
        return 0
    canonical = _canonical_answer_value(
        answer, current_node.get("enumeration_type"), enumerations
    )
    body: Any = None
    if canonical is not None and canonical in responses:
        body = responses[canonical]
    elif isinstance(answer, str) and answer in responses:
        body = responses[answer]
    elif "*" in responses:
        body = responses["*"]
    if not isinstance(body, dict):
        return 0
    try:
        return int(body.get("score") or 0)
    except (TypeError, ValueError):
        return 0


def _canonical_answer_value(
    answer: Any,
    enum_type: str | None,
    enumerations: dict[str, list[dict]],
) -> str | None:
    """Map an arbitrary answer to its canonical enum value via the enum table."""
    if answer is None:
        return None
    answer_s = str(answer).strip()
    if not answer_s:
        return None

    if not enum_type or enum_type not in enumerations:
        return answer_s

    options = enumerations[enum_type]
    for opt in options:
        v = str(opt.get("value", "")).strip()
        if v and v == answer_s:
            return v

    answer_lower = answer_s.lower()
    for opt in options:
        v = str(opt.get("value", "")).strip()
        d = str(opt.get("derived_value", "") or "").strip()
        if v and (v.lower() == answer_lower or (d and d.lower() == answer_lower)):
            return v

    return answer_s


def _sequential_next(current_node: dict, question_graph: list[dict]) -> str | None:
    current_id = current_node.get("node_id")
    for i, node in enumerate(question_graph):
        if node.get("node_id") == current_id and i + 1 < len(question_graph):
            return question_graph[i + 1]["node_id"]
    return "EXIT"


def build_question_response(
    node: dict,
    enumerations: dict[str, list[dict]],
    sequence: int,
    total: int,
) -> dict[str, Any]:
    """Build a question payload from a DAG node for the patient portal."""
    data_type = node.get("data_type", "enumeration")
    options: list[dict[str, str]] = []

    if data_type == "statement":
        options = [{"value": "continue", "label": "Continue"}]
    elif data_type == "conversation":
        options = []
    elif data_type == "integer":
        options = []
    elif data_type == "enumeration":
        enum_type = node.get("enumeration_type")
        if enum_type and enum_type in enumerations:
            for opt in enumerations[enum_type]:
                options.append({
                    "value": opt.get("value", ""),
                    "label": opt.get("value", ""),
                })
        else:
            options = [
                {"value": "Yes", "label": "Yes"},
                {"value": "No", "label": "No"},
            ]
    else:
        options = [
            {"value": "Yes", "label": "Yes"},
            {"value": "No", "label": "No"},
        ]

    return {
        "id": node["node_id"],
        "text": node.get("node_text", ""),
        "responseType": data_type,
        "options": options,
        "progress": {
            "current": sequence,
            "total": total,
        },
        "factId": node.get("fact_id"),
        "factGroup": node.get("fact_group"),
    }
