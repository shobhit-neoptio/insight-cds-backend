"""clinical model v1.1.0 — drop derived_value/criteria_map, add score + algorithm.description

Per ADR-clinical-model-v1.1.0 the platform moves to a unified
``responses`` JSONB on each question_graph node (target + signals + score
authored together) and a unified ``expr`` AST for algorithm leaves.

Schema changes
--------------
1. ``shared.clinical_algorithms``
   * DROP COLUMN ``criteria_map`` IF EXISTS — criterion enrichment is now
     derived directly from the algorithm AST by the reporting composer.
   * ADD COLUMN ``description`` TEXT NULL — optional clinician-facing
     description authored alongside the algorithm row.

2. ``<tenant_*>.screening_responses``
   * DROP COLUMN ``derived_value`` — replaced by integer score.
   * ADD COLUMN ``score`` INTEGER NOT NULL DEFAULT 0 — quantitative answer
     score read from ``question_graph[].responses[answer].score`` at
     submit-time.

Safety guard
------------
This is a destructive migration; it refuses to run if any tenant has an
``in_progress`` screening session. Operators must explicitly complete or
abandon those sessions before applying.

Revision ID: c8d9e0f1a2b3
Revises: g5h6i7j8k9l0
Create Date: 2026-05-08 17:30:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


revision: str = "c8d9e0f1a2b3"
down_revision: Union[str, None] = "g5h6i7j8k9l0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARED = "shared"


def _tenant_schemas(connection) -> list[str]:
    rows = connection.execute(
        text(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name LIKE 'tenant_%'"
        )
    ).fetchall()
    return [r[0] for r in rows]


def _abort_if_active_sessions(connection, schema: str) -> None:
    res = connection.execute(
        text(
            f'SELECT COUNT(*) FROM "{schema}".screening_sessions '
            f"WHERE status = 'in_progress'"
        )
    ).scalar_one()
    if res:
        raise RuntimeError(
            f"Refusing to migrate {schema}.screening_responses to v1.1.0: "
            f"{res} session(s) currently in_progress. Complete or abandon "
            f"them and re-run the migration."
        )


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Shared: clinical_algorithms
    op.execute(
        f"ALTER TABLE {SHARED}.clinical_algorithms "
        f"DROP COLUMN IF EXISTS criteria_map"
    )
    op.add_column(
        "clinical_algorithms",
        sa.Column("description", sa.Text(), nullable=True),
        schema=SHARED,
    )

    # 2. Tenant: screening_responses (per-tenant)
    schemas = _tenant_schemas(bind)
    for schema in schemas:
        _abort_if_active_sessions(bind, schema)
        op.execute(
            f'ALTER TABLE "{schema}".screening_responses '
            f"DROP COLUMN IF EXISTS derived_value"
        )
        op.add_column(
            "screening_responses",
            sa.Column(
                "score",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
            schema=schema,
        )


def downgrade() -> None:
    bind = op.get_bind()

    # 1. Tenant: revert screening_responses
    schemas = _tenant_schemas(bind)
    for schema in schemas:
        op.drop_column("screening_responses", "score", schema=schema)
        op.add_column(
            "screening_responses",
            sa.Column("derived_value", sa.Text(), nullable=True),
            schema=schema,
        )

    # 2. Shared: revert clinical_algorithms
    op.drop_column("clinical_algorithms", "description", schema=SHARED)
    # Note: criteria_map is intentionally not re-created. v1.0.5 authoring is gone.
