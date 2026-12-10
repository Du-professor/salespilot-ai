import asyncio
import json

import httpx
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.main import create_app
from app.rag import HashingEmbeddings, RagSettings, SqliteRagEngine
from app.settings import Settings

from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B, PREFIX, browser, login

UPLOAD = f"{PREFIX}/library/documents/upload"
LIBRARY = f"{PREFIX}/library/documents"
TURNS = f"{PREFIX}/recommendations/turns"
HISTORY = f"{PREFIX}/recommendations/history"
SKILLS = f"{PREFIX}/skills"
MCP_SERVERS = f"{PREFIX}/mcp-servers"
ROLES = f"{PREFIX}/sales-roles"
ACCOUNTS = f"{PREFIX}/accounts"


class _RecordingChat:
    def __init__(self):
        self.prompts: list[str] = []

    def compose(self, *, system: str, user: str) -> str:
        self.prompts.append(user)
        excerpt = "型号 IPC200-Q670 配备双千兆网口，支持宽温 -20~60°C 运行。"
        return json.dumps(
            {
                "status": "recommended",
                "recommended_models": ["IPC200-Q670"],
                "answer": "推荐 IPC200-Q670，支持双千兆网口与宽温运行，已按技能模板组织输出。",
                "citations": [{"chunk_id": self._extract_chunk_id(user), "excerpt": excerpt}],
            },
            ensure_ascii=False,
        )

    @staticmethod
    def _extract_chunk_id(user_prompt: str) -> str:
        for token in user_prompt.split():
            if token.startswith("chunk_id="):
                return token.split("=", 1)[1].strip()
        return ""


def _app_with_chat(tmp_path, *, chat, fernet_key: str | None = None, transport=None):
    rag_settings = RagSettings(
        index_path=tmp_path / "batch-c-rag.sqlite3",
        embedding_provider="hash",
        chat_provider="template",
        max_retries=0,
    )
    engine = SqliteRagEngine(
        rag_settings,
        embedder=HashingEmbeddings(rag_settings.embedding_dimensions),
        chat=chat,
    )
    fields = {
        "database_path": tmp_path / "batch-c.sqlite3",
        "web_origins": (ORIGIN,),
        "demo_password_a": PASSWORD_A,
        "demo_password_b": PASSWORD_B,
    }
    if fernet_key is not None:
        fields["model_config_key"] = SecretStr(fernet_key)
    return create_app(Settings(**fields), rag_engine=engine, mcp_http_transport=transport)


