"""Identity application services — orchestrate domain logic through repository ports."""

from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.config import settings
from neoptio.infrastructure.email import EmailMessage, EmailService, get_email_service
from neoptio.infrastructure.email import templates as email_tpl
from neoptio.infrastructure.auth.jwt import (
    create_access_token,
    create_email_verification_token,
    create_password_reset_token,
    create_refresh_token,
    verify_email_verification_token,
    verify_password_reset_token,
    verify_refresh_token,
)
from neoptio.infrastructure.auth.password import (
    hash_password,
    validate_password_policy,
    verify_password,
)
from neoptio.infrastructure.persistence.tenant import create_tenant_schema
from neoptio.infrastructure.persistence.tenant_middleware import tenant_scope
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
    Permission,
)
from neoptio.modules.identity.domain.value_objects import Email, Slug
from neoptio.modules.identity.infrastructure.repository import (
    SqlAlchemyAccountRepository,
    SqlAlchemyInvitationRepository,
    SqlAlchemyOnboardingInvitationRepository,
    SqlAlchemyOrgMemberRoleRepository,
    SqlAlchemyOrganizationRepository,
    SqlAlchemyPlatformAuditLogRepository,
    SqlAlchemyProviderRepository,
    SqlAlchemyRoleRepository,
    SqlAlchemyTenantAuditLogRepository,
    get_member_role_permissions,
)
from neoptio.shared_kernel.errors import (
    EntityNotFoundError,
    ForbiddenError,
    UnauthorizedError,
    ValidationError,
)

logger = logging.getLogger("neoptio.identity")

LOCKOUT_THRESHOLDS = [
    (5, timedelta(minutes=1)),
    (10, timedelta(minutes=5)),
    (15, timedelta(minutes=15)),
    (20, timedelta(minutes=60)),
]

DEFAULT_ROLES = [
    {
        "name": "org_admin",
        "description": "Full administrative access to the organization",
        "permissions": [p.value for p in Permission],
    },
    {
        "name": "provider",
        "description": "Clinical provider with patient access",
        "permissions": [
            Permission.VIEW_PATIENTS.value,
            Permission.EDIT_PATIENTS.value,
            Permission.CREATE_PATIENTS.value,
            Permission.MANAGE_ASSESSMENTS.value,
            Permission.MANAGE_CARE_TEAMS.value,
            Permission.UPLOAD_DOCUMENTS.value,
            Permission.MANAGE_EPISODES.value,
            Permission.MANAGE_CARE_PLANS.value,
            Permission.MANAGE_TASKS.value,
        ],
    },
    {
        "name": "viewer",
        "description": "Read-only access",
        "permissions": [Permission.VIEW_PATIENTS.value],
    },
]


