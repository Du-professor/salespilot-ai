import json
import re
import shutil
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request
from pydantic import ValidationError

from app.api.errors import ApiProblem
from app.api.knowledge_bases import DEFAULT_BASE_ID, DEFAULT_BASE_NAME, accessible_base_ids, index_scope, require_base
from app.api.library import RetrievalQuery, _diagnostics_engine, _index_api_error
from app.api.session import check_origin, require_permission, require_principal
from app.auth.kb_guard import authorized_published_documents
from app.auth.sessions import Principal
from app.contracts import ApiError
from app.contracts.common import Identifier
from app.contracts.rag_workspace import (
    ChatAttachmentSummary, ConversationHistory, ConversationList, ConversationSummary, ConversationTurn,
    ConversationUpdate, HistoryEntry, InvokedSkillSummary, KnowledgeBaseScope, LocatedCitation, ManualAttachment, PreviousTurn,
    RagContext, RagDocumentError, RagIndexConflict, RagIndexManager, RagModelInvalid, RagModelUnavailable, RagRecommendation,
    RagUnavailable, RecommendationInput, RecommendationTurn, SkillExecutionContext, SkillToolObservation,
    SpeechTranscription,
)
from app.infrastructure.chat_attachments import (
    CHAT_AUDIO_MAX_BYTES, CHAT_DOCUMENT_MAX_BYTES, bind_attachments_to_turn, cleanup_conversation_attachments,
    delete_draft_attachment, load_attachments_by_turn, resolve_pending_turn_attachments, save_and_parse_chat_attachment,
    stream_chat_attachment, transcribe_audio_upload,
)
from app.infrastructure.library import download_response
from app.infrastructure.library_inspection import RetrievalTest, inspect_retrieval
from app.infrastructure.sqlite import record_audit
from app.infrastructure.telemetry import record_retrieval_event
from app.infrastructure.uploads import stream_multipart_upload

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
router = APIRouter(prefix="/recommendations", tags=["recommendations"])
Actor = Annotated[Principal, Depends(require_principal)]
HISTORY_PAGE_SIZE = 50
CONVERSATION_PAGE_SIZE = 50
CONVERSATION_SEARCH = """
WHERE instr(lower(summary.title), lower(:query)) > 0 OR EXISTS (
    SELECT 1 FROM rag_recommendation_turns AS message
    WHERE message.org_id=:org_id AND message.user_id=:user_id AND message.conversation_id=summary.conversation_id
    AND (
        instr(lower(message.user_text), lower(:query)) > 0 OR (
            instr(lower(json_extract(message.response_json, '$.answer')), lower(:query)) > 0
            AND NOT EXISTS (
                SELECT 1 FROM (
                    SELECT value FROM json_each(message.response_json, '$.citations')
                    UNION ALL
                    SELECT value FROM json_each(message.response_json, '$.manuals')
                ) AS source
                WHERE NOT EXISTS (
                    SELECT 1 FROM library_document_versions AS doc
                    WHERE doc.org_id=:org_id AND doc.status='published'
                    AND doc.document_id=json_extract(source.value, '$.document_id')
                    AND doc.version=json_extract(source.value, '$.version')
                )
            )
        )
    )
)
"""


def _key(reference) -> tuple[str, str]:
    return reference.document_id, reference.version


def _sources(reply) -> set[tuple[str, str]]:
    return {_key(item) for item in (*reply.citations, *reply.manuals)}


def _effective_user_text(body: RecommendationInput, resolved_skill=None) -> tuple[str, str]:
    if resolved_skill is not None:
        clean_q = resolved_skill.cleaned_query.strip()
        display_text = f"/{resolved_skill.slug} {clean_q}".strip()
        if clean_q:
            rag_text = clean_q
        elif body.locale == "en-US":
            rag_text = f"Analyze with skill /{resolved_skill.slug} ({resolved_skill.name_en}) using context and attachments."
        else:
            rag_text = f"请按技能 {resolved_skill.name_zh}（/{resolved_skill.slug}）结合上下文与资料进行分析。"
        return display_text, rag_text
    plain = body.text or "请结合上传的附件进行产品选型或技术分析。"
    return plain, plain


def _stored_kb_ids(row) -> tuple[str, ...]:
    raw = row["knowledge_base_ids_json"] if "knowledge_base_ids_json" in row.keys() else None
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, list) and loaded:
                return tuple(str(item) for item in loaded if item)
        except (TypeError, ValueError):
            pass
    return (row["knowledge_base_id"],)


