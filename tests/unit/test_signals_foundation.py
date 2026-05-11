"""Unit tests for the v1.1.0 signals foundation.

Covers the layers we can exercise without a live Postgres:
  * Excel parser reads the new ``responses`` JSONB cell shape.
  * Model validator stages R1/S1/S2/S3 detect invalid keys, dangling refs,
    and coverage gaps.
  * ``derive_signals`` is deterministic, dedupes across responses, and
    handles per-answer + multi-signal mappings via ``responses[v].signals``.
  * ``_collect_algorithm_node_ids`` extracts ids from v1.1.0 ``expr`` ASTs
    and legacy DSL strings.
"""

from __future__ import annotations

import json
import uuid
from io import BytesIO

import pytest
from openpyxl import Workbook

from neoptio.modules.assessment.application.excel_parser import (
    ExcelParseError,
    parse_workbook,
)
from neoptio.modules.assessment.application.model_validator import (
    SIGNAL_DOMAIN_ENUM,
    validate_model,
)
from neoptio.modules.assessment.application.signal_derivation import (
    _SignalIndex,
    _collect_algorithm_node_ids,
    derive_signals,
)


def _jsonb(value) -> str:
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False)


def _yesno_responses(
    *, yes_target="EXIT", no_target="EXIT", signals_yes=None, signals_no=None
):
    return {
        "Yes": {
            "target": yes_target,
            "signals": signals_yes or [],
            "score": 1,
        },
        "No": {
            "target": no_target,
            "signals": signals_no or [],
            "score": 0,
        },
    }


def _minimal_workbook_bytes(
    *,
    signals_rows=None,
    responses_l3=None,
) -> bytes:
    """Build a minimal v1.1.0-shape workbook for parser/validator tests."""
    wb = Workbook()
    default = wb.active
    wb.remove(default)

    def add_sheet(name: str, header: list, rows: list[list]) -> None:
        ws = wb.create_sheet(name)
        ws.append(header)
        for r in rows:
            ws.append(r)

    add_sheet(
        "Modules",
        ["moduleCode", "name", "isUserAssignable"],
        [["MOD_A", "Mod A", "true"]],
    )
    add_sheet(
        "Assessments",
        ["level", "assessmentCode", "moduleCode", "name", "isUserAssignable"],
        [["3", "L3_TEST", "MOD_A", "Test L3", "true"]],
    )
    facts_header = [
        "assessmentId",
        "nodeId",
        "factId",
        "nodeText",
        "dataType",
        "factGroup",
        "responses",
        "isDeterministic",
    ]
    add_sheet("Level 0 Facts", facts_header, [])
    add_sheet("Level 1 Facts", facts_header, [])
    add_sheet("Level 2 Facts", facts_header, [])
    add_sheet(
        "Level 3 Facts",
        facts_header,
        [
            [
                "L3_TEST",
                "L3_T_Q001",
                "f_l3_t_q001",
                "Mood low?",
                "enumeration",
                "",
                _jsonb(responses_l3),
                "true",
            ]
        ],
    )
    add_sheet(
        "Enumerations",
        ["enumerationType", "languageCode", "seq", "value", "derivedValue", "tags"],
        [
            ["yesNo", "en_CA", 1, "Yes", "True", ""],
            ["yesNo", "en_CA", 2, "No", "False", ""],
            [SIGNAL_DOMAIN_ENUM, "en_CA", 1, "mood", "", ""],
            [SIGNAL_DOMAIN_ENUM, "en_CA", 2, "anxiety", "", ""],
        ],
    )
    add_sheet(
        "Algorithms",
        [
            "algorithmId", "event", "assessmentCode", "findingCode",
            "priority", "algorithm", "changeControl",
        ],
        [["ALG_T", "FINDING", "L3_TEST", "F_TEST", 1,
          "score('f_l3_t_q001') >= 1", ""]],
    )
    add_sheet(
        "Findings",
        ["findingCode", "name", "dsm5TrDisorderName",
         "clientFriendlyName", "icd10Code", "tags"],
        [["F_TEST", "Test finding", "", "", "", ""]],
    )
    add_sheet(
        "Findings Relationships",
        ["sourceFindingCode", "targetFindingCode", "sequence",
         "relationshipTypeCode", "descriptor"],
        [],
    )
    add_sheet("Metadata", ["Property", "Value"], [["Model Name", "test"]])

    if signals_rows is not None:
        add_sheet(
            "Signals",
            ["signalCode", "label", "domain", "description",
             "displayOrder", "replaces", "tags"],
            signals_rows,
        )

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── Parser ───────────────────────────────────────────────────────────────


def test_parser_reads_responses_cell():
    blob = _minimal_workbook_bytes(
        signals_rows=[["SIG_MOOD_LOW", "Mood low", "mood", "", 1, "", ""]],
        responses_l3=_yesno_responses(
            yes_target="L3_T_Q002", no_target="EXIT", signals_yes=["SIG_MOOD_LOW"]
        ),
    )
    parsed = parse_workbook(blob)
    assert "SIG_MOOD_LOW" in parsed.signal_code_set
    fact = parsed.facts[0]
    responses = fact["responses"]
    assert responses["Yes"] == {
        "target": "L3_T_Q002",
        "signals": ["SIG_MOOD_LOW"],
        "score": 1,
    }
    assert responses["No"] == {"target": "EXIT", "signals": [], "score": 0}


