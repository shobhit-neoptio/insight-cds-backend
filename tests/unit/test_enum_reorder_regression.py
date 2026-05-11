"""Regression: enum value reordering must not change DAG semantics.

Pre-cutover the workbook stored ``target`` as a positional CSV (``Q3,Q2``)
keyed by the order of enum rows. Swapping the seq of ``Yes``/``No`` in the
Enumerations sheet would silently invert the entire question graph.

In v1.1.0 the routing destination is keyed by the canonical enum *value*
inside each node's ``responses`` JSONB — so reordering the enum rows
leaves traversal unchanged. These tests pin that property at the runtime
``resolve_next_node`` level.
"""

from __future__ import annotations

from neoptio.modules.assessment.domain.dag_walker import resolve_next_node


def _yes_first_enum() -> dict[str, list[dict]]:
    return {
        "yesNo": [
            {"value": "Yes", "derived_value": "True"},
            {"value": "No", "derived_value": "False"},
        ]
    }


def _no_first_enum() -> dict[str, list[dict]]:
    return {
        "yesNo": [
            {"value": "No", "derived_value": "False"},
            {"value": "Yes", "derived_value": "True"},
        ]
    }


def _graph_with_keyed_responses() -> list[dict]:
    return [
        {
            "node_id": "Q1",
            "data_type": "enumeration",
            "enumeration_type": "yesNo",
            "responses": {
                "Yes": {"target": "Q3", "signals": [], "score": 1},
                "No":  {"target": "Q2", "signals": [], "score": 0},
            },
        },
        {"node_id": "Q2", "data_type": "enumeration", "enumeration_type": "yesNo", "responses": {}},
        {"node_id": "Q3", "data_type": "enumeration", "enumeration_type": "yesNo", "responses": {}},
    ]


def test_yes_path_stable_under_enum_reorder():
    g = _graph_with_keyed_responses()
    assert resolve_next_node(g[0], "Yes", g, _yes_first_enum()) == "Q3"
    assert resolve_next_node(g[0], "Yes", g, _no_first_enum()) == "Q3"


def test_no_path_stable_under_enum_reorder():
    g = _graph_with_keyed_responses()
    assert resolve_next_node(g[0], "No", g, _yes_first_enum()) == "Q2"
    assert resolve_next_node(g[0], "No", g, _no_first_enum()) == "Q2"


def test_derived_value_path_stable_under_enum_reorder():
    """The walker resolves ``"True"`` / ``"False"`` via the enumeration table's
    ``derived_value`` column; this still works when the enumeration rows are
    reordered."""
    g = _graph_with_keyed_responses()
    assert resolve_next_node(g[0], "True", g, _yes_first_enum()) == "Q3"
    assert resolve_next_node(g[0], "True", g, _no_first_enum()) == "Q3"
    assert resolve_next_node(g[0], "False", g, _yes_first_enum()) == "Q2"
    assert resolve_next_node(g[0], "False", g, _no_first_enum()) == "Q2"
