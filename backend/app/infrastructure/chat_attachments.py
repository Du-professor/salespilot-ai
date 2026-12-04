"""会话级多模态附件（图片/文档）与即转即焚语音转写服务，严格与资料库隔离。"""
from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi.responses import StreamingResponse

from app.api.errors import ApiProblem
from app.auth.sessions import Principal
from app.contracts.rag_workspace import (
    ChatAttachmentContext,
    ChatAttachmentSummary,
    RagDocumentError,
    RagUnavailable,
    SpeechTranscription,
)
from app.infrastructure.uploads import parse_library_sections
from app.rag.chat import ChatServiceError
from app.rag.parsing import IMAGE_MIME_TYPES, call_external_parser, parse_document

CHAT_IMAGE_MAX_BYTES = 10_000_000
CHAT_DOCUMENT_MAX_BYTES = 20_000_000
CHAT_AUDIO_MAX_BYTES = 10_000_000
MAX_ATTACHMENTS_PER_TURN = 5
ATTACHMENT_TTL_DAYS = 30
DRAFT_TTL_HOURS = 24
SINGLE_ATTACHMENT_TEXT_LIMIT = 6000
TURN_ATTACHMENT_TOTAL_LIMIT = 12000

CHAT_DOCUMENT_MIME_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv; charset=utf-8",
    ".tsv": "text/tab-separated-values; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".markdown": "text/markdown; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}

CHAT_AUDIO_MIME_TYPES: dict[str, str] = {
    ".webm": "audio/webm",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".mp4": "audio/mp4",
}

_CHAT_VLM_SYSTEM = (
    "你是工业及企业IT产品选型与技术支持识图助手。用户临时上传了一张照片、参数表截图、"
    "设备铭牌或系统报错界面，请你准确提取图中的所有关键文字、参数数字、型号标识、接口样式、"
    "物理尺寸/安装环境或软件报错信息。请输出简洁清晰的结构化文本，严禁编造图上不存在的信息。"
)


def _now() -> datetime:
    return datetime.now(UTC)


def _preview(text: str, limit: int = 220) -> str:
    compact = " ".join((text or "").split())
    if len(compact) <= limit:
        return compact
    return compact[:limit].rstrip() + "…"


