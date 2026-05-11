from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> uuid.UUID:
    return uuid.uuid4()


@dataclass
class BaseRecord:
    """Lightweight base for append-only or immutable records (id + created_at only)."""

    id: uuid.UUID = field(default_factory=new_uuid)
    created_at: datetime = field(default_factory=utcnow)


@dataclass
class BaseEntity(BaseRecord):
    """Base for mutable entities (id + created_at + updated_at)."""

    updated_at: datetime = field(default_factory=utcnow)
