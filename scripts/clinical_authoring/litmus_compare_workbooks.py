"""Litmus test: per-algorithm semantic equivalence between two workbooks.

For every algorithm ID that appears in both workbooks:

  * Lower each algorithm body (in either DSL dialect) to a Python expression.
  * Generate ``--trials`` random truth assignments over the union of facts
    referenced by the two expressions.
  * Evaluate both, compare the boolean result.

Algorithms that exist in only one workbook are reported but not counted as
divergences (they cannot be compared).

Supports both DSL dialects automatically:

  * legacy v1.0.x:  ``fact('X') == True/False``,
                    ``groups('Y').response(True) <op> N``
  * new    v1.1.x:  ``score('X') >= 1`` / ``score('X') == 0`` / ...,
                    ``count_group('Y') <op> N``,
                    ``sum_group('Y') <op> N``,
                    ``sum_group('Y') between A and B``

The legacy and new dialects are coordinated through a single random truth
table per trial: each fact gets a coin-flip, and the corresponding ``score``
is 0 when False and 1 when True.

Usage::

    python litmus_compare_workbooks.py <baseline.xlsx> <candidate.xlsx>
                                       [--trials N] [--seed S] [--show K]
"""
from __future__ import annotations

import argparse
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

from openpyxl import load_workbook


def _row_dicts(ws):
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    header = list(rows[0])
    out = []
    for r in rows[1:]:
        if not any(c is not None and str(c).strip() != "" for c in r):
            continue
        out.append(dict(zip(header, r)))
    return out


def _algorithms(wb) -> dict[str, str]:
    return {
        d["algorithmId"]: d.get("algorithm") or ""
        for d in _row_dicts(wb["Algorithms"])
        if d.get("algorithmId")
    }


def _group_members(wb) -> dict[str, set[str]]:
    """Map factGroup -> {factId} from every Level *Facts* sheet present."""
    members: dict[str, set[str]] = defaultdict(set)
    for s in wb.sheetnames:
        if not s.endswith("Facts"):
            continue
        for d in _row_dicts(wb[s]):
            fg = d.get("factGroup")
            fid = d.get("factId")
            if fg and fid:
                members[str(fg).strip()].add(str(fid).strip())
    return members


# ─────────────────────────────────────────────────────────────────────────────
# DSL lowering: produce Python source whose only free vars are
#   facts:   dict[str, bool]
#   scores:  dict[str, int]
#   groups:  dict[str, set[str]]   (legacy lowering only)
# ─────────────────────────────────────────────────────────────────────────────

_LEGACY_FACT_TRUE = re.compile(r"fact\(\s*'([^']+)'\s*\)\s*==\s*True\b")
_LEGACY_FACT_FALSE = re.compile(r"fact\(\s*'([^']+)'\s*\)\s*==\s*False\b")
_LEGACY_GROUP = re.compile(
    r"groups\(\s*'([^']+)'\s*\)\s*\.response\(\s*True\s*\)"
)
_NEW_SCORE = re.compile(r"score\(\s*'([^']+)'\s*\)")
_NEW_COUNT_GROUP = re.compile(r"count_group\(\s*'([^']+)'\s*\)")
_NEW_SUM_GROUP = re.compile(r"sum_group\(\s*'([^']+)'\s*\)")
_NEW_BETWEEN = re.compile(
    r"(\(?[^()]*sum_group\([^)]*\)[^()]*\)?|count_group\([^)]*\)|score\([^)]*\))\s+between\s+(\d+)\s+and\s+(\d+)",
    re.IGNORECASE,
)


def _normalize_caps(src: str) -> str:
    src = re.sub(r"\bAND\b", "and", src)
    src = re.sub(r"\bOR\b", "or", src)
    src = re.sub(r"\bNOT\b", "not", src)
    return src


def _lower_legacy(dsl: str) -> str:
    s = str(dsl)
    s = _LEGACY_FACT_TRUE.sub(r"facts.get('\1', False)", s)
    s = _LEGACY_FACT_FALSE.sub(r"(not facts.get('\1', False))", s)
    s = _LEGACY_GROUP.sub(
        r"sum(1 for f in groups.get('\1', set()) if facts.get(f, False))", s
    )
    return _normalize_caps(s)


def _lower_new(dsl: str) -> str:
    s = str(dsl)
    s = _NEW_BETWEEN.sub(r"(\1 >= \2 and \1 <= \3)", s)
    s = _NEW_COUNT_GROUP.sub(
        r"sum(1 for f in groups.get('\1', set()) if scores.get(f, 0) >= 1)", s
    )
    s = _NEW_SUM_GROUP.sub(
        r"sum(scores.get(f, 0) for f in groups.get('\1', set()))", s
    )
    s = _NEW_SCORE.sub(r"scores.get('\1', 0)", s)
    return _normalize_caps(s)


def _is_legacy(dsl: str) -> bool:
    return "fact(" in dsl or ".response(" in dsl


def _lower(dsl: str) -> tuple[str, str]:
    """Return (lowered_python_src, dialect_label)."""
    return (_lower_legacy(dsl), "legacy") if _is_legacy(dsl) else (_lower_new(dsl), "new")


# ─────────────────────────────────────────────────────────────────────────────
# Comparison engine
# ─────────────────────────────────────────────────────────────────────────────


