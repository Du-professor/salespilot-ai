import asyncio
import sqlite3

from app.api.knowledge_bases import EmbeddingModelOption, embedding_model_options

from workspace_helpers import PASSWORD_B, PREFIX, browser, login
from test_rag_workspace import FIXTURES, LIBRARY, WorkspaceStub, stub_application, upload_body

BASES = f"{PREFIX}/library/knowledge-bases"
MODELS = f"{PREFIX}/library/embedding-models"
FOLDERS = f"{PREFIX}/library/folders"
BROWSER = f"{PREFIX}/library/browser"
SAMPLE = FIXTURES / "specs/sp-vision-cameras.md"


def test_base_scopes_folders_uploads_and_index_availability(tmp_path):
    async def check():
        engine = WorkspaceStub()
        app = stub_application(
            tmp_path / "bases.sqlite3", engine, models_dir=tmp_path / "empty-models",
        )
        async with app.router.lifespan_context(app), browser(app) as manager, browser(app) as reader:
            assert (await manager.get(BASES)).status_code == 401
            await login(manager)
            await login(reader, "sales-b", PASSWORD_B)
            assert [item["knowledge_base_id"] for item in (await manager.get(BASES)).json()] == ["default"]
            models = {item["model_id"]: item for item in (await manager.get(MODELS)).json()}
            assert models["workspace-default"]["selectable"] is True
            assert models["bge-m3"]["selectable"] is False
            assert (await reader.get(MODELS)).status_code == 403
            data = {"name": "相机手册", "description": "规格与安装手册", "embedding_model_id": "workspace-default"}
            assert (await reader.post(BASES, json=data)).status_code == 403
            assert (await manager.post(BASES, json={**data, "embedding_model_id": "bge-m3"})).status_code == 409
            created = await manager.post(BASES, json=data)
            assert created.status_code == 201, created.text
            base = created.json()
            assert base["index_state"] == "awaiting_adapter"
            scope = {"knowledge_base_id": base["knowledge_base_id"]}
            assert (await manager.post(BASES, json=data)).status_code == 409

            original = await manager.post(FOLDERS, json={"name": "产品资料"})
            local = await manager.post(FOLDERS, json={"name": "产品资料", **scope})
            assert original.status_code == local.status_code == 201, local.text
            original_folder = original.json()["folder_id"]
            local_folder = local.json()["folder_id"]
            assert (await manager.post(FOLDERS, json={"name": "子目录", "parent_id": original_folder, **scope})).status_code == 404
            legacy = await manager.post(LIBRARY, json=upload_body(SAMPLE, folder_id=original_folder))
            scoped = await manager.post(LIBRARY, json=upload_body(SAMPLE, folder_id=local_folder, **scope))
            assert legacy.status_code == scoped.status_code == 201, scoped.text
            legacy_id = legacy.json()["document_id"]
            scoped_id = scoped.json()["document_id"]
            assert legacy_id != scoped_id
            assert [item["document_id"] for item in (await manager.get(BROWSER)).json()["documents"]] == [legacy_id]
            assert [item["document_id"] for item in (await manager.get(BROWSER, params=scope)).json()["documents"]] == [scoped_id]
            assert (await manager.post(LIBRARY, json=upload_body(SAMPLE, document_id=legacy_id, version="v2", **scope))).status_code == 404
            assert (await manager.post(LIBRARY, json=upload_body(SAMPLE, document_id=scoped_id, version="v2", **scope))).status_code == 201
            assert (await manager.patch(f"{LIBRARY}/{scoped_id}/location", json={"folder_id": original_folder})).status_code == 404
            assert (await manager.patch(f"{LIBRARY}/{scoped_id}/location", json={"folder_id": None})).status_code == 204
            assert {item["folder_id"] for item in (await manager.get(BROWSER, params=scope)).json()["documents"]} == {None}
            assert (await reader.get(BROWSER, params=scope)).status_code == 404
            assert (await reader.get(f"{LIBRARY}/{scoped_id}/v1/file")).status_code == 404
            assert (await manager.get(f"{LIBRARY}/{scoped_id}/v1/file")).content == SAMPLE.read_bytes()
            assert (await manager.post(f"{LIBRARY}/{scoped_id}/v1/publish")).json()["code"] == "knowledge_base_index_pending"
            assert (await manager.post(f"{PREFIX}/library/retrieval-test", json={"text": "GigE 相机", **scope})).json()["code"] == "knowledge_base_index_pending"
            assert engine.indexed == {}
            assert (await manager.delete(f"{LIBRARY}/{scoped_id}/v1")).status_code == 204
            assert (await manager.delete(f"{LIBRARY}/{scoped_id}/v1")).status_code == 204
            assert (await manager.get(f"{LIBRARY}/{scoped_id}/v1/file")).status_code == 404

            with app.state.database.connect() as connection:
                connection.execute(
                    """INSERT INTO library_knowledge_bases
                    (org_id, knowledge_base_id, name, name_key, description, embedding_model_id, created_at)
                    VALUES ('external', 'other', 'Other', 'other', '', 'workspace-default', '2026-11-23')"""
                )
            assert (await manager.get(BROWSER, params={"knowledge_base_id": "other"})).status_code == 404
            assert (await manager.post(FOLDERS, json={"name": "绕过", "knowledge_base_id": "other"})).status_code == 404
            assert (await manager.post(LIBRARY, json=upload_body(SAMPLE, knowledge_base_id="other"))).status_code == 404

            app.dependency_overrides[embedding_model_options] = lambda: (
                EmbeddingModelOption(model_id="bge-m3", name="BGE-M3", selectable=True),
            )
            selected = await manager.post(BASES, json={**data, "name": "工控手册", "embedding_model_id": "bge-m3"})
            assert selected.status_code == 201, selected.text
            assert selected.json()["embedding_model_id"] == "bge-m3"
            saved = (await manager.get(BASES)).json()
            assert {item["embedding_model_id"] for item in saved} == {"workspace-default", "bge-m3"}
            assert [item["knowledge_base_id"] for item in (await reader.get(BASES)).json()] == ["default"]

            renamed_default = await manager.patch(
                f"{BASES}/default",
                json={"name": "工控机行业产品手册", "description": "工业计算机及面板电脑手册"},
            )
            assert renamed_default.status_code == 200, renamed_default.text
            assert renamed_default.json()["knowledge_base_id"] == "default"
            assert renamed_default.json()["name"] == "工控机行业产品手册"
            assert (await reader.patch(f"{BASES}/default", json={"name": "越权改名"})).status_code == 403
            dup_rename = await manager.patch(f"{BASES}/default", json={"name": "相机手册"})
            assert dup_rename.status_code == 409
            listed_after = (await manager.get(BASES)).json()
            assert [item["name"] for item in listed_after if item["knowledge_base_id"] == "default"] == ["工控机行业产品手册"]
            assert len([item for item in listed_after if item["knowledge_base_id"] == "default"]) == 1

    asyncio.run(check())


