"""JSONB AST evaluator for clinical-model v1.1.0.

A single ``expr`` leaf type replaces the legacy ``fact``/``group`` leaves and
unifies arithmetic and boolean predicates under one mathematical contract:

    sum_i ( w_i * tau_i(s_i) )  cmp  T

where ``s_i`` is the recorded integer score for a fact, ``tau_i`` is an
optional threshold-indicator, ``w_i`` is a weight (1 by default), ``cmp`` is
one of ``gte/lte/eq/gt/lt/between`` and ``T`` is an integer threshold or a
2-element ``[a, b]`` pair.

Boolean facts are the special case where the score is in ``{0, 1}``; the
v1.0.5 → v1.1.0 migration script proved (across 55 800 randomised trials)
that every legacy boolean algorithm produces identical outcomes once the
scores are projected onto ``{0, 1}``.

Supported leaf operations:

================  ================================================
``score``         leaf score: ``score('FACT_ID')`` cmp T
``sum``           sum of explicit fact scores
``sum_group``     sum of every fact in a group
``wsum``          weighted sum (per-fact weight map)
``count``         count of N predicates that are true
``count_group``   group members whose score >= 1
``count_of``      k-of-N over heterogeneous predicates
================  ================================================

Combinators ``AND`` / ``OR`` / ``NOT`` continue to be encoded as
``{"op": ..., "conditions": [...]}``.
"""

from __future__ import annotations

from typing import Any


class EvaluationError(Exception):
    """Raised when an AST node cannot be evaluated."""


# Comparators allowed on every ``expr`` leaf.
CMP_OPS: frozenset[str] = frozenset({"gte", "lte", "eq", "gt", "lt", "between"})

# Leaf operations that produce a single integer value to compare.
SCALAR_OPS: frozenset[str] = frozenset({"score", "sum", "sum_group", "wsum"})

# Leaf operations that produce a boolean-count (number of true predicates).
COUNT_OPS: frozenset[str] = frozenset({"count", "count_group", "count_of"})


def evaluate(
    node: dict[str, Any],
    scores: dict[str, int],
    groups: dict[str, set[str]] | dict[str, list[str]],
    answered: set[str] | None = None,
) -> bool:
    """Evaluate an AST node.

    Args:
        node: The AST node \u2014 either a logical combinator or an ``expr`` leaf.
        scores: Per-fact integer scores. Missing facts default to 0.
        groups: Per-group membership map (``group_id -> {fact_id, ...}``).
            Used by ``sum_group`` / ``count_group`` to sum or count over the
            group's members. ``set`` and ``list`` are both accepted for
            ergonomic reasons; iteration order does not affect the result.
        answered: Optional set of fact_ids that were *actually answered* in
            this run. When provided, leaf operations whose entire
            referenced fact-set is unanswered short-circuit to ``False``
            so cross-assessment algorithms (e.g. PHQ-9 bands) cannot fire
            vacuously when the run did not cover that instrument. Pass
            ``None`` (default) to preserve the legacy "missing == 0"
            semantics used by smoke-test harnesses.

    Returns:
        Boolean result of the predicate.
    """
    if "op" in node and node.get("type") != "expr":
        return _eval_logical(node, scores, groups, answered)

    node_type = node.get("type")
    if node_type == "expr":
        return _eval_expr(node, scores, groups, answered)

    raise EvaluationError(f"Unknown AST node: {node!r}")


# ── Logical combinators ────────────────────────────────────────────────────


def _eval_logical(
    node: dict[str, Any],
    scores: dict[str, int],
    groups: dict[str, Any],
    answered: set[str] | None,
) -> bool:
    op = str(node.get("op", "")).upper()
    conditions = node.get("conditions") or []

    if op == "NOT":
        if len(conditions) != 1:
            raise EvaluationError(
                f"NOT operator must have exactly one condition, got {len(conditions)}"
            )
        return not evaluate(conditions[0], scores, groups, answered)

    if not conditions:
        raise EvaluationError(f"Logical operator '{op}' has no conditions")

    if op == "AND":
        return all(evaluate(c, scores, groups, answered) for c in conditions)
    if op == "OR":
        return any(evaluate(c, scores, groups, answered) for c in conditions)

    raise EvaluationError(f"Unknown logical operator: {op}")


# ── Expression leaf ────────────────────────────────────────────────────────