def _referenced_facts(py_src: str) -> set[str]:
    return set(re.findall(r"facts\.get\('([^']+)',", py_src)) | set(
        re.findall(r"scores\.get\('([^']+)',", py_src)
    )


def _referenced_groups(py_src: str) -> set[str]:
    return set(re.findall(r"groups\.get\('([^']+)',", py_src))


def compare(
    baseline_path: Path,
    candidate_path: Path,
    trials: int,
    seed: int,
    show_mismatches: int,
) -> int:
    base = load_workbook(baseline_path, data_only=True)
    cand = load_workbook(candidate_path, data_only=True)

    base_algos = _algorithms(base)
    cand_algos = _algorithms(cand)

    # Group membership: union of both workbooks (so cross-workbook facts in
    # a group are still counted).
    members = _group_members(base)
    for k, v in _group_members(cand).items():
        members.setdefault(k, set()).update(v)

    shared = sorted(set(base_algos) & set(cand_algos))
    only_base = sorted(set(base_algos) - set(cand_algos))
    only_cand = sorted(set(cand_algos) - set(base_algos))

    print("=" * 78)
    print(f" baseline : {baseline_path.name}     ({len(base_algos)} algorithms)")
    print(f" candidate: {candidate_path.name}    ({len(cand_algos)} algorithms)")
    print(f" shared   : {len(shared)} algorithms")
    print(f" trials   : {trials} per algorithm  ({len(shared) * trials} evaluations)")
    print(f" seed     : {seed}")
    print("=" * 78)
    print()
    if only_base:
        print(f"  only-in-baseline  ({len(only_base)}): {only_base[:6]}{' ...' if len(only_base) > 6 else ''}")
    if only_cand:
        print(f"  only-in-candidate ({len(only_cand)}): {only_cand[:6]}{' ...' if len(only_cand) > 6 else ''}")
    if only_base or only_cand:
        print()

    random.seed(seed)
    passes = 0
    skipped = 0
    mismatches: list[dict] = []

    for aid in shared:
        b_dsl, c_dsl = base_algos[aid], cand_algos[aid]
        if not b_dsl or not c_dsl:
            skipped += 1
            continue

        b_src, b_dialect = _lower(b_dsl)
        c_src, c_dialect = _lower(c_dsl)

        try:
            b_code = compile(b_src, f"<baseline:{aid}>", "eval")
            c_code = compile(c_src, f"<candidate:{aid}>", "eval")
        except SyntaxError as e:
            mismatches.append({"id": aid, "kind": "compile",
                               "detail": str(e), "b": b_dsl, "c": c_dsl,
                               "b_src": b_src, "c_src": c_src})
            continue

        ref_facts = _referenced_facts(b_src) | _referenced_facts(c_src)
        ref_groups = _referenced_groups(b_src) | _referenced_groups(c_src)
        for gid in ref_groups:
            ref_facts |= members.get(gid, set())
        groups_arg = {gid: members.get(gid, set()) for gid in ref_groups}

        diverged = None
        for trial in range(trials):
            truth = {fid: bool(random.getrandbits(1)) for fid in ref_facts}
            scores_v = {fid: (1 if v else 0) for fid, v in truth.items()}
            try:
                rb = bool(eval(b_code, {"facts": truth, "scores": scores_v,
                                        "groups": groups_arg, "sum": sum,
                                        "set": set}))
                rc = bool(eval(c_code, {"facts": truth, "scores": scores_v,
                                        "groups": groups_arg, "sum": sum,
                                        "set": set}))
            except Exception as e:
                diverged = {"trial": trial, "kind": "runtime",
                            "detail": f"{type(e).__name__}: {e}"}
                break
            if rb != rc:
                diverged = {"trial": trial, "kind": "value",
                            "detail": f"baseline={rb} candidate={rc}",
                            "truth": truth}
                break

        if diverged is None:
            passes += 1
        else:
            mismatches.append({"id": aid, **diverged,
                               "b": b_dsl, "c": c_dsl,
                               "b_dialect": b_dialect, "c_dialect": c_dialect,
                               "b_src": b_src, "c_src": c_src})

    print(f" PASS              : {passes}")
    print(f" MISMATCHES        : {len(mismatches)}")
    print(f" SKIPPED (empty)   : {skipped}")
    print()

    for m in mismatches[:show_mismatches]:
        print(f"  -- {m['id']}  ({m['kind']})")
        print(f"     {m.get('detail', '')}")
        print(f"     baseline ({m.get('b_dialect','?')}): {m['b'][:160]}")
        print(f"     candidate({m.get('c_dialect','?')}): {m['c'][:160]}")
        if "truth" in m:
            true_keys = sorted(k for k, v in m["truth"].items() if v)
            print(f"     facts True in trial: {true_keys[:8]}{' ...' if len(true_keys) > 8 else ''}")
        print()

    if len(mismatches) > show_mismatches:
        print(f"  ... and {len(mismatches) - show_mismatches} more mismatches")

    print("=" * 78)
    if mismatches:
        print(f" RESULT: FAIL ({len(mismatches)} algorithm(s) diverge)")
        return 1
    print(" RESULT: PASS (all shared algorithms semantically equivalent)")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("baseline", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument("--trials", type=int, default=200)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--show", type=int, default=10,
                   help="Max mismatches to print in detail (default 10)")
    args = p.parse_args()
    return compare(args.baseline, args.candidate, args.trials, args.seed, args.show)


if __name__ == "__main__":
    sys.exit(main())
