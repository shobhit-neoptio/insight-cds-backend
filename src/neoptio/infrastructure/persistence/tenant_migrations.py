"""
Multi-tenant Alembic strategy.

Usage:
    python -m neoptio.infrastructure.persistence.tenant_migrations

This script applies tenant-scoped migrations to each tenant schema.
It discovers all 'tenant_*' schemas and runs the tenant Alembic config
against each one.

For now this is a placeholder — the actual tenant migration chain will
be created when the clinical module is built. This establishes the pattern.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from neoptio.config import settings

logger = logging.getLogger("neoptio.tenant_migrations")


async def get_tenant_schemas() -> list[str]:
    engine = create_async_engine(settings.database_url)
    async with engine.begin() as conn:
        result = await conn.execute(
            text(
                "SELECT schema_name FROM information_schema.schemata "
                "WHERE schema_name LIKE 'tenant_%' ORDER BY schema_name"
            )
        )
        schemas = [row[0] for row in result.fetchall()]
    await engine.dispose()
    return schemas


async def run_tenant_migrations() -> None:
    schemas = await get_tenant_schemas()
    if not schemas:
        logger.info("No tenant schemas found. Nothing to migrate.")
        return

    logger.info("Found %d tenant schema(s): %s", len(schemas), ", ".join(schemas))

    for schema in schemas:
        logger.info("Migrating schema: %s", schema)
        # Placeholder: when the clinical module adds tenant-scoped tables,
        # this will run Alembic with search_path set to the tenant schema.
        engine = create_async_engine(settings.database_url)
        async with engine.begin() as conn:
            result = await conn.execute(
                text(
                    "SELECT 1 FROM information_schema.schemata "
                    f"WHERE schema_name = '{schema}'"
                )
            )
            exists = result.scalar() is not None
            if exists:
                logger.info("  Schema %s verified OK", schema)
            else:
                logger.warning("  Schema %s not found!", schema)
        await engine.dispose()

    logger.info("Tenant migration complete.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_tenant_migrations())