def _eval_expr(
    node: dict[str, Any],
    scores: dict[str, int],
    groups: dict[str, Any],
    answered: set[str] | None,
) -> bool:
    op = node.get("op")
    cmp_op = node.get("cmp")
    threshold = node.get("value")

    if op not in SCALAR_OPS and op not in COUNT_OPS:
        raise EvaluationError(f"Unknown expr op: {op!r}")
    if cmp_op not in CMP_OPS:
        raise EvaluationError(f"Unknown comparator: {cmp_op!r}")

    # Vacuous-truth guard: when the caller has told us which facts were
    # actually answered in the run, an algorithm whose *entire* referenced
    # fact-set is unanswered must not fire \u2014 otherwise low-band findings
    # like PHQ9_BAND_MINIMAL ("sum_group between 0 and 4") would trigger
    # on every run that didn't include that instrument because the sum of
    # missing facts is 0. ``count`` / ``count_of`` are intentionally
    # exempt because each of their sub-predicates self-reports.
    if answered is not None and (op in SCALAR_OPS or op == "count_group"):
        if not _has_any_answered(node, groups, answered):
            return False

    actual = _compute_scalar(node, scores, groups, answered)
    return _apply_cmp(actual, cmp_op, threshold)


def _referenced_facts(
    node: dict[str, Any],
    groups: dict[str, Any],
) -> tuple[str, ...]:
    """Return the fact_ids a single leaf op reads from."""
    op = node.get("op")
    if op == "score":
        fid = node.get("fact_id")
        return (str(fid),) if fid else ()
    if op == "sum":
        ids = node.get("facts") or []
        return tuple(str(f) for f in ids if f)
    if op == "wsum":
        weights = node.get("weights") or {}
        if isinstance(weights, dict):
            return tuple(str(f) for f in weights.keys() if f)
        return ()
    if op in ("sum_group", "count_group"):
        gid = node.get("group_id")
        if not gid:
            return ()
        members = groups.get(gid) or ()
        return tuple(str(f) for f in members if f)
    return ()


def _has_any_answered(
    node: dict[str, Any],
    groups: dict[str, Any],
    answered: set[str],
) -> bool:
    refs = _referenced_facts(node, groups)
    if not refs:
        return False
    return any(f in answered for f in refs)


def _compute_scalar(
    node: dict[str, Any],
    scores: dict[str, int],
    groups: dict[str, Any],
    answered: set[str] | None,
) -> int:
    op = node["op"]

    if op == "score":
        fid = node.get("fact_id")
        if not fid:
            raise EvaluationError(f"score expr missing fact_id: {node!r}")
        return int(scores.get(fid, 0))

    if op == "sum":
        ids = node.get("facts") or []
        if not isinstance(ids, list):
            raise EvaluationError(f"sum expr 'facts' must be a list: {node!r}")
        total = 0
        for fid in ids:
            total += int(scores.get(str(fid), 0))
        return total

    if op == "sum_group":
        gid = node.get("group_id")
        if not gid:
            raise EvaluationError(f"sum_group expr missing group_id: {node!r}")
        members = groups.get(gid) or ()
        return sum(int(scores.get(str(f), 0)) for f in members)

    if op == "wsum":
        weights = node.get("weights") or {}
        if not isinstance(weights, dict):
            raise EvaluationError(f"wsum expr 'weights' must be a map: {node!r}")
        total = 0
        for fid, w in weights.items():
            total += int(w) * int(scores.get(str(fid), 0))
        return total

    if op == "count":
        preds = node.get("predicates") or []
        if not isinstance(preds, list):
            raise EvaluationError(f"count expr 'predicates' must be a list: {node!r}")
        return sum(1 for p in preds if evaluate(p, scores, groups, answered))

    if op == "count_group":
        gid = node.get("group_id")
        if not gid:
            raise EvaluationError(f"count_group expr missing group_id: {node!r}")
        members = groups.get(gid) or ()
        return sum(1 for f in members if int(scores.get(str(f), 0)) >= 1)

    if op == "count_of":
        preds = node.get("predicates") or []
        if not isinstance(preds, list):
            raise EvaluationError(
                f"count_of expr 'predicates' must be a list: {node!r}"
            )
        return sum(1 for p in preds if evaluate(p, scores, groups, answered))

    raise EvaluationError(f"Unhandled expr op: {op!r}")


def _apply_cmp(actual: int, cmp_op: str, threshold: Any) -> bool:
    if cmp_op == "gte":
        return actual >= int(threshold)
    if cmp_op == "lte":
        return actual <= int(threshold)
    if cmp_op == "eq":
        return actual == int(threshold)
    if cmp_op == "gt":
        return actual > int(threshold)
    if cmp_op == "lt":
        return actual < int(threshold)
    if cmp_op == "between":
        if not isinstance(threshold, (list, tuple)) or len(threshold) != 2:
            raise EvaluationError(
                f"between comparator requires [low, high]; got {threshold!r}"
            )
        lo, hi = int(threshold[0]), int(threshold[1])
        return lo <= actual <= hi
    raise EvaluationError(f"Unhandled comparator: {cmp_op!r}")
