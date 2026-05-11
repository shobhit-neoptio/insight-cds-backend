"""Pure unit tests for the governance-route helpers.

Covers:
  * `_derive_active_version` — the new "active per scope" derivation that
    replaced the stored `active_version_id` (which conflated scopes).
  * `_synthetic_preview_snapshot` — must return a snapshot the FE
    BlockRegistry can paint without errors. We just sanity-check the shape
    here; deep snapshot-validity is the renderer test's job.
  * `UpdateVersionRequest` immutability — `template_type` / `category` are
    no longer accepted as mutations.
  * `CreateVersionRequest` still accepts the legacy/deprecated content
    fields for backward compatibility with the legacy Studio template
    views, but `config_json` is what the resolver consumes.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from neoptio.modules.governance.api.routes import (
    _derive_active_version,
    _synthetic_preview_snapshot,
)
from neoptio.modules.governance.api.schemas import (
    CreateVersionRequest,
    UpdateVersionRequest,
)
from neoptio.modules.reporting.domain.snapshot import ALL_BLOCK_IDS


@dataclass
class _Ver:
    """Minimal stand-in for `ReportTemplateVersionModel` — only the fields
    `_derive_active_version` reads."""

    id: uuid.UUID
    version: str
    version_number: int
    scope: str
    status: str
    retired_at: datetime | None


def _v(scope: str, status: str, n: int, *, retired: bool = False) -> _Ver:
    return _Ver(
        id=uuid.uuid4(),
        version=f"v{n}",
        version_number=n,
        scope=scope,
        status=status,
        retired_at=datetime.now(timezone.utc) if retired else None,
    )


# ── _derive_active_version ─────────────────────────────────────────────


def test_derive_active_returns_none_when_no_versions() -> None:
    assert _derive_active_version([]) is None  # type: ignore[arg-type]


def test_derive_active_returns_none_when_only_drafts() -> None:
    versions = [_v("system", "draft", 1), _v("org", "pending_review", 2)]
    assert _derive_active_version(versions) is None  # type: ignore[arg-type]


def test_derive_active_picks_latest_approved_system() -> None:
    a = _v("system", "approved", 1)
    b = _v("system", "approved", 3)
    c = _v("system", "approved", 2)
    out = _derive_active_version([a, b, c])  # type: ignore[arg-type]
    assert out is b


def test_derive_active_ignores_org_scope_for_summary() -> None:
    """The summary view has no org context, so org-scope approvals should
    NOT be treated as the platform "active" version."""
    sys_v = _v("system", "approved", 2)
    org_v = _v("org", "approved", 5)
    out = _derive_active_version([sys_v, org_v])  # type: ignore[arg-type]
    assert out is sys_v


def test_derive_active_ignores_retired() -> None:
    fresh = _v("system", "approved", 2)
    retired = _v("system", "approved", 5, retired=True)
    out = _derive_active_version([retired, fresh])  # type: ignore[arg-type]
    assert out is fresh


def test_derive_active_ignores_pending_and_drafts() -> None:
    approved = _v("system", "approved", 2)
    draft_higher = _v("system", "draft", 9)
    pending_higher = _v("system", "pending_review", 10)
    out = _derive_active_version([draft_higher, pending_higher, approved])  # type: ignore[arg-type]
    assert out is approved


# ── _synthetic_preview_snapshot ────────────────────────────────────────


def test_synthetic_preview_snapshot_round_trips_through_strict_schema() -> None:
    """Critical regression guard: an earlier draft hand-built blocks with
    the wrong field names (`block.subject` instead of `block.data`,
    missing `kind`/`spec_driven` discriminators), which would crash the
    Vue renderer the moment a clinician opened the builder. Round-trip
    through `ReportSnapshot` so any shape drift fails this test loudly,
    not in production."""

    from neoptio.modules.reporting.domain.snapshot import ReportSnapshot

    snap_dict = _synthetic_preview_snapshot()
    assert snap_dict["report_schema_version"] == "1"

    snap = ReportSnapshot.model_validate(snap_dict)
    block_ids = {b.id for b in snap.blocks}

    assert block_ids.issubset(set(ALL_BLOCK_IDS))
    required = {
        "subject",
        "clinical_impressions",
        "additional_pathways",
        "safety",
        "integrity",
    }
    assert required.issubset(block_ids)

    # Each block must carry the discriminators the FE renderer reads.
    for block in snap.blocks:
        block_dump = block.model_dump()
        assert "kind" in block_dump
        assert "spec_driven" in block_dump

    assert snap.engagement.narrative_prompts_total >= snap.engagement.narrative_responses_with_text


# ── UpdateVersionRequest ───────────────────────────────────────────────


def test_update_version_request_silently_ignores_immutable_fields() -> None:
    """`template_type`, `category`, `scope`, `org_id` are intentionally not
    in the model. Pydantic v2's default `extra='ignore'` drops them so old
    FE clients keep working but never accidentally mutate the taxonomy."""

    payload: dict[str, Any] = {
        "template_type": "should_be_ignored",
        "category": "ignored",
        "scope": "system",
        "org_id": str(uuid.uuid4()),
        "config_json": {"enabled_blocks": ["subject"]},
    }
    body = UpdateVersionRequest(**payload)

    assert body.config_json == {"enabled_blocks": ["subject"]}
    dumped = body.model_dump(exclude_unset=True)
    assert "template_type" not in dumped
    assert "category" not in dumped
    assert "scope" not in dumped
    assert "org_id" not in dumped


# ── CreateVersionRequest ───────────────────────────────────────────────


def test_create_version_request_preserves_legacy_content_fields_for_backcompat() -> None:
    """The legacy Studio template views still POST `content_html`,
    `theme_name`, `sections_json`, `bindings_json`. We accept them but the
    new builder must never write them."""

    body = CreateVersionRequest(
        version="1.0",
        template_type="clinical_report",
        scope="system",
        content_html="<p>legacy</p>",
        theme_name="brand-A",
        sections_json={"foo": 1},
        bindings_json={"bar": 2},
        config_json={"enabled_blocks": ["subject"]},
    )
    assert body.content_html == "<p>legacy</p>"
    assert body.theme_name == "brand-A"
    assert body.config_json == {"enabled_blocks": ["subject"]}
