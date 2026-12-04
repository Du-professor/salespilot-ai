import base64
import os
import re
from pathlib import Path

import httpx

from app.api.errors import ApiProblem
from app.contracts.rag_workspace import RagDocumentError, RagUnavailable
from app.infrastructure.uploads import parse_library_sections as parse_sections

from .industrial import industrial_docx
from .models import ParsedSection

IMAGE_MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def call_external_parser(
    filename: str,
    payload: bytes,
    *,
    base_url: str,
    api_key: str | None = None,
    timeout: float = 180.0,
) -> tuple[ParsedSection, ...]:
    """Call an external OCR / high-precision document parser service (e.g. MinerU / Doc2X gateway)."""
    clean_base = base_url.strip().rstrip("/")
    url = clean_base if clean_base.endswith("/parse") else f"{clean_base}/parse"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        response = httpx.post(
            url,
            json={
                "filename": filename,
                "content_base64": base64.b64encode(payload).decode("ascii"),
            },
            headers=headers,
            timeout=timeout,
        )
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise RagUnavailable(f"外部文档解析服务不可用：{exc.__class__.__name__}") from None
    if response.status_code == 429 or response.status_code >= 500:
        raise RagUnavailable(f"外部文档解析服务返回 HTTP {response.status_code}。")
    if response.status_code >= 400:
        raise RagDocumentError(f"外部文档解析拒绝该文件（HTTP {response.status_code}）。")
    try:
        items = response.json()["sections"]
        parsed = tuple(
            ParsedSection(
                page=item.get("page"),
                section=(item.get("section") or (f"第 {item['page']} 页" if item.get("page") else "正文"))[:180],
                text=str(item["text"]).strip(),
                model=item.get("model"),
            )
            for item in items
            if str(item.get("text", "")).strip()
        )
    except (KeyError, TypeError, ValueError):
        raise RagUnavailable("外部文档解析服务返回了无效结构。") from None
    if not parsed:
        raise RagDocumentError("资料没有可索引文字。")
    return parsed


def _external_parse(
    filename: str,
    payload: bytes,
    external_parser: tuple[str, str | None] | None = None,
) -> tuple[ParsedSection, ...] | None:
    suffix = Path(filename).suffix.lower()
    if suffix not in {".pdf", ".docx", ".pptx"}:
        return None
    if external_parser is not None:
        base_url, api_key = external_parser
        timeout = float(os.getenv("SALESPILOT_PARSER_TIMEOUT_SECONDS", "180"))
        return call_external_parser(filename, payload, base_url=base_url, api_key=api_key, timeout=timeout)
    base_url = (os.getenv("SALESPILOT_PARSER_BASE_URL") or "").strip().rstrip("/")
    if not base_url:
        return None
    api_key = (os.getenv("SALESPILOT_PARSER_API_KEY") or "").strip() or None
    timeout = float(os.getenv("SALESPILOT_PARSER_TIMEOUT_SECONDS", "180"))
    return call_external_parser(filename, payload, base_url=base_url, api_key=api_key, timeout=timeout)


def _parse_markdown_sections(text: str, default_section: str) -> tuple[ParsedSection, ...]:
    cleaned = (text or "").strip()
    if not cleaned:
        raise RagDocumentError("图片资料未提取到可索引文字。")
    parts = re.split(r"(?m)^#{1,6}[ \t]+(.+?)[ \t]*$", cleaned)
    sections: list[ParsedSection] = []
    if parts[0].strip():
        sections.append(ParsedSection(page=None, section=default_section[:180], text=parts[0].strip()))
    for index in range(1, len(parts), 2):
        heading = parts[index].strip()[:180] or default_section[:180]
        body = parts[index + 1].strip()
        if body:
            sections.append(ParsedSection(page=None, section=heading, text=body))
    if not sections:
        sections.append(ParsedSection(page=None, section=default_section[:180], text=cleaned))
    return tuple(sections)


def parse_document(
    filename: str,
    payload: bytes,
    artifacts: Path | None,
    *,
    external_parser=None,
) -> tuple[ParsedSection, ...]:
    suffix = Path(filename).suffix.lower()
    if suffix in IMAGE_MIME_TYPES:
        if external_parser is not None and hasattr(external_parser, "understand_image"):
            text = external_parser.understand_image(filename, payload, IMAGE_MIME_TYPES[suffix])
            return _parse_markdown_sections(text, default_section=f"图片解析 · {filename}")
        if isinstance(external_parser, tuple):
            return call_external_parser(
                filename,
                payload,
                base_url=external_parser[0],
                api_key=external_parser[1],
                timeout=float(os.getenv("SALESPILOT_PARSER_TIMEOUT_SECONDS", "180")),
            )
        raise RagUnavailable("发布图片产品手册需要先配置并启用（或为知识库绑定）「图片理解模型（vlmModel）」。")
    if suffix == ".docx":
        try:
            if industrial := industrial_docx(filename, payload):
                return industrial
        except ApiProblem as exc:
            if exc.status >= 500:
                raise RagUnavailable(str(exc)) from None
            raise RagDocumentError(str(exc)) from None
    gateway = external_parser if isinstance(external_parser, tuple) else None
    if external := _external_parse(filename, payload, gateway):
        return external
    try:
        sections = parse_sections(filename, payload, artifacts)
    except ApiProblem as exc:
        if exc.status >= 500:
            raise RagUnavailable(str(exc)) from None
        raise RagDocumentError(str(exc)) from None
    parsed = tuple(ParsedSection(page=page, section=section, text=text) for page, section, text in sections)
    if not parsed:
        raise RagDocumentError("资料没有可索引文字。")
    return parsed
