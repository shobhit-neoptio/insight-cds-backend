"""assessment module — 7 shared schema tables for clinical model storage

Revision ID: f1b2c3d4e5a6
Revises: e9f0a1b2c3d4
Create Date: 2026-04-13 12:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "f1b2c3d4e5a6"
down_revision: Union[str, None] = "e9f0a1b2c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARED = "shared"


def upgrade() -> None:
    op.create_table(
        "clinical_model_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("model_id", sa.Text(), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("questions_hash", sa.Text(), nullable=True),
        sa.Column("algorithms_hash", sa.Text(), nullable=True),
        sa.Column("enumerations_hash", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.UniqueConstraint("model_id", "version", name="uq_clinical_model_versions_model_id_version"),
        schema=SHARED,
    )

    op.create_table(
        "clinical_modules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "model_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SHARED}.clinical_model_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("module_code", sa.Text(), nullable=False),
        sa.Column("module_type", sa.Text(), nullable=False, server_default="assessment"),
        sa.Column("is_user_assignable", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("client_friendly_name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("estimated_duration", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "model_version_id", "module_code", name="uq_clinical_modules_version_code"
        ),
        schema=SHARED,
    )

    op.create_table(
        "clinical_assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "module_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SHARED}.clinical_modules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("assessment_code", sa.Text(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("is_user_assignable", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("client_friendly_name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("estimated_duration", sa.Text(), nullable=True),
        sa.Column("question_graph", postgresql.JSONB(), nullable=False),
        sa.UniqueConstraint(
            "module_id", "assessment_code", name="uq_clinical_assessments_module_code"
        ),
        schema=SHARED,
    )

    op.create_table(
        "clinical_enumerations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "model_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SHARED}.clinical_model_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("enumeration_type", sa.Text(), nullable=False),
        sa.Column("language_code", sa.Text(), nullable=False, server_default="en_CA"),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("derived_value", sa.Text(), nullable=True),
        sa.Column("tags", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "model_version_id",
            "enumeration_type",
            "language_code",
            "seq",
            name="uq_clinical_enumerations_type_lang_seq",
        ),
        schema=SHARED,
    )

    op.create_table(
        "clinical_algorithms",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "model_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SHARED}.clinical_model_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("algorithm_id", sa.Text(), nullable=False),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("assessment_code", sa.Text(), nullable=True),
        sa.Column("finding_code", sa.Text(), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=True),
        sa.Column("algorithm", postgresql.JSONB(), nullable=False),
        sa.Column("change_control", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "model_version_id",
            "algorithm_id",
            name="uq_clinical_algorithms_version_algo",
        ),
        schema=SHARED,
    )

    op.create_table(
        "clinical_findings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "model_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SHARED}.clinical_model_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("finding_code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("dsm5tr_disorder_name", sa.Text(), nullable=True),
        sa.Column("client_friendly_name", sa.Text(), nullable=True),
        sa.Column("icd10_code", sa.Text(), nullable=True),
        sa.Column("tags", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "model_version_id", "finding_code", name="uq_clinical_findings_version_code"
        ),
        schema=SHARED,
    )

    op.create_table(
        "clinical_finding_relationships",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "model_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(f"{SHARED}.clinical_model_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_finding_code", sa.Text(), nullable=False),
        sa.Column("target_finding_code", sa.Text(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("relationship_type_code", sa.Text(), nullable=False),
        sa.Column("descriptor", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "model_version_id",
            "source_finding_code",
            "target_finding_code",
            name="uq_clinical_finding_rels_src_tgt",
        ),
        schema=SHARED,
    )


def downgrade() -> None:
    op.drop_table("clinical_finding_relationships", schema=SHARED)
    op.drop_table("clinical_findings", schema=SHARED)
    op.drop_table("clinical_algorithms", schema=SHARED)
    op.drop_table("clinical_enumerations", schema=SHARED)
    op.drop_table("clinical_assessments", schema=SHARED)
    op.drop_table("clinical_modules", schema=SHARED)
    op.drop_table("clinical_model_versions", schema=SHARED)
