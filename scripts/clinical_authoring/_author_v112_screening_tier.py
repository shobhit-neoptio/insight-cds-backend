"""Author v1.1.2 workbook — introduce 'screening' tier and migrate PHQ-9.

Reads ``InsightCDS-Clinical-Model-v1.1.1.xlsx`` and writes
``InsightCDS-Clinical-Model-v1.1.2.xlsx`` with:

  * a new ``Level Screening Facts`` sheet (parallel to Level 0/1/2/3);
  * PHQ-9 nodes relocated from ``Level 2 Facts`` to the new sheet,
    renamed from ``L2_PHQ9_*`` to ``LS_PHQ9_*`` (LS = "Level Screening");
  * the PHQ-9 row in ``Assessments`` rewritten with
    ``level='screening'`` and ``assessmentCode='LS_PHQ9'``;
  * every other ``Assessments.level`` value converted from integer
    (``0``/``1``/``2``/``3``) to its canonical label (``'L0'``/``'L1'``
    /``'L2'``/``'L3'``);
  * the ``algorithm`` body for ``PHQ9_SAFETY_SI`` re-pointed at
    ``LS_PHQ9_Q009``;
  * Metadata sheet: version bumped to ``1.1.2`` with release notes.

The output is rebuilt into a fresh ``openpyxl.Workbook`` (rather than
edited in place) and then post-processed by ``repair_workbook_ooxml``
to strip the empty ``<workbookPr/>`` / ``<workbookProtection/>`` /
``<definedNames/>`` stubs openpyxl always emits on save. Without the
post-process step, macOS Excel flags those stubs as damaged content
and shows the "We found a problem with some content" recovery prompt
on open.
"""
from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repair_workbook_ooxml import repair_xlsx  # noqa: E402


PROJECT_ROOT = Path(__file__).resolve().parents[3]
SRC_PATH = PROJECT_ROOT / "InsightCDS-Clinical-Model-v1.1.1.xlsx"
OUT_PATH = PROJECT_ROOT / "InsightCDS-Clinical-Model-v1.1.2.xlsx"

PHQ9_NODE_RENAME = {
    "L2_PHQ9_ENTRY": "LS_PHQ9_ENTRY",
    **{f"L2_PHQ9_Q{n:03d}": f"LS_PHQ9_Q{n:03d}" for n in range(1, 10)},
}

LEVEL_INT_TO_TEXT = {0: "L0", 1: "L1", 2: "L2", 3: "L3"}


def _norm_level(val: object) -> str:
    if val is None:
        return "L0"
    if isinstance(val, bool):
        return "L0"
    if isinstance(val, (int, float)):
        return LEVEL_INT_TO_TEXT.get(int(val), str(int(val)))
    s = str(val).strip()
    if not s:
        return "L0"
    if s.isdigit():
        return LEVEL_INT_TO_TEXT.get(int(s), s)
    return s


def _read_sheet_values(ws) -> tuple[list[str], list[list[object]]]:
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return [], []
    header = [str(c) if c is not None else "" for c in rows[0]]
    body = [list(r) for r in rows[1:]]
    return header, body


def _patch_responses_text(text: str) -> str:
    """Rewrite L2_PHQ9_* node references inside a JSON ``responses`` string."""
    if not text:
        return text
    out = text
    for old, new in PHQ9_NODE_RENAME.items():
        out = out.replace(old, new)
    return out


def _patch_algorithm_text(text: str) -> str:
    """Rewrite L2_PHQ9_* node references inside an algorithm DSL body."""
    if not text:
        return text
    out = text
    for old, new in PHQ9_NODE_RENAME.items():
        out = out.replace(old, new)
    return out


def _coerce_cell_value(val: object) -> object:
    """openpyxl treats str values starting with '=' as formulas.

    Prepend U+200B so the stored string no longer begins with ``=`` (e.g. section
    banners ``=== ... ===``), yielding ``inlineStr`` cells instead of invalid
    ``<f>`` nodes that Excel removes from ``sheet13.xml`` (Metadata).
    """
    if isinstance(val, str) and val.startswith("="):
        return "\u200b" + val
    return val


