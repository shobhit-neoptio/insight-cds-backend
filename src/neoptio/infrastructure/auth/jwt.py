"""JWT token creation and verification."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt

from neoptio.config import settings
from neoptio.shared_kernel.errors import UnauthorizedError


def create_access_token(
    account_id: uuid.UUID,
    provider_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    permissions: list[str] | None = None,
    is_platform_admin: bool = False,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=settings.jwt_access_token_expire_minutes)
    payload: dict = {
        "sub": str(account_id),
        "exp": expire,
        "iat": now,
        "type": "access",
    }
    if provider_id:
        payload["provider_id"] = str(provider_id)
    if org_id:
        payload["org_id"] = str(org_id)
    if permissions:
        payload["permissions"] = permissions
    if is_platform_admin:
        payload["is_platform_admin"] = True
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def create_refresh_token(account_id: uuid.UUID, token_version: int = 0) -> str:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=settings.jwt_refresh_token_expire_days)
    payload = {
        "sub": str(account_id),
        "exp": expire,
        "iat": now,
        "type": "refresh",
        "ver": token_version,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except JWTError as e:
        raise UnauthorizedError(f"Invalid token: {e}") from e


def verify_access_token(token: str) -> dict:
    payload = decode_token(token)
    if payload.get("type") != "access":
        raise UnauthorizedError("Not an access token")
    return payload


def verify_refresh_token(token: str) -> dict:
    payload = decode_token(token)
    if payload.get("type") != "refresh":
        raise UnauthorizedError("Not a refresh token")
    return payload


def create_password_reset_token(account_id: uuid.UUID, token_version: int) -> str:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(hours=1)
    payload = {
        "sub": str(account_id),
        "exp": expire,
        "iat": now,
        "type": "password_reset",
        "ver": token_version,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def verify_password_reset_token(token: str) -> dict:
    payload = decode_token(token)
    if payload.get("type") != "password_reset":
        raise UnauthorizedError("Not a password reset token")
    return payload


def create_email_verification_token(account_id: uuid.UUID) -> str:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(hours=24)
    payload = {
        "sub": str(account_id),
        "exp": expire,
        "iat": now,
        "type": "email_verification",
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def verify_email_verification_token(token: str) -> dict:
    payload = decode_token(token)
    if payload.get("type") != "email_verification":
        raise UnauthorizedError("Not a verification token")
    return payload