def _validate_image_magic(suffix: str, payload: bytes) -> None:
    if suffix == ".png" and not payload.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ApiProblem(422, "invalid_file", "文件不是有效的 PNG 图片。")
    if suffix in {".jpg", ".jpeg"} and not payload.startswith(b"\xff\xd8\xff"):
        raise ApiProblem(422, "invalid_file", "文件不是有效的 JPEG 图片。")
    if suffix == ".webp" and not (len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP"):
        raise ApiProblem(422, "invalid_file", "文件不是有效的 WEBP 图片。")


def detect_attachment_type(filename: str, payload: bytes) -> tuple[Literal["image", "document"], str]:
    suffix = Path(filename).suffix.lower()
    if suffix in IMAGE_MIME_TYPES:
        if len(payload) > CHAT_IMAGE_MAX_BYTES:
            raise ApiProblem(422, "invalid_file_size", "单张图片附件不能超过 10 MB。")
        _validate_image_magic(suffix, payload)
        return "image", IMAGE_MIME_TYPES[suffix]
    if suffix in CHAT_DOCUMENT_MIME_TYPES:
        if len(payload) > CHAT_DOCUMENT_MAX_BYTES:
            raise ApiProblem(422, "invalid_file_size", "单个文档附件不能超过 20 MB。")
        if suffix == ".pdf" and not payload.startswith(b"%PDF-"):
            raise ApiProblem(422, "invalid_file", "文件不是有效的 PDF 文档。")
        return "document", CHAT_DOCUMENT_MIME_TYPES[suffix]
    raise ApiProblem(
        422,
        "unsupported_file_type",
        "会话附件仅支持图片（PNG/JPG/WEBP）及常见需求文档/表格（PDF/DOCX/PPTX/XLSX/CSV/TXT/MD/JSON）。",
    )


def _extract_attachment_text(
    app_state,
    actor: Principal,
    *,
    filename: str,
    kind: Literal["image", "document"],
    media_type: str,
    payload: bytes,
    vision_model_config_id: str | None = None,
) -> tuple[Literal["ready", "failed"], str, str | None]:
    model_configs = getattr(app_state, "model_configs", None)
    if kind == "image":
        parser = None
        if model_configs is not None:
            try:
                parser = model_configs.parser_for_org(actor.org_id, config_id=vision_model_config_id)
            except RagUnavailable as exc:
                return "failed", "", str(exc)
        if parser is None:
            return "failed", "", "尚未配置并启用图片理解模型（vlmModel），暂无法识别聊天图片。"
        try:
            if hasattr(parser, "understand_image"):
                text = parser.understand_image(
                    filename,
                    payload,
                    media_type,
                    system=_CHAT_VLM_SYSTEM,
                    prompt=(
                        f"请提取用户上传图片《{filename}》中的全部产品需求参数、设备铭牌型号、"
                        "接口清单、环境条件或系统故障报错详情："
                    ),
                )
            else:
                sections = call_external_parser(filename, payload, base_url=parser[0], api_key=parser[1])
                text = "\n".join(item.text for item in sections)
        except (ChatServiceError, RagUnavailable, RagDocumentError, ApiProblem) as exc:
            return "failed", "", str(exc)
        cleaned = (text or "").strip()
        if not cleaned:
            return "failed", "", "图片未识别出有效文字或设备信息，请更换清晰图片或补充文字说明。"
        return "ready", cleaned[:SINGLE_ATTACHMENT_TEXT_LIMIT], None

    # 文档/表格类附件：优先使用轻量解析管线；若知识库绑定的外部解析器可用且本地未抽出则回退
    try:
        sections = parse_document(filename, payload, None, external_parser=None)
    except (ApiProblem, RagDocumentError, RagUnavailable) as exc:
        if isinstance(exc, RagDocumentError) and model_configs is not None:
            try:
                parser = model_configs.parser_for_org(actor.org_id, config_id=vision_model_config_id)
            except RagUnavailable:
                parser = None
            if isinstance(parser, tuple):
                try:
                    sections = parse_document(filename, payload, None, external_parser=parser)
                except (ApiProblem, RagDocumentError, RagUnavailable) as ext_exc:
                    return "failed", "", str(ext_exc)
            else:
                return "failed", "", str(exc)
        else:
            return "failed", "", str(exc)
    except Exception:
        try:
            raw_sections = parse_library_sections(filename, payload, None)
            sections = tuple(
                type("S", (), {"page": p, "section": s, "text": t})()
                for p, s, t in raw_sections
            )
        except ApiProblem as exc:
            return "failed", "", str(exc)

    parts: list[str] = []
    total = 0
    for item in sections:
        body = (item.text or "").strip()
        if not body:
            continue
        locator = f"[第 {item.page} 页] " if getattr(item, "page", None) else (
            f"[{item.section}] " if getattr(item, "section", None) else ""
        )
        piece = f"{locator}{body}"
        if total + len(piece) > SINGLE_ATTACHMENT_TEXT_LIMIT:
            remain = SINGLE_ATTACHMENT_TEXT_LIMIT - total
            if remain > 80:
                parts.append(piece[:remain].rstrip() + "…")
            break
        parts.append(piece)
        total += len(piece) + 1
    combined = "\n".join(parts).strip()
    if not combined:
        return "failed", "", "文档中未提取到可阅读文本（若为扫描件图片请直接截屏上传）。"
    return "ready", combined, None


def _row_to_summary(row: sqlite3.Row) -> ChatAttachmentSummary:
    return ChatAttachmentSummary(
        attachment_id=row["attachment_id"],
        filename=row["filename"],
        media_type=row["media_type"],
        kind=row["kind"],
        size_bytes=int(row["size_bytes"]),
        status=row["status"],
        preview_excerpt=_preview(row["extracted_text"]) if row["status"] == "ready" else "",
        error_message=row["error_message"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _gc_unreferenced_objects(connection: sqlite3.Connection, object_store, uris: set[str]) -> None:
    if object_store is None or not uris:
        return
    for uri in uris:
        if not uri:
            continue
        in_library = connection.execute(
            "SELECT 1 FROM library_document_versions WHERE storage_uri=? LIMIT 1",
            (uri,),
        ).fetchone()
        if in_library is not None:
            continue
        in_chat = connection.execute(
            "SELECT 1 FROM rag_chat_attachments WHERE storage_uri=? LIMIT 1",
            (uri,),
        ).fetchone()
        if in_chat is None:
            object_store.delete(uri)


def purge_expired_attachments(database, object_store, *, org_id: str, user_id: str) -> None:
    now_iso = _now().isoformat()
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        rows = connection.execute(
            """SELECT attachment_id, storage_uri FROM rag_chat_attachments
            WHERE org_id=? AND user_id=? AND (
                (turn_id IS NULL AND expires_at < ?)
                OR expires_at < ?
            )""",
            (org_id, user_id, now_iso, now_iso),
        ).fetchall()
        if not rows:
            return
        ids = [row["attachment_id"] for row in rows]
        uris = {row["storage_uri"] for row in rows}
        placeholders = ",".join("?" for _ in ids)
        connection.execute(
            f"DELETE FROM rag_chat_attachments WHERE attachment_id IN ({placeholders})",
            ids,
        )
        _gc_unreferenced_objects(connection, object_store, uris)


def save_and_parse_chat_attachment(
    app_state,
    actor: Principal,
    *,
    conversation_id: str,
    filename: str,
    source_path: Path,
    size_bytes: int,
    digest: str,
    vision_model_config_id: str | None = None,
) -> ChatAttachmentSummary:
    if size_bytes <= 0:
        raise ApiProblem(422, "invalid_file_size", "不能上传空文件。")
    payload = source_path.read_bytes()
    kind, media_type = detect_attachment_type(filename, payload)

    database = app_state.database
    object_store = app_state.object_store
    purge_expired_attachments(database, object_store, org_id=actor.org_id, user_id=actor.user_id)

    storage_uri = object_store.put_file(source_path, digest=digest)
    status, extracted_text, error_message = _extract_attachment_text(
        app_state,
        actor,
        filename=filename,
        kind=kind,
        media_type=media_type,
        payload=payload,
        vision_model_config_id=vision_model_config_id,
    )

    now = _now()
    expires_at = (
        now + timedelta(days=ATTACHMENT_TTL_DAYS)
        if status == "ready"
        else now + timedelta(hours=DRAFT_TTL_HOURS)
    )
    attachment_id = f"att-{uuid4().hex[:16]}"
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """INSERT INTO rag_chat_attachments (
                attachment_id, org_id, user_id, conversation_id, turn_id,
                filename, media_type, kind, size_bytes, digest, storage_uri,
                status, extracted_text, error_message, created_at, expires_at
            ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                attachment_id,
                actor.org_id,
                actor.user_id,
                conversation_id,
                Path(filename).name[:180] or "attachment",
                media_type,
                kind,
                size_bytes,
                digest,
                storage_uri,
                status,
                extracted_text,
                error_message,
                now.isoformat(),
                expires_at.isoformat(),
            ),
        )
        row = connection.execute(
            "SELECT * FROM rag_chat_attachments WHERE attachment_id=?",
            (attachment_id,),
        ).fetchone()
    return _row_to_summary(row)


def resolve_pending_turn_attachments(
    connection: sqlite3.Connection,
    *,
    org_id: str,
    user_id: str,
    conversation_id: str,
    attachment_ids: tuple[str, ...],
) -> tuple[list[ChatAttachmentSummary], list[ChatAttachmentContext]]:
    if not attachment_ids:
        return [], []
    unique_ids = list(dict.fromkeys(attachment_ids))
    if len(unique_ids) > MAX_ATTACHMENTS_PER_TURN:
        raise ApiProblem(422, "too_many_attachments", f"单轮最多支持附加 {MAX_ATTACHMENTS_PER_TURN} 个文件或图片。")
    placeholders = ",".join("?" for _ in unique_ids)
    rows = connection.execute(
        f"""SELECT * FROM rag_chat_attachments
        WHERE org_id=? AND user_id=? AND conversation_id=? AND attachment_id IN ({placeholders})""",
        (org_id, user_id, conversation_id, *unique_ids),
    ).fetchall()
    by_id = {row["attachment_id"]: row for row in rows}
    if len(by_id) != len(unique_ids):
        raise ApiProblem(404, "attachment_not_found", "部分附件不存在或不属于当前会话，请重新上传。")

    summaries: list[ChatAttachmentSummary] = []
    contexts: list[ChatAttachmentContext] = []
    remaining_chars = TURN_ATTACHMENT_TOTAL_LIMIT
    for att_id in unique_ids:
        row = by_id[att_id]
        if row["turn_id"] is not None:
            raise ApiProblem(409, "attachment_already_used", f"附件「{row['filename']}」已随上一条消息发送。")
        if row["status"] != "ready" or not (row["extracted_text"] or "").strip():
            raise ApiProblem(
                422,
                "attachment_not_ready",
                row["error_message"] or f"附件「{row['filename']}」尚未识别成功，请移除或重新上传。",
            )
        summaries.append(_row_to_summary(row))
        snippet = (row["extracted_text"] or "").strip()
        if remaining_chars > 0:
            if len(snippet) > remaining_chars:
                snippet = snippet[:remaining_chars].rstrip() + "…"
            contexts.append(ChatAttachmentContext(
                attachment_id=row["attachment_id"],
                filename=row["filename"],
                kind=row["kind"],
                extracted_text=snippet,
            ))
            remaining_chars = max(0, remaining_chars - len(snippet))
    return summaries, contexts


def bind_attachments_to_turn(
    connection: sqlite3.Connection,
    *,
    org_id: str,
    user_id: str,
    conversation_id: str,
    turn_id: str,
    attachment_ids: tuple[str, ...],
) -> None:
    if not attachment_ids:
        return
    unique_ids = list(dict.fromkeys(attachment_ids))
    placeholders = ",".join("?" for _ in unique_ids)
    new_expiry = (_now() + timedelta(days=ATTACHMENT_TTL_DAYS)).isoformat()
    updated = connection.execute(
        f"""UPDATE rag_chat_attachments
        SET turn_id=?, expires_at=?
        WHERE org_id=? AND user_id=? AND conversation_id=? AND turn_id IS NULL
          AND attachment_id IN ({placeholders})""",
        (turn_id, new_expiry, org_id, user_id, conversation_id, *unique_ids),
    ).rowcount
    if updated != len(unique_ids):
        raise ApiProblem(409, "attachment_conflict", "部分附件已被其他消息使用，请重试。")


def load_attachments_by_turn(
    connection: sqlite3.Connection,
    *,
    org_id: str,
    user_id: str,
    turn_ids: list[str],
) -> dict[str, tuple[ChatAttachmentSummary, ...]]:
    if not turn_ids:
        return {}
    placeholders = ",".join("?" for _ in turn_ids)
    rows = connection.execute(
        f"""SELECT * FROM rag_chat_attachments
        WHERE org_id=? AND user_id=? AND turn_id IN ({placeholders})
        ORDER BY created_at ASC, attachment_id ASC""",
        (org_id, user_id, *turn_ids),
    ).fetchall()
    grouped: dict[str, list[ChatAttachmentSummary]] = {}
    for row in rows:
        grouped.setdefault(row["turn_id"], []).append(_row_to_summary(row))
    return {key: tuple(items) for key, items in grouped.items()}


def delete_draft_attachment(
    database,
    object_store,
    *,
    org_id: str,
    user_id: str,
    attachment_id: str,
) -> None:
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """SELECT storage_uri, turn_id FROM rag_chat_attachments
            WHERE org_id=? AND user_id=? AND attachment_id=?""",
            (org_id, user_id, attachment_id),
        ).fetchone()
        if row is None:
            raise ApiProblem(404, "attachment_not_found", "找不到对应的附件。")
        if row["turn_id"] is not None:
            raise ApiProblem(409, "attachment_bound", "已随消息发送的附件随会话管理，不支持单独删除。")
        connection.execute(
            "DELETE FROM rag_chat_attachments WHERE org_id=? AND user_id=? AND attachment_id=?",
            (org_id, user_id, attachment_id),
        )
        _gc_unreferenced_objects(connection, object_store, {row["storage_uri"]})


def cleanup_conversation_attachments(
    connection: sqlite3.Connection,
    object_store,
    *,
    org_id: str,
    user_id: str,
    conversation_id: str,
) -> None:
    rows = connection.execute(
        """SELECT attachment_id, storage_uri FROM rag_chat_attachments
        WHERE org_id=? AND user_id=? AND conversation_id=?""",
        (org_id, user_id, conversation_id),
    ).fetchall()
    if not rows:
        return
    uris = {row["storage_uri"] for row in rows}
    connection.execute(
        "DELETE FROM rag_chat_attachments WHERE org_id=? AND user_id=? AND conversation_id=?",
        (org_id, user_id, conversation_id),
    )
    _gc_unreferenced_objects(connection, object_store, uris)


def stream_chat_attachment(
    database,
    object_store,
    *,
    org_id: str,
    user_id: str,
    attachment_id: str,
) -> StreamingResponse:
    with database.connect() as connection:
        row = connection.execute(
            """SELECT filename, media_type, kind, size_bytes, storage_uri FROM rag_chat_attachments
            WHERE org_id=? AND user_id=? AND attachment_id=?""",
            (org_id, user_id, attachment_id),
        ).fetchone()
    if row is None or not object_store.exists(row["storage_uri"]):
        raise ApiProblem(404, "attachment_not_found", "找不到该会话附件。")

    disposition = "inline" if row["kind"] == "image" else "attachment"
    encoded = quote(row["filename"], safe="")
    headers = {
        "Content-Disposition": f"{disposition}; filename=\"attachment\"; filename*=UTF-8''{encoded}",
        "Content-Length": str(row["size_bytes"]),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    return StreamingResponse(
        object_store.open_stream(row["storage_uri"]),
        media_type=row["media_type"],
        headers=headers,
    )


def transcribe_audio_upload(filename: str, payload: bytes) -> SpeechTranscription:
    """Ephemeral speech-to-text transcription: audio bytes are never stored permanently."""
    suffix = Path(filename or "voice.webm").suffix.lower() or ".webm"
    mime_type = CHAT_AUDIO_MIME_TYPES.get(suffix)
    if mime_type is None:
        raise ApiProblem(422, "unsupported_audio_type", "仅支持 WebM、WAV、MP3、M4A 或 OGG 语音格式。")
    if not payload or len(payload) > CHAT_AUDIO_MAX_BYTES:
        raise ApiProblem(422, "invalid_file_size", "语音文件大小应在 1B 至 10 MB 之间。")

    stt_base = (os.getenv("SALESPILOT_STT_BASE_URL") or "").strip().rstrip("/")
    if not stt_base:
        raise ApiProblem(
            503,
            "stt_not_configured",
            "服务端暂未配置语音转写服务（SALESPILOT_STT_BASE_URL），请使用浏览器内置语音输入或手动输入文字。",
        )
    endpoint = stt_base if stt_base.endswith("/audio/transcriptions") else f"{stt_base}/audio/transcriptions"
    api_key = (os.getenv("SALESPILOT_STT_API_KEY") or "").strip()
    model_id = (os.getenv("SALESPILOT_STT_MODEL") or "whisper-1").strip()
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        response = httpx.post(
            endpoint,
            data={"model": model_id, "language": "zh"},
            files={"file": (Path(filename or "voice.webm").name, payload, mime_type)},
            headers=headers,
            timeout=30.0,
        )
    except (httpx.TimeoutException, httpx.TransportError):
        raise ApiProblem(503, "stt_unavailable", "语音转写服务连接超时，请重试或改用文字输入。") from None
    if response.status_code >= 400:
        raise ApiProblem(503, "stt_failed", f"语音转写服务返回 HTTP {response.status_code}。")
    try:
        data = response.json()
        text = str(data.get("text") or "").strip()
    except ValueError:
        text = response.text.strip()
    if not text:
        raise ApiProblem(422, "stt_empty", "未识别出清晰语音内容，请重试。")
    return SpeechTranscription(text=text, provider=model_id)
