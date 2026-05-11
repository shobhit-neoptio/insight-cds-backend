"""Identity infrastructure — concrete SQLAlchemy repository implementations."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from neoptio.modules.identity.domain.entities import (
    Account,
    Invitation,
    OrgMemberRole,
    OrgOnboardingInvitation,
    Organization,
    Provider,
    Role,
)
from neoptio.modules.identity.domain.enums import (
    AccountStatus,
    InvitationStatus,
    MembershipStatus,
    OnboardingInvitationStatus,
    OrgStatus,
)
from neoptio.modules.identity.domain.repositories import (
    AccountRepository,
    InvitationRepository,
    OnboardingInvitationRepository,
    OrgMemberRoleRepository,
    OrganizationRepository,
    PlatformAuditLogRepository,
    ProviderRepository,
    RoleRepository,
    TenantAuditLogRepository,
)
from neoptio.modules.identity.domain.value_objects import Email, Slug
from neoptio.modules.identity.infrastructure.models import (
    AccountModel,
    InvitationModel,
    OrgMemberRoleModel,
    OrgOnboardingInvitationModel,
    OrganizationModel,
    PlatformAuditLogModel,
    ProviderModel,
    RoleModel,
)
from neoptio.modules.identity.infrastructure.tenant_models import TenantAuditLogModel


class SqlAlchemyAccountRepository(AccountRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: AccountModel) -> Account:
        return Account(
            id=m.id,
            email=Email(m.email),
            password_hash=m.password_hash,
            mfa_secret_enc=m.mfa_secret_enc,
            mfa_backup_codes_enc=m.mfa_backup_codes_enc,
            auth_provider=m.auth_provider,
            status=AccountStatus(m.status),
            is_platform_admin=m.is_platform_admin,
            failed_login_count=m.failed_login_count,
            locked_until=m.locked_until,
            token_version=m.token_version,
            last_login_at=m.last_login_at,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def get_by_id(self, account_id: uuid.UUID) -> Account | None:
        m = await self._session.get(AccountModel, account_id)
        return self._to_entity(m) if m else None

    async def get_by_email(self, email: str) -> Account | None:
        result = await self._session.execute(
            select(AccountModel).where(AccountModel.email == email.lower().strip())
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def save(self, account: Account) -> None:
        m = AccountModel(
            id=account.id,
            email=str(account.email),
            password_hash=account.password_hash,
            mfa_secret_enc=account.mfa_secret_enc,
            mfa_backup_codes_enc=account.mfa_backup_codes_enc,
            auth_provider=account.auth_provider,
            status=account.status.value,
            is_platform_admin=account.is_platform_admin,
            failed_login_count=account.failed_login_count,
            locked_until=account.locked_until,
            token_version=account.token_version,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, account: Account) -> None:
        m = await self._session.get(AccountModel, account.id)
        if m is None:
            return
        m.password_hash = account.password_hash
        m.mfa_secret_enc = account.mfa_secret_enc
        m.mfa_backup_codes_enc = account.mfa_backup_codes_enc
        m.status = account.status.value
        m.is_platform_admin = account.is_platform_admin
        m.failed_login_count = account.failed_login_count
        m.locked_until = account.locked_until
        m.token_version = account.token_version
        m.last_login_at = account.last_login_at
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


class SqlAlchemyProviderRepository(ProviderRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: ProviderModel) -> Provider:
        return Provider(
            id=m.id,
            account_id=m.account_id,
            first_name=m.first_name,
            last_name=m.last_name,
            display_name=m.display_name,
            phone=m.phone,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def get_by_id(self, provider_id: uuid.UUID) -> Provider | None:
        m = await self._session.get(ProviderModel, provider_id)
        return self._to_entity(m) if m else None

    async def get_by_account_id(self, account_id: uuid.UUID) -> Provider | None:
        result = await self._session.execute(
            select(ProviderModel).where(ProviderModel.account_id == account_id)
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def save(self, provider: Provider) -> None:
        m = ProviderModel(
            id=provider.id,
            account_id=provider.account_id,
            first_name=provider.first_name,
            last_name=provider.last_name,
            display_name=provider.display_name,
            phone=provider.phone,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, provider: Provider) -> None:
        m = await self._session.get(ProviderModel, provider.id)
        if m is None:
            return
        m.first_name = provider.first_name
        m.last_name = provider.last_name
        m.display_name = provider.display_name
        m.phone = provider.phone
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


class SqlAlchemyOrganizationRepository(OrganizationRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: OrganizationModel) -> Organization:
        return Organization(
            id=m.id,
            name=m.name,
            slug=Slug(m.slug),
            tier=m.tier,
            status=OrgStatus(m.status),
            settings=m.settings or {},
            is_test_org=m.is_test_org,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def get_by_id(self, org_id: uuid.UUID) -> Organization | None:
        m = await self._session.get(OrganizationModel, org_id)
        return self._to_entity(m) if m else None

    async def get_by_slug(self, slug: str) -> Organization | None:
        result = await self._session.execute(
            select(OrganizationModel).where(OrganizationModel.slug == slug)
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def save(self, org: Organization) -> None:
        m = OrganizationModel(
            id=org.id,
            name=org.name,
            slug=str(org.slug),
            tier=org.tier,
            status=org.status.value,
            settings=org.settings,
            is_test_org=org.is_test_org,
        )
        self._session.add(m)
        await self._session.flush()

    async def list_all(self) -> list[Organization]:
        result = await self._session.execute(select(OrganizationModel))
        return [self._to_entity(m) for m in result.scalars().all()]

    async def update(self, org: Organization) -> None:
        m = await self._session.get(OrganizationModel, org.id)
        if m is None:
            return
        m.name = org.name
        m.status = org.status.value
        m.settings = org.settings
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


class SqlAlchemyOrgMemberRoleRepository(OrgMemberRoleRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: OrgMemberRoleModel) -> OrgMemberRole:
        return OrgMemberRole(
            id=m.id,
            provider_id=m.provider_id,
            org_id=m.org_id,
            role_id=m.role_id,
            assigned_by=m.assigned_by,
            status=MembershipStatus(m.status),
            joined_at=m.joined_at,
            created_at=m.created_at,
        )

    async def get_by_id(self, member_role_id: uuid.UUID) -> OrgMemberRole | None:
        m = await self._session.get(OrgMemberRoleModel, member_role_id)
        return self._to_entity(m) if m else None

    async def get_by_provider_and_org(
        self, provider_id: uuid.UUID, org_id: uuid.UUID
    ) -> OrgMemberRole | None:
        result = await self._session.execute(
            select(OrgMemberRoleModel).where(
                OrgMemberRoleModel.provider_id == provider_id,
                OrgMemberRoleModel.org_id == org_id,
            )
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def list_by_provider(self, provider_id: uuid.UUID) -> list[OrgMemberRole]:
        result = await self._session.execute(
            select(OrgMemberRoleModel)
            .where(
                OrgMemberRoleModel.provider_id == provider_id,
                OrgMemberRoleModel.status == MembershipStatus.ACTIVE.value,
            )
            .options(selectinload(OrgMemberRoleModel.organization))
        )
        return [self._to_entity(m) for m in result.scalars().all()]

    async def list_by_org(self, org_id: uuid.UUID) -> list[OrgMemberRole]:
        result = await self._session.execute(
            select(OrgMemberRoleModel)
            .where(OrgMemberRoleModel.org_id == org_id)
            .options(selectinload(OrgMemberRoleModel.provider))
        )
        return [self._to_entity(m) for m in result.scalars().all()]

    async def list_by_org_and_status(
        self, org_id: uuid.UUID, status: str
    ) -> list[OrgMemberRole]:
        result = await self._session.execute(
            select(OrgMemberRoleModel)
            .where(
                OrgMemberRoleModel.org_id == org_id,
                OrgMemberRoleModel.status == status,
            )
            .options(selectinload(OrgMemberRoleModel.provider))
        )
        return [self._to_entity(m) for m in result.scalars().all()]

    async def save(self, member_role: OrgMemberRole) -> None:
        m = OrgMemberRoleModel(
            id=member_role.id,
            provider_id=member_role.provider_id,
            org_id=member_role.org_id,
            role_id=member_role.role_id,
            assigned_by=member_role.assigned_by,
            status=member_role.status.value,
            joined_at=member_role.joined_at,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, member_role: OrgMemberRole) -> None:
        m = await self._session.get(OrgMemberRoleModel, member_role.id)
        if m is None:
            return
        m.role_id = member_role.role_id
        m.assigned_by = member_role.assigned_by
        m.status = member_role.status.value
        m.joined_at = member_role.joined_at
        await self._session.flush()


class SqlAlchemyRoleRepository(RoleRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: RoleModel) -> Role:
        return Role(
            id=m.id,
            org_id=m.org_id,
            name=m.name,
            description=m.description,
            permissions=m.permissions or [],
            is_system_role=m.is_system_role,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def get_by_id(self, role_id: uuid.UUID) -> Role | None:
        m = await self._session.get(RoleModel, role_id)
        return self._to_entity(m) if m else None

    async def get_by_org_and_name(self, org_id: uuid.UUID, name: str) -> Role | None:
        result = await self._session.execute(
            select(RoleModel).where(RoleModel.org_id == org_id, RoleModel.name == name)
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def list_by_org(self, org_id: uuid.UUID) -> list[Role]:
        result = await self._session.execute(
            select(RoleModel).where(RoleModel.org_id == org_id)
        )
        return [self._to_entity(m) for m in result.scalars().all()]

    async def save(self, role: Role) -> None:
        m = RoleModel(
            id=role.id,
            org_id=role.org_id,
            name=role.name,
            description=role.description,
            permissions=role.permissions,
            is_system_role=role.is_system_role,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, role: Role) -> None:
        m = await self._session.get(RoleModel, role.id)
        if m is None:
            return
        m.name = role.name
        m.description = role.description
        m.permissions = role.permissions
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


class SqlAlchemyInvitationRepository(InvitationRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: InvitationModel) -> Invitation:
        return Invitation(
            id=m.id,
            org_id=m.org_id,
            email=m.email,
            invited_by=m.invited_by,
            role_id=m.role_id,
            status=InvitationStatus(m.status),
            token_hash=m.token_hash,
            expires_at=m.expires_at,
            accepted_at=m.accepted_at,
            created_at=m.created_at,
        )

    async def get_by_id(self, invitation_id: uuid.UUID) -> Invitation | None:
        m = await self._session.get(InvitationModel, invitation_id)
        return self._to_entity(m) if m else None

    async def get_by_token_hash(self, token_hash: str) -> Invitation | None:
        result = await self._session.execute(
            select(InvitationModel).where(InvitationModel.token_hash == token_hash)
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def list_by_org(self, org_id: uuid.UUID) -> list[Invitation]:
        result = await self._session.execute(
            select(InvitationModel)
            .where(InvitationModel.org_id == org_id)
            .order_by(InvitationModel.created_at.desc())
        )
        return [self._to_entity(m) for m in result.scalars().all()]

    async def save(self, invitation: Invitation) -> None:
        m = InvitationModel(
            id=invitation.id,
            org_id=invitation.org_id,
            email=invitation.email,
            invited_by=invitation.invited_by,
            role_id=invitation.role_id,
            status=invitation.status.value,
            token_hash=invitation.token_hash,
            expires_at=invitation.expires_at,
            accepted_at=invitation.accepted_at,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, invitation: Invitation) -> None:
        m = await self._session.get(InvitationModel, invitation.id)
        if m is None:
            return
        m.status = invitation.status.value
        m.accepted_at = invitation.accepted_at
        m.token_hash = invitation.token_hash
        m.expires_at = invitation.expires_at
        await self._session.flush()


class SqlAlchemyOnboardingInvitationRepository(OnboardingInvitationRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: OrgOnboardingInvitationModel) -> OrgOnboardingInvitation:
        return OrgOnboardingInvitation(
            id=m.id,
            email=m.email,
            invited_by=m.invited_by,
            status=OnboardingInvitationStatus(m.status),
            token_hash=m.token_hash,
            expires_at=m.expires_at,
            pre_config=m.pre_config,
            accepted_at=m.accepted_at,
            org_id=m.org_id,
            created_at=m.created_at,
        )

    async def get_by_id(self, invitation_id: uuid.UUID) -> OrgOnboardingInvitation | None:
        m = await self._session.get(OrgOnboardingInvitationModel, invitation_id)
        return self._to_entity(m) if m else None

    async def get_by_token_hash(self, token_hash: str) -> OrgOnboardingInvitation | None:
        result = await self._session.execute(
            select(OrgOnboardingInvitationModel).where(
                OrgOnboardingInvitationModel.token_hash == token_hash
            )
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def list_all(self) -> list[OrgOnboardingInvitation]:
        result = await self._session.execute(
            select(OrgOnboardingInvitationModel).order_by(
                OrgOnboardingInvitationModel.created_at.desc()
            )
        )
        return [self._to_entity(m) for m in result.scalars().all()]

    async def save(self, invitation: OrgOnboardingInvitation) -> None:
        m = OrgOnboardingInvitationModel(
            id=invitation.id,
            email=invitation.email,
            invited_by=invitation.invited_by,
            status=invitation.status.value,
            token_hash=invitation.token_hash,
            expires_at=invitation.expires_at,
            pre_config=invitation.pre_config,
            accepted_at=invitation.accepted_at,
            org_id=invitation.org_id,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, invitation: OrgOnboardingInvitation) -> None:
        m = await self._session.get(OrgOnboardingInvitationModel, invitation.id)
        if m is None:
            return
        m.status = invitation.status.value
        m.accepted_at = invitation.accepted_at
        m.org_id = invitation.org_id
        await self._session.flush()


class SqlAlchemyTenantAuditLogRepository(TenantAuditLogRepository):
    """Reads/writes tenant_{slug}.audit_log.

    The session's search_path must already be set to the tenant schema
    before calling any method.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append(
        self,
        *,
        account_id: uuid.UUID | None = None,
        event_type: str,
        detail: dict | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        m = TenantAuditLogModel(
            account_id=account_id,
            event_type=event_type,
            detail=detail or {},
            ip_address=ip_address,
            user_agent=user_agent,
        )
        self._session.add(m)
        await self._session.flush()

    async def list_entries(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        event_type: str | None = None,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        search: str | None = None,
    ) -> tuple[list[dict], int]:
        base = select(TenantAuditLogModel)
        count_base = select(func.count(TenantAuditLogModel.id))

        if event_type:
            base = base.where(TenantAuditLogModel.event_type == event_type)
            count_base = count_base.where(TenantAuditLogModel.event_type == event_type)
        if from_date:
            base = base.where(TenantAuditLogModel.created_at >= from_date)
            count_base = count_base.where(TenantAuditLogModel.created_at >= from_date)
        if to_date:
            base = base.where(TenantAuditLogModel.created_at <= to_date)
            count_base = count_base.where(TenantAuditLogModel.created_at <= to_date)
        if search:
            like = f"%{search}%"
            base = base.where(TenantAuditLogModel.event_type.ilike(like))
            count_base = count_base.where(TenantAuditLogModel.event_type.ilike(like))

        total = (await self._session.execute(count_base)).scalar() or 0

        result = await self._session.execute(
            base.outerjoin(AccountModel, AccountModel.id == TenantAuditLogModel.account_id)
            .add_columns(AccountModel.email)
            .order_by(TenantAuditLogModel.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = result.all()
        entries = [
            {
                "id": str(r[0].id),
                "account_id": str(r[0].account_id) if r[0].account_id else None,
                "actor_email": r[1] if r[1] else None,
                "event_type": r[0].event_type,
                "detail": r[0].detail,
                "ip_address": str(r[0].ip_address) if r[0].ip_address else None,
                "user_agent": r[0].user_agent,
                "created_at": r[0].created_at.isoformat() if r[0].created_at else None,
            }
            for r in rows
        ]
        return entries, total


class SqlAlchemyPlatformAuditLogRepository(PlatformAuditLogRepository):
    """Reads/writes shared.platform_audit_log for auth/account events."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append(
        self,
        *,
        account_id: uuid.UUID | None = None,
        org_id: uuid.UUID | None = None,
        event_type: str,
        detail: dict | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        m = PlatformAuditLogModel(
            account_id=account_id,
            org_id=org_id,
            event_type=event_type,
            detail=detail or {},
            ip_address=ip_address,
            user_agent=user_agent,
        )
        self._session.add(m)
        await self._session.flush()


async def get_member_role_permissions(
    session: AsyncSession, member_role_id: uuid.UUID
) -> list[str]:
    """Load permissions for a member by reading their single role directly."""
    result = await session.execute(
        select(OrgMemberRoleModel)
        .where(OrgMemberRoleModel.id == member_role_id)
        .options(selectinload(OrgMemberRoleModel.role))
    )
    mr = result.scalar_one_or_none()
    if mr and mr.role and mr.role.permissions:
        return sorted(mr.role.permissions)
    return []


# backward-compatible alias
get_membership_permissions = get_member_role_permissions
