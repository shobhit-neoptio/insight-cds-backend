from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, MetaData
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SHARED_SCHEMA = "shared"

naming_convention = {
    "ix": "ix_%(column_0_label)s", # index      
    "uq": "uq_%(table_name)s_%(column_0_name)s", # unique constraint
    "ck": "ck_%(table_name)s_%(constraint_name)s", # check constraint
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s", # foreign key
    "pk": "pk_%(table_name)s", # primary key
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SharedBase(DeclarativeBase):
    """Base class for tables in the shared schema."""

    metadata = MetaData(schema=SHARED_SCHEMA, naming_convention=naming_convention)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )


class TenantBase(DeclarativeBase):
    """Base class for tables in per-tenant schemas."""

    metadata = MetaData(naming_convention=naming_convention)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )


class TimestampMixin:
    """Mixin adding created_at / updated_at columns."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
