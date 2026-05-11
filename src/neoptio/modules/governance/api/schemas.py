"""Pydantic schemas for the governance API."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, Field


# ── Template ─────────────────────────────────────────────────────────────


class CreateTemplateRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=100)
    name: str = Field(..., min_length=1, max_length=300)
    description: str | None = None


class TemplateSummary(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None = None
    # `active_version_id`/`active_version`/`active_status` are the **derived**
    # platform-default (latest approved system-scope version) — not the
    # per-org active version. Derived on read; not stored on the model. The
    # stored `report_templates.active_version_id` column is kept for legacy
    # FE compatibility but is no longer authoritative.
    active_version_id: uuid.UUID | None = None
    active_version: str | None = None
    active_status: str | None = None
    versions_count: int = 0
    created_at: str


class TemplateDetail(TemplateSummary):
    created_by: uuid.UUID
    updated_at: str


# ── Template Version ─────────────────────────────────────────────────────


class CreateVersionRequest(BaseModel):
    version: str = Field(..., min_length=1, max_length=30)
    template_type: str = Field(..., min_length=1)
    category: str | None = None

    # NOTE on legacy content fields (`content_type`/`content_html`/
    # `theme_name`/`sections_json`/`bindings_json`): these predate the v1
    # Reporting presentation contract (`config_json` + `TemplateConfig`).
    # They are accepted for backward compatibility with the legacy template
    # views still shipped in Studio. New tooling MUST use `config_json`.
    # They will be removed in a Phase-5 migration once the legacy views are
    # retired.
    content_type: str = "jinja2"
    content_html: str | None = None
    theme_name: str | None = "default"
    sections_json: Any | None = None
    bindings_json: Any | None = None

    # Reporting v1 presentation contract (Layer-4) — the canonical config.
    config_json: dict | None = None
    scope: str = "org"
    org_id: uuid.UUID | None = None
    preview_snapshot_id: uuid.UUID | None = None


class UpdateVersionRequest(BaseModel):
    """Allowed mutations on a draft version.

    `template_type`, `category`, `scope`, `org_id` are intentionally NOT
    here — they are immutable after creation. To "rebrand" a draft, clone
    it as a new version. This keeps audit lineage clean and stops a single
    row from oscillating between unrelated taxonomies.
    """

    # Legacy content fields — see `CreateVersionRequest` deprecation note.
    content_html: str | None = None
    theme_name: str | None = None
    sections_json: Any | None = None
    bindings_json: Any | None = None

    config_json: dict | None = None
    preview_snapshot_id: uuid.UUID | None = None


class ReviewRequest(BaseModel):
    review_notes: str | None = None


class VersionSummary(BaseModel):
    id: uuid.UUID
    template_id: uuid.UUID
    version: str
    version_number: int
    template_type: str
    category: str | None = None
    status: str
    content_type: str = "jinja2"
    theme_name: str | None = None
    scope: str = "system"
    org_id: uuid.UUID | None = None
    submitted_at: str | None = None
    submitted_by: uuid.UUID | None = None
    reviewed_at: str | None = None
    reviewed_by: uuid.UUID | None = None
    created_by: uuid.UUID
    created_at: str


class VersionDetail(VersionSummary):
    # Legacy content fields preserved for the existing Studio template views.
    content_html: str | None = None
    sections_json: Any | None = None
    bindings_json: Any | None = None

    config_json: dict | None = None
    preview_snapshot_id: uuid.UUID | None = None
    review_notes: str | None = None
    retired_at: str | None = None
    retired_by: uuid.UUID | None = None
    updated_at: str


# ── Compliance + Preview ────────────────────────────────────────────────


class ComplianceReportSchema(BaseModel):
    ok: bool
    errors: list[str] = []
    warnings: list[str] = []


class PreviewRequest(BaseModel):
    snapshot_id: uuid.UUID | None = None
    config_json: dict | None = None


class PreviewResponse(BaseModel):
    snapshot: dict
    template: dict
    compliance: ComplianceReportSchema


# ── Dashboard ────────────────────────────────────────────────────────────


class GovernanceSummary(BaseModel):
    template_count: int = 0
    pending_count: int = 0
    approved_count: int = 0
    draft_count: int = 0


class StatusTransitionResponse(BaseModel):
    id: uuid.UUID
    status: str
    transitioned_at: str
