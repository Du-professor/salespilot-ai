import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.auth.kb_guard import ACCESS_LEVEL_RANK, normalize_access_level, sync_org_casbin_rules
from app.infrastructure.sqlite import DEMO_ORG, Database, record_audit

COOKIE_NAME = "salespilot_session"
COOKIE_PATH = "/api/v1"
ITERATIONS = 600_000
DUMMY_HASH = f"{'0' * 32}:{'0' * 64}"
VALID_ROLES = frozenset({"admin", "sales", "catalog_viewer"})
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$")
API_TOKEN_PREFIX = "sp_pat_"
MAX_ACTIVE_API_TOKENS_PER_USER = 20


class PortalAccessDeniedError(Exception):
    """登录入口与账号角色不匹配异常。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class AccountConflictError(Exception):
    """员工账号已存在异常。"""


class AccountNotFoundError(Exception):
    """目标员工账号不存在异常。"""


class AccountManagedExternallyError(Exception):
    """外部 OIDC 托管账号不支持本地重置密码异常。"""


class AccountDisabledError(Exception):
    """员工账号已被停用异常。"""


class AccountSelfModificationError(Exception):
    """管理员尝试停用/删除/降权自身当前账号异常。"""


class ApiTokenNotFoundError(Exception):
    """目标 API 访问令牌不存在异常。"""


class ApiTokenLimitExceededError(Exception):
    """当前账号有效 API 访问令牌数量已达上限异常。"""


@dataclass(frozen=True)
class Principal:
    org_id: str
    user_id: str
    username: str
    role: str
    groups: tuple[str, ...] = ()
    auth_source: str = "session"
    sales_roles: tuple[str, ...] = ()
    explicit_permissions: frozenset[str] | None = None
    max_access_level: str = "standard"

    def effective_permissions(self) -> tuple[str, ...]:
        if not self.org_id:
            return ()
        if self.role == "admin" or (self.org_id == DEMO_ORG and self.role == "sales" and self.user_id == "sales-a"):
            return (
                "workspace:manage",
                "catalog:read",
                "selection:run",
                "history:read",
                "report:read",
                "manual:download",
                "training:use",
            )
        if self.explicit_permissions is not None:
            return tuple(sorted(self.explicit_permissions))
        defaults = {
            "sales": (
                "catalog:read",
                "selection:run",
                "history:read",
                "report:read",
                "manual:download",
                "training:use",
            ),
            "catalog_viewer": ("catalog:read", "manual:download"),
        }
        return defaults.get(self.role, ())

    def allows(self, action: str) -> bool:
        if not self.org_id:
            return False
        if action == "workspace:manage":
            if self.role == "admin":
                return True
            return self.org_id == DEMO_ORG and self.role == "sales" and self.user_id == "sales-a"
        if self.role == "admin" or (self.org_id == DEMO_ORG and self.role == "sales" and self.user_id == "sales-a"):
            return action in set(self.effective_permissions())
        if self.explicit_permissions is not None:
            return action in self.explicit_permissions
        return action in set(self.effective_permissions())


def _parse_role_permissions(raw_json: str | None) -> dict[str, bool]:
    if not raw_json:
        return {}
    try:
        parsed = json.loads(raw_json)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def enrich_principal_with_sales_roles(connection, principal: Principal) -> Principal:
    """加载账号绑定的销售业务角色，同步合并数据授权组（groups）、细粒度功能权限与最高密级。"""
    rows = connection.execute(
        """SELECT sr.role_key, sr.permissions_json, sr.max_access_level
        FROM account_sales_roles AS asr
        JOIN sales_roles AS sr
            ON sr.org_id = asr.org_id AND sr.role_key = asr.role_key
        WHERE asr.org_id = ? AND asr.user_id = ?
        ORDER BY sr.role_key""",
        (principal.org_id, principal.user_id),
    ).fetchall()
    if not rows:
        if principal.allows("workspace:manage") and principal.max_access_level != "confidential":
            return Principal(
                org_id=principal.org_id,
                user_id=principal.user_id,
                username=principal.username,
                role=principal.role,
                groups=principal.groups,
                auth_source=principal.auth_source,
                sales_roles=principal.sales_roles,
                explicit_permissions=principal.explicit_permissions,
                max_access_level="confidential",
            )
        return principal
    role_keys = tuple(row["role_key"] for row in rows)
    merged_groups = tuple(dict.fromkeys([*principal.groups, *role_keys]))
    best_rank = 1
    best_level = "standard"
    for row in rows:
        lvl = normalize_access_level(row["max_access_level"])
        rank = ACCESS_LEVEL_RANK[lvl]
        if rank > best_rank:
            best_rank = rank
            best_level = lvl
    if principal.allows("workspace:manage"):
        return Principal(
            org_id=principal.org_id,
            user_id=principal.user_id,
            username=principal.username,
            role=principal.role,
            groups=merged_groups,
            auth_source=principal.auth_source,
            sales_roles=role_keys,
            explicit_permissions=None,
            max_access_level="confidential",
        )
    perms: set[str] = {"catalog:read"}
    mapping = (
        ("can_use_selection", "selection:run"),
        ("can_view_history", "history:read"),
        ("can_export_reports", "report:read"),
        ("can_download_manuals", "manual:download"),
        ("can_use_training", "training:use"),
    )
    for row in rows:
        data = _parse_role_permissions(row["permissions_json"])
        for flag, perm_name in mapping:
            if data.get(flag, True):
                perms.add(perm_name)
    return Principal(
        org_id=principal.org_id,
        user_id=principal.user_id,
        username=principal.username,
        role=principal.role,
        groups=merged_groups,
        auth_source=principal.auth_source,
        sales_roles=role_keys,
        explicit_permissions=frozenset(perms),
        max_access_level=best_level,
    )


def _password_hash(password: str, salt: bytes) -> str:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"{salt.hex()}:{digest.hex()}"


def _matches_password(password: str, stored: str) -> bool:
    if ":" not in stored:
        salt = bytes.fromhex("0" * 32)
        secrets.compare_digest(_password_hash(password, salt), DUMMY_HASH)
        return False
    salt, _ = stored.split(":", 1)
    return secrets.compare_digest(_password_hash(password, bytes.fromhex(salt)), stored)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _validate_password(password: str) -> None:
    if not 8 <= len(password) <= 256:
        raise ValueError("密码长度必须为 8 到 256 个字符。")


def _validate_username(username: str) -> str:
    clean = username.strip()
    if not USERNAME_PATTERN.fullmatch(clean):
        raise ValueError("账号须以字母或数字开头，长度 2–64 位，仅支持字母、数字、点、下划线和短横线。")
    return clean


def _account_view(row, sales_roles: tuple[str, ...] = ()) -> dict[str, object]:
    org_id = row["org_id"]
    user_id = row["user_id"]
    username = row["username"]
    role = row["role"]
    disabled = bool(row["disabled"]) if "disabled" in row.keys() else False
    return {
        "user_id": user_id,
        "username": username,
        "role": role,
        "can_manage_workspace": Principal(org_id, user_id, username, role).allows("workspace:manage"),
        "auth_type": "oidc" if row["password_hash"] == "!oidc" else "password",
        "sales_roles": sales_roles,
        "disabled": disabled,
    }


def seed_demo_account(
    database: Database,
    username: str,
    password: str,
    *,
    role: str = "sales",
) -> None:
    if role not in VALID_ROLES:
        raise ValueError(f"Unsupported role: {role}")
    _validate_password(password)
    with database.connect() as connection:
        connection.execute(
            "DELETE FROM login_attempts WHERE scope = 'account' AND subject_key = ?",
            (username.strip().lower(),),
        )
        account = connection.execute(
            "SELECT role, password_hash FROM accounts WHERE org_id = ? AND user_id = ?",
            (DEMO_ORG, username),
        ).fetchone()
        if account and account["role"] == role and _matches_password(password, account["password_hash"]):
            return
        password_hash = (
            account["password_hash"]
            if account and _matches_password(password, account["password_hash"])
            else _password_hash(password, secrets.token_bytes(16))
        )
        connection.execute(
            """
            INSERT INTO accounts (org_id, user_id, username, role, password_hash)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (org_id, user_id) DO UPDATE SET
                role = excluded.role,
                password_hash = excluded.password_hash
            """,
            (DEMO_ORG, username, username, role, password_hash),
        )
        connection.execute(
            "DELETE FROM sessions WHERE org_id = ? AND user_id = ?", (DEMO_ORG, username)
        )


def sign_in(
    database: Database,
    username: str,
    password: str,
    session_seconds: int,
    previous_token: str | None,
    request_id: str,
    *,
    org_id: str | None = None,
    portal: str | None = None,
) -> tuple[Principal, str] | None:
    with database.connect() as connection:
        if org_id:
            account = connection.execute(
                "SELECT * FROM accounts WHERE org_id = ? AND username = ?", (org_id, username)
            ).fetchone()
        else:
            account = connection.execute(
                """SELECT * FROM accounts WHERE username = ?
                ORDER BY CASE WHEN org_id = ? THEN 0 ELSE 1 END LIMIT 1""",
                (username, DEMO_ORG),
            ).fetchone()
        stored = account["password_hash"] if account else DUMMY_HASH
        if not _matches_password(password, stored) or account is None:
            return None
        if "disabled" in account.keys() and int(account["disabled"] or 0) != 0:
            record_audit(
                connection, org_id=account["org_id"], user_id=account["user_id"],
                action="session_disabled_rejected", object_id=portal or "sales", request_id=request_id,
            )
            raise AccountDisabledError("该账号已被停用，请联系系统管理员。")
        principal = Principal(
            account["org_id"], account["user_id"], account["username"], account["role"]
        )
        # 严格校验登录入口与角色是否匹配，避免管理员/销售混用入口
        if portal == "admin" and not principal.allows("workspace:manage"):
            record_audit(
                connection, org_id=principal.org_id, user_id=principal.user_id,
                action="session_portal_rejected", object_id="admin", request_id=request_id,
            )
            raise PortalAccessDeniedError("admin_portal_required", "该账号无后台管理权限，请前往销售登录界面登录。")
        if portal == "sales" and principal.allows("workspace:manage"):
            record_audit(
                connection, org_id=principal.org_id, user_id=principal.user_id,
                action="session_portal_rejected", object_id="sales", request_id=request_id,
            )
            raise PortalAccessDeniedError(
                "sales_portal_forbidden_for_admin",
                "管理员账号不能从销售端登录，请前往后台管理员登录界面登录。",
            )
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        if previous_token:
            connection.execute(
                "DELETE FROM sessions WHERE token_hash = ?", (_token_hash(previous_token),)
            )
        connection.execute(
            "INSERT INTO sessions (token_hash, org_id, user_id, expires_at) VALUES (?, ?, ?, ?)",
            (_token_hash(token), principal.org_id, principal.user_id, now + session_seconds),
        )
        record_audit(
            connection, org_id=principal.org_id, user_id=principal.user_id,
            action="session_created", request_id=request_id,
        )
        enriched = enrich_principal_with_sales_roles(connection, principal)
        return enriched, token


def find_principal(database: Database, token: str) -> Principal | None:
    with database.connect() as connection:
        account = connection.execute(
            """
            SELECT a.org_id, a.user_id, a.username, a.role FROM sessions AS s
            JOIN accounts AS a ON a.org_id = s.org_id AND a.user_id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ? AND COALESCE(a.disabled, 0) = 0
            """,
            (_token_hash(token), int(time.time())),
        ).fetchone()
        if not account:
            return None
        return enrich_principal_with_sales_roles(connection, Principal(**dict(account)))


def sign_out(database: Database, actor: Principal, token: str, request_id: str) -> None:
    with database.connect() as connection:
        connection.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
        record_audit(
            connection, org_id=actor.org_id, user_id=actor.user_id,
            action="session_ended", request_id=request_id,
        )


def upsert_oidc_account(database: Database, principal: Principal) -> None:
    """Ensure external OIDC principals have a shadow row in accounts so conversation FKs remain valid."""
    role = principal.role if principal.role in VALID_ROLES else "sales"
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """INSERT INTO accounts (org_id, user_id, username, role, password_hash)
            VALUES (?, ?, ?, ?, '!oidc')
            ON CONFLICT (org_id, user_id) DO UPDATE SET
                username = excluded.username,
                role = excluded.role""",
            (principal.org_id, principal.user_id, principal.username, role),
        )


def list_org_accounts(database: Database, org_id: str) -> list[dict[str, object]]:
    """查询指定组织内的全部账号视图（绝不返回密码哈希，包含绑定销售角色）。"""
    with database.connect() as connection:
        rows = connection.execute(
            "SELECT org_id, user_id, username, role, password_hash, disabled FROM accounts WHERE org_id = ?",
            (org_id,),
        ).fetchall()
        role_rows = connection.execute(
            "SELECT user_id, role_key FROM account_sales_roles WHERE org_id = ? ORDER BY role_key",
            (org_id,),
        ).fetchall()
    roles_by_user: dict[str, list[str]] = {}
    for item in role_rows:
        roles_by_user.setdefault(item["user_id"], []).append(item["role_key"])
    items = [_account_view(row, tuple(roles_by_user.get(row["user_id"], ()))) for row in rows]
    items.sort(key=lambda item: (0 if item["can_manage_workspace"] else 1, str(item["username"]).lower()))
    return items


def _validate_org_sales_roles(connection, org_id: str, role_keys: tuple[str, ...]) -> tuple[str, ...]:
    deduped = tuple(dict.fromkeys(key.strip() for key in role_keys if key.strip()))
    if not deduped:
        return ()
    placeholders = ", ".join("?" for _ in deduped)
    existing = {
        row["role_key"]
        for row in connection.execute(
            f"SELECT role_key FROM sales_roles WHERE org_id = ? AND role_key IN ({placeholders})",
            (org_id, *deduped),
        ).fetchall()
    }
    missing = [key for key in deduped if key not in existing]
    if missing:
        raise ValueError(f"销售业务角色不存在：{', '.join(missing)}")
    return deduped


def create_org_account(
    database: Database,
    *,
    actor: Principal,
    username: str,
    role: str,
    password: str,
    request_id: str,
    sales_roles: tuple[str, ...] = (),
) -> dict[str, object]:
    """在本组织内创建新员工账号并记录审计日志。"""
    clean_username = _validate_username(username)
    if role not in VALID_ROLES:
        raise ValueError("不支持的账号角色。")
    _validate_password(password)
    user_id = clean_username.lower()
    password_hash = _password_hash(password, secrets.token_bytes(16))

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        validated_roles = _validate_org_sales_roles(connection, actor.org_id, sales_roles)
        duplicate = connection.execute(
            "SELECT 1 FROM accounts WHERE org_id = ? AND (lower(user_id) = ? OR lower(username) = ?)",
            (actor.org_id, user_id, clean_username.lower()),
        ).fetchone()
        if duplicate is not None:
            raise AccountConflictError(user_id)
        connection.execute(
            """
            INSERT INTO accounts (org_id, user_id, username, role, password_hash)
            VALUES (?, ?, ?, ?, ?)
            """,
            (actor.org_id, user_id, clean_username, role, password_hash),
        )
        if validated_roles:
            now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            connection.executemany(
                "INSERT INTO account_sales_roles (org_id, user_id, role_key, created_at) VALUES (?, ?, ?, ?)",
                [(actor.org_id, user_id, rk, now_iso) for rk in validated_roles],
            )
        sync_org_casbin_rules(connection, actor.org_id)
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="account_created",
            object_id=user_id,
            request_id=request_id,
            versions_json=json.dumps({"role": role, "sales_roles": list(validated_roles)}),
        )
        created = connection.execute(
            "SELECT org_id, user_id, username, role, password_hash FROM accounts WHERE org_id = ? AND user_id = ?",
            (actor.org_id, user_id),
        ).fetchone()
    return _account_view(created, validated_roles)


def set_account_sales_roles(
    database: Database,
    *,
    actor: Principal,
    target_user_id: str,
    sales_roles: tuple[str, ...],
    request_id: str,
) -> dict[str, object]:
    """为指定员工绑定销售业务角色并写入审计日志。"""
    normalized_id = target_user_id.strip()
    if not normalized_id:
        raise AccountNotFoundError(target_user_id)
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT org_id, user_id, username, role, password_hash FROM accounts WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        ).fetchone()
        if row is None:
            raise AccountNotFoundError(normalized_id)
        validated_roles = _validate_org_sales_roles(connection, actor.org_id, sales_roles)
        connection.execute(
            "DELETE FROM account_sales_roles WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        if validated_roles:
            now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            connection.executemany(
                "INSERT INTO account_sales_roles (org_id, user_id, role_key, created_at) VALUES (?, ?, ?, ?)",
                [(actor.org_id, normalized_id, rk, now_iso) for rk in validated_roles],
            )
        sync_org_casbin_rules(connection, actor.org_id)
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="account_sales_roles_updated",
            object_id=normalized_id,
            request_id=request_id,
            versions_json=json.dumps({"sales_roles": list(validated_roles)}),
        )
    return _account_view(row, validated_roles)


def reset_org_account_password(
    database: Database,
    *,
    actor: Principal,
    target_user_id: str,
    new_password: str,
    request_id: str,
) -> dict[str, object]:
    """重置指定员工密码，同步吊销其全部历史会话并写入审计日志。"""
    _validate_password(new_password)
    normalized_id = target_user_id.strip()
    if not normalized_id:
        raise AccountNotFoundError(target_user_id)
    new_hash = _password_hash(new_password, secrets.token_bytes(16))

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT org_id, user_id, username, role, password_hash FROM accounts WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        ).fetchone()
        if row is None:
            raise AccountNotFoundError(normalized_id)
        if row["password_hash"] == "!oidc":
            raise AccountManagedExternallyError(normalized_id)
        connection.execute(
            "UPDATE accounts SET password_hash = ? WHERE org_id = ? AND user_id = ?",
            (new_hash, actor.org_id, normalized_id),
        )
        revoked = connection.execute(
            "DELETE FROM sessions WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        ).rowcount
        connection.execute(
            "UPDATE api_tokens SET revoked_at = ? WHERE org_id = ? AND user_id = ? AND revoked_at IS NULL",
            (datetime.now(UTC).isoformat(), actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM login_attempts WHERE scope = 'account' AND subject_key IN (?, ?)",
            (row["user_id"].lower(), row["username"].lower()),
        )
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="account_password_reset",
            object_id=normalized_id,
            request_id=request_id,
            versions_json=json.dumps({"revoked_sessions": int(revoked or 0)}),
        )
    return {
        "user_id": row["user_id"],
        "username": row["username"],
        "role": row["role"],
        "revoked_sessions": int(revoked or 0),
    }


def update_org_account(
    database: Database,
    *,
    actor: Principal,
    target_user_id: str,
    role: str | None = None,
    disabled: bool | None = None,
    request_id: str,
) -> dict[str, object]:
    """更新指定员工账号的基础角色或启用/停用状态（不允许修改当前登录管理员自身）。"""
    normalized_id = target_user_id.strip()
    if not normalized_id:
        raise AccountNotFoundError(target_user_id)
    if role is not None and role not in VALID_ROLES:
        raise ValueError(f"Unsupported role: {role}")
    if role is None and disabled is None:
        raise ValueError("请至少提供需要更新的角色或停用状态。")

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT org_id, user_id, username, role, password_hash, disabled FROM accounts WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        ).fetchone()
        if row is None:
            raise AccountNotFoundError(normalized_id)
        if row["user_id"] == actor.user_id:
            if disabled is True:
                raise AccountSelfModificationError("不能停用当前正在使用的管理员账号。")
            if role is not None and role != row["role"]:
                raise AccountSelfModificationError("不能更改当前正在使用的管理员账号角色。")
        next_role = role if role is not None else row["role"]
        current_disabled = bool(row["disabled"]) if "disabled" in row.keys() else False
        next_disabled = bool(disabled) if disabled is not None else current_disabled
        connection.execute(
            "UPDATE accounts SET role = ?, disabled = ? WHERE org_id = ? AND user_id = ?",
            (next_role, 1 if next_disabled else 0, actor.org_id, normalized_id),
        )
        revoked = 0
        if next_disabled or next_role != row["role"]:
            revoked = connection.execute(
                "DELETE FROM sessions WHERE org_id = ? AND user_id = ?",
                (actor.org_id, normalized_id),
            ).rowcount or 0
            connection.execute(
                "UPDATE api_tokens SET revoked_at = ? WHERE org_id = ? AND user_id = ? AND revoked_at IS NULL",
                (datetime.now(UTC).isoformat(), actor.org_id, normalized_id),
            )
        sync_org_casbin_rules(connection, actor.org_id)
        updated = connection.execute(
            "SELECT org_id, user_id, username, role, password_hash, disabled FROM accounts WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        ).fetchone()
        role_rows = connection.execute(
            "SELECT role_key FROM account_sales_roles WHERE org_id = ? AND user_id = ? ORDER BY role_key",
            (actor.org_id, normalized_id),
        ).fetchall()
        sales_roles = tuple(item["role_key"] for item in role_rows)
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="account_updated",
            object_id=normalized_id,
            request_id=request_id,
            versions_json=json.dumps({
                "role": next_role,
                "disabled": next_disabled,
                "revoked_sessions": int(revoked),
            }),
        )
    return _account_view(updated, sales_roles)


def delete_org_account(
    database: Database,
    *,
    actor: Principal,
    target_user_id: str,
    request_id: str,
) -> dict[str, object]:
    """彻底删除指定员工账号并级联清理会话与个人数据（禁止删除当前管理员自身）。"""
    normalized_id = target_user_id.strip()
    if not normalized_id:
        raise AccountNotFoundError(target_user_id)
    if normalized_id == actor.user_id:
        raise AccountSelfModificationError("不能删除当前正在使用的管理员账号。")

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT org_id, user_id, username, role FROM accounts WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        ).fetchone()
        if row is None:
            raise AccountNotFoundError(normalized_id)
        if row["user_id"] == actor.user_id:
            raise AccountSelfModificationError("不能删除当前正在使用的管理员账号。")
        connection.execute(
            "DELETE FROM sessions WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM api_tokens WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM account_sales_roles WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM user_preferences WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM training_course_progress WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM training_quiz_attempts WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            """DELETE FROM training_spar_turns
               WHERE org_id = ? AND session_id IN (
                   SELECT session_id FROM training_spar_sessions WHERE org_id = ? AND user_id = ?
               )""",
            (actor.org_id, actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM training_spar_sessions WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM rag_chat_attachments WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM rag_conversation_settings WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM rag_recommendation_turns WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM library_kb_grants WHERE org_id = ? AND subject_type = 'user' AND subject_id = ?",
            (actor.org_id, normalized_id),
        )
        connection.execute(
            "DELETE FROM login_attempts WHERE scope = 'account' AND subject_key IN (?, ?)",
            (row["user_id"].lower(), row["username"].lower()),
        )
        connection.execute(
            "DELETE FROM accounts WHERE org_id = ? AND user_id = ?",
            (actor.org_id, normalized_id),
        )
        sync_org_casbin_rules(connection, actor.org_id)
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="account_deleted",
            object_id=normalized_id,
            request_id=request_id,
            versions_json=json.dumps({"username": row["username"], "role": row["role"]}),
        )
    return {"user_id": row["user_id"], "username": row["username"]}


def _api_token_active(row, now_dt: datetime) -> bool:
    if row["revoked_at"]:
        return False
    expires_at = row["expires_at"]
    if not expires_at:
        return True
    try:
        return datetime.fromisoformat(expires_at) > now_dt
    except ValueError:
        return False


def create_api_token(
    database: Database,
    *,
    actor: Principal,
    name: str,
    expires_in_days: int | None,
    request_id: str,
) -> dict[str, object]:
    """为当前账号签发一枚个人访问令牌（仅本次返回明文，落库仅存 SHA-256 哈希）。"""
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 64:
        raise ValueError("令牌名称长度须在 1 到 64 个字符之间。")
    now_dt = datetime.now(UTC)
    created_at = now_dt.isoformat()
    expires_at = (now_dt + timedelta(days=expires_in_days)).isoformat() if expires_in_days is not None else None
    token_id = f"pat-{uuid4().hex[:16]}"
    raw_token = f"{API_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
    token_prefix = raw_token[:15]
    token_digest = _token_hash(raw_token)

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT expires_at, revoked_at FROM api_tokens WHERE org_id = ? AND user_id = ? AND revoked_at IS NULL",
            (actor.org_id, actor.user_id),
        ).fetchall()
        active_count = sum(1 for row in existing if _api_token_active(row, now_dt))
        if active_count >= MAX_ACTIVE_API_TOKENS_PER_USER:
            raise ApiTokenLimitExceededError(
                f"每位用户最多保留 {MAX_ACTIVE_API_TOKENS_PER_USER} 个有效 API 访问令牌，请先吊销旧令牌。"
            )
        connection.execute(
            """INSERT INTO api_tokens
            (org_id, token_id, user_id, name, token_prefix, token_hash, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (actor.org_id, token_id, actor.user_id, clean_name, token_prefix, token_digest, created_at, expires_at),
        )
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="api_token_created",
            object_id=token_id,
            request_id=request_id,
            versions_json=json.dumps({"name": clean_name, "expires_at": expires_at}),
        )
    return {
        "token_id": token_id,
        "name": clean_name,
        "token_prefix": token_prefix,
        "created_at": created_at,
        "expires_at": expires_at,
        "last_used_at": None,
        "revoked_at": None,
        "active": True,
        "token": raw_token,
    }


