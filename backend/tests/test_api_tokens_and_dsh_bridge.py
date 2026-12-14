import asyncio
import json
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.settings import Settings

from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B, PREFIX, login

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def _demo_app(db_path: Path):
    return create_app(
        settings=Settings(
            database_path=db_path,
            web_origins=(ORIGIN,),
            demo_password_a=PASSWORD_A,
            demo_password_b=PASSWORD_B,
            rag_mode="demo",
            rag_index_path=db_path.with_name(f"{db_path.stem}-rag.sqlite3"),
        )
    )


def _pat_client(app, raw_token: str, *, with_untrusted_origin: bool = False) -> AsyncClient:
    headers = {"Authorization": f"Bearer {raw_token}"}
    if with_untrusted_origin:
        headers["Origin"] = "https://dsh-cli.local"
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url=ORIGIN,
        headers=headers,
    )


def test_api_token_lifecycle_and_dsh_endpoints(tmp_path: Path):
    async def run():
        app = _demo_app(tmp_path / "pat-bridge.sqlite3")
        async with app.router.lifespan_context(app):
            # 1. Cookie 登录管理员并上传/发布两份资料：标准资料 + 机密资料
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
            ) as admin_browser:
                await login(admin_browser, "sales-a", PASSWORD_A)
                md_bytes = (FIXTURES / "specs/sp-vision-cameras.md").read_bytes()
                up_std = await admin_browser.post(
                    f"{PREFIX}/library/documents/upload",
                    data={"knowledge_base_id": "default"},
                    files={"file": ("sp-vision-cameras.md", md_bytes, "text/markdown")},
                )
                assert up_std.status_code == 201, up_std.text
                std_doc_id = up_std.json()["document_id"]
                assert (
                    await admin_browser.post(f"{PREFIX}/library/documents/{std_doc_id}/v1/publish")
                ).status_code == 200

                sec_bytes = (
                    b"# Confidential Edge Line\n\n"
                    b"Model SP-ULTRA-X99 supports 990 fps proprietary frame-grabbing for VIP accounts only.\n"
                )
                up_sec = await admin_browser.post(
                    f"{PREFIX}/library/documents/upload",
                    data={"knowledge_base_id": "default"},
                    files={"file": ("confidential-edge.md", sec_bytes, "text/markdown")},
                )
                assert up_sec.status_code == 201, up_sec.text
                sec_doc_id = up_sec.json()["document_id"]
                assert (
                    await admin_browser.post(f"{PREFIX}/library/documents/{sec_doc_id}/v1/publish")
                ).status_code == 200
                acl_resp = await admin_browser.put(
                    f"{PREFIX}/library/documents/{sec_doc_id}/acl",
                    json={"access_level": "confidential", "allowed_roles": []},
                )
                assert acl_resp.status_code == 200, acl_resp.text

                # 为管理员签发 PAT，校验明文与列表脱敏
                tok_resp = await admin_browser.post(
                    f"{PREFIX}/api-tokens",
                    json={"name": "DSH Local Agent", "expires_in_days": 30},
                )
                assert tok_resp.status_code == 201, tok_resp.text
                admin_created = tok_resp.json()
                admin_pat = admin_created["token"]
                assert admin_pat.startswith("sp_pat_")
                assert admin_created["token_prefix"] == admin_pat[:15]

                listed = await admin_browser.get(f"{PREFIX}/api-tokens")
                assert listed.status_code == 200
                items = listed.json()
                assert len(items) == 1
                assert "token" not in items[0]
                assert "token_hash" not in items[0]
                assert items[0]["active"] is True

            # 2. Cookie 登录普通销售（仅 standard 密级），签发销售 PAT
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
            ) as sales_browser:
                await login(sales_browser, "sales-b", PASSWORD_B)
                sales_tok_resp = await sales_browser.post(
                    f"{PREFIX}/api-tokens",
                    json={"name": "Sales Laptop DSH", "expires_in_days": 7},
                )
                assert sales_tok_resp.status_code == 201, sales_tok_resp.text
                sales_pat = sales_tok_resp.json()["token"]

            # 3. 验证无 Origin 或非 web Origin 的 Bearer PAT 客户端均可安全调用
            async with _pat_client(app, sales_pat, with_untrusted_origin=True) as sales_dsh:
                me = await sales_dsh.get(f"{PREFIX}/session")
                assert me.status_code == 200, me.text
                assert me.json()["username"] == "sales-b"
                assert me.json()["auth_source"] == "api_token"
                assert me.json()["max_access_level"] == "standard"

                kbs = await sales_dsh.get(f"{PREFIX}/library/knowledge-bases")
                assert kbs.status_code == 200
                assert any(item["knowledge_base_id"] == "default" for item in kbs.json())

                # 销售使用 PAT 调用 /recommendations/retrieve 不得检出机密文档
                ret_sales = await sales_dsh.post(
                    f"{PREFIX}/recommendations/retrieve",
                    json={"text": "SP-ULTRA-X99 990 fps", "knowledge_base_id": "default", "mode": "raw_retrieval"},
                )
                assert ret_sales.status_code == 200, ret_sales.text
                sales_hit_docs = {hit["document_id"] for hit in ret_sales.json()["hits"]}
                assert sec_doc_id not in sales_hit_docs

                # 验证销售 PAT 调用管理端 retrieval-test 被 RBAC 拒绝 (403)
                admin_only = await sales_dsh.post(
                    f"{PREFIX}/library/retrieval-test",
                    json={"text": "SP-ULTRA-X99", "knowledge_base_id": "default"},
                )
                assert admin_only.status_code == 403

                # 销售 PAT 上传附件并在多知识库 + 技能中发起选型问答，下载报告
                att_resp = await sales_dsh.post(
                    f"{PREFIX}/recommendations/attachments",
                    data={"conversation_id": "dsh-conv-1", "knowledge_base_id": "default"},
                    files={"file": ("rfq-notes.txt", b"Need industrial camera 120 fps GigE Vision", "text/plain")},
                )
                assert att_resp.status_code == 201, att_resp.text
                att_id = att_resp.json()["attachment_id"]

                turn_resp = await sales_dsh.post(
                    f"{PREFIX}/recommendations/turns",
                    json={
                        "conversation_id": "dsh-conv-1",
                        "client_request_id": "dsh-req-1",
                        "knowledge_base_id": "default",
                        "knowledge_base_ids": ["default"],
                        "text": "/compare 120 fps GigE camera selection",
                        "attachment_ids": [att_id],
                        "locale": "zh-CN",
                    },
                )
                assert turn_resp.status_code == 200, turn_resp.text
                turn = turn_resp.json()
                assert turn["invoked_skill"]["slug"] == "compare"
                assert len(turn["attachments"]) == 1

                if turn["has_report"]:
                    rep = await sales_dsh.get(f"{PREFIX}/recommendations/history/{turn['turn_id']}/report.md")
                    assert rep.status_code == 200
                    assert "SP-" in rep.text or "产品推荐报告" in rep.text

            # 4. 验证管理员 PAT 可以检出机密资料
            async with _pat_client(app, admin_pat) as admin_dsh:
                ret_admin = await admin_dsh.post(
                    f"{PREFIX}/recommendations/retrieve",
                    json={"text": "SP-ULTRA-X99 990 fps", "knowledge_base_id": "default", "mode": "raw_retrieval"},
                )
                assert ret_admin.status_code == 200, ret_admin.text
                admin_hit_docs = {hit["document_id"] for hit in ret_admin.json()["hits"]}
                assert sec_doc_id in admin_hit_docs

            # 5. 验证停用账号导致 PAT 被拒 (403)，删除拥有 PAT 的账号无外键错误，吊销后返回 401
            async with _pat_client(app, admin_pat) as admin_dsh:
                created_emp = await admin_dsh.post(
                    f"{PREFIX}/accounts",
                    json={"username": "temp_rep", "role": "sales", "password": "TempUser1234"},
                )
                assert created_emp.status_code == 201, created_emp.text

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
            ) as emp_browser:
                await login(emp_browser, "temp_rep", "TempUser1234")
                emp_pat = (
                    await emp_browser.post(f"{PREFIX}/api-tokens", json={"name": "Rep Token", "expires_in_days": 5})
                ).json()["token"]

            async with _pat_client(app, admin_pat) as admin_dsh:
                disable_resp = await admin_dsh.patch(
                    f"{PREFIX}/accounts/temp_rep",
                    json={"disabled": True},
                )
                assert disable_resp.status_code == 200

            async with _pat_client(app, emp_pat) as emp_dsh:
                # update_org_account(disabled=True) 会同时吊销其 api_tokens，返回 401
                r = await emp_dsh.get(f"{PREFIX}/session")
                assert r.status_code == 401

            async with _pat_client(app, admin_pat) as admin_dsh:
                del_emp = await admin_dsh.delete(f"{PREFIX}/accounts/temp_rep")
                assert del_emp.status_code == 204

            # 销售自己吊销自己的令牌后变为 401
            async with _pat_client(app, sales_pat) as sales_dsh:
                toks = (await sales_dsh.get(f"{PREFIX}/api-tokens")).json()
                assert toks[0]["last_used_at"] is not None
                del_resp = await sales_dsh.delete(f"{PREFIX}/api-tokens/{toks[0]['token_id']}")
                assert del_resp.status_code == 204
                after_revoke = await sales_dsh.get(f"{PREFIX}/session")
                assert after_revoke.status_code == 401

                # 无效或伪造 PAT 也应返回 401（绝不回退到 oidc_not_configured）
            async with _pat_client(app, "sp_pat_invalid_token_xyz") as bad_dsh:
                bad_resp = await bad_dsh.get(f"{PREFIX}/session")
                assert bad_resp.status_code == 401
                assert bad_resp.json()["code"] == "invalid_api_token"

    asyncio.run(run())
