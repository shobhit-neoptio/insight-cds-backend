"""Findings split — clinical_impressions (met) + additional_pathways (reviewed).

In clinical-model v1.1.0 the algorithm AST is the single source of truth
for criterion structure. The legacy ``criteria_map`` JSONB is gone, and
truthiness comes from the integer ``score`` recorded on each screening
response (``score >= 1`` reads as "yes").
"""

from __future__ import annotations

from typing import Any

from neoptio.modules.assessment.infrastructure.models import ScreeningResponseModel

from ...domain.snapshot import (
    AdditionalPathwaysBlock,
    ClinicalImpressionsBlock,
    CriterionComponent,
    CriterionEvidence,
    FindingEvidence,
    FindingRelationshipRef,
    PathwayEvidence,
    Verdict,
)
from ._bundle import _SourceBundle
from ._truthy import is_yes


def _finding_relationship_refs(
    b: _SourceBundle, source_finding_code: str
) -> list[FindingRelationshipRef]:
    rows = b.relationships_by_source.get(source_finding_code, [])
    out: list[FindingRelationshipRef] = []
    for rel in rows:
        tgt = b.findings.get(rel.target_finding_code)
        out.append(
            FindingRelationshipRef(
                relationship_type_code=rel.relationship_type_code,
                target_finding_code=rel.target_finding_code,
                target_name=tgt.name if tgt else rel.target_finding_code,
                descriptor=rel.descriptor,
            )
        )
    return out


def _build_findings_blocks(
    b: _SourceBundle,
) -> tuple[ClinicalImpressionsBlock, AdditionalPathwaysBlock]:
    """Split algorithm evaluations into met (impressions) and reviewed (pathways)."""

    node_texts: dict[str, str] = {}
    for code in {s.assessment_code for s in b.sessions}:
        asmt = b.assessments.get(code)
        if asmt and isinstance(asmt.question_graph, dict):
            for n in asmt.question_graph.get("nodes", []):
                node_texts[n["node_id"]] = n.get("node_text", "")
        elif asmt and isinstance(asmt.question_graph, list):
            for n in asmt.question_graph:
                if isinstance(n, dict) and "node_id" in n:
                    node_texts[n["node_id"]] = n.get("node_text", "")

    answers_by_fact: dict[str, tuple[str, int]] = {}
    node_to_fact: dict[str, str] = {}
    narrative_by_node: dict[str, str | None] = {}
    for resps in b.responses_by_session.values():
        for r in resps:
            answers_by_fact[r.fact_id] = (r.response_value or "", int(r.score or 0))
            node_to_fact[r.node_id] = r.fact_id
            if r.data_type == "narrative" and r.response_value:
                narrative_by_node[r.node_id] = r.response_value

    impressions: list[FindingEvidence] = []
    pathways: list[PathwayEvidence] = []
    seen_pathways: set[str] = set()
    # Track impressions across the chain so a finding produced in two
    # sibling sessions (e.g. a PHQ-9 band evaluated by both L2_PHQ9 and a
    # downstream L3_DD_MDD child whose own facts don't overlap PHQ9_ITEMS)
    # never duplicates in clinical_impressions. Keyed by finding_code; we
    # keep the first-seen evidence (which is the session that *owns* the
    # algorithm's fact-set thanks to the disjoint-set filter below).
    seen_impressions: set[str] = set()

    for s in b.sessions:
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
            if ev.get("event") != "FINDING":
                continue
            algo = b.algorithms_by_id.get(ev.get("algorithm_id") or "")
            algo_ast = algo.algorithm if algo else ev.get("algorithm_ast")
            session_responses = b.responses_by_session.get(s.id, [])

            is_positive = bool(ev.get("result"))

            # Session-ownership filter — applied uniformly to positive AND
            # negative evaluations. An evaluation is only attributed to a
            # session when *that session's own responses* contain at least
            # one of the algorithm's referenced facts (or a member of one
            # of its referenced groups). This prevents the cross-session
            # "ghost firing" pattern where, eg, an L3 child evaluates
            # PHQ9_BAND_MINIMAL on a stale/empty fact-set and the report
            # then carries both a real "PHQ-9: Moderate Depression"
            # impression (from L2_PHQ9, sum=11) AND a spurious
            # "PHQ-9: Minimal Depression" twin (from the L3 child, sum=0).
            # Algorithms with no fact-references at all (constants) are
            # skipped on every session — they have no provenance to
            # attribute to and historically only appeared as not-met
            # pathways anyway.
            ref_facts, ref_groups = _facts_referenced_by_algorithm(algo_ast)
            if not ref_facts and not ref_groups:
                continue
            if ref_facts.isdisjoint(session_facts) and ref_groups.isdisjoint(
                session_groups
            ):
                continue

            criteria = _extract_criteria_from_algorithm(
                algo_ast,
                session_responses=session_responses,
                answers_by_fact=answers_by_fact,
                node_to_fact=node_to_fact,
                node_texts=node_texts,
                narrative_by_node=narrative_by_node,
            )
            finding_code = ev.get("finding_code") or ""
            finding_row = b.findings.get(finding_code)
            rel_refs = _finding_relationship_refs(b, finding_code)
            if is_positive:
                # Dedupe by finding_code so the same diagnosis cannot be
                # listed twice (eg PHQ-9 ban evaluated by both L2_PHQ9
                # and any L3 child that reads cumulative responses).
                dedupe_key = finding_code or f"_assess::{s.assessment_code}"
                if dedupe_key in seen_impressions:
                    continue
                seen_impressions.add(dedupe_key)
                impressions.append(
                    FindingEvidence(
                        finding_code=finding_code,
                        name=finding_row.name if finding_row else finding_code,
                        icd10=finding_row.icd10_code if finding_row else None,
                        dsm5tr_disorder_name=(
                            finding_row.dsm5tr_disorder_name if finding_row else None
                        ),
                        assessment_code=s.assessment_code,
                        criteria=criteria,
                        relationships=rel_refs,
                    )
                )
            else:
                dedupe_key = finding_code or f"_assess::{s.assessment_code}"
                if dedupe_key in seen_pathways:
                    continue
                seen_pathways.add(dedupe_key)

                verdict: Verdict = _classify_verdict(criteria)
                pathways.append(
                    PathwayEvidence(
                        finding_code=finding_code or None,
                        assessment_code=s.assessment_code,
                        name=finding_row.name if finding_row else (finding_code or s.assessment_code),
                        icd10=finding_row.icd10_code if finding_row else None,
                        verdict=verdict,
                        criteria=criteria,
                        relationships=rel_refs,
                    )
                )

    return (
        ClinicalImpressionsBlock(items=impressions),
        AdditionalPathwaysBlock(items=pathways),
    )


