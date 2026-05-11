"""Identity infrastructure — SQLAlchemy models for the shared schema."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import BYTEA, INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from neoptio.infrastructure.persistence.base_model import SharedBase, TimestampMixin
from neoptio.modules.identity.domain.enums import (
    AccountStatus,
    InvitationStatus,
    MembershipStatus,
    OnboardingInvitationStatus,
    OrgStatus,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AccountModel(SharedBase, TimestampMixin):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in AccountStatus)})",
            name="ck_accounts_status",
        ),
    )

    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(256), nullable=True)
    mfa_secret_enc: Mapped[bytes | None] = mapped_column(BYTEA, nullable=True)
    mfa_backup_codes_enc: Mapped[bytes | None] = mapped_column(BYTEA, nullable=True)
    auth_provider: Mapped[str] = mapped_column(String(50), nullable=False, default="local")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    provider: Mapped[ProviderModel | None] = relationship(back_populates="account", uselist=False)


class ProviderModel(SharedBase, TimestampMixin):
    __tablename__ = "providers"

    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shared.accounts.id"),
        unique=True,
        nullable=False,
    )
    first_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    last_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    display_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(30), nullable=False, default="")

    account: Mapped[AccountModel] = relationship(back_populates="provider")
    member_roles: Mapped[list[OrgMemberRoleModel]] = relationship(
        back_populates="provider", foreign_keys="[OrgMemberRoleModel.provider_id]"
    )


class OrganizationModel(SharedBase, TimestampMixin):
    __tablename__ = "organizations"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in OrgStatus)})",
            name="ck_organizations_status",
        ),
        CheckConstraint(
            "tier IN ('standard', 'enterprise')",
            name="ck_organizations_tier",
        ),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    tier: Mapped[str] = mapped_column(String(20), nullable=False, default="standard")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    settings: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    is_test_org: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    roles: Mapped[list[RoleModel]] = relationship(back_populates="organization")
    member_roles: Mapped[list[OrgMemberRoleModel]] = relationship(back_populates="organization")


class OrgMemberRoleModel(SharedBase):
    __tablename__ = "org_member_roles"
    __table_args__ = (
        UniqueConstraint("provider_id", "org_id"),
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in MembershipStatus)})",
            name="ck_org_member_roles_status",
        ),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.providers.id"), nullable=False
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.organizations.id"), nullable=False
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.roles.id"), nullable=False
    )
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.providers.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    provider: Mapped[ProviderModel] = relationship(back_populates="member_roles", foreign_keys=[provider_id])
    organization: Mapped[OrganizationModel] = relationship(back_populates="member_roles")
    role: Mapped[RoleModel] = relationship(back_populates="member_roles")


class RoleModel(SharedBase, TimestampMixin):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("org_id", "name"),)

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.organizations.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    permissions: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    is_system_role: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    organization: Mapped[OrganizationModel] = relationship(back_populates="roles")
    member_roles: Mapped[list[OrgMemberRoleModel]] = relationship(back_populates="role")


class IdentifierTypeModel(SharedBase):
    __tablename__ = "identifier_types"
    __table_args__ = (UniqueConstraint("org_id", "name"),)

    org_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.organizations.id"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    scope: Mapped[str] = mapped_column(String(20), nullable=False, default="org")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    applies_to: Mapped[str] = mapped_column(String(20), nullable=False, default="both")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class ProviderIdentifierModel(SharedBase, TimestampMixin):
    __tablename__ = "provider_identifiers"
    __table_args__ = (UniqueConstraint("member_role_id", "identifier_type_id"),)

    member_role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.org_member_roles.id"), nullable=False
    )
    identifier_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.identifier_types.id"), nullable=False
    )
    value: Mapped[str] = mapped_column(String(500), nullable=False, default="")


class InvitationModel(SharedBase):
    __tablename__ = "invitations"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in InvitationStatus)})",
            name="ck_invitations_status",
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.organizations.id"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    invited_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.providers.id"), nullable=False
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.roles.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    token_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class OrgOnboardingInvitationModel(SharedBase):
    __tablename__ = "org_onboarding_invitations"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({', '.join(repr(s.value) for s in OnboardingInvitationStatus)})",
            name="ck_org_onboarding_invitations_status",
        ),
    )

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    invited_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.accounts.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    token_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    pre_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    org_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.organizations.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class PlatformAuditLogModel(SharedBase):
    """Platform-level audit trail for auth/account events (no org context).

    Org-scoped events are stored in tenant_{slug}.audit_log instead.
    """

    __tablename__ = "platform_audit_log"
    __table_args__ = (Index("ix_platform_audit_type_created", "org_id", "event_type", "created_at"),)

    account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.accounts.id"), nullable=True
    )
    org_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shared.organizations.id"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(INET, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
