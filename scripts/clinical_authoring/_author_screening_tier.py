"""Author the Level Screening tier on top of v1.1.1.

Input  : ``InsightCDS-Clinical-Model-v1.1.1.xlsx`` (the deterministic v1.0.4
         conversion). Untouched.
Output : ``InsightCDS-Clinical-Model-v1.1.2.xlsx`` (overwrites). Identical to
         v1.1.1 plus a ``Level Screening Facts`` sheet and the standardized
         self-report measures clinicians can assign directly:

  * **PHQ-9** (Patient Health Questionnaire-9, Spitzer/Kroenke/Williams 1999)
    9 items + 1 entry statement, Likert 0-3, sum 0-27, severity bands
    0-4 / 5-9 / 10-14 / 15-19 / 20-27, item 9 emits suicide-screen signals,
    sum >= 10 recommends the full L3_DD_MDD module.

  * **GAD-7** (Generalized Anxiety Disorder 7, Spitzer/Kroenke/Williams/Lowe 2006)
    7 items + 1 entry statement, Likert 0-3, sum 0-21, severity bands
    0-4 / 5-9 / 10-14 / 15-21, sum >= 10 recommends the full L3_ANX_GAD module.

Both measures share a single new module ``INSIGHT-MEASURES`` and use the
v1.1.x ``score`` / ``count_group`` / ``sum_group`` DSL for all algorithms.

Item wording is the published public-domain text of each instrument; nothing
is invented. Scoring bands are the canonical thresholds documented by the
instrument authors and PHQDS/AHRQ.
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
SRC_PATH = PROJECT_ROOT / "InsightCDS-Clinical-Model-v1.1.1.xlsx"
OUT_PATH = PROJECT_ROOT / "InsightCDS-Clinical-Model-v1.1.2.xlsx"

CHANGE_TAG = "2026-05-09-v112"


# ─────────────────────────────────────────────────────────────────────────────
# Standardized measure content (verbatim from published instruments)
# ─────────────────────────────────────────────────────────────────────────────

LIKERT_FREQUENCY = [
    ("Not at all", 0),
    ("Several days", 1),
    ("More than half the days", 2),
    ("Nearly every day", 3),
]

PHQ9_ITEMS = [
    "Little interest or pleasure in doing things",
    "Feeling down, depressed, or hopeless",
    "Trouble falling or staying asleep, or sleeping too much",
    "Feeling tired or having little energy",
    "Poor appetite or overeating",
    "Feeling bad about yourself \u2014 or that you are a failure or have let "
    "yourself or your family down",
    "Trouble concentrating on things, such as reading the newspaper or watching "
    "television",
    "Moving or speaking so slowly that other people could have noticed \u2014 "
    "or the opposite, being so fidgety or restless that you have been moving "
    "around a lot more than usual",
    "Thoughts that you would be better off dead, or of hurting yourself in "
    "some way",
]

GAD7_ITEMS = [
    "Feeling nervous, anxious, or on edge",
    "Not being able to stop or control worrying",
    "Worrying too much about different things",
    "Trouble relaxing",
    "Being so restless that it is hard to sit still",
    "Becoming easily annoyed or irritable",
    "Feeling afraid, as if something awful might happen",
]


# ─────────────────────────────────────────────────────────────────────────────
# Sheet helpers
# ─────────────────────────────────────────────────────────────────────────────


def _coerce_cell_value(val: object) -> object:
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


def _write_table(out_ws, header, rows):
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


# ─────────────────────────────────────────────────────────────────────────────
# Per-instrument row builders
# ─────────────────────────────────────────────────────────────────────────────


def _likert_response_row(target_next: str, signals_per_score: dict[int, list[str]] | None = None) -> str:
    out = {}
    signals_per_score = signals_per_score or {}
    for value, score in LIKERT_FREQUENCY:
        out[value] = {
            "target": target_next,
            "signals": list(signals_per_score.get(score, [])),
            "score": score,
        }
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


def _build_screening_rows() -> list[list[object]]:
    """Build all rows for the new ``Level Screening Facts`` sheet.

    Column layout matches the screening_header tuple in main():
      assessmentId, nodeId, factId, factGroup, nodeText,
      dataType, isDeterministic, isRestartPoint, enumerationType, responses

    enumerationType is written explicitly (phq9Frequency vs gad7Frequency)
    because both instruments use the identical 4-point Likert response keys,
    so the parser's auto-inference can't disambiguate them.
    """
    rows: list[list[object]] = []

    # PHQ-9 entry statement -> Q001
    rows.append(
        [
            "LS_PHQ9",
            "LS_PHQ9_ENTRY",
            None,
            None,
            "Over the last 2 weeks, how often have you been bothered by any of "
            "the following problems?",
            "statement",
            "True",
            "True",
            None,
            json.dumps({"*": {"target": "LS_PHQ9_Q001"}}, separators=(",", ":")),
        ]
    )

    # PHQ-9 Q001-Q008: each item targets the next item with no signals
    for idx, item_text in enumerate(PHQ9_ITEMS[:-1], start=1):
        node_id = f"LS_PHQ9_Q{idx:03d}"
        next_id = f"LS_PHQ9_Q{idx + 1:03d}"
        rows.append(
            [
                "LS_PHQ9",
                node_id,
                node_id,
                "PHQ9_ITEMS",
                item_text,
                "enumeration",
                "True",
                "False",
                "phq9Frequency",
                _likert_response_row(next_id),
            ]
        )

    # PHQ-9 Q009: safety item — emits SI signals at score >= 1
    rows.append(
        [
            "LS_PHQ9",
            "LS_PHQ9_Q009",
            "LS_PHQ9_Q009",
            "PHQ9_ITEMS",
            PHQ9_ITEMS[-1],
            "enumeration",
            "True",
            "False",
            "phq9Frequency",
            _likert_response_row(
                "EXIT",
                signals_per_score={
                    1: ["SIG_SAFETY_PASSIVE_DEATH_WISH"],
                    2: ["SIG_SAFETY_SUICIDAL_IDEATION"],
                    3: ["SIG_SAFETY_SUICIDAL_IDEATION"],
                },
            ),
        ]
    )

    # GAD-7 entry statement -> Q001
    rows.append(
        [
            "LS_GAD7",
            "LS_GAD7_ENTRY",
            None,
            None,
            "Over the last 2 weeks, how often have you been bothered by the "
            "following problems?",
            "statement",
            "True",
            "True",
            None,
            json.dumps({"*": {"target": "LS_GAD7_Q001"}}, separators=(",", ":")),
        ]
    )

    # GAD-7 Q001-Q007 (last item exits)
    for idx, item_text in enumerate(GAD7_ITEMS, start=1):
        node_id = f"LS_GAD7_Q{idx:03d}"
        next_id = f"LS_GAD7_Q{idx + 1:03d}" if idx < len(GAD7_ITEMS) else "EXIT"
        rows.append(
            [
                "LS_GAD7",
                node_id,
                node_id,
                "GAD7_ITEMS",
                item_text,
                "enumeration",
                "True",
                "False",
                "gad7Frequency",
                _likert_response_row(next_id),
            ]
        )

    return rows


def _build_screening_module_row():
    return [
        "INSIGHT-MEASURES",
        True,
        "Standardized Measures",
        "Standardized Measures",
        "Validated standardized self-report measures (PHQ-9, GAD-7, etc.) "
        "that clinicians can assign directly. Scored independently of the "
        "L0-L3 diagnostic DAG.",
        None,
    ]


def _build_screening_assessment_rows():
    return [
        [
            "screening",
            "LS_PHQ9",
            "INSIGHT-MEASURES",
            True,
            "Patient Health Questionnaire-9 (PHQ-9)",
            "Mood Check-In (PHQ-9)",
            "Standard 9-item self-report measure of depression severity over "
            "the last 2 weeks. Total score 0-27.",
            "3-5 mins",
        ],
        [
            "screening",
            "LS_GAD7",
            "INSIGHT-MEASURES",
            True,
            "Generalized Anxiety Disorder 7-item (GAD-7)",
            "Anxiety Check-In (GAD-7)",
            "Standard 7-item self-report measure of generalized anxiety "
            "severity over the last 2 weeks. Total score 0-21.",
            "2-4 mins",
        ],
    ]


def _build_screening_enumeration_rows():
    out = []
    for seq, (value, _score) in enumerate(LIKERT_FREQUENCY, start=1):
        out.append(
            [
                "phq9Frequency",
                "en_CA",
                seq,
                value,
                None,
                None,
                CHANGE_TAG,
                None,
            ]
        )
    for seq, (value, _score) in enumerate(LIKERT_FREQUENCY, start=1):
        out.append(
            [
                "gad7Frequency",
                "en_CA",
                seq,
                value,
                None,
                None,
                CHANGE_TAG,
                None,
            ]
        )
    return out


def _build_screening_algorithm_rows():
    """All PHQ-9 and GAD-7 algorithms in v1.1.x DSL form."""
    return [
        # PHQ-9 severity bands
        ["PHQ9_BAND_MINIMAL", "FINDING", None, "PHQ9_MINIMAL", "INSIGHT-MEASURES", 1,
         "sum_group('PHQ9_ITEMS') between 0 and 4", CHANGE_TAG],
        ["PHQ9_BAND_MILD", "FINDING", None, "PHQ9_MILD", "INSIGHT-MEASURES", 1,
         "sum_group('PHQ9_ITEMS') between 5 and 9", CHANGE_TAG],
        ["PHQ9_BAND_MODERATE", "FINDING", None, "PHQ9_MODERATE", "INSIGHT-MEASURES", 1,
         "sum_group('PHQ9_ITEMS') between 10 and 14", CHANGE_TAG],
        ["PHQ9_BAND_MOD_SEVERE", "FINDING", None, "PHQ9_MOD_SEVERE", "INSIGHT-MEASURES", 1,
         "sum_group('PHQ9_ITEMS') between 15 and 19", CHANGE_TAG],
        ["PHQ9_BAND_SEVERE", "FINDING", None, "PHQ9_SEVERE", "INSIGHT-MEASURES", 1,
         "sum_group('PHQ9_ITEMS') >= 20", CHANGE_TAG],
        # PHQ-9 safety + recommendation
        ["PHQ9_SAFETY_SI", "FINDING", None, "SAFETY_SUICIDE_SCREEN", "INSIGHT-MEASURES", 1,
         "score('LS_PHQ9_Q009') >= 1", CHANGE_TAG],
        ["PHQ9_RECOMMEND_FULL", "ASSESSMENT", "L3_DD_MDD", None, "INSIGHT-MEASURES", 1,
         "sum_group('PHQ9_ITEMS') >= 10", CHANGE_TAG],
        # GAD-7 severity bands
        ["GAD7_BAND_MINIMAL", "FINDING", None, "GAD7_MINIMAL", "INSIGHT-MEASURES", 1,
         "sum_group('GAD7_ITEMS') between 0 and 4", CHANGE_TAG],
        ["GAD7_BAND_MILD", "FINDING", None, "GAD7_MILD", "INSIGHT-MEASURES", 1,
         "sum_group('GAD7_ITEMS') between 5 and 9", CHANGE_TAG],
        ["GAD7_BAND_MODERATE", "FINDING", None, "GAD7_MODERATE", "INSIGHT-MEASURES", 1,
         "sum_group('GAD7_ITEMS') between 10 and 14", CHANGE_TAG],
        ["GAD7_BAND_SEVERE", "FINDING", None, "GAD7_SEVERE", "INSIGHT-MEASURES", 1,
         "sum_group('GAD7_ITEMS') >= 15", CHANGE_TAG],
        # GAD-7 recommendation
        ["GAD7_RECOMMEND_FULL", "ASSESSMENT", "L3_ANX_GAD", None, "INSIGHT-MEASURES", 1,
         "sum_group('GAD7_ITEMS') >= 10", CHANGE_TAG],
    ]


def _build_screening_finding_rows():
    return [
        ["PHQ9_MINIMAL", "PHQ-9: Minimal Depression", None,
         "Minimal symptoms (PHQ-9 total 0-4)", None, None],
        ["PHQ9_MILD", "PHQ-9: Mild Depression", None,
         "Mild symptoms (PHQ-9 total 5-9)", None, None],
        ["PHQ9_MODERATE", "PHQ-9: Moderate Depression", None,
         "Moderate symptoms (PHQ-9 total 10-14)", None, None],
        ["PHQ9_MOD_SEVERE", "PHQ-9: Moderately Severe Depression", None,
         "Moderately severe symptoms (PHQ-9 total 15-19)", None, None],
        ["PHQ9_SEVERE", "PHQ-9: Severe Depression", None,
         "Severe symptoms (PHQ-9 total 20-27)", None, None],
        ["SAFETY_SUICIDE_SCREEN", "PHQ-9 Item 9: Suicide Screen Positive", None,
         "Patient endorsed thoughts of being better off dead or self-harm on PHQ-9 item 9.",
         None, None],
        ["GAD7_MINIMAL", "GAD-7: Minimal Anxiety", None,
         "Minimal symptoms (GAD-7 total 0-4)", None, None],
        ["GAD7_MILD", "GAD-7: Mild Anxiety", None,
         "Mild symptoms (GAD-7 total 5-9)", None, None],
        ["GAD7_MODERATE", "GAD-7: Moderate Anxiety", None,
         "Moderate symptoms (GAD-7 total 10-14)", None, None],
        ["GAD7_SEVERE", "GAD-7: Severe Anxiety", None,
         "Severe symptoms (GAD-7 total 15-21)", None, None],
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────


def main() -> int:
    if not SRC_PATH.exists():
        print(f"source workbook missing: {SRC_PATH}", file=sys.stderr)
        return 1

    print(f"[read]  {SRC_PATH}")
    src = load_workbook(SRC_PATH, data_only=True)

    out = Workbook()
    out.remove(out.active)

    # Carry every sheet from v1.1.1 with possible additions slotted in.
    additions = {
        "Modules": [_build_screening_module_row()],
        "Assessments": _build_screening_assessment_rows(),
        "Enumerations": _build_screening_enumeration_rows(),
        "Algorithms": _build_screening_algorithm_rows(),
        "Findings": _build_screening_finding_rows(),
    }

    for sheet_name in src.sheetnames:
        src_ws = src[sheet_name]
        header, rows = _read_sheet(src_ws)
        rows = [r for r in rows if any(c not in (None, "") for c in r)]

        if sheet_name in additions:
            rows.extend(additions[sheet_name])

        if sheet_name == "Metadata":
            rows = _bump_metadata(rows)

        out_ws = out.create_sheet(sheet_name)
        _write_table(out_ws, header, rows)
        added = len(additions.get(sheet_name, []))
        suffix = f"  (+{added} screening rows)" if added else ""
        print(f"  [write] {sheet_name}: {len(rows)} rows{suffix}")

    # Brand-new sheet between Level 3 Facts and Enumerations to mirror v1.1.2 ordering.
    screening_header = [
        "assessmentId", "nodeId", "factId", "factGroup", "nodeText",
        "dataType", "isDeterministic", "isRestartPoint", "enumerationType", "responses",
    ]
    screening_rows = _build_screening_rows()
    new_ws = out.create_sheet("Level Screening Facts", index=out.sheetnames.index("Enumerations"))
    _write_table(new_ws, screening_header, screening_rows)
    print(f"  [new]   Level Screening Facts: {len(screening_rows)} rows")

    out.save(OUT_PATH)
    repair_xlsx(OUT_PATH)
    print(f"\n[done] Wrote {OUT_PATH}")
    return 0


def _bump_metadata(rows: list[list[object]]) -> list[list[object]]:
    out: list[list[object]] = []
    for row in rows:
        new_row = list(row)
        if (
            isinstance(new_row[0], str)
            and new_row[0].strip() == "version"
            and len(new_row) > 1
        ):
            new_row[1] = "1.1.2"
        out.append(new_row)

    out.extend(
        [
            [None, None],
            ["=== v1.1.2 RELEASE NOTES ==="],
            ["v1.1.2 release date", "2026-05-09"],
            [
                "v1.1.2 added module",
                "INSIGHT-MEASURES (clinician-assignable standardized measures).",
            ],
            [
                "v1.1.2 added assessments",
                "LS_PHQ9 (Patient Health Questionnaire-9), "
                "LS_GAD7 (Generalized Anxiety Disorder 7-item).",
            ],
            [
                "v1.1.2 added sheet",
                "Level Screening Facts (parallel to Level 0/1/2/3 Facts; "
                "level='screening').",
            ],
            [
                "v1.1.2 added enumerations",
                "phq9Frequency, gad7Frequency (Likert: Not at all / Several "
                "days / More than half the days / Nearly every day).",
            ],
            [
                "v1.1.2 added algorithms",
                "PHQ9_BAND_MINIMAL/MILD/MODERATE/MOD_SEVERE/SEVERE; "
                "PHQ9_SAFETY_SI; PHQ9_RECOMMEND_FULL (-> L3_DD_MDD); "
                "GAD7_BAND_MINIMAL/MILD/MODERATE/SEVERE; "
                "GAD7_RECOMMEND_FULL (-> L3_ANX_GAD).",
            ],
            [
                "v1.1.2 added findings",
                "PHQ9_MINIMAL/MILD/MODERATE/MOD_SEVERE/SEVERE, "
                "SAFETY_SUICIDE_SCREEN, "
                "GAD7_MINIMAL/MILD/MODERATE/SEVERE.",
            ],
            [
                "v1.1.2 supersedes",
                "v1.1.1 (clinical L0-L3 logic = exact deterministic conversion of "
                "v1.0.4). v1.1.2 = v1.1.1 + standardized measures tier.",
            ],
        ]
    )
    return out


if __name__ == "__main__":
    sys.exit(main())