# ── Reference extraction (v1.1.0 expr AST) ────────────────────────────


def _facts_referenced_by_algorithm(ast: Any) -> tuple[set[str], set[str]]:
    """Walk the v1.1.0 ``expr`` AST and collect fact_ids + group_ids."""
    facts: set[str] = set()
    groups: set[str] = set()
    _walk_refs(ast, facts, groups)
    return facts, groups


def _walk_refs(node: Any, facts: set[str], groups: set[str]) -> None:
    if isinstance(node, list):
        for item in node:
            _walk_refs(item, facts, groups)
        return
    if not isinstance(node, dict):
        return

    if node.get("type") == "expr":
        op = node.get("op")
        if op == "score":
            fid = node.get("fact_id")
            if isinstance(fid, str):
                facts.add(fid)
        elif op == "sum":
            for f in node.get("facts") or []:
                if isinstance(f, str):
                    facts.add(f)
        elif op == "wsum":
            for f in (node.get("weights") or {}).keys():
                if isinstance(f, str):
                    facts.add(f)
        elif op in ("sum_group", "count_group"):
            gid = node.get("group_id")
            if isinstance(gid, str):
                groups.add(gid)
        elif op in ("count", "count_of"):
            for p in node.get("predicates") or []:
                _walk_refs(p, facts, groups)
        return

    if "conditions" in node:
        for c in node.get("conditions") or []:
            _walk_refs(c, facts, groups)


def _classify_verdict(criteria: list[CriterionEvidence]) -> Verdict:
    if not criteria:
        return "screened"
    met = sum(1 for c in criteria if c.met)
    total = len(criteria)
    if met == 0:
        return "not_met"
    if met == total:
        return "rule_out"
    return "partial"


# ── Criterion synthesis from the v1.1.0 AST ──────────────────────────


def _answer_score(
    fact_id: str,
    answers_by_fact: dict[str, tuple[str, int]],
) -> tuple[str | None, int | None]:
    if fact_id in answers_by_fact:
        ans, sc = answers_by_fact[fact_id]
        return ans, sc
    return None, None


