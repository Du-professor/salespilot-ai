import asyncio
import json

from app.infrastructure.sqlite import Database
from app.main import create_app
from app.rag import HashingEmbeddings, RagSettings, SqliteRagEngine
from app.settings import Settings

from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B, PREFIX, browser, login

UPLOAD = f"{PREFIX}/library/documents/upload"
LIBRARY = f"{PREFIX}/library/documents"
BROWSER = f"{PREFIX}/library/browser"
FOLDERS = f"{PREFIX}/library/folders"
ROLES = f"{PREFIX}/sales-roles"
ACCOUNTS = f"{PREFIX}/accounts"
TURNS = f"{PREFIX}/recommendations/turns"
HISTORY = f"{PREFIX}/recommendations/history"


class _RecordingChat:
    def __init__(self):
        self.prompts: list[str] = []

    def compose(self, *, system: str, user: str) -> str:
        self.prompts.append(user)
        if "SECRET_TEST_9988" in user:
            excerpt = "型号 SP-MIL-300 属于军工保密型式试验报告，极限冲击测试 SECRET_TEST_9988。"
            model = "SP-MIL-300"
        elif "Ex 防爆" in user:
            excerpt = "型号 SP-EX-200 通过内部 Ex 防爆压力测试，支持双千兆网口。"
            model = "SP-EX-200"
        else:
            excerpt = "型号 SP-CE-100 具备欧盟 CE 认证与宽温工作特性。"
            model = "SP-CE-100"
        return json.dumps(
            {
                "status": "recommended",
                "recommended_models": [model],
                "answer": f"推荐 {model}，符合您的需求。",
                "citations": [{"chunk_id": self._chunk_for(user, excerpt), "excerpt": excerpt}],
            },
            ensure_ascii=False,
        )

    @staticmethod
    def _chunk_for(user: str, excerpt: str) -> str:
        blocks = user.split("[")
        for block in blocks[1:]:
            if excerpt[:10] in block:
                for token in block.split():
                    if token.startswith("chunk_id="):
                        return token.split("=", 1)[1].strip()
        for token in user.split():
            if token.startswith("chunk_id="):
                return token.split("=", 1)[1].strip()
        return ""


def _app_with_chat(tmp_path, *, chat):
    rag_settings = RagSettings(
        index_path=tmp_path / "batch-d-rag.sqlite3",
        embedding_provider="hash",
        chat_provider="template",
        max_retries=0,
    )
    engine = SqliteRagEngine(
        rag_settings,
        embedder=HashingEmbeddings(rag_settings.embedding_dimensions),
        chat=chat,
    )
    return create_app(
        Settings(
            database_path=tmp_path / "batch-d.sqlite3",
            web_origins=(ORIGIN,),
            demo_password_a=PASSWORD_A,
            demo_password_b=PASSWORD_B,
        ),
        rag_engine=engine,
    )


async def _upload_publish(client, *, filename: str, text: str, folder_id: str | None = None) -> str:
    params = {"filename": filename, "version": "v1"}
    if folder_id:
        params["folder_id"] = folder_id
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