def test_preexisting_sqlite_schema_keeps_document_identity_on_restart(tmp_path):
    database = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.executescript("""
        CREATE TABLE library_folders (
            org_id TEXT NOT NULL, folder_id TEXT NOT NULL, parent_id TEXT,
            name TEXT NOT NULL, name_key TEXT NOT NULL, PRIMARY KEY (org_id, folder_id)
        );
        CREATE UNIQUE INDEX idx_library_folder_name
            ON library_folders (org_id, coalesce(parent_id, ''), name_key);
        CREATE TABLE library_document_versions (
            org_id TEXT NOT NULL, document_id TEXT NOT NULL, version TEXT NOT NULL, filename TEXT NOT NULL,
            size_bytes INTEGER NOT NULL, digest TEXT NOT NULL, content BLOB NOT NULL, status TEXT NOT NULL,
            uploaded_at TEXT NOT NULL, PRIMARY KEY (org_id, document_id, version)
        );
        CREATE TABLE library_document_locations (
            org_id TEXT NOT NULL, document_id TEXT NOT NULL, folder_id TEXT NOT NULL,
            PRIMARY KEY (org_id, document_id)
        );
        INSERT INTO library_folders VALUES ('demo', 'previous-folder', NULL, '相机', '相机');
        INSERT INTO library_document_versions
            VALUES ('demo', 'previous-document', 'original', 'camera.md', 3, 'hash', X'616263',
                'published', '2026-11-19T00:00:00+00:00');
        INSERT INTO library_document_locations VALUES ('demo', 'previous-document', 'previous-folder');
        """)

    async def check():
        for _ in range(2):
            app = stub_application(database, WorkspaceStub())
            async with app.router.lifespan_context(app), browser(app) as manager:
                await login(manager)
                assert (await manager.get(BASES)).json()[0]["knowledge_base_id"] == "default"
                tree = (await manager.get(BROWSER)).json()
                assert tree["documents"][0]["document_id"] == "previous-document"
                assert tree["documents"][0]["folder_id"] == "previous-folder"
                assert (await manager.get(f"{LIBRARY}/previous-document/original/file")).content == b"abc"

    asyncio.run(check())