def test_parser_rejects_non_object_responses():
    blob = _minimal_workbook_bytes(
        signals_rows=[["SIG_MOOD_LOW", "Mood low", "mood", "", 1, "", ""]],
        responses_l3=[{"Yes": "L3_T_Q002"}],  # not an object
    )
    with pytest.raises(ExcelParseError):
        parse_workbook(blob)


def test_parser_tolerates_workbook_without_signals_sheet():
    blob = _minimal_workbook_bytes(
        signals_rows=None,
        responses_l3=_yesno_responses(yes_target="EXIT"),
    )
    parsed = parse_workbook(blob)
    assert parsed.signals == []
    assert parsed.signal_code_set == set()


# ── Validator: R1 ────────────────────────────────────────────────────────


def test_validator_rejects_response_key_outside_enum():
    blob = _minimal_workbook_bytes(
        signals_rows=[["SIG_MOOD_LOW", "Mood low", "mood", "", 1, "", ""]],
        responses_l3={
            "yes": {"target": "EXIT", "signals": [], "score": 1},  # lowercase
            "No": {"target": "EXIT", "signals": [], "score": 0},
        },
    )
    parsed = parse_workbook(blob)
    result = validate_model(parsed)
    msgs = [e.message for e in result.errors if e.stage == "responses"]
    assert any("'yes' is not a valid value" in m for m in msgs)


def test_validator_warns_when_responses_does_not_cover_all_enum_values():
    blob = _minimal_workbook_bytes(
        signals_rows=[["SIG_MOOD_LOW", "Mood low", "mood", "", 1, "", ""]],
        responses_l3={"Yes": {"target": "EXIT", "signals": ["SIG_MOOD_LOW"], "score": 1}},
    )
    parsed = parse_workbook(blob)
    result = validate_model(parsed)
    warnings = [w.message for w in result.warnings if w.stage == "responses"]
    assert any("does not cover all enum values" in m for m in warnings)


def test_validator_rejects_non_integer_score():
    blob = _minimal_workbook_bytes(
        signals_rows=[["SIG_MOOD_LOW", "Mood low", "mood", "", 1, "", ""]],
        responses_l3={
            "Yes": {"target": "EXIT", "signals": [], "score": "high"},
            "No": {"target": "EXIT", "signals": [], "score": 0},
        },
    )
    with pytest.raises(ExcelParseError):
        parse_workbook(blob)


# ── Validator: S1 ────────────────────────────────────────────────────────


def test_validator_rejects_invalid_signal_code_format():
    blob = _minimal_workbook_bytes(
        signals_rows=[["bad-code", "Bad", "mood", "", 1, "", ""]],
        responses_l3=_yesno_responses(),
    )
    parsed = parse_workbook(blob)
    result = validate_model(parsed)
    msgs = [e.message for e in result.errors if e.stage == "signals"]
    assert any("Invalid signalCode" in m for m in msgs)


def test_validator_rejects_unknown_domain():
    blob = _minimal_workbook_bytes(
        signals_rows=[["SIG_FAKE", "Fake", "not_a_real_domain", "", 1, "", ""]],
        responses_l3=_yesno_responses(),
    )
    parsed = parse_workbook(blob)
    result = validate_model(parsed)
    msgs = [e.message for e in result.errors if e.stage == "signals"]
    assert any("unknown domain" in m for m in msgs)


# ── Validator: S2 ────────────────────────────────────────────────────────


def test_validator_flags_unknown_signal_code_on_question():
    blob = _minimal_workbook_bytes(
        signals_rows=[["SIG_MOOD_LOW", "Mood low", "mood", "", 1, "", ""]],
        responses_l3=_yesno_responses(
            signals_yes=["SIG_MOOD_LOW", "SIG_NOT_DEFINED"]
        ),
    )
    parsed = parse_workbook(blob)
    result = validate_model(parsed)
    msgs = [e.message for e in result.errors if e.stage == "signals"]
    assert any("unknown signal code 'SIG_NOT_DEFINED'" in m for m in msgs)


# ── Validator: S3 ────────────────────────────────────────────────────────


def test_validator_warns_on_unused_signal():
    blob = _minimal_workbook_bytes(
        signals_rows=[
            ["SIG_MOOD_LOW", "Mood low", "mood", "", 1, "", ""],
            ["SIG_UNUSED", "Unused signal", "mood", "", 2, "", ""],
        ],
        responses_l3=_yesno_responses(signals_yes=["SIG_MOOD_LOW"]),
    )
    parsed = parse_workbook(blob)
    result = validate_model(parsed)
    warnings = [w.message for w in result.warnings if w.stage == "signals"]
    assert any("never referenced" in m for m in warnings)


# ── derive_signals ───────────────────────────────────────────────────────


class _StubResponse:
    def __init__(self, node_id: str, value: str) -> None:
        self.node_id = node_id
        self.response_value = value