def test_three_level_folder_inheritance_and_document_clearance_prefilter(tmp_path):
    chat = _RecordingChat()

    async def scenario():
        app = _app_with_chat(tmp_path, chat=chat)
        async with app.router.lifespan_context(app):
            async with (
                browser(app) as admin_c,
                browser(app) as partner_c,
                browser(app) as ipc_c,
                browser(app) as se_c,
            ):
                await login(admin_c, "sales-a")

                # 1. 创建三级密级销售角色与对应账号
                for role_key, name_zh, name_en, level in (
                    ("channel_partner", "渠道合作伙伴", "Channel Partner", "standard"),
                    ("industrial_sales", "工控销售", "Industrial Sales", "internal"),
                    ("presales_se", "售前技术支持", "Pre-Sales SE", "confidential"),
                ):
                    r = await admin_c.post(
                        ROLES,
                        json={
                            "role_key": role_key,
                            "name_zh": name_zh,
                            "name_en": name_en,
                            "description": name_en,
                            "max_access_level": level,
                            "knowledge_base_ids": ["default"],
                        },
                    )
                    assert r.status_code == 201, r.text

                for uname, role_key in (
                    ("partner-u", "channel_partner"),
                    ("ipc-u", "industrial_sales"),
                    ("se-u", "presales_se"),
                ):
                    acc = await admin_c.post(
                        ACCOUNTS,
                        json={
                            "username": uname,
                            "role": "sales",
                            "password": "SalesUser_D2026!",
                            "sales_roles": [role_key],
                        },
                    )
                    assert acc.status_code == 201, acc.text

                # 2. 创建父子文件夹（父目录受限：仅 industrial_sales 与 presales_se；子目录继承父目录）
                f_pub = (await admin_c.post(FOLDERS, json={"name": "通用认证"})).json()["folder_id"]
                f_cert = (await admin_c.post(FOLDERS, json={"name": "认证中心"})).json()["folder_id"]
                f_ex = (await admin_c.post(FOLDERS, json={"name": "防爆检测子目录", "parent_id": f_cert})).json()["folder_id"]

                acl_folder = await admin_c.put(
                    f"{FOLDERS}/{f_cert}/acl",
                    json={"access_policy": "restricted", "allowed_roles": ["industrial_sales", "presales_se"]},
                )
                assert acl_folder.status_code == 200, acl_folder.text
                assert acl_folder.json()["access_policy"] == "restricted"

                # 3. 上传发布三份不同目录与密级的文档
                doc_a = await _upload_publish(
                    admin_c,
                    filename="sp-ce-100.md",
                    folder_id=f_pub,
                    text="# SP-CE-100\n型号 SP-CE-100 具备欧盟 CE 认证与宽温工作特性。\n",
                )
                doc_b = await _upload_publish(
                    admin_c,
                    filename="sp-ex-200.md",
                    folder_id=f_ex,
                    text="# SP-EX-200\n型号 SP-EX-200 通过内部 Ex 防爆压力测试，支持双千兆网口。\n",
                )
                doc_c = await _upload_publish(
                    admin_c,
                    filename="sp-mil-300.md",
                    folder_id=f_ex,
                    text="# SP-MIL-300\n型号 SP-MIL-300 属于军工保密型式试验报告，极限冲击测试 SECRET_TEST_9988。\n",
                )

                assert (await admin_c.put(f"{LIBRARY}/{doc_b}/acl", json={"access_level": "internal", "allowed_roles": []})).status_code == 200
                assert (await admin_c.put(f"{LIBRARY}/{doc_c}/acl", json={"access_level": "confidential", "allowed_roles": []})).status_code == 200

                # 4. 验证三类角色的目录浏览与原件下载隔离
                await login(partner_c, "partner-u", "SalesUser_D2026!")
                await login(ipc_c, "ipc-u", "SalesUser_D2026!")
                await login(se_c, "se-u", "SalesUser_D2026!")

                p_browser = (await partner_c.get(BROWSER)).json()
                assert [d["document_id"] for d in p_browser["documents"]] == [doc_a]
                assert [f["folder_id"] for f in p_browser["folders"]] == [f_pub]
                assert (await partner_c.get(f"{LIBRARY}/{doc_b}/v1/file")).status_code == 404
                assert (await partner_c.get(f"{LIBRARY}/{doc_c}/v1/file")).status_code == 404

                i_browser = (await ipc_c.get(BROWSER)).json()
                assert {d["document_id"] for d in i_browser["documents"]} == {doc_a, doc_b}
                assert {f["folder_id"] for f in i_browser["folders"]} == {f_pub, f_cert, f_ex}
                assert (await ipc_c.get(f"{LIBRARY}/{doc_b}/v1/file")).status_code == 200
                assert (await ipc_c.get(f"{LIBRARY}/{doc_c}/v1/file")).status_code == 404

                s_browser = (await se_c.get(BROWSER)).json()
                assert {d["document_id"] for d in s_browser["documents"]} == {doc_a, doc_b, doc_c}
                assert (await se_c.get(f"{LIBRARY}/{doc_c}/v1/file")).status_code == 200

                # 5. 验证检索前过滤（Pre-filtering）：ipc-u 查询极限冲击测试时，LLM 绝不收到 SECRET_TEST_9988
                r_ipc = await ipc_c.post(
                    TURNS,
                    json={
                        "conversation_id": "conv-ipc",
                        "client_request_id": "req-ipc-1",
                        "text": "推荐一款支持 Ex 防爆 与 极限冲击测试 的工业设备，并附报告",
                    },
                )
                assert r_ipc.status_code == 200, r_ipc.text
                assert "SECRET_TEST_9988" not in chat.prompts[-1]
                assert r_ipc.json()["models"] == ["SP-EX-200"]

                # se-u 可正常检索并引用保密文档 SP-MIL-300
                r_se = await se_c.post(
                    TURNS,
                    json={
                        "conversation_id": "conv-se",
                        "client_request_id": "req-se-1",
                        "text": "推荐一款支持 极限冲击测试 的工业设备",
                    },
                )
                assert r_se.status_code == 200, r_se.text
                assert "SECRET_TEST_9988" in chat.prompts[-1]
                assert r_se.json()["models"] == ["SP-MIL-300"]

                # 6. 验证 Casbin 策略表落盘持久化
                db = Database(tmp_path / "batch-d.sqlite3")
                with db.connect() as conn:
                    rules = conn.execute("SELECT ptype, v0, v2, v4 FROM casbin_rules WHERE org_id='demo'").fetchall()
                tuples = {(r["ptype"], r["v0"], r["v2"], r["v4"]) for r in rules}
                assert ("g", "user:ipc-u", "", "") not in tuples
                assert any(r["ptype"] == "g" and r["v0"] == "user:ipc-u" for r in rules)
                assert ("p", "role:presales_se", "clearance", "confidential") in tuples
                assert ("p", "role:industrial_sales", f"folder:{f_cert}", "confidential") in tuples

    asyncio.run(scenario())


