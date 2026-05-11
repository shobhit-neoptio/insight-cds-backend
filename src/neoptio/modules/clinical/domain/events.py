"""Clinical domain event factories — used for audit logging."""

from __future__ import annotations

from uuid import UUID


def patient_created(patient_id: UUID, created_by: UUID) -> dict:
    return {"event_type": "patient.created", "resource_type": "patient", "resource_id": str(patient_id), "actor_id": str(created_by)}


def patient_updated(patient_id: UUID, updated_by: UUID, changes: dict) -> dict:
    return {"event_type": "patient.updated", "resource_type": "patient", "resource_id": str(patient_id), "actor_id": str(updated_by), "changes": changes}


def patient_deleted(patient_id: UUID, deleted_by: UUID) -> dict:
    return {"event_type": "patient.deleted", "resource_type": "patient", "resource_id": str(patient_id), "actor_id": str(deleted_by)}


def care_plan_created(care_plan_id: UUID, patient_id: UUID, created_by: UUID) -> dict:
    return {"event_type": "care_plan.created", "resource_type": "care_plan", "resource_id": str(care_plan_id), "patient_id": str(patient_id), "actor_id": str(created_by)}


def care_plan_status_changed(care_plan_id: UUID, old_status: str, new_status: str, changed_by: UUID) -> dict:
    return {"event_type": "care_plan.status_changed", "resource_type": "care_plan", "resource_id": str(care_plan_id), "old_status": old_status, "new_status": new_status, "actor_id": str(changed_by)}


def episode_created(episode_id: UUID, care_plan_id: UUID, created_by: UUID) -> dict:
    return {"event_type": "episode.created", "resource_type": "episode", "resource_id": str(episode_id), "care_plan_id": str(care_plan_id), "actor_id": str(created_by)}


def episode_status_changed(episode_id: UUID, old_status: str, new_status: str, changed_by: UUID) -> dict:
    return {"event_type": "episode.status_changed", "resource_type": "episode", "resource_id": str(episode_id), "old_status": old_status, "new_status": new_status, "actor_id": str(changed_by)}


def task_created(task_id: UUID, episode_id: UUID, created_by: UUID) -> dict:
    return {"event_type": "task.created", "resource_type": "task", "resource_id": str(task_id), "episode_id": str(episode_id), "actor_id": str(created_by)}


def task_status_changed(task_id: UUID, old_status: str, new_status: str, changed_by: UUID) -> dict:
    return {"event_type": "task.status_changed", "resource_type": "task", "resource_id": str(task_id), "old_status": old_status, "new_status": new_status, "actor_id": str(changed_by)}


def care_team_created(care_team_id: UUID, care_plan_id: UUID, created_by: UUID) -> dict:
    return {"event_type": "care_team.created", "resource_type": "care_team", "resource_id": str(care_team_id), "care_plan_id": str(care_plan_id), "actor_id": str(created_by)}


def care_team_member_added(care_team_id: UUID, provider_id: UUID, added_by: UUID) -> dict:
    return {"event_type": "care_team.member_added", "resource_type": "care_team", "resource_id": str(care_team_id), "provider_id": str(provider_id), "actor_id": str(added_by)}


def care_team_member_removed(care_team_id: UUID, provider_id: UUID, removed_by: UUID) -> dict:
    return {"event_type": "care_team.member_removed", "resource_type": "care_team", "resource_id": str(care_team_id), "provider_id": str(provider_id), "actor_id": str(removed_by)}


def break_glass_granted(grant_id: UUID, patient_id: UUID, provider_id: UUID, reason: str) -> dict:
    return {"event_type": "break_glass.granted", "resource_type": "break_glass_grant", "resource_id": str(grant_id), "patient_id": str(patient_id), "provider_id": str(provider_id), "reason": reason}


def break_glass_revoked(grant_id: UUID, revoked_by: UUID) -> dict:
    return {"event_type": "break_glass.revoked", "resource_type": "break_glass_grant", "resource_id": str(grant_id), "actor_id": str(revoked_by)}


def document_uploaded(document_id: UUID, patient_id: UUID, uploaded_by: UUID) -> dict:
    return {"event_type": "document.uploaded", "resource_type": "document", "resource_id": str(document_id), "patient_id": str(patient_id), "actor_id": str(uploaded_by)}


def document_archived(document_id: UUID, archived_by: UUID) -> dict:
    return {"event_type": "document.archived", "resource_type": "document", "resource_id": str(document_id), "actor_id": str(archived_by)}
