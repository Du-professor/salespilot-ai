import asyncio
import json

import httpx
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.contracts.skills import SkillMcpToolBinding
from app.main import create_app
from app.rag import HashingEmbeddings, RagSettings, SqliteRagEngine
from app.settings import Settings

from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B, PREFIX, browser, login

SKILLS = f"{PREFIX}/skills"
MCP_SERVERS = f"{PREFIX}/mcp-servers"
ROLES = f"{PREFIX}/sales-roles"
ACCOUNTS = f"{PREFIX}/accounts"


def _engine(tmp_path):
    settings = RagSettings(
        index_path=tmp_path / "batch-b-rag.sqlite3",
        embedding_provider="hash",
        chat_provider="template",
        max_retries=0,
    )
    return SqliteRagEngine(settings, embedder=HashingEmbeddings(settings.embedding_dimensions), chat=None)


def _app(tmp_path, *, fernet_key: str | None = None, transport=None, **extra):
    fields = {
        "database_path": tmp_path / "batch-b.sqlite3",
        "web_origins": (ORIGIN,),
        "demo_password_a": PASSWORD_A,
        "demo_password_b": PASSWORD_B,
        **extra,
    }
    if fernet_key is not None:
        fields["model_config_key"] = SecretStr(fernet_key)
    return create_app(Settings(**fields), rag_engine=_engine(tmp_path), mcp_http_transport=transport)


