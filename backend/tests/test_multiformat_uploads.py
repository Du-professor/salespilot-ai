import asyncio
import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from app.api.errors import ApiProblem
from app.infrastructure import uploads
from app.rag import HashingEmbeddings, RagSettings, SqliteRagEngine

from test_rag_workspace import LIBRARY, stub_application
from workspace_helpers import PREFIX, browser, login

UPLOAD = f"{PREFIX}/library/documents/upload"
RETRIEVAL_TEST = f"{PREFIX}/library/retrieval-test"


def _engine(tmp_path):
    settings = RagSettings(
        index_path=tmp_path / "multiformat-rag.sqlite3",
        embedding_provider="hash",
        chat_provider="template",
        max_retries=0,
    )
    return SqliteRagEngine(settings, embedder=HashingEmbeddings(settings.embedding_dimensions), chat=None)


def _build_xlsx_bytes() -> bytes:
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "工业相机选型表"
    ws1.append(["型号", "接口", "分辨率", "单价(元)"])
    ws1.append(["SP-CAM-200", "GigE", "20 MP", 3200])
    ws1.append(["SP-CAM-500", "CoaXPress", "65 MP", 12800])

    ws2 = wb.create_sheet("镜头选配")
    ws2.append(["镜头型号", "靶面", "焦距"])
    ws2.append(["SP-LENS-16", "1.1英寸", "16mm"])

    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _build_docx_with_table_bytes() -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr(
            "word/document.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>'
                '<w:p><w:r><w:t>工业网关配置手册</w:t></w:r></w:p>'
                '<w:tbl>'
                '<w:tr><w:tc><w:p><w:r><w:t>型号</w:t></w:r></w:p></w:tc>'
                '<w:tc><w:p><w:r><w:t>协议</w:t></w:r></w:p></w:tc></w:tr>'
                '<w:tr><w:tc><w:p><w:r><w:t>SP-GW-900</w:t></w:r></w:p></w:tc>'
                '<w:tc><w:p><w:r><w:t>OPC UA / Modbus TCP</w:t></w:r></w:p></w:tc></w:tr>'
                '</w:tbl>'
                '</w:body></w:document>'
            ),
        )
    return buf.getvalue()


def test_parse_multiformat_units_and_docx_table(monkeypatch: pytest.MonkeyPatch) -> None:
    xlsx_sections = uploads.parse_library_sections("catalog.xlsx", _build_xlsx_bytes(), artifacts=None)
    assert len(xlsx_sections) == 2
    assert "工作表：工业相机选型表" in xlsx_sections[0][1]
    assert "| SP-CAM-200 | GigE | 20 MP | 3200 |" in xlsx_sections[0][2]
    assert "SP-LENS-16" in xlsx_sections[1][2]

    # 大表按行自动切分并重复表头
    big_csv_lines = ["型号,说明"] + [f"SP-{i},参数{i}" for i in range(1, 51)]
    csv_sections = uploads.parse_library_sections(
        "big-gbk.csv", "\n".join(big_csv_lines).encode("gb18030"), artifacts=None,
    )
    assert len(csv_sections) == 2
    assert "| 型号 | 说明 |" in csv_sections[0][2]
    assert "| 型号 | 说明 |" in csv_sections[1][2]
    assert "SP-45" in csv_sections[1][2]

    tsv_sections = uploads.parse_library_sections(
        "matrix.tsv", "产品\t优势\nSP-TSV-1\t抗干扰强".encode("utf-8-sig"), artifacts=None,
    )
    assert "| SP-TSV-1 | 抗干扰强 |" in tsv_sections[0][2]

    md_sections = uploads.parse_library_sections(
        "guide.markdown", "# 安装规范\n支持导轨安装。".encode("gb18030"), artifacts=None,
    )
    assert md_sections == [(None, "安装规范", "支持导轨安装。")]

    html_bytes = (
        "<html><head><script>alert(1)</script><style>.x{}</style></head><body>"
        "<h1>选型概述</h1><p>适合新能源产线。</p>"
        "<table><tr><th>型号</th><th>功率</th></tr><tr><td>SP-HTML-88</td><td>120W</td></tr></table>"
        "</body></html>"
    ).encode("utf-8")
    html_sections = uploads.parse_library_sections("spec.htm", html_bytes, artifacts=None)
    joined_html = "\n".join(item[2] for item in html_sections)
    assert "alert(1)" not in joined_html
    assert "适合新能源产线。" in joined_html
    assert "| SP-HTML-88 | 120W |" in joined_html

    json_payload = json.dumps(
        [{"model": "SP-JSON-1", "spec": "IP67 防护"}, {"model": "SP-JSON-2", "spec": "宽温"}],
        ensure_ascii=False,
    ).encode("utf-8")
    json_sections = uploads.parse_library_sections("items.json", json_payload, artifacts=None)
    assert "| SP-JSON-1 | IP67 防护 |" in json_sections[0][2]

    monkeypatch.setenv("SALESPILOT_LIGHTWEIGHT_DOC_PARSER", "true")
    monkeypatch.setattr(
        uploads,
        "_get_converter",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ApiProblem(503, "document_parser_unavailable", "no docling")),
    )
    docx_sections = uploads.parse_library_sections("gateway.docx", _build_docx_with_table_bytes(), artifacts=None)
    assert "工业网关配置手册" in docx_sections[0][2]
    assert "| SP-GW-900 | OPC UA / Modbus TCP |" in docx_sections[0][2]


