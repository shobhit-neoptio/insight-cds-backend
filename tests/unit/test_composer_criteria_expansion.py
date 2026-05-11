"""Criteria extraction from the v1.1.0 ``expr`` AST.

The composer turns each algorithm AST into a list of ``CriterionEvidence``
rows for the snapshot. v1.1.0 supports the unified expr leaf operations
``score``, ``sum_group``, ``count_group``, ``count_of`` plus arbitrary
combinator nesting (``AND/OR/NOT``).
"""

from __future__ import annotations

from types import SimpleNamespace

from neoptio.modules.reporting.application import composer


def _resp(
    *,
    node_id: str,
    fact_id: str,
    fact_group: str | None = None,
    response_value: str = "",
    score: int = 0,
    sequence: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        node_id=node_id,
        fact_id=fact_id,
        fact_group=fact_group,
        response_value=response_value,
        score=score,
        sequence=sequence,
        data_type="enumeration",
    )


def test_count_group_expands_to_symptom_rows():
    ast = {
        "op": "AND",
        "conditions": [
            {"type": "expr", "op": "count_group", "group_id": "ND_A1",
             "cmp": "gte", "value": 2},
            {"type": "expr", "op": "count_group", "group_id": "ND_B",
             "cmp": "gte", "value": 1},
        ],
    }
    session = [
        _resp(node_id="q1", fact_id="f1", fact_group="ND_A1", score=1, sequence=1),
        _resp(node_id="q2", fact_id="f2", fact_group="ND_A1", score=0, sequence=2),
        _resp(node_id="q3", fact_id="f3", fact_group="ND_A1", score=1, sequence=3),
        _resp(node_id="q4", fact_id="f4", fact_group="ND_B", score=1, sequence=4),
    ]
    node_texts = {"q1": "Q1", "q2": "Q2", "q3": "Q3", "q4": "Q4"}
    out = composer._extract_criteria_from_algorithm(
        ast,
        session_responses=session,
        answers_by_fact={},
        node_to_fact={},
        node_texts=node_texts,
        narrative_by_node={},
    )
    assert len(out) == 2
    a = next(c for c in out if "ND_A1" in (c.description or ""))
    assert a.rule_type == "symptom_count"
    assert a.threshold == 2
    assert a.symptom_count == 2
    assert a.met is True
    assert len(a.components) == 3
    b = next(c for c in out if "ND_B" in (c.description or ""))
    assert b.met is True


def test_score_leaf_renders_one_component():
    ast = {
        "type": "expr", "op": "score", "fact_id": "f_mood",
        "cmp": "gte", "value": 2,
    }
    answers = {"f_mood": ("Several days", 2)}
    out = composer._extract_criteria_from_algorithm(
        ast,
        session_responses=[],
        answers_by_fact=answers,
        node_to_fact={"q_mood": "f_mood"},
        node_texts={"q_mood": "How often felt down?"},
        narrative_by_node={},
    )
    assert len(out) == 1
    c = out[0]
    assert c.met is True
    assert len(c.components) == 1
    assert c.components[0].score == 2


def test_count_of_expands_each_predicate_into_components():
    """k-of-N over heterogeneous predicates."""
    ast = {
        "type": "expr", "op": "count_of",
        "predicates": [
            {"type": "expr", "op": "score", "fact_id": "a", "cmp": "gte", "value": 1},
            {"type": "expr", "op": "score", "fact_id": "b", "cmp": "gte", "value": 1},
            {"type": "expr", "op": "score", "fact_id": "c", "cmp": "lte", "value": 5},
        ],
        "cmp": "gte", "value": 2,
    }
    answers = {"a": ("Yes", 1), "b": ("No", 0), "c": ("Mild", 4)}
    out = composer._extract_criteria_from_algorithm(
        ast,
        session_responses=[],
        answers_by_fact=answers,
        node_to_fact={},
        node_texts={},
        narrative_by_node={},
    )
    assert len(out) == 1
    c = out[0]
    assert c.symptom_count == 2  # a true, c true (<=5)
    assert c.met is True
    assert c.threshold == 2


def test_sum_group_uses_member_score_total():
    ast = {
        "type": "expr", "op": "sum_group", "group_id": "PHQ9",
        "cmp": "gte", "value": 10,
    }
    session = [
        _resp(node_id="q1", fact_id="q1", fact_group="PHQ9", score=2, sequence=1),
        _resp(node_id="q2", fact_id="q2", fact_group="PHQ9", score=3, sequence=2),
        _resp(node_id="q3", fact_id="q3", fact_group="PHQ9", score=2, sequence=3),
        _resp(node_id="q4", fact_id="q4", fact_group="PHQ9", score=3, sequence=4),
    ]
    out = composer._extract_criteria_from_algorithm(
        ast,
        session_responses=session,
        answers_by_fact={},
        node_to_fact={},
        node_texts={},
        narrative_by_node={},
    )
    assert len(out) == 1
    c = out[0]
    assert c.symptom_count == 10
    assert c.met is True
