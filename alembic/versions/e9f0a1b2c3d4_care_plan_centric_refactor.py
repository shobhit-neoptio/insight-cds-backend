"""care-plan-centric refactor — restructure clinical module

Replaces the Episode → Encounter → Task hierarchy with
CarePlan → Episode → Task.  Drops encounters and patient_notifications.
Replaces patient_access_policies / patient_access_log with
care_plan_access_policies / break_glass_access_log.  Adds care_plan_id
and patient_visible to audit_log.

Revision ID: e9f0a1b2c3d4
Revises: d8f1a2b3c4e5
Create Date: 2026-04-13 18:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "e9f0a1b2c3d4"
down_revision: Union[str, None] = "d8f1a2b3c4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _get_tenant_schemas() -> list[str]:
    """Return all tenant_* schemas in the database."""
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name LIKE 'tenant_%' ORDER BY schema_name"
        )
    ).fetchall()
    return [r[0] for r in rows]


def _upgrade_tenant(schema: str) -> None:
    """Apply the care-plan refactor to one tenant schema."""

    # ── 1. Create care_plans ──
    op.create_table(
        "care_plans",
        sa.Column("patient_id", sa.UUID(), sa.ForeignKey(f"{schema}.patients.id"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("primary_condition", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(20), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("medical_history", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("presenting_complaint", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("risk_factors", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("treatment_goals", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("medications", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("allergies", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("notes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_care_plans")),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'on_hold', 'completed', 'cancelled')",
            name="ck_care_plans_status",
        ),
        schema=schema,
    )
    op.create_index("ix_care_plans_patient_id", "care_plans", ["patient_id"], schema=schema)

    # ── 2. Migrate episodes: create care_plan per episode, re-parent ──
    op.execute(sa.text(f"""
        INSERT INTO "{schema}".care_plans (id, patient_id, title, description, status,
            period_start, period_end, created_by, deleted_at, created_at, updated_at)
        SELECT
            gen_random_uuid(), e.patient_id,
            COALESCE(e.title, 'Migrated plan'),
            e.presenting_concern,
            CASE e.status
                WHEN 'planned' THEN 'draft'
                WHEN 'active' THEN 'active'
                WHEN 'onhold' THEN 'on_hold'
                WHEN 'finished' THEN 'completed'
                WHEN 'cancelled' THEN 'cancelled'
                WHEN 'entered-in-error' THEN 'cancelled'
            END,
            e.period_start, e.period_end, e.created_by, e.deleted_at,
            e.created_at, e.updated_at
        FROM "{schema}".episodes e
    """))

    op.add_column("episodes", sa.Column("care_plan_id", sa.UUID(), nullable=True), schema=schema)

    op.execute(sa.text(f"""
        UPDATE "{schema}".episodes e
        SET care_plan_id = cp.id
        FROM "{schema}".care_plans cp
        WHERE cp.created_at = e.created_at
          AND cp.created_by = e.created_by
    """))

    op.alter_column("episodes", "care_plan_id", nullable=False, schema=schema)
    op.create_foreign_key(
        "fk_episodes_care_plan_id", "episodes", "care_plans",
        ["care_plan_id"], ["id"],
        source_schema=schema, referent_schema=schema,
    )

    op.add_column("episodes", sa.Column("description", sa.Text(), nullable=True), schema=schema)
    op.execute(sa.text(f"""
        UPDATE "{schema}".episodes SET description = presenting_concern
    """))
    op.drop_column("episodes", "presenting_concern", schema=schema)

    op.drop_index("ix_episodes_patient_id", "episodes", schema=schema)
    op.drop_constraint("fk_episodes_patient_id_patients", "episodes", schema=schema, type_="foreignkey")
    op.drop_column("episodes", "patient_id", schema=schema)
    op.create_index("ix_episodes_care_plan_id", "episodes", ["care_plan_id"], schema=schema)

    # ── 3. Migrate care_teams: episode_id → care_plan_id ──
    op.add_column("care_teams", sa.Column("care_plan_id", sa.UUID(), nullable=True), schema=schema)
    op.execute(sa.text(f"""
        UPDATE "{schema}".care_teams ct
        SET care_plan_id = e.care_plan_id
        FROM "{schema}".episodes e
        WHERE ct.episode_id = e.id
    """))
    op.alter_column("care_teams", "care_plan_id", nullable=False, schema=schema)
    op.create_foreign_key(
        "fk_care_teams_care_plan_id", "care_teams", "care_plans",
        ["care_plan_id"], ["id"],
        source_schema=schema, referent_schema=schema,
    )
    op.drop_index("ix_care_teams_episode_id", "care_teams", schema=schema)
    op.drop_constraint("fk_care_teams_episode_id_episodes", "care_teams", schema=schema, type_="foreignkey")
    op.drop_column("care_teams", "episode_id", schema=schema)
    op.create_index("ix_care_teams_care_plan_id", "care_teams", ["care_plan_id"], schema=schema)

    # ── 4. Add is_lead + responsibility to care_team_members ──
    op.add_column("care_team_members",
        sa.Column("is_lead", sa.Boolean(), nullable=False, server_default="false"),
        schema=schema,
    )
    op.add_column("care_team_members",
        sa.Column("responsibility", sa.Text(), nullable=True),
        schema=schema,
    )

    # ── 5. Migrate tasks: encounter_id → episode_id ──
    op.add_column("tasks", sa.Column("episode_id", sa.UUID(), nullable=True), schema=schema)
    op.add_column("tasks", sa.Column("notes", sa.Text(), nullable=True), schema=schema)
    op.add_column("tasks", sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True), schema=schema)
    op.add_column("tasks", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True), schema=schema)
    op.add_column("tasks", sa.Column("assessment_instance_id", sa.UUID(), nullable=True), schema=schema)

    op.execute(sa.text(f"""
        UPDATE "{schema}".tasks t
        SET episode_id = enc.episode_id,
            notes = enc.clinician_notes,
            scheduled_at = enc.scheduled_at,
            started_at = enc.started_at,
            assessment_instance_id = enc.assessment_instance_id
        FROM "{schema}".encounters enc
        WHERE t.encounter_id = enc.id
    """))

    op.alter_column("tasks", "episode_id", nullable=False, schema=schema)
    op.create_foreign_key(
        "fk_tasks_episode_id", "tasks", "episodes",
        ["episode_id"], ["id"],
        source_schema=schema, referent_schema=schema,
    )
    op.drop_index("ix_tasks_encounter_id", "tasks", schema=schema)
    op.drop_constraint("fk_tasks_encounter_id_encounters", "tasks", schema=schema, type_="foreignkey")
    op.drop_column("tasks", "encounter_id", schema=schema)
    op.create_index("ix_tasks_episode_id", "tasks", ["episode_id"], schema=schema)

    # ── 6. Drop encounters ──
    op.drop_index("ix_encounters_episode_id", "encounters", schema=schema)
    op.drop_table("encounters", schema=schema)

    # ── 7. Migrate documents: episode_id → care_plan_id ──
    op.add_column("documents", sa.Column("care_plan_id", sa.UUID(), nullable=True), schema=schema)
    op.execute(sa.text(f"""
        UPDATE "{schema}".documents d
        SET care_plan_id = e.care_plan_id
        FROM "{schema}".episodes e
        WHERE d.episode_id = e.id
    """))
    op.create_foreign_key(
        "fk_documents_care_plan_id", "documents", "care_plans",
        ["care_plan_id"], ["id"],
        source_schema=schema, referent_schema=schema,
    )
    op.drop_column("documents", "episode_id", schema=schema)

    # ── 8. Replace patient_access_policies → care_plan_access_policies ──
    op.drop_table("patient_access_policies", schema=schema)
    op.create_table(
        "care_plan_access_policies",
        sa.Column("care_plan_id", sa.UUID(), sa.ForeignKey(f"{schema}.care_plans.id"), nullable=True),
        sa.Column("access_model", sa.String(20), nullable=False, server_default="org_wide"),
        sa.Column("break_glass_enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("require_reason", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("break_glass_duration_hours", sa.Integer(), nullable=False, server_default="24"),
        sa.Column("notify_patient", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("allow_revoke", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_care_plan_access_policies")),
        sa.CheckConstraint(
            "access_model IN ('org_wide', 'panel_only')",
            name="ck_care_plan_access_policies_access_model",
        ),
        schema=schema,
    )

    # ── 9. Replace patient_access_log → break_glass_access_log ──
    op.drop_table("patient_access_log", schema=schema)
    op.create_table(
        "break_glass_access_log",
        sa.Column("grant_id", sa.UUID(), sa.ForeignKey(f"{schema}.break_glass_grants.id"), nullable=False),
        sa.Column("requester_id", sa.UUID(), nullable=False),
        sa.Column("session_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("session_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ip_address", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("resources_accessed", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("access_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_break_glass_access_log")),
        schema=schema,
    )
    op.create_index("ix_break_glass_access_log_grant_id", "break_glass_access_log", ["grant_id"], schema=schema)
    op.create_index("ix_break_glass_access_log_requester_id", "break_glass_access_log", ["requester_id"], schema=schema)

    # ── 10. Drop patient_notifications (deferred) ──
    op.drop_table("patient_notifications", schema=schema)

    # ── 11. Add care_plan_id + patient_visible to audit_log ──
    op.add_column("audit_log",
        sa.Column("care_plan_id", sa.UUID(), nullable=True),
        schema=schema,
    )
    op.add_column("audit_log",
        sa.Column("patient_visible", sa.Boolean(), nullable=False, server_default="false"),
        schema=schema,
    )


def _downgrade_tenant(schema: str) -> None:
    """Reverse the refactor — best-effort, data loss expected."""
    op.drop_column("audit_log", "patient_visible", schema=schema)
    op.drop_column("audit_log", "care_plan_id", schema=schema)

    op.drop_table("break_glass_access_log", schema=schema)
    op.drop_table("care_plan_access_policies", schema=schema)
    op.drop_table("care_plans", schema=schema)


def upgrade() -> None:
    for schema in _get_tenant_schemas():
        _upgrade_tenant(schema)


def downgrade() -> None:
    for schema in _get_tenant_schemas():
        _downgrade_tenant(schema)
