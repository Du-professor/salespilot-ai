from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import Field, StringConstraints

from app.api.errors import ApiProblem
from app.api.session import check_origin, require_principal
from app.auth.sessions import (
    ApiTokenLimitExceededError,
    ApiTokenNotFoundError,
    Principal,
    create_api_token,
    list_api_tokens,
    revoke_api_token,
)
from app.contracts.common import ContractModel, Identifier

router = APIRouter(prefix="/api-tokens", tags=["api-tokens"])
Actor = Annotated[Principal, Depends(require_principal)]


class ApiTokenCreateRequest(ContractModel):
    name: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=64)]
    expires_in_days: Annotated[int, Field(ge=1, le=3650)] | None = 90


class ApiTokenView(ContractModel):
    token_id: str
    name: str
    token_prefix: str
    created_at: str
    expires_at: str | None = None
    last_used_at: str | None = None
    revoked_at: str | None = None
    active: bool = True


class ApiTokenCreatedView(ApiTokenView):
    token: str


@router.get("", response_model=list[ApiTokenView])
def get_api_tokens(request: Request, actor: Actor) -> list[ApiTokenView]:
    """列出当前账号的个人 API 访问令牌（仅返回前缀与元数据）。"""
    rows = list_api_tokens(request.app.state.database, actor=actor)
    return [ApiTokenView(**row) for row in rows]


@router.post("", response_model=ApiTokenCreatedView, status_code=201, dependencies=[Depends(check_origin)])
def post_api_token(
    body: ApiTokenCreateRequest,
    request: Request,
    actor: Actor,
) -> ApiTokenCreatedView:
    """为当前账号签发一枚个人 API 访问令牌（sp_pat_...），仅本次返回明文。"""
    try:
        created = create_api_token(
            request.app.state.database,
            actor=actor,
            name=body.name,
            expires_in_days=body.expires_in_days,
            request_id=request.state.request_id,
        )
    except ApiTokenLimitExceededError as exc:
        raise ApiProblem(409, "api_token_limit_exceeded", str(exc)) from None
    except ValueError as exc:
        raise ApiProblem(422, "invalid_api_token_request", str(exc)) from None
    return ApiTokenCreatedView(**created)


@router.delete("/{token_id}", status_code=204, dependencies=[Depends(check_origin)])
def delete_api_token(token_id: Identifier, request: Request, actor: Actor) -> None:
    """吊销当前账号名下的指定 API 访问令牌。"""
    try:
        revoke_api_token(
            request.app.state.database,
            actor=actor,
            token_id=token_id,
            request_id=request.state.request_id,
        )
    except ApiTokenNotFoundError:
        raise ApiProblem(404, "api_token_not_found", "找不到指定的 API 访问令牌。") from None
