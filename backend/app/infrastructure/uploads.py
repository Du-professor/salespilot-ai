import base64
import binascii
import codecs
import csv
import datetime as dt
import hashlib
import json
import os
import re
import threading
from html.parser import HTMLParser
from io import BytesIO, StringIO
from pathlib import Path
from typing import Annotated, ClassVar
from zipfile import BadZipFile, ZipFile

from defusedxml import ElementTree as SafeElementTree
from pydantic import Field

from app.api.errors import ApiProblem
from app.contracts.common import ContractModel, Text

MAX_BYTES = 2_000_000
LIBRARY_MAX_BYTES = 200_000_000
MAX_ARCHIVE_EXPANDED_BYTES = 12_000_000
LIBRARY_DOCX_MAX_EXPANDED_BYTES = 200_000_000
LIBRARY_PPTX_MAX_EXPANDED_BYTES = 200_000_000
LIBRARY_XLSX_MAX_EXPANDED_BYTES = 200_000_000
LIBRARY_MAX_PAGES = 500
LIBRARY_MAX_SECTIONS = 4000
LIBRARY_MAX_TEXT_CHARS = 2_000_000
PDF_BATCH_PAGES = 25
OLE2_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
TABLE_BATCH_ROWS = 40
_CONVERTER_CACHE: dict[tuple[str, str], object] = {}
_CONVERTER_LOCK = threading.Lock()
_BOUNDARY_RE = re.compile(r'boundary=(?:"([^"]+)"|([^;\s]+))', re.I)
_DISPOSITION_NAME_RE = re.compile(r'name="([^"]+)"')
_DISPOSITION_FILENAME_RE = re.compile(r'filename="([^"]*)"')


class FilePayload(ContractModel):
    max_bytes: ClassVar[int] = MAX_BYTES
    filename: Annotated[Text, Field(max_length=180)]
    content_base64: Annotated[str, Field(max_length=2_666_668)]

    def bytes(self) -> bytes:
        try:
            payload = base64.b64decode(self.content_base64, validate=True)
        except (ValueError, binascii.Error):
            raise ApiProblem(422, "invalid_file", "文件内容格式不正确。") from None
        if not payload or len(payload) > self.max_bytes:
            raise ApiProblem(422, "invalid_file_size", f"请提供不超过 {self.max_bytes // 1_000_000} MB 的非空文件。")
        return payload

    @property
    def suffix(self) -> str:
        return Path(self.filename).suffix.lower()


