import asyncio
import json

from app.rag import HashingEmbeddings, RagSettings, SqliteRagEngine

from test_rag_workspace import LIBRARY, TURNS, stub_application
from workspace_helpers import PREFIX, browser, login

UPLOAD = f"{PREFIX}/library/documents/upload"
BASES = f"{PREFIX}/library/knowledge-bases"
ROLES = f"{PREFIX}/sales-roles"
ACCOUNTS = f"{PREFIX}/accounts"
PREFS = f"{PREFIX}/preferences"
HISTORY = f"{PREFIX}/recommendations/history"
COURSES = f"{PREFIX}/training/courses"


def _engine(tmp_path):
    settings = RagSettings(
        index_path=tmp_path / "batch-a-rag.sqlite3",
        embedding_provider="hash",
        chat_provider="template",
        max_retries=0,
    )
    return SqliteRagEngine(settings, embedder=HashingEmbeddings(settings.embedding_dimensions), chat=None)


class _FakeChat:
    def compose(self, *, system: str, user: str) -> str:
        return json.dumps(
            {
                "in_catalog": True,
                "status": "needs_input",
                "recommended_models": [],
                "citations": [],
                "answer": "Please share operating temperature and port requirements." if "English" in user else "请补充温度与接口需求。",
            },
            ensure_ascii=False,
        )


