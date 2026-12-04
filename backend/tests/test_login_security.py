import asyncio
import base64
import json
import time
from contextlib import asynccontextmanager

from httpx import ASGITransport, AsyncClient

from app.auth.captcha import issue_captcha
from app.main import create_app
from app.settings import Settings
from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B, PREFIX, application, browser, login


@asynccontextmanager
async def configured_app(db_path, **overrides):
    defaults = {
        "database_path": db_path,
        "web_origins": (ORIGIN,),
        "demo_password_a": PASSWORD_A,
        "demo_password_b": PASSWORD_B,
    }
    defaults.update(overrides)
    app = create_app(settings=Settings(**defaults))
    async with app.router.lifespan_context(app):
        yield app


def test_login_blocks_sql_injection_payloads(tmp_path):
    payloads = [
        "' OR '1'='1",
        "admin'--",
        "sales-a' OR 1=1--",
        "'; DROP TABLE accounts;--",
        "sales-a\x00",
        "sales a",
        "-sales",
    ]

    async def check():
        async with application(tmp_path / "sqli.sqlite3") as app:
            async with browser(app) as client:
                for payload in payloads:
                    resp = await client.post(
                        f"{PREFIX}/session",
                        json={"username": payload, "password": "wrong-password-1234", "portal": "sales"},
                    )
                    assert resp.status_code == 422, f"Expected 422 for payload {payload!r}, got {resp.status_code}"
                    assert resp.json()["code"] == "invalid_request"

                null_pw = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": "bad\x00password-1234", "portal": "sales"},
                )
                assert null_pw.status_code == 422
                assert null_pw.json()["code"] == "invalid_request"

                short_pw = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": "Pass123", "portal": "sales"},
                )
                assert short_pw.status_code == 422
                assert short_pw.json()["code"] == "invalid_request"

            with app.state.database.connect() as conn:
                count = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
                assert count >= 2
                attempt_count = conn.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0]
                assert attempt_count == 0

            async with browser(app) as client:
                ok = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": PASSWORD_B, "portal": "sales"},
                )
                assert ok.status_code == 200

    asyncio.run(check())


def test_sales_lockout_after_five_failures_and_audit_log(tmp_path):
    async def check():
        async with configured_app(
            tmp_path / "sales-lock.sqlite3",
            login_captcha_threshold=0,
            login_ip_captcha_threshold=0,
        ) as app:
            async with browser(app) as client:
                for idx in range(4):
                    resp = await client.post(
                        f"{PREFIX}/session",
                        json={"username": "sales-b", "password": f"wrong-pass-{idx}-1234", "portal": "sales"},
                    )
                    assert resp.status_code == 401

                fifth = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": "wrong-pass-4-1234", "portal": "sales"},
                )
                assert fifth.status_code == 429
                assert fifth.json()["code"] == "account_locked"
                assert int(fifth.headers["retry-after"]) > 0

                # 锁定期内即使输入正确密码也不允许通过
                blocked_correct = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": PASSWORD_B, "portal": "sales"},
                )
                assert blocked_correct.status_code == 429
                assert blocked_correct.json()["code"] == "account_locked"

            with app.state.database.connect() as conn:
                actions = [row["action"] for row in conn.execute("SELECT action FROM audit ORDER BY id").fetchall()]
            assert actions.count("session_login_failed") == 5
            assert "session_locked" in actions

    asyncio.run(check())


def test_admin_portal_has_stricter_lockout_threshold(tmp_path):
    async def check():
        async with configured_app(
            tmp_path / "admin-lock.sqlite3",
            login_captcha_threshold=0,
            login_ip_captcha_threshold=0,
        ) as app:
            async with browser(app) as client:
                for idx in range(2):
                    resp = await client.post(
                        f"{PREFIX}/session",
                        json={"username": "sales-a", "password": f"bad-admin-{idx}-1234", "portal": "admin"},
                    )
                    assert resp.status_code == 401

                third = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-a", "password": "bad-admin-2-1234", "portal": "admin"},
                )
                assert third.status_code == 429
                assert third.json()["code"] == "account_locked"
                assert int(third.headers["retry-after"]) >= 850

                # 跨入口误登也被计入失败保护
                cross = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": PASSWORD_B, "portal": "admin"},
                )
                assert cross.status_code == 403

    asyncio.run(check())


