"""Clinical domain rules — status transition validation and hierarchy enforcement."""

from __future__ import annotations

from neoptio.modules.clinical.domain.enums import (
    CarePlanStatus,
    EpisodeStatus,
    TaskStatus,
)
from neoptio.shared_kernel.errors import ValidationError

CARE_PLAN_TRANSITIONS: dict[CarePlanStatus, set[CarePlanStatus]] = {
    CarePlanStatus.DRAFT: {CarePlanStatus.ACTIVE, CarePlanStatus.CANCELLED},
    CarePlanStatus.ACTIVE: {CarePlanStatus.ON_HOLD, CarePlanStatus.COMPLETED, CarePlanStatus.CANCELLED},
    CarePlanStatus.ON_HOLD: {CarePlanStatus.ACTIVE, CarePlanStatus.COMPLETED, CarePlanStatus.CANCELLED},
    CarePlanStatus.COMPLETED: set(),
    CarePlanStatus.CANCELLED: set(),
}

EPISODE_TRANSITIONS: dict[EpisodeStatus, set[EpisodeStatus]] = {
    EpisodeStatus.PLANNED: {EpisodeStatus.ACTIVE, EpisodeStatus.CANCELLED, EpisodeStatus.ENTERED_IN_ERROR},
    EpisodeStatus.ACTIVE: {EpisodeStatus.ONHOLD, EpisodeStatus.FINISHED, EpisodeStatus.CANCELLED, EpisodeStatus.ENTERED_IN_ERROR},
    EpisodeStatus.ONHOLD: {EpisodeStatus.ACTIVE, EpisodeStatus.FINISHED, EpisodeStatus.CANCELLED},
    EpisodeStatus.FINISHED: {EpisodeStatus.ENTERED_IN_ERROR},
    EpisodeStatus.CANCELLED: {EpisodeStatus.ENTERED_IN_ERROR},
    EpisodeStatus.ENTERED_IN_ERROR: set(),
}

TASK_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.DRAFT: {TaskStatus.REQUESTED, TaskStatus.CANCELLED},
    TaskStatus.REQUESTED: {TaskStatus.ACCEPTED, TaskStatus.CANCELLED, TaskStatus.ON_HOLD},
    TaskStatus.ACCEPTED: {TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED, TaskStatus.ON_HOLD},
    TaskStatus.IN_PROGRESS: {TaskStatus.COMPLETED, TaskStatus.CANCELLED, TaskStatus.ON_HOLD},
    TaskStatus.ON_HOLD: {TaskStatus.REQUESTED, TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED},
    TaskStatus.COMPLETED: set(),
    TaskStatus.CANCELLED: set(),
}


def validate_care_plan_transition(current: CarePlanStatus, target: CarePlanStatus) -> None:
    allowed = CARE_PLAN_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise ValidationError(
            f"Care plan cannot transition from '{current.value}' to '{target.value}'"
        )


def validate_episode_transition(current: EpisodeStatus, target: EpisodeStatus) -> None:
    allowed = EPISODE_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise ValidationError(
            f"Episode cannot transition from '{current.value}' to '{target.value}'"
        )


def validate_task_transition(current: TaskStatus, target: TaskStatus) -> None:
    allowed = TASK_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise ValidationError(
            f"Task cannot transition from '{current.value}' to '{target.value}'"
        )
