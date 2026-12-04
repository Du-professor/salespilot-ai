import asyncio

from app.auth.sessions import Principal, upsert_oidc_account
from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B, PREFIX, application, browser, login

NEW_SALES_PASS = "sales-new-password-1234"
RESET_SALES_PASS = "sales-reset-password-5678"
NEW_ADMIN_PASS = "admin-new-password-9012"


def test_login_portal_isolation(tmp_path):
    async def check():
        async with application(tmp_path / "accounts.sqlite3") as app:
            async with browser(app) as client:
                # 1. 不传 portal 时保持向后兼容
                compat_admin = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-a", "password": PASSWORD_A},
                )
                assert compat_admin.status_code == 200
                await client.delete(f"{PREFIX}/session")

                # 2. 销售端拒绝管理员账号，且密码错误先返回 401
                bad_pw = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-a", "password": "wrong-password-1234", "portal": "sales"},
                )
                assert bad_pw.status_code == 401

                admin_on_sales = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-a", "password": PASSWORD_A, "portal": "sales"},
                )
                assert admin_on_sales.status_code == 403
                assert admin_on_sales.json()["code"] == "sales_portal_forbidden_for_admin"
                assert "set-cookie" not in {k.lower() for k in admin_on_sales.headers.keys()}
                assert (await client.get(f"{PREFIX}/session")).status_code == 401

                # 3. 销售端允许普通销售登录
                sales_ok = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": PASSWORD_B, "portal": "sales"},
                )
                assert sales_ok.status_code == 200
                assert sales_ok.json()["can_manage_workspace"] is False
                await client.delete(f"{PREFIX}/session")

                # 4. 管理员端拒绝普通销售账号
                sales_on_admin = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": PASSWORD_B, "portal": "admin"},
                )
                assert sales_on_admin.status_code == 403
                assert sales_on_admin.json()["code"] == "admin_portal_required"
                assert (await client.get(f"{PREFIX}/session")).status_code == 401

                # 5. 管理员端允许管理员登录
                admin_ok = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-a", "password": PASSWORD_A, "portal": "admin"},
                )
                assert admin_ok.status_code == 200
                assert admin_ok.json()["can_manage_workspace"] is True

    asyncio.run(check())


def test_admin_creates_and_lists_employee_accounts(tmp_path):
    async def check():
        async with application(tmp_path / "accounts-create.sqlite3") as app:
            async with browser(app) as admin, browser(app) as sales, browser(app) as visitor:
                await login(admin)
                await login(sales, "sales-b", PASSWORD_B)

                # 普通销售无权限访问账户管理接口
                assert (await sales.get(f"{PREFIX}/accounts")).status_code == 403
                denied = await sales.post(
                    f"{PREFIX}/accounts",
                    json={"username": "sales-unauth", "role": "sales", "password": NEW_SALES_PASS},
                )
                assert denied.status_code == 403

                # 7 位密码过短返回 422
                short_pw = await admin.post(
                    f"{PREFIX}/accounts",
                    json={"username": "sales-short", "role": "sales", "password": "Pass123"},
                )
                assert short_pw.status_code == 422

                # 8 位密码可成功创建、登录及重置为 8 位新密码
                created_8 = await admin.post(
                    f"{PREFIX}/accounts",
                    json={"username": "sales-eight", "role": "sales", "password": "Pass1234"},
                )
                assert created_8.status_code == 201, created_8.text
                assert (await visitor.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-eight", "password": "Pass1234", "portal": "sales"},
                )).status_code == 200
                await visitor.delete(f"{PREFIX}/session")
                short_reset = await admin.post(
                    f"{PREFIX}/accounts/sales-eight/reset-password",
                    json={"password": "NewP567"},
                )
                assert short_reset.status_code == 422
                ok_reset = await admin.post(
                    f"{PREFIX}/accounts/sales-eight/reset-password",
                    json={"password": "NewP5678"},
                )
                assert ok_reset.status_code == 200
                assert (await visitor.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-eight", "password": "NewP5678", "portal": "sales"},
                )).status_code == 200
                await visitor.delete(f"{PREFIX}/session")

                # 管理员创建新销售与新管理员账号
                created_sales = await admin.post(
                    f"{PREFIX}/accounts",
                    json={"username": "sales-li", "role": "sales", "password": NEW_SALES_PASS},
                )
                assert created_sales.status_code == 201, created_sales.text
                assert created_sales.json()["role"] == "sales"
                assert created_sales.json()["can_manage_workspace"] is False
                assert NEW_SALES_PASS not in created_sales.text

                created_admin = await admin.post(
                    f"{PREFIX}/accounts",
                    json={"username": "admin-wang", "role": "admin", "password": NEW_ADMIN_PASS},
                )
                assert created_admin.status_code == 201, created_admin.text
                assert created_admin.json()["can_manage_workspace"] is True

                # 重名账号（含大小写差异）返回 409
                dup = await admin.post(
                    f"{PREFIX}/accounts",
                    json={"username": "Sales-Li", "role": "sales", "password": NEW_SALES_PASS},
                )
                assert dup.status_code == 409
                assert dup.json()["code"] == "account_already_exists"

                # 列表包含新建账号，绝不泄漏密码哈希
                listing = await admin.get(f"{PREFIX}/accounts")
                assert listing.status_code == 200
                assert "password_hash" not in listing.text
                assert NEW_SALES_PASS not in listing.text
                names = [item["username"] for item in listing.json()["accounts"]]
                assert {"sales-a", "sales-b", "sales-li", "admin-wang"}.issubset(set(names))

                # 校验新建账号各自只能从对应入口登录
                assert (await visitor.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-li", "password": NEW_SALES_PASS, "portal": "admin"},
                )).status_code == 403
                assert (await visitor.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-li", "password": NEW_SALES_PASS, "portal": "sales"},
                )).status_code == 200
                await visitor.delete(f"{PREFIX}/session")

                assert (await visitor.post(
                    f"{PREFIX}/session",
                    json={"username": "admin-wang", "password": NEW_ADMIN_PASS, "portal": "sales"},
                )).status_code == 403
                assert (await visitor.post(
                    f"{PREFIX}/session",
                    json={"username": "admin-wang", "password": NEW_ADMIN_PASS, "portal": "admin"},
                )).status_code == 200

    asyncio.run(check())