def _prior_request(connection, owner, body, expected_text: str, *, target_kbs: tuple[str, ...], multi_mode: bool):
    row = connection.execute(
        """SELECT conversation_id, knowledge_base_id, knowledge_base_ids_json, user_text, response_json
        FROM rag_recommendation_turns
        WHERE org_id=? AND user_id=? AND client_request_id=?""", (*owner, body.client_request_id),
    ).fetchone()
    if row is not None:
        prior_kbs = _stored_kb_ids(row)
        same_kbs = (
            prior_kbs == target_kbs
            if multi_mode or row["knowledge_base_ids_json"] is not None
            else row["knowledge_base_id"] == target_kbs[0]
        )
        if row["conversation_id"] != body.conversation_id or row["user_text"] != expected_text or not same_kbs:
            raise ApiProblem(409, "recommendation_request_conflict", "这条请求已用于其他内容或知识库。")
    return row


def _sources_changed():
    return ApiProblem(409, "recommendation_sources_changed", "依据资料的可见状态已变更，请重新发送需求。")


def _conversation_not_found():
    return ApiProblem(404, "conversation_not_found", "找不到这段对话。")


def _is_deleted(connection, scope) -> bool:
    return connection.execute(
        """SELECT 1 FROM rag_conversation_settings
        WHERE org_id=? AND user_id=? AND conversation_id=? AND deleted=1""", scope,
    ).fetchone() is not None


def _require_active_conversation(connection, scope):
    if _is_deleted(connection, scope):
        raise _conversation_not_found()


def _require_saved_turn(connection, scope):
    if connection.execute(
        """SELECT 1 FROM rag_recommendation_turns
        WHERE org_id=? AND user_id=? AND conversation_id=? LIMIT 1""", scope,
    ).fetchone() is None:
        raise _conversation_not_found()


def _replay(row, visible) -> RecommendationTurn:
    reply = RecommendationTurn.model_validate_json(row["response_json"])
    if not _sources(reply) <= visible:
        raise _sources_changed()
    return reply


def _recent_turns(connection, owner, conversation_id):
    return connection.execute(
        """SELECT sequence, knowledge_base_id, knowledge_base_ids_json, user_text, response_json
        FROM rag_recommendation_turns
        WHERE org_id=? AND user_id=? AND conversation_id=? ORDER BY sequence DESC LIMIT 8""",
        (*owner, conversation_id),
    ).fetchall()


def _generate(engine, context) -> RagRecommendation:
    if engine is None:
        raise ApiProblem(503, "rag_unavailable", "选型 Agent 尚未接入。请在服务接通后重试。")
    try:
        return RagRecommendation.model_validate(engine.recommend(context))
    except RagModelUnavailable as exc:
        raise ApiProblem(503, exc.code, str(exc)) from None
    except (RagModelInvalid, RagIndexConflict) as exc:
        status = 503 if getattr(exc, "retryable", False) else 409
        raise ApiProblem(status, getattr(exc, "code", "rag_unavailable"), str(exc)) from None
    except RagDocumentError:
        raise ApiProblem(503, "rag_unavailable", "索引配置与资料不匹配，请重新发布或重建索引。") from None
    except RagUnavailable:
        raise ApiProblem(503, "rag_unavailable", "选型 Agent 暂不可用，请稍后重试。") from None
    except ValidationError:
        raise ApiProblem(502, "rag_invalid_response", "选型 Agent 未返回可使用的推荐。") from None


