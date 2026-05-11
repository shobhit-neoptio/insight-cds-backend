"""Identity domain repository interfaces (ports) — abstract, no framework."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from uuid import UUID

from neoptio.modules.identity.domain.entities import (
    Account,
    Invitation,
    OrgMemberRole,
    OrgOnboardingInvitation,
    Organization,
    Provider,
    Role,
)


class AccountRepository(ABC):
    @abstractmethod
    async def get_by_id(self, account_id: UUID) -> Account | None: ...

    @abstractmethod
    async def get_by_email(self, email: str) -> Account | None: ...

    @abstractmethod
    async def save(self, account: Account) -> None: ...

    @abstractmethod
    async def update(self, account: Account) -> None: ...


class ProviderRepository(ABC):
    @abstractmethod
    async def get_by_id(self, provider_id: UUID) -> Provider | None: ...

    @abstractmethod
    async def get_by_account_id(self, account_id: UUID) -> Provider | None: ...

    @abstractmethod
    async def save(self, provider: Provider) -> None: ...

    @abstractmethod
    async def update(self, provider: Provider) -> None: ...


class OrganizationRepository(ABC):
    @abstractmethod
    async def get_by_id(self, org_id: UUID) -> Organization | None: ...

    @abstractmethod
    async def get_by_slug(self, slug: str) -> Organization | None: ...

    @abstractmethod
    async def save(self, org: Organization) -> None: ...

    @abstractmethod
    async def list_all(self) -> list[Organization]: ...

    @abstractmethod
    async def update(self, org: Organization) -> None: ...


class OrgMemberRoleRepository(ABC):
    @abstractmethod
    async def get_by_id(self, member_role_id: UUID) -> OrgMemberRole | None: ...

    @abstractmethod
    async def get_by_provider_and_org(
        self, provider_id: UUID, org_id: UUID
    ) -> OrgMemberRole | None: ...

    @abstractmethod
    async def list_by_provider(self, provider_id: UUID) -> list[OrgMemberRole]: ...

    @abstractmethod
    async def list_by_org(self, org_id: UUID) -> list[OrgMemberRole]: ...

    @abstractmethod
    async def list_by_org_and_status(
        self, org_id: UUID, status: str
    ) -> list[OrgMemberRole]: ...

    @abstractmethod
    async def save(self, member_role: OrgMemberRole) -> None: ...

    @abstractmethod
    async def update(self, member_role: OrgMemberRole) -> None: ...


class RoleRepository(ABC):
    @abstractmethod
    async def get_by_id(self, role_id: UUID) -> Role | None: ...

    @abstractmethod
    async def get_by_org_and_name(self, org_id: UUID, name: str) -> Role | None: ...

    @abstractmethod
    async def list_by_org(self, org_id: UUID) -> list[Role]: ...

    @abstractmethod
    async def save(self, role: Role) -> None: ...

    @abstractmethod
    async def update(self, role: Role) -> None: ...


class InvitationRepository(ABC):
    @abstractmethod
    async def get_by_id(self, invitation_id: UUID) -> Invitation | None: ...

    @abstractmethod
    async def get_by_token_hash(self, token_hash: str) -> Invitation | None: ...

    @abstractmethod
    async def list_by_org(self, org_id: UUID) -> list[Invitation]: ...

    @abstractmethod
    async def save(self, invitation: Invitation) -> None: ...

    @abstractmethod
    async def update(self, invitation: Invitation) -> None: ...


class OnboardingInvitationRepository(ABC):
    @abstractmethod
    async def get_by_id(self, invitation_id: UUID) -> OrgOnboardingInvitation | None: ...

    @abstractmethod
    async def get_by_token_hash(self, token_hash: str) -> OrgOnboardingInvitation | None: ...

    @abstractmethod
    async def list_all(self) -> list[OrgOnboardingInvitation]: ...

    @abstractmethod
    async def save(self, invitation: OrgOnboardingInvitation) -> None: ...

    @abstractmethod
    async def update(self, invitation: OrgOnboardingInvitation) -> None: ...


class TenantAuditLogRepository(ABC):
    """Writes to tenant-scoped audit_log (requires tenant search_path)."""

    @abstractmethod
    async def append(
        self,
        *,
        account_id: UUID | None = None,
        event_type: str,
        detail: dict | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None: ...

    @abstractmethod
    async def list_entries(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        event_type: str | None = None,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        search: str | None = None,
    ) -> tuple[list[dict], int]: ...


class PlatformAuditLogRepository(ABC):
    """Writes to shared.platform_audit_log for auth/account events."""

    @abstractmethod
    async def append(
        self,
        *,
        account_id: UUID | None = None,
        org_id: UUID | None = None,
        event_type: str,
        detail: dict | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None: ...
