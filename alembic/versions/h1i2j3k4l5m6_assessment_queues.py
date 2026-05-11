"""assessment queues — patient-facing queue token + queue items

A queue is a clinician-curated ordered list of assessment sessions. The
clinician shares a single ``/q/<queue_token>`` link with the patient,
and every visit resolves to the first unanswered question of the next
pending session in the queue. Auto-recommended follow-up sessions are
appended to the same queue so the URL stays stable through the full
chain.

Revision ID: h1i2j3k4l5m6
Revises: e0f1a2b3c4d5
Create Date: 2026-05-10 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision: str = "h1i2j3k4l5m6"
down_revision: Union[str, None] = "e0f1a2b3c4d5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tenant_schemas(connection) -> list[str]:
    rows = connection.execute(
        text(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name LIKE 'tenant_%'"
        )
    ).fetchall()
    return [r[0] for r in rows]


def upgrade() -> None:
    conn = op.get_bind()
    schemas = _tenant_schemas(conn)
    if not schemas:
        # Fresh DB: tenant schemas don't exist yet. The queue tables are
        # ``TenantBase`` models and will be created by
        # ``create_tenant_schema()`` -> ``TenantBase.metadata.create_all`` when
        # the first tenant is provisioned.
        return

    for schema in schemas:
        # assessment_queues
        op.create_table(
            "assessment_queues",
            sa.Column(
                "id",
                postgresql.UUID(as_uuid=True),
                primary_key=True,
                server_default=sa.text("gen_random_uuid()"),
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
                nullable=False,
            ),
            sa.Column("token", sa.Text, nullable=False),
            sa.Column(
                "status",
                sa.String(20),
                nullable=False,
                server_default="active",
            ),
            sa.Column(
                "created_by",
                postgresql.UUID(as_uuid=True),
                nullable=False,
            ),
            sa.Column(
                "expires_at",
                sa.DateTime(timezone=True),
                nullable=True,
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.CheckConstraint(
                "status IN ('active', 'completed', 'cancelled')",
                name="ck_assessment_queues_status",
            ),
            schema=schema,
        )
        op.create_index(
            "ix_assessment_queues_token",
            "assessment_queues",
            ["token"],
            unique=True,
            schema=schema,
        )
        op.create_index(
            "ix_assessment_queues_patient_id",
            "assessment_queues",
            ["patient_id"],
            schema=schema,
        )

        # assessment_queue_items
        op.create_table(
            "assessment_queue_items",
            sa.Column(
                "id",
                postgresql.UUID(as_uuid=True),
                primary_key=True,
                server_default=sa.text("gen_random_uuid()"),
            ),
            sa.Column(
                "queue_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey(f"{schema}.assessment_queues.id"),
                nullable=False,
            ),
            sa.Column(
                "session_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey(f"{schema}.screening_sessions.id"),
                nullable=False,
            ),
            sa.Column("position", sa.Integer, nullable=False),
            sa.Column("source", sa.String(20), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.UniqueConstraint(
                "session_id",
                name="uq_assessment_queue_items_session_id",
            ),
            sa.UniqueConstraint(
                "queue_id",
                "position",
                name="uq_assessment_queue_items_queue_position",
            ),
            sa.CheckConstraint(
                "source IN ('manual', 'auto_recommended')",
                name="ck_assessment_queue_items_source",
            ),
            schema=schema,
        )
        op.create_index(
            "ix_assessment_queue_items_queue_id",
            "assessment_queue_items",
            ["queue_id", "position"],
            schema=schema,
        )


def downgrade() -> None:
    conn = op.get_bind()
    schemas = _tenant_schemas(conn)
    if not schemas:
        return

    for schema in schemas:
        op.drop_table("assessment_queue_items", schema=schema)
        op.drop_table("assessment_queues", schema=schema)
