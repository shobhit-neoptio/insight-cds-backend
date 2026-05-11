"""Tenant schema lifecycle — create / drop / list schemas."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def create_tenant_schema(session: AsyncSession, slug: str) -> str:
    schema = f"tenant_{slug}"
    await session.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema}"))
    await session.commit()
    return schema


async def drop_tenant_schema(session: AsyncSession, slug: str) -> None:
    schema = f"tenant_{slug}"
    await session.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
    await session.commit()


async def list_tenant_schemas(session: AsyncSession) -> list[str]:
    result = await session.execute(
        text(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name LIKE 'tenant_%' ORDER BY schema_name"
        )
    )
    return [row[0] for row in result.fetchall()]
