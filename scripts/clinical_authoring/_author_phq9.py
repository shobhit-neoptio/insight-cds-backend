"""One-shot script: author the PHQ-9 module into v1.1.0 workbook.

Adds:
  - Module:       INSIGHT-MEASURES        (user-assignable)
  - Assessment:   L2_PHQ9 in INSIGHT-MEASURES
  - Enumeration:  phq9Frequency           (0/1/2/3 scale)
  - Findings:     PHQ9_MINIMAL/MILD/MODERATE/MOD_SEVERE/SEVERE,
                  SAFETY_SUICIDE_SCREEN
  - Level 2 Facts: 1 entry statement + 9 PHQ-9 items in fact_group PHQ9_ITEMS,
                   Q9 fires SIG_SAFETY_PASSIVE_DEATH_WISH (score 1) /
                   SIG_SAFETY_SUICIDAL_IDEATION (score >= 2)
  - Algorithms:   fixes PHQ9_SAFETY_SI to reference L2_PHQ9_Q009;
                  removes the placeholder EXAMPLE_K_OF_N_MIXED row.

Idempotent: re-running it is safe; existing PHQ-9 rows are skipped.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import openpyxl

CHANGE_CTRL = "2026-05-08-v110"

PHQ9_QUESTIONS = [
    ("L2_PHQ9_Q001", "Little interest or pleasure in doing things"),
    ("L2_PHQ9_Q002", "Feeling down, depressed, or hopeless"),
    ("L2_PHQ9_Q003", "Trouble falling or staying asleep, or sleeping too much"),
    ("L2_PHQ9_Q004", "Feeling tired or having little energy"),
    ("L2_PHQ9_Q005", "Poor appetite or overeating"),
    (
        "L2_PHQ9_Q006",
        "Feeling bad about yourself — or that you are a failure or have let yourself or your family down",
    ),
    (
        "L2_PHQ9_Q007",
        "Trouble concentrating on things, such as reading the newspaper or watching television",
    ),
    (
        "L2_PHQ9_Q008",
        "Moving or speaking so slowly that other people could have noticed — or the opposite, "
        "being so fidgety or restless that you have been moving around a lot more than usual",
    ),
    (
        "L2_PHQ9_Q009",
        "Thoughts that you would be better off dead, or of hurting yourself in some way",
    ),
]


def _row_exists(ws, key_col_idx: int, key_value: str) -> bool:
    for row in ws.iter_rows(min_row=2, values_only=True):
        if str(row[key_col_idx] or "").strip() == key_value:
            return True
    return False


def _append_module(wb) -> None:
    ws = wb["Modules"]
    if _row_exists(ws, 0, "INSIGHT-MEASURES"):
        print("[skip] Modules: INSIGHT-MEASURES already present")
        return
    ws.append(
        (
            "INSIGHT-MEASURES",
            True,
            "Standardized Measures",
            "Standardized Measures",
            "Validated standardized self-report measures (PHQ-9, GAD-7, etc.) "
            "that clinicians can assign directly.",
            None,
        )
    )
    print("[add ] Modules: INSIGHT-MEASURES")


def _append_assessment(wb) -> None:
    ws = wb["Assessments"]
    if _row_exists(ws, 1, "L2_PHQ9"):
        print("[skip] Assessments: L2_PHQ9 already present")
        return
    ws.append(
        (
            2,
            "L2_PHQ9",
            "INSIGHT-MEASURES",
            True,
            "Patient Health Questionnaire-9 (PHQ-9)",
            "Mood Check-In (PHQ-9)",
            "Standard 9-item self-report measure of depression severity over the last 2 weeks.",
            "3-5 mins",
        )
    )
    print("[add ] Assessments: L2_PHQ9")


def _append_enumeration(wb) -> None:
    ws = wb["Enumerations"]
    if _row_exists(ws, 0, "phq9Frequency"):
        print("[skip] Enumerations: phq9Frequency already present")
        return
    rows = [
        ("phq9Frequency", "en_CA", 1, "Not at all", None, None, CHANGE_CTRL, None),
        ("phq9Frequency", "en_CA", 2, "Several days", None, None, CHANGE_CTRL, None),
        (
            "phq9Frequency",
            "en_CA",
            3,
            "More than half the days",
            None,
            None,
            CHANGE_CTRL,
            None,
        ),
        (
            "phq9Frequency",
            "en_CA",
            4,
            "Nearly every day",
            None,
            None,
            CHANGE_CTRL,
            None,
        ),
    ]
    for r in rows:
        ws.append(r)
    print("[add ] Enumerations: phq9Frequency (4 levels)")


def _append_findings(wb) -> None:
    ws = wb["Findings"]
    new_rows = [
        (
            "PHQ9_MINIMAL",
            "PHQ-9: Minimal Depression",
            None,
            "Minimal symptoms (PHQ-9 total 0-4)",
            None,
            None,
        ),
        (
            "PHQ9_MILD",
            "PHQ-9: Mild Depression",
            None,
            "Mild symptoms (PHQ-9 total 5-9)",
            None,
            None,
        ),
        (
            "PHQ9_MODERATE",
            "PHQ-9: Moderate Depression",
            None,
            "Moderate symptoms (PHQ-9 total 10-14)",
            None,
            None,
        ),
        (
            "PHQ9_MOD_SEVERE",
            "PHQ-9: Moderately Severe Depression",
            None,
            "Moderately severe symptoms (PHQ-9 total 15-19)",
            None,
            None,
        ),
        (
            "PHQ9_SEVERE",
            "PHQ-9: Severe Depression",
            None,
            "Severe symptoms (PHQ-9 total 20-27)",
            None,
            None,
        ),
        (
            "SAFETY_SUICIDE_SCREEN",
            "Safety: Suicide Screen Positive",
            None,
            "PHQ-9 Q9 endorsed at any frequency above 'Not at all'",
            None,
            None,
        ),
    ]
    added = 0
    for r in new_rows:
        if _row_exists(ws, 0, r[0]):
            continue
        ws.append(r)
        added += 1
    print(f"[add ] Findings: {added} PHQ-9 + safety findings")


def _q_responses(next_node: str, *, q_idx: int) -> dict:
    """Build the responses JSONB for a PHQ-9 item.

    Q9 (suicidal ideation) carries safety signals:
      score 1 (Several days)            -> SIG_SAFETY_PASSIVE_DEATH_WISH
      score 2 (More than half the days) -> SIG_SAFETY_SUICIDAL_IDEATION
      score 3 (Nearly every day)        -> SIG_SAFETY_SUICIDAL_IDEATION
    """
    base = [
        ("Not at all", 0),
        ("Several days", 1),
        ("More than half the days", 2),
        ("Nearly every day", 3),
    ]
    out: dict[str, dict] = {}
    for value, score in base:
        sigs: list[str] = []
        if q_idx == 9:
            if score == 1:
                sigs = ["SIG_SAFETY_PASSIVE_DEATH_WISH"]
            elif score >= 2:
                sigs = ["SIG_SAFETY_SUICIDAL_IDEATION"]
        out[value] = {"target": next_node, "signals": sigs, "score": score}
    return out


def _append_facts(wb) -> None:
    ws = wb["Level 2 Facts"]
    if _row_exists(ws, 1, "L2_PHQ9_ENTRY"):
        print("[skip] Level 2 Facts: L2_PHQ9_* rows already present")
        return

    ws.append(
        (
            "L2_PHQ9",
            "L2_PHQ9_ENTRY",
            None,
            None,
            "Over the last 2 weeks, how often have you been bothered by any of the "
            "following problems?",
            "statement",
            "True",
            "True",
            json.dumps({"*": {"target": "L2_PHQ9_Q001"}}, ensure_ascii=False),
        )
    )

    for i, (node_id, text) in enumerate(PHQ9_QUESTIONS, start=1):
        if i < len(PHQ9_QUESTIONS):
            next_node = PHQ9_QUESTIONS[i][0]
        else:
            next_node = "EXIT"
        responses = _q_responses(next_node, q_idx=i)
        ws.append(
            (
                "L2_PHQ9",
                node_id,
                node_id,
                "PHQ9_ITEMS",
                text,
                "enumeration",
                "True",
                "False",
                json.dumps(responses, ensure_ascii=False),
            )
        )
    print(
        f"[add ] Level 2 Facts: L2_PHQ9_ENTRY + {len(PHQ9_QUESTIONS)} PHQ-9 items "
        f"(fact_group=PHQ9_ITEMS)"
    )


def _patch_algorithms(wb) -> None:
    ws = wb["Algorithms"]
    rows_to_delete: list[int] = []
    for row_idx in range(2, ws.max_row + 1):
        algo_id = ws.cell(row=row_idx, column=1).value
        if algo_id == "PHQ9_SAFETY_SI":
            current = ws.cell(row=row_idx, column=7).value
            new_dsl = "score('L2_PHQ9_Q009') >= 1"
            if current != new_dsl:
                ws.cell(row=row_idx, column=7).value = new_dsl
                ws.cell(row=row_idx, column=8).value = CHANGE_CTRL
                print(f"[fix ] Algorithms row {row_idx}: PHQ9_SAFETY_SI → {new_dsl}")
        elif algo_id == "EXAMPLE_K_OF_N_MIXED":
            rows_to_delete.append(row_idx)
    for row_idx in reversed(rows_to_delete):
        ws.delete_rows(row_idx, 1)
        print(f"[del ] Algorithms row {row_idx}: EXAMPLE_K_OF_N_MIXED (placeholder)")


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        print(f"Usage: {sys.argv[0]} <path-to-workbook.xlsx>", file=sys.stderr)
        return 1

    xlsx = Path(sys.argv[1])
    if not xlsx.exists():
        print(f"workbook not found: {xlsx}", file=sys.stderr)
        return 2

    wb = openpyxl.load_workbook(xlsx)

    _append_module(wb)
    _append_assessment(wb)
    _append_enumeration(wb)
    _append_findings(wb)
    _append_facts(wb)
    _patch_algorithms(wb)

    wb.save(xlsx)
    print(f"\n[done] Saved {xlsx}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
