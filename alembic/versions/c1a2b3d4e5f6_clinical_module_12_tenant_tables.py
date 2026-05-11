"""clinical module — 13 tenant tables + identifier_types changes

Revision ID: c1a2b3d4e5f6
Revises: b7d4e9f3a1c5
Create Date: 2026-04-12 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "c1a2b3d4e5f6"
down_revision: Union[str, None] = "fc3260a07dc7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARED = "shared"


def _create_tenant_tables(schema: str) -> None:
    """Create all 13 tenant tables (12 clinical + audit_log) in the given tenant schema."""

    # 0. audit_log (identity — tenant-scoped audit trail)
    op.create_table(
        "audit_log",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("account_id", sa.UUID(), sa.ForeignKey("shared.accounts.id"), nullable=True),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ip_address", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_log")),
        schema=schema,
    )
    op.create_index(
        "ix_tenant_audit_type_created",
        "audit_log",
        ["event_type", "created_at"],
        schema=schema,
    )
    op.create_index(
        "ix_tenant_audit_account_created",
        "audit_log",
        ["account_id", "created_at"],
        schema=schema,
    )

    # 1. patients
    op.create_table(
        "patients",
        sa.Column("account_id", sa.UUID(), sa.ForeignKey("shared.accounts.id"), nullable=True),
        sa.Column("first_name", sa.Text(), nullable=False),
        sa.Column("last_name", sa.Text(), nullable=False),
        sa.Column("middle_name", sa.Text(), nullable=True),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("sex", sa.String(20), nullable=True),
        sa.Column("gender_identity", sa.Text(), nullable=True),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("language_preference", sa.Text(), nullable=False, server_default="en"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("is_deceased", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("deceased_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("registration_status", sa.String(20), nullable=False, server_default="unregistered"),
        sa.Column("data_classification", sa.String(20), nullable=False, server_default="production"),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patients")),
        sa.CheckConstraint("status IN ('active', 'inactive')", name="ck_patients_status"),
        sa.CheckConstraint(
            "registration_status IN ('unregistered', 'invited', 'registered')",
            name="ck_patients_registration_status",
        ),
        sa.CheckConstraint(
            "data_classification IN ('production', 'synthetic', 'demo')",
            name="ck_patients_data_classification",
        ),
        schema=schema,
    )

    # 2. patient_identifiers
    op.create_table(
        "patient_identifiers",
        sa.Column("patient_id", sa.UUID(), sa.ForeignKey(f"{schema}.patients.id"), nullable=False),
        sa.Column("identifier_type_id", sa.UUID(), sa.ForeignKey("shared.identifier_types.id"), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patient_identifiers")),
        sa.UniqueConstraint("patient_id", "identifier_type_id", name=op.f("uq_patient_identifiers_patient_id")),
        schema=schema,
    )

    # 3. episodes
    op.create_table(
        "episodes",
        sa.Column("patient_id", sa.UUID(), sa.ForeignKey(f"{schema}.patients.id"), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("presenting_concern", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_episodes")),
        sa.CheckConstraint(
            "status IN ('planned', 'active', 'onhold', 'finished', 'cancelled', 'entered-in-error')",
            name="ck_episodes_status",
        ),
        schema=schema,
    )
    op.create_index("ix_episodes_patient_id", "episodes", ["patient_id"], schema=schema)

    # 4. encounters
    op.create_table(
        "encounters",
        sa.Column("episode_id", sa.UUID(), sa.ForeignKey(f"{schema}.episodes.id"), nullable=False),
        sa.Column("encounter_type", sa.String(30), nullable=False, server_default="assessment"),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned"),
        sa.Column("clinician_notes", sa.Text(), nullable=True),
        sa.Column("assessment_instance_id", sa.UUID(), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_encounters")),
        sa.CheckConstraint(
            "status IN ('planned', 'in-progress', 'on-leave', 'finished', 'cancelled', 'entered-in-error')",
            name="ck_encounters_status",
        ),
        sa.CheckConstraint(
            "encounter_type IN ('assessment', 'follow_up', 'review', 'virtual')",
            name="ck_encounters_type",
        ),
        schema=schema,
    )
    op.create_index("ix_encounters_episode_id", "encounters", ["episode_id"], schema=schema)

    # 5. tasks
    op.create_table(
        "tasks",
        sa.Column("encounter_id", sa.UUID(), sa.ForeignKey(f"{schema}.encounters.id"), nullable=False),
        sa.Column("task_type", sa.String(50), nullable=False, server_default="general"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("priority", sa.String(20), nullable=False, server_default="routine"),
        sa.Column("assigned_to", sa.UUID(), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tasks")),
        sa.CheckConstraint(
            "status IN ('draft', 'requested', 'accepted', 'in-progress', 'completed', 'cancelled', 'on-hold')",
            name="ck_tasks_status",
        ),
        sa.CheckConstraint(
            "priority IN ('routine', 'urgent', 'stat')",
            name="ck_tasks_priority",
        ),
        schema=schema,
    )
    op.create_index("ix_tasks_encounter_id", "tasks", ["encounter_id"], schema=schema)
    op.create_index("ix_tasks_assigned_to", "tasks", ["assigned_to"], schema=schema)

    # 6. care_teams
    op.create_table(
        "care_teams",
        sa.Column("episode_id", sa.UUID(), sa.ForeignKey(f"{schema}.episodes.id"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("managing_provider_id", sa.UUID(), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_care_teams")),
        sa.CheckConstraint(
            "status IN ('active', 'inactive', 'dissolved')",
            name="ck_care_teams_status",
        ),
        schema=schema,
    )
    op.create_index("ix_care_teams_episode_id", "care_teams", ["episode_id"], schema=schema)

    # 7. care_team_members
    op.create_table(
        "care_team_members",
        sa.Column("care_team_id", sa.UUID(), sa.ForeignKey(f"{schema}.care_teams.id"), nullable=False),
        sa.Column("provider_id", sa.UUID(), nullable=False),
        sa.Column("role_in_team", sa.String(50), nullable=True),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("added_by", sa.UUID(), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_care_team_members")),
        sa.UniqueConstraint("care_team_id", "provider_id", name=op.f("uq_care_team_members_care_team_id")),
        schema=schema,
    )

    # 8. documents
    op.create_table(
        "documents",
        sa.Column("patient_id", sa.UUID(), sa.ForeignKey(f"{schema}.patients.id"), nullable=False),
        sa.Column("episode_id", sa.UUID(), sa.ForeignKey(f"{schema}.episodes.id"), nullable=True),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("file_type", sa.String(30), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("document_hash", sa.Text(), nullable=True),
        sa.Column("document_type", sa.String(30), nullable=False, server_default="clinical_record"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("document_source", sa.String(20), nullable=False, server_default="upload"),
        sa.Column("uploaded_by", sa.UUID(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
        sa.CheckConstraint(
            "status IN ('pending', 'uploaded', 'archived')",
            name="ck_documents_status",
        ),
        schema=schema,
    )
    op.create_index("ix_documents_patient_id", "documents", ["patient_id"], schema=schema)

    # 9. patient_access_policies
    op.create_table(
        "patient_access_policies",
        sa.Column("access_model", sa.String(20), nullable=False, server_default="org_wide"),
        sa.Column("break_glass_enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("require_reason", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("break_glass_duration_hours", sa.Integer(), nullable=False, server_default="24"),
        sa.Column("notify_patient_on_break_glass", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("notification_channel", sa.String(20), nullable=False, server_default="in_app"),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patient_access_policies")),
        sa.CheckConstraint(
            "access_model IN ('org_wide', 'panel_only')",
            name="ck_patient_access_policies_access_model",
        ),
        schema=schema,
    )

    # 10. break_glass_grants
    op.create_table(
        "break_glass_grants",
        sa.Column("patient_id", sa.UUID(), sa.ForeignKey(f"{schema}.patients.id"), nullable=False),
        sa.Column("granted_to_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_break_glass_grants")),
        schema=schema,
    )
    op.create_index("ix_break_glass_grants_patient_id", "break_glass_grants", ["patient_id"], schema=schema)
    op.create_index("ix_break_glass_grants_granted_to_id", "break_glass_grants", ["granted_to_id"], schema=schema)

    # 11. patient_access_log
    op.create_table(
        "patient_access_log",
        sa.Column("patient_id", sa.UUID(), sa.ForeignKey(f"{schema}.patients.id"), nullable=False),
        sa.Column("provider_id", sa.UUID(), nullable=False),
        sa.Column("access_type", sa.String(30), nullable=False),
        sa.Column("resource_type", sa.String(30), nullable=False),
        sa.Column("resource_id", sa.UUID(), nullable=True),
        sa.Column("break_glass_grant_id", sa.UUID(), sa.ForeignKey(f"{schema}.break_glass_grants.id"), nullable=True),
        sa.Column("ip_address", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("accessed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patient_access_log")),
        schema=schema,
    )
    op.create_index(
        "ix_patient_access_log_patient_accessed",
        "patient_access_log",
        ["patient_id", "accessed_at"],
        schema=schema,
    )
    op.create_index(
        "ix_patient_access_log_provider_accessed",
        "patient_access_log",
        ["provider_id", "accessed_at"],
        schema=schema,
    )

    # 12. patient_notifications
    op.create_table(
        "patient_notifications",
        sa.Column("patient_id", sa.UUID(), sa.ForeignKey(f"{schema}.patients.id"), nullable=False),
        sa.Column("notification_type", sa.String(50), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False, server_default="in_app"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column(
            "related_grant_id",
            sa.UUID(),
            sa.ForeignKey(f"{schema}.break_glass_grants.id"),
            nullable=True,
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patient_notifications")),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'read', 'failed')",
            name="ck_patient_notifications_status",
        ),
        schema=schema,
    )


def _drop_tenant_tables(schema: str) -> None:
    """Drop all 13 tenant tables in reverse order."""
    tables = [
        "patient_notifications",
        "patient_access_log",
        "break_glass_grants",
        "patient_access_policies",
        "documents",
        "care_team_members",
        "care_teams",
        "tasks",
        "encounters",
        "episodes",
        "patient_identifiers",
        "patients",
        "audit_log",
    ]
    for t in tables:
        op.drop_table(t, schema=schema)


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