@router.post("/attachments", response_model=ChatAttachmentSummary, status_code=201, dependencies=[Depends(check_origin)])
async def upload_chat_attachment(request: Request, actor: Actor):
    require_permission(actor, "selection:run")
    temp_dir = Path(tempfile.mkdtemp(prefix="sp_chat_att_"))
    dest = temp_dir / "payload.bin"
    try:
        fields, filename, size_bytes, digest = await stream_multipart_upload(
            request, dest, max_bytes=CHAT_DOCUMENT_MAX_BYTES,
        )
        conversation_id = (fields.get("conversation_id") or "").strip()
        knowledge_base_id = (fields.get("knowledge_base_id") or DEFAULT_BASE_ID).strip() or DEFAULT_BASE_ID
        if not _IDENTIFIER_RE.fullmatch(conversation_id):
            raise ApiProblem(422, "invalid_conversation_id", "缺少或无效的会话标识。")
        if not _IDENTIFIER_RE.fullmatch(knowledge_base_id):
            raise ApiProblem(422, "invalid_knowledge_base_id", "无效的知识库标识。")
        if not filename:
            raise ApiProblem(422, "invalid_file", "请提供待上传的文件。")
        with request.app.state.database.connect() as connection:
            _require_active_conversation(connection, (actor.org_id, actor.user_id, conversation_id))
            require_base(connection, actor, knowledge_base_id)
            scope = index_scope(connection, actor.org_id, knowledge_base_id)
        summary = save_and_parse_chat_attachment(
            request.app.state,
            actor,
            conversation_id=conversation_id,
            filename=filename,
            source_path=dest,
            size_bytes=size_bytes,
            digest=digest,
            vision_model_config_id=scope.get("vision_model_config_id"),
        )
        with request.app.state.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="chat_attachment_uploaded",
                request_id=request.state.request_id,
                object_id=summary.attachment_id,
            )
        return summary
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


@router.get("/attachments/{attachment_id}/content")
def get_chat_attachment_content(attachment_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "selection:run")
    return stream_chat_attachment(
        request.app.state.database,
        request.app.state.object_store,
        org_id=actor.org_id,
        user_id=actor.user_id,
        attachment_id=attachment_id,
    )


@router.delete("/attachments/{attachment_id}", status_code=204, dependencies=[Depends(check_origin)])
def remove_chat_attachment(attachment_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "selection:run")
    delete_draft_attachment(
        request.app.state.database,
        request.app.state.object_store,
        org_id=actor.org_id,
        user_id=actor.user_id,
        attachment_id=attachment_id,
    )


@router.post("/transcribe", response_model=SpeechTranscription, dependencies=[Depends(check_origin)])
async def transcribe_speech(request: Request, actor: Actor):
    require_permission(actor, "selection:run")
    temp_dir = Path(tempfile.mkdtemp(prefix="sp_chat_audio_"))
    dest = temp_dir / "audio.bin"
    try:
        _, filename, _, _ = await stream_multipart_upload(
            request, dest, max_bytes=CHAT_AUDIO_MAX_BYTES,
        )
        payload = dest.read_bytes()
        return transcribe_audio_upload(filename or "voice.webm", payload)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