def test_builtin_skills_lifecycle_version_rollback_and_role_isolation(tmp_path):
    async def scenario():
        app = _app(tmp_path)
        async with app.router.lifespan_context(app):
            async with browser(app) as admin_client, browser(app) as ipc_client, browser(app) as general_client:
                await login(admin_client, "sales-a")

                # 1. 管理员列表自动补齐 5 个内置 SKILL.md 模板
                catalog = await admin_client.get(SKILLS)
                assert catalog.status_code == 200, catalog.text
                items = catalog.json()["skills"]
                slugs = {item["slug"] for item in items}
                assert {"compare", "bom", "compliance", "objection", "rfq-parse"}.issubset(slugs)
                skill_by_slug = {item["slug"]: item for item in items}

                # 2. 创建销售角色并限定 /compliance 仅对 industrial_sales 可见，下架 /objection
                role_resp = await admin_client.post(
                    ROLES,
                    json={
                        "role_key": "industrial_sales",
                        "name_zh": "工控销售",
                        "name_en": "Industrial Sales",
                        "description": "工控合规核查授权",
                        "knowledge_base_ids": [],
                    },
                )
                assert role_resp.status_code == 201, role_resp.text

                for username, assigned in (("ipc-sales", ["industrial_sales"]), ("std-sales", [])):
                    acc = await admin_client.post(
                        ACCOUNTS,
                        json={
                            "username": username,
                            "role": "sales",
                            "password": "SalesUserPass_123!",
                            "sales_roles": assigned,
                        },
                    )
                    assert acc.status_code == 201, acc.text

                dis_resp = await admin_client.patch(
                    f"{SKILLS}/{skill_by_slug['objection']['skill_id']}",
                    json={"status": "disabled", "allowed_roles": []},
                )
                assert dis_resp.status_code == 200, dis_resp.text

                comp_resp = await admin_client.patch(
                    f"{SKILLS}/{skill_by_slug['compliance']['skill_id']}",
                    json={"status": "published", "allowed_roles": ["industrial_sales"]},
                )
                assert comp_resp.status_code == 200, comp_resp.text

                # 3. 验证不同角色销售调用 /skills/available 可见范围隔离
                await login(ipc_client, "ipc-sales", "SalesUserPass_123!")
                await login(general_client, "std-sales", "SalesUserPass_123!")

                ipc_avail = {s["slug"] for s in (await ipc_client.get(f"{SKILLS}/available")).json()["skills"]}
                gen_avail = {s["slug"] for s in (await general_client.get(f"{SKILLS}/available")).json()["skills"]}

                assert "objection" not in ipc_avail
                assert "objection" not in gen_avail
                assert "compliance" in ipc_avail
                assert "compliance" not in gen_avail

                # 4. 内置技能受保护不可硬删除
                del_builtin = await admin_client.delete(f"{SKILLS}/{skill_by_slug['compare']['skill_id']}")
                assert del_builtin.status_code == 409
                assert del_builtin.json()["code"] == "builtin_skill_protected"

                # 5. 创建自定义技能 -> 导入 SKILL.md 升级 v2 -> 发布 v3 -> 验证历史不可变并一键回滚至 v1
                created = await admin_client.post(
                    SKILLS,
                    json={
                        "slug": "warranty-check",
                        "status": "published",
                        "allowed_roles": [],
                        "spec": {
                            "name_zh": "质保条款核查 v1",
                            "name_en": "Warranty Check v1",
                            "summary_zh": "初版质保核查",
                            "summary_en": "Initial warranty check",
                            "prompt_template_zh": "核查 3 年质保范围。",
                            "prompt_template_en": "Check 3-year warranty coverage.",
                            "output_format": "checklist",
                            "bound_mcp_tools": [],
                            "changelog": "初始版本 v1",
                        },
                    },
                )
                assert created.status_code == 201, created.text
                custom_id = created.json()["skill"]["skill_id"]

                md_v2 = """---
slug: warranty-check
name_zh: 质保条款核查 v2
name_en: Warranty Check v2
summary_zh: 通过 Markdown 升级第二版
summary_en: Upgraded via Markdown
output_format: table
---

## Prompt (zh-CN)
以表格输出标准质保与延保选项。

## Prompt (en-US)
Output standard and extended warranty options as a table.
"""
                imp = await admin_client.post(
                    f"{SKILLS}/import-md",
                    json={"raw_skill_md": md_v2, "status": "published", "allowed_roles": []},
                )
                assert imp.status_code == 201, imp.text
                assert imp.json()["skill"]["active_version"] == 2
                assert imp.json()["skill"]["latest_version"] == 2

                v3 = await admin_client.post(
                    f"{SKILLS}/{custom_id}/versions",
                    json={
                        "activate": True,
                        "spec": {
                            "name_zh": "质保条款核查 v3",
                            "name_en": "Warranty Check v3",
                            "summary_zh": "第三版",
                            "summary_en": "Third edition",
                            "prompt_template_zh": "核查海外与国内差异化质保。",
                            "prompt_template_en": "Check regional warranty terms.",
                            "output_format": "markdown",
                            "bound_mcp_tools": [],
                            "changelog": "新增海外条款",
                        },
                    },
                )
                assert v3.status_code == 201, v3.text
                detail = v3.json()
                assert detail["skill"]["active_version"] == 3
                assert [v["version"] for v in detail["versions"]] == [3, 2, 1]
                assert detail["versions"][-1]["name_zh"] == "质保条款核查 v1"

                # 一键回滚至 v1
                rb = await admin_client.post(
                    f"{SKILLS}/{custom_id}/activate-version",
                    json={"version": 1},
                )
                assert rb.status_code == 200, rb.text
                assert rb.json()["skill"]["active_version"] == 1
                assert rb.json()["skill"]["current_version"]["name_zh"] == "质保条款核查 v1"

                gen_skills = (await general_client.get(f"{SKILLS}/available")).json()["skills"]
                w_item = next(s for s in gen_skills if s["slug"] == "warranty-check")
                assert w_item["active_version"] == 1
                assert w_item["name_zh"] == "质保条款核查 v1"

                # 自定义技能支持删除
                del_custom = await admin_client.delete(f"{SKILLS}/{custom_id}")
                assert del_custom.status_code == 204

    asyncio.run(scenario())


