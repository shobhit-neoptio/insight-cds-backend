"""Observatory domain enums."""

from __future__ import annotations

from enum import Enum


class SignalState(str, Enum):
    PRESENT = "present"
    ABSENT = "absent"
    NOT_ASSESSED = "not_assessed"


class ConfidenceLevel(str, Enum):
    HIGH = "high"
    MODERATE = "moderate"
    PRELIMINARY = "preliminary"
    INSUFFICIENT = "insufficient"