def test_document_whitelist_and_history_revocation_on_clearance_upgrade(tmp_path):
    chat = _RecordingChat()

    async def scenario():
        app = _app_with_chat(tmp_path, chat=chat)
        async with app.router.lifespan_context(app):
            async with browser(app) as admin_c, browser(app) as ipc_c:
                await login(admin_c, "sales-a")
                await admin_c.post(
                    ROLES,
                    json={
                        "role_key": "industrial_sales",
                        "name_zh": "工控销售",
                        "name_en": "Industrial Sales",
                        "max_access_level": "internal",
                        "knowledge_base_ids": ["default"],
                    },
                )
                await admin_c.post(
                    ROLES,
                    json={
                        "role_key": "presales_se",
                        "name_zh": "售前专家",
                        "name_en": "Pre-Sales SE",
                        "max_access_level": "confidential",
                        "knowledge_base_ids": ["default"],
                    },
                )
                await admin_c.post(
                    ACCOUNTS,
                    json={
                        "username": "ipc-u",
                        "role": "sales",
                        "password": "SalesUser_D2026!",
                        "sales_roles": ["industrial_sales"],
                    },
                )

                doc_b = await _upload_publish(
                    admin_c,
                    filename="sp-ex-200.md",
                    text="# SP-EX-200\n型号 SP-EX-200 通过内部 Ex 防爆压力测试，支持双千兆网口。\n",
                )
                await admin_c.put(f"{LIBRARY}/{doc_b}/acl", json={"access_level": "internal", "allowed_roles": []})

                doc_ce = await _upload_publish(
                    admin_c,
                    filename="sp-ce-vip.md",
                    text="# SP-CE-100\n型号 SP-CE-100 具备欧盟 CE 认证与宽温工作特性。\n",
                )
                # 即便是 standard 密级，也可通过专属角色白名单锁定仅 presales_se 可见
                await admin_c.put(
                    f"{LIBRARY}/{doc_ce}/acl",
                    json={"access_level": "standard", "allowed_roles": ["presales_se"]},
                )

                await login(ipc_c, "ipc-u", "SalesUser_D2026!")
                ipc_docs = [d["document_id"] for d in (await ipc_c.get(BROWSER)).json()["documents"]]
                assert ipc_docs == [doc_b]

                turn = (await ipc_c.post(
                    TURNS,
                    json={
                        "conversation_id": "conv-rev",
                        "client_request_id": "req-rev-1",
                        "text": "需要一款 Ex 防爆 设备，请附报告",
                    },
                )).json()
                assert turn["has_report"] is True
                turn_id = turn["turn_id"]

                hist_before = (await ipc_c.get(HISTORY)).json()
                assert len(hist_before) == 1 and hist_before[0]["available"] is True
                assert (await ipc_c.get(f"{HISTORY}/{turn_id}/report.md")).status_code == 200

                # 管理员事后调高文档密级至 confidential，历史推荐与报告导出立即自动脱敏失效
                await admin_c.put(f"{LIBRARY}/{doc_b}/acl", json={"access_level": "confidential", "allowed_roles": []})

                hist_after = (await ipc_c.get(HISTORY)).json()
                assert hist_after[0]["available"] is False
                assert hist_after[0]["reply"] is None
                assert (await ipc_c.get(f"{HISTORY}/{turn_id}/report.md")).status_code == 404

    asyncio.run(scenario())
