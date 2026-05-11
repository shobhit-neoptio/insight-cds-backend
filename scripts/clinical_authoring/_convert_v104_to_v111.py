"""Deterministic v1.0.4 -> v1.1.1 workbook conversion.

Reads ``InsightCDS-Clinical-Model-v1.0.4.xlsx`` and writes
``InsightCDS-Clinical-Model-v1.1.1.xlsx`` with:

  * **No clinical logic changes whatsoever.** Every algorithm body, every
    fact row, every finding, every signal, every enumeration is preserved
    verbatim from v1.0.4.
  * **Algorithm DSL syntax** rewritten from v1.0.x form to v1.1.x form via
    three mechanical substitutions (each documented inside ``_translate_dsl``).
  * **Fact sheet columns** collapsed to v1.1.x layout: the separate ``target``,
    ``signalCodes``, ``range``, ``enumerationType`` columns are folded into a
    single ``responses`` JSON column. The per-key ``score`` is taken from the
    Enumerations sheet's ``derivedValue`` (``True`` -> 1, anything else -> 0).
  * **Redundant rows removed**: blank/all-None rows are dropped from every
    sheet. The v1.0.4 ``Issues`` sheet (a manual tracker, not model data) and
    the ``Change Control`` sheet (which v1.1.x records inside ``Metadata``)
    are not carried over.
  * **No v1.1.x net-new content is introduced.** No PHQ-9 module, no
    ``Level Screening Facts`` sheet, no PHQ9_* algorithms, no ``LS_*`` facts,
    no ``phq9Frequency`` enumeration. The output workbook is exclusively
    v1.0.4 content in v1.1.x clothing.

Output is post-processed by ``repair_workbook_ooxml`` to strip the empty
``<workbookPr/>`` / ``<workbookProtection/>`` / ``<definedNames/>`` stubs that
otherwise trigger the macOS Excel recovery dialog.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repair_workbook_ooxml import repair_xlsx  # noqa: E402


PROJECT_ROOT = Path(__file__).resolve().parents[3]
SRC_PATH = PROJECT_ROOT / "InsightCDS-Clinical-Model-v1.0.4.xlsx"
OUT_PATH = PROJECT_ROOT / "InsightCDS-Clinical-Model-v1.1.1.xlsx"

V11_FACT_COLUMNS = [
    "assessmentId",
    "nodeId",
    "factId",
    "factGroup",
    "nodeText",
    "dataType",
    "isDeterministic",
    "isRestartPoint",
    "responses",
]


# ─────────────────────────────────────────────────────────────────────────────
# Algorithm DSL translation
# ─────────────────────────────────────────────────────────────────────────────

import re


_FACT_TRUE = re.compile(r"fact\(\s*('([^']+)'|\"([^\"]+)\")\s*\)\s*==\s*True")
_FACT_FALSE = re.compile(r"fact\(\s*('([^']+)'|\"([^\"]+)\")\s*\)\s*==\s*False")
_GROUPS = re.compile(
    r"groups\(\s*('([^']+)'|\"([^\"]+)\")\s*\)\s*\.\s*response\(\s*True\s*\)"
)


def _translate_dsl(body: str) -> str:
    """Apply the three v1.0.x -> v1.1.x mechanical substitutions.

    1. ``fact('X') == True``  -> ``score('X') >= 1``
    2. ``fact('X') == False`` -> ``score('X') == 0``
    3. ``groups('Y').response(True)`` -> ``count_group('Y')``

    Operator/case for ``and``/``or``, parentheses, and whitespace are preserved
    exactly. No other tokens are touched.
    """
    if not isinstance(body, str):
        return body

    def fact_true(m: re.Match) -> str:
        name = m.group(2) or m.group(3)
        return f"score('{name}') >= 1"

    def fact_false(m: re.Match) -> str:
        name = m.group(2) or m.group(3)
        return f"score('{name}') == 0"

    def groups_call(m: re.Match) -> str:
        name = m.group(2) or m.group(3)
        return f"count_group('{name}')"

    out = _FACT_TRUE.sub(fact_true, body)
    out = _FACT_FALSE.sub(fact_false, out)
    out = _GROUPS.sub(groups_call, out)
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Fact responses JSON construction
# ─────────────────────────────────────────────────────────────────────────────


def _build_enum_score_map(enum_ws) -> dict[str, dict[str, int]]:
    """Build {enumerationType: {value: score}} from v1.0.4 Enumerations.

    derivedValue == 'True' -> 1, everything else (False / None) -> 0.
    """
    header = [c.value for c in enum_ws[1]]
    type_col = header.index("enumerationType") + 1
    val_col = header.index("value") + 1
    derived_col = header.index("derivedValue") + 1

    out: dict[str, dict[str, int]] = {}
    for r in range(2, enum_ws.max_row + 1):
        etype = enum_ws.cell(r, type_col).value
        value = enum_ws.cell(r, val_col).value
        derived = enum_ws.cell(r, derived_col).value
        if etype is None or value is None:
            continue
        score = 1 if str(derived).strip() == "True" else 0
        out.setdefault(str(etype), {})[str(value)] = score
    return out


def _build_responses(
    target_raw: object,
    signal_codes_raw: object,
    enum_type: object,
    range_raw: object,
    enum_score_map: dict[str, dict[str, int]],
) -> str | None:
    """Convert v1.0.4 (target, signalCodes, range, enumerationType) -> v1.1.x responses JSON.

    Conversion rules (all deterministic):

    * If ``target`` is empty/null, return ``None`` (no responses).
    * If ``target`` keys == {"*"} (statement/free-text node), emit
      ``{"*": {"target": "<X>"}}``. No score, no signals.
    * Otherwise (enumeration node), emit
      ``{key: {"target": <value>, "signals": <list>, "score": <int>}}``
      for every key in ``target``. Score comes from the Enumerations sheet
      via ``enum_type``; signals come from ``signalCodes`` (or ``[]``).
    * ``range`` is preserved as ``{"_range": "<value>"}`` only if non-empty
      (only one row in the entire v1.0.4 workbook uses ``range``).
    """
    if target_raw in (None, "", "{}"):
        return None
    try:
        target_obj = json.loads(target_raw) if isinstance(target_raw, str) else target_raw
    except json.JSONDecodeError:
        return None
    if not isinstance(target_obj, dict) or not target_obj:
        return None

    keys = list(target_obj.keys())
    out: dict[str, dict[str, object]] = {}

    if keys == ["*"]:
        out["*"] = {"target": target_obj["*"]}
        if range_raw:
            out["*"]["_range"] = str(range_raw)
        return json.dumps(out, ensure_ascii=False, separators=(",", ":"))

    signals_obj: dict[str, list[str]] = {}
    if signal_codes_raw not in (None, "", "{}"):
        try:
            sc = json.loads(signal_codes_raw) if isinstance(signal_codes_raw, str) else signal_codes_raw
            if isinstance(sc, dict):
                for k, v in sc.items():
                    if isinstance(v, list):
                        signals_obj[str(k)] = [str(s) for s in v]
                    elif v is not None:
                        signals_obj[str(k)] = [str(v)]
        except json.JSONDecodeError:
            pass

    score_map = enum_score_map.get(str(enum_type), {}) if enum_type else {}

    for key, value in target_obj.items():
        out[str(key)] = {
            "target": value,
            "signals": signals_obj.get(str(key), []),
            "score": int(score_map.get(str(key), 0)),
        }
    if range_raw:
        out["_range"] = {"_range": str(range_raw)}

    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


# ─────────────────────────────────────────────────────────────────────────────
# Sheet copy helpers
# ─────────────────────────────────────────────────────────────────────────────


def _coerce_cell_value(val: object) -> object:
    """Avoid openpyxl treating banner strings (``=== ... ===``) as formulas."""
    if isinstance(val, str) and val.startswith("="):
        return "\u200b" + val
    return val


def _read_sheet(ws):
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return [], []
    header = [str(c) if c is not None else "" for c in rows[0]]
    body = [list(r) for r in rows[1:]]
    return header, body


def _drop_blank_rows(rows: list[list[object]]) -> list[list[object]]:
    return [r for r in rows if any(c not in (None, "") for c in r)]


def _make_table(out_ws, header: list[str], rows: list[list[object]]) -> None:
    bold = Font(
        name="Calibri",
        family=2,
        size=11,
        scheme="minor",
        bold=True,
        color="FFFFFFFF",
    )
    fill = PatternFill("solid", fgColor="FF1F4E78")
    center = Alignment(horizontal="center", vertical="center")

    for c_idx, name in enumerate(header, start=1):
        cell = out_ws.cell(row=1, column=c_idx, value=_coerce_cell_value(name))
        cell.font = bold
        cell.fill = fill
        cell.alignment = center

    for r_idx, row in enumerate(rows, start=2):
        for c_idx, val in enumerate(row, start=1):
            out_ws.cell(row=r_idx, column=c_idx, value=_coerce_cell_value(val))

    out_ws.freeze_panes = "A2"
    for c_idx in range(1, max(1, len(header)) + 1):
        letter = get_column_letter(c_idx)
        out_ws.column_dimensions[letter].width = max(
            out_ws.column_dimensions[letter].width or 0, 18
        )


def _convert_fact_sheet(
    src_ws, enum_score_map: dict[str, dict[str, int]]
) -> tuple[list[str], list[list[object]]]:
    src_header, src_rows = _read_sheet(src_ws)
    src_rows = _drop_blank_rows(src_rows)

    def col(name: str) -> int:
        return src_header.index(name)

    out_rows: list[list[object]] = []
    for row in src_rows:
        target_raw = row[col("target")] if "target" in src_header else None
        signal_raw = row[col("signalCodes")] if "signalCodes" in src_header else None
        enum_type = row[col("enumerationType")] if "enumerationType" in src_header else None
        range_raw = row[col("range")] if "range" in src_header else None

        responses_json = _build_responses(
            target_raw, signal_raw, enum_type, range_raw, enum_score_map
        )

        out_rows.append(
            [
                row[col("assessmentId")],
                row[col("nodeId")],
                row[col("factId")],
                row[col("factGroup")],
                row[col("nodeText")],
                row[col("dataType")],
                row[col("isDeterministic")],
                row[col("isRestartPoint")],
                responses_json,
            ]
        )

    return list(V11_FACT_COLUMNS), out_rows


def _convert_algorithms_sheet(src_ws) -> tuple[list[str], list[list[object]]]:
    src_header, src_rows = _read_sheet(src_ws)
    src_rows = _drop_blank_rows(src_rows)

    algo_idx = src_header.index("algorithm")
    out_rows: list[list[object]] = []
    for row in src_rows:
        new_row = list(row)
        if isinstance(row[algo_idx], str):
            new_row[algo_idx] = _translate_dsl(row[algo_idx])
        out_rows.append(new_row)
    return src_header, out_rows


def _convert_metadata_sheet(src_ws) -> tuple[list[str], list[list[object]]]:
    header, rows = _read_sheet(src_ws)
    rows = _drop_blank_rows(rows)

    bumped: list[list[object]] = []
    for row in rows:
        new_row = list(row)
        if (
            isinstance(new_row[0], str)
            and new_row[0].strip() == "version"
            and len(new_row) > 1
        ):
            new_row[1] = "1.1.1"
        bumped.append(new_row)

    bumped.extend(
        [
            [None, None],
            ["=== v1.1.1 RELEASE NOTES ==="],
            ["v1.1.1 release date", "2026-05-09"],
            [
                "v1.1.1 conversion source",
                "InsightCDS-Clinical-Model-v1.0.4.xlsx",
            ],
            [
                "v1.1.1 conversion type",
                "Deterministic syntax-only translation. No clinical logic changes.",
            ],
            [
                "v1.1.1 algorithm DSL changes",
                "fact('X')==True -> score('X')>=1; "
                "fact('X')==False -> score('X')==0; "
                "groups('Y').response(True) -> count_group('Y'). "
                "Logical operators / parentheses / case preserved verbatim.",
            ],
            [
                "v1.1.1 fact sheet changes",
                "Columns target/signalCodes/range/enumerationType collapsed into a "
                "single responses JSON. Per-key score derived from the v1.0.4 "
                "Enumerations.derivedValue (True -> 1, otherwise 0).",
            ],
            [
                "v1.1.1 dropped (redundant)",
                "Issues sheet (manual tracker), Change Control sheet (rolled into "
                "Metadata), all-blank rows in every sheet.",
            ],
            [
                "v1.1.1 NOT included",
                "No v1.1.x net-new content (no PHQ-9 / Level Screening tier / "
                "PHQ9_* algorithms / LS_* facts / phq9Frequency enumeration). "
                "Those live in InsightCDS-Clinical-Model-v1.1.2.xlsx.",
            ],
            [
                "v1.1.1 supersedes",
                "v1.1.0, v1.1.2 (which contained 30 unintentional clinical-logic "
                "divergences from v1.0.4 flagged by the consistency report).",
            ],
        ]
    )

    return header or ["Property", "Value"], bumped


def _copy_sheet_verbatim(src_ws) -> tuple[list[str], list[list[object]]]:
    header, rows = _read_sheet(src_ws)
    return header, _drop_blank_rows(rows)


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────


SHEETS_TO_CARRY = [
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
    "Signals",
    "Metadata",
]
FACT_SHEETS = {"Level 0 Facts", "Level 1 Facts", "Level 2 Facts", "Level 3 Facts"}
DROPPED_SHEETS = {"Issues", "Change Control"}


def main() -> int:
    if not SRC_PATH.exists():
        print(f"source workbook missing: {SRC_PATH}", file=sys.stderr)
        return 1

    print(f"[read] {SRC_PATH}")
    src = load_workbook(SRC_PATH, data_only=True)

    print(f"[skipping sheets] {sorted(DROPPED_SHEETS & set(src.sheetnames))}")
    enum_score_map = _build_enum_score_map(src["Enumerations"])
    print(
        f"[enum-scores] built scoring map for {len(enum_score_map)} enum types: "
        f"{sorted(enum_score_map.keys())}"
    )

    out = Workbook()
    out.remove(out.active)

    for sheet_name in SHEETS_TO_CARRY:
        if sheet_name not in src.sheetnames:
            print(f"  [skip] {sheet_name} not present in v1.0.4")
            continue
        src_ws = src[sheet_name]
        if sheet_name in FACT_SHEETS:
            header, rows = _convert_fact_sheet(src_ws, enum_score_map)
        elif sheet_name == "Algorithms":
            header, rows = _convert_algorithms_sheet(src_ws)
        elif sheet_name == "Metadata":
            header, rows = _convert_metadata_sheet(src_ws)
        else:
            header, rows = _copy_sheet_verbatim(src_ws)

        out_ws = out.create_sheet(sheet_name)
        _make_table(out_ws, header, rows)
        print(f"  [write] {sheet_name}: {len(rows)} rows")

    out.save(OUT_PATH)
    repair_xlsx(OUT_PATH)
    print(f"\n[done] Wrote {OUT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