def _component_for_fact(
    fact_id: str,
    *,
    answers_by_fact: dict[str, tuple[str, int]],
    node_to_fact: dict[str, str],
    node_texts: dict[str, str],
    narrative_by_node: dict[str, str | None],
    label: str | None = None,
) -> CriterionComponent:
    fact_to_node = {v: k for k, v in node_to_fact.items()}
    resolved_node = fact_to_node.get(fact_id, fact_id)
    if resolved_node not in node_texts and fact_id in node_texts:
        resolved_node = fact_id
    answer, score = _answer_score(fact_id, answers_by_fact)
    return CriterionComponent(
        node_id=resolved_node,
        question_text=node_texts.get(resolved_node),
        answer=answer,
        score=score,
        narrative_present=bool(narrative_by_node.get(resolved_node)),
        narrative=narrative_by_node.get(resolved_node),
        symptom_label=label or fact_id,
        dsm_text=node_texts.get(resolved_node),
    )


def _components_for_group(
    gid: str,
    session_responses: list[ScreeningResponseModel],
    *,
    node_texts: dict[str, str],
    narrative_by_node: dict[str, str | None],
) -> tuple[list[CriterionComponent], int, int]:
    """Components for every member fact of a group, plus (member_count, sum_count)."""
    rows = [r for r in session_responses if r.fact_group and str(r.fact_group) == gid]
    rows.sort(key=lambda r: r.sequence)
    components: list[CriterionComponent] = []
    member_count = 0
    sum_score = 0
    for r in rows:
        if int(r.score or 0) >= 1:
            member_count += 1
        sum_score += int(r.score or 0)
        components.append(
            CriterionComponent(
                node_id=r.node_id,
                question_text=node_texts.get(r.node_id),
                answer=r.response_value,
                score=int(r.score or 0),
                narrative_present=bool(narrative_by_node.get(r.node_id)),
                narrative=narrative_by_node.get(r.node_id),
            )
        )
    return components, member_count, sum_score


def _format_cmp(cmp_op: str, value: Any) -> str:
    if cmp_op == "between" and isinstance(value, (list, tuple)) and len(value) == 2:
        return f"between {value[0]} and {value[1]}"
    return f"{cmp_op} {value}"


def _expr_to_criterion(
    expr: dict[str, Any],
    *,
    session_responses: list[ScreeningResponseModel],
    answers_by_fact: dict[str, tuple[str, int]],
    node_to_fact: dict[str, str],
    node_texts: dict[str, str],
    narrative_by_node: dict[str, str | None],
    label: str,
) -> CriterionEvidence | None:
    op = expr.get("op")
    cmp_op = expr.get("cmp")
    threshold = expr.get("value")

    if op == "score":
        fid = str(expr.get("fact_id") or "")
        if not fid:
            return None
        comp = _component_for_fact(
            fid,
            answers_by_fact=answers_by_fact,
            node_to_fact=node_to_fact,
            node_texts=node_texts,
            narrative_by_node=narrative_by_node,
            label=fid,
        )
        score = comp.score or 0
        met = _apply_cmp(score, cmp_op, threshold)
        return CriterionEvidence(
            label=label,
            description=(
                f"{comp.question_text or fid} (score {_format_cmp(str(cmp_op), threshold)})"
            ),
            rule_type="boolean",
            threshold=None,
            symptom_count=None,
            met=met,
            components=[comp],
        )

    if op in ("sum_group", "count_group"):
        gid = str(expr.get("group_id") or "")
        if not gid:
            return None
        components, member_count, sum_score = _components_for_group(
            gid, session_responses,
            node_texts=node_texts,
            narrative_by_node=narrative_by_node,
        )
        actual = sum_score if op == "sum_group" else member_count
        met = _apply_cmp(actual, cmp_op, threshold)
        thr_int = (
            int(threshold)
            if isinstance(threshold, int) or (
                isinstance(threshold, str) and str(threshold).isdigit()
            )
            else None
        )
        return CriterionEvidence(
            label=label or gid,
            description=(
                f"Group '{gid}' ({op} {_format_cmp(str(cmp_op), threshold)})"
            ),
            rule_type="symptom_count",
            threshold=thr_int,
            symptom_count=actual,
            met=met,
            components=components,
        )

    if op == "sum":
        ids = [str(f) for f in (expr.get("facts") or []) if isinstance(f, str)]
        components = [
            _component_for_fact(
                fid,
                answers_by_fact=answers_by_fact,
                node_to_fact=node_to_fact,
                node_texts=node_texts,
                narrative_by_node=narrative_by_node,
                label=fid,
            )
            for fid in ids
        ]
        actual = sum(int(c.score or 0) for c in components)
        met = _apply_cmp(actual, cmp_op, threshold)
        return CriterionEvidence(
            label=label,
            description=f"Sum of {len(ids)} facts {_format_cmp(str(cmp_op), threshold)}",
            rule_type="symptom_count",
            threshold=int(threshold) if isinstance(threshold, int) else None,
            symptom_count=actual,
            met=met,
            components=components,
        )

    if op == "wsum":
        weights = expr.get("weights") or {}
        components = []
        actual = 0
        for fid, w in weights.items():
            if not isinstance(fid, str):
                continue
            c = _component_for_fact(
                fid,
                answers_by_fact=answers_by_fact,
                node_to_fact=node_to_fact,
                node_texts=node_texts,
                narrative_by_node=narrative_by_node,
                label=f"{fid} (×{w})",
            )
            components.append(c)
            actual += int(w) * int(c.score or 0)
        met = _apply_cmp(actual, cmp_op, threshold)
        return CriterionEvidence(
            label=label,
            description=f"Weighted sum {_format_cmp(str(cmp_op), threshold)}",
            rule_type="symptom_count",
            threshold=int(threshold) if isinstance(threshold, int) else None,
            symptom_count=actual,
            met=met,
            components=components,
        )

    if op in ("count", "count_of"):
        preds = expr.get("predicates") or []
        sub_criteria: list[CriterionEvidence] = []
        for j, pred in enumerate(preds):
            sub = _ast_to_criteria(
                pred,
                session_responses=session_responses,
                answers_by_fact=answers_by_fact,
                node_to_fact=node_to_fact,
                node_texts=node_texts,
                narrative_by_node=narrative_by_node,
                label=f"{label}.{j + 1}",
            )
            sub_criteria.extend(sub)
        actual = sum(1 for c in sub_criteria if c.met)
        met = _apply_cmp(actual, cmp_op, threshold)
        return CriterionEvidence(
            label=label,
            description=(
                f"k-of-N over {len(preds)} predicates {_format_cmp(str(cmp_op), threshold)}"
            ),
            rule_type="symptom_count",
            threshold=int(threshold) if isinstance(threshold, int) else None,
            symptom_count=actual,
            met=met,
            components=[c for sub in sub_criteria for c in sub.components],
        )

    return None


