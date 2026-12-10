import asyncio
import json
import os
import time
from pathlib import Path

import httpx
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.auth.sessions import Principal, seed_demo_account
from app.contracts.model_configs import ModelConfigInput
from app.infrastructure.model_configs import ModelConfigs
from app.infrastructure.sqlite import DEMO_ORG, Database
from app.main import create_app
from app.rag.chat import OpenAICompatibleChat
from app.rag.config import RagSettings
from app.rag.model_bootstrap import MODEL_FILES, ensure_local_model
from app.rag.model_catalog import BGE_SMALL_ZH, model_availability
from app.rag.models import ModelClaim
from app.settings import Settings

from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B, PREFIX, browser


def test_dotenv_autoload_env_precedence_and_dev_key_fallback(tmp_path, monkeypatch):
    for name in (
        "SALESPILOT_PROFILE",
        "SALESPILOT_DB_PATH",
        "SALESPILOT_DEMO_PASSWORD_A",
        "SALESPILOT_DEMO_PASSWORD_B",
        "SALESPILOT_RAG_MODE",
        "SALESPILOT_MODEL_CONFIG_KEY",
        "SALESPILOT_RAG_CHAT_PROVIDER",
        "SALESPILOT_RAG_CHAT_MODEL",
        "SALESPILOT_RAG_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)

    dev_key = Fernet.generate_key().decode()
    (tmp_path / ".salespilot").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".salespilot" / "dev-model.key").write_text(f"{dev_key}\n", encoding="utf-8")

    db_path = tmp_path / "custom.sqlite3"
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "# comment line",
                'export SALESPILOT_RAG_MODE="demo"',
                f"SALESPILOT_DB_PATH='{db_path}'",
                f"SALESPILOT_DEMO_PASSWORD_A={PASSWORD_A}",
                f"SALESPILOT_DEMO_PASSWORD_B={PASSWORD_B}",
                "SALESPILOT_MODEL_CONFIG_KEY=REPLACE_WITH_FERNET_KEY",
                "SALESPILOT_RAG_CHAT_PROVIDER=openai",
                'SALESPILOT_RAG_CHAT_MODEL="edge-qwen3"',
                "SALESPILOT_RAG_TIMEOUT_SECONDS=45",
            ]
        ),
        encoding="utf-8",
    )

    settings = Settings.from_environment(env_file=env_file)
    rag_settings = RagSettings.from_environment(env_file=env_file)

    assert "SALESPILOT_RAG_MODE" not in os.environ
    assert settings.rag_mode == "demo"
    assert settings.database_path == db_path
    assert settings.demo_password_a is not None
    assert settings.demo_password_a.get_secret_value() == PASSWORD_A
    assert settings.demo_password_b is not None
    assert settings.demo_password_b.get_secret_value() == PASSWORD_B
    assert settings.model_config_key is not None
    assert settings.model_config_key.get_secret_value() == dev_key

    assert rag_settings.chat_provider == "openai"
    assert rag_settings.chat_model == "edge-qwen3"
    assert rag_settings.timeout_seconds == 45.0

    # 系统环境变量应覆盖 .env 中的同键值
    monkeypatch.setenv("SALESPILOT_RAG_CHAT_MODEL", "override-model")
    monkeypatch.setenv("SALESPILOT_RAG_MODE", "local")
    overridden_settings = Settings.from_environment(env_file=env_file)
    overridden_rag = RagSettings.from_environment(env_file=env_file)
    assert overridden_settings.rag_mode == "local"
    assert overridden_rag.chat_model == "override-model"