@router.post(
    "/turns", response_model=RecommendationTurn, dependencies=[Depends(check_origin)],
    responses={502: {"model": ApiError}, 503: {"model": ApiError}},
)
def recommend(body: RecommendationInput, request: Request, actor: Actor):
    require_permission(actor, "selection:run")
    database = request.app.state.database
    owner = (actor.org_id, actor.user_id)
    scope = (*owner, body.conversation_id)
    mcp_repo = getattr(request.app.state, "mcp_skills", None)
    resolved_skill = (
        mcp_repo.resolve_skill_for_turn(actor, skill_id=body.skill_id, raw_text=body.text)
        if mcp_repo is not None
        else None
    )
    user_text, rag_text = _effective_user_text(body, resolved_skill)
    multi_mode = body.knowledge_base_ids is not None
    target_kb_ids = body.knowledge_base_ids if multi_mode else (body.knowledge_base_id,)
    primary_kb_id = target_kb_ids[0]

    with database.connect() as connection:
        connection.execute("BEGIN")
        _require_active_conversation(connection, scope)
        prior = _prior_request(connection, owner, body, user_text, target_kbs=target_kb_ids, multi_mode=multi_mode)
        recent = _recent_turns(connection, owner, body.conversation_id)
        if (
            recent
            and not multi_mode
            and recent[0]["knowledge_base_ids_json"] is None
            and recent[0]["knowledge_base_id"] != primary_kb_id
        ):
            raise ApiProblem(409, "conversation_knowledge_base_conflict", "请新建对话以切换知识库。")

        kb_scopes: list[KnowledgeBaseScope] = []
        kb_versions: dict[str, str | None] = {}
        kb_name_map: dict[str, str] = {}
        primary_scope: dict | None = None
        for kb_id in target_kb_ids:
            require_base(connection, actor, kb_id)
            sc = index_scope(connection, actor.org_id, kb_id)
            if kb_id != DEFAULT_BASE_ID and not sc["active_index_version"]:
                raise ApiProblem(503, "knowledge_base_index_pending", "此知识库的索引尚未接入。")
            if primary_scope is None:
                primary_scope = sc
            kb_versions[kb_id] = sc["active_index_version"]
            kb_name_map[kb_id] = sc.get("name") or (DEFAULT_BASE_NAME if kb_id == DEFAULT_BASE_ID else kb_id)
            kb_scopes.append(KnowledgeBaseScope(
                knowledge_base_id=sc["knowledge_base_id"],
                index_version=sc["active_index_version"],
                embedding_model_id=sc["embedding_model_id"],
                embedding_model_revision=sc.get("embedding_model_revision"),
            ))
        assert primary_scope is not None

        documents = authorized_published_documents(connection, actor, allowed_bases=set(target_kb_ids))
        visible = {_key(doc): doc for doc in documents}
        if multi_mode or (recent and recent[0]["knowledge_base_ids_json"] is not None):
            all_allowed = accessible_base_ids(connection, actor)
            context_visible = {
                _key(doc) for doc in authorized_published_documents(connection, actor, allowed_bases=all_allowed)
            }
        else:
            context_visible = set(visible.keys())

        if prior is not None:
            replay_visible = visible.keys()
            if multi_mode or prior["knowledge_base_ids_json"] is not None:
                all_allowed = accessible_base_ids(connection, actor)
                replay_visible = {
                    _key(doc) for doc in authorized_published_documents(connection, actor, allowed_bases=all_allowed)
                }
            return _replay(prior, replay_visible)
        att_summaries, att_contexts = resolve_pending_turn_attachments(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            conversation_id=body.conversation_id,
            attachment_ids=body.attachment_ids,
        )

    previous_turns = []
    context_sources = set()
    for row in reversed(recent):
        reply = RecommendationTurn.model_validate_json(row["response_json"])
        sources = _sources(reply)
        if sources <= context_visible:
            previous_turns.append(PreviousTurn(text=row["user_text"], answer=reply.answer))
            context_sources.update(sources)

    skill_ctx: SkillExecutionContext | None = None
    invoked_summary: InvokedSkillSummary | None = None
    if resolved_skill is not None:
        observations: list[SkillToolObservation] = []
        called_names: list[str] = []
        if mcp_repo is not None and resolved_skill.bound_mcp_tools:
            server_name_map = {
                (b.server_id, b.tool_name): b.server_name for b in resolved_skill.bound_mcp_tools
            }
            tool_results = mcp_repo.invoke_bound_tools(
                org_id=actor.org_id,
                bindings=resolved_skill.bound_mcp_tools,
                user_query=rag_text,
                max_calls=3,
            )
            for item in tool_results:
                observations.append(
                    SkillToolObservation(
                        tool_name=item.tool_name,
                        server_name=server_name_map.get((item.server_id, item.tool_name), ""),
                        content_text=item.content_text,
                        is_error=item.is_error,
                    )
                )
                if not item.is_error:
                    called_names.append(item.tool_name)
        skill_ctx = SkillExecutionContext(
            skill_id=resolved_skill.skill_id,
            slug=resolved_skill.slug,
            command=resolved_skill.command,
            version=resolved_skill.version,
            name_zh=resolved_skill.name_zh,
            name_en=resolved_skill.name_en,
            prompt_template_zh=resolved_skill.prompt_template_zh,
            prompt_template_en=resolved_skill.prompt_template_en,
            output_format=resolved_skill.output_format,
            tool_observations=tuple(observations),
        )
        invoked_summary = InvokedSkillSummary(
            skill_id=resolved_skill.skill_id,
            slug=resolved_skill.slug,
            command=resolved_skill.command,
            version=resolved_skill.version,
            name_zh=resolved_skill.name_zh,
            name_en=resolved_skill.name_en,
            output_format=resolved_skill.output_format,
            mcp_tools_called=tuple(called_names),
        )

    t0 = time.perf_counter()
    generated = _generate(request.app.state.rag_engine, RagContext(
        org_id=actor.org_id, user_id=actor.user_id, text=rag_text,
        previous_turns=tuple(previous_turns), documents=documents,
        knowledge_base_id=primary_scope["knowledge_base_id"],
        index_version=primary_scope["active_index_version"],
        embedding_model_id=primary_scope["embedding_model_id"],
        embedding_model_revision=primary_scope.get("embedding_model_revision"),
        knowledge_base_scopes=tuple(kb_scopes),
        text_model_config_id=primary_scope.get("text_model_config_id"),
        attachments=tuple(att_contexts),
        locale=body.locale,
        skill=skill_ctx,
    ))
    latency_ms = (time.perf_counter() - t0) * 1000.0
    if not _sources(generated) <= visible.keys():
        raise ApiProblem(502, "rag_invalid_response", "选型 Agent 引用了本次无法访问的资料。")
    record_retrieval_event(
        database,
        org_id=actor.org_id,
        knowledge_base_id=primary_kb_id,
        user_id=actor.user_id,
        source="selection",
        strategy="hybrid",
        status=generated.status,
        hit_count=len(generated.citations),
        top_score=None,
        latency_ms=latency_ms,
        query_text=user_text,
    )
    manuals = tuple(
        ManualAttachment(document_id=key[0], version=key[1], filename=visible[key].filename)
        for key in dict.fromkeys(map(_key, generated.manuals))
    )
    turn = RecommendationTurn(
        turn_id=uuid4().hex, conversation_id=body.conversation_id, created_at=datetime.now(UTC),
        status=generated.status, answer=generated.answer, models=generated.models,
        citations=tuple(
            LocatedCitation(
                **item.model_dump(),
                filename=visible[_key(item)].filename,
                knowledge_base_id=visible[_key(item)].knowledge_base_id,
                knowledge_base_name=kb_name_map.get(
                    visible[_key(item)].knowledge_base_id,
                    visible[_key(item)].knowledge_base_id,
                ),
            )
            for item in generated.citations
        ),
        manuals=manuals, has_report=generated.include_report,
        knowledge_base_ids=target_kb_ids,
        attachments=tuple(att_summaries),
        invoked_skill=invoked_summary,
    )
    archived = bool(turn.manuals or turn.has_report)
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_active_conversation(connection, scope)
        current = {_key(doc) for doc in authorized_published_documents(connection, actor, allowed_bases=set(target_kb_ids))}
        prior = _prior_request(connection, owner, body, user_text, target_kbs=target_kb_ids, multi_mode=multi_mode)
        if prior is not None:
            replay_cur = current
            if multi_mode or prior["knowledge_base_ids_json"] is not None:
                all_allowed = accessible_base_ids(connection, actor)
                replay_cur = {
                    _key(doc) for doc in authorized_published_documents(connection, actor, allowed_bases=all_allowed)
                }
            return _replay(prior, replay_cur)
        newest = connection.execute(
            """SELECT max(sequence) FROM rag_recommendation_turns
            WHERE org_id=? AND user_id=? AND conversation_id=?""", (*owner, body.conversation_id),
        ).fetchone()[0]
        if (recent[0]["sequence"] if recent else None) != newest:
            raise ApiProblem(409, "conversation_changed", "此会话已有新回复，请重试当前需求。")
        for kb_id in target_kb_ids:
            if index_scope(connection, actor.org_id, kb_id)["active_index_version"] != kb_versions[kb_id]:
                raise _sources_changed()
        if multi_mode or (recent and recent[0]["knowledge_base_ids_json"] is not None):
            all_allowed = accessible_base_ids(connection, actor)
            current_context_visible = {
                _key(doc) for doc in authorized_published_documents(connection, actor, allowed_bases=all_allowed)
            }
        else:
            current_context_visible = current
        if not (_sources(turn) <= current and context_sources <= current_context_visible):
            raise _sources_changed()
        kb_ids_json = json.dumps(list(target_kb_ids), ensure_ascii=False) if multi_mode else None
        connection.execute(
            """INSERT INTO rag_recommendation_turns
            (turn_id, org_id, user_id, conversation_id, knowledge_base_id, knowledge_base_ids_json, client_request_id, user_text, response_json, archived)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (turn.turn_id, *owner, body.conversation_id, primary_kb_id, kb_ids_json, body.client_request_id, user_text,
             turn.model_dump_json(), archived),
        )
        bind_attachments_to_turn(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            conversation_id=body.conversation_id,
            turn_id=turn.turn_id,
            attachment_ids=body.attachment_ids,
        )
        audit_versions = None
        if invoked_summary is not None:
            import json as _json
            audit_versions = _json.dumps(
                {"skill_slug": invoked_summary.slug, "skill_version": invoked_summary.version},
                ensure_ascii=False,
            )
        record_audit(connection, org_id=actor.org_id, user_id=actor.user_id, action="recommendation_generated",
                     request_id=request.state.request_id, object_id=turn.turn_id, versions_json=audit_versions)
    return turn


@router.post("/retrieve", response_model=RetrievalTest, dependencies=[Depends(check_origin)])
def retrieve_authorized_chunks(body: RetrievalQuery, request: Request, actor: Actor):
    """按当前账号的 Casbin 角色、文件夹权限与文档密级检索已发布产品手册原文切片。"""
    require_permission(actor, "catalog:read")
    database = request.app.state.database
    with database.connect() as connection:
        require_base(connection, actor, body.knowledge_base_id)
        scope = index_scope(connection, actor.org_id, body.knowledge_base_id)
        if body.knowledge_base_id != DEFAULT_BASE_ID and not scope["active_index_version"]:
            raise ApiProblem(503, "knowledge_base_index_pending", "此知识库的索引尚未接入。")
        documents = authorized_published_documents(
            connection, actor, allowed_bases={body.knowledge_base_id},
        )
    engine = _diagnostics_engine(request)
    target_index_version = body.index_version or scope["active_index_version"]
    target_model_id = scope["embedding_model_id"]
    if body.index_version and isinstance(engine, RagIndexManager):
        try:
            descriptor = engine.index_descriptor(actor.org_id, scope["knowledge_base_id"], body.index_version)
            target_model_id = descriptor.embedding_model_id
        except (RagModelUnavailable, RagModelInvalid, RagIndexConflict, RagUnavailable) as exc:
            raise _index_api_error(exc) from None
    t0 = time.perf_counter()
    try:
        result, used = inspect_retrieval(
            engine,
            RagContext(
                org_id=actor.org_id,
                user_id=actor.user_id,
                text=body.text,
                previous_turns=(),
                documents=documents,
                knowledge_base_id=scope["knowledge_base_id"],
                index_version=target_index_version,
                embedding_model_id=target_model_id,
            ),
            mode=body.mode,
            strategy=body.strategy,
            top_k=body.top_k,
        )
    except RagModelUnavailable as exc:
        raise ApiProblem(503, exc.code, str(exc)) from None
    except (RagIndexConflict, RagModelInvalid) as exc:
        raise ApiProblem(409, getattr(exc, "code", "index_task_conflict"), str(exc)) from None
    except RagUnavailable:
        raise ApiProblem(503, "rag_unavailable", "向量检索暂不可用，请稍后重试。") from None
    latency_ms = (time.perf_counter() - t0) * 1000.0
    with database.connect() as connection:
        current = index_scope(connection, actor.org_id, body.knowledge_base_id)
        visible = {
            (doc.document_id, doc.version)
            for doc in authorized_published_documents(
                connection, actor, allowed_bases={body.knowledge_base_id},
            )
        }
    if (body.index_version is None and current["active_index_version"] != scope["active_index_version"]) or not used <= visible:
        raise ApiProblem(409, "library_sources_changed", "查询期间资料状态有变更，请重新测试。")
    record_retrieval_event(
        database,
        org_id=actor.org_id,
        knowledge_base_id=body.knowledge_base_id,
        user_id=actor.user_id,
        source="selection",
        strategy=body.strategy or "hybrid",
        status=result.status,
        hit_count=len(result.hits),
        top_score=result.hits[0].score if result.hits else None,
        latency_ms=latency_ms,
        query_text=body.text,
    )
    return result


@router.get("/conversations", response_model=ConversationList)
def conversations(
    request: Request, actor: Actor, offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    q: Annotated[str, Query(max_length=160)] = "",
):
    require_permission(actor, "selection:run")
    query = q.strip()
    search = CONVERSATION_SEARCH if query else ""
    with request.app.state.database.connect() as connection:
        rows = connection.execute(
            f"""WITH sessions AS (
                SELECT conversation_id, min(sequence) AS first_turn, max(sequence) AS last_turn
                FROM rag_recommendation_turns
                WHERE org_id=:org_id AND user_id=:user_id
                GROUP BY conversation_id
            ), summary AS (
                SELECT sessions.conversation_id, sessions.last_turn,
                       coalesce(settings.title, substr(first.user_text, 1, 160)) AS title,
                       coalesce(settings.pinned, 0) AS pinned
                FROM sessions
                JOIN rag_recommendation_turns AS first ON first.sequence=sessions.first_turn
                LEFT JOIN rag_conversation_settings AS settings
                    ON settings.conversation_id=sessions.conversation_id
                    AND settings.org_id=:org_id AND settings.user_id=:user_id
                WHERE coalesce(settings.deleted, 0)=0
            )
            SELECT summary.conversation_id, summary.title, summary.pinned,
                   json_extract(last.response_json, '$.created_at') AS updated_at
            FROM summary JOIN rag_recommendation_turns AS last ON last.sequence=summary.last_turn
            {search}
            ORDER BY summary.pinned DESC, summary.last_turn DESC LIMIT :limit OFFSET :offset""",
            {"org_id": actor.org_id, "user_id": actor.user_id, "query": query,
             "limit": CONVERSATION_PAGE_SIZE + 1, "offset": offset},
        ).fetchall()
    return ConversationList(
        items=[ConversationSummary(conversation_id=row["conversation_id"], title=row["title"],
                                   updated_at=row["updated_at"], pinned=bool(row["pinned"]))
               for row in rows[:CONVERSATION_PAGE_SIZE]],
        next_offset=offset + CONVERSATION_PAGE_SIZE if len(rows) > CONVERSATION_PAGE_SIZE else None,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationHistory)
def conversation_history(conversation_id: Identifier, request: Request, actor: Actor, before: Identifier | None = None):
    require_permission(actor, "selection:run")
    scope = (actor.org_id, actor.user_id, conversation_id)
    with request.app.state.database.connect() as connection:
        connection.execute("BEGIN")
        _require_active_conversation(connection, scope)
        if before is None:
            rows = connection.execute(
                """SELECT turn_id, knowledge_base_id, knowledge_base_ids_json, user_text, response_json
                FROM rag_recommendation_turns
                WHERE org_id=? AND user_id=? AND conversation_id=? ORDER BY sequence DESC LIMIT ?""",
                (*scope, CONVERSATION_PAGE_SIZE + 1),
            ).fetchall()
            if not rows:
                raise _conversation_not_found()
            base_id = rows[0]["knowledge_base_id"]
            latest_kb_ids = _stored_kb_ids(rows[0])
        else:
            cursor = connection.execute(
                """SELECT sequence, knowledge_base_id, knowledge_base_ids_json FROM rag_recommendation_turns
                WHERE org_id=? AND user_id=? AND conversation_id=? AND turn_id=?""", (*scope, before),
            ).fetchone()
            if cursor is None:
                raise _conversation_not_found()
            base_id = cursor["knowledge_base_id"]
            latest_kb_ids = _stored_kb_ids(cursor)
            rows = connection.execute(
                """SELECT turn_id, user_text, response_json FROM rag_recommendation_turns
                WHERE org_id=? AND user_id=? AND conversation_id=? AND sequence<?
                ORDER BY sequence DESC LIMIT ?""", (*scope, cursor["sequence"], CONVERSATION_PAGE_SIZE + 1),
            ).fetchall()
        allowed_bases = accessible_base_ids(connection, actor)
        visible = {_key(doc) for doc in authorized_published_documents(connection, actor, allowed_bases=allowed_bases)}
        page_rows = list(reversed(rows[:CONVERSATION_PAGE_SIZE]))
        attachments_by_turn = load_attachments_by_turn(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            turn_ids=[row["turn_id"] for row in page_rows],
        )
    turns = []
    for row in page_rows:
        reply = RecommendationTurn.model_validate_json(row["response_json"])
        turn_attachments = attachments_by_turn.get(row["turn_id"], ())
        if reply.attachments != turn_attachments:
            reply = reply.model_copy(update={"attachments": turn_attachments})
        turns.append(ConversationTurn(
            turn_id=row["turn_id"],
            text=row["user_text"],
            reply=reply if _sources(reply) <= visible else None,
            attachments=turn_attachments,
        ))
    return ConversationHistory(
        conversation_id=conversation_id, knowledge_base_id=base_id,
        knowledge_base_ids=latest_kb_ids, turns=turns,
        before=turns[0].turn_id if len(rows) > CONVERSATION_PAGE_SIZE else None,
    )


@router.patch("/conversations/{conversation_id}", status_code=204, dependencies=[Depends(check_origin)])
def update_conversation(conversation_id: Identifier, body: ConversationUpdate, request: Request, actor: Actor):
    require_permission(actor, "selection:run")
    scope = (actor.org_id, actor.user_id, conversation_id)
    with request.app.state.database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_active_conversation(connection, scope)
        _require_saved_turn(connection, scope)
        connection.execute(
            """INSERT INTO rag_conversation_settings (org_id, user_id, conversation_id, title, pinned)
            VALUES (?, ?, ?, ?, coalesce(?, 0))
            ON CONFLICT (org_id, user_id, conversation_id) DO UPDATE SET
                title=coalesce(excluded.title, title), pinned=coalesce(?, pinned)""",
            (*scope, body.title, body.pinned, body.pinned),
        )


@router.delete("/conversations/{conversation_id}", status_code=204, dependencies=[Depends(check_origin)])
def delete_conversation(conversation_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "selection:run")
    scope = (actor.org_id, actor.user_id, conversation_id)
    with request.app.state.database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if _is_deleted(connection, scope):
            return
        _require_saved_turn(connection, scope)
        connection.execute(
            """INSERT INTO rag_conversation_settings (org_id, user_id, conversation_id, deleted)
            VALUES (?, ?, ?, 1)
            ON CONFLICT (org_id, user_id, conversation_id) DO UPDATE SET title=NULL, pinned=0, deleted=1""", scope,
        )
        connection.execute(
            """DELETE FROM rag_recommendation_turns
            WHERE org_id=? AND user_id=? AND conversation_id=? AND archived=0""", scope,
        )
        cleanup_conversation_attachments(
            connection,
            request.app.state.object_store,
            org_id=actor.org_id,
            user_id=actor.user_id,
            conversation_id=conversation_id,
        )
        record_audit(connection, org_id=actor.org_id, user_id=actor.user_id, action="conversation_deleted",
                     request_id=request.state.request_id, object_id=conversation_id)


@router.get("/history", response_model=list[HistoryEntry])
def history(request: Request, actor: Actor, offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0):
    require_permission(actor, "history:read")
    with request.app.state.database.connect() as connection:
        connection.execute("BEGIN")
        allowed_bases = accessible_base_ids(connection, actor)
        visible = {_key(doc) for doc in authorized_published_documents(connection, actor, allowed_bases=allowed_bases)}
        rows = connection.execute(
            """SELECT user_text, response_json FROM rag_recommendation_turns
            WHERE org_id=? AND user_id=? AND archived=1 ORDER BY sequence DESC LIMIT ? OFFSET ?""",
            (actor.org_id, actor.user_id, HISTORY_PAGE_SIZE, offset),
        )
        entries = []
        for row in rows:
            reply = RecommendationTurn.model_validate_json(row["response_json"])
            available = _sources(reply) <= visible
            entries.append(HistoryEntry(
                turn_id=reply.turn_id, created_at=reply.created_at, request_summary=row["user_text"][:160],
                available=available, reply=reply if available else None,
            ))
        return entries


@router.get("/history/{turn_id}/report.md")
def report(turn_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "report:read")
    with request.app.state.database.connect() as connection:
        connection.execute("BEGIN")
        row = connection.execute(
            """SELECT user_text, response_json FROM rag_recommendation_turns
            WHERE org_id=? AND user_id=? AND turn_id=? AND archived=1""",
            (actor.org_id, actor.user_id, turn_id),
        ).fetchone()
        if row is None:
            raise ApiProblem(404, "report_not_found", "找不到可下载的推荐报告。")
        reply = RecommendationTurn.model_validate_json(row["response_json"])
        allowed_bases = accessible_base_ids(connection, actor)
        visible = {_key(doc): doc for doc in authorized_published_documents(connection, actor, allowed_bases=allowed_bases)}
        if not reply.has_report or not _sources(reply) <= visible.keys():
            raise ApiProblem(404, "report_not_found", "找不到可下载的推荐报告。")
    skill_lines = (
        ["", "## 调用技能", "", f"- {reply.invoked_skill.command} · {reply.invoked_skill.name_zh}（v{reply.invoked_skill.version}）"]
        if reply.invoked_skill
        else []
    )
    lines = ["# 产品推荐报告", "", "## 客户需求", "", row["user_text"], *skill_lines, "",
             "## 推荐型号", "", *[f"- {model}" for model in reply.models],
             "", "## 推荐说明", "", reply.answer, "", "## 手册依据", ""]
    for citation in reply.citations:
        doc = visible[_key(citation)]
        location = " · ".join(part for part in (
            f"第 {citation.page} 页" if citation.page else None, citation.section,
        ) if part)
        kb_prefix = f"[{citation.knowledge_base_name}] " if citation.knowledge_base_name else ""
        lines.extend([f"- {kb_prefix}{doc.filename} · {doc.version} · {location}",
                      *[f"  > {line}" for line in citation.excerpt.splitlines()]])
    return download_response("\n".join(lines) + "\n", f"salespilot-{turn_id}.md")
