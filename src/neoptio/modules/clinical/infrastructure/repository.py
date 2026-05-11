"""Clinical infrastructure — concrete SQLAlchemy repository implementations."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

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
from neoptio.modules.clinical.domain.enums import (
    AccessModel,
    CarePlanStatus,
    CareTeamStatus,
    DataClassification,
    DocumentStatus,
    DocumentType,
    EpisodeStatus,
    PatientStatus,
    RegistrationStatus,
    TaskPriority,
    TaskStatus,
)
from neoptio.modules.clinical.domain.repositories import (
    BreakGlassAccessLogRepository,
    BreakGlassGrantRepository,
    CarePlanAccessPolicyRepository,
    CarePlanRepository,
    CareTeamMemberRepository,
    CareTeamRepository,
    DocumentRepository,
    EpisodeRepository,
    PatientIdentifierRepository,
    PatientRepository,
    TaskRepository,
)
from neoptio.modules.clinical.infrastructure.models import (
    BreakGlassAccessLogModel,
    BreakGlassGrantModel,
    CarePlanAccessPolicyModel,
    CarePlanModel,
    CareTeamMemberModel,
    CareTeamModel,
    DocumentModel,
    EpisodeModel,
    PatientIdentifierModel,
    PatientModel,
    TaskModel,
)
from neoptio.modules.identity.infrastructure.models import OrgMemberRoleModel


# ── Patient ──


class SqlAlchemyPatientRepository(PatientRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: PatientModel) -> Patient:
        return Patient(
            id=m.id,
            account_id=m.account_id,
            first_name=m.first_name,
            last_name=m.last_name,
            middle_name=m.middle_name,
            date_of_birth=m.date_of_birth,
            sex=m.sex,
            gender_identity=m.gender_identity,
            email=m.email,
            phone=m.phone,
            language_preference=m.language_preference,
            status=PatientStatus(m.status),
            is_deceased=m.is_deceased,
            deceased_at=m.deceased_at,
            registration_status=RegistrationStatus(m.registration_status),
            data_classification=DataClassification(m.data_classification),
            created_by=m.created_by,
            created_at=m.created_at,
            updated_at=m.updated_at,
            deleted_at=m.deleted_at,
        )

    async def get_by_id(self, patient_id: uuid.UUID) -> Patient | None:
        m = await self._session.get(PatientModel, patient_id)
        return self._to_entity(m) if m else None

    async def list_all(
        self, *, limit: int = 50, offset: int = 0, include_deleted: bool = False
    ) -> list[Patient]:
        stmt = select(PatientModel)
        if not include_deleted:
            stmt = stmt.where(PatientModel.deleted_at.is_(None))
        stmt = stmt.order_by(PatientModel.created_at.desc()).limit(limit).offset(offset)
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def search(
        self, query: str, *, limit: int = 50, offset: int = 0
    ) -> list[Patient]:
        pattern = f"%{query}%"
        stmt = (
            select(PatientModel)
            .where(
                PatientModel.deleted_at.is_(None),
                (PatientModel.first_name.ilike(pattern))
                | (PatientModel.last_name.ilike(pattern))
                | (PatientModel.email.ilike(pattern)),
            )
            .order_by(PatientModel.last_name)
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def list_vignette_patients(
        self, *, limit: int = 50, offset: int = 0
    ) -> list[Patient]:
        stmt = (
            select(PatientModel)
            .join(CarePlanModel, CarePlanModel.patient_id == PatientModel.id)
            .where(
                CarePlanModel.vignette.is_(True),
                CarePlanModel.deleted_at.is_(None),
                PatientModel.deleted_at.is_(None),
            )
            .distinct()
            .order_by(PatientModel.last_name)
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def list_by_care_team_provider(
        self, provider_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[Patient]:
        stmt = (
            select(PatientModel)
            .join(CarePlanModel, CarePlanModel.patient_id == PatientModel.id)
            .join(CareTeamModel, CareTeamModel.care_plan_id == CarePlanModel.id)
            .join(CareTeamMemberModel, CareTeamMemberModel.care_team_id == CareTeamModel.id)
            .where(
                CareTeamMemberModel.provider_id == provider_id,
                CareTeamMemberModel.period_end.is_(None),
                CareTeamModel.status == CareTeamStatus.ACTIVE.value,
                PatientModel.deleted_at.is_(None),
            )
            .distinct()
            .order_by(PatientModel.last_name)
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def list_vignette_patients_by_provider(
        self, provider_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[Patient]:
        stmt = (
            select(PatientModel)
            .join(CarePlanModel, CarePlanModel.patient_id == PatientModel.id)
            .join(CareTeamModel, CareTeamModel.care_plan_id == CarePlanModel.id)
            .join(CareTeamMemberModel, CareTeamMemberModel.care_team_id == CareTeamModel.id)
            .where(
                CarePlanModel.vignette.is_(True),
                CarePlanModel.deleted_at.is_(None),
                CareTeamMemberModel.provider_id == provider_id,
                CareTeamMemberModel.period_end.is_(None),
                CareTeamModel.status == CareTeamStatus.ACTIVE.value,
                PatientModel.deleted_at.is_(None),
            )
            .distinct()
            .order_by(PatientModel.last_name)
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def save(self, patient: Patient) -> None:
        m = PatientModel(
            id=patient.id,
            account_id=patient.account_id,
            first_name=patient.first_name,
            last_name=patient.last_name,
            middle_name=patient.middle_name,
            date_of_birth=patient.date_of_birth,
            sex=patient.sex,
            gender_identity=patient.gender_identity,
            email=patient.email,
            phone=patient.phone,
            language_preference=patient.language_preference,
            status=patient.status.value,
            is_deceased=patient.is_deceased,
            deceased_at=patient.deceased_at,
            registration_status=patient.registration_status.value,
            data_classification=patient.data_classification.value,
            created_by=patient.created_by,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, patient: Patient) -> None:
        m = await self._session.get(PatientModel, patient.id)
        if m is None:
            return
        m.first_name = patient.first_name
        m.last_name = patient.last_name
        m.middle_name = patient.middle_name
        m.date_of_birth = patient.date_of_birth
        m.sex = patient.sex
        m.gender_identity = patient.gender_identity
        m.email = patient.email
        m.phone = patient.phone
        m.language_preference = patient.language_preference
        m.status = patient.status.value
        m.is_deceased = patient.is_deceased
        m.deceased_at = patient.deceased_at
        m.registration_status = patient.registration_status.value
        m.data_classification = patient.data_classification.value
        m.deleted_at = patient.deleted_at
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()

    async def count(self, *, include_deleted: bool = False) -> int:
        stmt = select(func.count(PatientModel.id))
        if not include_deleted:
            stmt = stmt.where(PatientModel.deleted_at.is_(None))
        result = await self._session.execute(stmt)
        return result.scalar_one()


# ── Patient Identifier ──


class SqlAlchemyPatientIdentifierRepository(PatientIdentifierRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: PatientIdentifierModel) -> PatientIdentifier:
        return PatientIdentifier(
            id=m.id,
            patient_id=m.patient_id,
            identifier_type_id=m.identifier_type_id,
            value=m.value,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def list_by_patient(self, patient_id: uuid.UUID) -> list[PatientIdentifier]:
        stmt = select(PatientIdentifierModel).where(PatientIdentifierModel.patient_id == patient_id)
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def get_first_by_patients(self, patient_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
        """Return {patient_id: value} for the first identifier of each patient."""
        if not patient_ids:
            return {}
        from sqlalchemy import func
        subq = (
            select(
                PatientIdentifierModel.patient_id,
                func.min(PatientIdentifierModel.value).label("val"),
            )
            .where(PatientIdentifierModel.patient_id.in_(patient_ids))
            .group_by(PatientIdentifierModel.patient_id)
            .subquery()
        )
        stmt = select(subq.c.patient_id, subq.c.val)
        result = await self._session.execute(stmt)
        return {row[0]: row[1] for row in result}

    async def save(self, identifier: PatientIdentifier) -> None:
        m = PatientIdentifierModel(
            id=identifier.id,
            patient_id=identifier.patient_id,
            identifier_type_id=identifier.identifier_type_id,
            value=identifier.value,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, identifier: PatientIdentifier) -> None:
        m = await self._session.get(PatientIdentifierModel, identifier.id)
        if m is None:
            return
        m.value = identifier.value
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()

    async def delete(self, identifier_id: uuid.UUID) -> None:
        await self._session.execute(
            delete(PatientIdentifierModel).where(PatientIdentifierModel.id == identifier_id)
        )
        await self._session.flush()


# ── Care Plan ──


class SqlAlchemyCarePlanRepository(CarePlanRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: CarePlanModel) -> CarePlan:
        return CarePlan(
            id=m.id,
            patient_id=m.patient_id,
            title=m.title,
            description=m.description,
            primary_condition=m.primary_condition,
            severity=m.severity,
            vignette=m.vignette,
            status=CarePlanStatus(m.status),
            period_start=m.period_start,
            period_end=m.period_end,
            medical_history=m.medical_history or {},
            presenting_complaint=m.presenting_complaint or {},
            risk_factors=m.risk_factors or {},
            treatment_goals=m.treatment_goals or [],
            medications=m.medications or [],
            allergies=m.allergies or [],
            notes=m.notes or [],
            created_by=m.created_by,
            created_at=m.created_at,
            updated_at=m.updated_at,
            deleted_at=m.deleted_at,
        )

    async def get_by_id(self, care_plan_id: uuid.UUID) -> CarePlan | None:
        m = await self._session.get(CarePlanModel, care_plan_id)
        return self._to_entity(m) if m else None

    async def list_by_patient(
        self, patient_id: uuid.UUID, *, include_deleted: bool = False
    ) -> list[CarePlan]:
        stmt = select(CarePlanModel).where(CarePlanModel.patient_id == patient_id)
        if not include_deleted:
            stmt = stmt.where(CarePlanModel.deleted_at.is_(None))
        stmt = stmt.order_by(CarePlanModel.created_at.desc())
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def save(self, care_plan: CarePlan) -> None:
        m = CarePlanModel(
            id=care_plan.id,
            patient_id=care_plan.patient_id,
            title=care_plan.title,
            description=care_plan.description,
            primary_condition=care_plan.primary_condition,
            severity=care_plan.severity,
            vignette=care_plan.vignette,
            status=care_plan.status.value,
            period_start=care_plan.period_start,
            period_end=care_plan.period_end,
            medical_history=care_plan.medical_history,
            presenting_complaint=care_plan.presenting_complaint,
            risk_factors=care_plan.risk_factors,
            treatment_goals=care_plan.treatment_goals,
            medications=care_plan.medications,
            allergies=care_plan.allergies,
            notes=care_plan.notes,
            created_by=care_plan.created_by,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, care_plan: CarePlan) -> None:
        m = await self._session.get(CarePlanModel, care_plan.id)
        if m is None:
            return
        m.title = care_plan.title
        m.description = care_plan.description
        m.primary_condition = care_plan.primary_condition
        m.severity = care_plan.severity
        m.vignette = care_plan.vignette
        m.status = care_plan.status.value
        m.period_start = care_plan.period_start
        m.period_end = care_plan.period_end
        m.medical_history = care_plan.medical_history
        m.presenting_complaint = care_plan.presenting_complaint
        m.risk_factors = care_plan.risk_factors
        m.treatment_goals = care_plan.treatment_goals
        m.medications = care_plan.medications
        m.allergies = care_plan.allergies
        m.notes = care_plan.notes
        m.deleted_at = care_plan.deleted_at
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


# ── Episode ──


class SqlAlchemyEpisodeRepository(EpisodeRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: EpisodeModel) -> Episode:
        return Episode(
            id=m.id,
            care_plan_id=m.care_plan_id,
            title=m.title,
            description=m.description,
            status=EpisodeStatus(m.status),
            period_start=m.period_start,
            period_end=m.period_end,
            created_by=m.created_by,
            created_at=m.created_at,
            updated_at=m.updated_at,
            deleted_at=m.deleted_at,
        )

    async def get_by_id(self, episode_id: uuid.UUID) -> Episode | None:
        m = await self._session.get(EpisodeModel, episode_id)
        return self._to_entity(m) if m else None

    async def list_by_care_plan(
        self, care_plan_id: uuid.UUID, *, include_deleted: bool = False
    ) -> list[Episode]:
        stmt = select(EpisodeModel).where(EpisodeModel.care_plan_id == care_plan_id)
        if not include_deleted:
            stmt = stmt.where(EpisodeModel.deleted_at.is_(None))
        stmt = stmt.order_by(EpisodeModel.created_at.desc())
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def save(self, episode: Episode) -> None:
        m = EpisodeModel(
            id=episode.id,
            care_plan_id=episode.care_plan_id,
            title=episode.title,
            description=episode.description,
            status=episode.status.value,
            period_start=episode.period_start,
            period_end=episode.period_end,
            created_by=episode.created_by,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, episode: Episode) -> None:
        m = await self._session.get(EpisodeModel, episode.id)
        if m is None:
            return
        m.title = episode.title
        m.description = episode.description
        m.status = episode.status.value
        m.period_start = episode.period_start
        m.period_end = episode.period_end
        m.deleted_at = episode.deleted_at
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


# ── Task ──


class SqlAlchemyTaskRepository(TaskRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: TaskModel) -> Task:
        return Task(
            id=m.id,
            episode_id=m.episode_id,
            task_type=m.task_type,
            title=m.title,
            description=m.description,
            notes=m.notes,
            status=TaskStatus(m.status),
            priority=TaskPriority(m.priority),
            assigned_to=m.assigned_to,
            assessment_instance_id=m.assessment_instance_id,
            scheduled_at=m.scheduled_at,
            started_at=m.started_at,
            due_at=m.due_at,
            completed_at=m.completed_at,
            created_by=m.created_by,
            created_at=m.created_at,
            updated_at=m.updated_at,
            deleted_at=m.deleted_at,
        )

    async def get_by_id(self, task_id: uuid.UUID) -> Task | None:
        m = await self._session.get(TaskModel, task_id)
        return self._to_entity(m) if m else None

    async def list_by_episode(
        self, episode_id: uuid.UUID, *, include_deleted: bool = False
    ) -> list[Task]:
        stmt = select(TaskModel).where(TaskModel.episode_id == episode_id)
        if not include_deleted:
            stmt = stmt.where(TaskModel.deleted_at.is_(None))
        stmt = stmt.order_by(TaskModel.created_at.desc())
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def list_by_assigned_to(
        self, provider_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[Task]:
        stmt = (
            select(TaskModel)
            .where(
                TaskModel.assigned_to == provider_id,
                TaskModel.deleted_at.is_(None),
                TaskModel.status.notin_(["completed", "cancelled"]),
            )
            .order_by(TaskModel.priority.desc(), TaskModel.due_at.asc().nullslast())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def list_by_assigned_to_enriched(
        self, provider_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[tuple[Task, uuid.UUID | None, uuid.UUID | None]]:
        """Returns (task, care_plan_id, patient_id) via task -> episode -> care_plan."""
        stmt = (
            select(TaskModel, CarePlanModel.id.label("care_plan_id"), CarePlanModel.patient_id)
            .join(EpisodeModel, EpisodeModel.id == TaskModel.episode_id)
            .join(CarePlanModel, CarePlanModel.id == EpisodeModel.care_plan_id)
            .where(
                TaskModel.assigned_to == provider_id,
                TaskModel.deleted_at.is_(None),
                TaskModel.status.notin_(["completed", "cancelled"]),
            )
            .order_by(TaskModel.priority.desc(), TaskModel.due_at.asc().nullslast())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [
            (self._to_entity(row[0]), row[1], row[2])
            for row in result.all()
        ]

    async def list_by_patient_care_teams(
        self, provider_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[Task]:
        stmt = (
            select(TaskModel)
            .join(EpisodeModel, EpisodeModel.id == TaskModel.episode_id)
            .join(CarePlanModel, CarePlanModel.id == EpisodeModel.care_plan_id)
            .join(CareTeamModel, CareTeamModel.care_plan_id == CarePlanModel.id)
            .join(CareTeamMemberModel, CareTeamMemberModel.care_team_id == CareTeamModel.id)
            .where(
                CareTeamMemberModel.provider_id == provider_id,
                CareTeamMemberModel.period_end.is_(None),
                CareTeamModel.status == CareTeamStatus.ACTIVE.value,
                TaskModel.deleted_at.is_(None),
                TaskModel.status.notin_(["completed", "cancelled"]),
            )
            .order_by(TaskModel.priority.desc(), TaskModel.due_at.asc().nullslast())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def list_by_patient_care_teams_enriched(
        self, provider_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[tuple[Task, uuid.UUID | None, uuid.UUID | None]]:
        """Returns (task, care_plan_id, patient_id) for tasks on provider's care teams."""
        stmt = (
            select(TaskModel, CarePlanModel.id.label("care_plan_id"), CarePlanModel.patient_id)
            .join(EpisodeModel, EpisodeModel.id == TaskModel.episode_id)
            .join(CarePlanModel, CarePlanModel.id == EpisodeModel.care_plan_id)
            .join(CareTeamModel, CareTeamModel.care_plan_id == CarePlanModel.id)
            .join(CareTeamMemberModel, CareTeamMemberModel.care_team_id == CareTeamModel.id)
            .where(
                CareTeamMemberModel.provider_id == provider_id,
                CareTeamMemberModel.period_end.is_(None),
                CareTeamModel.status == CareTeamStatus.ACTIVE.value,
                TaskModel.deleted_at.is_(None),
                TaskModel.status.notin_(["completed", "cancelled"]),
            )
            .order_by(TaskModel.priority.desc(), TaskModel.due_at.asc().nullslast())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [
            (self._to_entity(row[0]), row[1], row[2])
            for row in result.all()
        ]

    async def save(self, task: Task) -> None:
        m = TaskModel(
            id=task.id,
            episode_id=task.episode_id,
            task_type=task.task_type,
            title=task.title,
            description=task.description,
            notes=task.notes,
            status=task.status.value,
            priority=task.priority.value,
            assigned_to=task.assigned_to,
            assessment_instance_id=task.assessment_instance_id,
            scheduled_at=task.scheduled_at,
            started_at=task.started_at,
            due_at=task.due_at,
            completed_at=task.completed_at,
            created_by=task.created_by,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, task: Task) -> None:
        m = await self._session.get(TaskModel, task.id)
        if m is None:
            return
        m.task_type = task.task_type
        m.title = task.title
        m.description = task.description
        m.notes = task.notes
        m.status = task.status.value
        m.priority = task.priority.value
        m.assigned_to = task.assigned_to
        m.assessment_instance_id = task.assessment_instance_id
        m.scheduled_at = task.scheduled_at
        m.started_at = task.started_at
        m.due_at = task.due_at
        m.completed_at = task.completed_at
        m.deleted_at = task.deleted_at
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


# ── Care Team ──


class SqlAlchemyCareTeamRepository(CareTeamRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: CareTeamModel) -> CareTeam:
        return CareTeam(
            id=m.id,
            care_plan_id=m.care_plan_id,
            name=m.name,
            status=CareTeamStatus(m.status),
            managing_provider_id=m.managing_provider_id,
            period_start=m.period_start,
            period_end=m.period_end,
            created_by=m.created_by,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def get_by_id(self, care_team_id: uuid.UUID) -> CareTeam | None:
        m = await self._session.get(CareTeamModel, care_team_id)
        return self._to_entity(m) if m else None

    async def get_by_care_plan(self, care_plan_id: uuid.UUID) -> CareTeam | None:
        result = await self._session.execute(
            select(CareTeamModel).where(CareTeamModel.care_plan_id == care_plan_id)
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def list_all(self, *, limit: int = 50, offset: int = 0) -> list[CareTeam]:
        stmt = (
            select(CareTeamModel)
            .order_by(CareTeamModel.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def list_by_org(
        self, org_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[CareTeam]:
        stmt = (
            select(CareTeamModel)
            .join(
                OrgMemberRoleModel,
                OrgMemberRoleModel.provider_id == CareTeamModel.managing_provider_id,
            )
            .where(OrgMemberRoleModel.org_id == org_id)
            .order_by(CareTeamModel.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def save(self, care_team: CareTeam) -> None:
        m = CareTeamModel(
            id=care_team.id,
            care_plan_id=care_team.care_plan_id,
            name=care_team.name,
            status=care_team.status.value,
            managing_provider_id=care_team.managing_provider_id,
            period_start=care_team.period_start,
            period_end=care_team.period_end,
            created_by=care_team.created_by,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, care_team: CareTeam) -> None:
        m = await self._session.get(CareTeamModel, care_team.id)
        if m is None:
            return
        m.name = care_team.name
        m.status = care_team.status.value
        m.managing_provider_id = care_team.managing_provider_id
        m.period_end = care_team.period_end
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


# ── Care Team Member ──


class SqlAlchemyCareTeamMemberRepository(CareTeamMemberRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: CareTeamMemberModel) -> CareTeamMember:
        return CareTeamMember(
            id=m.id,
            created_at=m.added_at,
            care_team_id=m.care_team_id,
            provider_id=m.provider_id,
            role_in_team=m.role_in_team,
            is_lead=m.is_lead,
            responsibility=m.responsibility,
            period_start=m.period_start,
            period_end=m.period_end,
            added_by=m.added_by,
            added_at=m.added_at,
        )

    async def list_by_care_team(self, care_team_id: uuid.UUID) -> list[CareTeamMember]:
        stmt = select(CareTeamMemberModel).where(
            CareTeamMemberModel.care_team_id == care_team_id
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def get_by_team_and_provider(
        self, care_team_id: uuid.UUID, provider_id: uuid.UUID
    ) -> CareTeamMember | None:
        result = await self._session.execute(
            select(CareTeamMemberModel).where(
                CareTeamMemberModel.care_team_id == care_team_id,
                CareTeamMemberModel.provider_id == provider_id,
            )
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def is_provider_on_patient_care_team(
        self, provider_id: uuid.UUID, patient_id: uuid.UUID
    ) -> bool:
        stmt = (
            select(func.count(CareTeamMemberModel.id))
            .join(CareTeamModel, CareTeamModel.id == CareTeamMemberModel.care_team_id)
            .join(CarePlanModel, CarePlanModel.id == CareTeamModel.care_plan_id)
            .where(
                CarePlanModel.patient_id == patient_id,
                CareTeamMemberModel.provider_id == provider_id,
                CareTeamMemberModel.period_end.is_(None),
                CareTeamModel.status == CareTeamStatus.ACTIVE.value,
            )
        )
        result = await self._session.execute(stmt)
        return result.scalar_one() > 0

    async def save(self, member: CareTeamMember) -> None:
        m = CareTeamMemberModel(
            id=member.id,
            care_team_id=member.care_team_id,
            provider_id=member.provider_id,
            role_in_team=member.role_in_team,
            is_lead=member.is_lead,
            responsibility=member.responsibility,
            period_start=member.period_start,
            period_end=member.period_end,
            added_by=member.added_by,
            added_at=member.added_at,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, member: CareTeamMember) -> None:
        m = await self._session.get(CareTeamMemberModel, member.id)
        if m is None:
            return
        m.role_in_team = member.role_in_team
        m.is_lead = member.is_lead
        m.responsibility = member.responsibility
        m.period_end = member.period_end
        await self._session.flush()

    async def delete(self, member_id: uuid.UUID) -> None:
        await self._session.execute(
            delete(CareTeamMemberModel).where(CareTeamMemberModel.id == member_id)
        )
        await self._session.flush()


# ── Document ──


class SqlAlchemyDocumentRepository(DocumentRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: DocumentModel) -> Document:
        return Document(
            id=m.id,
            patient_id=m.patient_id,
            care_plan_id=m.care_plan_id,
            filename=m.filename,
            file_type=m.file_type,
            storage_path=m.storage_path,
            document_hash=m.document_hash,
            document_type=DocumentType(m.document_type),
            status=DocumentStatus(m.status),
            document_source=m.document_source,
            uploaded_by=m.uploaded_by,
            uploaded_at=m.uploaded_at,
            archived_at=m.archived_at,
            archived_by=m.archived_by,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def get_by_id(self, document_id: uuid.UUID) -> Document | None:
        m = await self._session.get(DocumentModel, document_id)
        return self._to_entity(m) if m else None

    async def list_by_patient(
        self, patient_id: uuid.UUID, *, include_archived: bool = False
    ) -> list[Document]:
        stmt = select(DocumentModel).where(DocumentModel.patient_id == patient_id)
        if not include_archived:
            stmt = stmt.where(DocumentModel.archived_at.is_(None))
        stmt = stmt.order_by(DocumentModel.uploaded_at.desc())
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def save(self, document: Document) -> None:
        m = DocumentModel(
            id=document.id,
            patient_id=document.patient_id,
            care_plan_id=document.care_plan_id,
            filename=document.filename,
            file_type=document.file_type,
            storage_path=document.storage_path,
            document_hash=document.document_hash,
            document_type=document.document_type.value,
            status=document.status.value,
            document_source=document.document_source,
            uploaded_by=document.uploaded_by,
            uploaded_at=document.uploaded_at,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, document: Document) -> None:
        m = await self._session.get(DocumentModel, document.id)
        if m is None:
            return
        m.status = document.status.value
        m.archived_at = document.archived_at
        m.archived_by = document.archived_by
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


# ── Care Plan Access Policy ──


class SqlAlchemyCarePlanAccessPolicyRepository(CarePlanAccessPolicyRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: CarePlanAccessPolicyModel) -> CarePlanAccessPolicy:
        return CarePlanAccessPolicy(
            id=m.id,
            care_plan_id=m.care_plan_id,
            access_model=AccessModel(m.access_model),
            break_glass_enabled=m.break_glass_enabled,
            require_reason=m.require_reason,
            break_glass_duration_hours=m.break_glass_duration_hours,
            notify_patient=m.notify_patient,
            allow_revoke=m.allow_revoke,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def get_org_default(self) -> CarePlanAccessPolicy | None:
        result = await self._session.execute(
            select(CarePlanAccessPolicyModel).where(
                CarePlanAccessPolicyModel.care_plan_id.is_(None)
            ).limit(1)
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def get_by_care_plan(self, care_plan_id: uuid.UUID) -> CarePlanAccessPolicy | None:
        result = await self._session.execute(
            select(CarePlanAccessPolicyModel).where(
                CarePlanAccessPolicyModel.care_plan_id == care_plan_id
            )
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def save(self, policy: CarePlanAccessPolicy) -> None:
        m = CarePlanAccessPolicyModel(
            id=policy.id,
            care_plan_id=policy.care_plan_id,
            access_model=policy.access_model.value,
            break_glass_enabled=policy.break_glass_enabled,
            require_reason=policy.require_reason,
            break_glass_duration_hours=policy.break_glass_duration_hours,
            notify_patient=policy.notify_patient,
            allow_revoke=policy.allow_revoke,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, policy: CarePlanAccessPolicy) -> None:
        m = await self._session.get(CarePlanAccessPolicyModel, policy.id)
        if m is None:
            return
        m.access_model = policy.access_model.value
        m.break_glass_enabled = policy.break_glass_enabled
        m.require_reason = policy.require_reason
        m.break_glass_duration_hours = policy.break_glass_duration_hours
        m.notify_patient = policy.notify_patient
        m.allow_revoke = policy.allow_revoke
        m.updated_at = datetime.now(timezone.utc)
        await self._session.flush()


# ── Break Glass Grant ──


class SqlAlchemyBreakGlassGrantRepository(BreakGlassGrantRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: BreakGlassGrantModel) -> BreakGlassGrant:
        return BreakGlassGrant(
            id=m.id,
            patient_id=m.patient_id,
            granted_to_id=m.granted_to_id,
            reason=m.reason,
            granted_at=m.granted_at,
            expires_at=m.expires_at,
            revoked_at=m.revoked_at,
            revoked_by=m.revoked_by,
            created_at=m.created_at,
        )

    async def get_by_id(self, grant_id: uuid.UUID) -> BreakGlassGrant | None:
        m = await self._session.get(BreakGlassGrantModel, grant_id)
        return self._to_entity(m) if m else None

    async def get_active_grant(
        self, provider_id: uuid.UUID, patient_id: uuid.UUID
    ) -> BreakGlassGrant | None:
        now = datetime.now(timezone.utc)
        result = await self._session.execute(
            select(BreakGlassGrantModel).where(
                BreakGlassGrantModel.granted_to_id == provider_id,
                BreakGlassGrantModel.patient_id == patient_id,
                BreakGlassGrantModel.expires_at > now,
                BreakGlassGrantModel.revoked_at.is_(None),
            )
        )
        m = result.scalar_one_or_none()
        return self._to_entity(m) if m else None

    async def list_all(
        self, *, limit: int = 50, offset: int = 0
    ) -> list[BreakGlassGrant]:
        stmt = (
            select(BreakGlassGrantModel)
            .order_by(BreakGlassGrantModel.granted_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def list_by_patient(self, patient_id: uuid.UUID) -> list[BreakGlassGrant]:
        stmt = (
            select(BreakGlassGrantModel)
            .where(BreakGlassGrantModel.patient_id == patient_id)
            .order_by(BreakGlassGrantModel.granted_at.desc())
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def save(self, grant: BreakGlassGrant) -> None:
        m = BreakGlassGrantModel(
            id=grant.id,
            patient_id=grant.patient_id,
            granted_to_id=grant.granted_to_id,
            reason=grant.reason,
            granted_at=grant.granted_at,
            expires_at=grant.expires_at,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, grant: BreakGlassGrant) -> None:
        m = await self._session.get(BreakGlassGrantModel, grant.id)
        if m is None:
            return
        m.revoked_at = grant.revoked_at
        m.revoked_by = grant.revoked_by
        await self._session.flush()


# ── Break Glass Access Log ──


class SqlAlchemyBreakGlassAccessLogRepository(BreakGlassAccessLogRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, m: BreakGlassAccessLogModel) -> BreakGlassAccessLog:
        return BreakGlassAccessLog(
            id=m.id,
            grant_id=m.grant_id,
            requester_id=m.requester_id,
            session_start=m.session_start,
            session_end=m.session_end,
            ip_address=str(m.ip_address) if m.ip_address else None,
            user_agent=m.user_agent,
            resources_accessed=m.resources_accessed or [],
            access_count=m.access_count,
            duration_seconds=m.duration_seconds,
            created_at=m.created_at,
        )

    async def save(self, log: BreakGlassAccessLog) -> None:
        m = BreakGlassAccessLogModel(
            id=log.id,
            grant_id=log.grant_id,
            requester_id=log.requester_id,
            session_start=log.session_start,
            session_end=log.session_end,
            ip_address=log.ip_address,
            user_agent=log.user_agent,
            resources_accessed=log.resources_accessed,
            access_count=log.access_count,
            duration_seconds=log.duration_seconds,
        )
        self._session.add(m)
        await self._session.flush()

    async def update(self, log: BreakGlassAccessLog) -> None:
        m = await self._session.get(BreakGlassAccessLogModel, log.id)
        if m is None:
            return
        m.session_end = log.session_end
        m.resources_accessed = log.resources_accessed
        m.access_count = log.access_count
        m.duration_seconds = log.duration_seconds
        await self._session.flush()

    async def list_by_grant(
        self, grant_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[BreakGlassAccessLog]:
        stmt = (
            select(BreakGlassAccessLogModel)
            .where(BreakGlassAccessLogModel.grant_id == grant_id)
            .order_by(BreakGlassAccessLogModel.session_start.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]

    async def list_by_requester(
        self, requester_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[BreakGlassAccessLog]:
        stmt = (
            select(BreakGlassAccessLogModel)
            .where(BreakGlassAccessLogModel.requester_id == requester_id)
            .order_by(BreakGlassAccessLogModel.session_start.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return [self._to_entity(m) for m in result.scalars()]
