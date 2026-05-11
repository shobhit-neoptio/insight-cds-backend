"""Unit tests for the v1.1.0 responses-driven DAG walker.

Each question_graph node carries a single ``responses`` JSONB map that
encodes target routing, fired signals and per-answer score in one place.
"""

from __future__ import annotations

from neoptio.modules.assessment.domain.dag_walker import (
    _canonical_answer_value,
    resolve_next_node,
    score_for_answer,
    signals_for_answer,
)


YESNO_ENUM = [
    {"value": "Yes", "derived_value": "True"},
    {"value": "No", "derived_value": "False"},
]


FREQUENCY_ENUM = [
    {"value": "Not at all", "derived_value": ""},
    {"value": "Several days", "derived_value": ""},
    {"value": "More than half the days", "derived_value": ""},
    {"value": "Nearly every day", "derived_value": ""},
]


def _entry(target: str = "", *, signals: list[str] | None = None, score: int = 0) -> dict:
    return {
        "target": target,
        "signals": signals or [],
        "score": score,
    }


def _node(node_id: str, responses=None, enum_type: str | None = "yesNo") -> dict:
    return {
        "node_id": node_id,
        "fact_id": f"f_{node_id.lower()}",
        "node_text": f"Q {node_id}",
        "data_type": "enumeration",
        "enumeration_type": enum_type,
        "responses": responses or {},
    }


def test_resolve_next_node_routes_via_keyed_responses():
    graph = [
        _node(
            "Q1",
            responses={
                "Yes": _entry("Q3", score=1),
                "No": _entry("Q2", score=0),
            },
        ),
        _node("Q2"),
        _node("Q3"),
    ]
    enums = {"yesNo": YESNO_ENUM}
    assert resolve_next_node(graph[0], "Yes", graph, enums) == "Q3"
    assert resolve_next_node(graph[0], "No", graph, enums) == "Q2"


def test_resolve_next_node_resolves_via_derived_value():
    graph = [
        _node(
            "Q1",
            responses={
                "Yes": _entry("Q2", score=1),
                "No": _entry("EXIT", score=0),
            },
        ),
        _node("Q2"),
    ]
    enums = {"yesNo": YESNO_ENUM}
    assert resolve_next_node(graph[0], "True", graph, enums) == "Q2"
    assert resolve_next_node(graph[0], "False", graph, enums) == "EXIT"


def test_resolve_next_node_case_insensitive_fallback():
    graph = [
        _node(
            "Q1",
            responses={
                "Yes": _entry("Q2"),
                "No": _entry("EXIT"),
            },
        ),
        _node("Q2"),
    ]
    enums = {"yesNo": YESNO_ENUM}
    assert resolve_next_node(graph[0], "yes", graph, enums) == "Q2"
    assert resolve_next_node(graph[0], "NO", graph, enums) == "EXIT"


def test_resolve_next_node_exit_branch():
    graph = [
        _node(
            "Q1",
            responses={
                "Yes": _entry("EXIT"),
                "No": _entry("Q2"),
            },
        ),
        _node("Q2"),
    ]
    assert resolve_next_node(graph[0], "Yes", graph, {"yesNo": YESNO_ENUM}) == "EXIT"


def test_resolve_next_node_unmapped_answer_falls_through_to_sequential():
    graph = [
        _node("Q1", responses={"Yes": _entry("Q3")}, enum_type="yesNo"),
        _node("Q2"),
        _node("Q3"),
    ]
    assert resolve_next_node(graph[0], "No", graph, {"yesNo": YESNO_ENUM}) == "Q2"


def test_resolve_next_node_empty_responses_uses_sequential():
    graph = [_node("Q1", responses=None), _node("Q2")]
    assert resolve_next_node(graph[0], "Yes", graph, {"yesNo": YESNO_ENUM}) == "Q2"


def test_resolve_next_node_wildcard_routes_non_enum_continue():
    statement = {
        "node_id": "S1",
        "data_type": "statement",
        "enumeration_type": None,
        "responses": {"*": _entry("Q2")},
    }
    graph = [statement, _node("Q2")]
    assert resolve_next_node(statement, "continue", graph, {}) == "Q2"
    assert resolve_next_node(statement, "", graph, {}) == "Q2"


def test_resolve_next_node_wildcard_supports_exit():
    terminal = {
        "node_id": "T1",
        "data_type": "statement",
        "enumeration_type": None,
        "responses": {"*": _entry("EXIT")},
    }
    graph = [terminal, _node("Q2")]
    assert resolve_next_node(terminal, "continue", graph, {}) == "EXIT"


def test_resolve_next_node_enum_match_wins_over_wildcard():
    node = _node(
        "Q1",
        responses={
            "Yes": _entry("Q3"),
            "*": _entry("Q2"),
        },
    )
    graph = [node, _node("Q2"), _node("Q3")]
    assert resolve_next_node(node, "Yes", graph, {"yesNo": YESNO_ENUM}) == "Q3"


def test_resolve_next_node_handles_multi_value_frequency():
    graph = [
        _node(
            "Q1",
            responses={
                "Not at all": _entry("Q2", score=0),
                "Several days": _entry("Q2", score=1),
                "More than half the days": _entry("Q3", score=2),
                "Nearly every day": _entry("Q3", score=3),
            },
            enum_type="frequency",
        ),
        _node("Q2"),
        _node("Q3"),
    ]
    enums = {"frequency": FREQUENCY_ENUM}
    assert resolve_next_node(graph[0], "Not at all", graph, enums) == "Q2"
    assert resolve_next_node(graph[0], "Nearly every day", graph, enums) == "Q3"


def test_score_for_answer_returns_authored_value():
    node = _node(
        "Q1",
        responses={
            "Not at all": _entry("Q2", score=0),
            "Nearly every day": _entry("Q3", score=3),
        },
        enum_type="frequency",
    )
    enums = {"frequency": FREQUENCY_ENUM}
    assert score_for_answer(node, "Not at all", enums) == 0
    assert score_for_answer(node, "Nearly every day", enums) == 3
    # Unmapped answer -> 0
    assert score_for_answer(node, "Several days", enums) == 0


def test_signals_for_answer_returns_per_answer_codes():
    node = _node(
        "Q1",
        responses={
            "Yes": _entry("Q2", signals=["SIG_FOO", "SIG_BAR"], score=1),
            "No": _entry("EXIT", score=0),
        },
    )
    enums = {"yesNo": YESNO_ENUM}
    assert signals_for_answer(node, "Yes", enums) == ["SIG_FOO", "SIG_BAR"]
    assert signals_for_answer(node, "No", enums) == []


# ── Canonicalization ────────────────────────────────────────────────────────


def test_canonical_answer_value_picks_value_then_derived():
    enums = {"yesNo": YESNO_ENUM}
    assert _canonical_answer_value("Yes", "yesNo", enums) == "Yes"
    assert _canonical_answer_value("yes", "yesNo", enums) == "Yes"
    assert _canonical_answer_value("True", "yesNo", enums) == "Yes"


def test_canonical_answer_value_unknown_enum_returns_raw():
    assert _canonical_answer_value("Whatever", "missingEnum", {}) == "Whatever"
    assert _canonical_answer_value(None, "yesNo", {"yesNo": YESNO_ENUM}) is None
