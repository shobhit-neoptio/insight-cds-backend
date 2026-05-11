"""care_plan vignette support — description TEXT→JSONB + vignette bool

Revision ID: c3d4e5f6a7b8
Revises: b7c8d9e0f1a2
Create Date: 2026-04-14
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, None] = "b7c8d9e0f1a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _get_tenant_schemas() -> list[str]:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name LIKE 'tenant_%' ORDER BY schema_name"
        )
    ).fetchall()
    return [r[0] for r in rows]


def _upgrade_tenant(schema: str) -> None:
    qs = f'"{schema}"'
    op.execute(
        f"""
        ALTER TABLE {qs}.care_plans
        ALTER COLUMN description TYPE JSONB
        USING CASE
            WHEN description IS NOT NULL
            THEN jsonb_build_object('text', description)
            ELSE NULL
        END
        """
    )
    op.add_column(
        "care_plans",
        sa.Column("vignette", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        schema=schema,
    )


def _downgrade_tenant(schema: str) -> None:
    qs = f'"{schema}"'
    op.drop_column("care_plans", "vignette", schema=schema)
    op.execute(
        f"""
        ALTER TABLE {qs}.care_plans
        ALTER COLUMN description TYPE TEXT
        USING description->>'text'
        """
    )


def upgrade() -> None:
    for schema in _get_tenant_schemas():
        _upgrade_tenant(schema)


def downgrade() -> None:
    for schema in _get_tenant_schemas():
        _downgrade_tenant(schema)