def _apply_cmp(actual: int, cmp_op: Any, threshold: Any) -> bool:
    try:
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
        if cmp_op == "between" and isinstance(threshold, (list, tuple)) and len(threshold) == 2:
            lo, hi = int(threshold[0]), int(threshold[1])
            return lo <= actual <= hi
    except (TypeError, ValueError):
        pass
    return False


def _ast_to_criteria(
    ast: Any,
    *,
    session_responses: list[ScreeningResponseModel],
    answers_by_fact: dict[str, tuple[str, int]],
    node_to_fact: dict[str, str],
    node_texts: dict[str, str],
    narrative_by_node: dict[str, str | None],
    label: str,
) -> list[CriterionEvidence]:
    if not isinstance(ast, dict):
        return []

    if ast.get("type") == "expr":
        crit = _expr_to_criterion(
            ast,
            session_responses=session_responses,
            answers_by_fact=answers_by_fact,
            node_to_fact=node_to_fact,
            node_texts=node_texts,
            narrative_by_node=narrative_by_node,
            label=label,
        )
        return [crit] if crit else []

    op = ast.get("op")
    if op in ("AND", "OR", "NOT"):
        out: list[CriterionEvidence] = []
        for j, child in enumerate(ast.get("conditions") or []):
            child_label = label
            if op == "AND" and len(ast.get("conditions") or []) > 1:
                child_label = _ascii_letter(j)
            elif op == "OR":
                child_label = f"{_ascii_letter(j)} (OR)"
            elif op == "NOT":
                child_label = f"NOT {label}"
            out.extend(
                _ast_to_criteria(
                    child,
                    session_responses=session_responses,
                    answers_by_fact=answers_by_fact,
                    node_to_fact=node_to_fact,
                    node_texts=node_texts,
                    narrative_by_node=narrative_by_node,
                    label=child_label,
                )
            )
        return out

    return []


def _ascii_letter(i: int) -> str:
    return chr(ord("A") + (i % 26))


def _extract_criteria_from_algorithm(
    ast: dict | None,
    *,
    session_responses: list[ScreeningResponseModel],
    answers_by_fact: dict[str, tuple[str, int]],
    node_to_fact: dict[str, str],
    node_texts: dict[str, str],
    narrative_by_node: dict[str, str | None],
) -> list[CriterionEvidence]:
    if not isinstance(ast, dict):
        return []
    return _ast_to_criteria(
        ast,
        session_responses=session_responses,
        answers_by_fact=answers_by_fact,
        node_to_fact=node_to_fact,
        node_texts=node_texts,
        narrative_by_node=narrative_by_node,
        label="A",
    )


__all__ = [
    "_build_findings_blocks",
    "_facts_referenced_by_algorithm",
    "_classify_verdict",
    "_extract_criteria_from_algorithm",
]
