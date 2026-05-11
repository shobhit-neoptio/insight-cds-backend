"""reports: add archived_at / archived_by (soft \"stash\" toggle)

Adds two nullable columns to every tenant's ``reports`` table:

    * ``archived_at TIMESTAMPTZ``  \u2014 set when a clinician stashes the
      report from the Studio "Reports" panel.
    * ``archived_by UUID``         \u2014 account_id of the clinician who
      stashed it.

These are intentionally separate from the existing
``status / revoke_reason / revoked_by / revoked_at`` set, which encode a
*clinical retraction* (audit-grade, fires a domain event, requires a
reason). "Archive" / "stash" is a soft, reversible UI tidy that simply
hides the report from the default list. A partial index on
``archived_at IS NULL`` keeps the common "list active reports" query
cheap.

Revision ID: e0f1a2b3c4d5
Revises: d9e0f1a2b3c4
Create Date: 2026-05-09 03:30:00.000000
"""
from __future__ import annotations

from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "e0f1a2b3c4d5"
down_revision: str | None = "d9e0f1a2b3c4"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def _tenant_schemas(bind) -> list[str]:
    rows = bind.execute(
        sa.text(
            "SELECT nspname FROM pg_namespace "
            "WHERE nspname LIKE 'tenant\\_%' ESCAPE '\\' "
            "ORDER BY nspname"
        )
    )
    return [r[0] for r in rows]


def upgrade() -> None:
    bind = op.get_bind()
    for schema in _tenant_schemas(bind):
        q = f'"{schema}"'
        op.execute(
            f"""
            ALTER TABLE {q}.reports
                ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ NULL,
                ADD COLUMN IF NOT EXISTS archived_by UUID NULL
            """
        )
        op.execute(
            f"""
            CREATE INDEX IF NOT EXISTS ix_reports_active
                ON {q}.reports (created_at DESC)
                WHERE archived_at IS NULL
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    for schema in _tenant_schemas(bind):
        q = f'"{schema}"'
        op.execute(f"DROP INDEX IF EXISTS {q}.ix_reports_active")
        op.execute(
            f"""
            ALTER TABLE {q}.reports
                DROP COLUMN IF EXISTS archived_by,
                DROP COLUMN IF EXISTS archived_at
            """
        )
