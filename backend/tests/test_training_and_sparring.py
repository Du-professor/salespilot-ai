import asyncio
import json

from app.infrastructure.telemetry import record_retrieval_event
from app.rag import HashingEmbeddings, RagSettings, SqliteRagEngine

from test_rag_workspace import LIBRARY, stub_application
from workspace_helpers import PASSWORD_B, PREFIX, browser, login

UPLOAD = f"{PREFIX}/library/documents/upload"
BASES = f"{PREFIX}/library/knowledge-bases"
TRAINING = f"{PREFIX}/training"


def _engine(tmp_path):
    settings = RagSettings(
        index_path=tmp_path / "training-rag.sqlite3",
        embedding_provider="hash",
        chat_provider="template",
        max_retries=0,
    )
    return SqliteRagEngine(settings, embedder=HashingEmbeddings(settings.embedding_dimensions), chat=None)


class FakeTrainingChat:
    """确定性模拟 AI 对话适配器，返回结构化讲义、出题、客户回复与陪练评估 JSON。"""

    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    def compose(self, *, system: str, user: str) -> str:
        self.calls.append({"system": system, "user": user})
        if "新销售核心卖点导学讲义" in system:
            return json.dumps(
                {
                    "summary": "SP-IPC-800 面向高寒高振动的工业产线控制场景，具备宽温与双网口优势。",
                    "key_selling_points": ["工作温度 -30℃ 至 70℃ 宽温稳定运行", "标配双千兆工业网口与 4 路隔离 RS485"],
                    "typical_scenarios": ["锂电分选视觉控制", "室外冷链产线网关"],
                    "red_lines": ["不可用于超过 70℃ 无散热密闭环境", "仅支持 24VDC 工业直流供电"],
                    "citations": [
                        {"evidence_index": 0, "excerpt": "-30℃ 至 70℃ 宽温"},
                        {"document_id": "forged-doc", "version": "v99", "excerpt": "伪造数据"},
                    ],
                },
                ensure_ascii=False,
            )
        if "新销售入职考核命题专家" in system:
            return json.dumps(
                {
                    "questions": [
                        {
                            "stem": "SP-IPC-800 的标准工作温度范围是多少？",
                            "question_type": "single_choice",
                            "options": ["0℃ 至 40℃", "-30℃ 至 70℃", "-10℃ 至 50℃", "20℃ 至 85℃"],
                            "correct_index": 1,
                            "explanation": "手册明确标明工作温度为 -30℃ 至 70℃。",
                            "evidence_index": 0,
                            "source_excerpt": "工作温度 -30℃ 至 70℃",
                        },
                        {
                            "stem": "客户现场仅提供 24VDC 直流供电时，SP-IPC-800 是否兼容？",
                            "question_type": "scenario",
                            "options": ["兼容，支持 24VDC 供电", "仅支持 220VAC 交流电", "必须外接 PoE 交换机", "暂不支持直流供电"],
                            "correct_index": 0,
                            "explanation": "手册供电规格支持 24VDC 直流供电。",
                            "evidence_index": 0,
                            "source_excerpt": "支持 24VDC 直流供电",
                        },
                        {
                            "stem": "SP-IPC-800 配备了几路隔离 RS485 接口？",
                            "question_type": "single_choice",
                            "options": ["1 路", "2 路", "4 路", "8 路"],
                            "correct_index": 2,
                            "explanation": "产品标配双千兆网口和 4 路隔离 RS485。",
                            "evidence_index": 0,
                            "source_excerpt": "4 路隔离 RS485",
                        },
                    ]
                },
                ensure_ascii=False,
            )
        if "AI 销售陪练考官" in system:
            return json.dumps(
                {
                    "total_score": 86,
                    "parameter_accuracy": 90,
                    "discovery_completeness": 82,
                    "objection_handling": 86,
                    "strengths": ["准确报出了 -30℃ 至 70℃ 宽温规格与 24VDC 供电"],
                    "weaknesses": ["可进一步追问现场振动等级与柜内安装空间"],
                    "gold_responses": [
                        {
                            "point": "回应高低温与供电质疑",
                            "recommended_reply": "SP-IPC-800 支持 -30℃ 至 70℃ 宽温和 24VDC 直流供电，可直连现场 PLC。",
                            "evidence_index": 0,
                        }
                    ],
                    "citations": [{"evidence_index": 0, "excerpt": "-30℃ 至 70℃"}],
                },
                ensure_ascii=False,
            )
        if "开场白" in system:
            return "你好，我们车间冬天温度很低，只有 24V 电源，你们的工控机能顶得住吗？"
        return "收到，那你们这台机器串口够不够接 3 台传感器？温度极限是多少？"