def test_parse_xls_validates_ole2_and_parses_with_xlrd(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ApiProblem) as bad_xls:
        uploads.parse_library_sections("bad.xls", b"not-an-ole2-xls", artifacts=None)
    assert bad_xls.value.status == 422
    assert bad_xls.value.code == "invalid_document"

    class FakeCell:
        def __init__(self, ctype: int, value):
            self.ctype = ctype
            self.value = value

    class FakeSheet:
        name = "价格清单"
        nrows = 2
        ncols = 2

        def cell(self, row_idx: int, col_idx: int):
            data = [["型号", "供货价"], ["SP-XLS-10", 4500.0]]
            val = data[row_idx][col_idx]
            return FakeCell(2 if isinstance(val, float) else 1, val)

    class FakeBook:
        datemode = 0

        def sheets(self):
            return [FakeSheet()]

    import xlrd
    monkeypatch.setattr(xlrd, "open_workbook", lambda **_kwargs: FakeBook())
    sections = uploads.parse_library_sections("price.xls", uploads.OLE2_HEADER + b"mock-body", artifacts=None)
    assert len(sections) == 1
    assert "| SP-XLS-10 | 4500 |" in sections[0][2]


def test_multiformat_upload_publish_retrieve_download_and_validation(tmp_path) -> None:
    xlsx_bytes = _build_xlsx_bytes()
    csv_gbk_bytes = "型号,特性\r\nSP-CSV-77,支持零下30度冷启动".encode("gb18030")
    md_bytes = "# 新人话术指南\n\n遇客户质疑价格时先核对 SP-MD-90 总拥有成本。".encode("utf-8")
    html_bytes = "<h1>产品简介</h1><p>核心控制器 SP-HTML-12 支持双网口冗余。</p>".encode("utf-8")
    json_bytes = json.dumps({"SP-JSON-33": {"bandwidth": "10Gbps", "port": "SFP+"}}, ensure_ascii=False).encode("utf-8")

    async def check():
        database = tmp_path / "multiformat.sqlite3"
        engine = _engine(tmp_path)
        app = stub_application(database, engine, models_dir=tmp_path / "models")
        async with app.router.lifespan_context(app), browser(app) as client:
            await login(client)

            cases = [
                ("vision-matrix.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "SP-CAM-200"),
                ("cold-start.csv", csv_gbk_bytes, "text/csv", "SP-CSV-77"),
                ("sales-playbook.markdown", md_bytes, "text/markdown", "SP-MD-90"),
                ("controller.html", html_bytes, "text/html", "SP-HTML-12"),
                ("specs.json", json_bytes, "application/json", "SP-JSON-33"),
            ]
            for filename, content, expected_mime, query_token in cases:
                up = await client.post(
                    UPLOAD,
                    params={"filename": filename, "version": "v1"},
                    content=content,
                    headers={"Content-Type": "application/octet-stream"},
                )
                assert up.status_code == 201, f"{filename}: {up.text}"
                doc = up.json()

                pub = await client.post(f"{LIBRARY}/{doc['document_id']}/v1/publish")
                assert pub.status_code == 200, f"{filename} publish: {pub.text}"
                assert pub.json()["status"] == "published"

                chunks = await client.get(f"{LIBRARY}/{doc['document_id']}/v1/chunks")
                assert chunks.status_code == 200
                assert chunks.json()["total"] >= 1

                hit = await client.post(RETRIEVAL_TEST, json={"text": query_token, "mode": "raw_retrieval"})
                assert hit.status_code == 200
                assert any(query_token in item["text"] for item in hit.json()["hits"]), hit.json()

                dl = await client.get(f"{LIBRARY}/{doc['document_id']}/v1/file")
                assert dl.status_code == 200
                assert dl.headers["content-type"].startswith(expected_mime)
                assert dl.content == content

            # 非法文件拦截验证
            bad_xlsx = await client.post(
                UPLOAD,
                params={"filename": "fake.xlsx", "version": "v1"},
                content=b"not-a-zip",
                headers={"Content-Type": "application/octet-stream"},
            )
            assert bad_xlsx.status_code == 422 and bad_xlsx.json()["code"] == "invalid_archive"

            bad_xls = await client.post(
                UPLOAD,
                params={"filename": "fake.xls", "version": "v1"},
                content=b"not-ole2",
                headers={"Content-Type": "application/octet-stream"},
            )
            assert bad_xls.status_code == 422 and bad_xls.json()["code"] == "invalid_document"

            bad_json = await client.post(
                UPLOAD,
                params={"filename": "broken.json", "version": "v1"},
                content=b"{broken",
                headers={"Content-Type": "application/octet-stream"},
            )
            assert bad_json.status_code == 422 and bad_json.json()["code"] == "invalid_document"

            bad_nul = await client.post(
                UPLOAD,
                params={"filename": "nul.txt", "version": "v1"},
                content=b"abc\x00def",
                headers={"Content-Type": "application/octet-stream"},
            )
            assert bad_nul.status_code == 422 and bad_nul.json()["code"] == "invalid_text_encoding"

            blank_csv = await client.post(
                UPLOAD,
                params={"filename": "blank.csv", "version": "v1"},
                content=b"   \r\n  ",
                headers={"Content-Type": "application/octet-stream"},
            )
            assert blank_csv.status_code == 422 and blank_csv.json()["code"] == "invalid_document_text"

            bad_ext = await client.post(
                UPLOAD,
                params={"filename": "malware.exe", "version": "v1"},
                content=b"MZ",
                headers={"Content-Type": "application/octet-stream"},
            )
            assert bad_ext.status_code == 422 and bad_ext.json()["code"] == "unsupported_document"

    asyncio.run(check())