class _StubSignal:
    def __init__(self, code, label, domain, display_order=None) -> None:
        self.signal_code = code
        self.label = label
        self.domain = domain
        self.description = None
        self.display_order = display_order
        self.replaces = None
        self.tags = None


def _index(*signals: tuple[str, str, str, int]) -> _SignalIndex:
    idx = _SignalIndex(model_version_id=uuid.uuid4())
    for code, label, domain, order in signals:
        idx.signals_by_code[code] = _StubSignal(code, label, domain, order)
    return idx


@pytest.mark.asyncio
async def test_derive_signals_fires_on_match_and_dedupes():
    idx = _index(
        ("SIG_MOOD_LOW", "Mood low", "mood", 1),
        ("SIG_ANX_GEN", "Anxiety", "anxiety", 2),
    )
    idx.expected_by_question["L3_DD_Q001"] = {"Yes": ["SIG_MOOD_LOW"]}
    idx.expected_by_question["L3_DD_Q002"] = {"Yes": ["SIG_MOOD_LOW"]}
    idx.expected_by_question["L3_ANX_Q001"] = {"Yes": ["SIG_ANX_GEN"]}
    idx.questions_by_signal["SIG_MOOD_LOW"] = ["L3_DD_Q001", "L3_DD_Q002"]
    idx.questions_by_signal["SIG_ANX_GEN"] = ["L3_ANX_Q001"]

    responses = [
        _StubResponse("L3_DD_Q001", "Yes"),
        _StubResponse("L3_DD_Q002", "yes"),
        _StubResponse("L3_DD_Q003", "Yes"),
        _StubResponse("L3_ANX_Q001", "No"),
    ]

    out = await derive_signals(
        session=None,
        model_version_id=idx.model_version_id,
        responses=responses,
        index=idx,
    )  # type: ignore[arg-type]
    assert [s.code for s in out] == ["SIG_MOOD_LOW"]
    assert out[0].source_questions == ("L3_DD_Q001", "L3_DD_Q002")


@pytest.mark.asyncio
async def test_derive_signals_returns_empty_for_unconfigured_version():
    idx = _index()
    out = await derive_signals(
        session=None,
        model_version_id=idx.model_version_id,
        responses=[],
        index=idx,
    )  # type: ignore[arg-type]
    assert out == []


@pytest.mark.asyncio
async def test_derive_signals_multi_value_phq9_style():
    idx = _index(("SIG_DEP", "Depressive episode", "mood", 1))
    idx.expected_by_question["L3_PHQ9_Q002"] = {
        "More than half the days": ["SIG_DEP"],
        "Nearly every day": ["SIG_DEP"],
    }
    idx.questions_by_signal["SIG_DEP"] = ["L3_PHQ9_Q002"]

    responses = [_StubResponse("L3_PHQ9_Q002", "Nearly every day")]
    out = await derive_signals(
        session=None,
        model_version_id=idx.model_version_id,
        responses=responses,
        index=idx,
    )  # type: ignore[arg-type]
    assert [s.code for s in out] == ["SIG_DEP"]


@pytest.mark.asyncio
async def test_derive_signals_multi_signal_question_keeps_all():
    idx = _index(
        ("SIG_FEAR_AGORAPHOBIC", "Agoraphobic fear", "anxiety", 1),
        ("SIG_AVOID_AGORA", "Agoraphobic avoidance", "anxiety", 2),
    )
    idx.expected_by_question["L3_ANX_AGORA_Q001"] = {
        "Yes": ["SIG_FEAR_AGORAPHOBIC", "SIG_AVOID_AGORA"],
    }
    idx.questions_by_signal["SIG_FEAR_AGORAPHOBIC"] = ["L3_ANX_AGORA_Q001"]
    idx.questions_by_signal["SIG_AVOID_AGORA"] = ["L3_ANX_AGORA_Q001"]

    responses = [_StubResponse("L3_ANX_AGORA_Q001", "Yes")]
    out = await derive_signals(
        session=None,
        model_version_id=idx.model_version_id,
        responses=responses,
        index=idx,
    )  # type: ignore[arg-type]
    assert sorted(s.code for s in out) == ["SIG_AVOID_AGORA", "SIG_FEAR_AGORAPHOBIC"]


# ── Algorithm id extraction ──────────────────────────────────────────────


def test_collect_node_ids_from_v110_expr_ast():
    algo = {
        "op": "AND",
        "conditions": [
            {
                "type": "expr", "op": "score", "fact_id": "L3_DD_Q001",
                "cmp": "gte", "value": 1,
            },
            {
                "type": "expr", "op": "count_group", "group_id": "MDD_SYMPTOMS",
                "cmp": "gte", "value": 5,
            },
        ],
    }
    ids = _collect_algorithm_node_ids(algo)
    assert {"L3_DD_Q001", "MDD_SYMPTOMS"} <= ids


def test_collect_node_ids_from_v110_dsl_string():
    dsl = "score('f_l3_t_q001') >= 1 AND count_group('grp_x') >= 2"
    ids = _collect_algorithm_node_ids(dsl)
    assert "f_l3_t_q001" in ids
    assert "grp_x" in ids
