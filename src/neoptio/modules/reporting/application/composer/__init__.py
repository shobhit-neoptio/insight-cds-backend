"""Composer — turn immutable source data into a ReportSnapshot.

Purity guarantees (do not break):
  * No DB writes.
  * No LLM, no keyword scanning, no free-text parsing.
  * Inputs determine outputs exactly: re-running against the same DB state
    yields the same `integrity_hash`.
  * The only source-of-truth facts read are:
      - screening_sessions (root + descendants)
      - screening_responses
      - screening_results (evaluations, findings_positive, assessments_recommended)
      - clinical_model_versions / clinical_assessments / clinical_findings /
        clinical_algorithms (for labels, criteria structure, icd10, etc.)
      - patients / episodes / tasks (subject block only)

Public surface:

  * :func:`compose` — builds a snapshot for a root session and returns a
    :class:`ComposeResult` (snapshot + integrity hash + resolved patient/
    episode IDs + rich metadata).
  * :class:`ComposerError` — raised for known, recoverable failures.

The composer used to be a single 1.3kLOC module. It is now a package with
one file per snapshot block; the underscore-prefixed helpers below are
re-exported so existing unit tests (which intentionally exercise the
private implementation surface) keep passing.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from ...domain.snapshot import (
    SNAPSHOT_SCHEMA_VERSION,
    IntegrityBlock,
    IntegrityData,
    ReportSnapshot,
)
from ._appendix import _build_appendix_block
from ._bundle import ComposerError, _load_bundle, _SourceBundle
from ._coverage import _build_coverage_block
from ._findings import (
    _build_findings_blocks,
    _classify_verdict,
    _extract_criteria_from_algorithm,
    _facts_referenced_by_algorithm,
)
from ._hashing import (
    HASH_EXCLUDED_INTEGRITY_FIELDS,
    run_fingerprint as _run_fingerprint,
    sha256_canonical as _sha256_canonical,
)
from ._metrics import (
    _build_engagement,
    _build_reasoning_trace,
    _build_research_metrics,
)
from ._safety import _build_safety_block
from ._signals import _build_signals_block
from ._subject import _age_years, _build_subject_block, _initials
from ._truthy import is_no, is_yes

if TYPE_CHECKING:
    from neoptio.modules.clinical.infrastructure.models import EpisodeModel, PatientModel


_DEFAULT_OPTIONAL_BLOCKS: tuple[str, ...] = ("reasoning_trace", "research_metrics")


@dataclass(frozen=True)
class ComposeResult:
    """Everything :func:`compose` produces in one structured value.

    `patient_id` and `episode_id` are surfaced separately so the caller
    (typically :mod:`reporting_service`) can persist the report row
    without re-walking the task → episode → care_plan → patient chain
    that the loader already resolved.
    """

    snapshot: ReportSnapshot
    integrity_hash: str
    model_version_id: uuid.UUID
    ontology_version: str
    run_fingerprint: str
    patient_id: uuid.UUID
    episode_id: uuid.UUID | None
    metadata: dict[str, str] = field(default_factory=dict)


async def compose(
    session: AsyncSession,
    *,
    root_session_id: uuid.UUID,
    include_optional: tuple[str, ...] = _DEFAULT_OPTIONAL_BLOCKS,
) -> ComposeResult:
    """Compose a :class:`ReportSnapshot` for a root screening session."""

    bundle = await _load_bundle(session, root_session_id)

    subject_block = _build_subject_block(bundle)
    coverage_block = _build_coverage_block(bundle)
    impressions_block, pathways_block = _build_findings_blocks(bundle)
    signals_block = await _build_signals_block(session, bundle)
    safety_block = _build_safety_block(bundle)
    appendix_block = _build_appendix_block(bundle)
    engagement = _build_engagement(bundle)

    now = datetime.now(timezone.utc)
    fingerprint = _run_fingerprint(bundle)

    integrity = IntegrityBlock(
        data=IntegrityData(
            integrity_hash="",  # filled in after hashing the rest
            model_version_id=str(bundle.model_version_id),
            ontology_version=bundle.ontology_version,
            run_fingerprint=fingerprint,
            schema_version=SNAPSHOT_SCHEMA_VERSION,
            snapshot_generated_at=now,
        )
    )

    blocks: list = [
        subject_block,
        impressions_block,
        pathways_block,
        signals_block,
        safety_block,
        coverage_block,
        integrity,
        appendix_block,
    ]
    if "research_metrics" in include_optional:
        blocks.append(_build_research_metrics(bundle))
    if "reasoning_trace" in include_optional:
        blocks.append(_build_reasoning_trace(bundle))

    snapshot = ReportSnapshot(
        report_schema_version=SNAPSHOT_SCHEMA_VERSION,
        blocks=blocks,
        engagement=engagement,
    )

    # Deterministic hash: dump without the integrity_hash field, then patch
    # it back in so the snapshot row carries its own hash inline.
    raw = snapshot.model_dump(mode="json")
    integrity_hash = _sha256_canonical(raw)
    for b in raw["blocks"]:
        if b.get("id") == "integrity":
            b["data"]["integrity_hash"] = integrity_hash

    final = ReportSnapshot.model_validate(raw)

    return ComposeResult(
        snapshot=final,
        integrity_hash=integrity_hash,
        model_version_id=bundle.model_version_id,
        ontology_version=bundle.ontology_version,
        run_fingerprint=fingerprint,
        patient_id=bundle.patient.id,
        episode_id=bundle.episode.id if bundle.episode is not None else None,
        metadata={
            "model_version_id": str(bundle.model_version_id),
            "ontology_version": bundle.ontology_version,
            "run_fingerprint": fingerprint,
        },
    )


__all__ = [
    "ComposerError",
    "ComposeResult",
    "HASH_EXCLUDED_INTEGRITY_FIELDS",
    "compose",
    "is_no",
    "is_yes",
    # Re-exports of private helpers exercised by unit tests.
    "_SourceBundle",
    "_age_years",
    "_build_findings_blocks",
    "_classify_verdict",
    "_extract_criteria_from_algorithm",
    "_facts_referenced_by_algorithm",
    "_initials",
    "_run_fingerprint",
    "_sha256_canonical",
]
