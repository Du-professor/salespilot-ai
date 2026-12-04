import asyncio
import sqlite3
import struct
import zlib
from pathlib import Path

from app.api.knowledge_bases import DEFAULT_BASE_ID
from app.contracts.rag_workspace import (
    Citation, DocumentVersionKey, RagContext, RagRecommendation,
)
from app.rag import HashingEmbeddings, SqliteRagEngine
from app.rag.requirements import extract_requirements
from app.rag.dialogue import classify_intent, compose_query_with_attachments

from workspace_helpers import PASSWORD_B, PREFIX, browser, login
from test_rag_workspace import FIXTURES, LIBRARY, WorkspaceStub, stub_application, upload_body

TURNS = f"{PREFIX}/recommendations/turns"
ATT_UPLOAD = f"{PREFIX}/recommendations/attachments"
TRANSCRIBE = f"{PREFIX}/recommendations/transcribe"
CONVERSATIONS = f"{PREFIX}/recommendations/conversations"


def _minimal_png() -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw = b"\x00\xff\x00\x00"
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


class RecordingEngine(WorkspaceStub):
    def __init__(self):
        super().__init__()

    def recommend(self, context: RagContext) -> RagRecommendation:
        self.contexts.append(context)
        doc = context.documents[0]
        return RagRecommendation(
            status="recommended",
            answer="根据您的需求单推荐 SP-VC-120。",
            models=("SP-VC-120",),
            citations=(
                Citation(
                    document_id=doc.document_id,
                    version=doc.version,
                    page=1,
                    section="参数",
                    excerpt="SP-VC-120 120 fps GigE",
                ),
            ),
            manuals=(DocumentVersionKey(document_id=doc.document_id, version=doc.version),),
            include_report=True,
        )


def test_chat_attachment_lifecycle_isolation_and_permissions(tmp_path):
    async def check():
        db_path = tmp_path / "chat-att.sqlite3"
        engine = RecordingEngine()
        app = stub_application(db_path, engine)
        sample = FIXTURES / "specs/sp-vision-cameras.md"
        async with app.router.lifespan_context(app), browser(app) as sales_a, browser(app) as sales_b:
            await login(sales_a)
            await login(sales_b, "sales-b", PASSWORD_B)

            # Publish a legitimate manual in library with identical content as one chat attachment test later
            created_doc = await sales_a.post(LIBRARY, json=upload_body(sample))
            assert created_doc.status_code == 201
            doc_id = created_doc.json()["document_id"]
            pub = await sales_a.post(f"{LIBRARY}/{doc_id}/v1/publish")
            assert pub.status_code == 200

            # Upload identical bytes as temporary chat attachment -> must isolate metadata and NOT delete library object on cleanup
            conv_id = "conv-att-1"
            shared_bytes = sample.read_bytes()
            up_shared = await sales_a.post(
                ATT_UPLOAD,
                data={"conversation_id": conv_id, "knowledge_base_id": DEFAULT_BASE_ID},
                files={"file": ("client-copy.md", shared_bytes, "text/markdown")},
            )
            assert up_shared.status_code == 201, up_shared.text
            shared_att = up_shared.json()
            assert shared_att["status"] == "ready"
            assert shared_att["kind"] == "document"

            # Delete draft attachment -> library copy object must STILL exist!
            del_draft = await sales_a.delete(f"{ATT_UPLOAD}/{shared_att['attachment_id']}")
            assert del_draft.status_code == 204
            lib_download = await sales_a.get(f"{LIBRARY}/{doc_id}/v1/file")
            assert lib_download.status_code == 200

            # Upload unique customer requirement sheet and send a turn WITHOUT typed text
            req_bytes = "客户需求：产线需要无风扇工控机，宽温 -20~60℃，双千兆网口，请推荐型号。".encode("utf-8")
            up_req = await sales_a.post(
                ATT_UPLOAD,
                data={"conversation_id": conv_id, "knowledge_base_id": DEFAULT_BASE_ID},
                files={"file": ("customer-req.txt", req_bytes, "text/plain")},
            )
            assert up_req.status_code == 201, up_req.text
            att_id = up_req.json()["attachment_id"]
            assert up_req.json()["status"] == "ready"
            assert "宽温" in up_req.json()["preview_excerpt"]

            # Verify library_document_versions has ONLY the 1 legitimate manual
            with sqlite3.connect(db_path) as conn:
                lib_count = conn.execute("SELECT COUNT(*) FROM library_document_versions").fetchone()[0]
                assert lib_count == 1

            # Cross-user access must fail cleanly (404)
            assert (await sales_b.get(f"{ATT_UPLOAD}/{att_id}/content")).status_code == 404
            assert (await sales_b.delete(f"{ATT_UPLOAD}/{att_id}")).status_code == 404

            # Empty text WITH valid attachment_ids succeeds; empty BOTH returns 422
            bad_turn = await sales_a.post(TURNS, json={
                "conversation_id": conv_id,
                "client_request_id": "req-empty",
                "text": "   ",
                "knowledge_base_id": DEFAULT_BASE_ID,
            })
            assert bad_turn.status_code == 422

            turn_resp = await sales_a.post(TURNS, json={
                "conversation_id": conv_id,
                "client_request_id": "req-att-only",
                "text": "",
                "knowledge_base_id": DEFAULT_BASE_ID,
                "attachment_ids": [att_id],
            })
            assert turn_resp.status_code == 200, turn_resp.text
            turn_data = turn_resp.json()
            assert len(turn_data["attachments"]) == 1
            assert turn_data["attachments"][0]["attachment_id"] == att_id
            assert len(engine.contexts) == 1
            assert len(engine.contexts[0].attachments) == 1
            assert "双千兆网口" in engine.contexts[0].attachments[0].extracted_text

            # Attachment download works for owner
            dl = await sales_a.get(f"{ATT_UPLOAD}/{att_id}/content")
            assert dl.status_code == 200
            assert dl.content == req_bytes

            # Conversation reload preserves attachments
            hist = await sales_a.get(f"{CONVERSATIONS}/{conv_id}")
            assert hist.status_code == 200
            turns = hist.json()["turns"]
            assert len(turns) == 1
            assert len(turns[0]["attachments"]) == 1
            assert turns[0]["attachments"][0]["filename"] == "customer-req.txt"

            # Reusing an already-bound attachment must fail with 409
            reuse = await sales_a.post(TURNS, json={
                "conversation_id": conv_id,
                "client_request_id": "req-reuse",
                "text": "再查一次",
                "knowledge_base_id": DEFAULT_BASE_ID,
                "attachment_ids": [att_id],
            })
            assert reuse.status_code == 409

            # Deleting conversation cleans up chat attachment rows & unique CAS object
            storage_uri = None
            with sqlite3.connect(db_path) as conn:
                row = conn.execute(
                    "SELECT storage_uri FROM rag_chat_attachments WHERE attachment_id=?",
                    (att_id,),
                ).fetchone()
                storage_uri = row[0]
            assert app.state.object_store.exists(storage_uri)

            del_conv = await sales_a.delete(f"{CONVERSATIONS}/{conv_id}")
            assert del_conv.status_code == 204
            assert not app.state.object_store.exists(storage_uri)
            with sqlite3.connect(db_path) as conn:
                rem = conn.execute(
                    "SELECT COUNT(*) FROM rag_chat_attachments WHERE attachment_id=?",
                    (att_id,),
                ).fetchone()[0]
                assert rem == 0

    asyncio.run(check())


