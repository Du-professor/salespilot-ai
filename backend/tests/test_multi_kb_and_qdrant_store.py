import asyncio
from pathlib import Path

from app.contracts.rag_workspace import (
    DocumentVersionKey,
    KnowledgeBaseScope,
    LibraryDocument,
    RagContext,
    RebuildSource,
)
from app.main import create_app
from app.rag import HashingEmbeddings, QdrantRagStore, RagSettings, SqliteRagEngine
from app.settings import Settings

from workspace_helpers import ORIGIN, PASSWORD_A, PASSWORD_B, PREFIX, browser, login

BASES = f"{PREFIX}/library/knowledge-bases"
UPLOAD = f"{PREFIX}/library/documents/upload"
LIBRARY = f"{PREFIX}/library/documents"
ROLES = f"{PREFIX}/sales-roles"
ACCOUNTS = f"{PREFIX}/accounts"
TURNS = f"{PREFIX}/recommendations/turns"
CONVERSATIONS = f"{PREFIX}/recommendations/conversations"
HISTORY = f"{PREFIX}/recommendations/history"


async def _upload_and_publish(
    client,
    *,
    filename: str,
    text: str,
    knowledge_base_id: str,
    version: str = "v1",
) -> str:
    up = await client.post(
        UPLOAD,
        params={"filename": filename, "version": version, "knowledge_base_id": knowledge_base_id},
        content=text.encode("utf-8"),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["document_id"]
    pub = await client.post(f"{LIBRARY}/{doc_id}/{version}/publish")
    assert pub.status_code == 200, pub.text
    return doc_id


class _StaticRebuildSource(RebuildSource):
    def __init__(self, docs: dict[tuple[str, str], tuple[LibraryDocument, bytes]]):
        self._docs = docs

    def snapshot(self, org_id: str, knowledge_base_id: str) -> tuple[LibraryDocument, ...]:
        return tuple(doc for (doc, _) in self._docs.values() if doc.knowledge_base_id == knowledge_base_id)

    def read_payload(self, org_id: str, key: DocumentVersionKey) -> bytes:
        return self._docs[(key.document_id, key.version)][1]


def test_same_conversation_multi_kb_federated_retrieval_and_acl_prefilter(tmp_path):
    async def scenario():
        rag_settings = RagSettings(
            index_path=tmp_path / "batch-e-meta.sqlite3",
            store_backend="sqlite",
            embedding_provider="hash",
            chat_provider="template",
            max_retries=0,
        )
        engine = SqliteRagEngine(
            rag_settings,
            embedder=HashingEmbeddings(rag_settings.embedding_dimensions),
        )
        app = create_app(
            Settings(
                database_path=tmp_path / "batch-e.sqlite3",
                web_origins=(ORIGIN,),
                demo_password_a=PASSWORD_A,
                demo_password_b=PASSWORD_B,
            ),
            rag_engine=engine,
        )
        async with app.router.lifespan_context(app):
            async with browser(app) as admin_c, browser(app) as sales_c:
                await login(admin_c, "sales-a")

                kb_manuals = (
                    await admin_c.post(
                        BASES,
                        json={
                            "name": "产品手册库",
                            "description": "工业视觉光学参数手册",
                            "embedding_model_id": "workspace-default",
                            "access_policy": "restricted",
                        },
                    )
                ).json()["knowledge_base_id"]

                kb_certs = (
                    await admin_c.post(
                        BASES,
                        json={
                            "name": "认证资料库",
                            "description": "防护与高低温型式认证档案",
                            "embedding_model_id": "workspace-default",
                            "access_policy": "restricted",
                        },
                    )
                ).json()["knowledge_base_id"]

                kb_ungranted = (
                    await admin_c.post(
                        BASES,
                        json={
                            "name": "高管机密库",
                            "description": "未授权给一线销售",
                            "embedding_model_id": "workspace-default",
                            "access_policy": "restricted",
                        },
                    )
                ).json()["knowledge_base_id"]

                # 给两个业务库上传并发布 SP-VC-120 的互补规格与认证资料
                doc_manual = await _upload_and_publish(
                    admin_c,
                    filename="sp-vc-120-manual.md",
                    knowledge_base_id=kb_manuals,
                    text=(
                        "# SP-VC-120 产品参数手册\n"
                        "型号：SP-VC-120\n"
                        "分辨率 12 MP，帧率 60 fps，配备 千兆网 GigE 接口并支持 PoE 供电。\n"
                    ),
                )
                doc_cert = await _upload_and_publish(
                    admin_c,
                    filename="sp-vc-120-cert.md",
                    knowledge_base_id=kb_certs,
                    text=(
                        "# SP-VC-120 防护认证资料\n"
                        "型号：SP-VC-120\n"
                        "防护等级 IP67，工作温度 -20 到 70 °C。\n"
                    ),
                )
                doc_secret = await _upload_and_publish(
                    admin_c,
                    filename="sp-vc-120-mil-secret.md",
                    knowledge_base_id=kb_certs,
                    text=(
                        "# SP-VC-120 TOP_SECRET_CERT_8899\n"
                        "型号：SP-VC-120\n"
                        "军工保密认证编号 TOP_SECRET_CERT_8899。\n"
                    ),
                )
                assert (
                    await admin_c.put(
                        f"{LIBRARY}/{doc_secret}/acl",
                        json={"access_level": "confidential", "allowed_roles": []},
                    )
                ).status_code == 200

                # 创建 internal 密级销售角色并仅授权产品手册库与认证资料库
                r_role = await admin_c.post(
                    ROLES,
                    json={
                        "role_key": "vision_sales",
                        "name_zh": "机器视觉销售",
                        "name_en": "Vision Sales",
                        "description": "可联合检索产品手册与认证资料",
                        "max_access_level": "internal",
                        "knowledge_base_ids": [kb_manuals, kb_certs],
                    },
                )
                assert r_role.status_code == 201, r_role.text

                r_acc = await admin_c.post(
                    ACCOUNTS,
                    json={
                        "username": "vision-u",
                        "role": "sales",
                        "password": "VisionSales_E2026!",
                        "sales_roles": ["vision_sales"],
                    },
                )
                assert r_acc.status_code == 201, r_acc.text

                await login(sales_c, "vision-u", "VisionSales_E2026!")

                conv_id = "conv-multi-kb"
                # 第1轮：只选产品手册库，确认缺少认证依据时不会误推
                turn1 = await sales_c.post(
                    TURNS,
                    json={
                        "conversation_id": conv_id,
                        "client_request_id": "req-e-1",
                        "knowledge_base_id": kb_manuals,
                        "knowledge_base_ids": [kb_manuals],
                        "text": "需要工业相机，至少 12 MP，60 fps，GigE 接口，PoE 供电，防护等级 IP67",
                    },
                )
                assert turn1.status_code == 200, turn1.text
                assert turn1.json()["status"] == "insufficient_evidence"
                assert turn1.json()["knowledge_base_ids"] == [kb_manuals]

                # 第2轮：同一会话勾选 [kb_manuals, kb_certs] 跨库联合检索并附手册与报告
                turn2 = await sales_c.post(
                    TURNS,
                    json={
                        "conversation_id": conv_id,
                        "client_request_id": "req-e-2",
                        "knowledge_base_id": kb_manuals,
                        "knowledge_base_ids": [kb_manuals, kb_certs],
                        "text": "请结合两个库选型：需要工业相机，至少 12 MP，60 fps，GigE 接口，PoE 供电，防护等级 IP67，请附手册并生成报告",
                    },
                )
                assert turn2.status_code == 200, turn2.text
                body2 = turn2.json()
                assert body2["status"] == "recommended"
                assert body2["models"] == ["SP-VC-120"]
                assert body2["has_report"] is True
                assert body2["knowledge_base_ids"] == [kb_manuals, kb_certs]
                cited_kbs = {c["knowledge_base_id"]: c["knowledge_base_name"] for c in body2["citations"]}
                assert cited_kbs == {kb_manuals: "产品手册库", kb_certs: "认证资料库"}
                assert {m["document_id"] for m in body2["manuals"]} == {doc_manual, doc_cert}
                assert all("TOP_SECRET_CERT_8899" not in c["excerpt"] for c in body2["citations"])

                # 导出推荐报告应标注两个知识库来源
                rep = await sales_c.get(f"{HISTORY}/{body2['turn_id']}/report.md")
                assert rep.status_code == 200, rep.text
                assert "[产品手册库]" in rep.text and "[认证资料库]" in rep.text

                # 第3轮：同一会话内动态切换仅查 [kb_certs] 追问规格，不触发 409 冲突
                turn3 = await sales_c.post(
                    TURNS,
                    json={
                        "conversation_id": conv_id,
                        "client_request_id": "req-e-3",
                        "knowledge_base_id": kb_certs,
                        "knowledge_base_ids": [kb_certs],
                        "text": "SP-VC-120 的防护等级和工作温度是多少？",
                    },
                )
                assert turn3.status_code == 200, turn3.text
                assert turn3.json()["status"] == "recommended"
                assert turn3.json()["models"] == ["SP-VC-120"]

                # 读取会话详情验证返回的多库状态
                hist_conv = (await sales_c.get(f"{CONVERSATIONS}/{conv_id}")).json()
                assert hist_conv["knowledge_base_ids"] == [kb_certs]
                assert len(hist_conv["turns"]) == 3

                # 若尝试越权传入未授权的知识库 ID，返回 404
                forbidden_turn = await sales_c.post(
                    TURNS,
                    json={
                        "conversation_id": conv_id,
                        "client_request_id": "req-e-4",
                        "knowledge_base_ids": [kb_manuals, kb_ungranted],
                        "text": "请重新推荐",
                    },
                )
                assert forbidden_turn.status_code == 404

    asyncio.run(scenario())


def test_qdrant_store_prefilter_multi_kb_federation_and_lifecycle(tmp_path):
    qdrant_dir = Path(tmp_path) / "qdrant-local"
    settings = RagSettings(
        index_path=tmp_path / "qdrant-meta.sqlite3",
        store_backend="qdrant",
        qdrant_path=qdrant_dir,
        qdrant_collection_prefix="sp_test_e",
        embedding_provider="hash",
        chat_provider="template",
        retrieval_strategy="vector",
    )
    engine = SqliteRagEngine(settings, embedder=HashingEmbeddings(settings.embedding_dimensions))
    try:
        assert isinstance(engine.store, QdrantRagStore)

        # 1. 默认知识库（legacy）写入光学参数手册与越权秘密文档
        doc_legacy = LibraryDocument(
            document_id="doc-qd-cam",
            version="v1",
            filename="sp-vc-120-optics.md",
            size_bytes=120,
            uploaded_at="2026-12-09T00:00:00Z",
            status="published",
            index_status="ready",
            knowledge_base_id="default",
        )
        doc_secret = LibraryDocument(
            document_id="doc-qd-sec",
            version="v1",
            filename="secret-ungranted.md",
            size_bytes=120,
            uploaded_at="2026-12-09T00:00:00Z",
            status="published",
            index_status="ready",
            knowledge_base_id="default",
        )
        engine.index_document(
            "org-q",
            doc_legacy,
            "# SP-VC-120 光学手册\n型号 SP-VC-120 分辨率 12 MP，帧率 60 fps，千兆网 GigE，支持 PoE。\n".encode("utf-8"),
        )
        engine.index_document(
            "org-q",
            doc_secret,
            "# 保密工业相机\n型号 SP-SEC-999 分辨率 20 MP，帧率 90 fps，千兆网，支持 PoE，防护 IP67。\n".encode("utf-8"),
        )

        # 2. 第二知识库（kb-certs，新建索引版本）写入认证资料
        desc = engine.ensure_index_version("org-q", "kb-certs", "workspace-default", activate=True)
        doc_cert = LibraryDocument(
            document_id="doc-qd-cert",
            version="v1",
            filename="sp-vc-120-ip67.md",
            size_bytes=100,
            uploaded_at="2026-12-09T00:00:00Z",
            status="published",
            index_status="ready",
            knowledge_base_id="kb-certs",
            index_version=desc.index_version,
            embedding_model_id=desc.embedding_model_id,
            embedding_model_revision=desc.embedding_model_revision,
        )
        cert_bytes = "# SP-VC-120 IP67 认证\n型号 SP-VC-120 通过 IP67 防护等级测试。\n".encode("utf-8")
        engine.index_document("org-q", doc_cert, cert_bytes)

        assert engine.store.count_qdrant_points("org-q") >= 3

        # 3. 验证 Qdrant MatchAny Pre-filtering：只传 doc_legacy 的 key 时，doc_secret 在 Qdrant 内即被排除
        q_vec = engine.embedder.embed_query("20 MP 90 fps 保密工业相机 IP67")
        filtered_hits = engine.store.search_vector(
            "org-q",
            {("doc-qd-cam", "v1")},
            q_vec,
            knowledge_base_id="default",
            index_version="legacy",
            limit=20,
        )
        assert filtered_hits
        assert all(chunk.document_id == "doc-qd-cam" for chunk, _ in filtered_hits)

        # 4. 通过 SqliteRagEngine.recommend 对双库联合检索推荐（不传入 doc_secret，模拟权限拦截）
        rec = engine.recommend(
            RagContext(
                org_id="org-q",
                user_id="u-q",
                text="需要工业相机，12 MP，60 fps，GigE 接口，PoE 供电，防护等级 IP67，请附手册",
                previous_turns=(),
                documents=(doc_legacy, doc_cert),
                knowledge_base_id="default",
                knowledge_base_scopes=(
                    KnowledgeBaseScope(knowledge_base_id="default"),
                    KnowledgeBaseScope(knowledge_base_id="kb-certs"),
                ),
            )
        )
        assert rec.status == "recommended"
        assert rec.models == ("SP-VC-120",)
        assert {c.document_id for c in rec.citations} == {"doc-qd-cam", "doc-qd-cert"}
        assert {m.document_id for m in rec.manuals} == {"doc-qd-cam", "doc-qd-cert"}

        # 5. 验证 rebuild + activate + retire + purge_retired 与 remove_document 同步清理 Qdrant 点位
        src = _StaticRebuildSource({("doc-qd-cert", "v1"): (doc_cert, cert_bytes)})
        task = engine.start_rebuild("org-q", "kb-certs", "workspace-default", src, background=False)
        assert task.state == "succeeded"
        new_ver = task.target_index_version
        engine.mark_active("org-q", "kb-certs", new_ver, allow_stale=True)
        engine.retire("org-q", "kb-certs", desc.index_version)
        purged_vers, _, purged_chunks = engine.store.purge_retired_versions("org-q", "kb-certs", keep_superseded=0)
        assert desc.index_version in purged_vers
        assert purged_chunks > 0

        # 删除所有剩余文档后，Qdrant 点位数应全部归零
        engine.remove_document("org-q", DocumentVersionKey(document_id="doc-qd-cam", version="v1"))
        engine.remove_document("org-q", DocumentVersionKey(document_id="doc-qd-sec", version="v1"))
        engine.remove_document("org-q", DocumentVersionKey(document_id="doc-qd-cert", version="v1"))
        assert engine.store.count_qdrant_points("org-q") == 0
    finally:
        engine.close()