def test_seed_demo_account_upgrades_admin_role_and_clears_lockouts(tmp_path):
    db_path = tmp_path / "unified.sqlite3"
    database = Database(db_path)
    database.initialize()

    # 模拟遗留库状态：sales-a 仍是普通 sales 角色，且存在管理员入口锁定记录
    seed_demo_account(database, "sales-a", "old-temporary-password-9999", role="sales")
    with database.connect() as connection:
        connection.execute(
            """
            INSERT INTO login_attempts
                (scope, subject_key, portal, failure_count, first_failed_at, last_failed_at, locked_until)
            VALUES ('account', 'sales-a', 'admin', 5, ?, ?, ?)
            """,
            (int(time.time()) - 60, int(time.time()) - 10, int(time.time()) + 600),
        )

    app = create_app(
        Settings(
            database_path=db_path,
            web_origins=(ORIGIN,),
            demo_password_a=SecretStr(PASSWORD_A),
            demo_password_b=SecretStr(PASSWORD_B),
        )
    )

    async def check():
        async with app.router.lifespan_context(app):
            with database.connect() as connection:
                row = connection.execute(
                    "SELECT role FROM accounts WHERE org_id = ? AND user_id = ?",
                    (DEMO_ORG, "sales-a"),
                ).fetchone()
                lock_count = connection.execute(
                    "SELECT COUNT(*) FROM login_attempts WHERE scope = 'account' AND subject_key = 'sales-a'"
                ).fetchone()[0]
            assert row is not None and row["role"] == "admin"
            assert lock_count == 0

            async with browser(app) as client:
                wrong_portal = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-a", "password": PASSWORD_A, "portal": "sales"},
                )
                assert wrong_portal.status_code == 403
                assert wrong_portal.json()["code"] == "sales_portal_forbidden_for_admin"

                admin_ok = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-a", "password": PASSWORD_A, "portal": "admin"},
                )
                assert admin_ok.status_code == 200, admin_ok.text
                assert admin_ok.json()["role"] == "admin"
                assert admin_ok.json()["can_manage_workspace"] is True
                await client.delete(f"{PREFIX}/session")

                sales_ok = await client.post(
                    f"{PREFIX}/session",
                    json={"username": "sales-b", "password": PASSWORD_B, "portal": "sales"},
                )
                assert sales_ok.status_code == 200, sales_ok.text
                assert sales_ok.json()["role"] == "sales"
                assert sales_ok.json()["can_manage_workspace"] is False

    asyncio.run(check())


def test_reasoning_tags_and_wrapped_json_parsed_in_chat_and_probe(tmp_path, monkeypatch):
    claim = {
        "chunk_id": "demo-claim",
        "model": "DEMO-CAMERA",
        "assembly": "标准",
        "document_id": "demo-manual",
        "version": "v1",
        "page": 1,
        "section": None,
        "attribute": "fps",
        "value": "120",
        "upper": None,
        "unit": "fps",
        "polarity": "affirmed",
        "excerpt": "DEMO-CAMERA 的帧率为 120 fps。",
    }
    probe_json = json.dumps({"claims": [claim]}, ensure_ascii=False)

    def fake_post(url, *, json, headers, timeout):
        content = json["messages"][-1]["content"]
        if "只返回 JSON 对象" in content:
            wrapped = (
                "<think>先检查证据中 chunk_id 与属性值，避免错填。\n"
                '{"claims": []}</think>\n'
                f'以下是结构化结果：\n```json\n{probe_json}\n```'
            )
            return httpx.Response(200, json={"choices": [{"message": {"content": wrapped}}]})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "<think>整理结论中</think>\n推荐 IPC200-Q670。"}}]},
        )

    monkeypatch.setattr("app.rag.chat.httpx.post", fake_post)

    chat = OpenAICompatibleChat(
        model="qwen3:8b",
        api_key=None,
        base_url="http://127.0.0.1:11434/v1",
        timeout=45,
        max_retries=0,
        requires_api_key=False,
    )
    assert chat.compose(system="system", user="user") == "推荐 IPC200-Q670。"
    draft = chat.compose_draft(system="system", user="user", evidence=[claim])
    assert len(draft.claims) == 1
    assert draft.claims[0] == ModelClaim.model_validate(claim)

    app = create_app(
        Settings(
            database_path=tmp_path / "edge-probe.sqlite3",
            web_origins=(ORIGIN,),
            demo_password_a=SecretStr(PASSWORD_A),
            demo_password_b=SecretStr(PASSWORD_B),
            model_config_key=SecretStr(Fernet.generate_key().decode()),
        )
    )

    async def check():
        async with app.router.lifespan_context(app), browser(app) as admin:
            login_resp = await admin.post(
                f"{PREFIX}/session",
                json={"username": "sales-a", "password": PASSWORD_A, "portal": "admin"},
            )
            assert login_resp.status_code == 200
            created = await admin.post(
                f"{PREFIX}/model-configs",
                json={
                    "capability": "chat",
                    "name": "本地 Ollama 推理",
                    "provider": "ollama",
                    "model_id": "qwen3:8b",
                    "base_url": "http://host.docker.internal:11434/v1",
                },
            )
            assert created.status_code == 201, created.text
            item = created.json()
            tested = await admin.post(
                f"{PREFIX}/model-configs/{item['config_id']}/test",
                json={"revision": item["revision"]},
            )
            assert tested.status_code == 200, tested.text
            assert tested.json()["test_status"] == "passed"

    asyncio.run(check())


