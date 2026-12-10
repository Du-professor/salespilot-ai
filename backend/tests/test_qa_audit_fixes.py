import asyncio

from app.infrastructure.telemetry import record_retrieval_event
from app.rag import HashingEmbeddings, RagSettings, SqliteRagEngine
from app.rag.specs import detect_profile

from test_rag_workspace import LIBRARY, stub_application
from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B, PREFIX, application, browser, login

UPLOAD = f"{PREFIX}/library/documents/upload"
TRAINING = f"{PREFIX}/training"


def _engine(tmp_path):
    settings = RagSettings(
        index_path=tmp_path / "qa-fixes-rag.sqlite3",
        embedding_provider="hash",
        chat_provider="template",
        max_retries=0,
    )
    return SqliteRagEngine(settings, embedder=HashingEmbeddings(settings.embedding_dimensions), chat=None)


def test_account_lifecycle_role_disable_enable_and_delete(tmp_path):
    async def check():
        async with application(tmp_path / "accounts-lifecycle.sqlite3") as app:
            async with browser(app) as admin, browser(app) as target:
                await login(admin, "sales-a", PASSWORD_A)

                # 1. 创建新销售账号并登录确认其会话可用
                created = await admin.post(
                    f"{PREFIX}/accounts",
                    headers={"origin": ORIGIN},
                    json={
                        "username": "qa-lifecycle-user",
                        "role": "sales",
                        "password": "qa-lifecycle-pass-1234",
                    },
                )
                assert created.status_code == 201
                assert created.json()["disabled"] is False
                user_id = created.json()["user_id"]

                signed = await login(target, "qa-lifecycle-user", "qa-lifecycle-pass-1234")
                assert signed.status_code == 200
                assert (await target.get(f"{PREFIX}/session")).status_code == 200

                # 2. 调整基础角色（sales -> catalog_viewer -> sales）生效并刷新权限
                patched_role = await admin.patch(
                    f"{PREFIX}/accounts/{user_id}",
                    headers={"origin": ORIGIN},
                    json={"role": "catalog_viewer"},
                )
                assert patched_role.status_code == 200
                assert patched_role.json()["role"] == "catalog_viewer"
                # 调整角色会注销旧会话
                assert (await target.get(f"{PREFIX}/session")).status_code == 401

                re_login = await login(target, "qa-lifecycle-user", "qa-lifecycle-pass-1234")
                assert re_login.status_code == 200
                assert re_login.json()["role"] == "catalog_viewer"

                # 3. 停用账号：既有会话立即失效且无法再登录（403 account_disabled）
                disabled_res = await admin.patch(
                    f"{PREFIX}/accounts/{user_id}",
                    headers={"origin": ORIGIN},
                    json={"disabled": True},
                )
                assert disabled_res.status_code == 200
                assert disabled_res.json()["disabled"] is True
                assert (await target.get(f"{PREFIX}/session")).status_code == 401

                rejected = await target.post(
                    f"{PREFIX}/session",
                    json={
                        "username": "qa-lifecycle-user",
                        "password": "qa-lifecycle-pass-1234",
                        "portal": "sales",
                    },
                )
                assert rejected.status_code == 403
                assert rejected.json()["code"] == "account_disabled"

                # 4. 重新启用账号：恢复正常登录
                enabled_res = await admin.patch(
                    f"{PREFIX}/accounts/{user_id}",
                    headers={"origin": ORIGIN},
                    json={"disabled": False, "role": "sales"},
                )
                assert enabled_res.status_code == 200
                assert enabled_res.json()["disabled"] is False
                assert enabled_res.json()["role"] == "sales"
                assert (await login(target, "qa-lifecycle-user", "qa-lifecycle-pass-1234")).status_code == 200

                # 5. 当前登录管理员自我保护：不可停用、降权或删除自己
                self_disable = await admin.patch(
                    f"{PREFIX}/accounts/sales-a",
                    headers={"origin": ORIGIN},
                    json={"disabled": True},
                )
                assert self_disable.status_code == 409
                assert self_disable.json()["code"] == "cannot_modify_current_admin"

                self_demote = await admin.patch(
                    f"{PREFIX}/accounts/sales-a",
                    headers={"origin": ORIGIN},
                    json={"role": "sales"},
                )
                assert self_demote.status_code == 409
                assert self_demote.json()["code"] == "cannot_modify_current_admin"

                self_delete = await admin.delete(
                    f"{PREFIX}/accounts/sales-a",
                    headers={"origin": ORIGIN},
                )
                assert self_delete.status_code == 409
                assert self_delete.json()["code"] == "cannot_modify_current_admin"

                # 6. 删除员工账号：返回 204，列表中不再出现且会话失效
                deleted = await admin.delete(
                    f"{PREFIX}/accounts/{user_id}",
                    headers={"origin": ORIGIN},
                )
                assert deleted.status_code == 204
                assert (await target.get(f"{PREFIX}/session")).status_code == 401
                listing = await admin.get(f"{PREFIX}/accounts")
                assert listing.status_code == 200
                assert all(item["user_id"] != user_id for item in listing.json()["accounts"])

    asyncio.run(check())