class LibraryFilePayload(FilePayload):
    max_bytes: ClassVar[int] = LIBRARY_MAX_BYTES
    content_base64: Annotated[str, Field(max_length=((LIBRARY_MAX_BYTES + 2) // 3) * 4)]


def _verify_zip_archive(archive: ZipFile, member: str, max_expanded_bytes: int) -> None:
    entries = archive.infolist()
    if (
        len(entries) > 1000
        or sum(item.file_size for item in entries) > max_expanded_bytes
        or member not in archive.namelist()
    ):
        raise ApiProblem(422, "invalid_archive", "文件结构或解压大小超出限制。")
    # Stream-verify actual decompressed byte count so forged ZIP headers cannot bypass the limit.
    expanded = 0
    for entry in entries:
        if entry.is_dir():
            continue
        with archive.open(entry, "r") as stream:
            while True:
                remaining = max_expanded_bytes - expanded
                block = stream.read(min(65536, remaining + 1))
                if not block:
                    break
                expanded += len(block)
                if expanded > max_expanded_bytes:
                    raise ApiProblem(422, "invalid_archive", "文件结构或解压大小超出限制。")


def validate_archive(
    payload: bytes, member: str, *, max_expanded_bytes: int = MAX_ARCHIVE_EXPANDED_BYTES,
) -> None:
    try:
        with ZipFile(BytesIO(payload)) as archive:
            _verify_zip_archive(archive, member, max_expanded_bytes)
    except (BadZipFile, RuntimeError):
        raise ApiProblem(422, "invalid_archive", "文件结构不正确。") from None


def validate_archive_file(
    path: Path, member: str, *, max_expanded_bytes: int = MAX_ARCHIVE_EXPANDED_BYTES,
) -> None:
    try:
        with ZipFile(path) as archive:
            _verify_zip_archive(archive, member, max_expanded_bytes)
    except (BadZipFile, RuntimeError):
        raise ApiProblem(422, "invalid_archive", "文件结构不正确。") from None


def decode_text_bytes(payload: bytes) -> str:
    """将文本字节流按 UTF-8(BOM) 解码，失败时自动回退 GB18030(GBK)。"""
    if b"\x00" in payload:
        raise ApiProblem(422, "invalid_text_encoding", "请上传 UTF-8 或 GBK/GB18030 编码文本。")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return payload.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ApiProblem(422, "invalid_text_encoding", "请上传 UTF-8 或 GBK/GB18030 编码文本。")


def validate_text_bytes(payload: bytes) -> str:
    decoded = decode_text_bytes(payload)
    if not decoded.strip():
        raise ApiProblem(422, "invalid_document_text", "文件没有可检索的文字。")
    return decoded


def validate_text_file(path: Path) -> None:
    for encoding in ("utf-8-sig", "gb18030"):
        decoder = codecs.getincrementaldecoder(encoding)()
        has_text = False
        try:
            with path.open("rb") as handle:
                while True:
                    chunk = handle.read(65536)
                    if not chunk:
                        break
                    if b"\x00" in chunk:
                        raise ApiProblem(422, "invalid_text_encoding", "请上传 UTF-8 或 GBK/GB18030 编码文本。")
                    text = decoder.decode(chunk, final=False)
                    if not has_text and text.strip():
                        has_text = True
                tail = decoder.decode(b"", final=True)
                if not has_text and tail.strip():
                    has_text = True
        except UnicodeDecodeError:
            continue
        if not has_text:
            raise ApiProblem(422, "invalid_document_text", "文件没有可检索的文字。")
        return
    raise ApiProblem(422, "invalid_text_encoding", "请上传 UTF-8 或 GBK/GB18030 编码文本。")


def validate_json_bytes(payload: bytes) -> None:
    text = validate_text_bytes(payload)
    try:
        parsed = json.loads(text)
    except ValueError:
        raise ApiProblem(422, "invalid_document", "文件不是有效的 JSON 格式。") from None
    if parsed in (None, "", [], {}):
        raise ApiProblem(422, "invalid_document_text", "JSON 文件没有可检索的内容。")


def validate_json_file(path: Path) -> None:
    validate_text_file(path)
    if path.stat().st_size > LIBRARY_MAX_BYTES:
        raise ApiProblem(422, "invalid_file_size", "文件超出大小限制。")
    validate_json_bytes(path.read_bytes())


def validate_xls_bytes(payload: bytes) -> None:
    if len(payload) < len(OLE2_HEADER) or not payload.startswith(OLE2_HEADER):
        raise ApiProblem(422, "invalid_document", "文件不是有效的 XLS（Excel 97-2003）工作簿。")


def validate_xls_file(path: Path) -> None:
    with path.open("rb") as handle:
        head = handle.read(len(OLE2_HEADER))
    if not head.startswith(OLE2_HEADER):
        raise ApiProblem(422, "invalid_document", "文件不是有效的 XLS（Excel 97-2003）工作簿。")


def validate_pdf_file(path: Path) -> None:
    with path.open("rb") as handle:
        head = handle.read(5)
    if head != b"%PDF-":
        raise ApiProblem(422, "invalid_document", "文件不是有效的 PDF。")


async def stream_raw_upload(request, destination: Path, *, max_bytes: int = LIBRARY_MAX_BYTES) -> tuple[int, str]:
    hasher = hashlib.sha256()
    total = 0
    with destination.open("wb") as handle:
        async for chunk in request.stream():
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise ApiProblem(422, "invalid_file_size", f"请提供不超过 {max_bytes // 1_000_000} MB 的非空文件。")
            hasher.update(chunk)
            handle.write(chunk)
    if total == 0:
        raise ApiProblem(422, "invalid_file_size", f"请提供不超过 {max_bytes // 1_000_000} MB 的非空文件。")
    return total, hasher.hexdigest()


async def stream_multipart_upload(
    request, destination: Path, *, max_bytes: int = LIBRARY_MAX_BYTES,
) -> tuple[dict[str, str], str | None, int, str]:
    """Zero-dependency streaming multipart/form-data parser that writes the file part directly to disk."""
    content_type = request.headers.get("content-type", "")
    match = _BOUNDARY_RE.search(content_type)
    if not match:
        raise ApiProblem(422, "invalid_file", "无效的 multipart 请求头。")
    boundary = (match.group(1) or match.group(2)).encode("latin-1")
    delimiter = b"--" + boundary
    sep = b"\r\n" + delimiter

    fields: dict[str, str] = {}
    filename: str | None = None
    hasher = hashlib.sha256()
    total = 0
    saw_file = False

    state = "preamble"
    buf = bytearray()
    current_name: str | None = None
    current_is_file = False
    field_buf = bytearray()

    with destination.open("wb") as handle:
        async for raw_chunk in request.stream():
            if not raw_chunk:
                continue
            buf.extend(raw_chunk)
            while True:
                if state == "preamble":
                    idx = buf.find(delimiter)
                    if idx < 0:
                        if len(buf) > len(delimiter) + 4:
                            del buf[:-(len(delimiter) + 4)]
                        break
                    del buf[:idx + len(delimiter)]
                    state = "after_boundary"
                elif state == "after_boundary":
                    if len(buf) < 2:
                        break
                    if buf[:2] == b"--":
                        state = "done"
                        break
                    if buf[:2] == b"\r\n":
                        del buf[:2]
                        state = "headers"
                    else:
                        raise ApiProblem(422, "invalid_file", "无效的 multipart 分隔符。")
                elif state == "headers":
                    idx = buf.find(b"\r\n\r\n")
                    if idx < 0:
                        if len(buf) > 16_384:
                            raise ApiProblem(422, "invalid_file", "表单头过大。")
                        break
                    header_text = bytes(buf[:idx]).decode("utf-8", errors="replace")
                    del buf[:idx + 4]
                    current_name = None
                    current_is_file = False
                    for line in header_text.split("\r\n"):
                        if line.lower().startswith("content-disposition:"):
                            name_match = _DISPOSITION_NAME_RE.search(line)
                            if name_match:
                                current_name = name_match.group(1)
                            file_match = _DISPOSITION_FILENAME_RE.search(line)
                            if file_match is not None:
                                current_is_file = True
                                filename = file_match.group(1)
                                saw_file = True
                    field_buf.clear()
                    state = "body"
                elif state == "body":
                    idx = buf.find(sep)
                    if idx >= 0:
                        piece = bytes(buf[:idx])
                        del buf[:idx + len(sep)]
                        if current_is_file:
                            total += len(piece)
                            if total > max_bytes:
                                raise ApiProblem(
                                    422, "invalid_file_size",
                                    f"请提供不超过 {max_bytes // 1_000_000} MB 的非空文件。",
                                )
                            hasher.update(piece)
                            handle.write(piece)
                        elif current_name is not None:
                            field_buf.extend(piece)
                            if len(field_buf) > 4096:
                                raise ApiProblem(422, "invalid_request", "表单字段过长。")
                            fields[current_name] = field_buf.decode("utf-8", errors="strict")
                        state = "after_boundary"
                    else:
                        keep = len(sep)
                        if len(buf) > keep:
                            flush = bytes(buf[:-keep])
                            del buf[:-keep]
                            if current_is_file:
                                total += len(flush)
                                if total > max_bytes:
                                    raise ApiProblem(
                                        422, "invalid_file_size",
                                        f"请提供不超过 {max_bytes // 1_000_000} MB 的非空文件。",
                                    )
                                hasher.update(flush)
                                handle.write(flush)
                            elif current_name is not None:
                                field_buf.extend(flush)
                                if len(field_buf) > 4096:
                                    raise ApiProblem(422, "invalid_request", "表单字段过长。")
                        break
                else:
                    break
            if state == "done":
                break

    if not saw_file or total == 0:
        raise ApiProblem(422, "invalid_file_size", f"请提供不超过 {max_bytes // 1_000_000} MB 的非空文件。")
    return fields, filename, total, hasher.hexdigest()


def document_sections(
    file: FilePayload, payload: bytes, artifacts: Path | None
) -> list[tuple[int | None, str, str]]:
    return parse_sections(file.filename, payload, artifacts)


def parse_sections(
    filename: str, payload: bytes, artifacts: Path | None,
    *,
    max_file_size: int = MAX_BYTES,
    max_docx_expanded: int = MAX_ARCHIVE_EXPANDED_BYTES,
    max_pptx_expanded: int = MAX_ARCHIVE_EXPANDED_BYTES,
    max_xlsx_expanded: int = MAX_ARCHIVE_EXPANDED_BYTES,
    max_pages: int = 50,
    max_sections: int = 200,
    max_text_chars: int = 120_000,
) -> list[tuple[int | None, str, str]]:
    suffix = Path(filename).suffix.lower()
    if suffix in {".txt", ".md", ".markdown"}:
        sections = _parse_markdown_or_text(payload)
    elif suffix in {".xlsx", ".xlsm"}:
        sections = _parse_xlsx(payload, max_xlsx_expanded)
    elif suffix == ".xls":
        sections = _parse_xls(payload)
    elif suffix in {".csv", ".tsv"}:
        sections = _parse_delimited(payload, delimiter="\t" if suffix == ".tsv" else ",")
    elif suffix in {".html", ".htm"}:
        sections = _parse_html(payload)
    elif suffix == ".json":
        sections = _parse_json(payload)
    elif suffix in {".pdf", ".docx", ".pptx"}:
        sections = _convert_document(
            suffix, payload, artifacts, max_file_size, max_docx_expanded, max_pptx_expanded, max_pages,
        )
    else:
        raise ApiProblem(
            422,
            "unsupported_document",
            "支持 PDF、DOCX、PPTX、Excel（XLSX/XLSM/XLS）、CSV/TSV、TXT、Markdown、HTML、JSON 及 PNG/JPG/WEBP 图片。",
        )
    sections = [item for item in sections if item[2]]
    if not sections or len(sections) > max_sections or sum(len(item[2]) for item in sections) > max_text_chars:
        raise ApiProblem(422, "invalid_document_text", "资料没有可引用文字，或段落和正文超出限制。")
    return sections


def parse_library_sections(filename: str, payload: bytes, artifacts: Path | None) -> list[tuple[int | None, str, str]]:
    return parse_sections(
        filename,
        payload,
        artifacts,
        max_file_size=LIBRARY_MAX_BYTES,
        max_docx_expanded=LIBRARY_DOCX_MAX_EXPANDED_BYTES,
        max_pptx_expanded=LIBRARY_PPTX_MAX_EXPANDED_BYTES,
        max_xlsx_expanded=LIBRARY_XLSX_MAX_EXPANDED_BYTES,
        max_pages=LIBRARY_MAX_PAGES,
        max_sections=LIBRARY_MAX_SECTIONS,
        max_text_chars=LIBRARY_MAX_TEXT_CHARS,
    )


def _get_converter(suffix: str, artifacts: Path | None):
    key = (suffix, str(artifacts.resolve()) if artifacts is not None else "")
    with _CONVERTER_LOCK:
        cached = _CONVERTER_CACHE.get(key)
        if cached is not None:
            return cached
        try:
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import PdfPipelineOptions
            from docling.document_converter import DocumentConverter, PdfFormatOption
        except ImportError:
            raise ApiProblem(503, "document_parser_unavailable", "Docling 解析组件尚未安装。") from None
        formats = {".pdf": InputFormat.PDF, ".docx": InputFormat.DOCX, ".pptx": InputFormat.PPTX}
        converter = DocumentConverter(
            allowed_formats=[formats[suffix]],
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=PdfPipelineOptions(
                artifacts_path=artifacts, document_timeout=180, enable_remote_services=False,
            ))} if suffix == ".pdf" else {},
        )
        _CONVERTER_CACHE[key] = converter
        return converter


def _export_document_pages(document) -> list[tuple[int | None, str, str]]:
    sections: list[tuple[int | None, str, str]] = []
    pages = sorted(document.pages)
    if not pages:
        text = document.export_to_markdown().strip()
        return [(None, "正文", text)] if text else []

    # Collect per-page supplemental text for items whose provenance spans multiple pages,
    # avoiding O(N^2) full-document re-conversions per spanning page.
    extra_by_page: dict[int, list[str]] = {}
    iterate = getattr(document, "iterate_items", None)
    if callable(iterate):
        for item, _ in iterate():
            prov = getattr(item, "prov", ()) or ()
            item_pages = sorted({location.page_no for location in prov if getattr(location, "page_no", None)})
            if len(item_pages) > 1:
                export_md = getattr(item, "export_to_markdown", None)
                snippet = ""
                if callable(export_md):
                    try:
                        snippet = export_md(doc=document).strip()
                    except TypeError:
                        snippet = export_md().strip()
                elif hasattr(item, "text") and isinstance(item.text, str):
                    snippet = item.text.strip()
                if snippet:
                    for page_no in item_pages[1:]:
                        extra_by_page.setdefault(page_no, []).append(snippet)

    for page in pages:
        text = document.export_to_markdown(page_no=page).strip()
        extras = [item for item in extra_by_page.get(page, ()) if item not in text]
        if extras:
            text = "\n\n".join([part for part in (text, *extras) if part]).strip()
        if text:
            sections.append((page, f"第 {page} 页", text))
    return sections


def _clean_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S") if (value.hour or value.minute or value.second) else value.strftime("%Y-%m-%d")
    if isinstance(value, dt.date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        text = str(int(value))
    else:
        text = str(value)
    return re.sub(r"\s+", " ", text).strip().replace("|", "\\|")


def _format_markdown_table(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    normalized = [row + [""] * (width - len(row)) for row in rows]
    header = normalized[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    for row in normalized[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _rows_to_markdown_sections(
    title_prefix: str,
    raw_rows: list[list[object]],
    *,
    batch_rows: int = TABLE_BATCH_ROWS,
) -> list[tuple[int | None, str, str]]:
    cleaned_rows: list[list[str]] = []
    for row in raw_rows:
        cells = [_clean_cell(cell) for cell in row]
        while cells and not cells[-1]:
            cells.pop()
        if any(cells):
            cleaned_rows.append(cells)
    if not cleaned_rows:
        return []
    width = max(len(row) for row in cleaned_rows)
    header = cleaned_rows[0] + [""] * (width - len(cleaned_rows[0]))
    if not any(header):
        header = [f"列{index + 1}" for index in range(width)]
    data_rows = cleaned_rows[1:]
    if not data_rows:
        return [(None, title_prefix[:180], _format_markdown_table([header]))]
    sections: list[tuple[int | None, str, str]] = []
    for start in range(0, len(data_rows), batch_rows):
        chunk = [header] + [row + [""] * (width - len(row)) for row in data_rows[start:start + batch_rows]]
        end = start + len(chunk) - 1
        title = title_prefix if len(data_rows) <= batch_rows else f"{title_prefix}（第 {start + 1}-{end} 行）"
        sections.append((None, title[:180], _format_markdown_table(chunk)))
    return sections


def _parse_markdown_or_text(payload: bytes) -> list[tuple[int | None, str, str]]:
    text = decode_text_bytes(payload)
    parts = re.split(r"(?m)^#{1,6}[ \t]+(.+?)[ \t]*$", text)
    sections = [(None, "正文", parts[0].strip())]
    sections.extend((None, parts[i].strip()[:180], parts[i + 1].strip()) for i in range(1, len(parts), 2))
    return sections


def _parse_xlsx(payload: bytes, max_expanded_bytes: int) -> list[tuple[int | None, str, str]]:
    validate_archive(payload, "xl/workbook.xml", max_expanded_bytes=max_expanded_bytes)
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise ApiProblem(503, "document_parser_unavailable", "Excel 解析组件 openpyxl 尚未安装。") from None
    workbook = None
    try:
        workbook = load_workbook(BytesIO(payload), read_only=True, data_only=True)
        sections: list[tuple[int | None, str, str]] = []
        for sheet_name in workbook.sheetnames:
            sheet = workbook[sheet_name]
            rows = [list(row) for row in sheet.iter_rows(values_only=True)]
            sections.extend(_rows_to_markdown_sections(f"工作表：{sheet_name}", rows))
        return sections
    except ApiProblem:
        raise
    except Exception:
        raise ApiProblem(422, "document_parse_failed", "Excel（XLSX/XLSM）解析失败或文件已损坏。") from None
    finally:
        if workbook is not None:
            workbook.close()


def _parse_xls(payload: bytes) -> list[tuple[int | None, str, str]]:
    validate_xls_bytes(payload)
    try:
        import xlrd
    except ImportError:
        raise ApiProblem(503, "document_parser_unavailable", "旧版 Excel 解析组件 xlrd 尚未安装。") from None
    try:
        workbook = xlrd.open_workbook(file_contents=payload)
        sections: list[tuple[int | None, str, str]] = []
        for sheet in workbook.sheets():
            rows: list[list[object]] = []
            for row_idx in range(sheet.nrows):
                row_values: list[object] = []
                for col_idx in range(sheet.ncols):
                    cell = sheet.cell(row_idx, col_idx)
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        row_values.append(xlrd.xldate_as_datetime(cell.value, workbook.datemode))
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        row_values.append(bool(cell.value))
                    else:
                        row_values.append(cell.value)
                rows.append(row_values)
            sections.extend(_rows_to_markdown_sections(f"工作表：{sheet.name}", rows))
        return sections
    except ApiProblem:
        raise
    except Exception:
        raise ApiProblem(422, "document_parse_failed", "Excel（XLS）解析失败或文件已损坏。") from None


def _parse_delimited(payload: bytes, *, delimiter: str) -> list[tuple[int | None, str, str]]:
    text = decode_text_bytes(payload)
    rows = list(csv.reader(StringIO(text), delimiter=delimiter))
    return _rows_to_markdown_sections("数据表", rows)


class _SimpleHtmlSectionParser(HTMLParser):
    """基于标准库的轻量 HTML 正文/标题/表格抽取器。"""

    _SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}
    _BLOCK_TAGS = {"p", "div", "li", "section", "article", "blockquote", "pre", "br", "hr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.sections: list[tuple[int | None, str, str]] = []
        self._skip_depth = 0
        self._heading_tag: str | None = None
        self._heading_buf: list[str] = []
        self._current_title = "正文"
        self._text_buf: list[str] = []
        self._in_table = False
        self._table_rows: list[list[object]] = []
        self._current_row: list[str] | None = None
        self._in_cell = False
        self._cell_buf: list[str] = []

    def _flush_text(self) -> None:
        raw = "".join(self._text_buf)
        self._text_buf.clear()
        lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in raw.splitlines()]
        body = "\n".join(line for line in lines if line)
        if body:
            self.sections.append((None, self._current_title[:180], body))

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._flush_text()
            self._heading_tag = tag
            self._heading_buf.clear()
        elif tag == "table":
            self._flush_text()
            self._in_table = True
            self._table_rows = []
        elif self._in_table and tag == "tr":
            self._current_row = []
        elif self._in_table and tag in {"td", "th"}:
            self._in_cell = True
            self._cell_buf.clear()
        elif tag == "li":
            self._text_buf.append("\n- ")
        elif tag in self._BLOCK_TAGS:
            self._text_buf.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self._SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if self._heading_tag == tag:
            heading = re.sub(r"\s+", " ", "".join(self._heading_buf)).strip()
            self._heading_tag = None
            self._heading_buf.clear()
            if heading:
                self._current_title = heading
        elif tag == "table" and self._in_table:
            if self._table_rows:
                self.sections.extend(_rows_to_markdown_sections(self._current_title or "表格", self._table_rows))
            self._in_table = False
            self._table_rows = []
            self._current_row = None
            self._in_cell = False
        elif self._in_table and tag == "tr":
            if self._current_row is not None:
                self._table_rows.append(list(self._current_row))
            self._current_row = None
        elif self._in_table and tag in {"td", "th"} and self._in_cell:
            if self._current_row is not None:
                self._current_row.append("".join(self._cell_buf).strip())
            self._in_cell = False
            self._cell_buf.clear()
        elif tag in self._BLOCK_TAGS:
            self._text_buf.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._heading_tag is not None:
            self._heading_buf.append(data)
        elif self._in_table and self._in_cell:
            self._cell_buf.append(data)
        elif not self._in_table:
            self._text_buf.append(data)

    def finish(self) -> list[tuple[int | None, str, str]]:
        self._flush_text()
        return self.sections


def _parse_html(payload: bytes) -> list[tuple[int | None, str, str]]:
    text = decode_text_bytes(payload)
    parser = _SimpleHtmlSectionParser()
    parser.feed(text)
    parser.close()
    return parser.finish()


def _split_long_text(title: str, text: str, *, max_chars: int = 4000) -> list[tuple[int | None, str, str]]:
    if len(text) <= max_chars:
        return [(None, title[:180], text)]
    parts: list[tuple[int | None, str, str]] = []
    lines = text.splitlines()
    buf: list[str] = []
    buf_len = 0
    part_no = 1
    for line in lines:
        if buf and buf_len + len(line) + 1 > max_chars:
            parts.append((None, f"{title[:165]} ({part_no})", "\n".join(buf)))
            part_no += 1
            buf = []
            buf_len = 0
        buf.append(line)
        buf_len += len(line) + 1
    if buf:
        parts.append((None, f"{title[:165]} ({part_no})" if part_no > 1 else title[:180], "\n".join(buf)))
    return parts


def _parse_json(payload: bytes) -> list[tuple[int | None, str, str]]:
    text = decode_text_bytes(payload)
    try:
        data = json.loads(text)
    except ValueError:
        raise ApiProblem(422, "invalid_document", "文件不是有效的 JSON 格式。") from None
    if isinstance(data, list) and data and all(isinstance(item, dict) for item in data):
        columns: list[str] = []
        seen: set[str] = set()
        for item in data:
            for key in item:
                key_str = str(key)
                if key_str not in seen:
                    seen.add(key_str)
                    columns.append(key_str)
        rows: list[list[object]] = [columns]
        for item in data:
            rows.append([
                json.dumps(item.get(col), ensure_ascii=False)
                if isinstance(item.get(col), (dict, list))
                else item.get(col, "")
                for col in columns
            ])
        return _rows_to_markdown_sections("JSON 数据表", rows)
    if isinstance(data, dict) and data:
        sections: list[tuple[int | None, str, str]] = []
        for key, value in data.items():
            formatted = (
                json.dumps(value, ensure_ascii=False, indent=2)
                if isinstance(value, (dict, list))
                else str(value)
            ).strip()
            if formatted:
                body = f"{key}: {formatted}" if not isinstance(value, (dict, list)) else f"{key}\n{formatted}"
                sections.extend(_split_long_text(str(key), body))
        return sections
    if data in (None, "", [], {}):
        return []
    return _split_long_text("JSON 内容", json.dumps(data, ensure_ascii=False, indent=2))


def _lightweight_parser_enabled() -> bool:
    return os.getenv("SALESPILOT_LIGHTWEIGHT_DOC_PARSER", "false").strip().lower() in {"1", "true", "yes"}


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _extract_node_text(node) -> str:
    paragraphs: list[str] = []
    for elem in node.iter():
        if _local_tag(elem.tag) == "p":
            parts = [
                sub.text
                for sub in elem.iter()
                if _local_tag(sub.tag) == "t" and sub.text
            ]
            line = "".join(parts).strip()
            if line:
                paragraphs.append(line)
    if paragraphs:
        return "\n".join(paragraphs)
    fallback = [
        sub.text.strip()
        for sub in node.iter()
        if _local_tag(sub.tag) == "t" and sub.text and sub.text.strip()
    ]
    return "\n".join(fallback)


def _extract_word_table_markdown(tbl_node) -> str:
    rows: list[list[str]] = []
    for child in tbl_node:
        if _local_tag(child.tag) != "tr":
            continue
        row: list[str] = []
        for cell in child:
            if _local_tag(cell.tag) != "tc":
                continue
            cell_text = _extract_node_text(cell)
            row.append(_clean_cell(cell_text))
        if any(row):
            rows.append(row)
    return _format_markdown_table(rows)


def _extract_xml_paragraphs(xml_bytes: bytes) -> str:
    root = SafeElementTree.fromstring(xml_bytes)
    body = next((elem for elem in root if _local_tag(elem.tag) == "body"), None)
    if body is not None:
        blocks: list[str] = []
        for child in body:
            tag = _local_tag(child.tag)
            if tag == "tbl":
                table_md = _extract_word_table_markdown(child)
                if table_md:
                    blocks.append(table_md)
            else:
                text = _extract_node_text(child)
                if text:
                    blocks.append(text)
        if blocks:
            return "\n\n".join(blocks)
    return _extract_node_text(root)


def _parse_pdf_lightweight(payload: bytes, max_pages: int) -> list[tuple[int | None, str, str]]:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ApiProblem(503, "document_parser_unavailable", "轻量 PDF 解析组件 pypdf 尚未安装。") from None
    try:
        reader = PdfReader(BytesIO(payload))
        total_pages = len(reader.pages)
        sections: list[tuple[int | None, str, str]] = []
        for page_no, page in enumerate(reader.pages[:max_pages], start=1):
            text = (page.extract_text() or "").strip()
            if text:
                sections.append((page_no, f"第 {page_no} 页", text))
    except Exception:
        raise ApiProblem(422, "document_parse_failed", "PDF 解析失败或文件已损坏。") from None
    if total_pages > 0 and not sections:
        raise ApiProblem(
            422,
            "invalid_document_text",
            "PDF 未提取到文字层（可能为纯扫描图片），请上传图片手册或配置外部 OCR 解析服务。",
        )
    return sections


def _parse_pptx_lightweight(payload: bytes, max_pages: int) -> list[tuple[int | None, str, str]]:
    slide_re = re.compile(r"^ppt/slides/slide(\d+)\.xml$")
    try:
        with ZipFile(BytesIO(payload)) as archive:
            slides: list[tuple[int, str]] = []
            for name in archive.namelist():
                match = slide_re.match(name)
                if match:
                    slides.append((int(match.group(1)), name))
            slides.sort(key=lambda item: item[0])
            sections: list[tuple[int | None, str, str]] = []
            for slide_no, name in slides[:max_pages]:
                text = _extract_xml_paragraphs(archive.read(name))
                if text:
                    sections.append((slide_no, f"第 {slide_no} 页", text))
            return sections
    except ApiProblem:
        raise
    except Exception:
        raise ApiProblem(422, "document_parse_failed", "PPTX 解析失败或文件结构损坏。") from None


def _parse_docx_lightweight(payload: bytes) -> list[tuple[int | None, str, str]]:
    try:
        with ZipFile(BytesIO(payload)) as archive:
            text = _extract_xml_paragraphs(archive.read("word/document.xml"))
        return [(None, "正文", text)] if text else []
    except ApiProblem:
        raise
    except Exception:
        raise ApiProblem(422, "document_parse_failed", "DOCX 解析失败或文件结构损坏。") from None


def _parse_lightweight(suffix: str, payload: bytes, max_pages: int) -> list[tuple[int | None, str, str]]:
    if suffix == ".pdf":
        return _parse_pdf_lightweight(payload, max_pages)
    if suffix == ".pptx":
        return _parse_pptx_lightweight(payload, max_pages)
    return _parse_docx_lightweight(payload)


def _convert_document(
    suffix: str,
    payload: bytes,
    artifacts: Path | None,
    max_file_size: int,
    max_docx_expanded: int,
    max_pptx_expanded: int,
    max_pages: int,
) -> list[tuple[int | None, str, str]]:
    lightweight = _lightweight_parser_enabled()
    if suffix == ".pdf":
        if not payload.startswith(b"%PDF-"):
            raise ApiProblem(422, "invalid_document", "文件不是有效的 PDF。")
        if artifacts is None or not artifacts.is_dir():
            if lightweight:
                return _parse_pdf_lightweight(payload, max_pages)
            raise ApiProblem(503, "document_parser_unavailable", "请先配置本地 Docling 模型目录。")
    elif suffix == ".docx":
        validate_archive(payload, "word/document.xml", max_expanded_bytes=max_docx_expanded)
    else:
        validate_archive(payload, "ppt/presentation.xml", max_expanded_bytes=max_pptx_expanded)

    try:
        converter = _get_converter(suffix, artifacts)
        from docling.datamodel.base_models import DocumentStream
    except ApiProblem as exc:
        if lightweight and exc.status == 503:
            return _parse_lightweight(suffix, payload, max_pages)
        raise
    except ImportError:
        if lightweight:
            return _parse_lightweight(suffix, payload, max_pages)
        raise ApiProblem(503, "document_parser_unavailable", "Docling 解析组件尚未安装。") from None
    try:
        if suffix != ".pdf" or max_pages <= PDF_BATCH_PAGES:
            result = converter.convert(
                DocumentStream(name=f"upload{suffix}", stream=BytesIO(payload)),
                max_num_pages=max_pages,
                max_file_size=max_file_size,
            )
            if result.status.value != "success":
                raise ValueError("Document conversion was incomplete")
            return _export_document_pages(result.document)

        # Batch-convert large PDFs in fixed page windows to bound 2C8G peak memory.
        sections: list[tuple[int | None, str, str]] = []
        for start_page in range(1, max_pages + 1, PDF_BATCH_PAGES):
            end_page = min(start_page + PDF_BATCH_PAGES - 1, max_pages)
            result = converter.convert(
                DocumentStream(name=f"upload{suffix}", stream=BytesIO(payload)),
                max_num_pages=max_pages,
                max_file_size=max_file_size,
                page_range=(start_page, end_page),
            )
            if result.status.value != "success":
                if start_page == 1:
                    raise ValueError("Document conversion was incomplete")
                break
            batch_pages = sorted(result.document.pages)
            if not batch_pages:
                break
            sections.extend(_export_document_pages(result.document))
            if max(batch_pages) < end_page:
                break
        return sections
    except Exception:
        raise ApiProblem(422, "document_parse_failed", "资料解析失败或超出本地转换限制。") from None
