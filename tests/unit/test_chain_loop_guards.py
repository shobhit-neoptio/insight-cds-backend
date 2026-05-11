"""Regression tests for the chaining-loop guards in ``complete_session``.

Two guards work together to prevent infinite assessment cascades like
``LS_GAD7 → L3_ANX_GAD → L3_ANX_GAD → …`` that arise from the v1.1.0
cumulative-response loading semantics:

* **Guard B (session-ownership)** — an ``ASSESSMENT``-event routing rule
  only fires from the session whose own responses contributed at least
  one of the algorithm's referenced facts. A leaf session that merely
  *inherits* the parent's GAD7 sum may not re-issue the routing.

* **Guard A (chain-level dedup)** — even if Guard B has gaps, no chain
  may end up with two sessions of the same ``assessment_code``. Guard A
  is a SQL-level check enforced in ``complete_session``; the unit test
  below exercises the equivalent set-membership logic.

These tests intentionally exercise the guards as pure-function logic —
running them inside a real DB session is the integration-test layer's
job, but the contract pinned here is what the integration tests will
assert behaviourally.
"""

from __future__ import annotations

from neoptio.modules.assessment.application.dsl_converter import (
    convert_dsl_to_ast,
    extract_references,
)
from neoptio.modules.assessment.domain.evaluator import evaluate


# ── Guard B: session-ownership filter for ASSESSMENT events ─────────────


def _own_facts_blocks_routing(
    algo_ast: dict,
    own_facts: set[str],
    own_groups: set[str],
) -> bool:
    """Mirror of Guard B in ``screening_service.complete_session``.

    Returns True when the chaining algorithm should be **skipped** for a
    session whose own_facts/own_groups don't overlap with the algorithm's
    referenced fact-set.
    """
    ref_facts, ref_groups = extract_references(algo_ast)
    if not ref_facts and not ref_groups:
        return False
    return ref_facts.isdisjoint(own_facts) and ref_groups.isdisjoint(own_groups)


def test_guard_b_blocks_gad7_recommend_full_on_descendant():
    """L3_ANX_GAD descendant must not re-fire GAD7_RECOMMEND_FULL.

    The descendant session inherits GAD7_ITEMS scores from its LS_GAD7
    ancestor, which is enough to make ``evaluate`` return True; the
    ownership filter is the only thing keeping the chain from looping.
    """
    ast = convert_dsl_to_ast("sum_group('GAD7_ITEMS') >= 10")
    # The patient's PHQ-9-style sum is ≥ 10 from the parent's data — so
    # without the guard this would fire on every descendant.
    scores = {f"LS_GAD7_Q00{i}": 2 for i in range(1, 8)}
    groups = {"GAD7_ITEMS": set(scores.keys())}
    answered = set(scores.keys())
    assert evaluate(ast, scores, groups, answered) is True

    # Descendant L3_ANX_GAD session: own responses are L3_ANX_GAD_Q*,
    # NOT GAD7_ITEMS. Guard B must block.
    own_facts: set[str] = {"L3_ANX_GAD_Q001", "L3_ANX_GAD_Q005"}
    own_groups: set[str] = {"GAD_SYMPTOMS"}
    assert _own_facts_blocks_routing(ast, own_facts, own_groups) is True


def test_guard_b_allows_gad7_recommend_full_on_owning_session():
    """LS_GAD7 — the session that *collected* GAD7_ITEMS — must fire."""
    ast = convert_dsl_to_ast("sum_group('GAD7_ITEMS') >= 10")
    own_facts: set[str] = {f"LS_GAD7_Q00{i}" for i in range(1, 8)}
    own_groups: set[str] = {"GAD7_ITEMS"}
    assert _own_facts_blocks_routing(ast, own_facts, own_groups) is False


def test_guard_b_does_not_block_routing_with_no_fact_references():
    """Constant routing rules (rare, mostly clinician-authored placeholders)
    are not gated by Guard B — they have no provenance to attribute."""
    ast = {"op": "AND", "conditions": []}
    assert _own_facts_blocks_routing(ast, set(), set()) is False


# ── Guard A: chain-level dedup ──────────────────────────────────────────


def _filter_recommendations(
    recommendations: list[str],
    *,
    existing_in_task: set[str],
) -> list[str]:
    """Pure-function mirror of Guard A.

    The real implementation queries the DB for every assessment_code in
    the current task's session graph; this helper drops anything that's
    already present so the chaining loop never re-queues a duplicate.
    """
    queued: set[str] = set()
    out: list[str] = []
    for code in recommendations:
        if code in existing_in_task or code in queued:
            continue
        queued.add(code)
        out.append(code)
    return out


def test_guard_a_drops_codes_already_present_in_chain():
    """No assessment may be queued twice in the same task chain."""
    existing = {"LS_GAD7", "L3_ANX_GAD"}
    recs = ["L3_ANX_GAD", "L3_ANX_PANIC"]
    assert _filter_recommendations(recs, existing_in_task=existing) == [
        "L3_ANX_PANIC",
    ]


def test_guard_a_drops_within_pass_duplicates():
    """Multiple algorithms can recommend the same code in one pass.
    Only the first wins; subsequent dupes within the same pass drop."""
    existing: set[str] = set()
    recs = ["L3_ANX_GAD", "L3_ANX_GAD", "L3_ANX_GAD"]
    assert _filter_recommendations(recs, existing_in_task=existing) == [
        "L3_ANX_GAD",
    ]


def test_guard_a_preserves_order_of_first_occurrence():
    existing: set[str] = set()
    recs = ["L3_BD_BP1", "L3_DD_MDD", "L3_BD_BP1", "L3_DD_PDD"]
    assert _filter_recommendations(recs, existing_in_task=existing) == [
        "L3_BD_BP1",
        "L3_DD_MDD",
        "L3_DD_PDD",
    ]
