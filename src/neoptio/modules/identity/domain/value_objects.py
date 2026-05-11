"""Identity domain value objects — immutable, equality by value."""

from __future__ import annotations

import re
from dataclasses import dataclass

from neoptio.shared_kernel.errors import ValidationError


@dataclass(frozen=True)
class Email:
    value: str

    def __post_init__(self) -> None:
        pattern = r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$"
        normalised = self.value.lower().strip()
        if not re.match(pattern, normalised):
            raise ValidationError(f"Invalid email: {self.value}")
        object.__setattr__(self, "value", normalised)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True)
class Slug:
    value: str

    def __post_init__(self) -> None:
        pattern = r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$"
        if not re.match(pattern, self.value):
            raise ValidationError(
                f"Invalid slug '{self.value}': must be 3-64 lowercase alphanumeric or hyphens"
            )

    @classmethod
    def from_name(cls, name: str) -> str:
        """Generate a valid slug string from an org name."""
        slug = name.lower().strip()
        slug = re.sub(r"[^a-z0-9]+", "-", slug)
        slug = slug.strip("-")
        if not slug:
            raise ValidationError("Cannot generate slug from name: no alphanumeric characters")
        if len(slug) < 3:
            slug = slug.ljust(3, "x")
        if len(slug) > 64:
            slug = slug[:64].rstrip("-")
        return slug

    @property
    def schema_name(self) -> str:
        return f"tenant_{self.value}"

    def __str__(self) -> str:
        return self.value
