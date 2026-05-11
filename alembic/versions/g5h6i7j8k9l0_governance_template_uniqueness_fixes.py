"""governance — split active partial unique index by scope, add (template_id, version_number) uniqueness, rename clinical_report.v1 to clinical_report.

Revision ID: g5h6i7j8k9l0
Revises: f4g5h6i7j8k9
Create Date: 2026-05-08 00:00:00.000000

The pre-existing partial unique index `uq_rtv_one_active_per_org` keyed
on `(org_id, template_id) WHERE status='approved' AND retired_at IS NULL`
silently failed to bound system-scope rows because PostgreSQL treats NULL
as distinct in unique indexes — meaning a single template could end up
with multiple "active" system-scope versions. We replace it with two
disjoint partial unique indexes (one per scope) so both cases are bounded
to ≤1 active version per (template, scope[, org]).

We also add a `(template_id, version_number)` unique constraint so the
auto-increment in `create_version` can be made race-safe via a
catch-IntegrityError-and-retry loop on the application side.

Finally, this migration renames any existing `clinical_report.v1` template
row to the canonical `clinical_report` code, decoupling the template's
*purpose* from its *version*. (`version_number` and
`TemplateConfig.schema_version` carry version semantics now.)
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "g5h6i7j8k9l0"
down_revision: Union[str, None] = "f4g5h6i7j8k9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARED = "shared"


def upgrade() -> None:
    # 1. Replace the buggy partial unique index with two scope-specific
    #    indexes so system-scope is also bounded to ≤1 approved version.
    op.execute("DROP INDEX IF EXISTS shared.uq_rtv_one_active_per_org")

    op.execute(
        """
        CREATE UNIQUE INDEX uq_rtv_one_active_system
        ON shared.report_template_versions (template_id)
        WHERE scope = 'system' AND status = 'approved' AND retired_at IS NULL
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_rtv_one_active_per_org
        ON shared.report_template_versions (template_id, org_id)
        WHERE scope = 'org' AND status = 'approved' AND retired_at IS NULL
        """
    )

    # 2. Make `version_number` race-safe via a unique constraint so the
    #    application-side retry loop has something concrete to catch.
    op.create_unique_constraint(
        "uq_rtv_template_version_number",
        "report_template_versions",
        ["template_id", "version_number"],
        schema=SHARED,
    )

    # 3. Rename the legacy clinical-report template code if present, so the
    #    resolver finds `clinical_report` directly without falling back.
    op.execute(
        """
        UPDATE shared.report_templates
        SET code = 'clinical_report'
        WHERE code = 'clinical_report.v1'
          AND NOT EXISTS (
              SELECT 1 FROM shared.report_templates
              WHERE code = 'clinical_report'
          )
        """
    )


def downgrade() -> None:
    # Reverse migration 3 if a row was renamed.
    op.execute(
        """
        UPDATE shared.report_templates
        SET code = 'clinical_report.v1'
        WHERE code = 'clinical_report'
          AND NOT EXISTS (
              SELECT 1 FROM shared.report_templates
              WHERE code = 'clinical_report.v1'
          )
        """
    )

    op.drop_constraint(
        "uq_rtv_template_version_number",
        "report_template_versions",
        schema=SHARED,
        type_="unique",
    )

    op.execute("DROP INDEX IF EXISTS shared.uq_rtv_one_active_per_org")
    op.execute("DROP INDEX IF EXISTS shared.uq_rtv_one_active_system")

    op.execute(
        """
        CREATE UNIQUE INDEX uq_rtv_one_active_per_org
        ON shared.report_template_versions (org_id, template_id)
        WHERE status = 'approved' AND retired_at IS NULL
        """
    )
