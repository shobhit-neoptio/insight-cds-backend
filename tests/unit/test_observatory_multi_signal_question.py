"""Regression: a single question that fires multiple signals must keep all of them.

Pre-cutover `OntologyIndex.question_to_signal` was a `dict[str, str]`, so any
question wired to N>1 codes silently kept only whichever code was loaded
last. The new shape is `dict[str, list[str]]` and is populated from
`_SignalIndex.expected_by_question` (sourced from
``question_graph.responses[answer].signals`` in v1.1.0).

These tests assert the post-fix invariants without spinning up Postgres.
"""

from __future__ import annotations

import uuid
from collections import defaultdict

from neoptio.modules.assessment.application.signal_derivation import _SignalIndex
from neoptio.modules.observatory.application.ontology_service import OntologyIndex
from neoptio.modules.observatory.domain.entities import (
    SignalDefinition,
    SignalFindingEdge,
)


def _build_ontology_index_from(sig_index: _SignalIndex) -> OntologyIndex:
    """Mirror the loader logic that converts `_SignalIndex` -> `OntologyIndex`."""
    idx = OntologyIndex(model_version_id=sig_index.model_version_id)
    idx.expected_by_question = {
        nid: {av: list(codes) for av, codes in per_answer.items()}
        for nid, per_answer in sig_index.expected_by_question.items()
    }
    for nid, per_answer in sig_index.expected_by_question.items():
        codes: set[str] = set()
        for code_list in per_answer.values():
            codes.update(code_list)
        if codes:
            idx.question_to_signals[nid] = sorted(codes)
    return idx


def test_question_to_signals_preserves_multi_signal_question():
    """One question wired to two codes must emit both — never collapse to one."""
    sig_index = _SignalIndex(model_version_id=uuid.uuid4())
    sig_index.expected_by_question["L3_AGORA_Q001"] = {
        "Yes": ["SIG_FEAR_AGORAPHOBIC", "SIG_AVOID_AGORA"],
    }

    idx = _build_ontology_index_from(sig_index)

    assert idx.question_to_signals["L3_AGORA_Q001"] == [
        "SIG_AVOID_AGORA",
        "SIG_FEAR_AGORAPHOBIC",
    ]


def test_question_to_signals_unions_codes_across_answer_values():
    """Different answers wired to different codes still aggregate at the question level."""
    sig_index = _SignalIndex(model_version_id=uuid.uuid4())
    sig_index.expected_by_question["L3_PHQ9_Q002"] = {
        "More than half the days": ["SIG_DEP"],
        "Nearly every day": ["SIG_DEP", "SIG_DEP_SEVERE"],
    }

    idx = _build_ontology_index_from(sig_index)

    assert idx.question_to_signals["L3_PHQ9_Q002"] == ["SIG_DEP", "SIG_DEP_SEVERE"]
    # And the per-answer map is preserved verbatim for pipeline_service to use.
    assert idx.expected_by_question["L3_PHQ9_Q002"] == {
        "More than half the days": ["SIG_DEP"],
        "Nearly every day": ["SIG_DEP", "SIG_DEP_SEVERE"],
    }


def test_signal_finding_edges_emit_one_per_signal_for_multi_signal_question():
    """Edges should not lose codes when a single question maps to several signals."""
    idx = OntologyIndex(model_version_id=uuid.uuid4())
    idx.signals = {
        "SIG_FEAR_AGORAPHOBIC": SignalDefinition(
            code="SIG_FEAR_AGORAPHOBIC", label="Agoraphobic fear", domain="anxiety", display_order=1
        ),
        "SIG_AVOID_AGORA": SignalDefinition(
            code="SIG_AVOID_AGORA", label="Agoraphobic avoidance", domain="anxiety", display_order=2
        ),
    }
    idx.signal_codes = ["SIG_AVOID_AGORA", "SIG_FEAR_AGORAPHOBIC"]
    idx.question_to_signals = {
        "L3_AGORA_Q001": ["SIG_AVOID_AGORA", "SIG_FEAR_AGORAPHOBIC"],
    }

    # Mimic _populate_signal_finding_edges body for a single finding ref.
    references_by_finding = {"F_AGORAPHOBIA": {"L3_AGORA_Q001"}}
    seen: set[tuple[str, str]] = set()
    signal_to_findings: dict[str, list[str]] = defaultdict(list)
    finding_to_signals: dict[str, list[str]] = defaultdict(list)
    for finding_code, refs in references_by_finding.items():
        for nid in refs:
            for sig_code in idx.question_to_signals.get(nid, []):
                key = (sig_code, finding_code)
                if key in seen:
                    continue
                seen.add(key)
                idx.signal_finding_edges.append(
                    SignalFindingEdge(signal_code=sig_code, finding_code=finding_code)
                )
                signal_to_findings[sig_code].append(finding_code)
                finding_to_signals[finding_code].append(sig_code)

    edges = sorted(
        ((e.signal_code, e.finding_code) for e in idx.signal_finding_edges)
    )
    assert edges == [
        ("SIG_AVOID_AGORA", "F_AGORAPHOBIA"),
        ("SIG_FEAR_AGORAPHOBIC", "F_AGORAPHOBIA"),
    ]
    assert finding_to_signals["F_AGORAPHOBIA"] == [
        "SIG_AVOID_AGORA",
        "SIG_FEAR_AGORAPHOBIC",
    ]
