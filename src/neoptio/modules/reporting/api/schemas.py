"""Pydantic request/response schemas for the reporting API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    root_session_id: uuid.UUID
    patient_id: uuid.UUID
    episode_id: uuid.UUID | None = None
    task_id: uuid.UUID
    status: str
    supersedes_id: uuid.UUID | None = None
    supersede_reason: str | None = None
    revoke_reason: str | None = None
    revoked_by: uuid.UUID | None = None
    revoked_at: datetime | None = None
    archived_at: datetime | None = None
    archived_by: uuid.UUID | None = None
    snapshot_schema_version: str
    integrity_hash: str
    model_version_id: uuid.UUID
    ontology_version: str
    run_fingerprint: str
    issued_by: str
    issue_trigger: str
    created_at: datetime


class ReportAddendumResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    report_id: uuid.UUID
    author_id: uuid.UUID
    author_display_name: str
    body: str
    signed_at: datetime
    integrity_hash: str
    created_at: datetime


class ReportDetailResponse(BaseModel):
    report: ReportResponse
    snapshot: dict[str, Any]
    template: dict[str, Any]
    template_version_id: uuid.UUID | None = None
    template_source: str  # "org" | "system" | "default"
    addendums: list[ReportAddendumResponse] = Field(default_factory=list)


class ReportListResponse(BaseModel):
    items: list[ReportResponse]
    total: int
    page: int
    page_size: int


class GenerateReportRequest(BaseModel):
    root_session_id: uuid.UUID


class RevokeReportRequest(BaseModel):
    reason: str


class AddAddendumRequest(BaseModel):
    body: str