async def _upload_and_publish(client, filename: str, text: str, knowledge_base_id: str | None = None) -> str:
    params = {"filename": filename, "version": "v1"}
    if knowledge_base_id:
        params["knowledge_base_id"] = knowledge_base_id
    up = await client.post(
        UPLOAD,
        params=params,
        content=text.encode("utf-8"),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["document_id"]
    pub = await client.post(f"{LIBRARY}/{doc_id}/v1/publish")
    assert pub.status_code == 200, pub.text
    return doc_id


def test_sales_role_kb_visibility_default_and_restricted(tmp_path):
    async def scenario():
        app = stub_application(tmp_path / "rbac.sqlite3", _engine(tmp_path), models_dir=tmp_path / "models")
        async with app.router.lifespan_context(app):
            async with browser(app) as admin_client, browser(app) as ipc_client, browser(app) as it_client:
                await login(admin_client, "sales-a")

                default_doc_id = await _upload_and_publish(
                    admin_client,
                    "default-guide.md",
                    "# 默认通用手册\n型号 SP-DEF-100 通用控制器。\n",
                )

                kb_ipc = (await admin_client.post(
                    BASES,
                    json={"name": "工控专用库", "description": "仅工控销售可见", "embedding_model_id": "workspace-default"},
                )).json()
                ipc_kb_id = kb_ipc["knowledge_base_id"]
                ipc_doc_id = await _upload_and_publish(
                    admin_client,
                    "ipc-200.md",
                    "# IPC200-Q670\n型号 IPC200-Q670 支持双千兆网口与宽温。\n",
                    ipc_kb_id,
                )

                kb_it = (await admin_client.post(
                    BASES,
                    json={"name": "商用终端库", "description": "仅商用销售可见", "embedding_model_id": "workspace-default"},
                )).json()
                it_kb_id = kb_it["knowledge_base_id"]
                it_doc_id = await _upload_and_publish(
                    admin_client,
                    "m70q.md",
                    "# ThinkCentre M70q\n型号 M70q 1L 商用迷你主机。\n",
                    it_kb_id,
                )

                # 将 3 个知识库（含 default）全部切换为按角色受限
                for kb_id in ("default", ipc_kb_id, it_kb_id):
                    acl_resp = await admin_client.put(
                        f"{BASES}/{kb_id}/acl",
                        json={"access_policy": "restricted", "grants": []},
                    )
                    assert acl_resp.status_code == 200, acl_resp.text

                # 新建两个销售业务角色并绑定各自可见知识库
                assert (await admin_client.post(
                    ROLES,
                    json={
                        "role_key": "ipc_sales",
                        "name_zh": "工控销售",
                        "name_en": "IPC Sales",
                        "description": "只看工控库",
                        "permissions": {
                            "can_use_selection": True,
                            "can_view_history": True,
                            "can_export_reports": True,
                            "can_download_manuals": True,
                            "can_use_training": True,
                        },
                        "knowledge_base_ids": [ipc_kb_id],
                    },
                )).status_code == 201

                assert (await admin_client.post(
                    ROLES,
                    json={
                        "role_key": "it_sales",
                        "name_zh": "商用销售",
                        "name_en": "Commercial IT Sales",
                        "description": "只看商用终端库与默认库",
                        "permissions": {
                            "can_use_selection": True,
                            "can_view_history": True,
                            "can_export_reports": True,
                            "can_download_manuals": True,
                            "can_use_training": True,
                        },
                        "knowledge_base_ids": ["default", it_kb_id],
                    },
                )).status_code == 201

                assert (await admin_client.post(
                    ACCOUNTS,
                    json={"username": "ipc-user", "role": "sales", "password": "Password123!", "sales_roles": ["ipc_sales"]},
                )).status_code == 201
                assert (await admin_client.post(
                    ACCOUNTS,
                    json={"username": "it-user", "role": "sales", "password": "Password123!", "sales_roles": ["it_sales"]},
                )).status_code == 201

                ipc_session = (await login(ipc_client, "ipc-user", "Password123!")).json()
                assert ipc_session["sales_roles"] == ["ipc_sales"]
                it_session = (await login(it_client, "it-user", "Password123!")).json()
                assert it_session["sales_roles"] == ["it_sales"]

                # 校验知识库列表与默认库受限隔离
                ipc_visible = [item["knowledge_base_id"] for item in (await ipc_client.get(BASES)).json()]
                assert ipc_visible == [ipc_kb_id]
                assert "default" not in ipc_visible and it_kb_id not in ipc_visible

                it_visible = {item["knowledge_base_id"] for item in (await it_client.get(BASES)).json()}
                assert it_visible == {"default", it_kb_id}

                # ipc-user 无权下载 it_doc 或 default_doc，也无权在 it_kb_id/default 发起选型，但可访问 ipc_doc
                assert (await ipc_client.get(f"{LIBRARY}/{it_doc_id}/v1/file")).status_code == 404
                assert (await ipc_client.get(f"{LIBRARY}/{default_doc_id}/v1/file")).status_code == 404
                assert (await ipc_client.get(f"{LIBRARY}/{ipc_doc_id}/v1/file")).status_code == 200
                assert (await ipc_client.post(
                    TURNS,
                    json={"conversation_id": "c-blocked", "client_request_id": "req-b1", "knowledge_base_id": it_kb_id, "text": "需要商用主机"},
                )).status_code == 404
                assert (await ipc_client.post(
                    TURNS,
                    json={"conversation_id": "c-blocked-def", "client_request_id": "req-b2", "text": "需要默认库产品"},
                )).status_code == 404

                allowed_turn = await ipc_client.post(
                    TURNS,
                    json={"conversation_id": "c-ok", "client_request_id": "req-ok1", "knowledge_base_id": ipc_kb_id, "text": "需要双千兆网口工控机"},
                )
                assert allowed_turn.status_code == 200, allowed_turn.text

    asyncio.run(scenario())


def test_sales_role_feature_permission_enforcement_and_recovery(tmp_path):
    async def scenario():
        app = stub_application(tmp_path / "perms.sqlite3", _engine(tmp_path), models_dir=tmp_path / "models")
        async with app.router.lifespan_context(app):
            async with browser(app) as admin_client, browser(app) as partner_client:
                await login(admin_client, "sales-a")
                doc_id = await _upload_and_publish(
                    admin_client,
                    "partner-spec.md",
                    "# SP-PARTNER-1\n型号 SP-PARTNER-1 双网口工控机。工作温度 -20℃ 至 60℃。\n",
                )

                assert (await admin_client.post(
                    ROLES,
                    json={
                        "role_key": "restricted_partner",
                        "name_zh": "受限渠道",
                        "name_en": "Restricted Partner",
                        "description": "禁用手册下载与报告导出",
                        "permissions": {
                            "can_use_selection": True,
                            "can_view_history": False,
                            "can_export_reports": False,
                            "can_download_manuals": False,
                            "can_use_training": False,
                        },
                        "knowledge_base_ids": [],
                    },
                )).status_code == 201
                assert (await admin_client.post(
                    ACCOUNTS,
                    json={"username": "partner-1", "role": "sales", "password": "Password123!", "sales_roles": ["restricted_partner"]},
                )).status_code == 201

                sess = (await login(partner_client, "partner-1", "Password123!")).json()
                assert "selection:run" in sess["permissions"]
                assert "manual:download" not in sess["permissions"]

                turn = await partner_client.post(
                    TURNS,
                    json={"conversation_id": "p-conv-1", "client_request_id": "p-req-1", "text": "需要双网口工控机，工作温度 -20℃ 至 60℃，请附推荐报告"},
                )
                assert turn.status_code == 200, turn.text
                turn_id = turn.json()["turn_id"]

                assert (await partner_client.get(f"{LIBRARY}/{doc_id}/v1/file")).status_code == 403
                assert (await partner_client.get(HISTORY)).status_code == 403
                assert (await partner_client.get(f"{HISTORY}/{turn_id}/report.md")).status_code == 403
                assert (await partner_client.get(COURSES)).status_code == 403

                # 管理员放开权限后立即生效
                assert (await admin_client.put(
                    f"{ROLES}/restricted_partner",
                    json={
                        "name_zh": "受限渠道（已放行）",
                        "name_en": "Partner Enabled",
                        "description": "放行全部能力",
                        "permissions": {
                            "can_use_selection": True,
                            "can_view_history": True,
                            "can_export_reports": True,
                            "can_download_manuals": True,
                            "can_use_training": True,
                        },
                        "knowledge_base_ids": [],
                    },
                )).status_code == 200

                assert (await partner_client.get(f"{LIBRARY}/{doc_id}/v1/file")).status_code == 200
                assert (await partner_client.get(HISTORY)).status_code == 200
                assert (await partner_client.get(COURSES)).status_code == 200

    asyncio.run(scenario())


def test_user_preferences_persistence_and_en_locale_selection(tmp_path):
    async def scenario():
        app = stub_application(tmp_path / "prefs.sqlite3", _engine(tmp_path), models_dir=tmp_path / "models")
        async with app.router.lifespan_context(app):
            app.state.model_configs.chat_for_org = lambda org_id, config_id=None: _FakeChat()
            async with browser(app) as client:
                await login(client, "sales-a")
                initial = await client.get(PREFS)
                assert initial.status_code == 200
                assert initial.json() == {
                    "locale": "zh-CN",
                    "default_knowledge_base_id": None,
                    "slash_hint_enabled": True,
                }

                saved = await client.put(
                    PREFS,
                    json={"locale": "en-US", "default_knowledge_base_id": "default", "slash_hint_enabled": False},
                )
                assert saved.status_code == 200
                assert saved.json()["locale"] == "en-US"
                assert saved.json()["slash_hint_enabled"] is False

                reloaded = await client.get(PREFS)
                assert reloaded.status_code == 200
                assert reloaded.json() == saved.json()

                await _upload_and_publish(client, "en-ipc.md", "# SP-EN-900\nSP-EN-900 dual GigE industrial PC.\n")
                en_turn = await client.post(
                    TURNS,
                    json={
                        "conversation_id": "en-conv-1",
                        "client_request_id": "en-req-1",
                        "text": "Need an industrial PC",
                        "locale": "en-US",
                    },
                )
                assert en_turn.status_code == 200, en_turn.text

    asyncio.run(scenario())
