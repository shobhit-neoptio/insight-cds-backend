"""Unit tests for the v1.1.0 evaluator primitives.

Covers ``score``, ``sum``, ``sum_group``, ``wsum``, ``count``,
``count_group``, ``count_of`` plus the ``between`` comparator and the
mixed-arithmetic-and-boolean k-of-N pattern.
"""

from __future__ import annotations

import pytest

from neoptio.modules.assessment.application.dsl_converter import (
    DSLParseError,
    convert_dsl_to_ast,
    extract_references,
)
from neoptio.modules.assessment.domain.evaluator import EvaluationError, evaluate


# ── basic score ────────────────────────────────────────────────────────────


def test_score_gte():
    ast = convert_dsl_to_ast("score('A') >= 2")
    assert evaluate(ast, {"A": 2}, {}) is True
    assert evaluate(ast, {"A": 1}, {}) is False


def test_score_eq_zero():
    ast = convert_dsl_to_ast("score('A') == 0")
    assert evaluate(ast, {"A": 0}, {}) is True
    assert evaluate(ast, {"A": 1}, {}) is False


def test_score_between():
    ast = convert_dsl_to_ast("score('A') between 5 and 9")
    assert evaluate(ast, {"A": 5}, {}) is True
    assert evaluate(ast, {"A": 9}, {}) is True
    assert evaluate(ast, {"A": 4}, {}) is False
    assert evaluate(ast, {"A": 10}, {}) is False


# ── sum / sum_group / wsum ────────────────────────────────────────────────


def test_sum_explicit_facts():
    ast = convert_dsl_to_ast("sum(score('A'), score('B'), score('C')) >= 10")
    assert evaluate(ast, {"A": 3, "B": 4, "C": 3}, {}) is True
    assert evaluate(ast, {"A": 3, "B": 4, "C": 2}, {}) is False


def test_sum_group_aggregates_membership():
    ast = convert_dsl_to_ast("sum_group('PHQ9') >= 10")
    scores = {"q1": 1, "q2": 2, "q3": 3, "q4": 2, "q5": 2, "other": 9}
    groups = {"PHQ9": {"q1", "q2", "q3", "q4", "q5"}}
    assert evaluate(ast, scores, groups) is True
    # without q5 the total drops to 8
    groups2 = {"PHQ9": {"q1", "q2", "q3", "q4"}}
    assert evaluate(ast, scores, groups2) is False


def test_wsum_weights_facts():
    ast = convert_dsl_to_ast("wsum({'A': 2, 'B': 3}) >= 10")
    assert evaluate(ast, {"A": 2, "B": 2}, {}) is True
    assert evaluate(ast, {"A": 2, "B": 1}, {}) is False


# ── count / count_group / count_of ────────────────────────────────────────


def test_count_group_counts_members_with_score_at_least_one():
    ast = convert_dsl_to_ast("count_group('SYM') >= 5")
    scores = {"a": 1, "b": 1, "c": 0, "d": 1, "e": 1, "f": 1}
    groups = {"SYM": {"a", "b", "c", "d", "e", "f"}}
    assert evaluate(ast, scores, groups) is True
    scores2 = {"a": 1, "b": 1, "c": 0, "d": 0, "e": 0, "f": 1}
    assert evaluate(ast, scores2, groups) is False


def test_count_of_mixed_predicates():
    """3-of-5 mixing booleans and arithmetic comparisons."""
    ast = convert_dsl_to_ast(
        "count_of("
        "score('a') >= 1, "
        "score('b') >= 1, "
        "score('c') <= 5, "
        "score('d') >= 2, "
        "score('e') == 0"
        ") >= 3"
    )
    scores = {"a": 1, "b": 0, "c": 4, "d": 0, "e": 0}
    # a true, b false, c true (<=5), d false, e true → 3 true
    assert evaluate(ast, scores, {}) is True
    scores2 = {"a": 0, "b": 0, "c": 10, "d": 0, "e": 0}
    # only e true
    assert evaluate(ast, scores2, {}) is False


# ── logical combinators ──────────────────────────────────────────────────


def test_and_or_not_combinator():
    ast = convert_dsl_to_ast(
        "(score('a') >= 1 OR score('b') >= 1) AND NOT score('c') >= 1"
    )
    assert evaluate(ast, {"a": 1, "b": 0, "c": 0}, {}) is True
    assert evaluate(ast, {"a": 0, "b": 0, "c": 0}, {}) is False
    assert evaluate(ast, {"a": 1, "b": 0, "c": 1}, {}) is False


# ── legacy alias auto-translation ────────────────────────────────────────


def test_legacy_fact_truthy_translates_to_score_gte_one():
    ast = convert_dsl_to_ast("fact('a') == True")
    assert ast == {
        "type": "expr",
        "op": "score",
        "fact_id": "a",
        "cmp": "gte",
        "value": 1,
    }
    assert evaluate(ast, {"a": 1}, {}) is True
    assert evaluate(ast, {"a": 0}, {}) is False


def test_legacy_fact_false_translates_to_score_eq_zero():
    ast = convert_dsl_to_ast("fact('a') == False")
    assert ast == {
        "type": "expr",
        "op": "score",
        "fact_id": "a",
        "cmp": "eq",
        "value": 0,
    }
    assert evaluate(ast, {"a": 0}, {}) is True
    assert evaluate(ast, {"a": 1}, {}) is False


def test_legacy_groups_response_true_translates_to_count_group():
    ast = convert_dsl_to_ast("groups('SYM').response(True) >= 3")
    assert ast == {
        "type": "expr",
        "op": "count_group",
        "group_id": "SYM",
        "cmp": "gte",
        "value": 3,
    }
    scores = {"a": 1, "b": 1, "c": 1, "d": 0}
    groups = {"SYM": {"a", "b", "c", "d"}}
    assert evaluate(ast, scores, groups) is True


def test_legacy_groups_response_false_is_rejected():
    with pytest.raises(DSLParseError):
        convert_dsl_to_ast("groups('SYM').response(False) >= 3")


# ── reference extraction ─────────────────────────────────────────────────


def test_extract_references_collects_facts_and_groups():
    ast = convert_dsl_to_ast(
        "(score('A') >= 1 AND count_group('GRP') >= 2) "
        "OR sum_group('GRP2') between 3 and 7"
    )
    facts, groups = extract_references(ast)
    assert facts == {"A"}
    assert groups == {"GRP", "GRP2"}


def test_extract_references_walks_count_of():
    ast = convert_dsl_to_ast(
        "count_of(score('a') >= 1, score('b') >= 1, score('c') <= 5) >= 2"
    )
    facts, groups = extract_references(ast)
    assert facts == {"a", "b", "c"}
    assert groups == set()


# ── error cases ──────────────────────────────────────────────────────────


def test_unknown_op_raises():
    with pytest.raises(EvaluationError):
        evaluate({"type": "expr", "op": "bogus", "cmp": "gte", "value": 0}, {}, {})


def test_unknown_cmp_raises():
    with pytest.raises(EvaluationError):
        evaluate(
            {"type": "expr", "op": "score", "fact_id": "x", "cmp": "approx",
             "value": 1},
            {"x": 1},
            {},
        )


def test_between_without_pair_raises():
    with pytest.raises(EvaluationError):
        evaluate(
            {"type": "expr", "op": "score", "fact_id": "x", "cmp": "between",
             "value": 5},
            {"x": 5},
            {},
        )