def list_api_tokens(database: Database, *, actor: Principal) -> list[dict[str, object]]:
    """查询当前账号的 API 访问令牌列表（绝不返回明文或哈希）。"""
    now_dt = datetime.now(UTC)
    with database.connect() as connection:
        rows = connection.execute(
            """SELECT token_id, name, token_prefix, created_at, expires_at, last_used_at, revoked_at
            FROM api_tokens
            WHERE org_id = ? AND user_id = ?
            ORDER BY created_at DESC""",
            (actor.org_id, actor.user_id),
        ).fetchall()
    return [
        {
            "token_id": row["token_id"],
            "name": row["name"],
            "token_prefix": row["token_prefix"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "last_used_at": row["last_used_at"],
            "revoked_at": row["revoked_at"],
            "active": _api_token_active(row, now_dt),
        }
        for row in rows
    ]


def revoke_api_token(
    database: Database,
    *,
    actor: Principal,
    token_id: str,
    request_id: str,
) -> None:
    """吊销当前账号名下的指定 API 访问令牌。"""
    clean_id = token_id.strip()
    if not clean_id:
        raise ApiTokenNotFoundError(token_id)
    now_iso = datetime.now(UTC).isoformat()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT token_id, revoked_at FROM api_tokens WHERE org_id = ? AND user_id = ? AND token_id = ?",
            (actor.org_id, actor.user_id, clean_id),
        ).fetchone()
        if row is None:
            raise ApiTokenNotFoundError(clean_id)
        if row["revoked_at"] is None:
            connection.execute(
                "UPDATE api_tokens SET revoked_at = ? WHERE org_id = ? AND user_id = ? AND token_id = ?",
                (now_iso, actor.org_id, actor.user_id, clean_id),
            )
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="api_token_revoked",
                object_id=clean_id,
                request_id=request_id,
            )


