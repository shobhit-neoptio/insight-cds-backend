"""Promote the in-flight v1.1.0 workbook to v1.1.1.

Inputs
------
* ``--in``  v1.1.0 workbook on disk (already contains the PHQ-9 authoring + the
  PHQ9_SAFETY_SI fact_id correction + the removed EXAMPLE_K_OF_N_MIXED row).
* ``--out`` destination v1.1.1 workbook (defaults to <repo>/InsightCDS-Clinical-
  Model-v1.1.1.xlsx).

Edits applied to the ``--out`` copy:

1. Metadata sheet
   * ``version``                   ``1.1.0`` → ``1.1.1``
   * Refreshed model-metric totals (counted from the actual sheets so the
     metadata never drifts from content again)
   * Appends a ``=== v1.1.1 RELEASE NOTES ===`` block describing the diff
     from v1.1.0

2. Algorithms / Enumerations
   * Change-control on the PHQ-9-related rows is bumped from
     ``2026-05-08-v110`` → ``2026-05-08-v111`` so reviewers can grep the v1.1.1
     delta cleanly.

The input workbook is never mutated.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import openpyxl


PHQ9_ALGO_IDS = frozenset(
    {
        "PHQ9_BAND_MINIMAL",
        "PHQ9_BAND_MILD",
        "PHQ9_BAND_MODERATE",
        "PHQ9_BAND_MOD_SEVERE",
        "PHQ9_BAND_SEVERE",
        "PHQ9_SAFETY_SI",
        "PHQ9_RECOMMEND_FULL",
    }
)
OLD_TAG = "2026-05-08-v110"
NEW_TAG = "2026-05-08-v111"

RELEASE_NOTES_HEADER = "=== v1.1.1 RELEASE NOTES ==="
RELEASE_NOTES = [
    ("v1.1.1 release date", "2026-05-08"),
    (
        "v1.1.1 change summary",
        "Authored standardized PHQ-9 measure end-to-end on top of v1.1.0 contracts.",
    ),
    ("v1.1.1 module added", "INSIGHT-MEASURES (clinician-assignable)"),
    (
        "v1.1.1 assessment added",
        "L2_PHQ9 — Patient Health Questionnaire-9 (10 nodes incl. entry statement)",
    ),
    (
        "v1.1.1 enumeration added",
        "phq9Frequency (Not at all / Several days / More than half the days / Nearly every day)",
    ),
    (
        "v1.1.1 findings added",
        "PHQ9_MINIMAL, PHQ9_MILD, PHQ9_MODERATE, PHQ9_MOD_SEVERE, PHQ9_SEVERE, SAFETY_SUICIDE_SCREEN",
    ),
    (
        "v1.1.1 fact group added",
        "PHQ9_ITEMS (9 PHQ-9 items L2_PHQ9_Q001..L2_PHQ9_Q009)",
    ),
    (
        "v1.1.1 algorithms added",
        "PHQ9_BAND_MINIMAL/MILD/MODERATE/MOD_SEVERE/SEVERE (sum_group between bands), "
        "PHQ9_SAFETY_SI (score gte 1), PHQ9_RECOMMEND_FULL (sum_group gte 10 → L3_DD_MDD)",
    ),
    (
        "v1.1.1 algorithms fixed",
        "PHQ9_SAFETY_SI now references L2_PHQ9_Q009 (was placeholder phq9_q9)",
    ),
    (
        "v1.1.1 algorithms removed",
        "EXAMPLE_K_OF_N_MIXED (DSL-syntax demo with no underlying clinical artifacts)",
    ),
    (
        "v1.1.1 safety signals on Q9",
        "score 1 → SIG_SAFETY_PASSIVE_DEATH_WISH; score ≥ 2 → SIG_SAFETY_SUICIDAL_IDEATION",
    ),
    (
        "v1.1.1 supersedes",
        "v1.1.0 (which carried PHQ-9 algorithms as placeholders that did not validate)",
    ),
]


def _count_data_rows(ws) -> int:
    n = 0
    for row in ws.iter_rows(min_row=2, values_only=True):
        if any(c is not None for c in row):
            n += 1
    return n


def _count_enum_types(ws) -> int:
    types: set[str] = set()
    for row in ws.iter_rows(min_row=2, values_only=True):
        if row and row[0]:
            types.add(str(row[0]).strip())
    return len(types)


def _bump_metadata(wb) -> None:
    ws = wb["Metadata"]

    levels = {
        "Level 0 Facts": _count_data_rows(wb["Level 0 Facts"]),
        "Level 1 Facts": _count_data_rows(wb["Level 1 Facts"]),
        "Level 2 Facts": _count_data_rows(wb["Level 2 Facts"]),
        "Level 3 Facts": _count_data_rows(wb["Level 3 Facts"]),
    }
    totals = {
        "Total Questions": sum(levels.values()),
        "Level 0 Questions": levels["Level 0 Facts"],
        "Level 1 Questions": levels["Level 1 Facts"],
        "Level 2 Questions": levels["Level 2 Facts"],
        "Level 3 Questions": levels["Level 3 Facts"],
        "Total Algorithms": _count_data_rows(wb["Algorithms"]),
        "Total Findings": _count_data_rows(wb["Findings"]),
        "Total Enumeration Types": _count_enum_types(wb["Enumerations"]),
    }

    bumped: list[str] = []
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
        key_cell = row[0]
        val_cell = row[1] if len(row) > 1 else None
        key = (key_cell.value or "") if key_cell else ""
        if not isinstance(key, str):
            continue
        key_stripped = key.strip()

        if key_stripped == "version" and val_cell is not None:
            val_cell.value = "1.1.1"
            bumped.append("version → 1.1.1")
        elif key_stripped in totals and val_cell is not None:
            val_cell.value = str(totals[key_stripped])
            bumped.append(f"{key_stripped} → {totals[key_stripped]}")
        elif key_stripped == "Status" and val_cell is not None:
            val_cell.value = "active"
        elif key_stripped == "Version Date" and val_cell is not None:
            val_cell.value = "2026-05-08"

    last_row = ws.max_row + 1
    ws.cell(row=last_row, column=1).value = RELEASE_NOTES_HEADER
    for key, value in RELEASE_NOTES:
        last_row += 1
        ws.cell(row=last_row, column=1).value = key
        ws.cell(row=last_row, column=2).value = value

    print("[metadata] bumped:")
    for line in bumped:
        print(f"  - {line}")
    print("[metadata] appended:")
    print(f"  - {RELEASE_NOTES_HEADER}")
    for key, value in RELEASE_NOTES:
        print(f"  - {key}: {value}")


def _bump_change_control(wb) -> None:
    algo_ws = wb["Algorithms"]
    algo_header = [c.value for c in algo_ws[1]]
    try:
        algo_id_col = algo_header.index("algorithmId") + 1
        change_col = algo_header.index("changeControl") + 1
    except ValueError as exc:
        raise RuntimeError(
            f"Algorithms sheet missing required column: {exc}"
        ) from exc

    algo_bumps = 0
    for row_idx in range(2, algo_ws.max_row + 1):
        algo_id = algo_ws.cell(row=row_idx, column=algo_id_col).value
        if not isinstance(algo_id, str):
            continue
        if algo_id.strip() not in PHQ9_ALGO_IDS:
            continue
        cc = algo_ws.cell(row=row_idx, column=change_col).value
        if isinstance(cc, str) and cc.strip() == OLD_TAG:
            algo_ws.cell(row=row_idx, column=change_col).value = NEW_TAG
            algo_bumps += 1

    enum_ws = wb["Enumerations"]
    enum_header = [c.value for c in enum_ws[1]]
    try:
        enum_type_col = enum_header.index("enumerationType") + 1
        enum_change_col = enum_header.index("changeControl") + 1
    except ValueError as exc:
        raise RuntimeError(
            f"Enumerations sheet missing required column: {exc}"
        ) from exc

    enum_bumps = 0
    for row_idx in range(2, enum_ws.max_row + 1):
        enum_type = enum_ws.cell(row=row_idx, column=enum_type_col).value
        if (
            isinstance(enum_type, str)
            and enum_type.strip() == "phq9Frequency"
        ):
            cc = enum_ws.cell(row=row_idx, column=enum_change_col).value
            if isinstance(cc, str) and cc.strip() == OLD_TAG:
                enum_ws.cell(row=row_idx, column=enum_change_col).value = NEW_TAG
                enum_bumps += 1

    print(
        f"[change-control] Algorithms: bumped {algo_bumps} PHQ-9 row(s) "
        f"{OLD_TAG} → {NEW_TAG}"
    )
    print(
        f"[change-control] Enumerations: bumped {enum_bumps} phq9Frequency row(s) "
        f"{OLD_TAG} → {NEW_TAG}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--in",
        dest="src",
        type=Path,
        required=True,
        help="Path to the v1.1.0 workbook (read-only, never mutated).",
    )
    parser.add_argument(
        "--out",
        dest="dst",
        type=Path,
        required=True,
        help="Path where the v1.1.1 workbook will be written.",
    )
    args = parser.parse_args()

    if not args.src.exists():
        print(f"input workbook not found: {args.src}", file=sys.stderr)
        return 1

    print(f"[copy] {args.src} -> {args.dst}")
    shutil.copyfile(args.src, args.dst)

    wb = openpyxl.load_workbook(args.dst)
    _bump_metadata(wb)
    _bump_change_control(wb)
    wb.save(args.dst)

    print(f"\n[done] Wrote {args.dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
