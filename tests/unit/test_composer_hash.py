"""Integrity-hash unit tests for the reporting Composer.

These cover the pure hashing primitives so we can catch accidental drift
that would otherwise only be visible through full end-to-end golden tests:

  * `_sha256_canonical` must ignore `snapshot_generated_at`, `integrity_hash`
    and `template_version_id` on the integrity block so re-composing the
    same source data always produces the same hash.
  * `_sha256_canonical` must be stable under key reordering (canonical JSON).
  * `_run_fingerprint` must fold in every response and every session status.
  * `_classify_verdict` must correctly categorise criterion bundles for
    pathway rows.
"""

from __future__ import annotations

import uuid

from neoptio.modules.reporting.application import composer
from neoptio.modules.reporting.domain.snapshot import (
    CriterionComponent,
    CriterionEvidence,
)


def test_sha256_canonical_ignores_dynamic_integrity_fields():
    payload_a = {
        "report_schema_version": "1",
        "blocks": [
            {"id": "subject", "data": {"patient_id": "p1"}},
            {
                "id": "integrity",
                "data": {
                    "integrity_hash": "a" * 64,
                    "template_version_id": str(uuid.uuid4()),
                    "snapshot_generated_at": "2025-01-01T00:00:00+00:00",
                    "model_version_id": "mv-1",
                    "ontology_version": "1.0",
                    "run_fingerprint": "fp-1",
                    "schema_version": "1",
                },
            },
        ],
    }
    payload_b = {
        "report_schema_version": "1",
        "blocks": [
            {"id": "subject", "data": {"patient_id": "p1"}},
            {
                "id": "integrity",
                "data": {
                    "integrity_hash": "b" * 64,  # different placeholder
                    "template_version_id": None,  # different value
                    "snapshot_generated_at": "2099-12-31T23:59:59+00:00",
                    "model_version_id": "mv-1",
                    "ontology_version": "1.0",
                    "run_fingerprint": "fp-1",
                    "schema_version": "1",
                },
            },
        ],
    }
    assert composer._sha256_canonical(payload_a) == composer._sha256_canonical(payload_b)


def test_sha256_canonical_changes_when_content_changes():
    base = {
        "report_schema_version": "1",
        "blocks": [
            {"id": "subject", "data": {"patient_id": "p1"}},
            {"id": "integrity", "data": {
                "integrity_hash": "", "model_version_id": "mv",
                "ontology_version": "1.0", "run_fingerprint": "fp",
                "schema_version": "1", "snapshot_generated_at": "2025-01-01T00:00:00",
            }},
        ],
    }
    changed = {
        "report_schema_version": "1",
        "blocks": [
            {"id": "subject", "data": {"patient_id": "p2"}},  # different patient
            {"id": "integrity", "data": {
                "integrity_hash": "", "model_version_id": "mv",
                "ontology_version": "1.0", "run_fingerprint": "fp",
                "schema_version": "1", "snapshot_generated_at": "2025-01-01T00:00:00",
            }},
        ],
    }
    assert composer._sha256_canonical(base) != composer._sha256_canonical(changed)


def test_sha256_canonical_stable_under_key_reorder():
    a = {"report_schema_version": "1", "blocks": [{"id": "subject", "foo": 1, "bar": 2}]}
    b = {"blocks": [{"bar": 2, "foo": 1, "id": "subject"}], "report_schema_version": "1"}
    assert composer._sha256_canonical(a) == composer._sha256_canonical(b)


def test_classify_verdict_all_variants():
    def crit(met: bool) -> CriterionEvidence:
        return CriterionEvidence(
            label="X", met=met, rule_type="boolean",
            components=[CriterionComponent(node_id="n1")],
        )

    assert composer._classify_verdict([]) == "screened"
    assert composer._classify_verdict([crit(False), crit(False)]) == "not_met"
    assert composer._classify_verdict([crit(True), crit(False)]) == "partial"
    assert composer._classify_verdict([crit(True), crit(True)]) == "rule_out"


def test_run_fingerprint_is_deterministic_and_sensitive_to_inputs():
    class _R:
        def __init__(self, node_id: str, val: str, score: int = 0) -> None:
            self.node_id = node_id
            self.response_value = val
            self.score = score

    class _S:
        def __init__(self, sid: uuid.UUID, code: str, status: str) -> None:
            self.id = sid
            self.assessment_code = code
            self.status = status

    sid1 = uuid.uuid4()
    sid2 = uuid.uuid4()
    b1 = composer._SourceBundle()
    b1.model_version_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    b1.sessions = [_S(sid1, "PHQ", "completed"), _S(sid2, "GAD", "completed")]
    b1.responses_by_session = {sid1: [_R("n1", "yes", 1), _R("n2", "no", 0)]}
    b2 = composer._SourceBundle()
    b2.model_version_id = b1.model_version_id
    b2.sessions = list(b1.sessions)
    b2.responses_by_session = {sid1: [_R("n1", "yes", 1), _R("n2", "no", 0)]}

    assert composer._run_fingerprint(b1) == composer._run_fingerprint(b2)
    b2.responses_by_session[sid1][0] = _R("n1", "no", 0)  # different answer
    assert composer._run_fingerprint(b1) != composer._run_fingerprint(b2)


def test_hash_excluded_integrity_fields_documented():
    """Renaming or adding a render-time field on the integrity block must be
    a deliberate decision: this test pins the names that DO NOT contribute
    to the content hash so any change shows up in code review."""
    assert composer.HASH_EXCLUDED_INTEGRITY_FIELDS == frozenset(
        {"integrity_hash", "template_version_id", "snapshot_generated_at"}
    )


def test_initials_and_age_helpers_are_safe():
    assert composer._initials("Alice", "Baker") == "AB"
    assert composer._initials("", "") == "--"
    assert composer._initials(None, None) == "--"  # type: ignore[arg-type]

    from datetime import date

    dob = date(2000, 1, 1)
    assert composer._age_years(dob) >= 25