def test_ip_rate_limit_across_accounts_and_success_does_not_reset_ip(tmp_path):
    async def check():
        async with configured_app(
            tmp_path / "ip-lock.sqlite3",
            login_ip_max_attempts=6,
            login_ip_lock_seconds=120,
            login_sales_max_attempts=10,
            login_captcha_threshold=0,
            login_ip_captcha_threshold=0,
        ) as app:
            async with browser(app) as client:
                for idx in range(4):
                    resp = await client.post(
                        f"{PREFIX}/session",
                        json={"username": f"probe-user-{idx}", "password": "wrong-password-1234", "portal": "sales"},
                    )
                    assert resp.status_code == 401

                # 用正常账号登录成功，不应清空 IP 维度撞库计数
                ok = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": PASSWORD_B, "portal": "sales"},
                )
                assert ok.status_code == 200
                await client.delete(f"{PREFIX}/session")

                fifth = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "probe-user-4", "password": "wrong-password-1234", "portal": "sales"},
                )
                assert fifth.status_code == 401

                sixth = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "probe-user-5", "password": "wrong-password-1234", "portal": "sales"},
                )
                assert sixth.status_code == 429
                assert sixth.json()["code"] == "login_rate_limited"
                assert int(sixth.headers["retry-after"]) > 0

                # IP 被限流后其他正常账号在同 IP 上也被拒绝
                blocked_other = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-a", "password": PASSWORD_A, "portal": "admin"},
                )
                assert blocked_other.status_code == 429
                assert blocked_other.json()["code"] == "login_rate_limited"

    asyncio.run(check())


def test_proxy_header_trust_controls_ip_bucketing(tmp_path):
    async def check():
        # 默认不信任代理头：伪造 X-Forwarded-For 无法绕过 IP 限流
        async with configured_app(
            tmp_path / "untrusted-proxy.sqlite3",
            login_ip_max_attempts=3,
            login_ip_lock_seconds=120,
            trust_proxy_headers=False,
        ) as app:
            async with browser(app) as client:
                for idx in range(2):
                    resp = await client.post(
                        f"{PREFIX}/session",
                        headers={"X-Forwarded-For": f"10.0.0.{idx + 1}"},
                        json={"username": f"spoof-{idx}", "password": "wrong-password-1234", "portal": "sales"},
                    )
                    assert resp.status_code == 401
                locked = await client.post(
                    f"{PREFIX}/session",
                    headers={"X-Forwarded-For": "10.0.0.99"},
                    json={"username": "spoof-2", "password": "wrong-password-1234", "portal": "sales"},
                )
                assert locked.status_code == 429
                assert locked.json()["code"] == "login_rate_limited"

        # 信任代理头时：不同真实客户端 IP 相互隔离
        async with configured_app(
            tmp_path / "trusted-proxy.sqlite3",
            login_ip_max_attempts=3,
            login_ip_lock_seconds=120,
            login_captcha_threshold=0,
            login_ip_captcha_threshold=0,
            trust_proxy_headers=True,
        ) as app:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url=ORIGIN,
                headers={"Origin": ORIGIN},
            ) as client:
                for idx in range(3):
                    resp = await client.post(
                        f"{PREFIX}/session",
                        headers={"X-Real-IP": "198.51.100.10"},
                        json={"username": f"edge-{idx}", "password": "wrong-password-1234", "portal": "sales"},
                    )
                    expected = 429 if idx == 2 else 401
                    assert resp.status_code == expected

                other_ip_ok = await client.post(
                    f"{PREFIX}/session",
                    headers={"X-Real-IP": "198.51.100.11"},
                    json={"username": "sales-b", "password": PASSWORD_B, "portal": "sales"},
                )
                assert other_ip_ok.status_code == 200

    asyncio.run(check())