def test_knowledge_base_binds_and_routes_text_and_vision_models(tmp_path, monkeypatch):
    import base64
    import json as jsonlib
    import httpx
    from cryptography.fernet import Fernet
    from app.main import create_app
    from app.rag.models import ModelClaim
    from app.settings import Settings
    from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B

    chat_requests = []
    parser_requests = []

    def fake_post(url, *, json, headers, timeout):
        if url.endswith("/parse"):
            parser_requests.append((url, json["filename"], headers.get("Authorization")))
            return httpx.Response(
                200,
                json={"sections": [{"page": 1, "section": "第 1 页", "text": "SP-VC-120 GigE 12 MP 120 fps"}]},
            )
        chat_requests.append(json["model"])
        prompt = json["messages"][-1]["content"]
        if "\n[" in prompt and "\n只返回" in prompt:
            raw = prompt[prompt.index("\n[") + 1:prompt.rindex("\n只返回")]
            claims = [{key: item[key] for key in ModelClaim.model_fields} for item in jsonlib.loads(raw)]
            content = jsonlib.dumps({"claims": claims}, ensure_ascii=False)
        else:
            content = jsonlib.dumps({"status": "needs_input", "answer": "请补充需求。"}, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    monkeypatch.setattr(httpx, "post", fake_post)

    async def check():
        app = create_app(Settings(
            database_path=tmp_path / "kb-models.sqlite3",
            rag_mode="demo",
            demo_password_a=PASSWORD_A,
            demo_password_b=PASSWORD_B,
            web_origins=(ORIGIN,),
            model_config_key=Fernet.generate_key().decode(),
            model_allowed_base_urls=("http://127.0.0.1:9100",),
        ))
        async with app.router.lifespan_context(app), browser(app) as manager, browser(app) as sales:
            await login(manager)
            await login(sales, "sales-b", PASSWORD_B)
            cfg_url = f"{PREFIX}/model-configs"
            kb_models_url = f"{PREFIX}/library/knowledge-base-models"
            assert (await sales.get(kb_models_url)).status_code == 403

            global_chat = (await manager.post(cfg_url, json={
                "name": "全局默认对话", "capability": "chat", "provider": "deepseek",
                "model_id": "global-chat-model", "api_key": "k-global",
            })).json()
            kb_chat = (await manager.post(cfg_url, json={
                "name": "专用文本理解", "capability": "chat", "provider": "deepseek",
                "model_id": "kb-chat-model", "api_key": "k-kb",
            })).json()
            untested_chat = (await manager.post(cfg_url, json={
                "name": "未测试对话", "capability": "chat", "provider": "deepseek",
                "model_id": "untested-chat", "api_key": "k-untested",
            })).json()
            kb_parser = (await manager.post(cfg_url, json={
                "name": "专用图文解析", "capability": "parser", "provider": "custom",
                "model_id": "mineru-vlm", "base_url": "http://127.0.0.1:9100",
            })).json()

            for item in (global_chat, kb_chat, kb_parser):
                tested = await manager.post(f"{cfg_url}/{item['config_id']}/test", json={"revision": item["revision"]})
                assert tested.status_code == 200 and tested.json()["test_status"] == "passed"
            act = await manager.post(f"{cfg_url}/{global_chat['config_id']}/activate", json={"revision": global_chat["revision"]})
            assert act.status_code == 200

            catalog = (await manager.get(kb_models_url)).json()
            assert [m["config_id"] for m in catalog["text_models"]] == [global_chat["config_id"], kb_chat["config_id"]]
            assert [m["config_id"] for m in catalog["vision_models"]] == [kb_parser["config_id"]]
            assert untested_chat["config_id"] not in [m["config_id"] for m in catalog["text_models"]]

            # Reject untested or wrong capability bindings
            assert (await manager.post(BASES, json={
                "name": "非法文本", "embedding_model_id": "workspace-default",
                "text_model_config_id": untested_chat["config_id"],
            })).status_code == 409
            assert (await manager.post(BASES, json={
                "name": "错配能力", "embedding_model_id": "workspace-default",
                "text_model_config_id": kb_parser["config_id"],
            })).status_code == 409

            created = await manager.post(BASES, json={
                "name": "图文混合库",
                "description": "指定文本与图片理解模型",
                "embedding_model_id": "workspace-default",
                "text_model_config_id": kb_chat["config_id"],
                "vision_model_config_id": kb_parser["config_id"],
            })
            assert created.status_code == 201, created.text
            kb = created.json()
            kb_id = kb["knowledge_base_id"]
            assert kb["text_model_config_id"] == kb_chat["config_id"]
            assert kb["vision_model_config_id"] == kb_parser["config_id"]
            assert kb["text_model_name"] == "专用文本理解"
            assert kb["vision_model_name"] == "专用图文解析"

            # Verify PATCH preserves omitted models and updates explicit changes
            kept = (await manager.patch(f"{BASES}/{kb_id}", json={"name": "图文混合库V2"})).json()
            assert kept["text_model_config_id"] == kb_chat["config_id"]
            assert kept["vision_model_config_id"] == kb_parser["config_id"]

            # Default KB also persists text/vision bindings
            default_upd = (await manager.patch(f"{BASES}/default", json={
                "name": "工控机库",
                "text_model_config_id": kb_chat["config_id"],
            })).json()
            assert default_upd["text_model_config_id"] == kb_chat["config_id"]
            assert default_upd["text_model_name"] == "专用文本理解"

            # Publish a minimal PDF into the bound KB -> must use kb_parser even though parser isn't globally active!
            pdf_body = {
                "file": {"filename": "camera.pdf", "content_base64": base64.b64encode(b"%PDF-1.4\n% demo\n").decode()},
                "knowledge_base_id": kb_id,
            }
            doc = (await manager.post(LIBRARY, json=pdf_body)).json()
            pub = await manager.post(f"{LIBRARY}/{doc['document_id']}/{doc['version']}/publish")
            assert pub.status_code == 200, pub.text
            assert any(item[0].startswith("http://127.0.0.1:9100") and item[1] == "camera.pdf" for item in parser_requests)

            # Query the bound KB -> must use kb-chat-model instead of global-chat-model
            chat_requests.clear()
            turn = await sales.post(f"{PREFIX}/recommendations/turns", json={
                "conversation_id": "bound-conv",
                "client_request_id": "bound-req-1",
                "text": "需要一款 GigE 相机，至少 8 MP、100 fps。",
                "knowledge_base_id": kb_id,
            })
            assert turn.status_code == 200, turn.text
            assert "kb-chat-model" in chat_requests
            assert "global-chat-model" not in chat_requests

    asyncio.run(check())


def test_vlm_chat_provider_parses_image_manual_and_supports_recommendation(tmp_path, monkeypatch):
    import base64
    import json as jsonlib
    import httpx
    from cryptography.fernet import Fernet
    from app.main import create_app
    from app.settings import Settings
    from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B

    vlm_calls = []
    agent_calls = []
    tiny_png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4//8/AAX+Av4N70a4AAAAAElFTkSuQmCC"
    )

    def fake_multimodal_post(url, *, json, headers, timeout):
        content = json["messages"][-1]["content"]
        if isinstance(content, list):
            vlm_calls.append((json["model"], content))
            if "probe.png" in str(content):
                return httpx.Response(200, json={"choices": [{"message": {"content": "SalesPilot VLM"}}]})
            extracted = (
                "# EdgeBox-V800 边缘计算盒子规格图\n\n"
                "## 1. 核心规格参数\n\n"
                "- 型号：APQ EdgeBox-V800\n"
                "- AI 算力：40 TOPS NPU，无风扇铝合金宽温机身（-20℃~65℃）\n"
                "- 接口与供电：双 2.5GbE 网口、4 路 RS-485，支持 DC 9~36V 供电\n"
            )
            return httpx.Response(200, json={"choices": [{"message": {"content": extracted}}]})
        agent_calls.append(json["model"])
        if "\n[" in content and "\n只返回" in content:
            from app.rag.models import ModelClaim
            raw = content[content.index("\n[") + 1:content.rindex("\n只返回")]
            claims = [{key: item[key] for key in ModelClaim.model_fields} for item in jsonlib.loads(raw)]
            return httpx.Response(200, json={"choices": [{"message": {"content": jsonlib.dumps({"claims": claims}, ensure_ascii=False)}}]})
        cid_marker = "chunk_id="
        idx = content.find(cid_marker)
        assert idx >= 0
        cid = content[idx + len(cid_marker):].split()[0]
        reply = jsonlib.dumps({
            "status": "recommended",
            "recommended_models": ["APQ EdgeBox-V800"],
            "answer": "推荐 APQ EdgeBox-V800，具备 40 TOPS NPU、双 2.5GbE 网口与 4 路 RS-485。",
            "citations": [
                {"chunk_id": cid, "excerpt": "- 型号：APQ EdgeBox-V800"}
            ],
        }, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]})

    monkeypatch.setattr(httpx, "post", fake_multimodal_post)

    async def check():
        app = create_app(Settings(
            database_path=tmp_path / "vlm-kb.sqlite3",
            rag_mode="demo",
            demo_password_a=PASSWORD_A,
            demo_password_b=PASSWORD_B,
            web_origins=(ORIGIN,),
            model_config_key=Fernet.generate_key().decode(),
        ))
        async with app.router.lifespan_context(app), browser(app) as manager, browser(app) as sales:
            await login(manager)
            await login(sales, "sales-b", PASSWORD_B)
            cfg_url = f"{PREFIX}/model-configs"

            agent_cfg = (await manager.post(cfg_url, json={
                "name": "DeepSeek 文本", "capability": "chat", "provider": "deepseek",
                "model_id": "agent-flash", "api_key": "k-agent",
            })).json()
            vlm_cfg = (await manager.post(cfg_url, json={
                "name": "DeepSeek 视觉", "capability": "parser", "provider": "deepseek",
                "model_id": "vlm-flash", "api_key": "k-vlm",
            })).json()
            for item in (agent_cfg, vlm_cfg):
                tested = await manager.post(f"{cfg_url}/{item['config_id']}/test", json={"revision": item["revision"]})
                assert tested.status_code == 200 and tested.json()["test_status"] == "passed", tested.text
            assert any(model == "vlm-flash" for model, _ in vlm_calls)

            kb = (await manager.post(BASES, json={
                "name": "图片规格库",
                "description": "图片产品手册测试库",
                "embedding_model_id": "workspace-default",
                "text_model_config_id": agent_cfg["config_id"],
                "vision_model_config_id": vlm_cfg["config_id"],
            })).json()
            kb_id = kb["knowledge_base_id"]

            uploaded = await manager.post(LIBRARY, json={
                "file": {"filename": "EdgeBox-V800.png", "content_base64": base64.b64encode(tiny_png).decode()},
                "knowledge_base_id": kb_id,
            })
            assert uploaded.status_code == 201, uploaded.text
            doc = uploaded.json()

            published = await manager.post(f"{LIBRARY}/{doc['document_id']}/{doc['version']}/publish")
            assert published.status_code == 200, published.text
            assert len(vlm_calls) >= 2
            assert any(
                isinstance(part, dict) and part.get("type") == "image_url"
                for part in vlm_calls[-1][1]
            )

            chunks = (await manager.get(f"{LIBRARY}/{doc['document_id']}/{doc['version']}/chunks")).json()
            assert chunks["total"] >= 1
            assert any("EdgeBox-V800" in item["text"] for item in chunks["chunks"])

            turn = await sales.post(f"{PREFIX}/recommendations/turns", json={
                "conversation_id": "vlm-conv",
                "client_request_id": "vlm-req-1",
                "text": "需要一款 40 TOPS 算力、双 2.5GbE 网口、4 路 RS-485 的无风扇边缘计算盒子，请推荐型号",
                "knowledge_base_id": kb_id,
            })
            assert turn.status_code == 200, turn.text
            reply = turn.json()
            assert reply["status"] == "recommended"
            assert reply["models"] == ["APQ EdgeBox-V800"]
            assert any(item["filename"] == "EdgeBox-V800.png" for item in reply["manuals"])
            assert "agent-flash" in agent_calls

    asyncio.run(check())
