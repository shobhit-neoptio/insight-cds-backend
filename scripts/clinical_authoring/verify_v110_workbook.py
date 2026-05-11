"""Verify v1.1.0 workbook is semantically equivalent to v1.0.5.

This harness is the pre-promotion gate referenced in
`docs/architecture/ADR-clinical-model-v1.1.0.md`. Running it should
print four GREEN checks; any RED line blocks promotion of the
candidate workbook.

Usage::

    python verify_v110_workbook.py path/to/v1.0.5.xlsx path/to/v1.1.0.xlsx

The four checks are:

1. Sheet inventory + row counts match (Algorithms +8 examples,
   Change Control +1 entry; everything else identical).
2. Every Facts row's old (target, signalCodes) round-trips into the
   new ``responses`` JSONB with no information loss; the score
   migration rule (``derivedValue == "True" ⇒ 1``, else ``0``) holds.
3. The translated Algorithms have no leftover legacy DSL tokens
   (``fact(``, ``.response(``, ``== True``, ``== False``).
4. Per-algorithm semantic equivalence: every translated algorithm
   produces identical truth values to its v1.0.5 counterpart across
   ``TRIALS`` randomly-generated truth assignments.

Check 4 is the clinically-critical one. The proof sketch in the ADR
shows it should always pass for legacy content; the random-trial
harness exists because we don't trust proofs we can't verify.
"""
from __future__ import annotations

import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

from openpyxl import load_workbook

TRIALS = 200
RANDOM_SEED = 42


def _row_count(wb, sheet: str) -> int:
    ws = wb[sheet]
    return sum(
        1
        for r in ws.iter_rows(values_only=True)
        if any(c is not None and str(c).strip() != "" for c in r)
    )


def _build_enum_map(wb) -> dict[str, list[dict]]:
    enum_map: dict[str, list[dict]] = defaultdict(list)
    rows = list(wb["Enumerations"].iter_rows(values_only=True))
    hdr = list(rows[0])
    for row in rows[1:]:
        if not any(c is not None and str(c).strip() != "" for c in row):
            continue
        d = dict(zip(hdr, row))
        et = d.get("enumerationType")
        if not et:
            continue
        enum_map[str(et).strip()].append(
            {
                "value": str(d.get("value") or "").strip(),
                "derived_value": (
                    str(d.get("derivedValue")).strip()
                    if d.get("derivedValue") is not None
                    else ""
                ),
            }
        )
    return enum_map


def _expected_score(enum_map, et: str, v: str) -> int:
    for o in enum_map.get(et, []):
        if o["value"] == v:
            return 1 if o["derived_value"] == "True" else 0
    return 0


def _build_group_members(wb) -> dict[str, set[str]]:
    members: dict[str, set[str]] = defaultdict(set)
    for level in range(4):
        ws = wb[f"Level {level} Facts"]
        rows = list(ws.iter_rows(values_only=True))
        h = list(rows[0])
        for r in rows[1:]:
            if not any(c is not None and str(c).strip() != "" for c in r):
                continue
            d = dict(zip(h, r))
            if d.get("factGroup") and d.get("factId"):
                members[str(d["factGroup"]).strip()].add(str(d["factId"]).strip())
    return members


def _algos(wb) -> dict[str, str]:
    ws = wb["Algorithms"]
    rs = list(ws.iter_rows(values_only=True))
    hd = list(rs[0])
    idx = {h: i for i, h in enumerate(hd)}
    out: dict[str, str] = {}
    for r in rs[1:]:
        if not any(c is not None and str(c).strip() != "" for c in r):
            continue
        aid = r[idx["algorithmId"]]
        if not aid:
            continue
        out[str(aid)] = r[idx["algorithm"]]
    return out


def _lower_legacy(dsl: str) -> str:
    """Compile legacy DSL to a Python expression over (facts, groups)."""
    s = str(dsl)
    s = re.sub(
        r"fact\(\s*'([^']+)'\s*\)\s*==\s*True\b",
        r"facts.get('\1', False)",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"fact\(\s*'([^']+)'\s*\)\s*==\s*False\b",
        r"(not facts.get('\1', False))",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"groups\(\s*'([^']+)'\s*\)\s*\.response\s*\(\s*True\s*\)",
        r"sum(1 for f in groups.get('\1', set()) if facts.get(f, False))",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"\bAND\b", "and", s)
    s = re.sub(r"\bOR\b", "or", s)
    return s


def _lower_v110(dsl: str) -> str:
    """Compile v1.1.0 DSL (legacy-translated subset) to Python expression."""
    s = str(dsl)
    s = re.sub(r"score\(\s*'([^']+)'\s*\)", r"scores.get('\1', 0)", s)
    s = re.sub(
        r"count_group\(\s*'([^']+)'\s*\)",
        r"sum(1 for f in groups.get('\1', set()) if scores.get(f, 0) >= 1)",
        s,
    )
    s = re.sub(r"\bAND\b", "and", s)
    s = re.sub(r"\bOR\b", "or", s)
    return s


