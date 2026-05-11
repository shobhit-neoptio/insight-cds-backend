"""Identity domain entities — pure Python, no framework dependencies."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from neoptio.modules.identity.domain.enums import (
    AccountStatus,
    InvitationStatus,
    MembershipStatus,
    OnboardingInvitationStatus,
    OrgStatus,
)
from neoptio.modules.identity.domain.value_objects import Email, Slug
from neoptio.shared_kernel.entity import BaseEntity


@dataclass
class Account(BaseEntity):
    email: Email = field(default_factory=lambda: Email("placeholder@example.com"))
    password_hash: str | None = None
    mfa_secret_enc: bytes | None = None
    mfa_backup_codes_enc: bytes | None = None
    auth_provider: str = "local"
    status: AccountStatus = AccountStatus.ACTIVE
    is_platform_admin: bool = False
    failed_login_count: int = 0
    locked_until: datetime | None = None
    token_version: int = 0
    last_login_at: datetime | None = None


@dataclass
class Provider(BaseEntity):
    account_id: uuid.UUID = field(default_factory=uuid.uuid4)
    first_name: str = ""
    last_name: str = ""
    display_name: str = ""
    phone: str = ""

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


@dataclass
class Organization(BaseEntity):
    name: str = ""
    slug: Slug = field(default_factory=lambda: Slug("placeholder"))
    tier: str = "standard"
    status: OrgStatus = OrgStatus.ACTIVE
    settings: dict = field(default_factory=dict)
    is_test_org: bool = False

    @property
    def schema_name(self) -> str:
        return self.slug.schema_name


@dataclass
class OrgMemberRole(BaseEntity):
    provider_id: uuid.UUID = field(default_factory=uuid.uuid4)
    org_id: uuid.UUID = field(default_factory=uuid.uuid4)
    role_id: uuid.UUID = field(default_factory=uuid.uuid4)
    assigned_by: uuid.UUID | None = None
    status: MembershipStatus = MembershipStatus.ACTIVE
    joined_at: datetime | None = None


@dataclass
class Role(BaseEntity):
    org_id: uuid.UUID = field(default_factory=uuid.uuid4)
    name: str = ""
    description: str = ""
    permissions: list[str] = field(default_factory=list)
    is_system_role: bool = False


@dataclass
class IdentifierType(BaseEntity):
    org_id: uuid.UUID | None = None
    name: str = ""
    is_required: bool = False
    scope: str = "org"
    description: str = ""
    applies_to: str = "both"


@dataclass
class ProviderIdentifier(BaseEntity):
    member_role_id: uuid.UUID = field(default_factory=uuid.uuid4)
    identifier_type_id: uuid.UUID = field(default_factory=uuid.uuid4)
    value: str = ""


@dataclass
class Invitation(BaseEntity):
    org_id: uuid.UUID = field(default_factory=uuid.uuid4)
    email: str = ""
    invited_by: uuid.UUID = field(default_factory=uuid.uuid4)
    role_id: uuid.UUID = field(default_factory=uuid.uuid4)
    status: InvitationStatus = InvitationStatus.PENDING
    token_hash: str = ""
    expires_at: datetime | None = None
    accepted_at: datetime | None = None


@dataclass
class OrgOnboardingInvitation(BaseEntity):
    email: str = ""
    invited_by: uuid.UUID = field(default_factory=uuid.uuid4)
    status: OnboardingInvitationStatus = OnboardingInvitationStatus.PENDING
    token_hash: str = ""
    expires_at: datetime | None = None
    pre_config: dict | None = None
    accepted_at: datetime | None = None
    org_id: uuid.UUID | None = None
