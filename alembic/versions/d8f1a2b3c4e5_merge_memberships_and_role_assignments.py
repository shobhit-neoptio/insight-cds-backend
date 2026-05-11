"""merge org_memberships + role_assignments into org_member_roles

Replaces the separate org_memberships and role_assignments tables with a
single org_member_roles table. Each provider gets exactly one role per org.

Steps:
  1. Create org_member_roles
  2. Migrate data from org_memberships + role_assignments
  3. Re-point provider_identifiers FK
  4. Drop role_assignments and org_memberships

Revision ID: d8f1a2b3c4e5
Revises: c1a2b3d4e5f6
Create Date: 2026-04-13 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "d8f1a2b3c4e5"
down_revision: Union[str, None] = "c1a2b3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARED = "shared"


def upgrade() -> None:
    # 1. Create org_member_roles
    op.create_table(
        "org_member_roles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("provider_id", sa.UUID(), sa.ForeignKey(f"{SHARED}.providers.id"), nullable=False),
        sa.Column("org_id", sa.UUID(), sa.ForeignKey(f"{SHARED}.organizations.id"), nullable=False),
        sa.Column("role_id", sa.UUID(), sa.ForeignKey(f"{SHARED}.roles.id"), nullable=False),
        sa.Column("assigned_by", sa.UUID(), sa.ForeignKey(f"{SHARED}.providers.id"), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_id", "org_id"),
        sa.CheckConstraint(
            "status IN ('requested', 'invited', 'active', 'suspended', 'declined', 'removed')",
            name="ck_org_member_roles_status",
        ),
        schema=SHARED,
    )

    # 2. Migrate data: join memberships with their first role assignment
    op.execute(f"""
        INSERT INTO {SHARED}.org_member_roles (id, provider_id, org_id, role_id, assigned_by, status, joined_at, created_at)
        SELECT
            m.id,
            m.provider_id,
            m.org_id,
            COALESCE(ra.role_id, (
                SELECT r.id FROM {SHARED}.roles r
                WHERE r.org_id = m.org_id AND r.name = 'viewer'
                LIMIT 1
            )),
            ra.assigned_by,
            m.status,
            m.joined_at,
            m.created_at
        FROM {SHARED}.org_memberships m
        LEFT JOIN LATERAL (
            SELECT ra2.role_id, ra2.assigned_by
            FROM {SHARED}.role_assignments ra2
            WHERE ra2.membership_id = m.id
            ORDER BY ra2.assigned_at DESC
            LIMIT 1
        ) ra ON true
    """)

    # 3. Re-point provider_identifiers FK
    #    Drop FK and unique constraint first (while column is still named membership_id)
    op.drop_constraint(
        "fk_provider_identifiers_membership_id_org_memberships",
        "provider_identifiers",
        schema=SHARED,
        type_="foreignkey",
    )
    op.drop_constraint(
        "uq_provider_identifiers_membership_id",
        "provider_identifiers",
        schema=SHARED,
        type_="unique",
    )
    #    Rename column
    op.alter_column(
        "provider_identifiers",
        "membership_id",
        new_column_name="member_role_id",
        schema=SHARED,
    )
    #    Recreate constraints pointing to new table
    op.create_unique_constraint(
        "uq_provider_identifiers_member_role_id",
        "provider_identifiers",
        ["member_role_id", "identifier_type_id"],
        schema=SHARED,
    )
    op.create_foreign_key(
        "fk_provider_identifiers_member_role_id_org_member_roles",
        "provider_identifiers",
        "org_member_roles",
        ["member_role_id"],
        ["id"],
        source_schema=SHARED,
        referent_schema=SHARED,
    )

    # 4. Drop old tables (role_assignments first due to FK dependency)
    op.drop_table("role_assignments", schema=SHARED)
    op.drop_table("org_memberships", schema=SHARED)


def downgrade() -> None:
    # Recreate org_memberships
    op.create_table(
        "org_memberships",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("provider_id", sa.UUID(), sa.ForeignKey(f"{SHARED}.providers.id"), nullable=False),
        sa.Column("org_id", sa.UUID(), sa.ForeignKey(f"{SHARED}.organizations.id"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_id", "org_id"),
        sa.CheckConstraint(
            "status IN ('requested', 'invited', 'active', 'suspended', 'declined', 'removed')",
            name="ck_org_memberships_status",
        ),
        schema=SHARED,
    )

    # Recreate role_assignments
    op.create_table(
        "role_assignments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("membership_id", sa.UUID(), sa.ForeignKey(f"{SHARED}.org_memberships.id"), nullable=False),
        sa.Column("role_id", sa.UUID(), sa.ForeignKey(f"{SHARED}.roles.id"), nullable=False),
        sa.Column("assigned_by", sa.UUID(), sa.ForeignKey(f"{SHARED}.providers.id"), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("membership_id", "role_id"),
        schema=SHARED,
    )

    # Migrate data back
    op.execute(f"""
        INSERT INTO {SHARED}.org_memberships (id, provider_id, org_id, status, joined_at, created_at)
        SELECT id, provider_id, org_id, status, joined_at, created_at
        FROM {SHARED}.org_member_roles
    """)
    op.execute(f"""
        INSERT INTO {SHARED}.role_assignments (id, membership_id, role_id, assigned_by, assigned_at)
        SELECT gen_random_uuid(), id, role_id, assigned_by, COALESCE(joined_at, created_at)
        FROM {SHARED}.org_member_roles
    """)

    # Re-point provider_identifiers FK back
    op.drop_constraint(
        "fk_provider_identifiers_member_role_id_org_member_roles",
        "provider_identifiers",
        schema=SHARED,
        type_="foreignkey",
    )
    op.drop_constraint(
        "uq_provider_identifiers_member_role_id",
        "provider_identifiers",
        schema=SHARED,
        type_="unique",
    )
    op.alter_column(
        "provider_identifiers",
        "member_role_id",
        new_column_name="membership_id",
        schema=SHARED,
    )
    op.create_unique_constraint(
        "uq_provider_identifiers_membership_id",
        "provider_identifiers",
        ["membership_id", "identifier_type_id"],
        schema=SHARED,
    )
    op.create_foreign_key(
        "fk_provider_identifiers_membership_id_org_memberships",
        "provider_identifiers",
        "org_memberships",
        ["membership_id"],
        ["id"],
        source_schema=SHARED,
        referent_schema=SHARED,
    )

    # Drop org_member_roles
    op.drop_table("org_member_roles", schema=SHARED)