async def _publish_ipc_manual(client) -> None:
    content = (
        "# IPC200-Q670 产品手册\n"
        "型号 IPC200-Q670 配备双千兆网口，支持宽温 -20~60°C 运行。\n"
    ).encode("utf-8")
    up = await client.post(
        UPLOAD,
        params={"filename": "ipc200-manual.md", "version": "v1"},
        content=content,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["document_id"]
    pub = await client.post(f"{LIBRARY}/{doc_id}/v1/publish")
    assert pub.status_code == 200, pub.text


def test_slash_skill_selection_permissions_and_version_rollback(tmp_path):
    chat = _RecordingChat()

    async def scenario():
        app = _app_with_chat(tmp_path, chat=chat)
        async with app.router.lifespan_context(app):
            async with browser(app) as admin_client, browser(app) as ipc_client, browser(app) as std_client:
                await login(admin_client, "sales-a")
                await _publish_ipc_manual(admin_client)

                catalog = (await admin_client.get(SKILLS)).json()["skills"]
                by_slug = {item["slug"]: item for item in catalog}

                # 创建角色并将 /compliance 设为仅工控销售可见，将 /objection 下架
                r = await admin_client.post(
                    ROLES,
                    json={
                        "role_key": "industrial_sales",
                        "name_zh": "工控销售",
                        "name_en": "Industrial Sales",
                        "description": "工控合规核查角色",
                        "knowledge_base_ids": [],
                    },
                )
                assert r.status_code == 201, r.text

                for uname, assigned in (("ipc-sales", ["industrial_sales"]), ("std-sales", [])):
                    u = await admin_client.post(
                        ACCOUNTS,
                        json={
                            "username": uname,
                            "role": "sales",
                            "password": "SalesPass_C2026!",
                            "sales_roles": assigned,
                        },
                    )
                    assert u.status_code == 201, u.text

                await admin_client.patch(
                    f"{SKILLS}/{by_slug['compliance']['skill_id']}",
                    json={"status": "published", "allowed_roles": ["industrial_sales"]},
                )
                await admin_client.patch(
                    f"{SKILLS}/{by_slug['objection']['skill_id']}",
                    json={"status": "disabled", "allowed_roles": []},
                )

                # 为 /compare 发布 v2 并激活
                compare_id = by_slug["compare"]["skill_id"]
                v2_resp = await admin_client.post(
                    f"{SKILLS}/{compare_id}/versions",
                    json={
                        "activate": True,
                        "spec": {
                            "name_zh": "多型号参数对比表",
                            "name_en": "Multi-Model Spec Comparison",
                            "summary_zh": "含第二版对比字段",
                            "summary_en": "v2 comparison matrix",
                            "prompt_template_zh": "V2_MATRIX_MARKER：按宽温与双千兆网口字段对比。",
                            "prompt_template_en": "V2_MATRIX_MARKER: Compare wide-temp and dual-GbE specs.",
                            "output_format": "table",
                            "bound_mcp_tools": [],
                            "changelog": "升级对比模板 v2",
                        },
                    },
                )
                assert v2_resp.status_code == 201, v2_resp.text

                await login(std_client, "std-sales", "SalesPass_C2026!")
                await login(ipc_client, "ipc-sales", "SalesPass_C2026!")

                # 1. 未授权销售尝试通过 skill_id 或手敲 /compliance 调用，均返回 403
                deny_id = await std_client.post(
                    TURNS,
                    json={
                        "conversation_id": "conv-deny-1",
                        "client_request_id": "req-deny-1",
                        "skill_id": by_slug["compliance"]["skill_id"],
                        "text": "请帮我核查宽温参数",
                    },
                )
                assert deny_id.status_code == 403, deny_id.text
                assert deny_id.json()["code"] == "skill_forbidden"

                deny_slash = await std_client.post(
                    TURNS,
                    json={
                        "conversation_id": "conv-deny-2",
                        "client_request_id": "req-deny-2",
                        "text": "/compliance 请帮我核查双千兆网口",
                    },
                )
                assert deny_slash.status_code == 403, deny_slash.text
                assert deny_slash.json()["code"] == "skill_forbidden"

                # 2. 已下架技能返回 409
                deny_disabled = await std_client.post(
                    TURNS,
                    json={
                        "conversation_id": "conv-deny-3",
                        "client_request_id": "req-deny-3",
                        "skill_id": by_slug["objection"]["skill_id"],
                        "text": "如何回应交期异议",
                    },
                )
                assert deny_disabled.status_code == 409, deny_disabled.text
                assert deny_disabled.json()["code"] == "skill_not_published"

                # 3. 授权销售调用 /compare v2，验证 invoked_skill 与 Prompt 注入 v2 模板
                ok_v2 = await ipc_client.post(
                    TURNS,
                    json={
                        "conversation_id": "conv-ok-1",
                        "client_request_id": "req-ok-v2",
                        "skill_id": compare_id,
                        "text": "有哪些支持双千兆网口宽温的工控机？",
                    },
                )
                assert ok_v2.status_code == 200, ok_v2.text
                t_v2 = ok_v2.json()
                assert t_v2["status"] == "recommended"
                assert t_v2["models"] == ["IPC200-Q670"]
                assert t_v2["invoked_skill"]["slug"] == "compare"
                assert t_v2["invoked_skill"]["version"] == 2
                assert "V2_MATRIX_MARKER" in chat.prompts[-1]

                # 4. 管理员一键回滚至 v1 后，销售手敲 /compare 立即使用 v1 模板
                rb = await admin_client.post(f"{SKILLS}/{compare_id}/activate-version", json={"version": 1})
                assert rb.status_code == 200, rb.text

                ok_v1 = await ipc_client.post(
                    TURNS,
                    json={
                        "conversation_id": "conv-ok-2",
                        "client_request_id": "req-ok-v1",
                        "text": "/compare 哪款型号支持双千兆网口与宽温？",
                    },
                )
                assert ok_v1.status_code == 200, ok_v1.text
                t_v1 = ok_v1.json()
                assert t_v1["invoked_skill"]["slug"] == "compare"
                assert t_v1["invoked_skill"]["version"] == 1
                assert "V2_MATRIX_MARKER" not in chat.prompts[-1]

    asyncio.run(scenario())


def test_slash_skill_with_mcp_tool_and_report_export(tmp_path):
    chat = _RecordingChat()

    def mcp_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        if method == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": "2024-11-05"}})
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "tools": [
                            {
                                "name": "lookup_inventory",
                                "description": "查询实时库存",
                                "inputSchema": {"type": "object"},
                                "annotations": {"readOnlyHint": True},
                            }
                        ]
                    },
                },
            )
        if method == "tools/call":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {"content": [{"type": "text", "text": "IPC200-Q670 仓库现货 22 台，预计 3 个工作日发货。"}]},
                },
            )
        return httpx.Response(404)

    async def scenario():
        fernet_key = Fernet.generate_key().decode("ascii")
        app = _app_with_chat(
            tmp_path,
            chat=chat,
            fernet_key=fernet_key,
            transport=httpx.MockTransport(mcp_handler),
        )
        async with app.router.lifespan_context(app):
            async with browser(app) as admin_client:
                await login(admin_client, "sales-a")
                await _publish_ipc_manual(admin_client)

                # 接入并同步 MCP 服务
                srv_resp = await admin_client.post(
                    MCP_SERVERS,
                    json={
                        "name": "ERP Stock",
                        "transport": "streamable_http",
                        "endpoint_url": "https://erp.vendor.example/mcp",
                        "auth_type": "bearer",
                        "secret": "erp-secret-token",
                        "enabled": True,
                    },
                )
                assert srv_resp.status_code == 201, srv_resp.text
                srv_id = srv_resp.json()["server_id"]
                sync_resp = await admin_client.post(f"{MCP_SERVERS}/{srv_id}/sync")
                assert sync_resp.status_code == 200, sync_resp.text

                catalog = (await admin_client.get(SKILLS)).json()["skills"]
                bom_skill = next(s for s in catalog if s["slug"] == "bom")
                upd = await admin_client.post(
                    f"{SKILLS}/{bom_skill['skill_id']}/versions",
                    json={
                        "activate": True,
                        "spec": {
                            "name_zh": "标准配置与配件清单",
                            "name_en": "BOM & Accessory Checklist",
                            "summary_zh": "自动联动 ERP 库存生成 BOM 清单",
                            "summary_en": "BOM checklist with ERP stock",
                            "prompt_template_zh": "结合库存查询结果列出推荐 BOM 清单。",
                            "prompt_template_en": "List BOM checklist with inventory data.",
                            "output_format": "checklist",
                            "bound_mcp_tools": [
                                {"server_id": srv_id, "server_name": "ERP Stock", "tool_name": "lookup_inventory"}
                            ],
                            "changelog": "绑定库存工具",
                        },
                    },
                )
                assert upd.status_code == 201, upd.text

                turn_resp = await admin_client.post(
                    TURNS,
                    json={
                        "conversation_id": "conv-bom-1",
                        "client_request_id": "req-bom-1",
                        "skill_id": bom_skill["skill_id"],
                        "text": "客户需要双千兆网口宽温工控机配置清单",
                    },
                )
                assert turn_resp.status_code == 200, turn_resp.text
                turn = turn_resp.json()
                assert turn["status"] == "recommended"
                assert turn["has_report"] is True
                assert turn["invoked_skill"]["slug"] == "bom"
                assert turn["invoked_skill"]["mcp_tools_called"] == ["lookup_inventory"]
                assert "仓库现货 22 台" in chat.prompts[-1]

                # 验证报告导出带出调用技能信息
                rep = await admin_client.get(f"{HISTORY}/{turn['turn_id']}/report.md")
                assert rep.status_code == 200, rep.text
                assert "## 调用技能" in rep.text
                assert "/bom" in rep.text

    asyncio.run(scenario())
