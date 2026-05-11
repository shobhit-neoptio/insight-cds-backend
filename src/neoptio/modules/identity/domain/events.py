"""Identity domain events."""

from __future__ import annotations

import uuid

from neoptio.shared_kernel.events import DomainEvent


def account_registered(account_id: uuid.UUID, email: str) -> DomainEvent:
    return DomainEvent(
        event_type="identity.account_registered",
        aggregate_id=account_id,
        payload={"email": email},
    )


def provider_created(provider_id: uuid.UUID, account_id: uuid.UUID) -> DomainEvent:
    return DomainEvent(
        event_type="identity.provider_created",
        aggregate_id=provider_id,
        payload={"account_id": str(account_id)},
    )


def org_created(org_id: uuid.UUID, slug: str, created_by: uuid.UUID | None = None) -> DomainEvent:
    return DomainEvent(
        event_type="identity.org_created",
        aggregate_id=org_id,
        payload={"slug": slug, "created_by": str(created_by) if created_by else None},
    )


def login_success(account_id: uuid.UUID, org_id: uuid.UUID | None = None) -> DomainEvent:
    return DomainEvent(
        event_type="identity.login_success",
        aggregate_id=account_id,
        payload={"org_id": str(org_id) if org_id else None},
    )


def login_failure(email: str, reason: str) -> DomainEvent:
    return DomainEvent(
        event_type="identity.login_failure",
        aggregate_id=uuid.UUID(int=0),
        payload={"email": email, "reason": reason},
    )


def member_added(
    member_role_id: uuid.UUID,
    provider_id: uuid.UUID,
    org_id: uuid.UUID,
    role_id: uuid.UUID,
    assigned_by: uuid.UUID | None = None,
) -> DomainEvent:
    return DomainEvent(
        event_type="identity.member_added",
        aggregate_id=member_role_id,
        payload={
            "provider_id": str(provider_id),
            "org_id": str(org_id),
            "role_id": str(role_id),
            "assigned_by": str(assigned_by) if assigned_by else None,
        },
    )


def role_changed(
    member_role_id: uuid.UUID, role_id: uuid.UUID, assigned_by: uuid.UUID | None = None
) -> DomainEvent:
    return DomainEvent(
        event_type="identity.role_changed",
        aggregate_id=member_role_id,
        payload={
            "role_id": str(role_id),
            "assigned_by": str(assigned_by) if assigned_by else None,
        },
    )
