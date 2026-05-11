"""FastAPI authentication dependencies."""

from __future__ import annotations

import uuid

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from neoptio.infrastructure.auth.jwt import verify_access_token
from neoptio.shared_kernel.errors import ForbiddenError, UnauthorizedError

_bearer_scheme = HTTPBearer(auto_error=False)


class CurrentUser:
    """Parsed identity from a verified JWT."""

    def __init__(
        self,
        account_id: uuid.UUID,
        provider_id: uuid.UUID | None,
        org_id: uuid.UUID | None,
        permissions: list[str],
        is_platform_admin: bool = False,
    ) -> None:
        self.account_id = account_id
        self.provider_id = provider_id
        self.org_id = org_id
        self.permissions = permissions
        self.is_platform_admin = is_platform_admin

    def has_permission(self, permission: str) -> bool:
        if self.is_platform_admin:
            return True
        return permission in self.permissions


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> CurrentUser:
    if credentials is None:
        raise UnauthorizedError("Missing authorization header")

    payload = verify_access_token(credentials.credentials)

    account_id = uuid.UUID(payload["sub"])
    provider_id_raw = payload.get("provider_id")
    provider_id = uuid.UUID(provider_id_raw) if provider_id_raw else None
    org_id_raw = payload.get("org_id")
    org_id = uuid.UUID(org_id_raw) if org_id_raw else None
    permissions = payload.get("permissions", [])

    is_platform_admin = payload.get("is_platform_admin", False)

    return CurrentUser(
        account_id=account_id,
        provider_id=provider_id,
        org_id=org_id,
        permissions=permissions,
        is_platform_admin=is_platform_admin,
    )


def require_permission(permission: str):
    """Factory for a dependency that checks a specific permission."""

    async def _check(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.has_permission(permission):
            raise ForbiddenError(f"Permission '{permission}' required")
        return user

    return _check


def require_platform_admin():
    """Dependency that ensures the user is a platform admin."""

    async def _check(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.is_platform_admin:
            raise ForbiddenError("Platform admin access required")
        return user

    return _check