def test_training_quizzes_sparring_dashboard_and_permissions(tmp_path) -> None:
    manual_md = (
        "# SP-IPC-800 工控整机手册\n\n"
        "SP-IPC-800 面向高寒工业控制现场：工作温度 -30℃ 至 70℃，支持 24VDC 直流供电，"
        "标配双千兆工业网口与 4 路隔离 RS485。\n"
    ).encode("utf-8")

    async def check():
        database = tmp_path / "training.sqlite3"
        engine = _engine(tmp_path)
        app = stub_application(database, engine, models_dir=tmp_path / "models")
        fake_chat = FakeTrainingChat()

        async with app.router.lifespan_context(app):
            app.state.model_configs.chat_for_org = lambda org_id, config_id=None: fake_chat
            async with browser(app) as admin, browser(app) as sales:
                await login(admin, "sales-a")
                await login(sales, "sales-b", PASSWORD_B)

                # 1. 空知识库拦截
                empty_kb = (await admin.post(BASES, json={
                    "name": "空知识库", "description": "", "embedding_model_id": "workspace-default",
                })).json()["knowledge_base_id"]
                empty_course = (await admin.post(f"{TRAINING}/courses", json={
                    "title": "空库测试课",
                    "knowledge_base_id": empty_kb,
                    "required": False,
                    "status": "published",
                })).json()["course_id"]
                no_docs = await admin.post(f"{TRAINING}/courses/{empty_course}/study-guide")
                assert no_docs.status_code == 409 and no_docs.json()["code"] == "training_no_published_documents"
                assert (await admin.delete(f"{TRAINING}/courses/{empty_course}")).status_code == 204

                # 2. 上传并发布真实产品手册到默认库
                up = await admin.post(
                    UPLOAD,
                    params={"filename": "sp-ipc-800.md", "version": "v1"},
                    content=manual_md,
                    headers={"Content-Type": "application/octet-stream"},
                )
                assert up.status_code == 201
                doc_id = up.json()["document_id"]
                pub = await admin.post(f"{LIBRARY}/{doc_id}/v1/publish")
                assert pub.status_code == 200

                # 3. RBAC 权限校验：非管理员不可新建课程或看看板
                assert (await sales.post(f"{TRAINING}/courses", json={"title": "越权课程"})).status_code == 403
                assert (await sales.get(f"{TRAINING}/dashboard")).status_code == 403

                # 4. 管理员创建课程并生成 AI 核心卖点讲义（含伪造引用过滤校验）
                created = await admin.post(f"{TRAINING}/courses", json={
                    "title": "SP-IPC-800 新销售必修营",
                    "description": "掌握核心规格与红线",
                    "knowledge_base_id": "default",
                    "required": True,
                    "status": "published",
                })
                assert created.status_code == 201
                course_id = created.json()["course_id"]

                guide_resp = await admin.post(f"{TRAINING}/courses/{course_id}/study-guide")
                assert guide_resp.status_code == 200, guide_resp.text
                guide = guide_resp.json()["study_guide"]
                assert "-30℃ 至 70℃" in guide["key_selling_points"][0]
                # 伪造的 forged-doc 引用必须被过滤，仅保留真实引用
                assert len(guide["citations"]) == 1
                assert guide["citations"][0]["document_id"] == doc_id

                # 5. 销售查看课程并标记学完
                s_courses = await sales.get(f"{TRAINING}/courses")
                assert s_courses.status_code == 200 and len(s_courses.json()) == 1
                prog = await sales.post(f"{TRAINING}/courses/{course_id}/progress", json={"completed": True})
                assert prog.status_code == 200 and prog.json()["completed"] is True

                # 6. 管理员 AI 出题；非管理员拉取题目时禁止泄漏答案
                quiz_resp = await admin.post(f"{TRAINING}/courses/{course_id}/quizzes/generate", json={
                    "question_count": 3, "pass_score": 80,
                })
                assert quiz_resp.status_code == 201, quiz_resp.text
                quiz_id = quiz_resp.json()["quiz_id"]
                assert "correct_index" in quiz_resp.json()["questions"][0]

                s_quizzes = await sales.get(f"{TRAINING}/courses/{course_id}/quizzes")
                assert s_quizzes.status_code == 200
                s_q0 = s_quizzes.json()[0]["questions"][0]
                assert "correct_index" not in s_q0
                assert "explanation" not in s_q0

                # 7. 销售第一次错答 2 题，检验错题关联手册原文出处
                bad_att = await sales.post(f"{TRAINING}/quizzes/{quiz_id}/attempts", json={
                    "answers": {"q-1": 0, "q-2": 1, "q-3": 2},
                })
                assert bad_att.status_code == 201
                assert bad_att.json()["passed"] is False
                assert bad_att.json()["score"] == 33
                assert bad_att.json()["reviews"][0]["source_document_id"] == doc_id
                assert "sp-ipc-800.md" == bad_att.json()["reviews"][0]["source_filename"]

                # 重考全对通关
                good_att = await sales.post(f"{TRAINING}/quizzes/{quiz_id}/attempts", json={
                    "answers": {"q-1": 1, "q-2": 0, "q-3": 2},
                })
                assert good_att.status_code == 201
                assert good_att.json()["passed"] is True
                assert good_att.json()["score"] == 100

                # 8. AI 销售陪练与跨用户隔离
                spar_start = await sales.post(f"{TRAINING}/sparring/sessions", json={
                    "knowledge_base_id": "default",
                    "course_id": course_id,
                    "scenario_type": "tech_objection",
                    "max_turns": 4,
                })
                assert spar_start.status_code == 201, spar_start.text
                session_id = spar_start.json()["session_id"]

                # 管理员也不能偷看/操作别人的私有陪练会话
                assert (await admin.get(f"{TRAINING}/sparring/sessions/{session_id}")).status_code == 404

                # 未回满 1 轮禁止直接评分
                early_eval = await sales.post(f"{TRAINING}/sparring/sessions/{session_id}/evaluate")
                assert early_eval.status_code == 409

                turn1 = await sales.post(f"{TRAINING}/sparring/sessions/{session_id}/turns", json={
                    "content": "推荐 SP-IPC-800，支持 -30 到 70 度宽温，24VDC 直流供电，配 4 路隔离 RS485。",
                })
                assert turn1.status_code == 200
                assert turn1.json()["sales_turn_count"] == 1
                assert len(turn1.json()["turns"]) == 3

                evaluated = await sales.post(f"{TRAINING}/sparring/sessions/{session_id}/evaluate")
                assert evaluated.status_code == 200
                ev = evaluated.json()["evaluation"]
                assert ev["total_score"] == 86
                assert ev["citations"][0]["document_id"] == doc_id

                # 9. 记录选型检索日志（含热词和零命中缺口），验证管理员看板聚合
                record_retrieval_event(
                    app.state.database,
                    org_id="demo",
                    knowledge_base_id="default",
                    user_id="sales-b",
                    source="selection",
                    strategy="hybrid",
                    status="recommended",
                    hit_count=2,
                    top_score=0.9,
                    latency_ms=12.5,
                    query_text="支持 4 路 RS485 的宽温工控机",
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
                    latency_ms=10.2,
                    query_text="防爆 ATEX 认证设备参数",
                )
                dash = await admin.get(f"{TRAINING}/dashboard?days=30")
                assert dash.status_code == 200
                body = dash.json()
                assert body["overview"]["avg_sparring_score"] == 86.0
                sales_row = next(m for m in body["members"] if m["user_id"] == "sales-b")
                assert sales_row["completed_courses"] == 1
                assert sales_row["passed_quizzes"] == 1
                assert sales_row["avg_sparring_score"] == 86.0
                assert any("防爆 ATEX" in g["query_preview"] for g in body["retrieval_insights"]["zero_hit_gaps"])

                # 10. 无可用对话模型时明确报 503
                app.state.model_configs.chat_for_org = lambda org_id, config_id=None: None
                no_model = await admin.post(f"{TRAINING}/courses/{course_id}/study-guide")
                assert no_model.status_code == 503 and no_model.json()["code"] == "model_unavailable"

    asyncio.run(check())
