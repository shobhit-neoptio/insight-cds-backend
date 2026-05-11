"""Shared FastAPI dependencies available to all module routers."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.infrastructure.auth.middleware import CurrentUser, get_current_user
from neoptio.infrastructure.persistence.database import get_session
from neoptio.infrastructure.persistence.tenant_middleware import set_tenant_search_path
from neoptio.shared_kernel.errors import ForbiddenError
from neoptio.shared_kernel.types import TenantContext


async def get_db(session: AsyncSession = Depends(get_session)) -> AsyncGenerator[AsyncSession, None]:
    """Yields a bare async session (no tenant scope)."""
    yield session


async def get_tenant(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TenantContext:
    """Resolves the tenant context from the current user's JWT org_id by looking up the real slug."""
    if user.org_id is None:
        raise ForbiddenError("No organization selected")

    from neoptio.modules.identity.infrastructure.models import OrganizationModel

    result = await session.execute(
        select(OrganizationModel.slug).where(OrganizationModel.id == user.org_id)
    )
    slug = result.scalar_one_or_none()
    if slug is None:
        raise ForbiddenError("Organization not found")

    return TenantContext(org_id=user.org_id, schema_name=f"tenant_{slug}")


async def get_tenant_session(
    session: AsyncSession = Depends(get_session),
    tenant: TenantContext = Depends(get_tenant),
) -> AsyncGenerator[AsyncSession, None]:
    """Yields a session with search_path set to the tenant schema."""
    await set_tenant_search_path(session, tenant)
    yield session
