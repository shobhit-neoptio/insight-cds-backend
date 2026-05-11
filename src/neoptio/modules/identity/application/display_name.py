"""Resolve a clinician-friendly display name for an account.

Lives in identity (an account/provider concern) rather than in any consumer
module so reporting, audit, and any future module that needs to render an
acting user can share the same fallback chain:

  1. Provider.display_name (if a provider profile is linked).
  2. Provider.first_name + last_name composite.
  3. Account.email.
  4. ``user:<account_id>`` literal (last-resort placeholder).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.modules.identity.infrastructure.models import AccountModel, ProviderModel


async def resolve_account_display_name(
    session: AsyncSession,
    *,
    account_id: uuid.UUID,
    provider_id: uuid.UUID | None,
) -> str:
    """Return the best human-readable name for `account_id`.

    Never raises — falls back to ``user:<account_id>`` so callers can use
    the result directly without defensive try/except.
    """
    if provider_id is not None:
        row = await session.execute(
            select(ProviderModel).where(ProviderModel.id == provider_id)
        )
        provider = row.scalar_one_or_none()
        if provider is not None:
            if provider.display_name:
                return provider.display_name
            full = " ".join(
                part for part in (provider.first_name, provider.last_name) if part
            ).strip()
            if full:
                return full

    row = await session.execute(
        select(AccountModel).where(AccountModel.id == account_id)
    )
    account = row.scalar_one_or_none()
    if account is not None and getattr(account, "email", None):
        return account.email

    return f"user:{account_id}"


__all__ = ["resolve_account_display_name"]