def test_admin_password_reset_unlocks_locked_account(tmp_path):
    async def check():
        async with configured_app(
            tmp_path / "reset-unlock.sqlite3",
            login_captcha_threshold=0,
            login_ip_captcha_threshold=0,
        ) as app:
            async with browser(app) as admin, browser(app) as employee:
                await login(admin)
                for idx in range(5):
                    resp = await employee.post(
                        f"{PREFIX}/session",
                        json={"username": "sales-b", "password": f"wrong-{idx}-password", "portal": "sales"},
                    )
                    assert resp.status_code == (429 if idx == 4 else 401)

                assert (await employee.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": PASSWORD_B, "portal": "sales"},
                )).status_code == 429

                new_password = "sales-b-unlocked-2026"
                reset_resp = await admin.post(
                    f"{PREFIX}/accounts/sales-b/reset-password",
                    json={"password": new_password},
                )
                assert reset_resp.status_code == 200

                unlocked = await employee.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": new_password, "portal": "sales"},
                )
                assert unlocked.status_code == 200

                with app.state.database.connect() as conn:
                    audit_rows = conn.execute(
                        "SELECT versions_json FROM audit WHERE action = 'session_login_failed' LIMIT 1"
                    ).fetchone()
                    assert audit_rows is not None
                    meta = json.loads(audit_rows["versions_json"])
                    assert "client_ip" in meta and meta["reason"] == "invalid_credentials"

    asyncio.run(check())


def test_captcha_triggers_after_two_failures_and_allows_valid_login(tmp_path):
    async def check():
        async with application(tmp_path / "captcha-trigger.sqlite3") as app:
            async with browser(app) as client:
                first = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": "wrong-pass-1-1234", "portal": "sales"},
                )
                assert first.status_code == 401
                assert "x-captcha-required" not in {k.lower() for k in first.headers.keys()}

                second = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": "wrong-pass-2-1234", "portal": "sales"},
                )
                assert second.status_code == 401
                assert second.headers.get("x-captcha-required") == "true"

                # 第 3 次不带验证码应直接被 400 captcha_required 拦截
                missing = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": PASSWORD_B, "portal": "sales"},
                )
                assert missing.status_code == 400
                assert missing.json()["code"] == "captcha_required"
                assert missing.headers.get("x-captcha-required") == "true"

                # 通过 /session/captcha 可获取有效 SVG 动态验证码
                cap_resp = await client.post(f"{PREFIX}/session/captcha", json={"portal": "sales"})
                assert cap_resp.status_code == 200
                cap_body = cap_resp.json()
                assert cap_body["image_data_uri"].startswith("data:image/svg+xml;base64,")
                svg_text = base64.b64decode(cap_body["image_data_uri"].split(",", 1)[1]).decode("utf-8")
                assert "<svg" in svg_text

                # 签发可控答案的验证码完成一次正确登录
                known = issue_captcha(
                    app.state.database,
                    client_ip="127.0.0.1",
                    portal="sales",
                    _fixed_code="A7K9",
                )
                ok = await client.post(
                    f"{PREFIX}/session",
                    json={
                        "username": "sales-b",
                        "password": PASSWORD_B,
                        "portal": "sales",
                        "captcha_id": known.captcha_id,
                        "captcha_answer": "a7k9",
                    },
                )
                assert ok.status_code == 200

            with app.state.database.connect() as conn:
                actions = [row["action"] for row in conn.execute("SELECT action FROM audit").fetchall()]
            assert "session_captcha_failed" in actions

    asyncio.run(check())