def _write_table(
    out_ws,
    header: list[str],
    rows: list[list[object]],
    *,
    col_widths: dict[str, int] | None = None,
) -> None:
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
    if col_widths:
        for letter_or_name, width in col_widths.items():
            out_ws.column_dimensions[letter_or_name].width = width


def main() -> None:
    if not SRC_PATH.exists():
        raise SystemExit(f"Source workbook missing: {SRC_PATH}")

    src = load_workbook(SRC_PATH, data_only=False, read_only=False)

    out = Workbook()
    out.remove(out.active)

    # ── Modules ────────────────────────────────────────────────────────
    h, body = _read_sheet_values(src["Modules"])
    _write_table(out.create_sheet("Modules"), h, body)

    # ── Assessments ────────────────────────────────────────────────────
    h, body = _read_sheet_values(src["Assessments"])
    level_idx = h.index("level")
    code_idx = h.index("assessmentCode")
    fixed_assessments: list[list[object]] = []
    for row in body:
        if not row or row[code_idx] is None:
            continue
        new_row = list(row)
        if str(row[code_idx]) == "L2_PHQ9":
            new_row[code_idx] = "LS_PHQ9"
            new_row[level_idx] = "screening"
        else:
            new_row[level_idx] = _norm_level(row[level_idx])
        fixed_assessments.append(new_row)
    _write_table(out.create_sheet("Assessments"), h, fixed_assessments)

    # ── Level 0/1/3 Facts (untouched) ─────────────────────────────────
    for sheet_name in ("Level 0 Facts", "Level 1 Facts", "Level 3 Facts"):
        h, body = _read_sheet_values(src[sheet_name])
        _write_table(out.create_sheet(sheet_name), h, body)

    # ── Level 2 Facts (drop L2_PHQ9 rows) ─────────────────────────────
    h, body = _read_sheet_values(src["Level 2 Facts"])
    asid_idx = h.index("assessmentId")
    l2_filtered: list[list[object]] = []
    phq9_l2_rows: list[list[object]] = []
    for row in body:
        if row and row[asid_idx] == "L2_PHQ9":
            phq9_l2_rows.append(list(row))
        else:
            l2_filtered.append(list(row))
    _write_table(out.create_sheet("Level 2 Facts"), h, l2_filtered)

    # ── Level Screening Facts (PHQ-9 rows, renamed) ───────────────────
    nodeid_idx = h.index("nodeId")
    factid_idx = h.index("factId")
    responses_idx = h.index("responses")
    screening_rows: list[list[object]] = []
    for row in phq9_l2_rows:
        new_row = list(row)
        new_row[asid_idx] = "LS_PHQ9"
        old_node = str(row[nodeid_idx]) if row[nodeid_idx] is not None else ""
        new_row[nodeid_idx] = PHQ9_NODE_RENAME.get(old_node, old_node)
        old_fact = row[factid_idx]
        if old_fact in PHQ9_NODE_RENAME:
            new_row[factid_idx] = PHQ9_NODE_RENAME[old_fact]
        if isinstance(row[responses_idx], str):
            new_row[responses_idx] = _patch_responses_text(row[responses_idx])
        screening_rows.append(new_row)
    _write_table(out.create_sheet("Level Screening Facts"), h, screening_rows)

    # ── Enumerations / Algorithms / Findings / Findings Relationships ─
    h, body = _read_sheet_values(src["Enumerations"])
    _write_table(out.create_sheet("Enumerations"), h, body)

    h, body = _read_sheet_values(src["Algorithms"])
    algo_idx = h.index("algorithm")
    patched_algos: list[list[object]] = []
    for row in body:
        if not row:
            continue
        new_row = list(row)
        if isinstance(row[algo_idx], str):
            new_row[algo_idx] = _patch_algorithm_text(row[algo_idx])
        patched_algos.append(new_row)
    _write_table(out.create_sheet("Algorithms"), h, patched_algos)

    h, body = _read_sheet_values(src["Findings"])
    _write_table(out.create_sheet("Findings"), h, body)

    h, body = _read_sheet_values(src["Findings Relationships"])
    _write_table(out.create_sheet("Findings Relationships"), h, body)

    # ── Signals (optional) ────────────────────────────────────────────
    if "Signals" in src.sheetnames:
        h, body = _read_sheet_values(src["Signals"])
        _write_table(out.create_sheet("Signals"), h, body)

    # ── Metadata (rewrite with v1.1.2 banner) ─────────────────────────
    md_h, md_body = _read_sheet_values(src["Metadata"])

    def _drop_legacy_v111(rows: list[list[object]]) -> list[list[object]]:
        return [r for r in rows if not (r and isinstance(r[0], str) and r[0].startswith("v1.1.1"))]

    md_body = _drop_legacy_v111(md_body)
    for r in md_body:
        if r and r[0] == "version":
            r[1] = "1.1.2"

    md_body.extend(
        [
            [None, None],
            ["v1.1.2 release date", "2026-05-08"],
            [
                "v1.1.2 change summary",
                "Introduced 'screening' tier for standardized self-report measures; "
                "moved PHQ-9 (LS_PHQ9) onto the new tier.",
            ],
            [
                "v1.1.2 schema change",
                "shared.clinical_assessments.level INTEGER \u2192 TEXT "
                "(values 'L0'/'L1'/'L2'/'L3'/'screening').",
            ],
            [
                "v1.1.2 new sheet",
                "Level Screening Facts — parallel to Level 0/1/2/3 Facts.",
            ],
            [
                "v1.1.2 assessment renamed",
                "L2_PHQ9 \u2192 LS_PHQ9 (level: 2 \u2192 'screening'); 10 nodes "
                "L2_PHQ9_* \u2192 LS_PHQ9_*.",
            ],
            [
                "v1.1.2 algorithms updated",
                "PHQ9_SAFETY_SI now references LS_PHQ9_Q009. PHQ9_ITEMS fact "
                "group preserved; sum_group bands and chaining algorithm "
                "unchanged in semantics.",
            ],
            [
                "v1.1.2 future tiers",
                "GAD-7, AUDIT, etc. should be authored as LS_GAD7, LS_AUDIT "
                "with level='screening' and live in Level Screening Facts.",
            ],
            [
                "v1.1.2 supersedes",
                "v1.1.1 (which kept PHQ-9 at level=2 inside Level 2 Facts).",
            ],
        ]
    )
    _write_table(
        out.create_sheet("Metadata"), md_h or ["Property", "Value"], md_body
    )

    # ── Reasonable column widths for readability ──────────────────────
    for ws in out.worksheets:
        for c_idx in range(1, ws.max_column + 1):
            letter = get_column_letter(c_idx)
            ws.column_dimensions[letter].width = max(
                ws.column_dimensions[letter].width or 0, 18
            )

    out.save(OUT_PATH)
    repair_xlsx(OUT_PATH)
    print(f"\u2713 Wrote {OUT_PATH} (post-processed by repair_workbook_ooxml)")
    print(f"  Modules: {out['Modules'].max_row - 1}")
    print(f"  Assessments: {out['Assessments'].max_row - 1}")
    print(f"  Level 0 Facts: {out['Level 0 Facts'].max_row - 1}")
    print(f"  Level 1 Facts: {out['Level 1 Facts'].max_row - 1}")
    print(f"  Level 2 Facts: {out['Level 2 Facts'].max_row - 1}")
    print(f"  Level 3 Facts: {out['Level 3 Facts'].max_row - 1}")
    print(f"  Level Screening Facts: {out['Level Screening Facts'].max_row - 1}")
    print(f"  Algorithms: {out['Algorithms'].max_row - 1}")
    print(f"  Findings: {out['Findings'].max_row - 1}")
    print(f"  Enumerations: {out['Enumerations'].max_row - 1}")


if __name__ == "__main__":
    main()
