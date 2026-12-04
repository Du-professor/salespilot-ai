import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass

from app.infrastructure.sqlite import DEMO_ORG, Database, record_audit

COOKIE_NAME = "salespilot_session"
COOKIE_PATH = "/api/v1"
ITERATIONS = 600_000
DUMMY_HASH = f"{'0' * 32}:{'0' * 64}"
VALID_ROLES = frozenset({"admin", "sales", "catalog_viewer"})
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$")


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


@dataclass(frozen=True)
class Principal:
    org_id: str
    user_id: str
    username: str
    role: str
    groups: tuple[str, ...] = ()
    auth_source: str = "session"

    def allows(self, action: str) -> bool:
        if not self.org_id:
            return False
        if action == "workspace:manage":
            if self.role == "admin":
                return True
            return self.org_id == DEMO_ORG and self.role == "sales" and self.user_id == "sales-a"
        allowed = {
            "admin": {"workspace:manage", "catalog:read", "selection:run", "report:read"},
            "sales": {"catalog:read", "selection:run", "report:read"},
            "catalog_viewer": {"catalog:read"},
        }
        return action in allowed.get(self.role, set())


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


def _account_view(row) -> dict[str, object]:
    org_id = row["org_id"]
    user_id = row["user_id"]
    username = row["username"]
    role = row["role"]
    return {
        "user_id": user_id,
        "username": username,
        "role": role,
        "can_manage_workspace": Principal(org_id, user_id, username, role).allows("workspace:manage"),
        "auth_type": "oidc" if row["password_hash"] == "!oidc" else "password",
    }


def seed_demo_account(database: Database, username: str, password: str) -> None:
    _validate_password(password)
    with database.connect() as connection:
        account = connection.execute(
            "SELECT password_hash FROM accounts WHERE org_id = ? AND user_id = ?",
            (DEMO_ORG, username),
        ).fetchone()
        if account and _matches_password(password, account["password_hash"]):
            return
        connection.execute(
            """
            INSERT INTO accounts (org_id, user_id, username, role, password_hash)
            VALUES (?, ?, ?, 'sales', ?)
            ON CONFLICT (org_id, user_id) DO UPDATE SET password_hash = excluded.password_hash
            """,
            (DEMO_ORG, username, username, _password_hash(password, secrets.token_bytes(16))),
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
        return principal, token


def find_principal(database: Database, token: str) -> Principal | None:
    with database.connect() as connection:
        account = connection.execute(
            """
            SELECT a.org_id, a.user_id, a.username, a.role FROM sessions AS s
            JOIN accounts AS a ON a.org_id = s.org_id AND a.user_id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ?
            """,
            (_token_hash(token), int(time.time())),
        ).fetchone()
        return Principal(**dict(account)) if account else None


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
    """查询指定组织内的全部账号视图（绝不返回密码哈希）。"""
    with database.connect() as connection:
        rows = connection.execute(
            "SELECT org_id, user_id, username, role, password_hash FROM accounts WHERE org_id = ?",
            (org_id,),
        ).fetchall()
    items = [_account_view(row) for row in rows]
    items.sort(key=lambda item: (0 if item["can_manage_workspace"] else 1, str(item["username"]).lower()))
    return items


def create_org_account(
    database: Database,
    *,
    actor: Principal,
    username: str,
    role: str,
    password: str,
    request_id: str,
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
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="account_created",
            object_id=user_id,
            request_id=request_id,
            versions_json=json.dumps({"role": role}),
        )
        created = connection.execute(
            "SELECT org_id, user_id, username, role, password_hash FROM accounts WHERE org_id = ? AND user_id = ?",
            (actor.org_id, user_id),
        ).fetchone()
    return _account_view(created)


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
