# Observatory ontology fixtures

These three files were the original CDS signal ontology bundled with the
Observatory module:

- `signals.json` — signal dictionary (191 SIG_* codes)
- `question_signal_map.json` — question -> signal mappings (744 entries)
- `signal_finding_map.json` — signal <-> finding edges, used by the legacy
  `finding_backfill` mechanism

They are no longer loaded at runtime. The signals foundation (see
`docs/architecture/ADR-signals-foundation.md`) replaced them with:

- A version-scoped `clinical_signals` table populated from the workbook
  `Signals` sheet.
- A `clinical_question_signals` table populated from the `signalCodes` column
  on the Level 0-3 Facts sheets.
- On-demand derivation of signal->finding edges from `clinical_algorithms`
  JSONB (no persistence, no backfill).

These files live here as historical reference data and golden fixtures for
tests that compare against the original sim-system ontology.
