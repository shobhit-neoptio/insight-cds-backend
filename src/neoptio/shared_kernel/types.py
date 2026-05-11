from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class TenantContext:
    """Carries the resolved tenant for the current request."""

    org_id: uuid.UUID
    schema_name: str

    @staticmethod
    def from_slug(org_id: uuid.UUID, slug: str) -> TenantContext:
        return TenantContext(org_id=org_id, schema_name=f"tenant_{slug}")
