# Clinical authoring — v1.1.0 workbook → DB

This folder hosts the authoring loop for the v1.1.0 clinical model. The
v1.1.0 contract collapses three previously-parallel authoring inputs
(positional `target` columns, the `signalCodes` column, and the
`criteriaMap` JSONB) into one nested `responses` JSONB per question:

```jsonc
"responses": {
  "Yes": { "target": "L0_INTRO_Q002", "signals": ["SIG_DEP"], "score": 1 },
  "No":  { "target": "L0_CONSENT_DECLINED", "signals": [],    "score": 0 }
}
```

Algorithm leaves now live under a unified `expr` AST with the operations
`score`, `sum`, `sum_group`, `wsum`, `count`, `count_group`, `count_of`
and the comparator family `gte / lte / eq / gt / lt / between` — the
shape the engine, composer and Studio AlgorithmTree all consume.

## Files

| File                       | Purpose                                                              |
| -------------------------- | -------------------------------------------------------------------- |
| `reimport_workbook.py`     | One-shot DB import: parser → validator → writer → publish (optional).|
| `verify_v110_workbook.py`  | Pre-flight check: parses the xlsx, lints v1.1.0 contract violations. |
| `finding_relationships.csv`| Per-finding differential / co-occurring edges (still authored as CSV).|

The legacy v1.0.x scripts (`bootstrap_from_sim_system.py`,
`convert_positional_to_jsonb.py`, `port_criteria_map_from_sim.py`,
`seed_clinical_criteria_map.py`, `import_signals_from_sim.py`,
`criteria_map.csv`) have been retired with the v1.1.0 cutover.

## Authoring loop

1. Edit the workbook (`InsightCDS-Clinical-Model-v1.1.0.xlsx`) — every
   Level N Facts sheet has a `responses` column carrying the JSONB; the
   Algorithms sheet has a `description` column.
2. Run the verifier first to catch shape mistakes before the DB import:
   ```bash
   cd backend
   python scripts/clinical_authoring/verify_v110_workbook.py \
     --xlsx ../InsightCDS-Clinical-Model-v1.1.0.xlsx
   ```
3. Import to the DB and publish in one step:
   ```bash
   python scripts/clinical_authoring/reimport_workbook.py \
     --xlsx ../InsightCDS-Clinical-Model-v1.1.0.xlsx \
     --model-id INSIGHT-CDS \
     --version 1.1.0 \
     --publish
   ```
   Without `--publish` the new version lands as `draft`. The script
   refuses to overwrite an already-imported `(model_id, version)` pair —
   bump the version string instead.
4. Re-run the verifier against the imported model + xlsx pair as a
   post-import audit (the verifier diffs JSONB to xlsx).

## What the validator now enforces (Stage R1)

- Every Facts row carries a `responses` object whose keys match the
  enumeration values authored for that node's `enumeration_type`.
- Every value carries `target` (resolvable to a sibling node, EXIT, or
  empty for sequential fall-through), `signals` (every code must exist
  in the Signals sheet), and `score` (integer ≥ 0).
- Algorithms parse cleanly into the v1.1.0 AST (legacy DSL strings are
  auto-translated; pure positional/CSV `target` columns are rejected).
- The `criteriaMap` column is no longer accepted on the Algorithms
  sheet — criterion enrichment is derived directly from the AST by the
  reporting composer.

## Verifying a report

After importing + publishing, run a screening session (or recompose a
session) and confirm:

- "FINDING TRIGGERED" banner on the Clinical Impressions card.
- Per-criterion SYMPTOM / DESCRIPTION / QUESTION / SCORE / MET table.
- Related Clinical Considerations panel for findings whose
  `finding_relationships.csv` rows seeded.
- Per-criterion sparkline tied to the AST-derived threshold (e.g.
  `9/9 (need 6+)` for a `count_group(...) >= 6`).
