"""Regression: AdditionalPathwaysBlock must list only pathways the patient
was actually screened for (v1.1.0).

The composer drops finding evaluations whose v1.1.0 ``expr`` AST referenced
no facts / fact_groups the session collected, then dedupes the survivors.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from neoptio.modules.reporting.application import composer


def _resp(node_id: str, fact_id: str, *, fact_group: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        node_id=node_id,
        fact_id=fact_id,
        fact_group=fact_group,
        response_value="Yes",
        score=1,
        sequence=1,
        data_type="enumeration",
    )


def _session(asm_code: str) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), assessment_code=asm_code)


def _bundle_with(sessions, responses_by_session, evaluations_by_session) -> SimpleNamespace:
    b = SimpleNamespace()
    b.sessions = sessions
    b.responses_by_session = responses_by_session
    b.results_by_session = {
        sid: SimpleNamespace(evaluations=evals)
        for sid, evals in evaluations_by_session.items()
    }
    b.algorithms_by_id = {}
    b.findings = {}
    b.assessments = {}
    b.relationships_by_source = {}
    return b


def _finding_eval(algo_id: str, finding_code: str, ast: dict, *, result: bool = False) -> dict:
    return {
        "algorithm_id": algo_id,
        "event": "FINDING",
        "assessment_code": None,
        "finding_code": finding_code,
        "result": result,
        "algorithm_ast": ast,
    }


def _ast_facts_all_one(*fact_ids: str) -> dict:
    """AST: AND of ``score(fid) >= 1`` predicates."""
    return {
        "op": "AND",
        "conditions": [
            {"type": "expr", "op": "score", "fact_id": fid,
             "cmp": "gte", "value": 1}
            for fid in fact_ids
        ],
    }


# ── Reference extraction ─────────────────────────────────────────────────


def test_facts_referenced_by_algorithm_walks_expr_tree():
    ast = _ast_facts_all_one("Q_A", "Q_B")
    facts, groups = composer._facts_referenced_by_algorithm(ast)
    assert facts == {"Q_A", "Q_B"}
    assert groups == set()


def test_facts_referenced_by_algorithm_walks_count_of_predicates():
    ast = {
        "type": "expr", "op": "count_of",
        "predicates": [
            {"type": "expr", "op": "score", "fact_id": "n1",
             "cmp": "gte", "value": 1},
            {"type": "expr", "op": "score", "fact_id": "n2",
             "cmp": "gte", "value": 1},
        ],
        "cmp": "gte", "value": 2,
    }
    facts, _ = composer._facts_referenced_by_algorithm(ast)
    assert facts == {"n1", "n2"}


def test_facts_referenced_handles_groups():
    ast = {
        "op": "AND",
        "conditions": [
            {"type": "expr", "op": "count_group", "group_id": "ND_A1",
             "cmp": "gte", "value": 2},
            {"type": "expr", "op": "score", "fact_id": "F1",
             "cmp": "gte", "value": 1},
        ],
    }
    facts, groups = composer._facts_referenced_by_algorithm(ast)
    assert facts == {"F1"}
    assert groups == {"ND_A1"}


# ── Pathway filter behaviour ─────────────────────────────────────────────


def test_findings_blocks_drop_unrelated_finding_evaluations():
    s_mdd = _session("L3_DD_MDD")
    sessions = [s_mdd]
    responses = {
        s_mdd.id: [
            _resp("L3_MDD_Q001", "L3_MDD_Q001"),
            _resp("L3_MDD_Q002", "L3_MDD_Q002"),
        ],
    }

    evaluations = {
        s_mdd.id: [
            _finding_eval(
                "ALG_MDD", "DD-MDD",
                _ast_facts_all_one("L3_MDD_Q001", "L3_MDD_Q002"),
            ),
            _finding_eval("ALG_AGORA", "ANX-AGORA", _ast_facts_all_one("L3_AGORA_Q001")),
            _finding_eval("ALG_PTSD",  "TR-PTSD",   _ast_facts_all_one("L3_PTSD_Q001", "L3_PTSD_Q002")),
            _finding_eval("ALG_ADHD",  "ND-ADHD-I", _ast_facts_all_one("L3_ADHD_Q001")),
        ],
    }

    b = _bundle_with(sessions, responses, evaluations)
    impressions, pathways = composer._build_findings_blocks(b)

    assert impressions.items == []
    assert [p.finding_code for p in pathways.items] == ["DD-MDD"]
    assert pathways.items[0].assessment_code == "L3_DD_MDD"


def test_findings_blocks_drop_positive_findings_without_fact_overlap():
    """A positive finding whose algorithm reads facts that *this session*
    never collected is treated as a cross-session leak and dropped.

    Real-world cause: in a chain like L2_PHQ9 → L3_DD_MDD, the L3 child's
    ``complete_session`` evaluates *every* algorithm in the model, including
    ``PHQ9_BAND_MINIMAL``. Before this guard the buggy ``sum=0`` outcome
    (because the child's own responses contain no PHQ9_ITEMS facts) made
    "PHQ-9: Minimal" appear alongside the legitimate "PHQ-9: Moderate"
    that L2_PHQ9 had emitted moments earlier.
    """
    s = _session("L3_DD_MDD")
    sessions = [s]
    responses = {s.id: [_resp("L3_MDD_Q001", "L3_MDD_Q001")]}
    evaluations = {
        s.id: [
            _finding_eval(
                "ALG_X", "DD-MDD", _ast_facts_all_one("UNRELATED_Q"),
                result=True,
            ),
        ],
    }
    b = _bundle_with(sessions, responses, evaluations)
    impressions, pathways = composer._build_findings_blocks(b)
    assert impressions.items == []
    assert pathways.items == []


def test_findings_blocks_emit_positive_findings_when_session_owns_facts():
    s = _session("L3_DD_MDD")
    sessions = [s]
    responses = {
        s.id: [
            _resp("L3_MDD_Q001", "L3_MDD_Q001"),
            _resp("L3_MDD_Q002", "L3_MDD_Q002"),
        ],
    }
    evaluations = {
        s.id: [
            _finding_eval(
                "ALG_MDD", "DD-MDD",
                _ast_facts_all_one("L3_MDD_Q001", "L3_MDD_Q002"),
                result=True,
            ),
        ],
    }
    b = _bundle_with(sessions, responses, evaluations)
    impressions, pathways = composer._build_findings_blocks(b)
    assert [i.finding_code for i in impressions.items] == ["DD-MDD"]
    assert pathways.items == []


def test_findings_blocks_phq9_no_phantom_minimal_after_l3_chain():
    """Regression: PHQ-9 Moderate (real, from L2_PHQ9) and PHQ-9 Minimal
    (phantom, from a downstream L3 child re-running the algorithm on a
    chain whose own facts don't include PHQ9_ITEMS) must not coexist."""
    s_phq9 = _session("L2_PHQ9")
    s_mdd = _session("L3_DD_MDD")
    sessions = [s_phq9, s_mdd]
    responses = {
        s_phq9.id: [
            _resp(f"L2_PHQ9_Q00{i}", f"L2_PHQ9_Q00{i}", fact_group="PHQ9_ITEMS")
            for i in range(1, 10)
        ],
        s_mdd.id: [
            _resp(f"L3_DD_MDD_Q{i:03d}", f"L3_DD_MDD_Q{i:03d}",
                  fact_group="MDD_SYMPTOMS")
            for i in range(1, 10)
        ],
    }
    moderate_ast = {
        "type": "expr", "op": "sum_group", "group_id": "PHQ9_ITEMS",
        "cmp": "between", "value": [10, 14],
    }
    minimal_ast = {
        "type": "expr", "op": "sum_group", "group_id": "PHQ9_ITEMS",
        "cmp": "between", "value": [0, 4],
    }
    evaluations = {
        s_phq9.id: [
            _finding_eval("PHQ9_BAND_MODERATE", "PHQ9_MODERATE",
                          moderate_ast, result=True),
            _finding_eval("PHQ9_BAND_MINIMAL", "PHQ9_MINIMAL",
                          minimal_ast, result=False),
        ],
        s_mdd.id: [
            # Buggy stale eval — child saw sum=0 because its own session
            # never included PHQ9_ITEMS facts. The new ownership filter
            # must drop this entry on attribution grounds.
            _finding_eval("PHQ9_BAND_MINIMAL", "PHQ9_MINIMAL",
                          minimal_ast, result=True),
            _finding_eval("PHQ9_BAND_MODERATE", "PHQ9_MODERATE",
                          moderate_ast, result=False),
        ],
    }
    b = _bundle_with(sessions, responses, evaluations)
    impressions, pathways = composer._build_findings_blocks(b)
    impression_codes = [i.finding_code for i in impressions.items]
    pathway_codes = [p.finding_code for p in pathways.items]
    assert impression_codes == ["PHQ9_MODERATE"]
    assert "PHQ9_MINIMAL" in pathway_codes
    assert pathway_codes.count("PHQ9_MINIMAL") == 1


def test_findings_blocks_dedupe_same_finding_across_sessions():
    s1 = _session("L3_DD_MDD")
    s2 = _session("L3_DD_PDD")
    sessions = [s1, s2]
    responses = {
        s1.id: [_resp("SHARED_Q", "SHARED_Q")],
        s2.id: [_resp("SHARED_Q", "SHARED_Q")],
    }
    ev = _finding_eval("ALG_SHARED", "DD-PDD", _ast_facts_all_one("SHARED_Q"))
    evaluations = {s1.id: [ev], s2.id: [ev]}

    b = _bundle_with(sessions, responses, evaluations)
    _, pathways = composer._build_findings_blocks(b)

    codes = [p.finding_code for p in pathways.items]
    assert codes == ["DD-PDD"]


def test_findings_blocks_skip_finding_with_no_fact_references_at_all():
    s = _session("L3_DD_MDD")
    sessions = [s]
    responses = {s.id: [_resp("L3_MDD_Q001", "L3_MDD_Q001")]}
    evaluations = {
        s.id: [
            {
                "algorithm_id": "ALG_NULL",
                "event": "FINDING",
                "assessment_code": None,
                "finding_code": "DD-NULL",
                "result": False,
                "algorithm_ast": {},
            },
        ],
    }
    b = _bundle_with(sessions, responses, evaluations)
    _, pathways = composer._build_findings_blocks(b)
    assert pathways.items == []
