from __future__ import annotations

from enum import Enum
from typing import TypeVar


class DomainError(Exception):
    """Base for all domain-layer errors."""

    def __init__(self, message: str, code: str = "DOMAIN_ERROR") -> None:
        self.message = message
        self.code = code
        super().__init__(message)


class EntityNotFoundError(DomainError):
    def __init__(self, entity: str, id: str) -> None:
        super().__init__(f"{entity} {id} not found", code="NOT_FOUND")


class ValidationError(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="VALIDATION_ERROR")


class UnauthorizedError(DomainError):
    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(message, code="UNAUTHORIZED")


class ForbiddenError(DomainError):
    def __init__(self, message: str = "Insufficient permissions") -> None:
        super().__init__(message, code="FORBIDDEN")


_E = TypeVar("_E", bound=Enum)


def parse_enum(enum_cls: type[_E], value: str, label: str = "value") -> _E:
    """Safely parse a string into an Enum member, raising ValidationError on failure."""
    try:
        return enum_cls(value)
    except ValueError:
        allowed = ", ".join(m.value for m in enum_cls)
        raise ValidationError(f"Invalid {label}: '{value}'. Allowed: {allowed}")