def test_admin_resets_employee_password_and_revokes_sessions(tmp_path):
    async def check():
        async with application(tmp_path / "accounts-reset.sqlite3") as app:
            async with browser(app) as admin, browser(app) as employee:
                await login(admin)
                create_resp = await admin.post(
                    f"{PREFIX}/accounts",
                    json={"username": "sales-zhao", "role": "sales", "password": NEW_SALES_PASS},
                )
                assert create_resp.status_code == 201

                # 员工用初始密码从销售端登录
                emp_login = await employee.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-zhao", "password": NEW_SALES_PASS, "portal": "sales"},
                )
                assert emp_login.status_code == 200
                assert (await employee.get(f"{PREFIX}/session")).status_code == 200

                # 管理员重置员工密码，旧会话立即失效
                reset_resp = await admin.post(
                    f"{PREFIX}/accounts/sales-zhao/reset-password",
                    json={"password": RESET_SALES_PASS},
                )
                assert reset_resp.status_code == 200, reset_resp.text
                body = reset_resp.json()
                assert body["revoked_sessions"] >= 1
                assert body["self_reset"] is False
                assert RESET_SALES_PASS not in reset_resp.text

                assert (await employee.get(f"{PREFIX}/session")).status_code == 401
                assert (await employee.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-zhao", "password": NEW_SALES_PASS, "portal": "sales"},
                )).status_code == 401
                assert (await employee.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-zhao", "password": RESET_SALES_PASS, "portal": "sales"},
                )).status_code == 200

                # 不存在账号返回 404
                missing = await admin.post(
                    f"{PREFIX}/accounts/nonexistent-user/reset-password",
                    json={"password": RESET_SALES_PASS},
                )
                assert missing.status_code == 404

    asyncio.run(check())


def test_cross_org_and_oidc_account_protection(tmp_path):
    async def check():
        async with application(tmp_path / "accounts-scope.sqlite3") as app:
            db = app.state.database
            upsert_oidc_account(db, Principal("org-other", "other-user", "other-user", "sales", auth_source="oidc"))
            upsert_oidc_account(db, Principal("demo", "oidc-emp", "oidc-emp", "sales", auth_source="oidc"))

            async with browser(app) as admin:
                await login(admin)
                listing = await admin.get(f"{PREFIX}/accounts")
                assert listing.status_code == 200
                usernames = {item["username"] for item in listing.json()["accounts"]}
                assert "other-user" not in usernames
                assert "oidc-emp" in usernames

                # 跨组织账号返回 404
                cross_org = await admin.post(
                    f"{PREFIX}/accounts/other-user/reset-password",
                    json={"password": RESET_SALES_PASS},
                )
                assert cross_org.status_code == 404

                # 本组织 OIDC 账号禁止本地重置密码
                oidc_reset = await admin.post(
                    f"{PREFIX}/accounts/oidc-emp/reset-password",
                    json={"password": RESET_SALES_PASS},
                )
                assert oidc_reset.status_code == 409
                assert oidc_reset.json()["code"] == "oidc_managed_account"

                # 校验审计日志已写入
                with db.connect() as conn:
                    actions = {
                        row["action"]
                        for row in conn.execute("SELECT action FROM audit").fetchall()
                    }
                assert "session_created" in actions

    asyncio.run(check())
