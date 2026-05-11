"""reporting module — tenant tables (reports, report_addendums)

Revision ID: d1e2f3a4b5c6
Revises: c3d4e5f6a7b8
Create Date: 2026-04-20 19:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision: str = "d1e2f3a4b5c6"
down_revision: Union[str, None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tenant_schemas(connection) -> list[str]:
    rows = connection.execute(
        text("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'tenant_%'")
    ).fetchall()
    return [r[0] for r in rows]


def _create_reporting_tables(schema: str) -> None:
    """Create reports + report_addendums in the given tenant schema."""
    op.create_table(
        "reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "root_session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{schema}.screening_sessions.id"),
            nullable=False,
        ),
        sa.Column(
            "patient_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{schema}.patients.id"),
            nullable=False,
        ),
        sa.Column(
            "episode_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{schema}.episodes.id"),
            nullable=True,
        ),
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{schema}.tasks.id"),
            nullable=False,
        ),
        sa.Column("status", sa.Text, nullable=False, server_default="issued"),
        sa.Column("supersedes_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("supersede_reason", sa.Text, nullable=True),
        sa.Column("revoke_reason", sa.Text, nullable=True),
        sa.Column("revoked_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("snapshot", postgresql.JSONB, nullable=False),
        sa.Column("snapshot_schema_version", sa.Text, nullable=False, server_default="1"),
        sa.Column("integrity_hash", sa.Text, nullable=False),
        sa.Column("model_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ontology_version", sa.Text, nullable=False),
        sa.Column("run_fingerprint", sa.Text, nullable=False),
        sa.Column("issued_by", sa.Text, nullable=False, server_default="system"),
        sa.Column("issue_trigger", sa.Text, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('issued', 'superseded', 'revoked')",
            name="ck_reports_status",
        ),
        sa.CheckConstraint(
            "issue_trigger IN ('auto', 'manual')",
            name="ck_reports_issue_trigger",
        ),
        schema=schema,
    )

    # self-referencing FK for supersedes_id
    op.create_foreign_key(
        "fk_reports_supersedes_id_reports",
        "reports",
        "reports",
        ["supersedes_id"],
        ["id"],
        source_schema=schema,
        referent_schema=schema,
    )

    op.create_index(
        "ix_reports_patient_id", "reports", ["patient_id"], schema=schema
    )
    op.create_index(
        "ix_reports_root_session_id", "reports", ["root_session_id"], schema=schema
    )
    op.create_index(
        "ix_reports_episode_id", "reports", ["episode_id"], schema=schema
    )
    op.create_index(
        "ix_reports_status", "reports", ["status"], schema=schema
    )

    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_reports_root_session_active
        ON "{schema}".reports (root_session_id)
        WHERE status = 'issued'
        """
    )

    # report_addendums — append-only notes
    op.create_table(
        "report_addendums",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "report_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{schema}.reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("author_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("author_display_name", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column(
            "signed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("integrity_hash", sa.Text, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema=schema,
    )
    op.create_index(
        "ix_report_addendums_report_id",
        "report_addendums",
        ["report_id"],
        schema=schema,
    )


def _drop_reporting_tables(schema: str) -> None:
    op.drop_table("report_addendums", schema=schema)
    op.execute(f'DROP INDEX IF EXISTS "{schema}".uq_reports_root_session_active')
    op.drop_table("reports", schema=schema)


def upgrade() -> None:
    conn = op.get_bind()
    schemas = _tenant_schemas(conn)
    if not schemas:
        # Fresh DB: tenant schemas don't exist yet. The reporting tables are
        # ``TenantBase`` models and will be created by
        # ``create_tenant_schema()`` -> ``TenantBase.metadata.create_all`` when
        # the first tenant is provisioned. Nothing to do here.
        return

    for schema in schemas:
        _create_reporting_tables(schema)


def downgrade() -> None:
    conn = op.get_bind()
    schemas = _tenant_schemas(conn)
    if not schemas:
        return

    for schema in schemas:
        _drop_reporting_tables(schema)