LEGACY_TOKEN_PATTERNS = [
    (r"\bfact\s*\(", "fact("),
    (r"\.response\s*\(", ".response("),
    (r"==\s*True\b", "==True"),
    (r"==\s*False\b", "==False"),
]


def verify(v105_path: Path, v110_path: Path) -> int:
    """Run all four checks. Returns 0 on success, non-zero on any failure."""
    old = load_workbook(v105_path, data_only=True)
    new = load_workbook(v110_path, data_only=True)

    failures: list[str] = []

    def fail(msg: str) -> None:
        failures.append(msg)

    # CHECK 1: sheet inventory + row counts
    print("─" * 78)
    print("CHECK 1 — Sheet inventory + row counts")
    print("─" * 78)
    for s in old.sheetnames:
        if s not in new.sheetnames:
            fail(f"Sheet missing in v1.1.0: {s}")
    expected_drift = {
        "Algorithms": (8, "+8 example algorithms"),
        "Change Control": (1, "+1 change-log entry"),
        "Metadata": (2, "+1 section header, +1 version row"),
    }
    for s in sorted(set(old.sheetnames)):
        oc, nc = _row_count(old, s), _row_count(new, s)
        if s in expected_drift:
            delta, label = expected_drift[s]
            if nc != oc + delta:
                fail(
                    f"{s} row drift: v1.0.5={oc} v1.1.0={nc} "
                    f"expected {oc + delta} ({label})"
                )
            else:
                print(
                    f"  {s:<22} v1.0.5={oc:>5}   v1.1.0={nc:>5}   ({label}) ✓"
                )
        elif oc != nc:
            fail(f"Row count differs in {s!r}: v1.0.5={oc} v1.1.0={nc}")
        else:
            print(f"  {s:<22} v1.0.5={oc:>5}   v1.1.0={nc:>5}   ✓")

    # CHECK 2: Facts target+signalCodes ⇒ responses
    print()
    print("─" * 78)
    print("CHECK 2 — Facts target+signalCodes ⇒ responses (info preservation)")
    print("─" * 78)
    enum_map = _build_enum_map(old)
    for level in range(4):
        sheet = f"Level {level} Facts"
        old_rows = list(old[sheet].iter_rows(values_only=True))
        new_rows = list(new[sheet].iter_rows(values_only=True))
        o_idx = {h: i for i, h in enumerate(old_rows[0])}
        n_idx = {h: i for i, h in enumerate(new_rows[0])}

        new_by_node = {}
        for nrow in new_rows[1:]:
            if not any(c is not None and str(c).strip() != "" for c in nrow):
                continue
            new_by_node[nrow[n_idx["nodeId"]]] = nrow

        checked = 0
        for orow in old_rows[1:]:
            if not any(c is not None and str(c).strip() != "" for c in orow):
                continue
            nid = orow[o_idx["nodeId"]]
            if nid not in new_by_node:
                fail(f"{sheet}: nodeId {nid!r} missing in v1.1.0")
                continue
            nrow = new_by_node[nid]
            old_target = (
                json.loads(str(orow[o_idx["target"]])) if orow[o_idx["target"]] else {}
            )
            old_signals = (
                json.loads(str(orow[o_idx["signalCodes"]]))
                if orow[o_idx["signalCodes"]]
                else {}
            )
            new_resp = (
                json.loads(str(nrow[n_idx["responses"]]))
                if nrow[n_idx["responses"]]
                else {}
            )
            data_type = str(orow[o_idx["dataType"]] or "").strip().lower()
            enum_type = str(orow[o_idx["enumerationType"]] or "").strip()

            for k, v in old_target.items():
                if k not in new_resp:
                    fail(f"{sheet} {nid}: old target key {k!r} missing in responses")
                elif new_resp[k].get("target", "") != str(v or ""):
                    fail(
                        f"{sheet} {nid}: target {k!r}={v!r} ≠ "
                        f"new {new_resp[k].get('target')!r}"
                    )
            for k, v in old_signals.items():
                if k not in new_resp:
                    fail(f"{sheet} {nid}: signals key {k!r} missing")
                elif new_resp[k].get("signals", []) != list(v or []):
                    fail(
                        f"{sheet} {nid}: signals {k!r}={v!r} ≠ "
                        f"new {new_resp[k].get('signals')!r}"
                    )
            if data_type == "enumeration" and enum_type:
                for k, body in new_resp.items():
                    if k == "*":
                        continue
                    exp = _expected_score(enum_map, enum_type, k)
                    if body.get("score") != exp:
                        fail(
                            f"{sheet} {nid}: response {k!r} score="
                            f"{body.get('score')} expected {exp}"
                        )
            checked += 1
        print(f"  {sheet:<20}  {checked:>5} rows checked  ✓")

    # CHECK 3: no legacy DSL tokens leftover
    print()
    print("─" * 78)
    print("CHECK 3 — Algorithms have no legacy DSL tokens leftover")
    print("─" * 78)
    n_rows = list(new["Algorithms"].iter_rows(values_only=True))
    n_idx = {h: i for i, h in enumerate(n_rows[0])}
    if "criteriaMap" in n_rows[0]:
        fail("criteriaMap column still present in v1.1.0 Algorithms sheet")
    else:
        print("  criteriaMap column dropped ✓")
    leak = 0
    for r in n_rows[1:]:
        if not any(c is not None and str(c).strip() != "" for c in r):
            continue
        aid = r[n_idx["algorithmId"]]
        s = r[n_idx["algorithm"]]
        if not s:
            continue
        for pat, label in LEGACY_TOKEN_PATTERNS:
            if re.search(pat, str(s), flags=re.IGNORECASE):
                fail(f"Algorithm {aid}: legacy token {label!r} not translated")
                leak += 1
                break
    if leak == 0:
        print("  No legacy tokens found in algorithms  ✓")

    # CHECK 4: per-algorithm semantic equivalence
    print()
    print("─" * 78)
    print(
        f"CHECK 4 — Per-algorithm semantic equivalence ({TRIALS} random "
        f"trials each)"
    )
    print("─" * 78)
    group_members = _build_group_members(old)
    old_algos = _algos(old)
    new_algos = _algos(new)

    random.seed(RANDOM_SEED)
    passes = 0
    mismatches: list[tuple] = []

    for aid, legacy_dsl in old_algos.items():
        if not legacy_dsl:
            continue
        if aid not in new_algos:
            mismatches.append((aid, "missing in v1.1.0"))
            continue
        new_dsl = new_algos[aid]
        legacy_py = _lower_legacy(legacy_dsl)
        new_py = _lower_v110(new_dsl)

        fact_ids = set(re.findall(r"facts\.get\('([^']+)',", legacy_py))
        fact_ids |= set(re.findall(r"scores\.get\('([^']+)',", new_py))
        group_ids = set(re.findall(r"groups\.get\('([^']+)',", legacy_py))
        group_ids |= set(re.findall(r"groups\.get\('([^']+)',", new_py))
        for gid in group_ids:
            fact_ids |= group_members.get(gid, set())
        groups_for_eval = {
            gid: group_members.get(gid, set()) for gid in group_ids
        }

        try:
            c1 = compile(legacy_py, "<legacy>", "eval")
            c2 = compile(new_py, "<v110>", "eval")
        except SyntaxError as e:
            mismatches.append((aid, f"compile: {e}"))
            continue

        diverged = None
        for trial in range(TRIALS):
            truth = {fid: bool(random.getrandbits(1)) for fid in fact_ids}
            scores_v = {fid: (1 if v else 0) for fid, v in truth.items()}
            try:
                # Globals so generator-expression scope sees them
                r1 = bool(
                    eval(
                        c1,
                        {
                            "facts": truth,
                            "groups": groups_for_eval,
                            "sum": sum,
                            "set": set,
                        },
                    )
                )
                r2 = bool(
                    eval(
                        c2,
                        {
                            "scores": scores_v,
                            "groups": groups_for_eval,
                            "sum": sum,
                            "set": set,
                        },
                    )
                )
            except Exception as e:  # noqa: BLE001
                mismatches.append((aid, f"runtime: {e}"))
                diverged = "ERR"
                break
            if r1 != r2:
                diverged = (trial, truth, r1, r2)
                break
        if diverged is None:
            passes += 1
        elif diverged != "ERR":
            mismatches.append((aid, diverged, legacy_dsl[:160], new_dsl[:160]))

    total_translatable = sum(1 for v in old_algos.values() if v)
    print(f"  Algorithms with non-empty DSL: {total_translatable}")
    print(f"  Passed equivalence:            {passes}")
    print(f"  Mismatches:                    {len(mismatches)}")
    if mismatches:
        for m in mismatches[:5]:
            fail(f"Algorithm equivalence failure: {m}")

    # Final summary
    print()
    print("═" * 78)
    if not failures:
        print(
            "  ✓✓✓  ALL CHECKS PASSED — v1.1.0 is semantically equivalent "
            "to v1.0.5"
        )
        print("═" * 78)
        return 0
    print(f"  ✗  {len(failures)} FAILURES")
    for f in failures[:30]:
        print(f"    - {f}")
    if len(failures) > 30:
        print(f"    ... and {len(failures) - 30} more")
    print("═" * 78)
    return 1


def main() -> int:
    if len(sys.argv) != 3:
        print(
            "usage: verify_v110_workbook.py <v1.0.5.xlsx> <v1.1.0.xlsx>",
            file=sys.stderr,
        )
        return 2
    return verify(Path(sys.argv[1]), Path(sys.argv[2]))


if __name__ == "__main__":
    raise SystemExit(main())