def test_ollama_allows_docker_host_internal_and_extended_edge_timeouts(tmp_path):
    database = Database(tmp_path / "timeouts.sqlite3")
    database.initialize()
    configs = ModelConfigs(database, SecretStr(Fernet.generate_key().decode()), ())

    provider, resolved = configs.endpoint("ollama", "http://host.docker.internal:11434/v1")
    assert provider.requires_key is False
    assert resolved == "http://host.docker.internal:11434/v1"

    ollama_row = {
        "provider": "ollama",
        "model_id": "qwen3:8b",
        "base_url": "http://host.docker.internal:11434/v1",
        "encrypted_key": None,
        "dimensions": None,
    }
    actor = Principal(DEMO_ORG, "sales-a", "sales-a", "admin")
    saved_deepseek = configs.save(
        actor,
        "req-ds",
        ModelConfigInput(
            capability="chat",
            name="DeepSeek",
            provider="deepseek",
            model_id="deepseek-chat",
            base_url="https://api.deepseek.com/v1",
            api_key=SecretStr("synthetic-key"),
        ),
    )
    with database.connect() as connection:
        deepseek_row = configs._one(connection, DEMO_ORG, saved_deepseek.config_id)

    assert configs._chat(ollama_row, testing=True).timeout == 45
    assert configs._chat(ollama_row, testing=False).timeout == 60
    assert configs._embedding(ollama_row, testing=True).timeout == 45
    assert configs._embedding(ollama_row, testing=False).timeout == 60
    assert configs._reranker(ollama_row, testing=True).timeout == 45
    assert configs._reranker(ollama_row, testing=False).timeout == 60
    assert configs._vlm(ollama_row, testing=True).timeout == 45
    assert configs._vlm(ollama_row, testing=False).timeout == 60

    assert configs._chat(deepseek_row, testing=True).timeout == 12
    assert configs._chat(deepseek_row, testing=False).timeout == 25


def test_model_bootstrap_downloads_atomically_and_writes_manifest(tmp_path):
    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested_urls.append(url)
        # 首个镜像对第一个文件返回 503，验证镜像自动回退
        if url.startswith("https://mirror1.invalid") and url.endswith("/config.json"):
            return httpx.Response(503, text="mirror temporarily unavailable")
        filename = url.rsplit("/", 1)[-1]
        return httpx.Response(200, content=f"synthetic-content-for-{filename}".encode("utf-8"))

    transport = httpx.MockTransport(handler)
    descriptor = ensure_local_model(
        "bge-small-zh-v1.5",
        models_dir=tmp_path,
        base_urls=("https://mirror1.invalid", "https://mirror2.invalid"),
        verify_runtime=False,
        transport=transport,
    )

    assert descriptor.model_id == "bge-small-zh-v1.5"
    assert descriptor.dimensions == 512
    model_dir = tmp_path / "bge-small-zh-v1.5"
    for filename in MODEL_FILES["bge-small-zh-v1.5"]:
        assert (model_dir / filename).is_file()
        assert not (model_dir / f"{filename}.part").exists()

    manifest = json.loads((model_dir / "model_manifest.json").read_text(encoding="utf-8"))
    assert manifest["revision"] == BGE_SMALL_ZH.revision
    assert set(manifest["files"]) == set(MODEL_FILES["bge-small-zh-v1.5"])
    assert any(u.startswith("https://mirror2.invalid") for u in requested_urls)

    ready, reason, code = model_availability(BGE_SMALL_ZH, RagSettings(models_dir=tmp_path))
    assert ready is True, f"{code}: {reason}"
