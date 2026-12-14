from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, field_validator

from app.api.errors import ApiProblem
from app.auth.captcha import issue_captcha, verify_and_consume_captcha
from app.auth.login_guard import (
    LoginRateLimitedError,
    check_login_allowed,
    clear_account_failures,
    is_captcha_required,
    record_captcha_failure,
    record_login_failure,
    resolve_client_ip,
)
from app.auth.oidc import OidcTokenError
from app.auth.sessions import (
    API_TOKEN_PREFIX, AccountDisabledError, COOKIE_NAME, COOKIE_PATH, USERNAME_PATTERN,
    PortalAccessDeniedError, Principal, authenticate_api_token,
    enrich_principal_with_sales_roles, find_principal, sign_in, sign_out, upsert_oidc_account,
)
from app.contracts.common import ContractModel

router = APIRouter(prefix="/session", tags=["session"])


class LoginRequest(ContractModel):
    username: Annotated[str, Field(strict=True, min_length=1, max_length=64)]
    password: Annotated[str, Field(strict=True, min_length=8, max_length=256)]
    portal: Literal["sales", "admin"] | None = None
    captcha_id: Annotated[str, Field(strict=True, min_length=8, max_length=128)] | None = None
    captcha_answer: Annotated[str, Field(strict=True, min_length=1, max_length=16)] | None = None

    @field_validator("username")
    @classmethod
    def validate_username_format(cls, value: str) -> str:
        clean = value.strip()
        if "\x00" in clean or not USERNAME_PATTERN.fullmatch(clean):
            raise ValueError("账号格式不正确。")
        return clean

    @field_validator("password")
    @classmethod
    def validate_password_characters(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("密码包含非法字符。")
        return value

    @field_validator("captcha_id", "captcha_answer")
    @classmethod
    def validate_captcha_characters(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("验证码包含非法字符。")
        return value


class CaptchaRequest(ContractModel):
    portal: Literal["sales", "admin"] | None = None


class CaptchaView(ContractModel):
    captcha_id: str
    image_data_uri: str
    expires_in: int


class SessionUser(ContractModel):
    org_id: str
    user_id: str
    username: str
    role: str
    can_manage_workspace: bool
    groups: tuple[str, ...] = ()
    sales_roles: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    max_access_level: str = "standard"
    auth_source: str = "session"


class AuthConfigView(ContractModel):
    demo_login_enabled: bool
    oidc_enabled: bool
    oidc_issuer: str | None = None
    oidc_audience: str | None = None


def _session_user(actor: Principal) -> SessionUser:
    return SessionUser(
        org_id=actor.org_id, user_id=actor.user_id, username=actor.username, role=actor.role,
        can_manage_workspace=actor.allows("workspace:manage"),
        groups=actor.groups,
        sales_roles=actor.sales_roles,
        permissions=actor.effective_permissions(),
        max_access_level="confidential" if actor.allows("workspace:manage") else actor.max_access_level,
        auth_source=actor.auth_source,
    )


def check_origin(request: Request) -> None:
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        raw_token = auth_header[7:].strip()
        if raw_token.startswith(API_TOKEN_PREFIX):
            # Bearer PAT 请求不依赖浏览器 Cookie，天然免疫 CSRF；放行客户端或脚本调用
            return
    origin = request.headers.get("origin")
    if origin is not None and origin not in request.app.state.settings.web_origins:
        raise ApiProblem(403, "origin_not_allowed", "请求来源无法访问此工作区。")


def require_principal(request: Request) -> Principal:
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        raw_token = auth_header[7:].strip()
        if raw_token.startswith(API_TOKEN_PREFIX):
            try:
                actor = authenticate_api_token(request.app.state.database, raw_token)
            except AccountDisabledError as exc:
                raise ApiProblem(403, "account_disabled", str(exc)) from None
            if actor is None:
                raise ApiProblem(401, "invalid_api_token", "API 访问令牌无效、已吊销或已过期。")
            return actor
        verifier = getattr(request.app.state, "oidc_verifier", None)
        if verifier is None:
            raise ApiProblem(401, "oidc_not_configured", "当前服务端未启用 OIDC 令牌认证。")
        try:
            actor = verifier.verify(raw_token)
        except OidcTokenError:
            raise ApiProblem(401, "invalid_oidc_token", "OIDC 访问令牌无效或已过期。") from None
        upsert_oidc_account(request.app.state.database, actor)
        with request.app.state.database.connect() as connection:
            return enrich_principal_with_sales_roles(connection, actor)
    token = request.cookies.get(COOKIE_NAME)
    actor = find_principal(request.app.state.database, token) if token else None
    if actor is None:
        raise ApiProblem(401, "authentication_required", "请登录 SalesPilot AI。")
    return actor


def require_permission(actor: Principal, action: str) -> None:
    if not actor.allows(action):
        raise ApiProblem(403, "permission_denied", "当前账号没有此操作权限。")


@router.post("/captcha", response_model=CaptchaView, dependencies=[Depends(check_origin)])
def create_login_captcha(request: Request, body: CaptchaRequest | None = None) -> CaptchaView:
    settings = request.app.state.settings
    client_ip = resolve_client_ip(request, trust_proxy_headers=settings.trust_proxy_headers)
    portal = body.portal if body is not None else None
    challenge = issue_captcha(
        request.app.state.database,
        client_ip=client_ip,
        portal=portal,
        ttl_seconds=settings.login_captcha_ttl_seconds,
    )
    return CaptchaView(
        captcha_id=challenge.captcha_id,
        image_data_uri=challenge.image_data_uri,
        expires_in=challenge.expires_in,
    )


@router.post("", response_model=SessionUser, dependencies=[Depends(check_origin)])
def create_session(body: LoginRequest, request: Request, response: Response) -> SessionUser:
    settings = request.app.state.settings
    database = request.app.state.database
    client_ip = resolve_client_ip(request, trust_proxy_headers=settings.trust_proxy_headers)

    try:
        check_login_allowed(
            database,
            client_ip=client_ip,
            username=body.username,
            portal=body.portal,
        )
    except LoginRateLimitedError as exc:
        raise ApiProblem(
            429,
            exc.code,
            exc.message,
            headers={"Retry-After": str(exc.retry_after)},
        ) from None

    if is_captcha_required(
        database,
        client_ip=client_ip,
        username=body.username,
        portal=body.portal,
        settings=settings,
    ):
        if not body.captcha_id or not body.captcha_answer:
            record_captcha_failure(
                database,
                client_ip=client_ip,
                username=body.username,
                portal=body.portal,
                request_id=request.state.request_id,
                reason="captcha_required",
            )
            raise ApiProblem(
                400,
                "captcha_required",
                "连续失败次数较多，请输入动态验证码。",
                headers={"X-Captcha-Required": "true"},
            )
        if not verify_and_consume_captcha(
            database,
            captcha_id=body.captcha_id,
            answer=body.captcha_answer,
            client_ip=client_ip,
            portal=body.portal,
        ):
            record_captcha_failure(
                database,
                client_ip=client_ip,
                username=body.username,
                portal=body.portal,
                request_id=request.state.request_id,
                reason="captcha_invalid",
            )
            raise ApiProblem(
                400,
                "captcha_invalid",
                "动态验证码错误或已过期，请重新输入。",
                headers={"X-Captcha-Required": "true"},
            )

    try:
        match = sign_in(
            database, body.username, body.password,
            settings.session_seconds, request.cookies.get(COOKIE_NAME), request.state.request_id,
            portal=body.portal,
        )
    except AccountDisabledError as exc:
        raise ApiProblem(403, "account_disabled", str(exc)) from None
    except PortalAccessDeniedError as exc:
        outcome = record_login_failure(
            database,
            client_ip=client_ip,
            username=body.username,
            portal=body.portal,
            settings=settings,
            request_id=request.state.request_id,
            reason=exc.code,
        )
        if outcome.rate_limit is not None:
            raise ApiProblem(
                429,
                outcome.rate_limit.code,
                outcome.rate_limit.message,
                headers={"Retry-After": str(outcome.rate_limit.retry_after)},
            ) from None
        raise ApiProblem(
            403,
            exc.code,
            exc.message,
            headers={"X-Captcha-Required": "true"} if outcome.captcha_required else None,
        ) from None

    if match is None:
        outcome = record_login_failure(
            database,
            client_ip=client_ip,
            username=body.username,
            portal=body.portal,
            settings=settings,
            request_id=request.state.request_id,
            reason="invalid_credentials",
        )
        if outcome.rate_limit is not None:
            raise ApiProblem(
                429,
                outcome.rate_limit.code,
                outcome.rate_limit.message,
                headers={"Retry-After": str(outcome.rate_limit.retry_after)},
            ) from None
        raise ApiProblem(
            401,
            "invalid_credentials",
            "账号或密码不正确。",
            headers={"X-Captcha-Required": "true"} if outcome.captcha_required else None,
        )

    clear_account_failures(database, username=body.username, portal=body.portal)
    actor, token = match
    response.set_cookie(
        COOKIE_NAME, token, max_age=settings.session_seconds, path=COOKIE_PATH,
        httponly=True, secure=settings.secure_cookie, samesite="lax",
    )
    return _session_user(actor)


@router.get("/auth-config", response_model=AuthConfigView)
def read_auth_config(request: Request) -> AuthConfigView:
    settings = request.app.state.settings
    verifier = getattr(request.app.state, "oidc_verifier", None)
    demo_enabled = bool(settings.demo_password_a or settings.demo_password_b)
    return AuthConfigView(
        demo_login_enabled=demo_enabled,
        oidc_enabled=verifier is not None,
        oidc_issuer=verifier.issuer if verifier is not None else None,
        oidc_audience=verifier.audience if verifier is not None else None,
    )


@router.get("", response_model=SessionUser)
def read_session(actor: Annotated[Principal, Depends(require_principal)]) -> SessionUser:
    return _session_user(actor)


@router.delete("", status_code=204, dependencies=[Depends(check_origin)])
def end_session(request: Request, actor: Annotated[Principal, Depends(require_principal)]) -> Response:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        sign_out(
            request.app.state.database, actor, token, request.state.request_id,
        )
    response = Response(status_code=204)
    response.delete_cookie(
        COOKIE_NAME, path=COOKIE_PATH, httponly=True,
        secure=request.app.state.settings.secure_cookie, samesite="lax",
    )
    return response
