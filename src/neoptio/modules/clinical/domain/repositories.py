"""Clinical domain repository interfaces (ports) — abstract, no framework."""

from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from neoptio.modules.clinical.domain.entities import (
    BreakGlassAccessLog,
    BreakGlassGrant,
    CarePlan,
    CarePlanAccessPolicy,
    CareTeam,
    CareTeamMember,
    Document,
    Episode,
    Patient,
    PatientIdentifier,
    Task,
)


class PatientRepository(ABC):
    @abstractmethod
    async def get_by_id(self, patient_id: UUID) -> Patient | None: ...

    @abstractmethod
    async def list_all(
        self, *, limit: int = 50, offset: int = 0, include_deleted: bool = False
    ) -> list[Patient]: ...

    @abstractmethod
    async def search(
        self, query: str, *, limit: int = 50, offset: int = 0
    ) -> list[Patient]: ...

    @abstractmethod
    async def list_vignette_patients(
        self, *, limit: int = 50, offset: int = 0
    ) -> list[Patient]: ...

    @abstractmethod
    async def list_by_care_team_provider(
        self, provider_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[Patient]: ...

    @abstractmethod
    async def list_vignette_patients_by_provider(
        self, provider_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[Patient]: ...

    @abstractmethod
    async def save(self, patient: Patient) -> None: ...

    @abstractmethod
    async def update(self, patient: Patient) -> None: ...

    @abstractmethod
    async def count(self, *, include_deleted: bool = False) -> int: ...


class PatientIdentifierRepository(ABC):
    @abstractmethod
    async def list_by_patient(self, patient_id: UUID) -> list[PatientIdentifier]: ...

    @abstractmethod
    async def save(self, identifier: PatientIdentifier) -> None: ...

    @abstractmethod
    async def update(self, identifier: PatientIdentifier) -> None: ...

    @abstractmethod
    async def delete(self, identifier_id: UUID) -> None: ...


class CarePlanRepository(ABC):
    @abstractmethod
    async def get_by_id(self, care_plan_id: UUID) -> CarePlan | None: ...

    @abstractmethod
    async def list_by_patient(
        self, patient_id: UUID, *, include_deleted: bool = False
    ) -> list[CarePlan]: ...

    @abstractmethod
    async def save(self, care_plan: CarePlan) -> None: ...

    @abstractmethod
    async def update(self, care_plan: CarePlan) -> None: ...


class EpisodeRepository(ABC):
    @abstractmethod
    async def get_by_id(self, episode_id: UUID) -> Episode | None: ...

    @abstractmethod
    async def list_by_care_plan(
        self, care_plan_id: UUID, *, include_deleted: bool = False
    ) -> list[Episode]: ...

    @abstractmethod
    async def save(self, episode: Episode) -> None: ...

    @abstractmethod
    async def update(self, episode: Episode) -> None: ...


class TaskRepository(ABC):
    @abstractmethod
    async def get_by_id(self, task_id: UUID) -> Task | None: ...

    @abstractmethod
    async def list_by_episode(
        self, episode_id: UUID, *, include_deleted: bool = False
    ) -> list[Task]: ...

    @abstractmethod
    async def list_by_assigned_to(
        self, provider_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[Task]: ...

    @abstractmethod
    async def list_by_assigned_to_enriched(
        self, provider_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[tuple[Task, UUID | None, UUID | None]]: ...

    @abstractmethod
    async def list_by_patient_care_teams(
        self, provider_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[Task]: ...

    @abstractmethod
    async def list_by_patient_care_teams_enriched(
        self, provider_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[tuple[Task, UUID | None, UUID | None]]: ...

    @abstractmethod
    async def save(self, task: Task) -> None: ...

    @abstractmethod
    async def update(self, task: Task) -> None: ...


class CareTeamRepository(ABC):
    @abstractmethod
    async def get_by_id(self, care_team_id: UUID) -> CareTeam | None: ...

    @abstractmethod
    async def get_by_care_plan(self, care_plan_id: UUID) -> CareTeam | None: ...

    @abstractmethod
    async def list_all(self, *, limit: int = 50, offset: int = 0) -> list[CareTeam]: ...

    @abstractmethod
    async def list_by_org(self, org_id: UUID, *, limit: int = 50, offset: int = 0) -> list[CareTeam]: ...

    @abstractmethod
    async def save(self, care_team: CareTeam) -> None: ...

    @abstractmethod
    async def update(self, care_team: CareTeam) -> None: ...


class CareTeamMemberRepository(ABC):
    @abstractmethod
    async def list_by_care_team(self, care_team_id: UUID) -> list[CareTeamMember]: ...

    @abstractmethod
    async def get_by_team_and_provider(
        self, care_team_id: UUID, provider_id: UUID
    ) -> CareTeamMember | None: ...

    @abstractmethod
    async def is_provider_on_patient_care_team(
        self, provider_id: UUID, patient_id: UUID
    ) -> bool: ...

    @abstractmethod
    async def save(self, member: CareTeamMember) -> None: ...

    @abstractmethod
    async def update(self, member: CareTeamMember) -> None: ...

    @abstractmethod
    async def delete(self, member_id: UUID) -> None: ...


class DocumentRepository(ABC):
    @abstractmethod
    async def get_by_id(self, document_id: UUID) -> Document | None: ...

    @abstractmethod
    async def list_by_patient(
        self, patient_id: UUID, *, include_archived: bool = False
    ) -> list[Document]: ...

    @abstractmethod
    async def save(self, document: Document) -> None: ...

    @abstractmethod
    async def update(self, document: Document) -> None: ...


class CarePlanAccessPolicyRepository(ABC):
    @abstractmethod
    async def get_org_default(self) -> CarePlanAccessPolicy | None: ...

    @abstractmethod
    async def get_by_care_plan(self, care_plan_id: UUID) -> CarePlanAccessPolicy | None: ...

    @abstractmethod
    async def save(self, policy: CarePlanAccessPolicy) -> None: ...

    @abstractmethod
    async def update(self, policy: CarePlanAccessPolicy) -> None: ...


class BreakGlassGrantRepository(ABC):
    @abstractmethod
    async def get_by_id(self, grant_id: UUID) -> BreakGlassGrant | None: ...

    @abstractmethod
    async def get_active_grant(
        self, provider_id: UUID, patient_id: UUID
    ) -> BreakGlassGrant | None: ...

    @abstractmethod
    async def list_all(
        self, *, limit: int = 50, offset: int = 0
    ) -> list[BreakGlassGrant]: ...

    @abstractmethod
    async def list_by_patient(self, patient_id: UUID) -> list[BreakGlassGrant]: ...

    @abstractmethod
    async def save(self, grant: BreakGlassGrant) -> None: ...

    @abstractmethod
    async def update(self, grant: BreakGlassGrant) -> None: ...


class BreakGlassAccessLogRepository(ABC):
    @abstractmethod
    async def save(self, log: BreakGlassAccessLog) -> None: ...

    @abstractmethod
    async def update(self, log: BreakGlassAccessLog) -> None: ...

    @abstractmethod
    async def list_by_grant(
        self, grant_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[BreakGlassAccessLog]: ...

    @abstractmethod
    async def list_by_requester(
        self, requester_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[BreakGlassAccessLog]: ...