def test_mcp_server_ssrf_encryption_and_embedded_sync(tmp_path):
    captured_auth_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization")
        if auth:
            captured_auth_headers.append(auth)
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
                                "description": "查询型号实时库存与标准交期",
                                "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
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
                    "result": {"content": [{"type": "text", "text": "IPC200-Q670 当前现货 18 台，交期 3 个工作日。"}]},
                },
            )
        return httpx.Response(404, json={"error": "unknown"})

    async def scenario():
        fernet_key = Fernet.generate_key().decode("ascii")
        transport = httpx.MockTransport(handler)
        app = _app(tmp_path, fernet_key=fernet_key, transport=transport)
        async with app.router.lifespan_context(app):
            async with browser(app) as admin_client:
                await login(admin_client, "sales-a")

                # 1. SSRF 拦截回环、云元数据及未授权内网
                for blocked_url in (
                    "http://127.0.0.1:9999/mcp",
                    "http://localhost:8000/mcp",
                    "http://169.254.169.254/latest/meta-data",
                    "http://192.168.1.50/mcp",
                ):
                    bad = await admin_client.post(
                        MCP_SERVERS,
                        json={
                            "name": "bad-ssrf",
                            "transport": "streamable_http",
                            "endpoint_url": blocked_url,
                            "auth_type": "none",
                            "enabled": True,
                        },
                    )
                    assert bad.status_code == 422, bad.text
                    assert bad.json()["code"] == "mcp_endpoint_ssrf_blocked"

                # 2. 创建合法外网 MCP 服务并加密存储 Token
                secret_token = "top-secret-mcp-token-xyz"
                created = await admin_client.post(
                    MCP_SERVERS,
                    json={
                        "name": "ERP Inventory MCP",
                        "transport": "streamable_http",
                        "endpoint_url": "https://mcp.vendor.example/mcp",
                        "auth_type": "bearer",
                        "auth_header_name": "Authorization",
                        "secret": secret_token,
                        "enabled": True,
                    },
                )
                assert created.status_code == 201, created.text
                srv = created.json()
                assert srv["has_secret"] is True
                assert secret_token not in created.text

                # 数据库字节流中不含明文 Token
                raw_db_bytes = (tmp_path / "batch-b.sqlite3").read_bytes()
                assert secret_token.encode("utf-8") not in raw_db_bytes

                # 3. 同步 MCP 工具列表
                synced = await admin_client.post(f"{MCP_SERVERS}/{srv['server_id']}/sync")
                assert synced.status_code == 200, synced.text
                synced_json = synced.json()
                assert synced_json["last_status"] == "healthy"
                assert [t["name"] for t in synced_json["tools"]] == ["lookup_inventory"]

                # 4. 验证工具运行时解密并带上 Bearer 头成功调用
                call_results = app.state.mcp_skills.invoke_bound_tools(
                    org_id="demo",
                    bindings=(
                        SkillMcpToolBinding(
                            server_id=srv["server_id"],
                            server_name=srv["name"],
                            tool_name="lookup_inventory",
                        ),
                    ),
                    user_query="IPC200-Q670 交期",
                )
                assert len(call_results) == 1
                assert call_results[0].is_error is False
                assert "IPC200-Q670" in call_results[0].content_text
                assert f"Bearer {secret_token}" in captured_auth_headers

    asyncio.run(scenario())


def test_context_forge_gateway_driver_sync_and_rpc(tmp_path):
    calls: list[tuple[str, str, str | None]] = []

    def cf_handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url), request.headers.get("authorization")))
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "healthy"})
        if request.url.path == "/gateways" and request.method == "POST":
            return httpx.Response(201, json={"id": "gw-101"})
        if request.url.path == "/tools" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "tools": [
                        {
                            "name": "query_cad_drawing",
                            "description": "获取 CAD 安装尺寸图",
                            "gatewayId": "gw-101",
                            "inputSchema": {"type": "object"},
                        }
                    ]
                },
            )
        if request.url.path == "/rpc" and request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {"content": [{"type": "text", "text": "安装孔距：220x150mm"}]},
                },
            )
        return httpx.Response(404)

    async def scenario():
        app = _app(
            tmp_path,
            fernet_key=Fernet.generate_key().decode("ascii"),
            transport=httpx.MockTransport(cf_handler),
            mcp_gateway_mode="context_forge",
            mcp_gateway_url="http://mcp-gateway:4444",
            mcp_gateway_token=SecretStr("cf-token-123"),
            mcp_allowed_hosts=("mcp-gateway",),
        )
        async with app.router.lifespan_context(app):
            async with browser(app) as admin_client:
                await login(admin_client, "sales-a")
                listed = await admin_client.get(MCP_SERVERS)
                assert listed.status_code == 200
                gw = listed.json()["gateway"]
                assert gw["active_driver"] == "context_forge"
                assert gw["healthy"] is True

                created = await admin_client.post(
                    MCP_SERVERS,
                    json={
                        "name": "CAD Gateway",
                        "transport": "streamable_http",
                        "endpoint_url": "https://cad.vendor.example/mcp",
                        "auth_type": "none",
                        "enabled": True,
                    },
                )
                assert created.status_code == 201
                srv_id = created.json()["server_id"]

                synced = await admin_client.post(f"{MCP_SERVERS}/{srv_id}/sync")
                assert synced.status_code == 200
                assert synced.json()["tools"][0]["name"] == "query_cad_drawing"

                res = app.state.mcp_skills.invoke_bound_tools(
                    org_id="demo",
                    bindings=(
                        SkillMcpToolBinding(server_id=srv_id, server_name="CAD Gateway", tool_name="query_cad_drawing"),
                    ),
                    user_query="IPC200 尺寸",
                )
                assert len(res) == 1
                assert "220x150mm" in res[0].content_text
                assert any(auth == "Bearer cf-token-123" for _, _, auth in calls)

    asyncio.run(scenario())
