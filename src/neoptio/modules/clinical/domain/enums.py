"""Clinical domain enums — FHIR-aligned status codes and clinical constants."""

from __future__ import annotations

from enum import Enum


class PatientStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class RegistrationStatus(str, Enum):
    UNREGISTERED = "unregistered"
    INVITED = "invited"
    REGISTERED = "registered"


class DataClassification(str, Enum):
    PRODUCTION = "production"
    SYNTHETIC = "synthetic"
    DEMO = "demo"


class AdministrativeSex(str, Enum):
    MALE = "male"
    FEMALE = "female"
    OTHER = "other"
    UNKNOWN = "unknown"


class EpisodeStatus(str, Enum):
    PLANNED = "planned"
    ACTIVE = "active"
    ONHOLD = "onhold"
    FINISHED = "finished"
    CANCELLED = "cancelled"
    ENTERED_IN_ERROR = "entered-in-error"


class CarePlanStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    ON_HOLD = "on_hold"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class TaskStatus(str, Enum):
    DRAFT = "draft"
    REQUESTED = "requested"
    ACCEPTED = "accepted"
    IN_PROGRESS = "in-progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    ON_HOLD = "on-hold"


class TaskPriority(str, Enum):
    ROUTINE = "routine"
    URGENT = "urgent"
    STAT = "stat"


class CareTeamStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    DISSOLVED = "dissolved"


class DocumentStatus(str, Enum):
    PENDING = "pending"
    UPLOADED = "uploaded"
    ARCHIVED = "archived"


class DocumentType(str, Enum):
    CLINICAL_RECORD = "clinical_record"
    VIGNETTE_PERSONA = "vignette_persona"
    LAB_REPORT = "lab_report"


class AccessModel(str, Enum):
    ORG_WIDE = "org_wide"
    PANEL_ONLY = "panel_only"
