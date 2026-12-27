"""Administrative catalog and grants, protected by server permissions."""
from datetime import datetime
from uuid import UUID
from fastapi import APIRouter, Cookie, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from apps.backend.api.deps import require_permission
from apps.backend.api.routes.auth import AccountOut, EmailBody, FullName, RoleCode, RoleOut, account_call
from shared.auth.accounts import create_account, reset_password, set_locked
from shared.auth.directory import list_accounts, list_audit, list_staff, list_permissions, set_role_grant
from shared.auth.rbac import role_catalog
router = APIRouter(prefix="/api/admin", tags=["RBAC administration"])

class GrantOut(BaseModel):
    id: str
    roleCode: RoleCode
    grantedAt: str
    expiresAt: str | None
    revokedAt: str | None

class AdminAccountOut(AccountOut):
    roles: list[RoleCode]
    permissions: list[str]
    grants: list[GrantOut]

class AccountsOut(BaseModel):
    accounts: list[AdminAccountOut]

class DirectoryOut(AccountsOut):
    roleCatalog: list[RoleOut]

class RolesOut(BaseModel):
    roles: list[RoleOut]

class PermissionOut(BaseModel):
    code: str
    description: str

class PermissionsOut(BaseModel):
    permissions: list[PermissionOut]

class AuditOut(BaseModel):
    id: int
    actorUserId: str | None
    actorName: str
    actionCode: str
    targetType: str
    targetId: str
    success: bool
    occurredAt: str

class EventsOut(BaseModel):
    events: list[AuditOut]

class StatusOut(BaseModel):
    ok: bool
    email: str

class RoleGrantBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    userId: str = Field(min_length=1, max_length=80)
    roleCode: RoleCode
    granted: bool
    expiresAt: datetime | None = None

class GrantBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roleCode: RoleCode
    expiresAt: datetime | None = None

class CreateBody(EmailBody):
    fullName: FullName
    roleCode: RoleCode

class CreatedOut(AccountsOut):
    id: str
    temporaryPassword: str

class ResetOut(BaseModel):
    temporaryPassword: str

class LockBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    locked: bool

class StaffOut(BaseModel):
    id: str
    fullName: str
    email: str
    accountStatus: str
    roles: list[RoleCode]

def change(token, user_id, code, granted, expiry=None):
    result = set_role_grant(token, user_id, code, granted, expiry)
    errors = {"unauthorized": (401, "Phiên đăng nhập hết hạn"), "forbidden": (403, "Không có quyền cấp role"),
        "missing": (404, "Không tìm thấy tài khoản"), "invalid": (400, "Role không hợp lệ"),
        "expiry": (422, "Thời hạn phải có múi giờ và nằm trong tương lai"),
        "last_admin": (409, "Không thể gỡ hoặc đặt hết hạn quyền quản trị của mình hay quản trị cuối cùng")}
    if result in errors:
        status, message = errors[result]
        raise HTTPException(status, message)
    return {"accounts": list_accounts()}

@router.get("/status", response_model=StatusOut)
def status(session=Depends(require_permission("admin.accounts"))):
    return {"ok": True, "email": session["account"]["email"]}

@router.get("/accounts", response_model=DirectoryOut)
@router.get("/users", response_model=DirectoryOut)
def accounts(_=Depends(require_permission("admin.accounts"))):
    return {"roleCatalog": role_catalog(), "accounts": list_accounts()}

@router.post("/accounts", response_model=CreatedOut, status_code=201)
def create(body: CreateBody, _=Depends(require_permission("admin.accounts")), msa_session: str | None = Cookie(default=None)):
    identity, password = account_call(create_account, msa_session, email=body.email, full_name=body.fullName, role_code=body.roleCode)
    return {"id": identity, "temporaryPassword": password, "accounts": list_accounts()}

@router.put("/accounts/{user_id}/lock", response_model=AccountsOut)
def lock(user_id: UUID, body: LockBody, _=Depends(require_permission("admin.accounts")), msa_session: str | None = Cookie(default=None)):
    account_call(set_locked, msa_session, user_id, body.locked)
    return {"accounts": list_accounts()}

@router.post("/accounts/{user_id}/reset-password", response_model=ResetOut)
def reset(user_id: UUID, _=Depends(require_permission("admin.accounts")), msa_session: str | None = Cookie(default=None)):
    return {"temporaryPassword": account_call(reset_password, msa_session, user_id)}

@router.get("/staff", response_model=list[StaffOut])
def staff(_=Depends(require_permission("staff.directory"))):
    return list_staff()

@router.get("/roles", response_model=RolesOut)
def roles(_=Depends(require_permission("admin.roles"))):
    return {"roles": role_catalog()}

@router.get("/permissions", response_model=PermissionsOut)
def permissions(_=Depends(require_permission("admin.roles"))):
    return {"permissions": list_permissions()}

@router.post("/role-grants", response_model=AccountsOut)
def grants(body: RoleGrantBody, _=Depends(require_permission("admin.roles")), msa_session: str | None = Cookie(default=None)):
    return change(msa_session, body.userId, body.roleCode, body.granted, body.expiresAt)

@router.post("/users/{user_id}/roles", response_model=AccountsOut)
def grant(user_id: str, body: GrantBody, _=Depends(require_permission("admin.roles")), msa_session: str | None = Cookie(default=None)):
    return change(msa_session, user_id, body.roleCode, True, body.expiresAt)

@router.delete("/users/{user_id}/roles/{role_code}", response_model=AccountsOut)
def revoke(user_id: str, role_code: RoleCode, _=Depends(require_permission("admin.roles")), msa_session: str | None = Cookie(default=None)):
    return change(msa_session, user_id, role_code, False)

@router.get("/audit", response_model=EventsOut)
def audit(_=Depends(require_permission("admin.audit"))):
    return {"events": list_audit()}

