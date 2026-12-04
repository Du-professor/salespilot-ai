import json
import re
import time
from dataclasses import dataclass
from fastapi import Request

from app.infrastructure.sqlite import DEMO_ORG, Database, record_audit
from app.settings import Settings

_IP_CHAR_PATTERN = re.compile(r"[^0-9A-Fa-f:.]")


class LoginRateLimitedError(Exception):
    """登录尝试频率超限或账号临时锁定异常。"""

    def __init__(self, code: str, message: str, retry_after: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after = max(1, int(retry_after))


@dataclass(frozen=True)
class FailureOutcome:
    """单次登录失败后的风险状态。"""

    rate_limit: LoginRateLimitedError | None
    captcha_required: bool


def normalize_portal(portal: str | None) -> str:
    """将登录入口归一化为 admin 或 sales。"""
    return "admin" if portal == "admin" else "sales"


def _sanitize_ip(raw: str | None) -> str:
    if not raw:
        return ""
    cleaned = _IP_CHAR_PATTERN.sub("", raw.strip())[:64]
    return cleaned


def resolve_client_ip(request: Request, *, trust_proxy_headers: bool) -> str:
    """解析客户端 IP；仅在信任反向代理时采信转发头。"""
    if trust_proxy_headers:
        real_ip = _sanitize_ip(request.headers.get("x-real-ip"))
        if real_ip:
            return real_ip
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            first_hop = _sanitize_ip(forwarded_for.split(",", 1)[0])
            if first_hop:
                return first_hop
    host = request.client.host if request.client else None
    sanitized = _sanitize_ip(host)
    return sanitized or "unknown"


def check_login_allowed(
    database: Database,
    *,
    client_ip: str,
    username: str,
    portal: str | None,
    now: int | None = None,
) -> None:
    """在密码校验之前检查 IP 与账号是否处于临时锁定期。"""
    current = int(time.time()) if now is None else int(now)
    norm_user = username.strip().lower()
    norm_portal = normalize_portal(portal)

    with database.connect() as connection:
        ip_row = connection.execute(
            """
            SELECT locked_until FROM login_attempts
            WHERE scope = 'ip' AND subject_key = ? AND portal = 'any'
            """,
            (client_ip,),
        ).fetchone()
        if ip_row is not None and int(ip_row["locked_until"]) > current:
            remaining = int(ip_row["locked_until"]) - current
            raise LoginRateLimitedError(
                "login_rate_limited",
                f"当前网络尝试次数过多，请在 {remaining} 秒后重试。",
                remaining,
            )

        acc_row = connection.execute(
            """
            SELECT locked_until FROM login_attempts
            WHERE scope = 'account' AND subject_key = ? AND portal = ?
            """,
            (norm_user, norm_portal),
        ).fetchone()
        if acc_row is not None and int(acc_row["locked_until"]) > current:
            remaining = int(acc_row["locked_until"]) - current
            raise LoginRateLimitedError(
                "account_locked",
                f"该账号登录失败次数过多，已临时锁定，请在 {remaining} 秒后重试。",
                remaining,
            )


def _is_active_attempt(row, *, current: int, window_seconds: int) -> int:
    if row is None:
        return 0
    if current - int(row["first_failed_at"]) > window_seconds:
        return 0
    locked_until = int(row["locked_until"])
    if locked_until > 0 and locked_until <= current:
        return 0
    return int(row["failure_count"])


def is_captcha_required(
    database: Database,
    *,
    client_ip: str,
    username: str,
    portal: str | None,
    settings: Settings,
    now: int | None = None,
) -> bool:
    """检查当前账号或来源 IP 在统计窗口内是否已达到动态验证码触发阈值。"""
    if settings.login_captcha_threshold <= 0 and settings.login_ip_captcha_threshold <= 0:
        return False
    current = int(time.time()) if now is None else int(now)
    norm_user = username.strip().lower()
    norm_portal = normalize_portal(portal)

    with database.connect() as connection:
        if settings.login_ip_captcha_threshold > 0:
            ip_row = connection.execute(
                """
                SELECT failure_count, first_failed_at, locked_until FROM login_attempts
                WHERE scope = 'ip' AND subject_key = ? AND portal = 'any'
                """,
                (client_ip,),
            ).fetchone()
            if (
                _is_active_attempt(ip_row, current=current, window_seconds=settings.login_window_seconds)
                >= settings.login_ip_captcha_threshold
            ):
                return True

        if settings.login_captcha_threshold > 0:
            acc_row = connection.execute(
                """
                SELECT failure_count, first_failed_at, locked_until FROM login_attempts
                WHERE scope = 'account' AND subject_key = ? AND portal = ?
                """,
                (norm_user, norm_portal),
            ).fetchone()
            if (
                _is_active_attempt(acc_row, current=current, window_seconds=settings.login_window_seconds)
                >= settings.login_captcha_threshold
            ):
                return True

    return False


def _upsert_attempt(
    connection,
    *,
    scope: str,
    subject_key: str,
    portal: str,
    now: int,
    window_seconds: int,
    max_attempts: int,
    lock_seconds: int,
) -> tuple[int, int]:
    existing = connection.execute(
        """
        SELECT failure_count, first_failed_at, locked_until FROM login_attempts
        WHERE scope = ? AND subject_key = ? AND portal = ?
        """,
        (scope, subject_key, portal),
    ).fetchone()

    if existing is None or (now - int(existing["first_failed_at"])) > window_seconds or (
        int(existing["locked_until"]) > 0 and int(existing["locked_until"]) <= now
    ):
        count = 1
        first_failed_at = now
    else:
        count = int(existing["failure_count"]) + 1
        first_failed_at = int(existing["first_failed_at"])

    locked_until = now + lock_seconds if count >= max_attempts else 0
    connection.execute(
        """
        INSERT INTO login_attempts
            (scope, subject_key, portal, failure_count, first_failed_at, last_failed_at, locked_until)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (scope, subject_key, portal) DO UPDATE SET
            failure_count = excluded.failure_count,
            first_failed_at = excluded.first_failed_at,
            last_failed_at = excluded.last_failed_at,
            locked_until = excluded.locked_until
        """,
        (scope, subject_key, portal, count, first_failed_at, now, locked_until),
    )
    return count, locked_until


def _resolve_audit_target(connection, *, norm_user: str) -> tuple[str, str]:
    account_row = connection.execute(
        """
        SELECT org_id, user_id FROM accounts
        WHERE lower(username) = ?
        ORDER BY CASE WHEN org_id = ? THEN 0 ELSE 1 END LIMIT 1
        """,
        (norm_user, DEMO_ORG),
    ).fetchone()
    audit_org = account_row["org_id"] if account_row is not None else DEMO_ORG
    audit_user = account_row["user_id"] if account_row is not None else norm_user
    return audit_org, audit_user


def record_captcha_failure(
    database: Database,
    *,
    client_ip: str,
    username: str,
    portal: str | None,
    request_id: str,
    reason: str,
) -> None:
    """记录动态验证码缺失或校验失败审计日志。"""
    norm_user = username.strip().lower()
    norm_portal = normalize_portal(portal)
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        audit_org, audit_user = _resolve_audit_target(connection, norm_user=norm_user)
        record_audit(
            connection,
            org_id=audit_org,
            user_id=audit_user,
            action="session_captcha_failed",
            object_id=norm_portal,
            request_id=request_id,
            versions_json=json.dumps({"client_ip": client_ip, "reason": reason}),
        )


def record_login_failure(
    database: Database,
    *,
    client_ip: str,
    username: str,
    portal: str | None,
    settings: Settings,
    request_id: str,
    reason: str,
    now: int | None = None,
) -> FailureOutcome:
    """记录登录失败次数与审计日志；若达到阈值则锁定并返回风险状态。"""
    current = int(time.time()) if now is None else int(now)
    norm_user = username.strip().lower()
    norm_portal = normalize_portal(portal)
    max_ttl = max(
        settings.login_window_seconds,
        settings.login_sales_lock_seconds,
        settings.login_admin_lock_seconds,
        settings.login_ip_lock_seconds,
    )
    acc_max = (
        settings.login_admin_max_attempts
        if norm_portal == "admin"
        else settings.login_sales_max_attempts
    )
    acc_lock = (
        settings.login_admin_lock_seconds
        if norm_portal == "admin"
        else settings.login_sales_lock_seconds
    )

    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            DELETE FROM login_attempts
            WHERE last_failed_at < ? AND locked_until <= ?
            """,
            (current - max_ttl * 4, current),
        )

        ip_count, ip_locked_until = _upsert_attempt(
            connection,
            scope="ip",
            subject_key=client_ip,
            portal="any",
            now=current,
            window_seconds=settings.login_window_seconds,
            max_attempts=settings.login_ip_max_attempts,
            lock_seconds=settings.login_ip_lock_seconds,
        )
        acc_count, acc_locked_until = _upsert_attempt(
            connection,
            scope="account",
            subject_key=norm_user,
            portal=norm_portal,
            now=current,
            window_seconds=settings.login_window_seconds,
            max_attempts=acc_max,
            lock_seconds=acc_lock,
        )

        audit_org, audit_user = _resolve_audit_target(connection, norm_user=norm_user)
        record_audit(
            connection,
            org_id=audit_org,
            user_id=audit_user,
            action="session_login_failed",
            object_id=norm_portal,
            request_id=request_id,
            versions_json=json.dumps(
                {
                    "client_ip": client_ip,
                    "reason": reason,
                    "account_attempts": acc_count,
                    "ip_attempts": ip_count,
                }
            ),
        )

        ip_remaining = ip_locked_until - current if ip_locked_until > current else 0
        acc_remaining = acc_locked_until - current if acc_locked_until > current else 0
        captcha_needed = (
            (settings.login_captcha_threshold > 0 and acc_count >= settings.login_captcha_threshold)
            or (settings.login_ip_captcha_threshold > 0 and ip_count >= settings.login_ip_captcha_threshold)
        )
        if ip_remaining <= 0 and acc_remaining <= 0:
            return FailureOutcome(rate_limit=None, captcha_required=captcha_needed)

        if ip_remaining >= acc_remaining:
            locked_scope = "ip"
            retry_after = ip_remaining
            err = LoginRateLimitedError(
                "login_rate_limited",
                f"当前网络尝试次数过多，请在 {retry_after} 秒后重试。",
                retry_after,
            )
        else:
            locked_scope = "account"
            retry_after = acc_remaining
            err = LoginRateLimitedError(
                "account_locked",
                f"该账号登录失败次数过多，已临时锁定，请在 {retry_after} 秒后重试。",
                retry_after,
            )

        record_audit(
            connection,
            org_id=audit_org,
            user_id=audit_user,
            action="session_locked",
            object_id=norm_portal,
            request_id=request_id,
            versions_json=json.dumps(
                {
                    "client_ip": client_ip,
                    "scope": locked_scope,
                    "retry_after": retry_after,
                }
            ),
        )
        return FailureOutcome(rate_limit=err, captcha_required=False)


def clear_account_failures(
    database: Database,
    *,
    username: str,
    portal: str | None = None,
) -> None:
    """登录成功后仅清理对应账号/入口失败计数，不清除 IP 维度计数。"""
    norm_user = username.strip().lower()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if portal is not None:
            connection.execute(
                """
                DELETE FROM login_attempts
                WHERE scope = 'account' AND subject_key = ? AND portal = ?
                """,
                (norm_user, normalize_portal(portal)),
            )
        else:
            connection.execute(
                """
                DELETE FROM login_attempts
                WHERE scope = 'account' AND subject_key = ?
                """,
                (norm_user,),
            )
