from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from app.api.errors import ApiProblem
from app.infrastructure import uploads

ROOT = Path(__file__).resolve().parents[2]
DEMO_PDF = ROOT / "fixtures" / "rag" / "demo-vision-manual.pdf"


def _build_minimal_pptx() -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr(
            "ppt/presentation.xml",
            '<?xml version="1.0" encoding="UTF-8"?><p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>',
        )
        archive.writestr(
            "ppt/slides/slide2.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                '<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>第二页接口：CAN FD 与 EtherCAT</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld>'
                '</p:sld>'
            ),
        )
        archive.writestr(
            "ppt/slides/slide1.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                '<p:cSld><p:spTree><p:sp><p:txBody>'
                '<a:p><a:r><a:t>第一章 工控整机认知</a:t></a:r></a:p>'
                '<a:p><a:r><a:t>装得下、接得上、用得稳</a:t></a:r></a:p>'
                '</p:txBody></p:sp></p:spTree></p:cSld>'
                '</p:sld>'
            ),
        )
    return buf.getvalue()


def _build_minimal_docx() -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr(
            "word/document.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>'
                '<w:p><w:r><w:t>工业视觉控制器规格说明</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>工作温度 -20 到 60 摄氏度</w:t></w:r></w:p>'
                '</w:body></w:document>'
            ),
        )
    return buf.getvalue()


def test_pdf_without_artifacts_remains_unavailable_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SALESPILOT_LIGHTWEIGHT_DOC_PARSER", raising=False)
    with pytest.raises(ApiProblem) as exc_info:
        uploads.parse_library_sections("demo-vision-manual.pdf", DEMO_PDF.read_bytes(), artifacts=None)
    assert exc_info.value.status == 503
    assert exc_info.value.code == "document_parser_unavailable"


def test_lightweight_pdf_parser_preserves_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SALESPILOT_LIGHTWEIGHT_DOC_PARSER", "true")
    sections = uploads.parse_library_sections("demo-vision-manual.pdf", DEMO_PDF.read_bytes(), artifacts=None)
    pages = [page for page, _, _ in sections]
    assert pages == [1, 2]
    assert "SP-VC-110" in sections[0][2]
    assert "SP-VC-120" in sections[1][2]


def test_lightweight_pptx_and_docx_fallback_without_docling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SALESPILOT_LIGHTWEIGHT_DOC_PARSER", "true")

    def fake_unavailable(*_args, **_kwargs):
        raise ApiProblem(503, "document_parser_unavailable", "Docling 解析组件尚未安装。")

    monkeypatch.setattr(uploads, "_get_converter", fake_unavailable)

    pptx_sections = uploads.parse_library_sections("onboarding.pptx", _build_minimal_pptx(), artifacts=None)
    assert [(p, title) for p, title, _ in pptx_sections] == [(1, "第 1 页"), (2, "第 2 页")]
    assert "第一章 工控整机认知" in pptx_sections[0][2]
    assert "装得下、接得上、用得稳" in pptx_sections[0][2]
    assert "CAN FD" in pptx_sections[1][2]

    docx_sections = uploads.parse_library_sections("spec.docx", _build_minimal_docx(), artifacts=None)
    assert len(docx_sections) == 1
    assert docx_sections[0][0] is None
    assert "工业视觉控制器规格说明" in docx_sections[0][2]
    assert "-20 到 60 摄氏度" in docx_sections[0][2]