class AuthService:
    def __init__(self, session: AsyncSession, *, email_service: EmailService | None = None) -> None:
        self._session = session
        self._email = email_service or get_email_service()
        self._accounts = SqlAlchemyAccountRepository(session)
        self._providers = SqlAlchemyProviderRepository(session)
        self._member_roles = SqlAlchemyOrgMemberRoleRepository(session)
        self._roles = SqlAlchemyRoleRepository(session)
        self._audit = SqlAlchemyPlatformAuditLogRepository(session)

    async def register(
        self,
        email: str,
        password: str,
        first_name: str,
        last_name: str,
        *,
        org_slug: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> LoginResultDTO:
        validate_password_policy(password, email)

        email_vo = Email(email)
        existing = await self._accounts.get_by_email(str(email_vo))
        if existing:
            raise ValidationError("An account with this email already exists")

        account = Account(
            email=email_vo,
            password_hash=hash_password(password),
            status=AccountStatus.ACTIVE if settings.skip_email_verification else AccountStatus.PENDING,
        )
        await self._accounts.save(account)

        provider = Provider(
            account_id=account.id,
            first_name=first_name,
            last_name=last_name,
            display_name=f"{first_name} {last_name}".strip(),
        )
        await self._providers.save(provider)

        detail: dict = {"email": str(email_vo)}

        if org_slug:
            org_repo = SqlAlchemyOrganizationRepository(self._session)
            org = await org_repo.get_by_slug(org_slug)
            if not org:
                raise ValidationError(f"Organization '{org_slug}' not found")

            viewer_role = await self._roles.get_by_org_and_name(org.id, "viewer")
            if not viewer_role:
                raise ValidationError("No viewer role configured for this organization")

            member_role = OrgMemberRole(
                provider_id=provider.id,
                org_id=org.id,
                role_id=viewer_role.id,
                status=MembershipStatus.REQUESTED,
            )
            await self._member_roles.save(member_role)

            detail["org_slug"] = org_slug
            detail["membership_status"] = "requested"

        await self._audit.append(
            account_id=account.id,
            event_type="account_registered",
            detail=detail,
            ip_address=ip_address,
            user_agent=user_agent,
        )

        if not settings.skip_email_verification:
            verification_token = create_email_verification_token(account.id)
            subject, body_html, action_url = email_tpl.email_verification(verification_token)
            await self._email.send(EmailMessage(
                to=str(account.email), subject=subject, body_html=body_html,
                action_url=action_url, email_type="verification",
            ))

        await self._session.commit()

        return LoginResultDTO(
            account=AccountDTO.from_entity(account),
            provider=ProviderDTO.from_entity(provider),
        )

    async def login(
        self,
        email: str,
        password: str,
        *,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> LoginResultDTO:
        account = await self._accounts.get_by_email(email.lower().strip())

        if account is None:
            await self._audit.append(
                event_type="login_failure",
                detail={"email": email, "reason": "account_not_found"},
                ip_address=ip_address,
                user_agent=user_agent,
            )
            await self._session.commit()
            raise UnauthorizedError("Invalid email or password")

        if account.locked_until and account.locked_until > datetime.now(timezone.utc):
            remaining = int((account.locked_until - datetime.now(timezone.utc)).total_seconds())
            raise UnauthorizedError(f"Account locked. Try again in {remaining} seconds")

        if account.status not in (AccountStatus.ACTIVE, AccountStatus.PENDING):
            raise UnauthorizedError(f"Account is {account.status.value}")

        if not account.password_hash or not verify_password(password, account.password_hash):
            account.failed_login_count += 1
            for threshold, lockout_duration in LOCKOUT_THRESHOLDS:
                if account.failed_login_count >= threshold:
                    account.locked_until = datetime.now(timezone.utc) + lockout_duration
            await self._accounts.update(account)
            await self._audit.append(
                account_id=account.id,
                event_type="login_failure",
                detail={"reason": "invalid_password", "attempts": account.failed_login_count},
                ip_address=ip_address,
                user_agent=user_agent,
            )
            await self._session.commit()
            raise UnauthorizedError("Invalid email or password")

        if account.failed_login_count > 0:
            account.failed_login_count = 0
            account.locked_until = None

        account.last_login_at = datetime.now(timezone.utc)
        await self._accounts.update(account)

        provider = await self._providers.get_by_account_id(account.id)
        member_roles = await self._member_roles.list_by_provider(provider.id) if provider else []
        active_member_roles = [m for m in member_roles if m.status == MembershipStatus.ACTIVE]

        orgs: list[Organization] = []
        org_repo = SqlAlchemyOrganizationRepository(self._session)
        for m in active_member_roles:
            org = await org_repo.get_by_id(m.org_id)
            if org and org.status == OrgStatus.ACTIVE:
                orgs.append(org)

        await self._audit.append(
            account_id=account.id,
            event_type="login_success",
            detail={"org_count": len(orgs)},
            ip_address=ip_address,
            user_agent=user_agent,
        )

        if len(orgs) == 1:
            mr = next(m for m in active_member_roles if m.org_id == orgs[0].id)
            permissions = await get_member_role_permissions(self._session, mr.id)
            tokens = TokenPairDTO(
                access_token=create_access_token(
                    account_id=account.id,
                    provider_id=provider.id if provider else None,
                    org_id=orgs[0].id,
                    permissions=permissions,
                    is_platform_admin=account.is_platform_admin,
                ),
                refresh_token=create_refresh_token(account.id, account.token_version),
            )
            await self._session.commit()
            return LoginResultDTO(
                account=AccountDTO.from_entity(account),
                provider=ProviderDTO.from_entity(provider) if provider else None,
                tokens=tokens,
                requires_org_selection=False,
                available_orgs=[OrganizationDTO.from_entity(o) for o in orgs],
            )

        if len(orgs) > 1:
            tokens = TokenPairDTO(
                access_token=create_access_token(
                    account_id=account.id,
                    provider_id=provider.id if provider else None,
                    is_platform_admin=account.is_platform_admin,
                ),
                refresh_token=create_refresh_token(account.id, account.token_version),
            )
            await self._session.commit()
            return LoginResultDTO(
                account=AccountDTO.from_entity(account),
                provider=ProviderDTO.from_entity(provider) if provider else None,
                tokens=tokens,
                requires_org_selection=True,
                available_orgs=[OrganizationDTO.from_entity(o) for o in orgs],
            )

        tokens = TokenPairDTO(
            access_token=create_access_token(
                account_id=account.id,
                provider_id=provider.id if provider else None,
                is_platform_admin=account.is_platform_admin,
            ),
            refresh_token=create_refresh_token(account.id, account.token_version),
        )
        await self._session.commit()
        return LoginResultDTO(
            account=AccountDTO.from_entity(account),
            provider=ProviderDTO.from_entity(provider) if provider else None,
            tokens=tokens,
            requires_org_selection=False,
            available_orgs=[],
        )

    async def select_org(
        self,
        account_id: uuid.UUID,
        provider_id: uuid.UUID,
        org_id: uuid.UUID,
    ) -> TokenPairDTO:
        account = await self._accounts.get_by_id(account_id)
        if not account:
            raise EntityNotFoundError("Account", str(account_id))

        mr = await self._member_roles.get_by_provider_and_org(provider_id, org_id)
        if not mr or mr.status != MembershipStatus.ACTIVE:
            raise ForbiddenError("Not an active member of this organization")

        org = await SqlAlchemyOrganizationRepository(self._session).get_by_id(org_id)
        if not org or org.status != OrgStatus.ACTIVE:
            raise ForbiddenError("Organization is not active")

        permissions = await get_member_role_permissions(self._session, mr.id)

        return TokenPairDTO(
            access_token=create_access_token(
                account_id=account.id,
                provider_id=provider_id,
                org_id=org_id,
                permissions=permissions,
                is_platform_admin=account.is_platform_admin,
            ),
            refresh_token=create_refresh_token(account.id, account.token_version),
        )

    async def refresh_tokens(
        self, refresh_token: str
    ) -> TokenPairDTO:
        payload = verify_refresh_token(refresh_token)
        account_id = uuid.UUID(payload["sub"])
        token_version = payload.get("ver", 0)

        account = await self._accounts.get_by_id(account_id)
        if not account:
            raise UnauthorizedError("Account not found")
        if account.status != AccountStatus.ACTIVE:
            raise UnauthorizedError("Account is not active")
        if account.token_version != token_version:
            raise UnauthorizedError("Token has been revoked")

        account.token_version += 1
        await self._accounts.update(account)
        await self._session.commit()

        provider = await self._providers.get_by_account_id(account.id)
        provider_id = provider.id if provider else None

        org_id_raw = payload.get("org_id")
        org_id = uuid.UUID(org_id_raw) if org_id_raw else None

        permissions: list[str] = []
        if org_id and provider_id:
            mr = await self._member_roles.get_by_provider_and_org(provider_id, org_id)
            if mr and mr.status == MembershipStatus.ACTIVE:
                permissions = await get_member_role_permissions(self._session, mr.id)

        return TokenPairDTO(
            access_token=create_access_token(
                account_id=account.id,
                provider_id=provider_id,
                org_id=org_id,
                permissions=permissions,
                is_platform_admin=account.is_platform_admin,
            ),
            refresh_token=create_refresh_token(account.id, account.token_version),
        )

    async def get_profile(
        self,
        account_id: uuid.UUID,
        org_id: uuid.UUID | None = None,
    ) -> FullProfileDTO:
        account = await self._accounts.get_by_id(account_id)
        if not account:
            raise EntityNotFoundError("Account", str(account_id))
        provider = await self._providers.get_by_account_id(account.id)

        membership_dto: ProfileMembershipDTO | None = None
        identifiers: list[IdentityProviderIdentifierDTO] = []

        if provider and org_id:
            mr = await self._member_roles.get_by_provider_and_org(provider.id, org_id)
            if mr:
                role = await self._roles.get_by_id(mr.role_id)
                role_dto = RoleDTO.from_entity(role) if role else None

                org_repo = SqlAlchemyOrganizationRepository(self._session)
                org = await org_repo.get_by_id(org_id)
                org_name = org.name if org else ""

                membership_dto = ProfileMembershipDTO(
                    membership_id=mr.id,
                    org_id=mr.org_id,
                    org_name=org_name,
                    status=mr.status.value,
                    joined_at=mr.joined_at,
                    role=role_dto,
                )

                identifiers = await self._get_all_org_identifiers(org_id, mr.id)

        return FullProfileDTO(
            account=AccountDTO.from_entity(account),
            provider=ProviderDTO.from_entity(provider) if provider else None,
            membership=membership_dto,
            identifiers=identifiers,
        )

    async def verify_email(self, token: str) -> AccountDTO:
        payload = verify_email_verification_token(token)
        account_id = uuid.UUID(payload["sub"])
        account = await self._accounts.get_by_id(account_id)
        if not account:
            raise EntityNotFoundError("Account", str(account_id))
        if account.status == AccountStatus.ACTIVE:
            return AccountDTO.from_entity(account)
        if account.status != AccountStatus.PENDING:
            raise ValidationError(f"Account cannot be verified (status: {account.status.value})")
        account.status = AccountStatus.ACTIVE
        await self._accounts.update(account)
        await self._audit.append(
            account_id=account.id,
            event_type="email_verified",
            detail={},
        )
        await self._session.commit()
        return AccountDTO.from_entity(account)

    async def resend_verification(self, email: str) -> None:
        account = await self._accounts.get_by_email(email.lower().strip())
        if not account or account.status != AccountStatus.PENDING:
            return
        token = create_email_verification_token(account.id)
        subject, body_html, action_url = email_tpl.email_verification(token)
        await self._email.send(EmailMessage(
            to=str(account.email), subject=subject, body_html=body_html,
            action_url=action_url, email_type="verification",
        ))

    async def forgot_password(
        self,
        email: str,
        *,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        account = await self._accounts.get_by_email(email.lower().strip())
        if not account or account.status not in (AccountStatus.ACTIVE, AccountStatus.PENDING):
            return

        token = create_password_reset_token(account.id, account.token_version)
        subject, body_html, action_url = email_tpl.password_reset(token)
        await self._email.send(EmailMessage(
            to=str(account.email), subject=subject, body_html=body_html,
            action_url=action_url, email_type="password_reset",
        ))

        await self._audit.append(
            account_id=account.id,
            event_type="password_reset_requested",
            detail={"email": email},
            ip_address=ip_address,
            user_agent=user_agent,
        )
        await self._session.commit()

    async def reset_password(
        self,
        token: str,
        new_password: str,
    ) -> None:
        payload = verify_password_reset_token(token)
        account_id = uuid.UUID(payload["sub"])
        token_version = payload.get("ver", 0)

        account = await self._accounts.get_by_id(account_id)
        if not account:
            raise EntityNotFoundError("Account", str(account_id))

        if account.token_version != token_version:
            raise ValidationError("This reset link has already been used or has expired")

        validate_password_policy(new_password, str(account.email))
        account.password_hash = hash_password(new_password)
        account.token_version += 1
        account.failed_login_count = 0
        account.locked_until = None
        await self._accounts.update(account)

        await self._audit.append(
            account_id=account.id,
            event_type="password_changed",
            detail={"method": "reset_link"},
        )
        await self._session.commit()

    async def change_password(
        self,
        account_id: uuid.UUID,
        current_password: str,
        new_password: str,
        *,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        account = await self._accounts.get_by_id(account_id)
        if not account:
            raise EntityNotFoundError("Account", str(account_id))

        if not account.password_hash or not verify_password(current_password, account.password_hash):
            raise UnauthorizedError("Current password is incorrect")

        validate_password_policy(new_password, str(account.email))

        account.password_hash = hash_password(new_password)
        account.token_version += 1
        await self._accounts.update(account)

        await self._audit.append(
            account_id=account.id,
            event_type="password_changed",
            detail={"method": "change_password"},
            ip_address=ip_address,
            user_agent=user_agent,
        )
        await self._session.commit()

    async def _get_all_org_identifiers(
        self,
        org_id: uuid.UUID,
        member_role_id: uuid.UUID,
    ) -> list[IdentityProviderIdentifierDTO]:
        """Return all org identifier types applicable to providers, with
        current values for the given member_role (empty string if not set)."""
        from sqlalchemy import select
        from sqlalchemy.orm import aliased
        from neoptio.modules.identity.infrastructure.models import (
            IdentifierTypeModel,
            ProviderIdentifierModel,
        )

        PIM = aliased(ProviderIdentifierModel)

        stmt = (
            select(
                IdentifierTypeModel,
                PIM.id,
                PIM.value,
            )
            .outerjoin(
                PIM,
                (PIM.identifier_type_id == IdentifierTypeModel.id)
                & (PIM.member_role_id == member_role_id),
            )
            .where(
                IdentifierTypeModel.org_id == org_id,
                IdentifierTypeModel.applies_to.in_(["provider", "both"]),
            )
            .order_by(IdentifierTypeModel.name)
        )
        result = await self._session.execute(stmt)
        identifiers: list[IdentityProviderIdentifierDTO] = []
        for it_model, pi_id, pi_value in result:
            identifiers.append(IdentityProviderIdentifierDTO(
                id=pi_id or uuid.UUID(int=0),
                identifier_type_id=it_model.id,
                identifier_type_name=it_model.name,
                value=pi_value or "",
                is_required=it_model.is_required,
                description=it_model.description,
                applies_to=it_model.applies_to,
            ))
        return identifiers

    async def get_my_identifiers(
        self,
        account_id: uuid.UUID,
        org_id: uuid.UUID,
    ) -> list[IdentityProviderIdentifierDTO]:
        provider = await self._providers.get_by_account_id(account_id)
        if not provider:
            raise EntityNotFoundError("Provider", str(account_id))

        mr = await self._member_roles.get_by_provider_and_org(provider.id, org_id)
        if not mr:
            return []

        return await self._get_all_org_identifiers(org_id, mr.id)

    async def _check_identifier_uniqueness(
        self,
        org_id: uuid.UUID,
        identifier_type_id: uuid.UUID,
        value: str,
        exclude_member_role_id: uuid.UUID | None = None,
    ) -> bool:
        """Return True if (org_id, identifier_type_id, value) is unique among
        all org members. Skips the excluded member_role to allow self-updates."""
        if not value:
            return True
        from sqlalchemy import select, func
        from neoptio.modules.identity.infrastructure.models import (
            ProviderIdentifierModel,
        )
        from neoptio.modules.identity.infrastructure.models import OrgMemberRoleModel

        stmt = (
            select(func.count())
            .select_from(ProviderIdentifierModel)
            .join(
                OrgMemberRoleModel,
                ProviderIdentifierModel.member_role_id == OrgMemberRoleModel.id,
            )
            .where(
                OrgMemberRoleModel.org_id == org_id,
                ProviderIdentifierModel.identifier_type_id == identifier_type_id,
                ProviderIdentifierModel.value == value,
            )
        )
        if exclude_member_role_id:
            stmt = stmt.where(
                ProviderIdentifierModel.member_role_id != exclude_member_role_id
            )
        result = await self._session.execute(stmt)
        return result.scalar_one() == 0

    async def check_identifier_unique(
        self,
        org_id: uuid.UUID,
        identifier_type_id: uuid.UUID,
        value: str,
        exclude_member_role_id: uuid.UUID | None = None,
    ) -> bool:
        return await self._check_identifier_uniqueness(
            org_id, identifier_type_id, value, exclude_member_role_id
        )

    async def check_my_identifier_unique(
        self,
        account_id: uuid.UUID,
        org_id: uuid.UUID,
        identifier_type_id: uuid.UUID,
        value: str,
    ) -> bool:
        exclude_mr_id = None
        provider = await self._providers.get_by_account_id(account_id)
        if provider:
            mr = await self._member_roles.get_by_provider_and_org(provider.id, org_id)
            if mr:
                exclude_mr_id = mr.id
        return await self._check_identifier_uniqueness(
            org_id, identifier_type_id, value, exclude_mr_id
        )

    async def update_my_identifiers(
        self,
        account_id: uuid.UUID,
        org_id: uuid.UUID,
        updates: list[dict],
    ) -> list[IdentityProviderIdentifierDTO]:
        """Update provider identifier values. Each item: {identifierTypeId, value}."""
        provider = await self._providers.get_by_account_id(account_id)
        if not provider:
            raise EntityNotFoundError("Provider", str(account_id))

        mr = await self._member_roles.get_by_provider_and_org(provider.id, org_id)
        if not mr:
            raise EntityNotFoundError("OrgMemberRole", f"provider={provider.id} org={org_id}")

        from sqlalchemy import select
        from neoptio.modules.identity.infrastructure.models import (
            IdentifierTypeModel,
            ProviderIdentifierModel,
        )

        conflicts: list[str] = []
        for item in updates:
            type_id = uuid.UUID(str(item["identifierTypeId"]))
            value = str(item.get("value", "")).strip()

            if value:
                is_unique = await self._check_identifier_uniqueness(
                    org_id, type_id, value, exclude_member_role_id=mr.id
                )
                if not is_unique:
                    type_result = await self._session.execute(
                        select(IdentifierTypeModel.name).where(
                            IdentifierTypeModel.id == type_id
                        )
                    )
                    type_name = type_result.scalar_one_or_none() or str(type_id)
                    conflicts.append(f"{type_name}: '{value}'")

        if conflicts:
            raise ValueError(
                f"Duplicate identifier(s): {', '.join(conflicts)}"
            )

        for item in updates:
            type_id = uuid.UUID(str(item["identifierTypeId"]))
            value = str(item.get("value", "")).strip()

            result = await self._session.execute(
                select(ProviderIdentifierModel).where(
                    ProviderIdentifierModel.member_role_id == mr.id,
                    ProviderIdentifierModel.identifier_type_id == type_id,
                )
            )
            existing = result.scalar_one_or_none()
            if existing:
                existing.value = value
            else:
                if value:
                    new_pi = ProviderIdentifierModel(
                        id=uuid.uuid4(),
                        member_role_id=mr.id,
                        identifier_type_id=type_id,
                        value=value,
                    )
                    self._session.add(new_pi)

        await self._session.flush()

        await self._audit.append(
            account_id=account_id,
            org_id=org_id,
            event_type="provider_identifiers_updated",
            detail={"provider_id": str(provider.id)},
        )
        await self._session.commit()

        return await self.get_my_identifiers(account_id, org_id)

    async def update_profile(
        self,
        account_id: uuid.UUID,
        *,
        first_name: str | None = None,
        last_name: str | None = None,
        display_name: str | None = None,
        phone: str | None = None,
    ) -> ProviderDTO:
        provider = await self._providers.get_by_account_id(account_id)
        if not provider:
            raise EntityNotFoundError("Provider", str(account_id))
        if first_name is not None:
            provider.first_name = first_name
        if last_name is not None:
            provider.last_name = last_name
        if display_name is not None:
            provider.display_name = display_name
        if phone is not None:
            provider.phone = phone
        await self._providers.update(provider)
        await self._session.commit()
        return ProviderDTO.from_entity(provider)


class TenantService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        email_service: EmailService | None = None,
        schema_name: str | None = None,
    ) -> None:
        self._session = session
        self._email = email_service or get_email_service()
        self._orgs = SqlAlchemyOrganizationRepository(session)
        self._member_roles = SqlAlchemyOrgMemberRoleRepository(session)
        self._roles = SqlAlchemyRoleRepository(session)
        self._providers = SqlAlchemyProviderRepository(session)
        self._invitations = SqlAlchemyInvitationRepository(session)
        self._tenant_audit = SqlAlchemyTenantAuditLogRepository(session)
        self._schema_name = schema_name

    async def _resolve_schema(self, org_id: uuid.UUID) -> str:
        """Return the tenant schema name, resolving from org_id if needed."""
        if self._schema_name:
            return self._schema_name
        org = await self._orgs.get_by_id(org_id)
        if not org:
            raise EntityNotFoundError("Organization", str(org_id))
        return f"tenant_{org.slug}"

    async def _write_tenant_audit(
        self,
        org_id: uuid.UUID,
        *,
        account_id: uuid.UUID | None = None,
        event_type: str,
        detail: dict | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        slug_override: str | None = None,
    ) -> None:
        """Write an audit entry to the tenant's audit_log table."""
        schema = slug_override or await self._resolve_schema(org_id)
        async with tenant_scope(self._session, schema):
            await self._tenant_audit.append(
                account_id=account_id,
                event_type=event_type,
                detail=detail,
                ip_address=ip_address,
                user_agent=user_agent,
            )

    async def create_organization(
        self,
        name: str,
        slug_str: str,
        *,
        created_by_provider_id: uuid.UUID | None = None,
        created_by_account_id: uuid.UUID | None = None,
    ) -> OrganizationDTO:
        slug = Slug(slug_str)

        existing = await self._orgs.get_by_slug(str(slug))
        if existing:
            raise ValidationError(f"Organization slug '{slug_str}' is already taken")

        org = Organization(name=name, slug=slug, status=OrgStatus.ACTIVE)
        await self._orgs.save(org)

        # Provision tenant schema
        await create_tenant_schema(self._session, slug_str)

        for role_def in DEFAULT_ROLES:
            role = Role(
                org_id=org.id,
                name=role_def["name"],
                description=role_def["description"],
                permissions=role_def["permissions"],
                is_system_role=True,
            )
            await self._roles.save(role)

        if created_by_provider_id:
            admin_role = await self._roles.get_by_org_and_name(org.id, "org_admin")
            if admin_role:
                member_role = OrgMemberRole(
                    provider_id=created_by_provider_id,
                    org_id=org.id,
                    role_id=admin_role.id,
                    assigned_by=created_by_provider_id,
                    status=MembershipStatus.ACTIVE,
                    joined_at=datetime.now(timezone.utc),
                )
                await self._member_roles.save(member_role)

        await self._write_tenant_audit(
            org.id,
            account_id=created_by_account_id,
            event_type="org_created",
            detail={"name": name, "slug": slug_str},
            slug_override=f"tenant_{slug_str}",
        )

        await self._session.commit()
        return OrganizationDTO.from_entity(org)

    async def list_provider_orgs(
        self, provider_id: uuid.UUID
    ) -> list[OrganizationDTO]:
        member_roles = await self._member_roles.list_by_provider(provider_id)
        orgs: list[OrganizationDTO] = []
        for m in member_roles:
            if m.status == MembershipStatus.ACTIVE:
                org = await self._orgs.get_by_id(m.org_id)
                if org and org.status == OrgStatus.ACTIVE:
                    orgs.append(OrganizationDTO.from_entity(org))
        return orgs

    async def get_org_members(
        self, org_id: uuid.UUID
    ) -> list[dict]:
        all_member_roles = await self._member_roles.list_by_org(org_id)
        member_roles = [
            m for m in all_member_roles
            if m.status not in (MembershipStatus.REQUESTED, MembershipStatus.DECLINED)
        ]
        accounts_repo = SqlAlchemyAccountRepository(self._session)
        result = []
        for m in member_roles:
            provider = await self._providers.get_by_id(m.provider_id)
            role = await self._roles.get_by_id(m.role_id)
            email = None
            if provider:
                account = await accounts_repo.get_by_id(provider.account_id)
                if account:
                    email = str(account.email)
            result.append({
                "membership": MembershipDTO.from_entity(m),
                "provider": ProviderDTO.from_entity(provider) if provider else None,
                "role": RoleDTO.from_entity(role) if role else None,
                "email": email,
            })
        return result

    async def get_member_detail(
        self, org_id: uuid.UUID, membership_id: uuid.UUID
    ) -> dict:
        mr = await self._member_roles.get_by_id(membership_id)
        if not mr or mr.org_id != org_id:
            raise EntityNotFoundError("OrgMemberRole", str(membership_id))

        provider = await self._providers.get_by_id(mr.provider_id)
        account = None
        if provider:
            accounts_repo = SqlAlchemyAccountRepository(self._session)
            account = await accounts_repo.get_by_id(provider.account_id)

        role = await self._roles.get_by_id(mr.role_id)
        role_dto = RoleDTO.from_entity(role) if role else None

        identifiers = await self._get_all_org_identifiers(org_id, mr.id)

        org = await self._orgs.get_by_id(org_id)

        return {
            "membership_id": mr.id,
            "status": mr.status.value,
            "joined_at": mr.joined_at,
            "provider": ProviderDTO.from_entity(provider) if provider else None,
            "account": AccountDTO.from_entity(account) if account else None,
            "role": role_dto,
            "identifiers": identifiers,
            "org_name": org.name if org else "",
        }

    async def _assert_can_edit_member(
        self,
        provider: Provider,
        *,
        caller_is_platform_admin: bool,
    ) -> None:
        """Raise ForbiddenError if the caller lacks authority to edit this member."""
        if caller_is_platform_admin:
            return
        if provider.account_id:
            accounts_repo = SqlAlchemyAccountRepository(self._session)
            target_account = await accounts_repo.get_by_id(provider.account_id)
            if target_account and target_account.is_platform_admin:
                raise ForbiddenError(
                    "Only a platform administrator can edit another platform administrator's profile."
                )

    async def admin_update_provider_profile(
        self,
        org_id: uuid.UUID,
        membership_id: uuid.UUID,
        *,
        first_name: str | None = None,
        last_name: str | None = None,
        display_name: str | None = None,
        phone: str | None = None,
        updated_by: uuid.UUID,
        caller_is_platform_admin: bool = False,
    ) -> ProviderDTO:
        mr = await self._member_roles.get_by_id(membership_id)
        if not mr or mr.org_id != org_id:
            raise EntityNotFoundError("OrgMemberRole", str(membership_id))

        provider = await self._providers.get_by_id(mr.provider_id)
        if not provider:
            raise EntityNotFoundError("Provider", str(mr.provider_id))

        await self._assert_can_edit_member(
            provider, caller_is_platform_admin=caller_is_platform_admin,
        )

        if first_name is not None:
            provider.first_name = first_name
        if last_name is not None:
            provider.last_name = last_name
        if display_name is not None:
            provider.display_name = display_name
        if phone is not None:
            provider.phone = phone

        await self._providers.update(provider)

        await self._write_tenant_audit(
            org_id,
            account_id=updated_by,
            event_type="provider_profile_updated_by_admin",
            detail={
                "provider_id": str(provider.id),
                "membership_id": str(membership_id),
            },
        )
        await self._session.commit()
        return ProviderDTO.from_entity(provider)

    async def _get_all_org_identifiers(
        self,
        org_id: uuid.UUID,
        member_role_id: uuid.UUID,
    ) -> list[IdentityProviderIdentifierDTO]:
        from sqlalchemy import select
        from sqlalchemy.orm import aliased
        from neoptio.modules.identity.infrastructure.models import (
            IdentifierTypeModel,
            ProviderIdentifierModel,
        )

        PIM = aliased(ProviderIdentifierModel)
        stmt = (
            select(IdentifierTypeModel, PIM.id, PIM.value)
            .outerjoin(
                PIM,
                (PIM.identifier_type_id == IdentifierTypeModel.id)
                & (PIM.member_role_id == member_role_id),
            )
            .where(
                IdentifierTypeModel.org_id == org_id,
                IdentifierTypeModel.applies_to.in_(["provider", "both"]),
            )
            .order_by(IdentifierTypeModel.name)
        )
        result = await self._session.execute(stmt)
        identifiers: list[IdentityProviderIdentifierDTO] = []
        for it_model, pi_id, pi_value in result:
            identifiers.append(IdentityProviderIdentifierDTO(
                id=pi_id or uuid.UUID(int=0),
                identifier_type_id=it_model.id,
                identifier_type_name=it_model.name,
                value=pi_value or "",
                is_required=it_model.is_required,
                description=it_model.description,
                applies_to=it_model.applies_to,
            ))
        return identifiers

    async def _check_identifier_uniqueness(
        self,
        org_id: uuid.UUID,
        identifier_type_id: uuid.UUID,
        value: str,
        exclude_member_role_id: uuid.UUID | None = None,
    ) -> bool:
        if not value:
            return True
        from sqlalchemy import select, func
        from neoptio.modules.identity.infrastructure.models import (
            ProviderIdentifierModel,
            OrgMemberRoleModel,
        )

        stmt = (
            select(func.count())
            .select_from(ProviderIdentifierModel)
            .join(
                OrgMemberRoleModel,
                ProviderIdentifierModel.member_role_id == OrgMemberRoleModel.id,
            )
            .where(
                OrgMemberRoleModel.org_id == org_id,
                ProviderIdentifierModel.identifier_type_id == identifier_type_id,
                ProviderIdentifierModel.value == value,
            )
        )
        if exclude_member_role_id:
            stmt = stmt.where(
                ProviderIdentifierModel.member_role_id != exclude_member_role_id
            )
        result = await self._session.execute(stmt)
        return result.scalar_one() == 0

    async def check_identifier_unique(
        self,
        org_id: uuid.UUID,
        identifier_type_id: uuid.UUID,
        value: str,
        exclude_member_role_id: uuid.UUID | None = None,
    ) -> bool:
        return await self._check_identifier_uniqueness(
            org_id, identifier_type_id, value, exclude_member_role_id
        )

    async def admin_get_member_identifiers(
        self, org_id: uuid.UUID, membership_id: uuid.UUID
    ) -> list[IdentityProviderIdentifierDTO]:
        mr = await self._member_roles.get_by_id(membership_id)
        if not mr or mr.org_id != org_id:
            raise EntityNotFoundError("OrgMemberRole", str(membership_id))

        return await self._get_all_org_identifiers(org_id, mr.id)

    async def admin_update_identifiers(
        self,
        org_id: uuid.UUID,
        membership_id: uuid.UUID,
        updates: list[dict],
        *,
        updated_by: uuid.UUID,
        caller_is_platform_admin: bool = False,
    ) -> list[IdentityProviderIdentifierDTO]:
        mr = await self._member_roles.get_by_id(membership_id)
        if not mr or mr.org_id != org_id:
            raise EntityNotFoundError("OrgMemberRole", str(membership_id))

        provider = await self._providers.get_by_id(mr.provider_id)
        if provider:
            await self._assert_can_edit_member(
                provider, caller_is_platform_admin=caller_is_platform_admin,
            )

        from sqlalchemy import select
        from neoptio.modules.identity.infrastructure.models import (
            IdentifierTypeModel,
            ProviderIdentifierModel,
        )

        conflicts: list[str] = []
        for item in updates:
            type_id = uuid.UUID(str(item["identifierTypeId"]))
            value = str(item.get("value", "")).strip()

            if value:
                is_unique = await self._check_identifier_uniqueness(
                    org_id, type_id, value, exclude_member_role_id=mr.id
                )
                if not is_unique:
                    type_result = await self._session.execute(
                        select(IdentifierTypeModel.name).where(
                            IdentifierTypeModel.id == type_id
                        )
                    )
                    type_name = type_result.scalar_one_or_none() or str(type_id)
                    conflicts.append(f"{type_name}: '{value}'")

        if conflicts:
            raise ValueError(
                f"Duplicate identifier(s): {', '.join(conflicts)}"
            )

        for item in updates:
            type_id = uuid.UUID(str(item["identifierTypeId"]))
            value = str(item.get("value", "")).strip()

            result = await self._session.execute(
                select(ProviderIdentifierModel).where(
                    ProviderIdentifierModel.member_role_id == mr.id,
                    ProviderIdentifierModel.identifier_type_id == type_id,
                )
            )
            existing = result.scalar_one_or_none()
            if existing:
                existing.value = value
            else:
                if value:
                    new_pi = ProviderIdentifierModel(
                        id=uuid.uuid4(),
                        member_role_id=mr.id,
                        identifier_type_id=type_id,
                        value=value,
                    )
                    self._session.add(new_pi)

        await self._session.flush()

        await self._write_tenant_audit(
            org_id,
            account_id=updated_by,
            event_type="provider_identifiers_updated_by_admin",
            detail={"membership_id": str(membership_id)},
        )
        await self._session.commit()

        return await self.admin_get_member_identifiers(org_id, membership_id)

    async def add_member(
        self,
        org_id: uuid.UUID,
        provider_id: uuid.UUID,
        role_name: str = "provider",
        *,
        added_by: uuid.UUID | None = None,
    ) -> MembershipDTO:
        existing = await self._member_roles.get_by_provider_and_org(provider_id, org_id)
        if existing and existing.status == MembershipStatus.ACTIVE:
            raise ValidationError("Provider is already an active member of this organization")

        role = await self._roles.get_by_org_and_name(org_id, role_name)
        if not role:
            raise ValidationError(f"Role '{role_name}' not found in this organization")

        member_role = OrgMemberRole(
            provider_id=provider_id,
            org_id=org_id,
            role_id=role.id,
            assigned_by=added_by,
            status=MembershipStatus.ACTIVE,
            joined_at=datetime.now(timezone.utc),
        )
        await self._member_roles.save(member_role)

        await self._write_tenant_audit(
            org_id,
            account_id=added_by,
            event_type="member_added",
            detail={"provider_id": str(provider_id), "role": role_name},
        )

        await self._session.commit()
        return MembershipDTO.from_entity(member_role)

    async def assign_role(
        self,
        membership_id: uuid.UUID,
        role_id: uuid.UUID,
        *,
        assigned_by: uuid.UUID | None = None,
    ) -> RoleDTO:
        mr = await self._member_roles.get_by_id(membership_id)
        if not mr:
            raise EntityNotFoundError("OrgMemberRole", str(membership_id))

        role = await self._roles.get_by_id(role_id)
        if not role:
            raise EntityNotFoundError("Role", str(role_id))
        if role.org_id != mr.org_id:
            raise ValidationError(f"Role {role_id} does not belong to this organization")

        mr.role_id = role_id
        mr.assigned_by = assigned_by
        await self._member_roles.update(mr)

        await self._write_tenant_audit(
            mr.org_id,
            account_id=assigned_by,
            event_type="role_assigned",
            detail={
                "membership_id": str(membership_id),
                "role_id": str(role_id),
            },
        )

        await self._session.commit()
        return RoleDTO.from_entity(role)

    async def create_role(
        self,
        org_id: uuid.UUID,
        name: str,
        description: str = "",
        permissions: list[str] | None = None,
        *,
        created_by: uuid.UUID | None = None,
    ) -> RoleDTO:
        existing = await self._roles.get_by_org_and_name(org_id, name)
        if existing:
            raise ValidationError(f"Role '{name}' already exists in this organization")
        role = Role(
            org_id=org_id,
            name=name,
            description=description,
            permissions=permissions or [],
            is_system_role=False,
        )
        await self._roles.save(role)
        await self._write_tenant_audit(
            org_id,
            account_id=created_by,
            event_type="role_created",
            detail={"role_name": name},
        )
        await self._session.commit()
        return RoleDTO.from_entity(role)

    async def update_role(
        self,
        role_id: uuid.UUID,
        *,
        name: str | None = None,
        description: str | None = None,
        permissions: list[str] | None = None,
        updated_by: uuid.UUID | None = None,
    ) -> RoleDTO:
        role = await self._roles.get_by_id(role_id)
        if not role:
            raise EntityNotFoundError("Role", str(role_id))
        if name is not None:
            role.name = name
        if description is not None:
            role.description = description
        if permissions is not None:
            role.permissions = permissions
        await self._roles.update(role)
        await self._write_tenant_audit(
            role.org_id,
            account_id=updated_by,
            event_type="role_updated",
            detail={"role_id": str(role_id)},
        )
        await self._session.commit()
        return RoleDTO.from_entity(role)

    async def list_org_roles(self, org_id: uuid.UUID) -> list[RoleDTO]:
        roles = await self._roles.list_by_org(org_id)
        return [RoleDTO.from_entity(r) for r in roles]

    async def list_all_orgs(self) -> list[OrganizationDTO]:
        orgs = await self._orgs.list_all()
        return [OrganizationDTO.from_entity(o) for o in orgs if o.status == OrgStatus.ACTIVE]

    async def get_membership_requests(
        self, org_id: uuid.UUID
    ) -> list[dict]:
        member_roles = await self._member_roles.list_by_org_and_status(
            org_id, MembershipStatus.REQUESTED.value
        )
        result = []
        for m in member_roles:
            provider = await self._providers.get_by_id(m.provider_id)
            result.append({
                "membership": MembershipDTO.from_entity(m),
                "provider": ProviderDTO.from_entity(provider) if provider else None,
            })
        return result

    async def approve_request(
        self,
        membership_id: uuid.UUID,
        *,
        approved_by: uuid.UUID | None = None,
    ) -> MembershipDTO:
        mr = await self._member_roles.get_by_id(membership_id)
        if not mr:
            raise EntityNotFoundError("OrgMemberRole", str(membership_id))
        if mr.status != MembershipStatus.REQUESTED:
            raise ValidationError("Only pending requests can be approved")

        mr.status = MembershipStatus.ACTIVE
        mr.joined_at = datetime.now(timezone.utc)
        await self._member_roles.update(mr)

        await self._write_tenant_audit(
            mr.org_id,
            account_id=approved_by,
            event_type="membership_approved",
            detail={"membership_id": str(membership_id), "provider_id": str(mr.provider_id)},
        )
        await self._session.commit()
        return MembershipDTO.from_entity(mr)

    async def decline_request(
        self,
        membership_id: uuid.UUID,
        *,
        declined_by: uuid.UUID | None = None,
    ) -> MembershipDTO:
        mr = await self._member_roles.get_by_id(membership_id)
        if not mr:
            raise EntityNotFoundError("OrgMemberRole", str(membership_id))
        if mr.status != MembershipStatus.REQUESTED:
            raise ValidationError("Only pending requests can be declined")

        mr.status = MembershipStatus.DECLINED
        await self._member_roles.update(mr)

        await self._write_tenant_audit(
            mr.org_id,
            account_id=declined_by,
            event_type="membership_declined",
            detail={"membership_id": str(membership_id), "provider_id": str(mr.provider_id)},
        )
        await self._session.commit()
        return MembershipDTO.from_entity(mr)

    async def send_invitation(
        self,
        org_id: uuid.UUID,
        email: str,
        role_id: uuid.UUID,
        *,
        invited_by: uuid.UUID,
        account_id: uuid.UUID | None = None,
    ) -> InvitationDTO:
        role = await self._roles.get_by_id(role_id)
        if not role or role.org_id != org_id:
            raise ValidationError("Invalid role for this organization")

        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()

        invitation = Invitation(
            org_id=org_id,
            email=email.lower().strip(),
            invited_by=invited_by,
            role_id=role_id,
            status=InvitationStatus.PENDING,
            token_hash=token_hash,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
        await self._invitations.save(invitation)

        org = await self._orgs.get_by_id(org_id)
        org_name = org.name if org else "your organization"
        subject, body_html, action_url = email_tpl.org_invitation(token, org_name)
        await self._email.send(EmailMessage(
            to=email.lower().strip(), subject=subject, body_html=body_html,
            action_url=action_url, email_type="org_invitation",
        ))

        await self._write_tenant_audit(
            org_id,
            account_id=account_id or invited_by,
            event_type="invitation_sent",
            detail={"email": email, "role_id": str(role_id)},
        )
        await self._session.commit()
        return InvitationDTO.from_entity(invitation)

    async def accept_invitation(self, token: str) -> MembershipDTO:
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        invitation = await self._invitations.get_by_token_hash(token_hash)
        if not invitation:
            raise ValidationError("Invalid invitation token")
        if invitation.status != InvitationStatus.PENDING:
            raise ValidationError(f"Invitation is {invitation.status.value}")
        if invitation.expires_at and invitation.expires_at < datetime.now(timezone.utc):
            invitation.status = InvitationStatus.EXPIRED
            await self._invitations.update(invitation)
            await self._session.commit()
            raise ValidationError("Invitation has expired")

        accounts = SqlAlchemyAccountRepository(self._session)
        account = await accounts.get_by_email(invitation.email)
        if not account:
            raise ValidationError("You must register an account first before accepting an invitation")

        provider = await self._providers.get_by_account_id(account.id)
        if not provider:
            raise ValidationError("No provider profile found")

        existing = await self._member_roles.get_by_provider_and_org(provider.id, invitation.org_id)
        if existing and existing.status == MembershipStatus.ACTIVE:
            invitation.status = InvitationStatus.ACCEPTED
            invitation.accepted_at = datetime.now(timezone.utc)
            await self._invitations.update(invitation)
            await self._session.commit()
            return MembershipDTO.from_entity(existing)

        if existing and existing.status in (MembershipStatus.REQUESTED, MembershipStatus.DECLINED, MembershipStatus.REMOVED):
            existing.status = MembershipStatus.ACTIVE
            existing.role_id = invitation.role_id
            existing.joined_at = datetime.now(timezone.utc)
            await self._member_roles.update(existing)
            member_role = existing
        else:
            member_role = OrgMemberRole(
                provider_id=provider.id,
                org_id=invitation.org_id,
                role_id=invitation.role_id,
                status=MembershipStatus.ACTIVE,
                joined_at=datetime.now(timezone.utc),
            )
            await self._member_roles.save(member_role)

        invitation.status = InvitationStatus.ACCEPTED
        invitation.accepted_at = datetime.now(timezone.utc)
        await self._invitations.update(invitation)

        await self._write_tenant_audit(
            invitation.org_id,
            account_id=account.id,
            event_type="invitation_accepted",
            detail={"invitation_id": str(invitation.id)},
        )
        await self._session.commit()
        return MembershipDTO.from_entity(member_role)

    async def revoke_invitation(
        self,
        invitation_id: uuid.UUID,
        *,
        revoked_by: uuid.UUID | None = None,
    ) -> InvitationDTO:
        invitation = await self._invitations.get_by_id(invitation_id)
        if not invitation:
            raise EntityNotFoundError("Invitation", str(invitation_id))
        if invitation.status != InvitationStatus.PENDING:
            raise ValidationError("Only pending invitations can be revoked")
        invitation.status = InvitationStatus.REVOKED
        await self._invitations.update(invitation)
        await self._write_tenant_audit(
            invitation.org_id,
            account_id=revoked_by,
            event_type="invitation_revoked",
            detail={"invitation_id": str(invitation_id)},
        )
        await self._session.commit()
        return InvitationDTO.from_entity(invitation)

    async def list_invitations(self, org_id: uuid.UUID) -> list[InvitationDTO]:
        invitations = await self._invitations.list_by_org(org_id)
        return [InvitationDTO.from_entity(i) for i in invitations]

    async def resend_invitation(
        self,
        invitation_id: uuid.UUID,
        *,
        resent_by: uuid.UUID | None = None,
    ) -> InvitationDTO:
        old_invitation = await self._invitations.get_by_id(invitation_id)
        if not old_invitation:
            raise EntityNotFoundError("Invitation", str(invitation_id))
        if old_invitation.status != InvitationStatus.PENDING:
            raise ValidationError("Only pending invitations can be resent")

        old_invitation.status = InvitationStatus.REVOKED
        await self._invitations.update(old_invitation)

        new_token = secrets.token_urlsafe(32)
        new_token_hash = hashlib.sha256(new_token.encode()).hexdigest()

        new_invitation = Invitation(
            org_id=old_invitation.org_id,
            email=old_invitation.email,
            invited_by=old_invitation.invited_by,
            role_id=old_invitation.role_id,
            status=InvitationStatus.PENDING,
            token_hash=new_token_hash,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
        await self._invitations.save(new_invitation)

        org = await self._orgs.get_by_id(old_invitation.org_id)
        org_name = org.name if org else "your organization"
        subject, body_html, action_url = email_tpl.org_invitation(
            new_token, org_name, resent=True,
        )
        await self._email.send(EmailMessage(
            to=old_invitation.email, subject=subject, body_html=body_html,
            action_url=action_url, email_type="org_invitation",
        ))

        await self._write_tenant_audit(
            old_invitation.org_id,
            account_id=resent_by,
            event_type="invitation_resent",
            detail={
                "old_invitation_id": str(invitation_id),
                "new_invitation_id": str(new_invitation.id),
            },
        )
        await self._session.commit()
        return InvitationDTO.from_entity(new_invitation)

    async def remove_member(
        self,
        membership_id: uuid.UUID,
        *,
        removed_by: uuid.UUID | None = None,
    ) -> MembershipDTO:
        mr = await self._member_roles.get_by_id(membership_id)
        if not mr:
            raise EntityNotFoundError("OrgMemberRole", str(membership_id))
        if mr.status == MembershipStatus.REMOVED:
            raise ValidationError("Member is already removed")
        mr.status = MembershipStatus.REMOVED
        await self._member_roles.update(mr)
        await self._write_tenant_audit(
            mr.org_id,
            account_id=removed_by,
            event_type="member_removed",
            detail={"membership_id": str(membership_id), "provider_id": str(mr.provider_id)},
        )
        await self._session.commit()
        return MembershipDTO.from_entity(mr)

    async def get_audit_log(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        event_type: str | None = None,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        search: str | None = None,
    ) -> tuple[list[dict], int]:
        """List audit entries from the tenant-scoped audit_log.

        The session must already have search_path set to the tenant schema
        (via get_tenant_session in the route).
        """
        return await self._tenant_audit.list_entries(
            limit=limit,
            offset=offset,
            event_type=event_type,
            from_date=from_date,
            to_date=to_date,
            search=search,
        )


class AdminService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._accounts = SqlAlchemyAccountRepository(session)
        self._orgs = SqlAlchemyOrganizationRepository(session)
        self._platform_audit = SqlAlchemyPlatformAuditLogRepository(session)
        self._tenant_audit = SqlAlchemyTenantAuditLogRepository(session)

    async def deactivate_account(
        self,
        account_id: uuid.UUID,
        *,
        deactivated_by: uuid.UUID | None = None,
    ) -> AccountDTO:
        account = await self._accounts.get_by_id(account_id)
        if not account:
            raise EntityNotFoundError("Account", str(account_id))
        if account.status == AccountStatus.DEACTIVATED:
            raise ValidationError("Account is already deactivated")
        account.status = AccountStatus.DEACTIVATED
        account.token_version += 1
        await self._accounts.update(account)
        await self._platform_audit.append(
            account_id=deactivated_by,
            event_type="account_deactivated",
            detail={"target_account_id": str(account_id)},
        )
        await self._session.commit()
        return AccountDTO.from_entity(account)

    async def reactivate_account(
        self,
        account_id: uuid.UUID,
        *,
        reactivated_by: uuid.UUID | None = None,
    ) -> AccountDTO:
        account = await self._accounts.get_by_id(account_id)
        if not account:
            raise EntityNotFoundError("Account", str(account_id))
        if account.status != AccountStatus.DEACTIVATED:
            raise ValidationError("Only deactivated accounts can be reactivated")
        account.status = AccountStatus.ACTIVE
        await self._accounts.update(account)
        await self._platform_audit.append(
            account_id=reactivated_by,
            event_type="account_reactivated",
            detail={"target_account_id": str(account_id)},
        )
        await self._session.commit()
        return AccountDTO.from_entity(account)

    async def suspend_org(
        self,
        org_id: uuid.UUID,
        *,
        suspended_by: uuid.UUID | None = None,
    ) -> OrganizationDTO:
        org = await self._orgs.get_by_id(org_id)
        if not org:
            raise EntityNotFoundError("Organization", str(org_id))
        if org.status != OrgStatus.ACTIVE:
            raise ValidationError(f"Organization cannot be suspended (status: {org.status.value})")
        org.status = OrgStatus.SUSPENDED
        await self._orgs.update(org)
        schema = f"tenant_{org.slug}"
        async with tenant_scope(self._session, schema):
            await self._tenant_audit.append(
                account_id=suspended_by,
                event_type="org_suspended",
                detail={},
            )
        await self._session.commit()
        return OrganizationDTO.from_entity(org)

    async def reactivate_org(
        self,
        org_id: uuid.UUID,
        *,
        reactivated_by: uuid.UUID | None = None,
    ) -> OrganizationDTO:
        org = await self._orgs.get_by_id(org_id)
        if not org:
            raise EntityNotFoundError("Organization", str(org_id))
        if org.status != OrgStatus.SUSPENDED:
            raise ValidationError("Only suspended organizations can be reactivated")
        org.status = OrgStatus.ACTIVE
        await self._orgs.update(org)
        schema = f"tenant_{org.slug}"
        async with tenant_scope(self._session, schema):
            await self._tenant_audit.append(
                account_id=reactivated_by,
                event_type="org_reactivated",
                detail={},
            )
        await self._session.commit()
        return OrganizationDTO.from_entity(org)


class OnboardingService:
    """Handles org onboarding invitation lifecycle: send, validate, complete."""

    ONBOARDING_EXPIRY_DAYS = 30

    def __init__(self, session: AsyncSession, *, email_service: EmailService | None = None) -> None:
        self._session = session
        self._email = email_service or get_email_service()
        self._onboarding = SqlAlchemyOnboardingInvitationRepository(session)
        self._accounts = SqlAlchemyAccountRepository(session)
        self._providers = SqlAlchemyProviderRepository(session)
        self._orgs = SqlAlchemyOrganizationRepository(session)
        self._member_roles = SqlAlchemyOrgMemberRoleRepository(session)
        self._roles = SqlAlchemyRoleRepository(session)
        self._platform_audit = SqlAlchemyPlatformAuditLogRepository(session)
        self._tenant_audit = SqlAlchemyTenantAuditLogRepository(session)

    async def send_invitation(
        self,
        email: str,
        invited_by_account_id: uuid.UUID,
        pre_config: dict | None = None,
    ) -> OnboardingInvitationDTO:
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()

        invitation = OrgOnboardingInvitation(
            email=email.lower().strip(),
            invited_by=invited_by_account_id,
            status=OnboardingInvitationStatus.PENDING,
            token_hash=token_hash,
            expires_at=datetime.now(timezone.utc) + timedelta(days=self.ONBOARDING_EXPIRY_DAYS),
            pre_config=pre_config,
        )
        await self._onboarding.save(invitation)

        subject, body_html, action_url = email_tpl.org_onboarding(token)
        await self._email.send(EmailMessage(
            to=email.lower().strip(), subject=subject, body_html=body_html,
            action_url=action_url, email_type="org_onboarding",
        ))

        await self._platform_audit.append(
            account_id=invited_by_account_id,
            event_type="org_onboarding_invitation_sent",
            detail={"email": email},
        )
        await self._session.commit()
        return OnboardingInvitationDTO.from_entity(invitation)

    async def validate_invitation(
        self, raw_token: str
    ) -> OnboardingValidationDTO:
        token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
        invitation = await self._onboarding.get_by_token_hash(token_hash)
        if not invitation:
            raise ValidationError("Invalid onboarding token")

        if invitation.status != OnboardingInvitationStatus.PENDING:
            raise ValidationError(f"Invitation is {invitation.status.value}")

        if invitation.expires_at and invitation.expires_at < datetime.now(timezone.utc):
            invitation.status = OnboardingInvitationStatus.EXPIRED
            await self._onboarding.update(invitation)
            await self._session.commit()
            raise ValidationError("Invitation has expired")

        account = await self._accounts.get_by_email(invitation.email)
        account_exists = account is not None
        display_name: str | None = None
        if account_exists:
            provider = await self._providers.get_by_account_id(account.id)
            if provider:
                display_name = provider.display_name or provider.full_name

        return OnboardingValidationDTO(
            valid=True,
            email=invitation.email,
            pre_config=invitation.pre_config,
            account_exists=account_exists,
            display_name=display_name,
        )

    async def check_slug_available(self, slug_str: str) -> bool:
        try:
            Slug(slug_str)
        except (ValueError, ValidationError):
            return False
        existing = await self._orgs.get_by_slug(slug_str)
        return existing is None

    async def complete_onboarding(
        self,
        raw_token: str,
        *,
        password: str,
        first_name: str | None = None,
        last_name: str | None = None,
        phone: str | None = None,
        org_name: str,
        org_slug: str | None = None,
        tier: str = "standard",
    ) -> OnboardingResultDTO:
        token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
        invitation = await self._onboarding.get_by_token_hash(token_hash)
        if not invitation:
            raise ValidationError("Invalid onboarding token")
        if invitation.status != OnboardingInvitationStatus.PENDING:
            raise ValidationError(f"Invitation is {invitation.status.value}")
        if invitation.expires_at and invitation.expires_at < datetime.now(timezone.utc):
            invitation.status = OnboardingInvitationStatus.EXPIRED
            await self._onboarding.update(invitation)
            await self._session.commit()
            raise ValidationError("Invitation has expired")

        org_name = org_name.strip()
        if not org_name:
            raise ValidationError("Organization name is required")

        existing_account = await self._accounts.get_by_email(invitation.email)

        if existing_account:
            if not existing_account.password_hash or not verify_password(
                password, existing_account.password_hash
            ):
                raise UnauthorizedError("Invalid password")
            if existing_account.status != AccountStatus.ACTIVE:
                raise ValidationError(f"Account is {existing_account.status.value}")
            account = existing_account
            provider = await self._providers.get_by_account_id(account.id)
            if not provider:
                raise ValidationError("No provider profile found for this account")
        else:
            if not first_name or not last_name:
                raise ValidationError("First name and last name are required for new accounts")
            validate_password_policy(password, invitation.email)
            account = Account(
                email=Email(invitation.email),
                password_hash=hash_password(password),
                status=AccountStatus.ACTIVE,
            )
            await self._accounts.save(account)

            provider = Provider(
                account_id=account.id,
                first_name=first_name,
                last_name=last_name,
                display_name=f"{first_name} {last_name}".strip(),
                phone=phone or "",
            )
            await self._providers.save(provider)

        # --- Organization creation ---
        slug_str = org_slug or Slug.from_name(org_name)
        slug = Slug(slug_str)

        existing_org = await self._orgs.get_by_slug(str(slug))
        if existing_org:
            raise ValidationError(f"Organization slug '{slug_str}' is already taken")

        org = Organization(name=org_name, slug=slug, tier=tier, status=OrgStatus.ACTIVE)
        await self._orgs.save(org)

        await create_tenant_schema(self._session, str(slug))

        # --- Seed default roles ---
        for role_def in DEFAULT_ROLES:
            role = Role(
                org_id=org.id,
                name=role_def["name"],
                description=role_def["description"],
                permissions=role_def["permissions"],
                is_system_role=True,
            )
            await self._roles.save(role)

        # --- Create member role (org_admin) ---
        admin_role = await self._roles.get_by_org_and_name(org.id, "org_admin")
        member_role = OrgMemberRole(
            provider_id=provider.id,
            org_id=org.id,
            role_id=admin_role.id if admin_role else uuid.uuid4(),
            assigned_by=provider.id,
            status=MembershipStatus.ACTIVE,
            joined_at=datetime.now(timezone.utc),
        )
        await self._member_roles.save(member_role)

        # --- Finalize invitation ---
        invitation.status = OnboardingInvitationStatus.ACCEPTED
        invitation.accepted_at = datetime.now(timezone.utc)
        invitation.org_id = org.id
        await self._onboarding.update(invitation)

        async with tenant_scope(self._session, f"tenant_{slug}"):
            await self._tenant_audit.append(
                account_id=account.id,
                event_type="org_onboarding_completed",
                detail={
                    "org_name": org_name,
                    "org_slug": str(slug),
                    "new_account": existing_account is None,
                },
            )

        # --- Mint tokens ---
        permissions = await get_member_role_permissions(self._session, member_role.id)
        tokens = TokenPairDTO(
            access_token=create_access_token(
                account_id=account.id,
                provider_id=provider.id,
                org_id=org.id,
                permissions=permissions,
                is_platform_admin=account.is_platform_admin,
            ),
            refresh_token=create_refresh_token(account.id, account.token_version),
        )

        await self._session.commit()

        return OnboardingResultDTO(
            tokens=tokens,
            provider=ProviderDTO.from_entity(provider),
            organization=OrganizationDTO.from_entity(org),
        )

    async def list_invitations(self) -> list[OnboardingInvitationDTO]:
        invitations = await self._onboarding.list_all()
        return [OnboardingInvitationDTO.from_entity(i) for i in invitations]

    async def revoke_invitation(
        self,
        invitation_id: uuid.UUID,
        *,
        revoked_by: uuid.UUID | None = None,
    ) -> OnboardingInvitationDTO:
        invitation = await self._onboarding.get_by_id(invitation_id)
        if not invitation:
            raise EntityNotFoundError("OnboardingInvitation", str(invitation_id))
        if invitation.status != OnboardingInvitationStatus.PENDING:
            raise ValidationError("Only pending invitations can be revoked")
        invitation.status = OnboardingInvitationStatus.REVOKED
        await self._onboarding.update(invitation)
        await self._platform_audit.append(
            account_id=revoked_by,
            event_type="org_onboarding_invitation_revoked",
            detail={"invitation_id": str(invitation_id), "email": invitation.email},
        )
        await self._session.commit()
        return OnboardingInvitationDTO.from_entity(invitation)