def authenticate_api_token(database: Database, raw_token: str) -> Principal | None:
    """校验 Bearer PAT（sp_pat_...），返回包含业务角色与密级的 Principal。"""
    if not raw_token or not raw_token.startswith(API_TOKEN_PREFIX):
        return None
    token_digest = _token_hash(raw_token)
    now_dt = datetime.now(UTC)
    now_iso = now_dt.isoformat()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """SELECT t.org_id, t.token_id, t.user_id, t.expires_at, t.revoked_at,
                      a.username, a.role, COALESCE(a.disabled, 0) AS disabled
            FROM api_tokens AS t
            JOIN accounts AS a ON a.org_id = t.org_id AND a.user_id = t.user_id
            WHERE t.token_hash = ?""",
            (token_digest,),
        ).fetchone()
        if row is None or row["revoked_at"] is not None:
            return None
        if not _api_token_active(row, now_dt):
            return None
        if int(row["disabled"] or 0) != 0:
            raise AccountDisabledError("该账号已被停用，请联系系统管理员。")
        connection.execute(
            "UPDATE api_tokens SET last_used_at = ? WHERE org_id = ? AND token_id = ?",
            (now_iso, row["org_id"], row["token_id"]),
        )
        principal = Principal(
            org_id=row["org_id"],
            user_id=row["user_id"],
            username=row["username"],
            role=row["role"],
            auth_source="api_token",
        )
        return enrich_principal_with_sales_roles(connection, principal)