def test_captcha_is_single_use_and_bound_to_ip_and_portal(tmp_path):
    async def check():
        async with configured_app(
            tmp_path / "captcha-security.sqlite3",
            trust_proxy_headers=True,
        ) as app:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url=ORIGIN,
                headers={"Origin": ORIGIN, "X-Real-IP": "198.51.100.20"},
            ) as client:
                for idx in range(2):
                    resp = await client.post(
                        f"{PREFIX}/session",
                        json={"username": "sales-b", "password": f"wrong-{idx}-password", "portal": "sales"},
                    )
                    assert resp.status_code == 401

                # 1. 答错一次后，该 captcha_id 立即作废，重放正确答案也必须失败
                cap1 = issue_captcha(
                    app.state.database,
                    client_ip="198.51.100.20",
                    portal="sales",
                    _fixed_code="W4M8",
                )
                wrong_cap = await client.post(
                    f"{PREFIX}/session",
                    json={
                        "username": "sales-b",
                        "password": PASSWORD_B,
                        "portal": "sales",
                        "captcha_id": cap1.captcha_id,
                        "captcha_answer": "ZZZZ",
                    },
                )
                assert wrong_cap.status_code == 400
                assert wrong_cap.json()["code"] == "captcha_invalid"

                replay = await client.post(
                    f"{PREFIX}/session",
                    json={
                        "username": "sales-b",
                        "password": PASSWORD_B,
                        "portal": "sales",
                        "captcha_id": cap1.captcha_id,
                        "captcha_answer": "W4M8",
                    },
                )
                assert replay.status_code == 400
                assert replay.json()["code"] == "captcha_invalid"

                # 2. 跨 portal 签发的验证码不可用于销售端
                admin_cap = issue_captcha(
                    app.state.database,
                    client_ip="198.51.100.20",
                    portal="admin",
                    _fixed_code="B3N6",
                )
                cross_portal = await client.post(
                    f"{PREFIX}/session",
                    json={
                        "username": "sales-b",
                        "password": PASSWORD_B,
                        "portal": "sales",
                        "captcha_id": admin_cap.captcha_id,
                        "captcha_answer": "B3N6",
                    },
                )
                assert cross_portal.status_code == 400
                assert cross_portal.json()["code"] == "captcha_invalid"

                # 3. 绑定来源 IP：他人 IP 的验证码无法在当前 IP 使用
                other_ip_cap = issue_captcha(
                    app.state.database,
                    client_ip="198.51.100.99",
                    portal="sales",
                    _fixed_code="P2Q5",
                )
                cross_ip = await client.post(
                    f"{PREFIX}/session",
                    json={
                        "username": "sales-b",
                        "password": PASSWORD_B,
                        "portal": "sales",
                        "captcha_id": other_ip_cap.captcha_id,
                        "captcha_answer": "P2Q5",
                    },
                )
                assert cross_ip.status_code == 400
                assert cross_ip.json()["code"] == "captcha_invalid"

                # 4. 已过期验证码必须失效
                expired_cap = issue_captcha(
                    app.state.database,
                    client_ip="198.51.100.20",
                    portal="sales",
                    ttl_seconds=30,
                    now=int(time.time()) - 120,
                    _fixed_code="H9R4",
                )
                expired_resp = await client.post(
                    f"{PREFIX}/session",
                    json={
                        "username": "sales-b",
                        "password": PASSWORD_B,
                        "portal": "sales",
                        "captcha_id": expired_cap.captcha_id,
                        "captcha_answer": "H9R4",
                    },
                )
                assert expired_resp.status_code == 400
                assert expired_resp.json()["code"] == "captcha_invalid"

    asyncio.run(check())


def test_admin_captcha_then_third_failure_locks_account(tmp_path):
    async def check():
        async with application(tmp_path / "admin-captcha-lock.sqlite3") as app:
            async with browser(app) as client:
                for idx in range(2):
                    resp = await client.post(
                        f"{PREFIX}/session",
                        json={"username": "sales-a", "password": f"bad-admin-{idx}-1234", "portal": "admin"},
                    )
                    assert resp.status_code == 401
                    if idx == 1:
                        assert resp.headers.get("x-captcha-required") == "true"

                known = issue_captcha(
                    app.state.database,
                    client_ip="127.0.0.1",
                    portal="admin",
                    _fixed_code="K8V2",
                )
                third = await client.post(
                    f"{PREFIX}/session",
                    json={
                        "username": "sales-a",
                        "password": "bad-admin-2-1234",
                        "portal": "admin",
                        "captcha_id": known.captcha_id,
                        "captcha_answer": "K8V2",
                    },
                )
                assert third.status_code == 429
                assert third.json()["code"] == "account_locked"
                assert int(third.headers["retry-after"]) >= 850

    asyncio.run(check())


def test_ip_level_captcha_triggers_across_accounts(tmp_path):
    async def check():
        async with configured_app(
            tmp_path / "ip-captcha.sqlite3",
            login_captcha_threshold=5,
            login_ip_captcha_threshold=3,
            login_ip_max_attempts=10,
        ) as app:
            async with browser(app) as client:
                for idx in range(3):
                    resp = await client.post(
                        f"{PREFIX}/session",
                        json={"username": f"probe-ip-{idx}", "password": "wrong-password-1234", "portal": "sales"},
                    )
                    assert resp.status_code == 401
                    if idx == 2:
                        assert resp.headers.get("x-captcha-required") == "true"

                # 换一个全新未失败过的账号也应要求输入动态验证码
                fresh_acc = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "brand-new-user", "password": "wrong-password-1234", "portal": "sales"},
                )
                assert fresh_acc.status_code == 400
                assert fresh_acc.json()["code"] == "captcha_required"

    asyncio.run(check())
