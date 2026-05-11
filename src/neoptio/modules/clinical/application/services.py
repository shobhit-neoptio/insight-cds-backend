"""Clinical application services — orchestrate domain logic through repository ports."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.modules.clinical.application.dtos import (
    AccessPolicyDTO,
    BreakGlassAccessLogDTO,
    BreakGlassGrantDTO,
    CarePlanDTO,
    CareTeamDTO,
    CareTeamMemberDTO,
    DocumentDTO,
    EpisodeDTO,
    MyCareTeamDTO,
    PatientDTO,
    PatientIdentifierDTO,
    TaskDTO,
)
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
from neoptio.modules.clinical.domain.rules import (
    validate_care_plan_transition,
    validate_episode_transition,
    validate_task_transition,
)
from neoptio.modules.clinical.infrastructure.repository import (
    SqlAlchemyBreakGlassAccessLogRepository,
    SqlAlchemyBreakGlassGrantRepository,
    SqlAlchemyCarePlanAccessPolicyRepository,
    SqlAlchemyCarePlanRepository,
    SqlAlchemyCareTeamMemberRepository,
    SqlAlchemyCareTeamRepository,
    SqlAlchemyDocumentRepository,
    SqlAlchemyEpisodeRepository,
    SqlAlchemyPatientIdentifierRepository,
    SqlAlchemyPatientRepository,
    SqlAlchemyTaskRepository,
)
from neoptio.shared_kernel.errors import (
    EntityNotFoundError,
    ForbiddenError,
    ValidationError,
    parse_enum,
)

logger = logging.getLogger("neoptio.clinical")


def _require_non_empty(value: str, label: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValidationError(f"{label} must not be empty")
    return stripped


def _require_not_deleted(entity: Patient | CarePlan | Episode | Task, label: str) -> None:
    if hasattr(entity, "deleted_at") and entity.deleted_at is not None:
        raise ValidationError(f"Cannot operate on deleted {label}")


class PatientService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._patients = SqlAlchemyPatientRepository(session)
        self._identifiers = SqlAlchemyPatientIdentifierRepository(session)
        self._access_policies = SqlAlchemyCarePlanAccessPolicyRepository(session)
        self._care_team_members = SqlAlchemyCareTeamMemberRepository(session)
        self._break_glass = SqlAlchemyBreakGlassGrantRepository(session)

    async def create_patient(
        self,
        *,
        first_name: str,
        last_name: str,
        created_by: uuid.UUID,
        account_id: uuid.UUID | None = None,
        middle_name: str | None = None,
        date_of_birth: datetime | None = None,
        sex: str | None = None,
        gender_identity: str | None = None,
        email: str | None = None,
        phone: str | None = None,
        language_preference: str = "en",
        data_classification: str = "production",
        registration_status: str = "unregistered",
    ) -> PatientDTO:
        first_name = _require_non_empty(first_name, "First name")
        last_name = _require_non_empty(last_name, "Last name")

        patient = Patient(
            account_id=account_id,
            first_name=first_name,
            last_name=last_name,
            middle_name=middle_name.strip() if middle_name else None,
            date_of_birth=date_of_birth,
            sex=sex,
            gender_identity=gender_identity,
            email=email.strip().lower() if email else None,
            phone=phone.strip() if phone else None,
            language_preference=language_preference,
            status=PatientStatus.ACTIVE,
            data_classification=parse_enum(DataClassification, data_classification, "data_classification"),
            registration_status=parse_enum(RegistrationStatus, registration_status, "registration_status"),
            created_by=created_by,
        )
        await self._patients.save(patient)
        await self._session.commit()
        logger.info("Patient %s created by %s", patient.id, created_by)
        return PatientDTO.from_entity(patient)

    async def get_patient(self, patient_id: uuid.UUID) -> PatientDTO:
        patient = await self._patients.get_by_id(patient_id)
        if patient is None or patient.is_deleted:
            raise EntityNotFoundError("Patient", str(patient_id))
        return PatientDTO.from_entity(patient)

    async def update_patient(
        self,
        patient_id: uuid.UUID,
        *,
        first_name: str | None = None,
        last_name: str | None = None,
        middle_name: str | None = None,
        date_of_birth: datetime | None = None,
        sex: str | None = None,
        email: str | None = None,
        phone: str | None = None,
        language_preference: str | None = None,
        registration_status: str | None = None,
    ) -> PatientDTO:
        patient = await self._patients.get_by_id(patient_id)
        if patient is None or patient.is_deleted:
            raise EntityNotFoundError("Patient", str(patient_id))

        if first_name is not None:
            patient.first_name = _require_non_empty(first_name, "First name")
        if last_name is not None:
            patient.last_name = _require_non_empty(last_name, "Last name")
        if middle_name is not None:
            patient.middle_name = middle_name.strip() or None
        if date_of_birth is not None:
            patient.date_of_birth = date_of_birth
        if sex is not None:
            patient.sex = sex
        if email is not None:
            patient.email = email.strip().lower() or None
        if phone is not None:
            patient.phone = phone.strip() or None
        if language_preference is not None:
            patient.language_preference = language_preference
        if registration_status is not None:
            patient.registration_status = parse_enum(RegistrationStatus, registration_status, "registration_status")

        await self._patients.update(patient)
        await self._session.commit()
        return PatientDTO.from_entity(patient)

    async def soft_delete_patient(self, patient_id: uuid.UUID) -> PatientDTO:
        patient = await self._patients.get_by_id(patient_id)
        if patient is None or patient.is_deleted:
            raise EntityNotFoundError("Patient", str(patient_id))
        patient.deleted_at = datetime.now(timezone.utc)
        patient.status = PatientStatus.INACTIVE
        await self._patients.update(patient)
        await self._session.commit()
        return PatientDTO.from_entity(patient)

    async def list_all_patients(
        self, *, limit: int = 50, offset: int = 0
    ) -> list[PatientDTO]:
        patients = await self._patients.list_all(limit=limit, offset=offset)
        return [PatientDTO.from_entity(p) for p in patients]

    async def list_my_panel(
        self, provider_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[PatientDTO]:
        patients = await self._patients.list_by_care_team_provider(
            provider_id, limit=limit, offset=offset
        )
        return [PatientDTO.from_entity(p) for p in patients]

    async def search_patients(
        self, query: str, *, limit: int = 50, offset: int = 0
    ) -> list[PatientDTO]:
        patients = await self._patients.search(query, limit=limit, offset=offset)
        return [PatientDTO.from_entity(p) for p in patients]

    async def check_patient_access(
        self,
        provider_id: uuid.UUID,
        patient_id: uuid.UUID,
    ) -> bool:
        policy = await self._access_policies.get_org_default()
        if policy is None or policy.access_model == AccessModel.ORG_WIDE:
            return True

        on_team = await self._care_team_members.is_provider_on_patient_care_team(
            provider_id, patient_id
        )
        if on_team:
            return True

        grant = await self._break_glass.get_active_grant(provider_id, patient_id)
        return grant is not None

    async def add_identifier(
        self,
        patient_id: uuid.UUID,
        identifier_type_id: uuid.UUID,
        value: str,
    ) -> PatientIdentifierDTO:
        patient = await self._patients.get_by_id(patient_id)
        if patient is None or patient.is_deleted:
            raise EntityNotFoundError("Patient", str(patient_id))

        value = _require_non_empty(value, "Identifier value")

        identifier = PatientIdentifier(
            patient_id=patient_id,
            identifier_type_id=identifier_type_id,
            value=value,
        )
        await self._identifiers.save(identifier)
        await self._session.commit()
        return PatientIdentifierDTO.from_entity(identifier)

    async def update_identifier(
        self,
        patient_id: uuid.UUID,
        identifier_id: uuid.UUID,
        value: str,
    ) -> PatientIdentifierDTO:
        patient = await self._patients.get_by_id(patient_id)
        if patient is None or patient.is_deleted:
            raise EntityNotFoundError("Patient", str(patient_id))

        value = _require_non_empty(value, "Identifier value")

        existing = await self._identifiers.list_by_patient(patient_id)
        target = next((i for i in existing if i.id == identifier_id), None)
        if target is None:
            raise EntityNotFoundError("Identifier", str(identifier_id))

        target.value = value
        await self._identifiers.update(target)
        await self._session.commit()
        return PatientIdentifierDTO.from_entity(target)

    async def delete_identifier(
        self,
        patient_id: uuid.UUID,
        identifier_id: uuid.UUID,
    ) -> None:
        patient = await self._patients.get_by_id(patient_id)
        if patient is None or patient.is_deleted:
            raise EntityNotFoundError("Patient", str(patient_id))

        existing = await self._identifiers.list_by_patient(patient_id)
        target = next((i for i in existing if i.id == identifier_id), None)
        if target is None:
            raise EntityNotFoundError("Identifier", str(identifier_id))

        await self._identifiers.delete(identifier_id)
        await self._session.commit()

    async def list_identifiers(self, patient_id: uuid.UUID) -> list[PatientIdentifierDTO]:
        ids = await self._identifiers.list_by_patient(patient_id)
        return [PatientIdentifierDTO.from_entity(i) for i in ids]

    async def list_vignette_patients(
        self, *, limit: int = 50, offset: int = 0
    ) -> list[PatientDTO]:
        patients = await self._patients.list_vignette_patients(limit=limit, offset=offset)
        return [PatientDTO.from_entity(p) for p in patients]

    async def list_vignette_patients_by_provider(
        self, provider_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[PatientDTO]:
        patients = await self._patients.list_vignette_patients_by_provider(
            provider_id, limit=limit, offset=offset
        )
        return [PatientDTO.from_entity(p) for p in patients]


class CarePlanService:
    """Manages care plans, episodes, and tasks."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._care_plans = SqlAlchemyCarePlanRepository(session)
        self._episodes = SqlAlchemyEpisodeRepository(session)
        self._tasks = SqlAlchemyTaskRepository(session)
        self._care_teams = SqlAlchemyCareTeamRepository(session)
        self._care_team_members = SqlAlchemyCareTeamMemberRepository(session)
        self._patients = SqlAlchemyPatientRepository(session)

    async def create_care_plan(
        self,
        *,
        patient_id: uuid.UUID,
        created_by: uuid.UUID,
        title: str,
        description: dict | None = None,
        primary_condition: str | None = None,
        severity: str | None = None,
        vignette: bool = False,
        care_team_lead_provider_id: uuid.UUID | None = None,
    ) -> CarePlanDTO:
        patient = await self._patients.get_by_id(patient_id)
        if patient is None or patient.is_deleted:
            raise EntityNotFoundError("Patient", str(patient_id))

        title = _require_non_empty(title, "Care plan title")

        care_plan = CarePlan(
            patient_id=patient_id,
            title=title,
            description=description,
            primary_condition=primary_condition.strip() if primary_condition else None,
            severity=severity,
            vignette=vignette,
            status=CarePlanStatus.ACTIVE,
            period_start=datetime.now(timezone.utc),
            created_by=created_by,
        )
        await self._care_plans.save(care_plan)

        lead_provider = care_team_lead_provider_id or created_by

        care_team = CareTeam(
            care_plan_id=care_plan.id,
            name=f"Care Team — {title}",
            status=CareTeamStatus.ACTIVE,
            managing_provider_id=lead_provider,
            period_start=datetime.now(timezone.utc),
            created_by=created_by,
        )
        await self._care_teams.save(care_team)

        member = CareTeamMember(
            care_team_id=care_team.id,
            provider_id=lead_provider,
            role_in_team="lead",
            is_lead=True,
            period_start=datetime.now(timezone.utc),
            added_by=created_by,
            added_at=datetime.now(timezone.utc),
        )
        await self._care_team_members.save(member)
        await self._session.commit()

        logger.info("Care plan %s created for patient %s", care_plan.id, patient_id)
        return CarePlanDTO.from_entity(care_plan)

    async def get_care_plan(self, care_plan_id: uuid.UUID) -> CarePlanDTO:
        cp = await self._care_plans.get_by_id(care_plan_id)
        if cp is None or cp.is_deleted:
            raise EntityNotFoundError("CarePlan", str(care_plan_id))
        return CarePlanDTO.from_entity(cp)

    async def list_care_plans(self, patient_id: uuid.UUID) -> list[CarePlanDTO]:
        cps = await self._care_plans.list_by_patient(patient_id)
        return [CarePlanDTO.from_entity(cp) for cp in cps]

    async def update_care_plan(
        self,
        care_plan_id: uuid.UUID,
        *,
        title: str | None = None,
        description: dict | None = None,
        primary_condition: str | None = None,
        severity: str | None = None,
        vignette: bool | None = None,
        medical_history: dict | None = None,
        presenting_complaint: dict | None = None,
        risk_factors: dict | None = None,
        treatment_goals: list | None = None,
        medications: list | None = None,
        allergies: list | None = None,
        notes: list | None = None,
    ) -> CarePlanDTO:
        cp = await self._care_plans.get_by_id(care_plan_id)
        if cp is None or cp.is_deleted:
            raise EntityNotFoundError("CarePlan", str(care_plan_id))

        if title is not None:
            cp.title = _require_non_empty(title, "Care plan title")
        if description is not None:
            cp.description = description
        if vignette is not None:
            cp.vignette = vignette
        if primary_condition is not None:
            cp.primary_condition = primary_condition.strip() or None
        if severity is not None:
            cp.severity = severity
        if medical_history is not None:
            cp.medical_history = medical_history
        if presenting_complaint is not None:
            cp.presenting_complaint = presenting_complaint
        if risk_factors is not None:
            cp.risk_factors = risk_factors
        if treatment_goals is not None:
            cp.treatment_goals = treatment_goals
        if medications is not None:
            cp.medications = medications
        if allergies is not None:
            cp.allergies = allergies
        if notes is not None:
            cp.notes = notes

        await self._care_plans.update(cp)
        await self._session.commit()
        return CarePlanDTO.from_entity(cp)

    async def update_care_plan_status(
        self,
        care_plan_id: uuid.UUID,
        new_status: str,
        changed_by: uuid.UUID,
    ) -> CarePlanDTO:
        cp = await self._care_plans.get_by_id(care_plan_id)
        if cp is None or cp.is_deleted:
            raise EntityNotFoundError("CarePlan", str(care_plan_id))

        target = parse_enum(CarePlanStatus, new_status, "care plan status")
        validate_care_plan_transition(cp.status, target)
        cp.status = target

        if target == CarePlanStatus.COMPLETED:
            cp.period_end = datetime.now(timezone.utc)

        await self._care_plans.update(cp)
        await self._session.commit()
        logger.info("Care plan %s → %s by %s", care_plan_id, new_status, changed_by)
        return CarePlanDTO.from_entity(cp)

    # ── Episodes ──

    async def create_episode(
        self,
        *,
        care_plan_id: uuid.UUID,
        created_by: uuid.UUID,
        title: str | None = None,
        description: str | None = None,
    ) -> EpisodeDTO:
        cp = await self._care_plans.get_by_id(care_plan_id)
        if cp is None or cp.is_deleted:
            raise EntityNotFoundError("CarePlan", str(care_plan_id))

        episode = Episode(
            care_plan_id=care_plan_id,
            title=title.strip() if title else None,
            description=description.strip() if description else None,
            status=EpisodeStatus.ACTIVE,
            period_start=datetime.now(timezone.utc),
            created_by=created_by,
        )
        await self._episodes.save(episode)
        await self._session.commit()
        logger.info("Episode %s created in care plan %s", episode.id, care_plan_id)
        return EpisodeDTO.from_entity(episode)

    async def get_episode(self, episode_id: uuid.UUID) -> EpisodeDTO:
        episode = await self._episodes.get_by_id(episode_id)
        if episode is None or episode.is_deleted:
            raise EntityNotFoundError("Episode", str(episode_id))
        return EpisodeDTO.from_entity(episode)

    async def list_episodes(self, care_plan_id: uuid.UUID) -> list[EpisodeDTO]:
        episodes = await self._episodes.list_by_care_plan(care_plan_id)
        return [EpisodeDTO.from_entity(e) for e in episodes]

    async def update_episode_status(
        self,
        episode_id: uuid.UUID,
        new_status: str,
        changed_by: uuid.UUID,
    ) -> EpisodeDTO:
        episode = await self._episodes.get_by_id(episode_id)
        if episode is None or episode.is_deleted:
            raise EntityNotFoundError("Episode", str(episode_id))

        target = parse_enum(EpisodeStatus, new_status, "episode status")
        validate_episode_transition(episode.status, target)
        episode.status = target

        if target == EpisodeStatus.FINISHED:
            episode.period_end = datetime.now(timezone.utc)

        await self._episodes.update(episode)
        await self._session.commit()
        logger.info("Episode %s → %s by %s", episode_id, new_status, changed_by)
        return EpisodeDTO.from_entity(episode)

    # ── Tasks ──

    async def create_task(
        self,
        *,
        episode_id: uuid.UUID,
        created_by: uuid.UUID,
        title: str,
        task_type: str = "general",
        description: str | None = None,
        notes: str | None = None,
        priority: str = "routine",
        assigned_to: uuid.UUID | None = None,
        scheduled_at: datetime | None = None,
        due_at: datetime | None = None,
    ) -> TaskDTO:
        episode = await self._episodes.get_by_id(episode_id)
        if episode is None or episode.is_deleted:
            raise EntityNotFoundError("Episode", str(episode_id))

        title = _require_non_empty(title, "Task title")

        task = Task(
            episode_id=episode_id,
            task_type=task_type.strip() or "general",
            title=title,
            description=description.strip() if description else None,
            notes=notes.strip() if notes else None,
            status=TaskStatus.DRAFT,
            priority=parse_enum(TaskPriority, priority, "task priority"),
            assigned_to=assigned_to,
            scheduled_at=scheduled_at,
            due_at=due_at,
            created_by=created_by,
        )
        await self._tasks.save(task)
        await self._session.commit()
        logger.info("Task %s created in episode %s", task.id, episode_id)
        return TaskDTO.from_entity(task)

    async def get_task(self, task_id: uuid.UUID) -> TaskDTO:
        task = await self._tasks.get_by_id(task_id)
        if task is None or task.is_deleted:
            raise EntityNotFoundError("Task", str(task_id))
        return TaskDTO.from_entity(task)

    async def list_tasks(self, episode_id: uuid.UUID) -> list[TaskDTO]:
        tasks = await self._tasks.list_by_episode(episode_id)
        return [TaskDTO.from_entity(t) for t in tasks]

    async def update_task_status(
        self,
        task_id: uuid.UUID,
        new_status: str,
        changed_by: uuid.UUID,
    ) -> TaskDTO:
        task = await self._tasks.get_by_id(task_id)
        if task is None or task.is_deleted:
            raise EntityNotFoundError("Task", str(task_id))

        target = parse_enum(TaskStatus, new_status, "task status")
        validate_task_transition(task.status, target)
        task.status = target

        now = datetime.now(timezone.utc)
        if target == TaskStatus.IN_PROGRESS and task.started_at is None:
            task.started_at = now
        if target == TaskStatus.COMPLETED:
            task.completed_at = now

        await self._tasks.update(task)
        await self._session.commit()
        return TaskDTO.from_entity(task)

    async def list_my_work(
        self, provider_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[TaskDTO]:
        assigned = await self._tasks.list_by_assigned_to_enriched(provider_id, limit=limit, offset=offset)
        team_tasks = await self._tasks.list_by_patient_care_teams_enriched(provider_id, limit=limit, offset=offset)

        seen: set[uuid.UUID] = set()
        combined: list[TaskDTO] = []
        for task, care_plan_id, patient_id in assigned + team_tasks:
            if task.id not in seen:
                seen.add(task.id)
                combined.append(TaskDTO.from_entity(task, care_plan_id=care_plan_id, patient_id=patient_id))
        return combined[:limit]


class CareTeamService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._care_teams = SqlAlchemyCareTeamRepository(session)
        self._care_team_members = SqlAlchemyCareTeamMemberRepository(session)

    async def _resolve_provider_names(
        self, provider_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, str]:
        if not provider_ids:
            return {}
        from sqlalchemy import text

        stmt = text(
            "SELECT id, display_name FROM shared.providers WHERE id = ANY(:ids)"
        )
        result = await self._session.execute(stmt, {"ids": provider_ids})
        return {row.id: row.display_name for row in result}

    async def _resolve_membership_ids(
        self, provider_ids: list[uuid.UUID], org_id: uuid.UUID | None = None
    ) -> dict[uuid.UUID, uuid.UUID]:
        """Return {provider_id: membership_id} from org_member_roles."""
        if not provider_ids:
            return {}
        from sqlalchemy import text

        if org_id:
            stmt = text(
                "SELECT provider_id, id FROM shared.org_member_roles "
                "WHERE provider_id = ANY(:ids) AND org_id = :org_id"
            )
            result = await self._session.execute(stmt, {"ids": provider_ids, "org_id": org_id})
        else:
            stmt = text(
                "SELECT provider_id, id FROM shared.org_member_roles WHERE provider_id = ANY(:ids)"
            )
            result = await self._session.execute(stmt, {"ids": provider_ids})
        return {row.provider_id: row.id for row in result}

    async def _enrich_care_team(
        self, ct: CareTeam, members: list, org_id: uuid.UUID | None = None
    ) -> CareTeamDTO:
        provider_ids = [m.provider_id for m in members]
        provider_names = await self._resolve_provider_names(provider_ids)
        membership_ids = await self._resolve_membership_ids(provider_ids, org_id)
        return CareTeamDTO.from_entity(
            ct, members,
            provider_names=provider_names,
            membership_ids=membership_ids,
        )

    async def get_care_team(
        self, care_plan_id: uuid.UUID, *, org_id: uuid.UUID | None = None
    ) -> CareTeamDTO | None:
        ct = await self._care_teams.get_by_care_plan(care_plan_id)
        if ct is None:
            return None
        members = await self._care_team_members.list_by_care_team(ct.id)
        return await self._enrich_care_team(ct, members, org_id)

    async def get_care_team_by_id(
        self, care_team_id: uuid.UUID, *, org_id: uuid.UUID | None = None
    ) -> CareTeamDTO | None:
        ct = await self._care_teams.get_by_id(care_team_id)
        if ct is None:
            return None
        members = await self._care_team_members.list_by_care_team(ct.id)
        return await self._enrich_care_team(ct, members, org_id)

    async def list_all_care_teams(
        self, *, limit: int = 50, offset: int = 0, org_id: uuid.UUID | None = None
    ) -> list[CareTeamDTO]:
        if org_id:
            teams = await self._care_teams.list_by_org(org_id, limit=limit, offset=offset)
        else:
            teams = await self._care_teams.list_all(limit=limit, offset=offset)
        all_provider_ids: list[uuid.UUID] = []
        team_members: dict[uuid.UUID, list] = {}
        for ct in teams:
            members = await self._care_team_members.list_by_care_team(ct.id)
            team_members[ct.id] = members
            all_provider_ids.extend(m.provider_id for m in members)
        provider_names = await self._resolve_provider_names(all_provider_ids)
        membership_ids = await self._resolve_membership_ids(all_provider_ids, org_id)
        result: list[CareTeamDTO] = []
        for ct in teams:
            result.append(
                CareTeamDTO.from_entity(
                    ct, team_members[ct.id],
                    provider_names=provider_names,
                    membership_ids=membership_ids,
                )
            )
        return result

    async def add_member(
        self,
        care_plan_id: uuid.UUID,
        provider_id: uuid.UUID,
        added_by: uuid.UUID,
        role_in_team: str | None = None,
        is_lead: bool = False,
        responsibility: str | None = None,
    ) -> CareTeamMemberDTO:
        ct = await self._care_teams.get_by_care_plan(care_plan_id)
        if ct is None:
            raise EntityNotFoundError("CareTeam for care plan", str(care_plan_id))

        existing = await self._care_team_members.get_by_team_and_provider(ct.id, provider_id)
        if existing and existing.period_end is None:
            raise ValidationError("Provider is already an active member of this care team")

        member = CareTeamMember(
            care_team_id=ct.id,
            provider_id=provider_id,
            role_in_team=role_in_team.strip() if role_in_team else None,
            is_lead=is_lead,
            responsibility=responsibility.strip() if responsibility else None,
            period_start=datetime.now(timezone.utc),
            added_by=added_by,
            added_at=datetime.now(timezone.utc),
        )
        await self._care_team_members.save(member)
        await self._session.commit()
        logger.info("Provider %s added to care team %s", provider_id, ct.id)
        return CareTeamMemberDTO.from_entity(member)

    async def list_my_care_teams(
        self, provider_id: uuid.UUID
    ) -> list[MyCareTeamDTO]:
        from sqlalchemy import text

        stmt = text("""
            SELECT
                ct.id AS care_team_id,
                ct.name AS care_team_name,
                ct.status AS care_team_status,
                ct.managing_provider_id,
                ct.care_plan_id,
                cp.title AS care_plan_title,
                cp.patient_id,
                p.first_name || ' ' || p.last_name AS patient_name,
                ctm.role_in_team
            FROM care_teams ct
            JOIN care_team_members ctm ON ctm.care_team_id = ct.id
            JOIN care_plans cp ON cp.id = ct.care_plan_id
            JOIN patients p ON p.id = cp.patient_id
            WHERE ctm.provider_id = :provider_id
              AND ctm.period_end IS NULL
            ORDER BY ct.created_at DESC
        """)
        result = await self._session.execute(stmt, {"provider_id": provider_id})
        rows = result.fetchall()

        managing_ids = list({row.managing_provider_id for row in rows})
        managing_names = await self._resolve_provider_names(managing_ids)

        return [
            MyCareTeamDTO(
                care_team_id=row.care_team_id,
                care_team_name=row.care_team_name,
                care_team_status=row.care_team_status,
                care_plan_id=row.care_plan_id,
                care_plan_title=row.care_plan_title,
                patient_id=row.patient_id,
                patient_name=row.patient_name,
                role_in_team=row.role_in_team,
                managing_provider_id=row.managing_provider_id,
                managing_provider_name=managing_names.get(row.managing_provider_id),
            )
            for row in rows
        ]

    async def remove_member(
        self,
        care_plan_id: uuid.UUID,
        provider_id: uuid.UUID,
    ) -> None:
        ct = await self._care_teams.get_by_care_plan(care_plan_id)
        if ct is None:
            raise EntityNotFoundError("CareTeam for care plan", str(care_plan_id))

        member = await self._care_team_members.get_by_team_and_provider(ct.id, provider_id)
        if member is None:
            raise EntityNotFoundError("CareTeamMember (provider)", str(provider_id))

        member.period_end = datetime.now(timezone.utc)
        await self._care_team_members.update(member)
        await self._session.commit()


class AccessService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._policies = SqlAlchemyCarePlanAccessPolicyRepository(session)
        self._grants = SqlAlchemyBreakGlassGrantRepository(session)
        self._access_logs = SqlAlchemyBreakGlassAccessLogRepository(session)

    async def get_policy(self) -> AccessPolicyDTO:
        policy = await self._policies.get_org_default()
        if policy is None:
            policy = CarePlanAccessPolicy()
            await self._policies.save(policy)
            await self._session.commit()
        return AccessPolicyDTO.from_entity(policy)

    async def update_policy(
        self,
        *,
        access_model: str | None = None,
        break_glass_enabled: bool | None = None,
        require_reason: bool | None = None,
        break_glass_duration_hours: int | None = None,
        notify_patient: bool | None = None,
        allow_revoke: bool | None = None,
    ) -> AccessPolicyDTO:
        policy = await self._policies.get_org_default()
        is_new = policy is None
        if is_new:
            policy = CarePlanAccessPolicy()

        if access_model is not None:
            policy.access_model = parse_enum(AccessModel, access_model, "access model")
        if break_glass_enabled is not None:
            policy.break_glass_enabled = break_glass_enabled
        if require_reason is not None:
            policy.require_reason = require_reason
        if break_glass_duration_hours is not None:
            if break_glass_duration_hours < 1:
                raise ValidationError("Break-glass duration must be at least 1 hour")
            policy.break_glass_duration_hours = break_glass_duration_hours
        if notify_patient is not None:
            policy.notify_patient = notify_patient
        if allow_revoke is not None:
            policy.allow_revoke = allow_revoke

        if is_new:
            await self._policies.save(policy)
        else:
            await self._policies.update(policy)
        await self._session.commit()
        return AccessPolicyDTO.from_entity(policy)

    async def request_break_glass(
        self,
        *,
        patient_id: uuid.UUID,
        provider_id: uuid.UUID,
        reason: str,
    ) -> BreakGlassGrantDTO:
        policy = await self._policies.get_org_default()
        if policy is None or not policy.break_glass_enabled:
            raise ForbiddenError("Break-glass access is not enabled for this organization")

        if policy.require_reason:
            reason = _require_non_empty(reason, "Break-glass reason")
        else:
            reason = reason.strip()

        existing = await self._grants.get_active_grant(provider_id, patient_id)
        if existing is not None:
            return BreakGlassGrantDTO.from_entity(existing)

        now = datetime.now(timezone.utc)
        grant = BreakGlassGrant(
            patient_id=patient_id,
            granted_to_id=provider_id,
            reason=reason,
            granted_at=now,
            expires_at=now + timedelta(hours=policy.break_glass_duration_hours),
        )
        await self._grants.save(grant)
        await self._session.commit()

        logger.warning("Break-glass granted: provider=%s patient=%s reason=%s", provider_id, patient_id, reason)
        return BreakGlassGrantDTO.from_entity(grant)

    async def revoke_break_glass(
        self,
        grant_id: uuid.UUID,
        revoked_by: uuid.UUID,
    ) -> BreakGlassGrantDTO:
        grant = await self._grants.get_by_id(grant_id)
        if grant is None:
            raise EntityNotFoundError("BreakGlassGrant", str(grant_id))
        grant.revoked_at = datetime.now(timezone.utc)
        grant.revoked_by = revoked_by
        await self._grants.update(grant)
        await self._session.commit()
        return BreakGlassGrantDTO.from_entity(grant)

    async def list_break_glass_grants(
        self, *, limit: int = 50, offset: int = 0
    ) -> list[BreakGlassGrantDTO]:
        grants = await self._grants.list_all(limit=limit, offset=offset)
        return [BreakGlassGrantDTO.from_entity(g) for g in grants]

    async def list_access_log(
        self, grant_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[BreakGlassAccessLogDTO]:
        logs = await self._access_logs.list_by_grant(grant_id, limit=limit, offset=offset)
        return [BreakGlassAccessLogDTO.from_entity(log_entry) for log_entry in logs]


class DocumentService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._documents = SqlAlchemyDocumentRepository(session)
        self._patients = SqlAlchemyPatientRepository(session)

    async def upload_document(
        self,
        *,
        patient_id: uuid.UUID,
        uploaded_by: uuid.UUID,
        filename: str,
        file_type: str,
        storage_path: str,
        document_hash: str | None = None,
        document_type: str = "clinical_record",
        care_plan_id: uuid.UUID | None = None,
    ) -> DocumentDTO:
        patient = await self._patients.get_by_id(patient_id)
        if patient is None or patient.is_deleted:
            raise EntityNotFoundError("Patient", str(patient_id))

        filename = _require_non_empty(filename, "Filename")
        file_type = _require_non_empty(file_type, "File type")
        storage_path = _require_non_empty(storage_path, "Storage path")

        doc = Document(
            patient_id=patient_id,
            care_plan_id=care_plan_id,
            filename=filename,
            file_type=file_type,
            storage_path=storage_path,
            document_hash=document_hash,
            document_type=parse_enum(DocumentType, document_type, "document type"),
            status=DocumentStatus.UPLOADED,
            uploaded_by=uploaded_by,
            uploaded_at=datetime.now(timezone.utc),
        )
        await self._documents.save(doc)
        await self._session.commit()
        logger.info("Document %s uploaded for patient %s", doc.id, patient_id)
        return DocumentDTO.from_entity(doc)

    async def list_documents(
        self, patient_id: uuid.UUID, *, include_archived: bool = False
    ) -> list[DocumentDTO]:
        docs = await self._documents.list_by_patient(patient_id, include_archived=include_archived)
        return [DocumentDTO.from_entity(d) for d in docs]

    async def archive_document(
        self, document_id: uuid.UUID, archived_by: uuid.UUID
    ) -> DocumentDTO:
        doc = await self._documents.get_by_id(document_id)
        if doc is None:
            raise EntityNotFoundError("Document", str(document_id))
        doc.status = DocumentStatus.ARCHIVED
        doc.archived_at = datetime.now(timezone.utc)
        doc.archived_by = archived_by
        await self._documents.update(doc)
        await self._session.commit()
        return DocumentDTO.from_entity(doc)
