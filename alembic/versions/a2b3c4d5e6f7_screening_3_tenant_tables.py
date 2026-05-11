"""screening module — 3 tenant tables (sessions, responses, results)

Revision ID: a2b3c4d5e6f7
Revises: f1b2c3d4e5a6
Create Date: 2026-04-13 18:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision: str = "a2b3c4d5e6f7"
down_revision: Union[str, None] = "f1b2c3d4e5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tenant_schemas(connection) -> list[str]:
    rows = connection.execute(
        text("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'tenant_%'")
    ).fetchall()
    return [r[0] for r in rows]


def upgrade() -> None:
    conn = op.get_bind()
    schemas = _tenant_schemas(conn)
    if not schemas:
        # Fresh DB: tenant schemas don't exist yet. The screening tables are
        # ``TenantBase`` models and will be created by
        # ``create_tenant_schema()`` -> ``TenantBase.metadata.create_all`` when
        # the first tenant is provisioned. Nothing to do here.
        return

    for schema in schemas:
        # screening_sessions
        op.create_table(
            "screening_sessions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column("task_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{schema}.tasks.id"), nullable=False),
            sa.Column("model_version_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("assessment_code", sa.Text, nullable=False),
            sa.Column("token", sa.Text, nullable=False),
            sa.Column("assigned_by", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("parent_session_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="assigned"),
            sa.Column("current_node_id", sa.Text, nullable=True),
            sa.Column("answered_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("total_count", sa.Integer, nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.CheckConstraint(
                "status IN ('assigned', 'in_progress', 'completed', 'interrupted', 'abandoned')",
                name="ck_screening_sessions_status",
            ),
            schema=schema,
        )
        op.create_index("ix_screening_sessions_token", "screening_sessions", ["token"], unique=True, schema=schema)
        op.create_index("ix_screening_sessions_task_id", "screening_sessions", ["task_id"], schema=schema)

        # self-referencing FK for parent_session_id
        op.create_foreign_key(
            "fk_screening_sessions_parent",
            "screening_sessions",
            "screening_sessions",
            ["parent_session_id"],
            ["id"],
            source_schema=schema,
            referent_schema=schema,
        )

        # screening_responses
        op.create_table(
            "screening_responses",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{schema}.screening_sessions.id"), nullable=False),
            sa.Column("node_id", sa.Text, nullable=False),
            sa.Column("fact_id", sa.Text, nullable=False),
            sa.Column("fact_group", sa.Text, nullable=True),
            sa.Column("data_type", sa.String(20), nullable=False),
            sa.Column("response_value", sa.Text, nullable=True),
            sa.Column("derived_value", sa.Text, nullable=True),
            sa.Column("is_derived", sa.Boolean, nullable=False, server_default="false"),
            sa.Column("derived_source", sa.Text, nullable=True),
            sa.Column("sequence", sa.Integer, nullable=False),
            sa.Column("responded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.UniqueConstraint("session_id", "node_id", name="uq_screening_responses_session_node"),
            schema=schema,
        )
        op.create_index("ix_screening_responses_session_id", "screening_responses", ["session_id"], schema=schema)

        # screening_results
        op.create_table(
            "screening_results",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{schema}.screening_sessions.id"), nullable=False),
            sa.Column("evaluations", postgresql.JSONB, nullable=False),
            sa.Column("findings_positive", postgresql.ARRAY(sa.Text), nullable=True),
            sa.Column("assessments_recommended", postgresql.ARRAY(sa.Text), nullable=True),
            sa.Column("report", postgresql.JSONB, nullable=False),
            sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.UniqueConstraint("session_id", name="uq_screening_results_session"),
            schema=schema,
        )


def downgrade() -> None:
    conn = op.get_bind()
    schemas = _tenant_schemas(conn)
    if not schemas:
        return

    for schema in schemas:
        op.drop_table("screening_results", schema=schema)
        op.drop_table("screening_responses", schema=schema)
        op.drop_table("screening_sessions", schema=schema)