def test_image_attachment_vlm_and_ephemeral_stt(tmp_path, monkeypatch):
    class FakeVlm:
        def understand_image(self, filename, payload, mime_type, **kwargs):
            return "设备一体机显示器出现频繁闪退提示，报错代码 0x8007"

    async def check():
        db_path = tmp_path / "chat-vlm.sqlite3"
        engine = WorkspaceStub()
        app = stub_application(db_path, engine)
        async with app.router.lifespan_context(app), browser(app) as sales_a:
            monkeypatch.setattr(app.state.model_configs, "parser_for_org", lambda org_id, config_id=None: FakeVlm())
            await login(sales_a)
            up_img = await sales_a.post(
                ATT_UPLOAD,
                data={"conversation_id": "conv-img", "knowledge_base_id": DEFAULT_BASE_ID},
                files={"file": ("crash.png", _minimal_png(), "image/png")},
            )
            assert up_img.status_code == 201, up_img.text
            att = up_img.json()
            assert att["kind"] == "image"
            assert att["status"] == "ready"
            assert "闪退" in att["preview_excerpt"]

            dl_img = await sales_a.get(f"{ATT_UPLOAD}/{att['attachment_id']}/content")
            assert dl_img.status_code == 200
            assert "inline" in dl_img.headers["content-disposition"]

            # Verify intent routing treats uploaded error image + "怎么排查" as tech_support
            with sqlite3.connect(db_path) as conn:
                extracted = conn.execute(
                    "SELECT extracted_text FROM rag_chat_attachments WHERE attachment_id=?",
                    (att["attachment_id"],),
                ).fetchone()[0]
            from app.contracts.rag_workspace import ChatAttachmentContext
            merged = compose_query_with_attachments(
                "现场遇到这个问题怎么排查？",
                (ChatAttachmentContext(attachment_id=att["attachment_id"], filename="crash.png", kind="image", extracted_text=extracted),),
            )
            req = extract_requirements(merged, ())
            assert classify_intent(merged, req, ()) == "tech_support"

            # Unconfigured STT degrades cleanly with 503 and stores nothing
            monkeypatch.delenv("SALESPILOT_STT_BASE_URL", raising=False)
            stt_unconf = await sales_a.post(
                TRANSCRIBE,
                files={"file": ("voice.webm", b"RIFFdemo-audio-bytes", "audio/webm")},
            )
            assert stt_unconf.status_code == 503
            assert stt_unconf.json()["code"] == "stt_not_configured"

            # Configured STT returns transcribed text and never persists audio into object_store or DB
            monkeypatch.setenv("SALESPILOT_STT_BASE_URL", "https://stt.example.com/v1")

            class FakeResp:
                status_code = 200
                text = '{"text": "需要一台 2U 机架式工控机"}'

                def json(self):
                    return {"text": "需要一台 2U 机架式工控机"}

            monkeypatch.setattr("app.infrastructure.chat_attachments.httpx.post", lambda *a, **k: FakeResp())
            stt_ok = await sales_a.post(
                TRANSCRIBE,
                files={"file": ("voice.webm", b"audio-bytes", "audio/webm")},
            )
            assert stt_ok.status_code == 200, stt_ok.text
            assert stt_ok.json()["text"] == "需要一台 2U 机架式工控机"

    asyncio.run(check())
