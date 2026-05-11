"""assessment — signals foundation tables and signals_hash column

Adds:
  * shared.clinical_signals — version-scoped CDS signal dictionary (SIG_*)
  * shared.clinical_question_signals — question -> signal mapping
  * shared.clinical_model_versions.signals_hash

These three together let the reporting composer and observatory
ontology service read a single source of truth for signals (instead of the
three uncoordinated mechanisms that existed previously).

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-04-21 18:30:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "e3f4a5b6c7d8"
down_revision: Union[str, None] = "d2e3f4a5b6c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARED = "shared"


def upgrade() -> None:
    op.add_column(
        "clinical_model_versions",
        sa.Column("signals_hash", sa.Text(), nullable=True),
        schema=SHARED,
    )

    op.create_table(
        "clinical_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "model_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SHARED}.clinical_model_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("signal_code", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("domain", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("display_order", sa.Integer(), nullable=True),
        sa.Column("replaces", sa.Text(), nullable=True),
        sa.Column("tags", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "model_version_id", "signal_code", name="uq_clinical_signals_version_code"
        ),
        schema=SHARED,
    )
    op.create_index(
        "ix_clinical_signals_model_version_id",
        "clinical_signals",
        ["model_version_id"],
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


def downgrade() -> None:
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

    op.drop_index(
        "ix_clinical_signals_model_version_id",
        table_name="clinical_signals",
        schema=SHARED,
    )
    op.drop_table("clinical_signals", schema=SHARED)

    op.drop_column("clinical_model_versions", "signals_hash", schema=SHARED)
