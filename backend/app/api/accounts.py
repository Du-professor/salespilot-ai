from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field, SecretStr

from app.api.errors import ApiProblem
from app.api.session import check_origin, require_permission, require_principal
from app.auth.sessions import (
    AccountConflictError, AccountManagedExternallyError, AccountNotFoundError,
    Principal, create_org_account, list_org_accounts, reset_org_account_password,
)
from app.contracts.common import ContractModel

router = APIRouter(prefix="/accounts", tags=["accounts"])


class AccountView(ContractModel):
    user_id: str
    username: str
    role: Literal["admin", "sales", "catalog_viewer"]
    can_manage_workspace: bool
    auth_type: Literal["password", "oidc"]
    is_current_user: bool = False


class AccountListResponse(ContractModel):
    accounts: tuple[AccountView, ...]


class CreateAccountRequest(ContractModel):
    username: Annotated[str, Field(strict=True, min_length=2, max_length=64)]
    role: Literal["admin", "sales", "catalog_viewer"] = "sales"
    password: Annotated[SecretStr, Field(min_length=8, max_length=256)]


class ResetPasswordRequest(ContractModel):
    password: Annotated[SecretStr, Field(min_length=8, max_length=256)]


class ResetPasswordResult(ContractModel):
    user_id: str
    username: str
    revoked_sessions: int
    self_reset: bool


def _require_admin(actor: Principal) -> Principal:
    require_permission(actor, "workspace:manage")
    return actor


@router.get("", response_model=AccountListResponse)
def list_accounts(
    request: Request,
    actor: Annotated[Principal, Depends(require_principal)],
) -> AccountListResponse:
    """列出当前组织内的员工账号（仅管理员可用）。"""
    _require_admin(actor)
    rows = list_org_accounts(request.app.state.database, actor.org_id)
    items = tuple(
        AccountView(**row, is_current_user=(row["user_id"] == actor.user_id))
        for row in rows
    )
    return AccountListResponse(accounts=items)


@router.post("", response_model=AccountView, status_code=201, dependencies=[Depends(check_origin)])
def create_account(
    body: CreateAccountRequest,
    request: Request,
    actor: Annotated[Principal, Depends(require_principal)],
) -> AccountView:
    """在本组织内创建新的员工账号（仅管理员可用）。"""
    _require_admin(actor)
    try:
        created = create_org_account(
            request.app.state.database,
            actor=actor,
            username=body.username,
            role=body.role,
            password=body.password.get_secret_value(),
            request_id=request.state.request_id,
        )
    except AccountConflictError:
        raise ApiProblem(409, "account_already_exists", "该员工账号已存在。") from None
    except ValueError as exc:
        raise ApiProblem(422, "invalid_account_input", str(exc)) from None
    return AccountView(**created, is_current_user=False)


@router.post(
    "/{user_id}/reset-password",
    response_model=ResetPasswordResult,
    dependencies=[Depends(check_origin)],
)
def reset_password(
    user_id: str,
    body: ResetPasswordRequest,
    request: Request,
    actor: Annotated[Principal, Depends(require_principal)],
) -> ResetPasswordResult:
    """重置指定员工账号密码并立即注销其全部旧会话（仅管理员可用）。"""
    _require_admin(actor)
    try:
        result = reset_org_account_password(
            request.app.state.database,
            actor=actor,
            target_user_id=user_id,
            new_password=body.password.get_secret_value(),
            request_id=request.state.request_id,
        )
    except AccountNotFoundError:
        raise ApiProblem(404, "account_not_found", "未找到该员工账号。") from None
    except AccountManagedExternallyError:
        raise ApiProblem(409, "oidc_managed_account", "该账号通过企业 OIDC 统一认证，不支持在本地重置密码。") from None
    except ValueError as exc:
        raise ApiProblem(422, "invalid_account_input", str(exc)) from None
    return ResetPasswordResult(
        user_id=result["user_id"],
        username=result["username"],
        revoked_sessions=result["revoked_sessions"],
        self_reset=(result["user_id"] == actor.user_id),
    )
