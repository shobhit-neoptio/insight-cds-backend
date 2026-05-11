"""identity module — 12 shared tables

Creates all tables in the shared schema for identity, RBAC, and platform
audit. This is the definitive initial migration — no fix-up migrations follow.

Tables: accounts, organizations, platform_audit_log, identifier_types,
        providers, roles, invitations, org_onboarding_invitations,
        org_memberships, provider_identifiers, role_assignments

Revision ID: fc3260a07dc7
Revises:
Create Date: 2026-04-11 11:04:29.866213
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "fc3260a07dc7"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARED = "shared"


def upgrade() -> None:
    # ── 1. accounts ──
    op.create_table(
        "accounts",
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=256), nullable=True),
        sa.Column("mfa_secret_enc", postgresql.BYTEA(), nullable=True),
        sa.Column("mfa_backup_codes_enc", postgresql.BYTEA(), nullable=True),
        sa.Column("auth_provider", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("is_platform_admin", sa.Boolean(), nullable=False),
        sa.Column("failed_login_count", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("token_version", sa.Integer(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accounts")),
        sa.UniqueConstraint("email", name=op.f("uq_accounts_email")),
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'suspended', 'deactivated')",
            name="ck_accounts_status",
        ),
        schema=SHARED,
    )

    # ── 2. organizations ──
    op.create_table(
        "organizations",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("tier", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("is_test_org", sa.Boolean(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
        sa.UniqueConstraint("slug", name=op.f("uq_organizations_slug")),
        sa.CheckConstraint(
            "status IN ('active', 'suspended', 'deactivated')",
            name="ck_organizations_status",
        ),
        sa.CheckConstraint(
            "tier IN ('standard', 'enterprise')",
            name="ck_organizations_tier",
        ),
        schema=SHARED,
    )

    # ── 3. platform_audit_log ──
    op.create_table(
        "platform_audit_log",
        sa.Column("account_id", sa.UUID(), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=True),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ip_address", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["shared.accounts.id"],
            name=op.f("fk_platform_audit_log_account_id_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["shared.organizations.id"],
            name=op.f("fk_platform_audit_log_org_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_platform_audit_log")),
        schema=SHARED,
    )
    op.create_index(
        "ix_platform_audit_type_created",
        "platform_audit_log",
        ["org_id", "event_type", "created_at"],
        unique=False,
        schema=SHARED,
    )

    # ── 4. identifier_types ──
    op.create_table(
        "identifier_types",
        sa.Column("org_id", sa.UUID(), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("is_required", sa.Boolean(), nullable=False),
        sa.Column("scope", sa.String(20), nullable=False, server_default="org"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("applies_to", sa.String(20), nullable=False, server_default="both"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["shared.organizations.id"],
            name=op.f("fk_identifier_types_org_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_identifier_types")),
        sa.UniqueConstraint("org_id", "name", name=op.f("uq_identifier_types_org_id")),
        schema=SHARED,
    )

    # ── 5. providers ──
    op.create_table(
        "providers",
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("phone", sa.String(length=30), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["shared.accounts.id"],
            name=op.f("fk_providers_account_id_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_providers")),
        sa.UniqueConstraint("account_id", name=op.f("uq_providers_account_id")),
        schema=SHARED,
    )

    # ── 6. roles ──
    op.create_table(
        "roles",
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("permissions", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("is_system_role", sa.Boolean(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["shared.organizations.id"],
            name=op.f("fk_roles_org_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_roles")),
        sa.UniqueConstraint("org_id", "name", name=op.f("uq_roles_org_id")),
        schema=SHARED,
    )

    # ── 7. invitations ──
    op.create_table(
        "invitations",
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("invited_by", sa.UUID(), nullable=False),
        sa.Column("role_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=256), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["invited_by"],
            ["shared.providers.id"],
            name=op.f("fk_invitations_invited_by_providers"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["shared.organizations.id"],
            name=op.f("fk_invitations_org_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["shared.roles.id"],
            name=op.f("fk_invitations_role_id_roles"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invitations")),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'expired', 'revoked')",
            name="ck_invitations_status",
        ),
        schema=SHARED,
    )

    # ── 8. org_onboarding_invitations ──
    op.create_table(
        "org_onboarding_invitations",
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("invited_by", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=256), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("pre_config", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("org_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["invited_by"],
            ["shared.accounts.id"],
            name=op.f("fk_org_onboarding_invitations_invited_by_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["shared.organizations.id"],
            name=op.f("fk_org_onboarding_invitations_org_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_org_onboarding_invitations")),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'expired', 'revoked')",
            name="ck_org_onboarding_invitations_status",
        ),
        schema=SHARED,
    )

    # ── 9. org_memberships ──
    op.create_table(
        "org_memberships",
        sa.Column("provider_id", sa.UUID(), nullable=False),
        sa.Column("org_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["shared.organizations.id"],
            name=op.f("fk_org_memberships_org_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["shared.providers.id"],
            name=op.f("fk_org_memberships_provider_id_providers"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_org_memberships")),
        sa.UniqueConstraint(
            "provider_id", "org_id", name=op.f("uq_org_memberships_provider_id")
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'invited', 'active', 'suspended', 'declined', 'removed')",
            name="ck_org_memberships_status",
        ),
        schema=SHARED,
    )

    # ── 10. provider_identifiers ──
    op.create_table(
        "provider_identifiers",
        sa.Column("membership_id", sa.UUID(), nullable=False),
        sa.Column("identifier_type_id", sa.UUID(), nullable=False),
        sa.Column("value", sa.String(length=500), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["identifier_type_id"],
            ["shared.identifier_types.id"],
            name=op.f("fk_provider_identifiers_identifier_type_id_identifier_types"),
        ),
        sa.ForeignKeyConstraint(
            ["membership_id"],
            ["shared.org_memberships.id"],
            name=op.f("fk_provider_identifiers_membership_id_org_memberships"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_provider_identifiers")),
        sa.UniqueConstraint(
            "membership_id",
            "identifier_type_id",
            name=op.f("uq_provider_identifiers_membership_id"),
        ),
        schema=SHARED,
    )

    # ── 11. role_assignments ──
    op.create_table(
        "role_assignments",
        sa.Column("membership_id", sa.UUID(), nullable=False),
        sa.Column("role_id", sa.UUID(), nullable=False),
        sa.Column("assigned_by", sa.UUID(), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["assigned_by"],
            ["shared.providers.id"],
            name=op.f("fk_role_assignments_assigned_by_providers"),
        ),
        sa.ForeignKeyConstraint(
            ["membership_id"],
            ["shared.org_memberships.id"],
            name=op.f("fk_role_assignments_membership_id_org_memberships"),
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["shared.roles.id"],
            name=op.f("fk_role_assignments_role_id_roles"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_role_assignments")),
        sa.UniqueConstraint(
            "membership_id", "role_id", name=op.f("uq_role_assignments_membership_id")
        ),
        schema=SHARED,
    )


def downgrade() -> None:
    op.drop_table("role_assignments", schema=SHARED)
    op.drop_table("provider_identifiers", schema=SHARED)
    op.drop_table("org_memberships", schema=SHARED)
    op.drop_table("org_onboarding_invitations", schema=SHARED)
    op.drop_table("invitations", schema=SHARED)
    op.drop_table("roles", schema=SHARED)
    op.drop_table("providers", schema=SHARED)
    op.drop_table("identifier_types", schema=SHARED)
    op.drop_index(
        "ix_platform_audit_type_created",
        table_name="platform_audit_log",
        schema=SHARED,
    )
    op.drop_table("platform_audit_log", schema=SHARED)
    op.drop_table("organizations", schema=SHARED)
    op.drop_table("accounts", schema=SHARED)
