"""Data transfer objects for the assessment module."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field


@dataclass
class ImportSummaryDTO:
    model_version_id: uuid.UUID
    modules: int
    assessments: int
    questions: int
    enumerations: int
    algorithms: int
    findings: int
    finding_relationships: int


@dataclass
class ValidationErrorDTO:
    stage: str
    sheet: str
    row: int | None
    message: str
    raw_value: str = ""
    identifier: str = ""


@dataclass
class ImportResultDTO:
    status: str
    model_version_id: uuid.UUID | None = None
    summary: ImportSummaryDTO | None = None
    errors: list[ValidationErrorDTO] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
