"""新销售培训营、随堂测验、AI 销售陪练与管理员洞察核心服务。"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.api.errors import ApiProblem
from app.api.knowledge_bases import DEFAULT_BASE_ID, DEFAULT_BASE_NAME, index_scope, require_base
from app.auth.kb_guard import authorized_published_documents
from app.auth.sessions import Principal
from app.contracts.rag_workspace import (
    DocumentVersionKey, LibraryDocument, RagChunkReader, RagContext, RagDiagnostics, RagUnavailable,
)
from app.contracts.training import (
    CourseCreateInput, CourseDetail, CourseDocumentRef, CourseProgressState, CourseStudyGuide, CourseSummary,
    CourseUpdateInput, DashboardOverview, HotQueryItem, MemberTrainingProgress, QuizAttemptInput, QuizAttemptResult,
    QuizDetail, QuizGenerateInput, QuizQuestionAdmin, QuizQuestionPublic, QuizQuestionReview, QuizSummary,
    RetrievalInsights, SparringEvaluation, SparringGoldResponse, SparringScenarioType, SparringSessionCreateInput,
    SparringSessionDetail, SparringSessionSummary, SparringTurnView, StudyGuideCitation, TrainingDashboard,
    ZeroHitGapItem,
)
from app.infrastructure.library import published_documents
from app.rag.chat import ChatServiceError, re_fence
from app.rag.dialogue import (
    CAPABILITY_CUES, _is_greeting, _out_of_domain, is_assistant_capability_question,
)

_MAX_EVIDENCE_CHUNKS = 24
_MAX_EVIDENCE_CHARS = 14_000


def _is_non_product_query(text: str) -> bool:
    """识别寒暄、泛化问答、测试占位串或非工业产品范畴词，避免污染检索热词与零命中统计。"""
    cleaned = text.strip()
    if not cleaned:
        return True
    if not re.sub(r"[\s\W_]+", "", cleaned):
        return True
    if _is_greeting(cleaned) or is_assistant_capability_question(cleaned) or _out_of_domain(cleaned):
        return True
    lowered = cleaned.casefold()
    if any(cue in lowered for cue in CAPABILITY_CUES):
        return True
    return False


@dataclass(frozen=True)
class _EvidenceSnippet:
    chunk_id: str
    document_id: str
    version: str
    filename: str
    locator: str
    text: str


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_json_or_empty(raw: str | None, default):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def _extract_json_object(raw: str) -> dict:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re_fence(cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start:end + 1]
    try:
        parsed = json.loads(cleaned)
    except ValueError:
        raise ApiProblem(503, "invalid_model_output", "AI 模型未返回可解析的结构化 JSON 结果，请重试。") from None
    if not isinstance(parsed, dict):
        raise ApiProblem(503, "invalid_model_output", "AI 模型返回结构异常，请重试。")
    return parsed


def _clean_str_list(raw, *, limit: int = 8) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    items: list[str] = []
    for item in raw:
        text = str(item).strip()
        if text and text not in items:
            items.append(text[:300])
        if len(items) >= limit:
            break
    return tuple(items)


def _kb_name_map(connection: sqlite3.Connection, org_id: str) -> dict[str, str]:
    rows = connection.execute(
        "SELECT knowledge_base_id, name FROM library_knowledge_bases WHERE org_id=?",
        (org_id,),
    ).fetchall()
    mapping = {row["knowledge_base_id"]: row["name"] for row in rows}
    mapping.setdefault(DEFAULT_BASE_ID, DEFAULT_BASE_NAME)
    return mapping


def _locator_from_chunk(page: int | None, section: str | None) -> str:
    parts: list[str] = []
    if page is not None:
        parts.append(f"第 {page} 页")
    if section:
        parts.append(section)
    return " · ".join(parts) if parts else "正文"


def _resolve_chat_adapter(app_state, org_id: str, text_model_config_id: str | None):
    model_configs = getattr(app_state, "model_configs", None)
    if model_configs is None:
        raise ApiProblem(503, "model_unavailable", "当前工作区尚未配置对话模型服务。")
    try:
        chat = model_configs.chat_for_org(org_id, config_id=text_model_config_id)
    except RagUnavailable as exc:
        raise ApiProblem(503, "model_unavailable", str(exc)) from None
    if chat is None:
        raise ApiProblem(
            503,
            "model_unavailable",
            "请先在「模型 API 配置」中配置并启用对话模型后再使用 AI 培训与陪练功能。",
        )
    return chat


def _call_chat(chat, *, system: str, user: str) -> str:
    try:
        return chat.compose(system=system, user=user)
    except ChatServiceError as exc:
        raise ApiProblem(503, exc.code, str(exc)) from None
    except RagUnavailable as exc:
        raise ApiProblem(503, "model_unavailable", str(exc)) from None


def _collect_kb_evidence(
    app_state,
    actor: Principal,
    knowledge_base_id: str,
    selected_refs: tuple[CourseDocumentRef, ...] = (),
    *,
    query_hint: str | None = None,
) -> tuple[dict, tuple[LibraryDocument, ...], list[_EvidenceSnippet]]:
    database = app_state.database
    with database.connect() as connection:
        require_base(connection, actor, knowledge_base_id)
        scope = index_scope(connection, actor.org_id, knowledge_base_id)
        docs = published_documents(connection, actor.org_id, base_id=knowledge_base_id)

    if selected_refs:
        wanted = {(item.document_id, item.version) for item in selected_refs}
        docs = tuple(doc for doc in docs if (doc.document_id, doc.version) in wanted)
    if not docs:
        raise ApiProblem(
            409,
            "training_no_published_documents",
            "所选知识库或课程下暂无已发布的资料，请先在「资料库」中上传并发布产品资料。",
        )
    if knowledge_base_id != DEFAULT_BASE_ID and not scope["active_index_version"]:
        raise ApiProblem(503, "knowledge_base_index_pending", "所选知识库的索引尚未完成构建。")

    engine = getattr(app_state, "rag_engine", None)
    if not isinstance(engine, RagChunkReader):
        raise ApiProblem(503, "library_index_unavailable", "当前索引服务不支持读取资料片段。")

    snippets: list[_EvidenceSnippet] = []
    seen_chunk_ids: set[str] = set()
    total_chars = 0

    if query_hint and isinstance(engine, RagDiagnostics):
        try:
            detailed = getattr(engine, "diagnose_detailed", None)
            if callable(detailed):
                diag, _ = detailed(
                    RagContext(
                        org_id=actor.org_id,
                        user_id=actor.user_id,
                        text=query_hint,
                        previous_turns=(),
                        documents=docs,
                        knowledge_base_id=scope["knowledge_base_id"],
                        index_version=scope["active_index_version"],
                        embedding_model_id=scope["embedding_model_id"],
                    ),
                    mode="raw_retrieval",
                    strategy="hybrid",
                    top_k=8,
                )
                files_by_key = {(d.document_id, d.version): d.filename for d in docs}
                for hit in diag.hits:
                    key = (hit.document_id, hit.version)
                    if key not in files_by_key or hit.chunk_id in seen_chunk_ids:
                        continue
                    text = hit.text.strip()
                    if not text:
                        continue
                    seen_chunk_ids.add(hit.chunk_id)
                    snippets.append(_EvidenceSnippet(
                        chunk_id=hit.chunk_id,
                        document_id=hit.document_id,
                        version=hit.version,
                        filename=files_by_key[key],
                        locator=_locator_from_chunk(hit.page, hit.section),
                        text=text,
                    ))
                    total_chars += len(text)
                    if len(snippets) >= _MAX_EVIDENCE_CHUNKS or total_chars >= _MAX_EVIDENCE_CHARS:
                        return scope, docs, snippets
        except Exception:
            pass

    per_doc_limit = max(2, min(8, _MAX_EVIDENCE_CHUNKS // max(1, len(docs)) + 1))
    for doc in docs:
        if len(snippets) >= _MAX_EVIDENCE_CHUNKS or total_chars >= _MAX_EVIDENCE_CHARS:
            break
        try:
            page = engine.read_chunks(
                actor.org_id,
                scope["knowledge_base_id"],
                scope["active_index_version"],
                DocumentVersionKey(document_id=doc.document_id, version=doc.version),
                offset=0,
                limit=per_doc_limit,
            )
        except Exception:
            continue
        for chunk in page.chunks:
            if chunk.chunk_id in seen_chunk_ids:
                continue
            text = chunk.text.strip()
            if not text:
                continue
            seen_chunk_ids.add(chunk.chunk_id)
            snippets.append(_EvidenceSnippet(
                chunk_id=chunk.chunk_id,
                document_id=doc.document_id,
                version=doc.version,
                filename=doc.filename,
                locator=_locator_from_chunk(chunk.page, chunk.section),
                text=text,
            ))
            total_chars += len(text)
            if len(snippets) >= _MAX_EVIDENCE_CHUNKS or total_chars >= _MAX_EVIDENCE_CHARS:
                break

    if not snippets:
        raise ApiProblem(
            409,
            "training_no_published_documents",
            "所选资料尚未生成可用的检索片段，请确认文档已建立索引后重试。",
        )
    return scope, docs, snippets


def _format_evidence_prompt(snippets: list[_EvidenceSnippet]) -> str:
    payload = [
        {
            "index": idx,
            "document_id": item.document_id,
            "version": item.version,
            "filename": item.filename,
            "locator": item.locator,
            "excerpt": item.text[:900],
        }
        for idx, item in enumerate(snippets)
    ]
    return json.dumps(payload, ensure_ascii=False)


def _ground_citation(raw_item, snippets: list[_EvidenceSnippet]) -> StudyGuideCitation | None:
    if not isinstance(raw_item, dict):
        return None
    by_doc = {(s.document_id, s.version): s for s in snippets}
    idx = raw_item.get("evidence_index")
    snippet: _EvidenceSnippet | None = None
    if isinstance(idx, int) and 0 <= idx < len(snippets):
        snippet = snippets[idx]
    else:
        doc_id = str(raw_item.get("document_id") or "").strip()
        version = str(raw_item.get("version") or "").strip()
        if (doc_id, version) in by_doc:
            snippet = by_doc[(doc_id, version)]
        else:
            fname = str(raw_item.get("filename") or "").strip()
            snippet = next((s for s in snippets if s.filename == fname), None)
    if snippet is None:
        return None
    excerpt_candidate = str(raw_item.get("excerpt") or "").strip()
    excerpt = excerpt_candidate if (excerpt_candidate and excerpt_candidate in snippet.text) else snippet.text[:280]
    locator = str(raw_item.get("locator") or "").strip()[:120] or snippet.locator
    return StudyGuideCitation(
        document_id=snippet.document_id,
        version=snippet.version,
        filename=snippet.filename,
        locator=locator,
        excerpt=excerpt[:400],
    )


def _fallback_citations(snippets: list[_EvidenceSnippet], limit: int = 4) -> tuple[StudyGuideCitation, ...]:
    seen_docs: set[tuple[str, str]] = set()
    citations: list[StudyGuideCitation] = []
    for item in snippets:
        key = (item.document_id, item.version)
        if key in seen_docs and len(snippets) > limit:
            continue
        seen_docs.add(key)
        citations.append(StudyGuideCitation(
            document_id=item.document_id,
            version=item.version,
            filename=item.filename,
            locator=item.locator,
            excerpt=item.text[:280],
        ))
        if len(citations) >= limit:
            break
    return tuple(citations)


def _scenario_template(scenario_type: SparringScenarioType, custom_persona: str) -> tuple[str, str]:
    if scenario_type == "vague_discovery":
        persona = "中小制造业客户采购负责人，对自身产线痛点和需要什么型号还比较模糊，常回复简短且只问大概价格，等待销售引导挖掘真实工况、接口、防护等级和预算。"
        opening = "你好，我们工厂最近准备新上一批工业控制/视觉检测设备，但内部需求还没完全定，你们一般推荐什么型号？大概多少钱？"
        return persona, opening
    if scenario_type == "tech_objection":
        persona = "客户电气工程主管，对产品硬性规格和可靠性极其敏感，会反复质疑接口数量、工作温度、带宽帧率、竞品差异与质保条款。"
        opening = "我看过几家厂商的规格表了，现场车间温度比较高、接口需求也杂，你们产品在接口扩展和稳定性上到底能不能扛住？别光说好听的，给个准话。"
        return persona, opening
    clean_persona = custom_persona.strip()
    if not clean_persona:
        raise ApiProblem(422, "invalid_custom_persona", "选择自定义客户画像时，请填写客户背景或核心异议。")
    return (
        clean_persona,
        f"你好，我是这边的项目对接人（{clean_persona[:80]}）。麻烦结合你们的产品手册介绍一下推荐方案，并说说为什么适合我们当前场景。",
    )


class TrainingService:
    """封装课程导学、随堂测验、AI 陪练与管理者统计看板。"""

    def __init__(self, app_state):
        self.app_state = app_state

    # ── 课程与学习进度 ────────────────────────────────────────────────────────

    def _course_row(self, connection: sqlite3.Connection, actor: Principal, course_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM training_courses WHERE org_id=? AND course_id=?",
            (actor.org_id, course_id),
        ).fetchone()
        if row is None:
            raise ApiProblem(404, "course_not_found", "找不到指定的培训课程。")
        require_base(connection, actor, row["knowledge_base_id"])
        if not actor.allows("workspace:manage") and row["status"] != "published":
            raise ApiProblem(404, "course_not_found", "找不到可学习的培训课程。")
        return row

    def _bound_documents_for_course(
        self,
        connection: sqlite3.Connection,
        actor: Principal,
        kb_id: str,
        raw_keys_json: str,
    ) -> tuple[tuple[CourseDocumentRef, ...], tuple[CourseDocumentRef, ...]]:
        selected_raw = _parse_json_or_empty(raw_keys_json, [])
        selected_refs = tuple(
            CourseDocumentRef(
                document_id=item["document_id"],
                version=item["version"],
                filename=item.get("filename"),
            )
            for item in selected_raw
            if isinstance(item, dict) and item.get("document_id") and item.get("version")
        )
        all_published = (
            published_documents(connection, actor.org_id, base_id=kb_id)
            if actor.allows("workspace:manage")
            else authorized_published_documents(connection, actor, base_id=kb_id)
        )
        if selected_refs:
            wanted = {(ref.document_id, ref.version) for ref in selected_refs}
            matched = tuple(
                CourseDocumentRef(document_id=doc.document_id, version=doc.version, filename=doc.filename)
                for doc in all_published
                if (doc.document_id, doc.version) in wanted
            )
            return selected_refs, matched
        matched = tuple(
            CourseDocumentRef(document_id=doc.document_id, version=doc.version, filename=doc.filename)
            for doc in all_published
        )
        return (), matched

    def list_courses(self, actor: Principal) -> list[CourseSummary]:
        with self.app_state.database.connect() as connection:
            kb_names = _kb_name_map(connection, actor.org_id)
            rows = connection.execute(
                "SELECT * FROM training_courses WHERE org_id=? ORDER BY required DESC, updated_at DESC",
                (actor.org_id,),
            ).fetchall()
            progress_rows = connection.execute(
                "SELECT course_id, completed, completed_at FROM training_course_progress WHERE org_id=? AND user_id=?",
                (actor.org_id, actor.user_id),
            ).fetchall()
            progress_map = {r["course_id"]: r for r in progress_rows}
            quiz_counts = {
                r["course_id"]: int(r["cnt"])
                for r in connection.execute(
                    """SELECT course_id, COUNT(*) AS cnt FROM training_quizzes
                    WHERE org_id=? AND (? = 1 OR published = 1)
                    GROUP BY course_id""",
                    (actor.org_id, 1 if actor.allows("workspace:manage") else 0),
                ).fetchall()
            }
            published_by_kb = {
                r["knowledge_base_id"]: int(r["cnt"])
                for r in connection.execute(
                    """SELECT knowledge_base_id, COUNT(*) AS cnt FROM library_document_versions
                    WHERE org_id=? AND status='published'
                    GROUP BY knowledge_base_id""",
                    (actor.org_id,),
                ).fetchall()
            }
            summaries: list[CourseSummary] = []
            is_admin = actor.allows("workspace:manage")
            authorized_keys_by_kb: dict[str, set[tuple[str, str]]] = {}
            for row in rows:
                if not is_admin and row["status"] != "published":
                    continue
                kb_id = row["knowledge_base_id"]
                try:
                    require_base(connection, actor, kb_id)
                except ApiProblem:
                    continue
                doc_keys = _parse_json_or_empty(row["document_keys_json"], [])
                if is_admin:
                    doc_count = len(doc_keys) if doc_keys else published_by_kb.get(kb_id, 0)
                else:
                    if kb_id not in authorized_keys_by_kb:
                        authorized_keys_by_kb[kb_id] = {
                            (doc.document_id, doc.version)
                            for doc in authorized_published_documents(connection, actor, base_id=kb_id)
                        }
                    allowed_keys = authorized_keys_by_kb[kb_id]
                    if doc_keys:
                        doc_count = sum(
                            1
                            for item in doc_keys
                            if isinstance(item, dict)
                            and (item.get("document_id"), item.get("version")) in allowed_keys
                        )
                    else:
                        doc_count = len(allowed_keys)
                prog = progress_map.get(row["course_id"])
                summaries.append(CourseSummary(
                    course_id=row["course_id"],
                    title=row["title"],
                    description=row["description"],
                    knowledge_base_id=row["knowledge_base_id"],
                    knowledge_base_name=kb_names.get(row["knowledge_base_id"], row["knowledge_base_id"]),
                    required=bool(row["required"]),
                    status=row["status"],
                    has_study_guide=bool(row["study_guide_json"]),
                    quiz_count=quiz_counts.get(row["course_id"], 0),
                    document_count=doc_count,
                    completed=bool(prog["completed"]) if prog else False,
                    completed_at=datetime.fromisoformat(prog["completed_at"]) if (prog and prog["completed_at"]) else None,
                    created_at=datetime.fromisoformat(row["created_at"]),
                    updated_at=datetime.fromisoformat(row["updated_at"]),
                ))
        return summaries

    def get_course(self, actor: Principal, course_id: str) -> CourseDetail:
        with self.app_state.database.connect() as connection:
            row = self._course_row(connection, actor, course_id)
            kb_names = _kb_name_map(connection, actor.org_id)
            selected_refs, bound_docs = self._bound_documents_for_course(
                connection, actor, row["knowledge_base_id"], row["document_keys_json"],
            )
            prog = connection.execute(
                """SELECT completed, last_viewed_at, completed_at FROM training_course_progress
                WHERE org_id=? AND course_id=? AND user_id=?""",
                (actor.org_id, course_id, actor.user_id),
            ).fetchone()
            quiz_cnt = connection.execute(
                """SELECT COUNT(*) FROM training_quizzes
                WHERE org_id=? AND course_id=? AND (? = 1 OR published = 1)""",
                (actor.org_id, course_id, 1 if actor.allows("workspace:manage") else 0),
            ).fetchone()[0]
        raw_guide = _parse_json_or_empty(row["study_guide_json"], None)
        study_guide = CourseStudyGuide.model_validate(raw_guide) if isinstance(raw_guide, dict) else None
        progress = CourseProgressState(
            completed=bool(prog["completed"]) if prog else False,
            last_viewed_at=datetime.fromisoformat(prog["last_viewed_at"]) if (prog and prog["last_viewed_at"]) else None,
            completed_at=datetime.fromisoformat(prog["completed_at"]) if (prog and prog["completed_at"]) else None,
        )
        return CourseDetail(
            course_id=row["course_id"],
            title=row["title"],
            description=row["description"],
            knowledge_base_id=row["knowledge_base_id"],
            knowledge_base_name=kb_names.get(row["knowledge_base_id"], row["knowledge_base_id"]),
            required=bool(row["required"]),
            status=row["status"],
            has_study_guide=study_guide is not None,
            quiz_count=int(quiz_cnt),
            document_count=len(bound_docs),
            completed=progress.completed,
            completed_at=progress.completed_at,
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            document_keys=selected_refs,
            bound_documents=bound_docs,
            study_guide=study_guide,
            progress=progress,
        )

    def create_course(self, actor: Principal, body: CourseCreateInput) -> CourseDetail:
        now = _now_iso()
        course_id = f"course-{uuid4().hex[:12]}"
        with self.app_state.database.connect() as connection:
            require_base(connection, actor, body.knowledge_base_id)
            doc_keys_payload = [
                {"document_id": ref.document_id, "version": ref.version}
                for ref in body.document_keys
            ]
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO training_courses
                (course_id, org_id, title, description, knowledge_base_id, document_keys_json,
                 study_guide_json, required, status, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)""",
                (
                    course_id,
                    actor.org_id,
                    body.title,
                    body.description,
                    body.knowledge_base_id,
                    json.dumps(doc_keys_payload, ensure_ascii=False),
                    1 if body.required else 0,
                    body.status,
                    actor.user_id,
                    now,
                    now,
                ),
            )
        return self.get_course(actor, course_id)

    def update_course(self, actor: Principal, course_id: str, body: CourseUpdateInput) -> CourseDetail:
        now = _now_iso()
        with self.app_state.database.connect() as connection:
            row = self._course_row(connection, actor, course_id)
            next_kb = body.knowledge_base_id if body.knowledge_base_id is not None else row["knowledge_base_id"]
            require_base(connection, actor, next_kb)
            next_title = body.title if body.title is not None else row["title"]
            next_desc = body.description if body.description is not None else row["description"]
            next_keys = (
                json.dumps([{"document_id": ref.document_id, "version": ref.version} for ref in body.document_keys], ensure_ascii=False)
                if body.document_keys is not None
                else row["document_keys_json"]
            )
            next_req = (1 if body.required else 0) if body.required is not None else row["required"]
            next_status = body.status if body.status is not None else row["status"]
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """UPDATE training_courses
                SET title=?, description=?, knowledge_base_id=?, document_keys_json=?,
                    required=?, status=?, updated_at=?
                WHERE org_id=? AND course_id=?""",
                (next_title, next_desc, next_kb, next_keys, next_req, next_status, now, actor.org_id, course_id),
            )
        return self.get_course(actor, course_id)

    def delete_course(self, actor: Principal, course_id: str) -> None:
        with self.app_state.database.connect() as connection:
            self._course_row(connection, actor, course_id)
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM training_courses WHERE org_id=? AND course_id=?",
                (actor.org_id, course_id),
            )

    def set_course_progress(self, actor: Principal, course_id: str, completed: bool) -> CourseProgressState:
        now = _now_iso()
        completed_at = now if completed else None
        with self.app_state.database.connect() as connection:
            self._course_row(connection, actor, course_id)
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO training_course_progress (org_id, course_id, user_id, completed, last_viewed_at, completed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(org_id, course_id, user_id) DO UPDATE SET
                    completed=excluded.completed,
                    last_viewed_at=excluded.last_viewed_at,
                    completed_at=excluded.completed_at""",
                (actor.org_id, course_id, actor.user_id, 1 if completed else 0, now, completed_at),
            )
        return CourseProgressState(
            completed=completed,
            last_viewed_at=datetime.fromisoformat(now),
            completed_at=datetime.fromisoformat(completed_at) if completed_at else None,
        )

    def generate_study_guide(self, actor: Principal, course_id: str) -> CourseDetail:
        with self.app_state.database.connect() as connection:
            row = self._course_row(connection, actor, course_id)
            selected_refs, _ = self._bound_documents_for_course(
                connection, actor, row["knowledge_base_id"], row["document_keys_json"],
            )
        scope, _, snippets = _collect_kb_evidence(
            self.app_state, actor, row["knowledge_base_id"], selected_refs, query_hint=row["title"],
        )
        chat = _resolve_chat_adapter(self.app_state, actor.org_id, scope.get("text_model_config_id"))
        system = (
            "你是 B2B 工业品与企业级产品的新销售培训导师。"
            "请严格依据下方提供的新员工产品手册片段，提炼结构化的《新销售核心卖点导学讲义》。"
            "严禁编造片段中不存在的产品型号、性能参数、价格或接口特性。"
            "只输出一个严格合法的 JSON 对象，结构如下：\n"
            '{"summary": "课程核心定位与一句话产品价值总结", '
            '"key_selling_points": ["卖点1（含真实参数）", ...], '
            '"typical_scenarios": ["适用客户场景1", ...], '
            '"red_lines": ["选型避坑与红线1（如工作温度、供电或接口限制）", ...], '
            '"citations": [{"evidence_index": 0, "excerpt": "手册原文关键句"}]}'
        )
        user = (
            f"课程名称：{row['title']}\n"
            f"课程说明：{row['description'] or '无'}\n"
            f"可用已发布产品资料片段：\n{_format_evidence_prompt(snippets)}"
        )
        parsed = _extract_json_object(_call_chat(chat, system=system, user=user))
        summary = str(parsed.get("summary") or "").strip()
        if not summary:
            raise ApiProblem(503, "invalid_model_output", "AI 未能生成有效的课程导学总结，请重试。")
        citations: list[StudyGuideCitation] = []
        raw_citations = parsed.get("citations")
        if isinstance(raw_citations, list):
            for item in raw_citations:
                grounded = _ground_citation(item, snippets)
                if grounded is not None:
                    citations.append(grounded)
                if len(citations) >= 6:
                    break
        if not citations:
            citations = list(_fallback_citations(snippets, limit=3))

        now = _now_iso()
        guide = CourseStudyGuide(
            summary=summary[:1200],
            key_selling_points=_clean_str_list(parsed.get("key_selling_points"), limit=8),
            typical_scenarios=_clean_str_list(parsed.get("typical_scenarios"), limit=6),
            red_lines=_clean_str_list(parsed.get("red_lines"), limit=6),
            citations=tuple(citations),
            generated_at=datetime.fromisoformat(now),
        )
        with self.app_state.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE training_courses SET study_guide_json=?, updated_at=? WHERE org_id=? AND course_id=?",
                (guide.model_dump_json(), now, actor.org_id, course_id),
            )
        return self.get_course(actor, course_id)

    # ── 随堂闯关测验 ──────────────────────────────────────────────────────────

    def _quiz_row(self, connection: sqlite3.Connection, actor: Principal, quiz_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM training_quizzes WHERE org_id=? AND quiz_id=?",
            (actor.org_id, quiz_id),
        ).fetchone()
        if row is None:
            raise ApiProblem(404, "quiz_not_found", "找不到指定的随堂测验。")
        self._course_row(connection, actor, row["course_id"])
        if not actor.allows("workspace:manage") and not row["published"]:
            raise ApiProblem(404, "quiz_not_found", "找不到已发布的随堂测验。")
        return row

    def list_course_quizzes(self, actor: Principal, course_id: str) -> list[QuizDetail]:
        is_admin = actor.allows("workspace:manage")
        with self.app_state.database.connect() as connection:
            self._course_row(connection, actor, course_id)
            rows = connection.execute(
                """SELECT * FROM training_quizzes
                WHERE org_id=? AND course_id=? AND (? = 1 OR published = 1)
                ORDER BY created_at DESC""",
                (actor.org_id, course_id, 1 if is_admin else 0),
            ).fetchall()
            attempt_rows = connection.execute(
                """SELECT quiz_id, score, passed FROM training_quiz_attempts
                WHERE org_id=? AND course_id=? AND user_id=?""",
                (actor.org_id, course_id, actor.user_id),
            ).fetchall()

        stats: dict[str, dict] = {}
        for att in attempt_rows:
            entry = stats.setdefault(att["quiz_id"], {"best": None, "passed": False, "count": 0})
            score = int(att["score"])
            entry["count"] += 1
            entry["best"] = score if entry["best"] is None else max(entry["best"], score)
            if att["passed"]:
                entry["passed"] = True

        result: list[QuizDetail] = []
        for row in rows:
            raw_qs = _parse_json_or_empty(row["questions_json"], [])
            questions: list[QuizQuestionPublic | QuizQuestionAdmin] = []
            for item in raw_qs:
                if is_admin:
                    questions.append(QuizQuestionAdmin.model_validate(item))
                else:
                    questions.append(QuizQuestionPublic(
                        question_id=item["question_id"],
                        stem=item["stem"],
                        options=tuple(item["options"]),
                        question_type=item.get("question_type", "single_choice"),
                    ))
            st = stats.get(row["quiz_id"], {"best": None, "passed": False, "count": 0})
            result.append(QuizDetail(
                quiz_id=row["quiz_id"],
                course_id=row["course_id"],
                title=row["title"],
                pass_score=int(row["pass_score"]),
                question_count=len(questions),
                published=bool(row["published"]),
                created_at=datetime.fromisoformat(row["created_at"]),
                best_score=st["best"],
                passed=st["passed"],
                attempt_count=st["count"],
                questions=tuple(questions),
            ))
        return result

    def generate_quiz(self, actor: Principal, course_id: str, body: QuizGenerateInput) -> QuizDetail:
        with self.app_state.database.connect() as connection:
            course = self._course_row(connection, actor, course_id)
            selected_refs, _ = self._bound_documents_for_course(
                connection, actor, course["knowledge_base_id"], course["document_keys_json"],
            )
        scope, _, snippets = _collect_kb_evidence(
            self.app_state, actor, course["knowledge_base_id"], selected_refs, query_hint=course["title"],
        )
        chat = _resolve_chat_adapter(self.app_state, actor.org_id, scope.get("text_model_config_id"))
        system = (
            "你是新销售入职考核命题专家。请严格依据提供的产品手册片段，"
            f"设计 {body.question_count} 道单选题（包含产品参数识别与客户场景判断）。"
            "每道题必须有 4 个选项（options 长度必须为 4）、唯一正确答案下标 correct_index (0-3)、"
            "简明解析 explanation，并准确标明对应的 evidence_index 与手册原文摘录 source_excerpt。"
            "严禁编造资料以外的规格参数或型号。"
            "只输出一个严格合法的 JSON 对象：\n"
            '{"questions": [{"stem": "题干", "question_type": "single_choice", '
            '"options": ["A选项", "B选项", "C选项", "D选项"], "correct_index": 0, '
            '"explanation": "解析说明", "evidence_index": 0, "source_excerpt": "对应原文关键句"}]}'
        )
        user = (
            f"课程：{course['title']}\n"
            f"出题数量：{body.question_count}\n"
            f"产品资料片段：\n{_format_evidence_prompt(snippets)}"
        )
        parsed = _extract_json_object(_call_chat(chat, system=system, user=user))
        raw_questions = parsed.get("questions")
        if not isinstance(raw_questions, list) or not raw_questions:
            raise ApiProblem(503, "invalid_model_output", "AI 未生成有效的测验题目，请重试。")

        validated_questions: list[dict] = []
        for idx, item in enumerate(raw_questions[:body.question_count]):
            if not isinstance(item, dict):
                continue
            stem = str(item.get("stem") or "").strip()
            options_raw = item.get("options")
            if not stem or not isinstance(options_raw, list) or len(options_raw) < 2:
                continue
            options = [str(opt).strip() for opt in options_raw[:4] if str(opt).strip()]
            if len(options) < 2:
                continue
            c_idx = item.get("correct_index")
            if not isinstance(c_idx, int) or not (0 <= c_idx < len(options)):
                c_idx = 0
            ev_idx = item.get("evidence_index")
            snippet = snippets[ev_idx] if isinstance(ev_idx, int) and 0 <= ev_idx < len(snippets) else snippets[idx % len(snippets)]
            q_type = item.get("question_type")
            if q_type not in {"single_choice", "scenario"}:
                q_type = "single_choice"
            src_excerpt = str(item.get("source_excerpt") or "").strip()
            if not src_excerpt or src_excerpt not in snippet.text:
                src_excerpt = snippet.text[:260]
            validated_questions.append(QuizQuestionAdmin(
                question_id=f"q-{idx + 1}",
                stem=stem[:500],
                options=tuple(options),
                question_type=q_type,
                correct_index=c_idx,
                explanation=(str(item.get("explanation") or "请核对产品手册对应章节原文。").strip())[:600],
                source_document_id=snippet.document_id,
                source_version=snippet.version,
                source_filename=snippet.filename,
                source_locator=snippet.locator,
                source_excerpt=src_excerpt[:400],
            ).model_dump(mode="json"))

        if not validated_questions:
            raise ApiProblem(503, "invalid_model_output", "AI 生成的题目格式无效，请重试。")

        quiz_id = f"quiz-{uuid4().hex[:12]}"
        title = body.title or f"{course['title']} · 随堂闯关测验"
        now = _now_iso()
        with self.app_state.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO training_quizzes
                (quiz_id, org_id, course_id, title, pass_score, questions_json, published, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (
                    quiz_id,
                    actor.org_id,
                    course_id,
                    title[:120],
                    body.pass_score,
                    json.dumps(validated_questions, ensure_ascii=False),
                    actor.user_id,
                    now,
                ),
            )
        quizzes = self.list_course_quizzes(actor, course_id)
        for quiz in quizzes:
            if quiz.quiz_id == quiz_id:
                return quiz
        raise ApiProblem(500, "quiz_creation_failed", "测验创建后读取失败。")

    def delete_quiz(self, actor: Principal, quiz_id: str) -> None:
        with self.app_state.database.connect() as connection:
            self._quiz_row(connection, actor, quiz_id)
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM training_quizzes WHERE org_id=? AND quiz_id=?", (actor.org_id, quiz_id))

    def submit_quiz_attempt(self, actor: Principal, quiz_id: str, body: QuizAttemptInput) -> QuizAttemptResult:
        with self.app_state.database.connect() as connection:
            quiz = self._quiz_row(connection, actor, quiz_id)
        questions = _parse_json_or_empty(quiz["questions_json"], [])
        if not questions:
            raise ApiProblem(409, "quiz_empty", "测验暂无有效题目。")

        reviews: list[QuizQuestionReview] = []
        correct_count = 0
        for q in questions:
            qid = q["question_id"]
            selected = body.answers.get(qid)
            correct_idx = int(q["correct_index"])
            is_correct = selected is not None and int(selected) == correct_idx
            if is_correct:
                correct_count += 1
            reviews.append(QuizQuestionReview(
                question_id=qid,
                stem=q["stem"],
                options=tuple(q["options"]),
                selected_index=selected,
                correct_index=correct_idx,
                is_correct=is_correct,
                explanation=q["explanation"],
                source_document_id=q["source_document_id"],
                source_version=q["source_version"],
                source_filename=q["source_filename"],
                source_locator=q["source_locator"],
                source_excerpt=q["source_excerpt"],
            ))

        total = len(questions)
        score = round((correct_count / total) * 100)
        pass_score = int(quiz["pass_score"])
        passed = score >= pass_score
        attempt_id = f"att-{uuid4().hex[:12]}"
        now = _now_iso()

        with self.app_state.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO training_quiz_attempts
                (attempt_id, org_id, quiz_id, course_id, user_id, answers_json, score, passed, details_json, submitted_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    attempt_id,
                    actor.org_id,
                    quiz_id,
                    quiz["course_id"],
                    actor.user_id,
                    json.dumps(body.answers, ensure_ascii=False),
                    score,
                    1 if passed else 0,
                    json.dumps([r.model_dump(mode="json") for r in reviews], ensure_ascii=False),
                    now,
                ),
            )
        return QuizAttemptResult(
            attempt_id=attempt_id,
            quiz_id=quiz_id,
            course_id=quiz["course_id"],
            user_id=actor.user_id,
            score=score,
            pass_score=pass_score,
            passed=passed,
            correct_count=correct_count,
            total_questions=total,
            reviews=tuple(reviews),
            submitted_at=datetime.fromisoformat(now),
        )

    def list_quiz_attempts(self, actor: Principal, quiz_id: str) -> list[QuizAttemptResult]:
        with self.app_state.database.connect() as connection:
            quiz = self._quiz_row(connection, actor, quiz_id)
            rows = connection.execute(
                """SELECT * FROM training_quiz_attempts
                WHERE org_id=? AND quiz_id=? AND user_id=?
                ORDER BY submitted_at DESC LIMIT 20""",
                (actor.org_id, quiz_id, actor.user_id),
            ).fetchall()
        results: list[QuizAttemptResult] = []
        pass_score = int(quiz["pass_score"])
        for row in rows:
            reviews = tuple(QuizQuestionReview.model_validate(item) for item in _parse_json_or_empty(row["details_json"], []))
            correct_cnt = sum(1 for r in reviews if r.is_correct)
            results.append(QuizAttemptResult(
                attempt_id=row["attempt_id"],
                quiz_id=row["quiz_id"],
                course_id=row["course_id"],
                user_id=row["user_id"],
                score=int(row["score"]),
                pass_score=pass_score,
                passed=bool(row["passed"]),
                correct_count=correct_cnt,
                total_questions=len(reviews),
                reviews=reviews,
                submitted_at=datetime.fromisoformat(row["submitted_at"]),
            ))
        return results

    # ── AI 销售陪练室 ──────────────────────────────────────────────────────────

    def _spar_row(self, connection: sqlite3.Connection, actor: Principal, session_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM training_spar_sessions WHERE org_id=? AND session_id=?",
            (actor.org_id, session_id),
        ).fetchone()
        if row is None or row["user_id"] != actor.user_id:
            raise ApiProblem(404, "sparring_session_not_found", "找不到指定的陪练会话。")
        require_base(connection, actor, row["knowledge_base_id"])
        return row

    def list_sparring_sessions(self, actor: Principal) -> list[SparringSessionSummary]:
        with self.app_state.database.connect() as connection:
            kb_names = _kb_name_map(connection, actor.org_id)
            rows = connection.execute(
                """SELECT * FROM training_spar_sessions
                WHERE org_id=? AND user_id=?
                ORDER BY updated_at DESC LIMIT 30""",
                (actor.org_id, actor.user_id),
            ).fetchall()
            turn_counts = {
                r["session_id"]: int(r["cnt"])
                for r in connection.execute(
                    """SELECT session_id, COUNT(*) AS cnt FROM training_spar_turns
                    WHERE org_id=? AND role='sales'
                    GROUP BY session_id""",
                    (actor.org_id,),
                ).fetchall()
            }
        summaries: list[SparringSessionSummary] = []
        for row in rows:
            ev = _parse_json_or_empty(row["evaluation_json"], None)
            summaries.append(SparringSessionSummary(
                session_id=row["session_id"],
                knowledge_base_id=row["knowledge_base_id"],
                knowledge_base_name=kb_names.get(row["knowledge_base_id"], row["knowledge_base_id"]),
                course_id=row["course_id"],
                scenario_type=row["scenario_type"],
                customer_persona=row["customer_persona"],
                status=row["status"],
                max_turns=int(row["max_turns"]),
                sales_turn_count=turn_counts.get(row["session_id"], 0),
                total_score=int(ev["total_score"]) if isinstance(ev, dict) and "total_score" in ev else None,
                created_at=datetime.fromisoformat(row["created_at"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            ))
        return summaries

    def get_sparring_session(self, actor: Principal, session_id: str) -> SparringSessionDetail:
        with self.app_state.database.connect() as connection:
            row = self._spar_row(connection, actor, session_id)
            kb_names = _kb_name_map(connection, actor.org_id)
            turn_rows = connection.execute(
                """SELECT sequence, role, content, created_at FROM training_spar_turns
                WHERE session_id=? ORDER BY sequence ASC""",
                (session_id,),
            ).fetchall()
        turns = tuple(
            SparringTurnView(
                sequence=int(t["sequence"]),
                role=t["role"],
                content=t["content"],
                created_at=datetime.fromisoformat(t["created_at"]),
            )
            for t in turn_rows
        )
        raw_ev = _parse_json_or_empty(row["evaluation_json"], None)
        evaluation = SparringEvaluation.model_validate(raw_ev) if isinstance(raw_ev, dict) else None
        sales_count = sum(1 for t in turns if t.role == "sales")
        return SparringSessionDetail(
            session_id=row["session_id"],
            knowledge_base_id=row["knowledge_base_id"],
            knowledge_base_name=kb_names.get(row["knowledge_base_id"], row["knowledge_base_id"]),
            course_id=row["course_id"],
            scenario_type=row["scenario_type"],
            customer_persona=row["customer_persona"],
            opening_message=row["opening_message"],
            status=row["status"],
            max_turns=int(row["max_turns"]),
            sales_turn_count=sales_count,
            total_score=evaluation.total_score if evaluation else None,
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            turns=turns,
            evaluation=evaluation,
        )

    def create_sparring_session(self, actor: Principal, body: SparringSessionCreateInput) -> SparringSessionDetail:
        selected_refs: tuple[CourseDocumentRef, ...] = ()
        if body.course_id is not None:
            with self.app_state.database.connect() as connection:
                course = self._course_row(connection, actor, body.course_id)
                if course["knowledge_base_id"] != body.knowledge_base_id:
                    raise ApiProblem(422, "course_kb_mismatch", "所选课程与当前知识库不匹配。")
                selected_refs, _ = self._bound_documents_for_course(
                    connection, actor, course["knowledge_base_id"], course["document_keys_json"],
                )
        persona, fallback_opening = _scenario_template(body.scenario_type, body.custom_persona)
        scope, _, snippets = _collect_kb_evidence(
            self.app_state, actor, body.knowledge_base_id, selected_refs, query_hint=persona,
        )
        chat = _resolve_chat_adapter(self.app_state, actor.org_id, scope.get("text_model_config_id"))
        system = (
            "你现在正在扮演一名 B2B 工业/企业级采购客户，与新入职销售进行实战对练。\n"
            f"你的客户画像：{persona}\n"
            "请结合下方产品背景生成一个自然、口语化、有真实客户顾虑的开场白（50-120字），不要暴露自己是 AI，也不要替销售回答问题。"
        )
        user = f"产品背景摘要（仅供你了解大类方向）：\n{_format_evidence_prompt(snippets[:6])}"
        try:
            opening = _call_chat(chat, system=system, user=user).strip() or fallback_opening
        except ApiProblem as exc:
            if exc.code == "invalid_model_output":
                opening = fallback_opening
            else:
                raise

        session_id = f"spar-{uuid4().hex[:12]}"
        now = _now_iso()
        with self.app_state.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO training_spar_sessions
                (session_id, org_id, user_id, knowledge_base_id, course_id, scenario_type,
                 customer_persona, opening_message, max_turns, status, evaluation_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', NULL, ?, ?)""",
                (
                    session_id,
                    actor.org_id,
                    actor.user_id,
                    body.knowledge_base_id,
                    body.course_id,
                    body.scenario_type,
                    persona,
                    opening[:1000],
                    body.max_turns,
                    now,
                    now,
                ),
            )
            connection.execute(
                """INSERT INTO training_spar_turns (session_id, org_id, role, content, created_at)
                VALUES (?, ?, 'customer', ?, ?)""",
                (session_id, actor.org_id, opening[:1000], now),
            )
        return self.get_sparring_session(actor, session_id)

    def send_sparring_turn(self, actor: Principal, session_id: str, content: str) -> SparringSessionDetail:
        with self.app_state.database.connect() as connection:
            row = self._spar_row(connection, actor, session_id)
            if row["status"] != "active":
                raise ApiProblem(409, "sparring_already_evaluated", "本次陪练已完成评分，请新建陪练会话。")
            turn_rows = connection.execute(
                "SELECT role, content FROM training_spar_turns WHERE session_id=? ORDER BY sequence ASC",
                (session_id,),
            ).fetchall()
            selected_refs: tuple[CourseDocumentRef, ...] = ()
            if row["course_id"]:
                course = connection.execute(
                    "SELECT * FROM training_courses WHERE org_id=? AND course_id=?",
                    (actor.org_id, row["course_id"]),
                ).fetchone()
                if course is not None:
                    selected_refs, _ = self._bound_documents_for_course(
                        connection, actor, row["knowledge_base_id"], course["document_keys_json"],
                    )

        sales_turns_so_far = sum(1 for t in turn_rows if t["role"] == "sales")
        max_turns = int(row["max_turns"])
        if sales_turns_so_far >= max_turns:
            raise ApiProblem(409, "sparring_max_turns_reached", f"已达到设定陪练轮数上限（{max_turns} 轮），请点击结束并生成 AI 评分报告。")

        scope, _, snippets = _collect_kb_evidence(
            self.app_state, actor, row["knowledge_base_id"], selected_refs, query_hint=content,
        )
        chat = _resolve_chat_adapter(self.app_state, actor.org_id, scope.get("text_model_config_id"))
        history_text = "\n".join(
            f"{'客户' if t['role'] == 'customer' else '销售'}：{t['content']}"
            for t in turn_rows
        )
        current_round = sales_turns_so_far + 1
        closing_hint = (
            "本轮已是最后一轮对话，请做简短的最终回应并提示销售可以整理正式方案或报价了。"
            if current_round >= max_turns
            else "请针对销售刚说的话，结合你的客户画像继续追问 1-2 个具体细节或技术/成本质疑（50-140字），保持真实难缠但不讲无礼脏话。"
        )
        system = (
            "你正在扮演 B2B 采购客户与销售实战对练。\n"
            f"客户画像：{row['customer_persona']}\n"
            f"当前进度：第 {current_round}/{max_turns} 轮。\n"
            f"{closing_hint}\n"
            "注意：不要跳出角色，也不要帮销售作答。以下是真实产品参考片段（你可以用来发现销售有没有说错规格，或顺着手册指标提问）：\n"
            f"{_format_evidence_prompt(snippets[:8])}"
        )
        user = f"历史对话：\n{history_text}\n\n销售本轮回复：{content}"
        customer_reply = _call_chat(chat, system=system, user=user).strip()

        t1 = _now_iso()
        t2 = datetime.now(UTC).isoformat()
        with self.app_state.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO training_spar_turns (session_id, org_id, role, content, created_at) VALUES (?, ?, 'sales', ?, ?)",
                (session_id, actor.org_id, content, t1),
            )
            connection.execute(
                "INSERT INTO training_spar_turns (session_id, org_id, role, content, created_at) VALUES (?, ?, 'customer', ?, ?)",
                (session_id, actor.org_id, customer_reply[:1500], t2),
            )
            connection.execute(
                "UPDATE training_spar_sessions SET updated_at=? WHERE org_id=? AND session_id=?",
                (t2, actor.org_id, session_id),
            )
        return self.get_sparring_session(actor, session_id)

    def evaluate_sparring_session(self, actor: Principal, session_id: str) -> SparringSessionDetail:
        with self.app_state.database.connect() as connection:
            row = self._spar_row(connection, actor, session_id)
            if row["status"] == "evaluated" and row["evaluation_json"]:
                return self.get_sparring_session(actor, session_id)
            turn_rows = connection.execute(
                "SELECT role, content FROM training_spar_turns WHERE session_id=? ORDER BY sequence ASC",
                (session_id,),
            ).fetchall()
            selected_refs: tuple[CourseDocumentRef, ...] = ()
            if row["course_id"]:
                course = connection.execute(
                    "SELECT * FROM training_courses WHERE org_id=? AND course_id=?",
                    (actor.org_id, row["course_id"]),
                ).fetchone()
                if course is not None:
                    selected_refs, _ = self._bound_documents_for_course(
                        connection, actor, row["knowledge_base_id"], course["document_keys_json"],
                    )

        sales_messages = [t["content"] for t in turn_rows if t["role"] == "sales"]
        if not sales_messages:
            raise ApiProblem(409, "sparring_needs_sales_turn", "请至少回复 1 轮客户提问后，再生成陪练评分报告。")

        hint = " ".join(sales_messages)[:800]
        scope, _, snippets = _collect_kb_evidence(
            self.app_state, actor, row["knowledge_base_id"], selected_refs, query_hint=hint,
        )
        chat = _resolve_chat_adapter(self.app_state, actor.org_id, scope.get("text_model_config_id"))
        transcript = "\n".join(
            f"{'客户' if t['role'] == 'customer' else '销售'}：{t['content']}"
            for t in turn_rows
        )
        system = (
            "你是资深工业品售前总监与 AI 销售陪练考官。"
            "请严格对照下方产品手册真实原文片段，评估销售在陪练对话中的表现。\n"
            "特别关注：销售报价或推荐的参数是否与手册一致（有没有张冠李戴或瞎编参数）、"
            "是否先挖掘了客户的真实工况/接口/预算需求、面对技术异议是否有理有据。\n"
            "所有示例示范话术中提到的参数和型号必须严格来自提供片段，不得编造。\n"
            "只输出一个严格合法的 JSON 对象：\n"
            '{"total_score": 82, "parameter_accuracy": 85, "discovery_completeness": 78, "objection_handling": 80, '
            '"strengths": ["亮点1", ...], "weaknesses": ["待改进点/短板1", ...], '
            '"gold_responses": [{"point": "建议场景/要点", "recommended_reply": "金牌示范话术", "evidence_index": 0}], '
            '"citations": [{"evidence_index": 0, "excerpt": "对应手册原文"}]}'
        )
        user = (
            f"演练场景：{row['scenario_type']}\n"
            f"客户画像：{row['customer_persona']}\n"
            f"完整对话记录：\n{transcript}\n\n"
            f"核验用产品手册原文片段：\n{_format_evidence_prompt(snippets)}"
        )
        parsed = _extract_json_object(_call_chat(chat, system=system, user=user))

        def _clamp_score(val, fallback: int = 75) -> int:
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return max(0, min(100, round(val)))
            return fallback

        param_score = _clamp_score(parsed.get("parameter_accuracy"))
        disc_score = _clamp_score(parsed.get("discovery_completeness"))
        obj_score = _clamp_score(parsed.get("objection_handling"))
        default_total = round((param_score + disc_score + obj_score) / 3)
        total_score = _clamp_score(parsed.get("total_score"), default_total)

        gold_list: list[SparringGoldResponse] = []
        raw_golds = parsed.get("gold_responses")
        if isinstance(raw_golds, list):
            for item in raw_golds[:4]:
                if not isinstance(item, dict):
                    continue
                point = str(item.get("point") or "").strip()
                reply = str(item.get("recommended_reply") or "").strip()
                if not point or not reply:
                    continue
                ev_idx = item.get("evidence_index")
                snippet = snippets[ev_idx] if isinstance(ev_idx, int) and 0 <= ev_idx < len(snippets) else snippets[0]
                gold_list.append(SparringGoldResponse(
                    point=point[:160],
                    recommended_reply=reply[:600],
                    source_filename=snippet.filename,
                    source_locator=snippet.locator,
                ))

        citations: list[StudyGuideCitation] = []
        raw_cites = parsed.get("citations")
        if isinstance(raw_cites, list):
            for item in raw_cites:
                grounded = _ground_citation(item, snippets)
                if grounded is not None:
                    citations.append(grounded)
                if len(citations) >= 5:
                    break
        if not citations:
            citations = list(_fallback_citations(snippets, limit=3))

        now = _now_iso()
        evaluation = SparringEvaluation(
            total_score=total_score,
            parameter_accuracy=param_score,
            discovery_completeness=disc_score,
            objection_handling=obj_score,
            strengths=_clean_str_list(parsed.get("strengths"), limit=5),
            weaknesses=_clean_str_list(parsed.get("weaknesses"), limit=5),
            gold_responses=tuple(gold_list),
            citations=tuple(citations),
            evaluated_at=datetime.fromisoformat(now),
        )
        with self.app_state.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """UPDATE training_spar_sessions
                SET status='evaluated', evaluation_json=?, updated_at=?
                WHERE org_id=? AND session_id=?""",
                (evaluation.model_dump_json(), now, actor.org_id, session_id),
            )
        return self.get_sparring_session(actor, session_id)

    def delete_sparring_session(self, actor: Principal, session_id: str) -> None:
        with self.app_state.database.connect() as connection:
            self._spar_row(connection, actor, session_id)
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM training_spar_sessions WHERE org_id=? AND session_id=? AND user_id=?",
                (actor.org_id, session_id, actor.user_id),
            )

    # ── 管理员看板：培训通关与选型洞察 ────────────────────────────────────────

    def build_dashboard(self, actor: Principal, *, days: int = 30) -> TrainingDashboard:
        window = max(1, min(90, int(days)))
        cutoff = (datetime.now(UTC) - timedelta(days=window)).isoformat()
        with self.app_state.database.connect() as connection:
            account_rows = connection.execute(
                "SELECT user_id, username, role FROM accounts WHERE org_id=? ORDER BY role, username",
                (actor.org_id,),
            ).fetchall()
            course_rows = connection.execute(
                "SELECT course_id, required, status FROM training_courses WHERE org_id=?",
                (actor.org_id,),
            ).fetchall()
            progress_rows = connection.execute(
                "SELECT course_id, user_id, completed FROM training_course_progress WHERE org_id=?",
                (actor.org_id,),
            ).fetchall()
            attempt_rows = connection.execute(
                "SELECT quiz_id, user_id, score, passed FROM training_quiz_attempts WHERE org_id=?",
                (actor.org_id,),
            ).fetchall()
            spar_rows = connection.execute(
                "SELECT user_id, status, evaluation_json FROM training_spar_sessions WHERE org_id=?",
                (actor.org_id,),
            ).fetchall()
            retrieval_rows = connection.execute(
                """SELECT knowledge_base_id, status, hit_count, query_preview, created_at
                FROM library_retrieval_logs
                WHERE org_id=? AND created_at>=?
                ORDER BY created_at DESC LIMIT 3000""",
                (actor.org_id, cutoff),
            ).fetchall()

        published_courses = [c for c in course_rows if c["status"] == "published"]
        required_ids = {c["course_id"] for c in published_courses if c["required"]}
        completed_by_user: dict[str, set[str]] = {}
        for p in progress_rows:
            if p["completed"] and p["course_id"] in required_ids:
                completed_by_user.setdefault(p["user_id"], set()).add(p["course_id"])

        quiz_best_by_user: dict[str, dict[str, tuple[int, bool]]] = {}
        quiz_attempt_cnt_by_user: dict[str, int] = {}
        for a in attempt_rows:
            uid = a["user_id"]
            quiz_attempt_cnt_by_user[uid] = quiz_attempt_cnt_by_user.get(uid, 0) + 1
            user_map = quiz_best_by_user.setdefault(uid, {})
            qid = a["quiz_id"]
            score = int(a["score"])
            passed = bool(a["passed"])
            prev = user_map.get(qid)
            if prev is None:
                user_map[qid] = (score, passed)
            else:
                user_map[qid] = (max(prev[0], score), prev[1] or passed)

        spar_total_by_user: dict[str, int] = {}
        spar_scores_by_user: dict[str, list[int]] = {}
        spar_weak_by_user: dict[str, list[str]] = {}
        total_spar_evaluated = 0
        all_spar_scores: list[int] = []
        for s in spar_rows:
            uid = s["user_id"]
            spar_total_by_user[uid] = spar_total_by_user.get(uid, 0) + 1
            if s["status"] == "evaluated" and s["evaluation_json"]:
                ev = _parse_json_or_empty(s["evaluation_json"], {})
                if isinstance(ev, dict) and isinstance(ev.get("total_score"), int):
                    total_spar_evaluated += 1
                    score_val = int(ev["total_score"])
                    all_spar_scores.append(score_val)
                    spar_scores_by_user.setdefault(uid, []).append(score_val)
                    for weak in ev.get("weaknesses") or ():
                        text = str(weak).strip()
                        if text:
                            wlist = spar_weak_by_user.setdefault(uid, [])
                            if text not in wlist and len(wlist) < 3:
                                wlist.append(text)

        members: list[MemberTrainingProgress] = []
        total_req = len(required_ids)
        completion_rates: list[float] = []
        pass_rates: list[float] = []
        sales_account_count = 0
        for acc in account_rows:
            uid = acc["user_id"]
            if acc["role"] == "sales":
                sales_account_count += 1
            comp_cnt = len(completed_by_user.get(uid, set()))
            comp_rate = round(comp_cnt / total_req, 4) if total_req else 1.0
            if acc["role"] == "sales":
                completion_rates.append(comp_rate)
            qmap = quiz_best_by_user.get(uid, {})
            passed_q = sum(1 for _, p_flag in qmap.values() if p_flag)
            best_avg = round(sum(sc for sc, _ in qmap.values()) / len(qmap), 1) if qmap else None
            if qmap:
                pass_rates.append(passed_q / len(qmap))
            s_scores = spar_scores_by_user.get(uid, [])
            members.append(MemberTrainingProgress(
                user_id=uid,
                username=acc["username"],
                role=acc["role"],
                completed_courses=comp_cnt,
                total_required_courses=total_req,
                completion_rate=comp_rate,
                quiz_attempts=quiz_attempt_cnt_by_user.get(uid, 0),
                passed_quizzes=passed_q,
                best_avg_quiz_score=best_avg,
                sparring_sessions=spar_total_by_user.get(uid, 0),
                avg_sparring_score=round(sum(s_scores) / len(s_scores), 1) if s_scores else None,
                weak_topics=tuple(spar_weak_by_user.get(uid, [])),
            ))

        # 汇总检索热词与零命中缺口（过滤寒暄/非产品问候）
        hot_agg: dict[str, dict] = {}
        gap_agg: dict[str, dict] = {}
        zero_hit_count = 0
        valid_query_count = 0
        for r in retrieval_rows:
            q_text = (r["query_preview"] or "").strip()
            if not q_text or _is_non_product_query(q_text):
                continue
            valid_query_count += 1
            hits = int(r["hit_count"])
            is_zero = hits == 0 or r["status"] == "insufficient_evidence"
            if is_zero:
                zero_hit_count += 1
                g = gap_agg.setdefault(q_text, {
                    "count": 0,
                    "knowledge_base_id": r["knowledge_base_id"],
                    "last_status": r["status"],
                    "last_seen_at": r["created_at"],
                })
                g["count"] += 1
                if r["created_at"] > g["last_seen_at"]:
                    g["last_seen_at"] = r["created_at"]
                    g["last_status"] = r["status"]
                    g["knowledge_base_id"] = r["knowledge_base_id"]

            h = hot_agg.setdefault(q_text, {
                "count": 0,
                "sum_hits": 0,
                "knowledge_base_id": r["knowledge_base_id"],
                "last_seen_at": r["created_at"],
            })
            h["count"] += 1
            h["sum_hits"] += hits
            if r["created_at"] > h["last_seen_at"]:
                h["last_seen_at"] = r["created_at"]
                h["knowledge_base_id"] = r["knowledge_base_id"]

        hot_queries = tuple(
            HotQueryItem(
                query_preview=q,
                count=meta["count"],
                avg_hit_count=round(meta["sum_hits"] / meta["count"], 1),
                knowledge_base_id=meta["knowledge_base_id"],
                last_seen_at=datetime.fromisoformat(meta["last_seen_at"]),
            )
            for q, meta in sorted(hot_agg.items(), key=lambda kv: (-kv[1]["count"], kv[1]["last_seen_at"]))[:10]
        )
        zero_hit_gaps = tuple(
            ZeroHitGapItem(
                query_preview=q,
                count=meta["count"],
                knowledge_base_id=meta["knowledge_base_id"],
                last_status=meta["last_status"],
                last_seen_at=datetime.fromisoformat(meta["last_seen_at"]),
            )
            for q, meta in sorted(gap_agg.items(), key=lambda kv: (-kv[1]["count"], kv[1]["last_seen_at"]))[:15]
        )
        total_q = valid_query_count
        overview = DashboardOverview(
            total_sales_members=sales_account_count,
            total_courses=len(course_rows),
            required_courses=total_req,
            avg_course_completion_rate=round(sum(completion_rates) / len(completion_rates), 4) if completion_rates else 0.0,
            quiz_pass_rate=round(sum(pass_rates) / len(pass_rates), 4) if pass_rates else 0.0,
            total_sparring_sessions=len(spar_rows),
            evaluated_sparring_sessions=total_spar_evaluated,
            avg_sparring_score=round(sum(all_spar_scores) / len(all_spar_scores), 1) if all_spar_scores else None,
        )
        insights = RetrievalInsights(
            window_days=window,
            total_queries=total_q,
            zero_hit_count=zero_hit_count,
            zero_hit_rate=round(zero_hit_count / total_q, 4) if total_q else 0.0,
            hot_queries=hot_queries,
            zero_hit_gaps=zero_hit_gaps,
        )
        return TrainingDashboard(overview=overview, members=tuple(members), retrieval_insights=insights)
