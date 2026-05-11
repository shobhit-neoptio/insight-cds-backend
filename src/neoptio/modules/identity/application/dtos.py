"""Identity application DTOs — data transfer between layers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from neoptio.modules.identity.domain.entities import (
    Account,
    Invitation,
    OrgMemberRole,
    OrgOnboardingInvitation,
    Organization,
    Provider,
    Role,
)


@dataclass
class AccountDTO:
    id: uuid.UUID
    email: str
    status: str
    is_platform_admin: bool
    created_at: datetime
    last_login_at: datetime | None = None

    @classmethod
    def from_entity(cls, e: Account) -> AccountDTO:
        return cls(
            id=e.id,
            email=str(e.email),
            status=e.status.value,
            is_platform_admin=e.is_platform_admin,
            created_at=e.created_at,
            last_login_at=e.last_login_at,
        )


@dataclass
class ProviderDTO:
    id: uuid.UUID
    account_id: uuid.UUID
    first_name: str
    last_name: str
    display_name: str
    phone: str

    @classmethod
    def from_entity(cls, e: Provider) -> ProviderDTO:
        return cls(
            id=e.id,
            account_id=e.account_id,
            first_name=e.first_name,
            last_name=e.last_name,
            display_name=e.display_name,
            phone=e.phone,
        )


@dataclass
class OrganizationDTO:
    id: uuid.UUID
    name: str
    slug: str
    tier: str
    status: str

    @classmethod
    def from_entity(cls, e: Organization) -> OrganizationDTO:
        return cls(
            id=e.id,
            name=e.name,
            slug=str(e.slug),
            tier=e.tier,
            status=e.status.value,
        )


@dataclass
class MembershipDTO:
    id: uuid.UUID
    provider_id: uuid.UUID
    org_id: uuid.UUID
    role_id: uuid.UUID
    status: str

    @classmethod
    def from_entity(cls, e: OrgMemberRole) -> MembershipDTO:
        return cls(
            id=e.id,
            provider_id=e.provider_id,
            org_id=e.org_id,
            role_id=e.role_id,
            status=e.status.value,
        )


@dataclass
class RoleDTO:
    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    description: str
    permissions: list[str]
    is_system_role: bool

    @classmethod
    def from_entity(cls, e: Role) -> RoleDTO:
        return cls(
            id=e.id,
            org_id=e.org_id,
            name=e.name,
            description=e.description,
            permissions=e.permissions,
            is_system_role=e.is_system_role,
        )


@dataclass
class InvitationDTO:
    id: uuid.UUID
    org_id: uuid.UUID
    email: str
    invited_by: uuid.UUID
    role_id: uuid.UUID
    status: str
    expires_at: datetime | None
    created_at: datetime

    @classmethod
    def from_entity(cls, e: Invitation) -> InvitationDTO:
        return cls(
            id=e.id,
            org_id=e.org_id,
            email=e.email,
            invited_by=e.invited_by,
            role_id=e.role_id,
            status=e.status.value,
            expires_at=e.expires_at,
            created_at=e.created_at,
        )


@dataclass
class OnboardingInvitationDTO:
    id: uuid.UUID
    email: str
    invited_by: uuid.UUID
    status: str
    expires_at: datetime | None
    pre_config: dict | None
    accepted_at: datetime | None
    org_id: uuid.UUID | None
    created_at: datetime

    @classmethod
    def from_entity(cls, e: OrgOnboardingInvitation) -> OnboardingInvitationDTO:
        return cls(
            id=e.id,
            email=e.email,
            invited_by=e.invited_by,
            status=e.status.value,
            expires_at=e.expires_at,
            pre_config=e.pre_config,
            accepted_at=e.accepted_at,
            org_id=e.org_id,
            created_at=e.created_at,
        )


@dataclass
class OnboardingValidationDTO:
    valid: bool
    email: str
    pre_config: dict | None
    account_exists: bool
    display_name: str | None = None


@dataclass
class TokenPairDTO:
    access_token: str
    refresh_token: str


@dataclass
class OnboardingResultDTO:
    tokens: TokenPairDTO
    provider: ProviderDTO
    organization: OrganizationDTO


@dataclass
class ProfileMembershipDTO:
    membership_id: uuid.UUID
    org_id: uuid.UUID
    org_name: str
    status: str
    joined_at: datetime | None
    role: RoleDTO | None


@dataclass
class ProviderIdentifierDTO:
    id: uuid.UUID
    identifier_type_id: uuid.UUID
    identifier_type_name: str
    value: str
    is_required: bool = False
    description: str = ""
    applies_to: str = "both"


@dataclass
class FullProfileDTO:
    account: AccountDTO
    provider: ProviderDTO | None
    membership: ProfileMembershipDTO | None = None
    identifiers: list[ProviderIdentifierDTO] = field(default_factory=list)


@dataclass
class LoginResultDTO:
    account: AccountDTO
    provider: ProviderDTO | None
    tokens: TokenPairDTO | None = None
    requires_org_selection: bool = False
    available_orgs: list[OrganizationDTO] = field(default_factory=list)
