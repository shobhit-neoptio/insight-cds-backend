"""Assessment domain enums."""

from __future__ import annotations

from enum import Enum


class ModelStatus(str, Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    RETIRED = "retired"


class ModuleType(str, Enum):
    ASSESSMENT = "assessment"
    THERAPY = "therapy"
    COACHING = "coaching"


class DataType(str, Enum):
    ENUMERATION = "enumeration"
    CONVERSATION = "conversation"
    STATEMENT = "statement"
    INTEGER = "integer"


class AlgorithmEvent(str, Enum):
    ASSESSMENT = "ASSESSMENT"
    FINDING = "FINDING"


class SessionStatus(str, Enum):
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    INTERRUPTED = "interrupted"
    ABANDONED = "abandoned"
