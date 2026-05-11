"""
Tenant resolution middleware.

On each request, extracts org_id from the authenticated user's JWT,
looks up the organization slug, and sets the PostgreSQL search_path
to ``tenant_{slug}, shared`` for the duration of the request.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.shared_kernel.types import TenantContext


async def set_tenant_search_path(session: AsyncSession, ctx: TenantContext) -> None:
    """Set search_path for the current database session."""
    await session.execute(
        text(f'SET search_path TO "{ctx.schema_name}", shared')
    )


@contextlib.asynccontextmanager
async def tenant_scope(session: AsyncSession, schema_name: str) -> AsyncIterator[None]:
    """Temporarily scope a session to a tenant schema using SET LOCAL.

    SET LOCAL is transaction-scoped: it automatically resets when the
    transaction commits or rolls back, so callers don't need to restore
    the search_path manually.
    """
    await session.execute(
        text(f'SET LOCAL search_path TO "{schema_name}", shared')
    )
    yield
