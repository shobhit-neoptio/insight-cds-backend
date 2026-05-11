"""assessment — drop clinical_question_signals + signals_hash (JSONB shift)

Per ADR-signals-foundation v1.1 the per-question signal map moves into
`clinical_assessments.question_graph` (already JSONB) as a `signal_codes`
field on each node, keyed by enum answer value. The dedicated
`clinical_question_signals` table and the `clinical_model_versions.signals_hash`
column therefore have no remaining consumers.

`questions_hash` already covers everything inside `question_graph`, so
authoring changes to signal mappings continue to invalidate it without a
separate hash.

Strict cutover: workbook v1.0.4 must be re-imported after this migration
runs because v1.0.3 imports populated the dropped table and never wrote
`signal_codes` onto question_graph nodes.

Revision ID: f4g5h6i7j8k9
Revises: e3f4a5b6c7d8
Create Date: 2026-04-27 09:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "f4g5h6i7j8k9"
down_revision: Union[str, None] = "e3f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARED = "shared"


def upgrade() -> None:
    op.drop_index(
        "ix_clinical_question_signals_model_version_question",
        table_name="clinical_question_signals",
        schema=SHARED,
    )
    op.drop_index(
        "ix_clinical_question_signals_model_version_signal",
        table_name="clinical_question_signals",
        schema=SHARED,
    )
    op.drop_table("clinical_question_signals", schema=SHARED)
    op.drop_column("clinical_model_versions", "signals_hash", schema=SHARED)


def downgrade() -> None:
    op.add_column(
        "clinical_model_versions",
        sa.Column("signals_hash", sa.Text(), nullable=True),
        schema=SHARED,
    )
    op.create_table(
        "clinical_question_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "model_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SHARED}.clinical_model_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("question_id", sa.Text(), nullable=False),
        sa.Column("signal_code", sa.Text(), nullable=False),
        sa.Column(
            "expected_for_present",
            sa.Text(),
            nullable=False,
            server_default="Yes",
        ),
        sa.UniqueConstraint(
            "model_version_id",
            "question_id",
            "signal_code",
            name="uq_clinical_question_signals_version_question_signal",
        ),
        schema=SHARED,
    )
    op.create_index(
        "ix_clinical_question_signals_model_version_signal",
        "clinical_question_signals",
        ["model_version_id", "signal_code"],
        schema=SHARED,
    )
    op.create_index(
        "ix_clinical_question_signals_model_version_question",
        "clinical_question_signals",
        ["model_version_id", "question_id"],
        schema=SHARED,
    )
