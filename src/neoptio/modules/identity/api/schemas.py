"""Identity API schemas — Pydantic request/response models with camelCase aliases."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from neoptio.modules.identity.application.dtos import (
    AccountDTO,
    FullProfileDTO,
    InvitationDTO,
    LoginResultDTO,
    MembershipDTO,
    OnboardingInvitationDTO,
    OnboardingResultDTO,
    OnboardingValidationDTO,
    OrganizationDTO,
    ProfileMembershipDTO,
    ProviderDTO,
    ProviderIdentifierDTO as IdentityProviderIdentifierDTO,
    RoleDTO,
    TokenPairDTO,
)


class CamelModel(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        alias_generator=lambda s: "".join(
            w.capitalize() if i else w for i, w in enumerate(s.split("_"))
        ),
    )


# ── Auth Requests ──


class RegisterRequest(CamelModel):
    email: str
    password: str
    first_name: str = Field(alias="firstName")
    last_name: str = Field(alias="lastName")
    org_slug: str | None = Field(None, alias="orgSlug")


class LoginRequest(CamelModel):
    email: str
    password: str


class SelectOrgRequest(CamelModel):
    org_id: uuid.UUID = Field(alias="orgId")


class RefreshRequest(CamelModel):
    refresh_token: str = Field(alias="refreshToken")


class VerifyEmailRequest(CamelModel):
    token: str


class ResendVerificationRequest(CamelModel):
    email: str


class ForgotPasswordRequest(CamelModel):
    email: str


class ResetPasswordRequest(CamelModel):
    token: str
    new_password: str = Field(alias="newPassword")


class UpdateProfileRequest(CamelModel):
    first_name: str | None = Field(None, alias="firstName")
    last_name: str | None = Field(None, alias="lastName")
    display_name: str | None = Field(None, alias="displayName")
    phone: str | None = None


class CreateOrgRequest(CamelModel):
    name: str
    slug: str


class AddMemberRequest(CamelModel):
    provider_id: uuid.UUID = Field(alias="providerId")
    role_name: str = Field("provider", alias="roleName")


class AssignRoleRequest(CamelModel):
    role_id: uuid.UUID = Field(alias="roleId")


class CreateRoleRequest(CamelModel):
    name: str
    description: str = ""
    permissions: list[str] = Field(default_factory=list)


class UpdateRoleRequest(CamelModel):
    name: str | None = None
    description: str | None = None
    permissions: list[str] | None = None


# ── Responses ──


class MessageResponse(CamelModel):
    message: str


class AccountResponse(CamelModel):
    id: uuid.UUID
    email: str
    status: str
    is_platform_admin: bool = Field(alias="isPlatformAdmin")
    created_at: datetime = Field(alias="createdAt")
    last_login_at: datetime | None = Field(None, alias="lastLoginAt")

    @classmethod
    def from_dto(cls, dto: AccountDTO) -> AccountResponse:
        return cls(
            id=dto.id,
            email=dto.email,
            status=dto.status,
            isPlatformAdmin=dto.is_platform_admin,
            createdAt=dto.created_at,
            lastLoginAt=dto.last_login_at,
        )


class ProviderResponse(CamelModel):
    id: uuid.UUID
    account_id: uuid.UUID = Field(alias="accountId")
    first_name: str = Field(alias="firstName")
    last_name: str = Field(alias="lastName")
    display_name: str = Field(alias="displayName")
    phone: str

    @classmethod
    def from_dto(cls, dto: ProviderDTO) -> ProviderResponse:
        return cls(
            id=dto.id,
            accountId=dto.account_id,
            firstName=dto.first_name,
            lastName=dto.last_name,
            displayName=dto.display_name,
            phone=dto.phone,
        )


class OrgResponse(CamelModel):
    id: uuid.UUID
    name: str
    slug: str
    tier: str
    status: str

    @classmethod
    def from_dto(cls, dto: OrganizationDTO) -> OrgResponse:
        return cls(id=dto.id, name=dto.name, slug=dto.slug, tier=dto.tier, status=dto.status)


class TokenResponse(CamelModel):
    access_token: str = Field(alias="accessToken")
    refresh_token: str = Field(alias="refreshToken")

    @classmethod
    def from_dto(cls, dto: TokenPairDTO) -> TokenResponse:
        return cls(accessToken=dto.access_token, refreshToken=dto.refresh_token)


class LoginResponse(CamelModel):
    account: AccountResponse
    provider: ProviderResponse | None = None
    tokens: TokenResponse | None = None
    requires_org_selection: bool = Field(False, alias="requiresOrgSelection")
    available_orgs: list[OrgResponse] = Field(default_factory=list, alias="availableOrgs")

    @classmethod
    def from_dto(cls, dto: LoginResultDTO) -> LoginResponse:
        return cls(
            account=AccountResponse.from_dto(dto.account),
            provider=ProviderResponse.from_dto(dto.provider) if dto.provider else None,
            tokens=TokenResponse.from_dto(dto.tokens) if dto.tokens else None,
            requiresOrgSelection=dto.requires_org_selection,
            availableOrgs=[OrgResponse.from_dto(o) for o in dto.available_orgs],
        )


class ProviderIdentifierResponse(CamelModel):
    id: uuid.UUID
    identifier_type_id: uuid.UUID = Field(alias="identifierTypeId")
    identifier_type_name: str = Field(alias="identifierTypeName")
    value: str
    is_required: bool = Field(False, alias="isRequired")
    description: str = ""
    applies_to: str = Field("both", alias="appliesTo")

    @classmethod
    def from_dto(cls, dto: IdentityProviderIdentifierDTO) -> ProviderIdentifierResponse:
        return cls(
            id=dto.id,
            identifierTypeId=dto.identifier_type_id,
            identifierTypeName=dto.identifier_type_name,
            value=dto.value,
            isRequired=dto.is_required,
            description=dto.description,
            appliesTo=dto.applies_to,
        )


class ProfileMembershipResponse(CamelModel):
    membership_id: uuid.UUID = Field(alias="membershipId")
    org_id: uuid.UUID = Field(alias="orgId")
    org_name: str = Field(alias="orgName")
    status: str
    joined_at: datetime | None = Field(None, alias="joinedAt")
    role: RoleResponse | None = None

    @classmethod
    def from_dto(cls, dto: ProfileMembershipDTO) -> ProfileMembershipResponse:
        return cls(
            membershipId=dto.membership_id,
            orgId=dto.org_id,
            orgName=dto.org_name,
            status=dto.status,
            joinedAt=dto.joined_at,
            role=RoleResponse.from_dto(dto.role) if dto.role else None,
        )


class ProfileResponse(CamelModel):
    account: AccountResponse
    provider: ProviderResponse | None = None
    membership: ProfileMembershipResponse | None = None
    identifiers: list[ProviderIdentifierResponse] = Field(default_factory=list, alias="identifiers")


class ChangePasswordRequest(CamelModel):
    current_password: str = Field(alias="currentPassword")
    new_password: str = Field(alias="newPassword")


class UpdateIdentifiersRequest(CamelModel):
    identifiers: list[dict] = Field(default_factory=list)


class RoleResponse(CamelModel):
    id: uuid.UUID
    org_id: uuid.UUID = Field(alias="orgId")
    name: str
    description: str
    permissions: list[str]
    is_system_role: bool = Field(alias="isSystemRole")

    @classmethod
    def from_dto(cls, dto: RoleDTO) -> RoleResponse:
        return cls(
            id=dto.id,
            orgId=dto.org_id,
            name=dto.name,
            description=dto.description,
            permissions=dto.permissions,
            isSystemRole=dto.is_system_role,
        )


class MemberResponse(CamelModel):
    membership_id: uuid.UUID = Field(alias="membershipId")
    provider: ProviderResponse | None = None
    email: str | None = None
    status: str
    role: RoleResponse | None = None


class AuditEntryResponse(CamelModel):
    id: str
    account_id: str | None = Field(None, alias="accountId")
    actor_email: str | None = Field(None, alias="actorEmail")
    event_type: str = Field(alias="eventType")
    detail: dict | None = None
    ip_address: str | None = Field(None, alias="ipAddress")
    user_agent: str | None = Field(None, alias="userAgent")
    created_at: str | None = Field(None, alias="createdAt")


class AuditLogPageResponse(CamelModel):
    items: list[AuditEntryResponse]
    total: int
    limit: int
    offset: int


# ── Invitations ──


class SendInvitationRequest(CamelModel):
    email: str
    role_id: uuid.UUID = Field(alias="roleId")


class AcceptInvitationRequest(CamelModel):
    token: str


class InvitationResponse(CamelModel):
    id: uuid.UUID
    org_id: uuid.UUID = Field(alias="orgId")
    email: str
    role_id: uuid.UUID = Field(alias="roleId")
    status: str
    expires_at: datetime | None = Field(None, alias="expiresAt")
    created_at: datetime = Field(alias="createdAt")

    @classmethod
    def from_dto(cls, dto: InvitationDTO) -> InvitationResponse:
        return cls(
            id=dto.id,
            orgId=dto.org_id,
            email=dto.email,
            roleId=dto.role_id,
            status=dto.status,
            expiresAt=dto.expires_at,
            createdAt=dto.created_at,
        )


# ── Org Onboarding ──


class OnboardingPreConfig(CamelModel):
    org_name: str | None = Field(None, alias="orgName")
    tier: str | None = None
    notes: str | None = None


class SendOnboardingInvitationRequest(CamelModel):
    email: str
    pre_config: OnboardingPreConfig | None = Field(None, alias="preConfig")

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        import re
        v = v.strip().lower()
        if not re.match(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$", v):
            raise ValueError("Invalid email address")
        return v


class OnboardingInvitationResponse(CamelModel):
    id: uuid.UUID
    email: str
    invited_by: uuid.UUID = Field(alias="invitedBy")
    status: str
    expires_at: datetime | None = Field(None, alias="expiresAt")
    pre_config: dict | None = Field(None, alias="preConfig")
    accepted_at: datetime | None = Field(None, alias="acceptedAt")
    org_id: uuid.UUID | None = Field(None, alias="orgId")
    created_at: datetime = Field(alias="createdAt")

    @classmethod
    def from_dto(cls, dto: OnboardingInvitationDTO) -> OnboardingInvitationResponse:
        return cls(
            id=dto.id,
            email=dto.email,
            invitedBy=dto.invited_by,
            status=dto.status,
            expiresAt=dto.expires_at,
            preConfig=dto.pre_config,
            acceptedAt=dto.accepted_at,
            orgId=dto.org_id,
            createdAt=dto.created_at,
        )


class OnboardingValidateResponse(CamelModel):
    valid: bool
    email: str
    pre_config: dict | None = Field(None, alias="preConfig")
    account_exists: bool = Field(alias="accountExists")
    display_name: str | None = Field(None, alias="displayName")

    @classmethod
    def from_dto(cls, dto: OnboardingValidationDTO) -> OnboardingValidateResponse:
        return cls(
            valid=dto.valid,
            email=dto.email,
            preConfig=dto.pre_config,
            accountExists=dto.account_exists,
            displayName=dto.display_name,
        )


class OnboardingCompleteRequest(CamelModel):
    token: str
    password: str
    first_name: str | None = Field(None, alias="firstName")
    last_name: str | None = Field(None, alias="lastName")
    phone: str | None = None
    org_name: str = Field(alias="orgName", min_length=1, max_length=200)
    org_slug: str | None = Field(None, alias="orgSlug", min_length=3, max_length=64)
    tier: Literal["standard", "enterprise"] = "standard"


class OnboardingCompleteResponse(CamelModel):
    tokens: TokenResponse
    provider: ProviderResponse
    organization: OrgResponse

    @classmethod
    def from_dto(cls, dto: OnboardingResultDTO) -> OnboardingCompleteResponse:
        return cls(
            tokens=TokenResponse.from_dto(dto.tokens),
            provider=ProviderResponse.from_dto(dto.provider),
            organization=OrgResponse.from_dto(dto.organization),
        )


class CheckSlugResponse(CamelModel):
    available: bool
    slug: str


# ── Governance Member Detail ──


class AdminUpdateProfileRequest(CamelModel):
    first_name: str | None = Field(None, alias="firstName")
    last_name: str | None = Field(None, alias="lastName")
    display_name: str | None = Field(None, alias="displayName")
    phone: str | None = None


class MemberDetailResponse(CamelModel):
    membership_id: uuid.UUID = Field(alias="membershipId")
    status: str
    joined_at: datetime | None = Field(None, alias="joinedAt")
    org_name: str = Field(alias="orgName")
    provider: ProviderResponse | None = None
    account: AccountResponse | None = None
    role: RoleResponse | None = None
    identifiers: list[ProviderIdentifierResponse] = Field(default_factory=list)


# ── Identifier Types ──


class IdentifierTypeResponse(CamelModel):
    id: uuid.UUID
    org_id: uuid.UUID | None = Field(None, alias="orgId")
    name: str
    is_required: bool = Field(alias="isRequired")
    scope: str
    description: str
    applies_to: str = Field(alias="appliesTo")
    created_at: datetime = Field(alias="createdAt")


class CreateIdentifierTypeRequest(CamelModel):
    name: str
    is_required: bool = Field(False, alias="isRequired")
    scope: str = "org"
    description: str = ""
    applies_to: Literal["provider", "patient", "both"] = Field("both", alias="appliesTo")


class UpdateIdentifierTypeRequest(CamelModel):
    name: str | None = None
    is_required: bool | None = Field(None, alias="isRequired")
    scope: str | None = None
    description: str | None = None
    applies_to: Literal["provider", "patient", "both"] | None = Field(None, alias="appliesTo")
