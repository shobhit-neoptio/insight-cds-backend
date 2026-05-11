"""Identity domain enums — system-defined constants."""

from __future__ import annotations

from enum import Enum


class Permission(str, Enum):
    VIEW_PATIENTS = "view_patients"
    EDIT_PATIENTS = "edit_patients"
    CREATE_PATIENTS = "create_patients"
    DELETE_PATIENTS = "delete_patients"
    MANAGE_PROVIDERS = "manage_providers"
    MANAGE_ROLES = "manage_roles"
    MANAGE_ORG = "manage_org"
    VIEW_AUDIT_LOG = "view_audit_log"
    MANAGE_TEMPLATES = "manage_templates"
    MANAGE_ASSESSMENTS = "manage_assessments"
    MANAGE_CARE_TEAMS = "manage_care_teams"
    MANAGE_ACCESS_POLICIES = "manage_access_policies"
    VIEW_BREAK_GLASS_LOG = "view_break_glass_log"
    REVOKE_BREAK_GLASS = "revoke_break_glass"
    UPLOAD_DOCUMENTS = "upload_documents"
    MANAGE_CARE_PLANS = "manage_care_plans"
    MANAGE_EPISODES = "manage_episodes"
    MANAGE_TASKS = "manage_tasks"
    MANAGE_CLINICAL_MODELS = "manage_clinical_models"
    ASSIGN_ASSESSMENTS = "assign_assessments"
    ADMINISTER_ASSESSMENTS = "administer_assessments"
    VIEW_SCREENING_RESULTS = "view_screening_results"


class AccountStatus(str, Enum):
    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"


class MembershipStatus(str, Enum):
    REQUESTED = "requested"
    INVITED = "invited"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DECLINED = "declined"
    REMOVED = "removed"


class OrgStatus(str, Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"


class InvitationStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    EXPIRED = "expired"
    REVOKED = "revoked"


class OnboardingInvitationStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    EXPIRED = "expired"
    REVOKED = "revoked"