def test_training_course_documents_respect_clearance_and_dashboard_filters_chitchat(tmp_path):
    async def check():
        app = stub_application(tmp_path / "training-fixes.sqlite3", _engine(tmp_path), models_dir=tmp_path / "models")
        async with app.router.lifespan_context(app):
            async with browser(app) as admin, browser(app) as sales:
                await login(admin, "sales-a")
                await login(sales, "sales-b", PASSWORD_B)

                # 上传公开与机密两份手册并发布
                std_up = await admin.post(
                    UPLOAD,
                    params={"filename": "std-ipc.md", "version": "v1"},
                    content="# STD-100\n标准工业主机参数表".encode("utf-8"),
                    headers={"Content-Type": "application/octet-stream"},
                )
                assert std_up.status_code == 201
                std_doc = std_up.json()["document_id"]
                assert (await admin.post(f"{LIBRARY}/{std_doc}/v1/publish")).status_code == 200

                conf_up = await admin.post(
                    UPLOAD,
                    params={"filename": "secret-bom.md", "version": "v1"},
                    content="# SEC-900\n机密底价与内部 BOM".encode("utf-8"),
                    headers={"Content-Type": "application/octet-stream"},
                )
                assert conf_up.status_code == 201
                conf_doc = conf_up.json()["document_id"]
                assert (
                    await admin.put(
                        f"{LIBRARY}/{conf_doc}/acl",
                        json={"access_level": "confidential", "allowed_roles": []},
                    )
                ).status_code == 200
                assert (await admin.post(f"{LIBRARY}/{conf_doc}/v1/publish")).status_code == 200

                created = await admin.post(
                    f"{TRAINING}/courses",
                    json={
                        "title": "密级文档过滤课程",
                        "description": "验证普通销售不可见机密文档绑定。",
                        "knowledge_base_id": "default",
                        "document_keys": [
                            {"document_id": std_doc, "version": "v1"},
                            {"document_id": conf_doc, "version": "v1"},
                        ],
                        "required": True,
                        "status": "published",
                    },
                )
                assert created.status_code == 201
                course_id = created.json()["course_id"]
                assert {d["document_id"] for d in created.json()["bound_documents"]} == {std_doc, conf_doc}

                # 低密级销售仅可见 standard 文档，机密文档被过滤
                sales_detail = await sales.get(f"{TRAINING}/courses/{course_id}")
                assert sales_detail.status_code == 200
                assert [d["document_id"] for d in sales_detail.json()["bound_documents"]] == [std_doc]

                sales_list = await sales.get(f"{TRAINING}/courses")
                assert sales_list.status_code == 200
                course_row = next(c for c in sales_list.json() if c["course_id"] == course_id)
                assert course_row["document_count"] == 1

                # 看板检索洞察：过滤寒暄/泛化能力提问/非产品词，保留真实产品查询
                for chitchat in ("你好", "你是谁", "你能做什么", "今天天气怎么样", "???"):
                    record_retrieval_event(
                        app.state.database,
                        org_id="demo",
                        knowledge_base_id="default",
                        user_id="sales-b",
                        source="selection",
                        strategy="hybrid",
                        status="insufficient_evidence",
                        hit_count=0,
                        top_score=None,
                        latency_ms=4.0,
                        query_text=chitchat,
                    )
                record_retrieval_event(
                    app.state.database,
                    org_id="demo",
                    knowledge_base_id="default",
                    user_id="sales-b",
                    source="selection",
                    strategy="hybrid",
                    status="insufficient_evidence",
                    hit_count=0,
                    top_score=None,
                    latency_ms=11.0,
                    query_text="M70q DDR5 扩展槽规格",
                )
                dash = await admin.get(f"{TRAINING}/dashboard?days=30")
                assert dash.status_code == 200
                insights = dash.json()["retrieval_insights"]
                assert insights["total_queries"] == 1
                assert insights["zero_hit_count"] == 1
                assert [item["query_preview"] for item in insights["hot_queries"]] == ["M70q DDR5 扩展槽规格"]
                assert [item["query_preview"] for item in insights["zero_hit_gaps"]] == ["M70q DDR5 扩展槽规格"]

    asyncio.run(check())


def test_detect_profile_ignores_negated_camera_phrases():
    assert detect_profile("产线控制主机，0路相机，双千兆网口") != "vision_camera"
    assert detect_profile("不需要相机和镜头，只要宽温无风扇工控机") != "vision_camera"
    assert detect_profile("需要接入4路工业相机做产线视觉检测") == "vision_camera"
