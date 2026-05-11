"""governance — extend report_template_versions (scope, org_id, config_json, preview_snapshot_id)

Revision ID: d2e3f4a5b6c7
Revises: d1e2f3a4b5c6
Create Date: 2026-04-20 19:15:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "d2e3f4a5b6c7"
down_revision: Union[str, None] = "d1e2f3a4b5c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARED = "shared"


def upgrade() -> None:
    op.add_column(
        "report_template_versions",
        sa.Column("scope", sa.Text(), nullable=False, server_default="system"),
        schema=SHARED,
    )
    op.add_column(
        "report_template_versions",
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema=SHARED,
    )
    op.add_column(
        "report_template_versions",
        sa.Column(
            "config_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        schema=SHARED,
    )
    op.add_column(
        "report_template_versions",
        sa.Column("preview_snapshot_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema=SHARED,
    )

    op.create_check_constraint(
        "ck_rtv_scope_valid",
        "report_template_versions",
        "scope IN ('system', 'org')",
        schema=SHARED,
    )
    op.create_check_constraint(
        "ck_rtv_org_scope",
        "report_template_versions",
        "(scope = 'system' AND org_id IS NULL) OR (scope = 'org' AND org_id IS NOT NULL)",
        schema=SHARED,
    )

    # Partial unique index: at most one approved (non-retired) version per (org_id, template_id)
    op.execute(
        """
        CREATE UNIQUE INDEX uq_rtv_one_active_per_org
        ON shared.report_template_versions (org_id, template_id)
        WHERE status = 'approved' AND retired_at IS NULL
        """
    )

    op.create_index(
        "ix_rtv_scope_org",
        "report_template_versions",
        ["scope", "org_id"],
        schema=SHARED,
    )


def downgrade() -> None:
    op.drop_index("ix_rtv_scope_org", table_name="report_template_versions", schema=SHARED)
    op.execute("DROP INDEX IF EXISTS shared.uq_rtv_one_active_per_org")
    op.drop_constraint(
        "ck_rtv_org_scope", "report_template_versions", schema=SHARED, type_="check"
    )
    op.drop_constraint(
        "ck_rtv_scope_valid", "report_template_versions", schema=SHARED, type_="check"
    )
    op.drop_column("report_template_versions", "preview_snapshot_id", schema=SHARED)
    op.drop_column("report_template_versions", "config_json", schema=SHARED)
    op.drop_column("report_template_versions", "org_id", schema=SHARED)
    op.drop_column("report_template_versions", "scope", schema=SHARED)
