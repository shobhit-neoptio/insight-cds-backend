"""Identity API routes — FastAPI router endpoints."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from neoptio.api.dependencies import get_db, get_tenant_session
from neoptio.infrastructure.auth.middleware import (
    CurrentUser,
    get_current_user,
    require_permission,
    require_platform_admin,
)
from sqlalchemy import select

from neoptio.modules.identity.api.schemas import (
    AcceptInvitationRequest,
    AccountResponse,
    AddMemberRequest,
    AdminUpdateProfileRequest,
    AssignRoleRequest,
    AuditEntryResponse,
    AuditLogPageResponse,
    ChangePasswordRequest,
    CheckSlugResponse,
    CreateIdentifierTypeRequest,
    CreateOrgRequest,
    CreateRoleRequest,
    ForgotPasswordRequest,
    IdentifierTypeResponse,
    InvitationResponse,
    LoginRequest,
    LoginResponse,
    MemberDetailResponse,
    MemberResponse,
    MessageResponse,
    OnboardingCompleteRequest,
    OnboardingCompleteResponse,
    OnboardingInvitationResponse,
    OnboardingValidateResponse,
    OrgResponse,
    ProfileMembershipResponse,
    ProfileResponse,
    ProviderIdentifierResponse,
    ProviderResponse,
    RefreshRequest,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    RoleResponse,
    SelectOrgRequest,
    SendInvitationRequest,
    SendOnboardingInvitationRequest,
    TokenResponse,
    UpdateIdentifierTypeRequest,
    UpdateIdentifiersRequest,
    UpdateProfileRequest,
    UpdateRoleRequest,
    VerifyEmailRequest,
)
from neoptio.modules.identity.application.services import (
    AdminService,
    AuthService,
    OnboardingService,
    TenantService,
)
from neoptio.modules.identity.infrastructure.models import IdentifierTypeModel

router = APIRouter()


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


# ── Auth ──


@router.post("/register", response_model=LoginResponse)
async def register(
    body: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    result = await svc.register(
        email=body.email,
        password=body.password,
        first_name=body.first_name,
        last_name=body.last_name,
        org_slug=body.org_slug,
        ip_address=_client_ip(request),
        user_agent=_user_agent(request),
    )
    return LoginResponse.from_dto(result)


@router.post("/verify-email", response_model=AccountResponse)
async def verify_email(
    body: VerifyEmailRequest,
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    account = await svc.verify_email(body.token)
    return AccountResponse.from_dto(account)


@router.post("/resend-verification", response_model=MessageResponse)
async def resend_verification(
    body: ResendVerificationRequest,
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    await svc.resend_verification(body.email)
    return MessageResponse(message="If an account with this email exists and is pending verification, a new link has been sent.")


@router.post("/login", response_model=LoginResponse)
async def login(
    body: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    result = await svc.login(
        email=body.email,
        password=body.password,
        ip_address=_client_ip(request),
        user_agent=_user_agent(request),
    )
    return LoginResponse.from_dto(result)


@router.post("/select-org", response_model=TokenResponse)
async def select_org(
    body: SelectOrgRequest,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    tokens = await svc.select_org(
        account_id=user.account_id,
        provider_id=user.provider_id,
        org_id=body.org_id,
    )
    return TokenResponse.from_dto(tokens)


@router.post("/switch-org", response_model=TokenResponse)
async def switch_org(
    body: SelectOrgRequest,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    tokens = await svc.select_org(
        account_id=user.account_id,
        provider_id=user.provider_id,
        org_id=body.org_id,
    )
    return TokenResponse.from_dto(tokens)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    body: RefreshRequest,
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    tokens = await svc.refresh_tokens(body.refresh_token)
    return TokenResponse.from_dto(tokens)


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    await svc.forgot_password(
        body.email,
        ip_address=_client_ip(request),
        user_agent=_user_agent(request),
    )
    return MessageResponse(message="If an account with this email exists, a password reset link has been sent.")


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    body: ResetPasswordRequest,
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    await svc.reset_password(body.token, body.new_password)
    return MessageResponse(message="Password has been reset successfully. You can now log in with your new password.")


# ── Profile ──


@router.get("/me", response_model=ProfileResponse)
async def get_profile(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    result = await svc.get_profile(user.account_id, org_id=user.org_id)
    return ProfileResponse(
        account=AccountResponse.from_dto(result.account),
        provider=ProviderResponse.from_dto(result.provider) if result.provider else None,
        membership=ProfileMembershipResponse.from_dto(result.membership) if result.membership else None,
        identifiers=[ProviderIdentifierResponse.from_dto(i) for i in result.identifiers],
    )


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    await svc.change_password(
        user.account_id,
        body.current_password,
        body.new_password,
        ip_address=_client_ip(request),
        user_agent=_user_agent(request),
    )
    return MessageResponse(message="Password changed successfully")


@router.patch("/me", response_model=ProviderResponse)
async def update_profile(
    body: UpdateProfileRequest,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    svc = AuthService(session)
    provider = await svc.update_profile(
        user.account_id,
        first_name=body.first_name,
        last_name=body.last_name,
        display_name=body.display_name,
        phone=body.phone,
    )
    return ProviderResponse.from_dto(provider)


# ── My Identifiers ──


@router.get("/me/identifiers", response_model=list[ProviderIdentifierResponse])
async def get_my_identifiers(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    if not user.org_id:
        return []
    svc = AuthService(session)
    identifiers = await svc.get_my_identifiers(user.account_id, user.org_id)
    return [ProviderIdentifierResponse.from_dto(i) for i in identifiers]


@router.patch("/me/identifiers", response_model=list[ProviderIdentifierResponse])
async def update_my_identifiers(
    body: UpdateIdentifiersRequest,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    if not user.org_id:
        return []
    svc = AuthService(session)
    try:
        identifiers = await svc.update_my_identifiers(
            user.account_id, user.org_id, body.identifiers
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return [ProviderIdentifierResponse.from_dto(i) for i in identifiers]


@router.get("/me/identifiers/check-unique")
async def check_my_identifier_unique(
    identifier_type_id: uuid.UUID,
    value: str,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    if not user.org_id:
        return {"unique": True}
    svc = AuthService(session)
    is_unique = await svc.check_my_identifier_unique(
        user.account_id, user.org_id, identifier_type_id, value
    )
    return {"unique": is_unique}


# ── Organizations ──


@router.get("/orgs", response_model=list[OrgResponse])
async def list_orgs(
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    if user.provider_id:
        orgs = await svc.list_provider_orgs(user.provider_id)
    else:
        orgs = []
    return [OrgResponse.from_dto(o) for o in orgs]


@router.post("/orgs", response_model=OrgResponse)
async def create_org(
    body: CreateOrgRequest,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    org = await svc.create_organization(
        name=body.name,
        slug_str=body.slug,
        created_by_provider_id=user.provider_id,
        created_by_account_id=user.account_id,
    )
    return OrgResponse.from_dto(org)


@router.get("/orgs/available", response_model=list[OrgResponse])
async def list_available_orgs(
    session: AsyncSession = Depends(get_db),
):
    """
    Public endpoint used by the registration page to populate the org
    selector. Returns active orgs only; deliberately not platform-admin
    gated because anonymous users need it pre-login.

    For authenticated *governance* surfaces (the dashboard, the org list)
    use the platform-admin gated `/admin/orgs` endpoint instead.
    """
    svc = TenantService(session)
    orgs = await svc.list_all_orgs()
    return [OrgResponse.from_dto(o) for o in orgs]


@router.get("/admin/orgs", response_model=list[OrgResponse])
async def admin_list_orgs(
    user: CurrentUser = Depends(require_platform_admin()),
    session: AsyncSession = Depends(get_db),
):
    """
    Platform-admin gated list of every active organization on the
    platform. The dashboard and the governance Organizations page use
    this for accurate platform-wide counts; non-admins fall back to
    `GET /orgs` (their member orgs only).
    """
    svc = TenantService(session)
    orgs = await svc.list_all_orgs()
    return [OrgResponse.from_dto(o) for o in orgs]


@router.get("/orgs/{org_id}/roles", response_model=list[RoleResponse])
async def list_org_roles(
    org_id: uuid.UUID,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    roles = await svc.list_org_roles(org_id)
    return [RoleResponse.from_dto(r) for r in roles]


@router.post("/orgs/{org_id}/roles", response_model=RoleResponse)
async def create_role(
    org_id: uuid.UUID,
    body: CreateRoleRequest,
    user: CurrentUser = Depends(require_permission("manage_roles")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    role = await svc.create_role(
        org_id=org_id,
        name=body.name,
        description=body.description,
        permissions=body.permissions,
        created_by=user.account_id,
    )
    return RoleResponse.from_dto(role)


@router.put("/orgs/{org_id}/roles/{role_id}", response_model=RoleResponse)
async def update_role(
    org_id: uuid.UUID,
    role_id: uuid.UUID,
    body: UpdateRoleRequest,
    user: CurrentUser = Depends(require_permission("manage_roles")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    role = await svc.update_role(
        role_id=role_id,
        name=body.name,
        description=body.description,
        permissions=body.permissions,
        updated_by=user.account_id,
    )
    return RoleResponse.from_dto(role)


@router.get("/orgs/{org_id}/members", response_model=list[MemberResponse])
async def list_org_members(
    org_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    members = await svc.get_org_members(org_id)
    result = []
    for m in members:
        result.append(
            MemberResponse(
                membershipId=m["membership"].id,
                provider=ProviderResponse.from_dto(m["provider"]) if m["provider"] else None,
                email=m.get("email"),
                status=m["membership"].status,
                role=RoleResponse.from_dto(m["role"]) if m["role"] else None,
            )
        )
    return result


@router.post("/orgs/{org_id}/members", response_model=MemberResponse)
async def add_member(
    org_id: uuid.UUID,
    body: AddMemberRequest,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    membership = await svc.add_member(
        org_id=org_id,
        provider_id=body.provider_id,
        role_name=body.role_name,
        added_by=user.provider_id,
    )
    return MemberResponse(
        membershipId=membership.id,
        status=membership.status,
    )


@router.put("/orgs/{org_id}/members/{membership_id}/role", response_model=RoleResponse)
async def assign_role(
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    body: AssignRoleRequest,
    user: CurrentUser = Depends(require_permission("manage_roles")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    role = await svc.assign_role(
        membership_id=membership_id,
        role_id=body.role_id,
        assigned_by=user.provider_id,
    )
    return RoleResponse.from_dto(role)


@router.post("/orgs/{org_id}/members/{membership_id}/remove", response_model=MemberResponse)
async def remove_member(
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    membership = await svc.remove_member(membership_id, removed_by=user.account_id)
    return MemberResponse(
        membershipId=membership.id,
        status=membership.status,
    )


# ── Member Detail (Governance) ──


@router.get("/orgs/{org_id}/members/{membership_id}/detail", response_model=MemberDetailResponse)
async def get_member_detail(
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    detail = await svc.get_member_detail(org_id, membership_id)
    return MemberDetailResponse(
        membershipId=detail["membership_id"],
        status=detail["status"],
        joinedAt=detail["joined_at"],
        orgName=detail["org_name"],
        provider=ProviderResponse.from_dto(detail["provider"]) if detail["provider"] else None,
        account=AccountResponse.from_dto(detail["account"]) if detail["account"] else None,
        role=RoleResponse.from_dto(detail["role"]) if detail["role"] else None,
        identifiers=[ProviderIdentifierResponse.from_dto(i) for i in detail["identifiers"]],
    )


@router.patch("/orgs/{org_id}/members/{membership_id}/profile", response_model=ProviderResponse)
async def admin_update_member_profile(
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    body: AdminUpdateProfileRequest,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    provider = await svc.admin_update_provider_profile(
        org_id,
        membership_id,
        first_name=body.first_name,
        last_name=body.last_name,
        display_name=body.display_name,
        phone=body.phone,
        updated_by=user.account_id,
        caller_is_platform_admin=user.is_platform_admin,
    )
    return ProviderResponse.from_dto(provider)


@router.get("/orgs/{org_id}/members/{membership_id}/identifiers", response_model=list[ProviderIdentifierResponse])
async def get_member_identifiers(
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    identifiers = await svc.admin_get_member_identifiers(org_id, membership_id)
    return [ProviderIdentifierResponse.from_dto(i) for i in identifiers]


@router.patch("/orgs/{org_id}/members/{membership_id}/identifiers", response_model=list[ProviderIdentifierResponse])
async def admin_update_member_identifiers(
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    body: UpdateIdentifiersRequest,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    try:
        identifiers = await svc.admin_update_identifiers(
            org_id, membership_id, body.identifiers,
            updated_by=user.account_id,
            caller_is_platform_admin=user.is_platform_admin,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return [ProviderIdentifierResponse.from_dto(i) for i in identifiers]


@router.get("/orgs/{org_id}/identifiers/check-unique")
async def check_org_identifier_unique(
    org_id: uuid.UUID,
    identifier_type_id: uuid.UUID,
    value: str,
    exclude_member_role_id: uuid.UUID | None = None,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    is_unique = await svc.check_identifier_unique(
        org_id, identifier_type_id, value, exclude_member_role_id
    )
    return {"unique": is_unique}


# ── Membership Requests ──


@router.get("/orgs/{org_id}/requests", response_model=list[MemberResponse])
async def list_membership_requests(
    org_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    requests = await svc.get_membership_requests(org_id)
    result = []
    for r in requests:
        result.append(
            MemberResponse(
                membershipId=r["membership"].id,
                provider=ProviderResponse.from_dto(r["provider"]) if r["provider"] else None,
                status=r["membership"].status,
            )
        )
    return result


@router.post("/orgs/{org_id}/requests/{membership_id}/approve", response_model=MemberResponse)
async def approve_request(
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    membership = await svc.approve_request(membership_id, approved_by=user.account_id)
    return MemberResponse(
        membershipId=membership.id,
        status=membership.status,
    )


@router.post("/orgs/{org_id}/requests/{membership_id}/decline", response_model=MemberResponse)
async def decline_request(
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    membership = await svc.decline_request(membership_id, declined_by=user.account_id)
    return MemberResponse(
        membershipId=membership.id,
        status=membership.status,
    )


# ── Invitations ──


@router.post("/orgs/{org_id}/invitations", response_model=InvitationResponse)
async def send_invitation(
    org_id: uuid.UUID,
    body: SendInvitationRequest,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    invitation = await svc.send_invitation(
        org_id=org_id,
        email=body.email,
        role_id=body.role_id,
        invited_by=user.provider_id,
        account_id=user.account_id,
    )
    return InvitationResponse.from_dto(invitation)


@router.get("/orgs/{org_id}/invitations", response_model=list[InvitationResponse])
async def list_invitations(
    org_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    invitations = await svc.list_invitations(org_id)
    return [InvitationResponse.from_dto(i) for i in invitations]


@router.post("/invitations/accept", response_model=MemberResponse)
async def accept_invitation(
    body: AcceptInvitationRequest,
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    membership = await svc.accept_invitation(body.token)
    return MemberResponse(
        membershipId=membership.id,
        status=membership.status,
    )


@router.post("/orgs/{org_id}/invitations/{invitation_id}/revoke", response_model=InvitationResponse)
async def revoke_invitation(
    org_id: uuid.UUID,
    invitation_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    invitation = await svc.revoke_invitation(invitation_id, revoked_by=user.account_id)
    return InvitationResponse.from_dto(invitation)


@router.post("/orgs/{org_id}/invitations/{invitation_id}/resend", response_model=InvitationResponse)
async def resend_invitation(
    org_id: uuid.UUID,
    invitation_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    svc = TenantService(session)
    invitation = await svc.resend_invitation(invitation_id, resent_by=user.account_id)
    return InvitationResponse.from_dto(invitation)


# ── Identifier Types ──


@router.get("/orgs/{org_id}/identifier-types", response_model=list[IdentifierTypeResponse])
async def list_identifier_types(
    org_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(
        select(IdentifierTypeModel)
        .where(IdentifierTypeModel.org_id == org_id)
        .order_by(IdentifierTypeModel.name)
    )
    types = result.scalars().all()
    return [
        IdentifierTypeResponse(
            id=t.id, orgId=t.org_id, name=t.name,
            isRequired=t.is_required, scope=t.scope,
            description=t.description, appliesTo=t.applies_to,
            createdAt=t.created_at,
        )
        for t in types
    ]


@router.post("/orgs/{org_id}/identifier-types", response_model=IdentifierTypeResponse, status_code=201)
async def create_identifier_type(
    org_id: uuid.UUID,
    body: CreateIdentifierTypeRequest,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    existing = await session.execute(
        select(IdentifierTypeModel)
        .where(IdentifierTypeModel.org_id == org_id, IdentifierTypeModel.name == body.name)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"Identifier type '{body.name}' already exists")

    idt = IdentifierTypeModel(
        org_id=org_id,
        name=body.name,
        is_required=body.is_required,
        scope=body.scope,
        description=body.description,
        applies_to=body.applies_to,
    )
    session.add(idt)
    await session.flush()
    await session.commit()
    await session.refresh(idt)
    return IdentifierTypeResponse(
        id=idt.id, orgId=idt.org_id, name=idt.name,
        isRequired=idt.is_required, scope=idt.scope,
        description=idt.description, appliesTo=idt.applies_to,
        createdAt=idt.created_at,
    )


@router.patch("/orgs/{org_id}/identifier-types/{type_id}", response_model=IdentifierTypeResponse)
async def update_identifier_type(
    org_id: uuid.UUID,
    type_id: uuid.UUID,
    body: UpdateIdentifierTypeRequest,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    idt = await session.get(IdentifierTypeModel, type_id)
    if not idt or idt.org_id != org_id:
        raise HTTPException(status_code=404, detail="Identifier type not found")

    if body.name is not None:
        idt.name = body.name
    if body.is_required is not None:
        idt.is_required = body.is_required
    if body.scope is not None:
        idt.scope = body.scope
    if body.description is not None:
        idt.description = body.description
    if body.applies_to is not None:
        idt.applies_to = body.applies_to

    await session.commit()
    await session.refresh(idt)
    return IdentifierTypeResponse(
        id=idt.id, orgId=idt.org_id, name=idt.name,
        isRequired=idt.is_required, scope=idt.scope,
        description=idt.description, appliesTo=idt.applies_to,
        createdAt=idt.created_at,
    )


@router.delete("/orgs/{org_id}/identifier-types/{type_id}", status_code=204)
async def delete_identifier_type(
    org_id: uuid.UUID,
    type_id: uuid.UUID,
    user: CurrentUser = Depends(require_permission("manage_providers")),
    session: AsyncSession = Depends(get_db),
):
    idt = await session.get(IdentifierTypeModel, type_id)
    if not idt or idt.org_id != org_id:
        raise HTTPException(status_code=404, detail="Identifier type not found")
    await session.delete(idt)
    await session.commit()


# ── Audit ──


@router.get("/audit-log", response_model=AuditLogPageResponse)
async def list_audit_log(
    limit: int = 20,
    offset: int = 0,
    event_type: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    search: str | None = None,
    user: CurrentUser = Depends(require_permission("view_audit_log")),
    session: AsyncSession = Depends(get_tenant_session),
):
    parsed_from = datetime.fromisoformat(from_date) if from_date else None
    parsed_to = datetime.fromisoformat(to_date) if to_date else None
    svc = TenantService(session)
    entries, total = await svc.get_audit_log(
        limit=limit,
        offset=offset,
        event_type=event_type,
        from_date=parsed_from,
        to_date=parsed_to,
        search=search,
    )
    return AuditLogPageResponse(
        items=[AuditEntryResponse(**e) for e in entries],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/audit-log/export")
async def export_audit_log(
    event_type: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    search: str | None = None,
    user: CurrentUser = Depends(require_permission("view_audit_log")),
    session: AsyncSession = Depends(get_tenant_session),
) -> StreamingResponse:
    parsed_from = datetime.fromisoformat(from_date) if from_date else None
    parsed_to = datetime.fromisoformat(to_date) if to_date else None
    svc = TenantService(session)
    entries, _ = await svc.get_audit_log(
        limit=10_000,
        offset=0,
        event_type=event_type,
        from_date=parsed_from,
        to_date=parsed_to,
        search=search,
    )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["When", "Who", "Event", "Detail", "IP Address", "User Agent"])
    for e in entries:
        writer.writerow([
            e.get("created_at", ""),
            e.get("actor_email", e.get("account_id", "")),
            e.get("event_type", ""),
            str(e.get("detail", "")),
            e.get("ip_address", ""),
            e.get("user_agent", ""),
        ])

    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit-log.csv"},
    )


# ── Admin ──


@router.post("/admin/accounts/{account_id}/deactivate", response_model=AccountResponse)
async def deactivate_account(
    account_id: uuid.UUID,
    user: CurrentUser = Depends(require_platform_admin()),
    session: AsyncSession = Depends(get_db),
):
    svc = AdminService(session)
    account = await svc.deactivate_account(account_id, deactivated_by=user.account_id)
    return AccountResponse.from_dto(account)


@router.post("/admin/accounts/{account_id}/reactivate", response_model=AccountResponse)
async def reactivate_account(
    account_id: uuid.UUID,
    user: CurrentUser = Depends(require_platform_admin()),
    session: AsyncSession = Depends(get_db),
):
    svc = AdminService(session)
    account = await svc.reactivate_account(account_id, reactivated_by=user.account_id)
    return AccountResponse.from_dto(account)


@router.post("/admin/orgs/{org_id}/suspend", response_model=OrgResponse)
async def suspend_org(
    org_id: uuid.UUID,
    user: CurrentUser = Depends(require_platform_admin()),
    session: AsyncSession = Depends(get_db),
):
    svc = AdminService(session)
    org = await svc.suspend_org(org_id, suspended_by=user.account_id)
    return OrgResponse.from_dto(org)


@router.post("/admin/orgs/{org_id}/reactivate", response_model=OrgResponse)
async def reactivate_org(
    org_id: uuid.UUID,
    user: CurrentUser = Depends(require_platform_admin()),
    session: AsyncSession = Depends(get_db),
):
    svc = AdminService(session)
    org = await svc.reactivate_org(org_id, reactivated_by=user.account_id)
    return OrgResponse.from_dto(org)


# ── Org Onboarding (Admin) ──


@router.post("/admin/org-invitations", response_model=OnboardingInvitationResponse)
async def send_onboarding_invitation(
    body: SendOnboardingInvitationRequest,
    user: CurrentUser = Depends(require_platform_admin()),
    session: AsyncSession = Depends(get_db),
):
    svc = OnboardingService(session)
    pre_config = body.pre_config.model_dump(by_alias=False, exclude_none=True) if body.pre_config else None
    invitation = await svc.send_invitation(
        email=body.email,
        invited_by_account_id=user.account_id,
        pre_config=pre_config,
    )
    return OnboardingInvitationResponse.from_dto(invitation)


@router.get("/admin/org-invitations", response_model=list[OnboardingInvitationResponse])
async def list_onboarding_invitations(
    user: CurrentUser = Depends(require_platform_admin()),
    session: AsyncSession = Depends(get_db),
):
    svc = OnboardingService(session)
    invitations = await svc.list_invitations()
    return [OnboardingInvitationResponse.from_dto(i) for i in invitations]


@router.post("/admin/org-invitations/{invitation_id}/revoke", response_model=OnboardingInvitationResponse)
async def revoke_onboarding_invitation(
    invitation_id: uuid.UUID,
    user: CurrentUser = Depends(require_platform_admin()),
    session: AsyncSession = Depends(get_db),
):
    svc = OnboardingService(session)
    invitation = await svc.revoke_invitation(invitation_id, revoked_by=user.account_id)
    return OnboardingInvitationResponse.from_dto(invitation)


# ── Org Onboarding (Public) ──


@router.get("/onboarding/validate", response_model=OnboardingValidateResponse)
async def validate_onboarding_token(
    token: str,
    session: AsyncSession = Depends(get_db),
):
    svc = OnboardingService(session)
    result = await svc.validate_invitation(token)
    return OnboardingValidateResponse.from_dto(result)


@router.get("/onboarding/check-slug", response_model=CheckSlugResponse)
async def check_slug_availability(
    slug: str,
    session: AsyncSession = Depends(get_db),
):
    svc = OnboardingService(session)
    available = await svc.check_slug_available(slug)
    return CheckSlugResponse(available=available, slug=slug)


@router.post("/onboarding/complete", response_model=OnboardingCompleteResponse)
async def complete_onboarding(
    body: OnboardingCompleteRequest,
    session: AsyncSession = Depends(get_db),
):
    svc = OnboardingService(session)
    result = await svc.complete_onboarding(
        raw_token=body.token,
        password=body.password,
        first_name=body.first_name,
        last_name=body.last_name,
        phone=body.phone,
        org_name=body.org_name,
        org_slug=body.org_slug,
        tier=body.tier,
    )
    return OnboardingCompleteResponse.from_dto(result)
