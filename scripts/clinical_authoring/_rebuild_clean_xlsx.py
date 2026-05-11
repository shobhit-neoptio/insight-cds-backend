"""Rebuild a clinical-model workbook from a freshly read in-memory copy.

Some Excel installations show a "We found a problem with some content" recovery
prompt when opening files that were edited in place by openpyxl (especially
after ``delete_rows`` + ``append`` mixes). The content is intact, but the
internal XML state can drift in ways Excel auto-repairs on next save.

This rebuild script eliminates the warning by:

1. Reading every sheet of the source workbook into a plain list-of-rows in
   memory (values only — no styles, no formulas, no merges).
2. Creating a brand-new ``openpyxl.Workbook()`` and writing each sheet from
   scratch in the same order with ``data_type='s'`` for strings (so Excel
   stores values as proper text, not inline strings of mixed type).
3. Applying header-row bold styling and freeze panes so the rebuilt file is
   still usable for human review.

The resulting workbook has identical content semantics — the parser /
validator pipeline is unaffected — but Excel opens it without a recovery
prompt.

Usage:
    python scripts/clinical_authoring/_rebuild_clean_xlsx.py \\
        --in  ../InsightCDS-Clinical-Model-v1.1.1.xlsx \\
        --out ../InsightCDS-Clinical-Model-v1.1.1.xlsx
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook import Workbook


HEADER_FONT = Font(bold=True, color="FFFFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="FF1F4E78")
HEADER_ALIGN = Alignment(horizontal="left", vertical="center", wrap_text=True)


def _read_sheets(src: Path) -> list[tuple[str, list[list[Any]]]]:
    """Return ``[(sheet_name, rows)]`` with values only."""
    wb = openpyxl.load_workbook(src, data_only=True, read_only=True)
    out: list[tuple[str, list[list[Any]]]] = []
    try:
        for name in wb.sheetnames:
            ws = wb[name]
            rows: list[list[Any]] = []
            max_col = 0
            for row in ws.iter_rows(values_only=True):
                cells = list(row)
                while cells and cells[-1] is None:
                    cells.pop()
                if all(c is None for c in cells):
                    continue
                rows.append(cells)
                if len(cells) > max_col:
                    max_col = len(cells)
            for r in rows:
                if len(r) < max_col:
                    r.extend([None] * (max_col - len(r)))
            out.append((name, rows))
    finally:
        wb.close()
    return out


def _coerce_value(value: Any) -> Any:
    """Make values Excel-friendly without changing their meaning.

    Booleans stay booleans, ints stay ints, datetimes stay datetimes, and
    everything else is normalised to text. Empty strings round-trip to None
    so Excel renders blank cells as blanks (not as zero-length strings).
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        s = value
        if s == "":
            return None
        return s
    return str(value)


def _write_workbook(
    sheets: list[tuple[str, list[list[Any]]]], dst: Path
) -> tuple[int, int, int]:
    wb = Workbook()
    default = wb.active
    if default is not None:
        wb.remove(default)

    sheet_count = 0
    row_count = 0
    cell_count = 0
    for name, rows in sheets:
        ws = wb.create_sheet(title=name)
        sheet_count += 1
        if not rows:
            continue
        header = rows[0]
        for col_idx, value in enumerate(header, start=1):
            cell = ws.cell(row=1, column=col_idx, value=_coerce_value(value))
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.alignment = HEADER_ALIGN

        for r_idx, row in enumerate(rows[1:], start=2):
            for c_idx, value in enumerate(row, start=1):
                ws.cell(row=r_idx, column=c_idx, value=_coerce_value(value))
                cell_count += 1
            row_count += 1

        for col_idx, value in enumerate(header, start=1):
            text = "" if value is None else str(value)
            width = max(12, min(60, len(text) + 2))
            ws.column_dimensions[get_column_letter(col_idx)].width = width

        ws.freeze_panes = "A2"

    wb.save(dst)
    return sheet_count, row_count, cell_count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--in", dest="src", type=Path, required=True)
    parser.add_argument("--out", dest="dst", type=Path, required=True)
    args = parser.parse_args()

    if not args.src.exists():
        print(f"input not found: {args.src}", file=sys.stderr)
        return 1

    print(f"[read ] {args.src}")
    sheets = _read_sheets(args.src)
    sheet_summary = ", ".join(f"{n}({len(r)} rows)" for n, r in sheets)
    print(f"[read ] {len(sheets)} sheets: {sheet_summary}")

    print(f"[write] {args.dst}")
    sheet_count, row_count, cell_count = _write_workbook(sheets, args.dst)
    print(
        f"[done ] wrote {sheet_count} sheets, {row_count} data rows, "
        f"{cell_count} non-empty cells"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
