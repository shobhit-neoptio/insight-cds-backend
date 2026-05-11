"""Excel workbook parser — clinical-model v1.1.0.

Parses a v1.1.0 workbook into typed dicts. The v1.0.5 split between
``target`` / ``signalCodes`` / per-row ``derivedValue`` is gone; every Facts
row now carries a single ``responses`` JSONB column that bundles target
routing, fired signals and the integer score per answer.

Facts sheets may omit ``enumerationType``: it is inferred from each row's
``responses`` keys against the Enumerations sheet (tightest match by enum
size; case-sensitive match first, then case-insensitive fit). Authors may
still supply the column; it is validated against those keys.

The parser is strict: any malformed cell raises ``ExcelParseError`` with
``sheet!nodeId`` context so authors get a precise pointer to the bad row.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet


REQUIRED_SHEETS = [
    "Modules",
    "Assessments",
    "Level 0 Facts",
    "Level 1 Facts",
    "Level 2 Facts",
    "Level 3 Facts",
    "Enumerations",
    "Algorithms",
    "Findings",
    "Findings Relationships",
    "Metadata",
]

OPTIONAL_SHEETS = ["Signals", "Level Screening Facts"]


# Sheet name \u2192 canonical level label written onto each fact row as
# ``_level``. Authors who add new tiers (eg ``coaching``) only need to
# extend this map and add a parallel sheet \u2014 no other parser changes.
LEVEL_FACT_SHEETS: dict[str, str] = {
    "Level 0 Facts": "L0",
    "Level 1 Facts": "L1",
    "Level 2 Facts": "L2",
    "Level 3 Facts": "L3",
    "Level Screening Facts": "screening",
}

_FACT_REQUIRED_COLS = [
    "assessmentId", "nodeId", "factId", "nodeText", "dataType", "responses",
]

REQUIRED_COLUMNS: dict[str, list[str]] = {
    "Modules": ["moduleCode", "name"],
    "Assessments": ["level", "assessmentCode", "moduleCode", "name"],
    "Level 0 Facts": _FACT_REQUIRED_COLS,
    "Level 1 Facts": _FACT_REQUIRED_COLS,
    "Level 2 Facts": _FACT_REQUIRED_COLS,
    "Level 3 Facts": _FACT_REQUIRED_COLS,
    "Level Screening Facts": _FACT_REQUIRED_COLS,
    "Enumerations": ["enumerationType", "seq", "value"],
    "Algorithms": ["algorithmId", "event", "algorithm"],
    "Findings": ["findingCode", "name"],
    "Findings Relationships": [
        "sourceFindingCode",
        "targetFindingCode",
        "sequence",
        "relationshipTypeCode",
    ],
    "Signals": ["signalCode", "label", "domain"],
}

RESPONSES_COLUMN = "responses"


@dataclass
class ParsedModel:
    """Container for all data parsed from the workbook."""

    metadata: dict[str, str] = field(default_factory=dict)
    modules: list[dict[str, Any]] = field(default_factory=list)
    assessments: list[dict[str, Any]] = field(default_factory=list)
    facts: list[dict[str, Any]] = field(default_factory=list)
    enumerations: list[dict[str, Any]] = field(default_factory=list)
    algorithms: list[dict[str, Any]] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    finding_relationships: list[dict[str, Any]] = field(default_factory=list)
    signals: list[dict[str, Any]] = field(default_factory=list)

    fact_id_set: set[str] = field(default_factory=set)
    fact_group_set: set[str] = field(default_factory=set)
    enumeration_type_set: set[str] = field(default_factory=set)
    assessment_code_set: set[str] = field(default_factory=set)
    module_code_set: set[str] = field(default_factory=set)
    finding_code_set: set[str] = field(default_factory=set)
    signal_code_set: set[str] = field(default_factory=set)
    node_id_set: set[str] = field(default_factory=set)


class ExcelParseError(Exception):
    """Raised for structural validation failures during parsing."""


def parse_workbook(file_bytes: bytes) -> ParsedModel:
    """Parse a workbook into a ParsedModel.

    Performs Stage 1 structural validation:
      - required sheets are present
      - required columns exist in each required sheet
    """
    wb = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    try:
        return _parse(wb)
    finally:
        wb.close()


def _parse(wb: Any) -> ParsedModel:
    sheet_names = set(wb.sheetnames)

    missing = [s for s in REQUIRED_SHEETS if s not in sheet_names]
    if missing:
        raise ExcelParseError(f"Missing required sheets: {', '.join(missing)}")

    for sheet, required_cols in REQUIRED_COLUMNS.items():
        if sheet in OPTIONAL_SHEETS and sheet not in sheet_names:
            continue
        ws = wb[sheet]
        first_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
        actual = {str(h).strip() for h in first_row if h}
        bad = [c for c in required_cols if c not in actual]
        if bad:
            raise ExcelParseError(
                f"Sheet '{sheet}' missing required columns: {', '.join(bad)}"
            )

    model = ParsedModel()

    model.metadata = _parse_metadata(wb["Metadata"])
    model.modules = _read_sheet(wb["Modules"])
    model.assessments = _read_sheet(wb["Assessments"])
    model.enumerations = _read_sheet(wb["Enumerations"])
    model.algorithms = _read_sheet(wb["Algorithms"])
    model.findings = _read_sheet(wb["Findings"])
    model.finding_relationships = _read_sheet(wb["Findings Relationships"])

    for sheet_name, level_label in LEVEL_FACT_SHEETS.items():
        if sheet_name not in sheet_names:
            continue
        rows = _read_sheet(wb[sheet_name])
        for fact in rows:
            fact["_level"] = level_label
            fact["_sheet"] = sheet_name
            node_id = str(fact.get("nodeId") or "").strip() or "<unknown>"
            fact["responses"] = _parse_responses_cell(
                fact.get(RESPONSES_COLUMN),
                sheet=sheet_name,
                node_id=node_id,
            )
        model.facts.extend(rows)

    if "Signals" in sheet_names:
        model.signals = _read_sheet(wb["Signals"])

    _infer_fact_enumeration_types(model)
    _collect_reference_sets(model)
    return model


def _keys_fit_enum_case_insensitive(keys: set[str], vals: set[str]) -> bool:
    """True when every key matches some enum ``value`` ignoring case."""
    lower_vals = {str(v).strip().lower() for v in vals if str(v).strip()}
    for k in keys:
        if str(k).strip().lower() not in lower_vals:
            return False
    return True


def _enumeration_value_sets(model: ParsedModel) -> dict[str, set[str]]:
    """Union of authored enum values per enumerationType (all language rows)."""
    out: dict[str, set[str]] = defaultdict(set)
    for row in model.enumerations:
        et = str(row.get("enumerationType") or "").strip()
        if not et:
            continue
        v = row.get("value")
        if v is None:
            continue
        vs = str(v).strip()
        if vs:
            out[et].add(vs)
    return dict(out)


def _infer_fact_enumeration_types(model: ParsedModel) -> None:
    """Fill omitted enumerationType on enumeration facts using responses keys.

    Workbooks may omit the enumerationType column when each node's ``responses``
    keys identify the tightest matching enumeration (minimum cardinality among
    types that contain every key). Explicit enumerationType, when present, is
    validated against those keys and left unchanged.
    """
    value_sets = _enumeration_value_sets(model)
    if not value_sets:
        return

    for fact in model.facts:
        dt = str(fact.get("dataType") or "").strip().lower()
        if dt != "enumeration":
            continue

        responses = fact.get("responses") or {}
        keys = {
            str(k).strip()
            for k in responses.keys()
            if k != "*" and str(k).strip()
        }
        existing = str(fact.get("enumerationType") or "").strip()

        if existing:
            valid = value_sets.get(existing)
            if keys and valid is not None and not keys <= valid:
                nid = str(fact.get("nodeId") or "").strip() or "<unknown>"
                sheet = str(fact.get("_sheet") or "Facts")
                raise ExcelParseError(
                    f"{sheet}!{nid}: enumerationType {existing!r} does not "
                    f"contain all response keys {sorted(keys)!r}"
                )
            continue

        if not keys:
            continue

        candidates = [et for et, vals in value_sets.items() if keys <= vals]
        if not candidates:
            candidates = [
                et
                for et, vals in value_sets.items()
                if _keys_fit_enum_case_insensitive(keys, vals)
            ]
        if not candidates:
            continue

        min_sz = min(len(value_sets[c]) for c in candidates)
        best = [c for c in candidates if len(value_sets[c]) == min_sz]
        if len(best) != 1:
            nid = str(fact.get("nodeId") or "").strip() or "<unknown>"
            sheet = str(fact.get("_sheet") or "Facts")
            raise ExcelParseError(
                f"{sheet}!{nid}: enumerationType is ambiguous for keys "
                f"{sorted(keys)!r}; tied candidates: {sorted(best)}"
            )
        fact["enumerationType"] = best[0]


def _read_sheet(ws: Worksheet) -> list[dict[str, Any]]:
    """Read a worksheet into a list of dicts keyed by header column names."""
    rows_iter = ws.iter_rows(values_only=True)
    try:
        header_row = next(rows_iter)
    except StopIteration:
        return []
    headers = [
        str(h).strip() if h else f"_col_{i}"
        for i, h in enumerate(header_row)
    ]
    out: list[dict[str, Any]] = []
    for row in rows_iter:
        rec = {headers[i]: row[i] for i in range(min(len(headers), len(row)))}
        if all(v is None for v in rec.values()):
            continue
        out.append(rec)
    return out


def _parse_metadata(ws: Worksheet) -> dict[str, str]:
    meta: dict[str, str] = {}
    for row in ws.iter_rows(values_only=True):
        if row[0] and row[1] and not str(row[0]).startswith("==="):
            meta[str(row[0]).strip()] = str(row[1]).strip()
    return meta


def _parse_responses_cell(
    raw: Any, *, sheet: str, node_id: str
) -> dict[str, dict[str, Any]]:
    """Parse the v1.1.0 ``responses`` JSONB cell.

    Expected shape::

        { "<answer value>": {"target": str, "signals": [str, ...], "score": int}, ... }

    or for non-enumeration nodes::

        { "*": {"target": str} }

    Empty cells are tolerated only on rows that have no patient answers
    (e.g. statements with implicit sequential routing); the validator
    decides whether that's acceptable for the row's data_type.
    """
    if raw is None:
        return {}
    if isinstance(raw, dict):
        parsed = raw
    else:
        text = str(raw).strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ExcelParseError(
                f"{sheet}!{node_id} responses: cell is not valid JSON: {exc.msg}"
            ) from exc
    if not isinstance(parsed, dict):
        raise ExcelParseError(
            f"{sheet}!{node_id} responses: expected a JSON object, got "
            f"{type(parsed).__name__}"
        )

    out: dict[str, dict[str, Any]] = {}
    for k, body in parsed.items():
        if not isinstance(k, str) or not k.strip():
            raise ExcelParseError(
                f"{sheet}!{node_id} responses: keys must be non-empty strings; "
                f"got {k!r}"
            )
        if not isinstance(body, dict):
            raise ExcelParseError(
                f"{sheet}!{node_id} responses['{k}']: expected an object with "
                f"'target' / 'signals' / 'score', got {type(body).__name__}"
            )

        target = body.get("target", "")
        if target is not None and not isinstance(target, str):
            raise ExcelParseError(
                f"{sheet}!{node_id} responses['{k}'].target must be a string"
            )

        signals_raw = body.get("signals", [])
        if signals_raw is None:
            signals: list[str] = []
        elif not isinstance(signals_raw, list) or not all(
            isinstance(c, str) for c in signals_raw
        ):
            raise ExcelParseError(
                f"{sheet}!{node_id} responses['{k}'].signals must be a list "
                f"of signal-code strings"
            )
        else:
            seen: set[str] = set()
            signals = []
            for c in signals_raw:
                cs = c.strip()
                if cs and cs not in seen:
                    seen.add(cs)
                    signals.append(cs)

        score_raw = body.get("score", 0)
        if score_raw is None:
            score = 0
        else:
            try:
                score = int(score_raw)
            except (TypeError, ValueError) as exc:
                raise ExcelParseError(
                    f"{sheet}!{node_id} responses['{k}'].score must be an "
                    f"integer, got {score_raw!r}"
                ) from exc

        out[k.strip()] = {
            "target": (target or "").strip(),
            "signals": signals,
            "score": score,
        }
    return out


def _collect_reference_sets(model: ParsedModel) -> None:
    for fact in model.facts:
        fid = fact.get("factId")
        if fid:
            model.fact_id_set.add(str(fid).strip())
        fg = fact.get("factGroup")
        if fg:
            model.fact_group_set.add(str(fg).strip())
        nid = fact.get("nodeId")
        if nid:
            model.node_id_set.add(str(nid).strip())

    for enum_row in model.enumerations:
        et = enum_row.get("enumerationType")
        if et:
            model.enumeration_type_set.add(str(et).strip())

    for assessment in model.assessments:
        ac = assessment.get("assessmentCode")
        if ac:
            model.assessment_code_set.add(str(ac).strip())

    for module in model.modules:
        mc = module.get("moduleCode")
        if mc:
            model.module_code_set.add(str(mc).strip())

    for finding in model.findings:
        fc = finding.get("findingCode")
        if fc:
            model.finding_code_set.add(str(fc).strip())

    for signal_row in model.signals:
        sc = signal_row.get("signalCode")
        if sc:
            model.signal_code_set.add(str(sc).strip())
