"""clinical model — assessment.level INTEGER → TEXT (new 'screening' tier)

Per the v1.1.2 update, ``shared.clinical_assessments.level`` becomes a
free-form text discriminator instead of a strict integer. Existing
integer rows are remapped to canonical labels:

    0 -> 'L0'   (intake / consent slides)
    1 -> 'L1'   (universal interview)
    2 -> 'L2'   (domain expansion)
    3 -> 'L3'   (DSM confirmation)

A new sentinel value ``'screening'`` is now allowed and is reserved for
standardized self-report instruments (PHQ-9, GAD-7, AUDIT, ...). The
column stays NOT NULL.

Schema changes
--------------
* ``shared.clinical_assessments.level`` INTEGER NOT NULL → TEXT NOT NULL.

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-05-08 19:10:00.000000
"""
from __future__ import annotations

from typing import Sequence

from alembic import op


revision: str = "d9e0f1a2b3c4"
down_revision: str | None = "c8d9e0f1a2b3"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE shared.clinical_assessments
            ALTER COLUMN level TYPE TEXT
            USING (
                CASE level
                    WHEN 0 THEN 'L0'
                    WHEN 1 THEN 'L1'
                    WHEN 2 THEN 'L2'
                    WHEN 3 THEN 'L3'
                    ELSE level::text
                END
            )
        """
    )
    op.execute(
        "ALTER TABLE shared.clinical_assessments ALTER COLUMN level SET NOT NULL"
    )


def downgrade() -> None:
    """Restore INTEGER level. Any non-numeric label (eg 'screening') is
    coerced to a sentinel ``9`` so the cast cannot fail; operators should
    drop those rows manually before downgrading if precise reversibility
    is required.
    """
    op.execute(
        """
        ALTER TABLE shared.clinical_assessments
            ALTER COLUMN level TYPE INTEGER
            USING (
                CASE
                    WHEN level IN ('L0','0') THEN 0
                    WHEN level IN ('L1','1') THEN 1
                    WHEN level IN ('L2','2') THEN 2
                    WHEN level IN ('L3','3') THEN 3
                    WHEN level ~ '^[0-9]+$' THEN level::integer
                    ELSE 9
                END
            )
        """
    )
    op.execute(
        "ALTER TABLE shared.clinical_assessments ALTER COLUMN level SET NOT NULL"
    )
