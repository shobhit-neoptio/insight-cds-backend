"""Tenant schema provisioning and multi-tenant Alembic helpers."""

from __future__ import annotations

import logging
import re

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.schema import CreateTable

from neoptio.infrastructure.persistence.base_model import TenantBase

logger = logging.getLogger("neoptio.tenant")

_SAFE_IDENTIFIER = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}[a-z0-9]$")


def _validate_slug(slug: str) -> str:
    """Reject slugs that could break SQL identifier interpolation."""
    if not _SAFE_IDENTIFIER.match(slug):
        raise ValueError(f"Invalid tenant slug: {slug!r}")
    return f"tenant_{slug}"


_SHARED_FK_TARGETS = ["accounts", "identifier_types"]


def _create_tables_sync(sync_conn, schema_name: str) -> None:
    """Create tenant tables, resolving cross-schema FK targets first.

    TenantBase models reference SharedBase tables via ForeignKey (e.g.
    ``shared.accounts``).  SQLAlchemy cannot resolve those FKs because
    the two DeclarativeBases have separate MetaData instances.  We fix
    this by reflecting the referenced shared tables into TenantBase's
    MetaData so the FK sort and DDL compile succeed.
    """
    TenantBase.metadata.reflect(
        bind=sync_conn,
        schema="shared",
        only=_SHARED_FK_TARGETS,
        extend_existing=True,
    )

    sync_conn.execute(text(f'SET search_path TO "{schema_name}", shared'))
    TenantBase.metadata.create_all(bind=sync_conn, checkfirst=True)


async def create_tenant_schema(session: AsyncSession, slug: str) -> None:
    schema_name = _validate_slug(slug)
    await session.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema_name}"'))

    # Importing each tenant-scoped module's models registers them with
    # ``TenantBase.metadata`` so ``create_all`` below picks them up. Keep this
    # list in sync with all modules that own tenant-scoped tables.
    from neoptio.modules.clinical.infrastructure import models as _clinical_models  # noqa: F401
    from neoptio.modules.identity.infrastructure import tenant_models as _identity_tenant_models  # noqa: F401
    from neoptio.modules.assessment.infrastructure import models as _assessment_models  # noqa: F401
    from neoptio.modules.reporting.infrastructure import models as _reporting_models  # noqa: F401

    conn = await session.connection()
    await conn.run_sync(_create_tables_sync, schema_name)

    logger.info("Created tenant schema with clinical + audit tables: %s", schema_name)


async def list_tenant_schemas(session: AsyncSession) -> list[str]:
    result = await session.execute(
        text(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name LIKE 'tenant_%' ORDER BY schema_name"
        )
    )
    return [row[0] for row in result.fetchall()]


async def drop_tenant_schema(session: AsyncSession, slug: str) -> None:
    schema_name = _validate_slug(slug)
    await session.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
    logger.info("Dropped tenant schema: %s", schema_name)
