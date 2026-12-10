"""基于 Qdrant (qdrant-client) 的可插拔向量检索存储，支持维度隔离 Collection 与权限预过滤下推。"""
from __future__ import annotations

import threading
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models

from app.contracts.rag_workspace import RagUnavailable

from .models import Chunk
from .store import (
    LEGACY_EMBEDDING_MODEL,
    LEGACY_INDEX_VERSION,
    LEGACY_KNOWLEDGE_BASE,
    LEGACY_MODEL_REVISION,
    RagChunkStore,
)


def _doc_key(document_id: str, version: str) -> str:
    return f"{document_id}\x1f{version}"


def _point_id(
    org_id: str,
    knowledge_base_id: str,
    index_version: str,
    document_id: str,
    version: str,
    chunk_id: str,
) -> str:
    raw = f"salespilot:{org_id}:{knowledge_base_id}:{index_version}:{document_id}:{version}:{chunk_id}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, raw))


def _chunk_from_payload(org_id: str, payload: dict[str, Any]) -> Chunk:
    raw_ordinal = payload.get("ordinal", 0)
    raw_page = payload.get("page")
    return Chunk(
        org_id=str(payload.get("org_id") or org_id),
        document_id=str(payload["document_id"]),
        version=str(payload["version"]),
        chunk_id=str(payload["chunk_id"]),
        model=payload.get("model"),
        page=int(raw_page) if raw_page is not None else None,
        section=payload.get("section"),
        ordinal=int(raw_ordinal),
        text=str(payload["text"]),
        truncated=bool(payload.get("truncated", False)),
        parent_id=payload.get("parent_id"),
    )


class QdrantRagStore:
    """混合 RAG 向量存储：SQLite/FTS5 负责版本状态机与词法 BM25，Qdrant 负责高维稠密检索与过滤下推。"""

    def __init__(
        self,
        index_path: Path,
        *,
        qdrant_url: str | None = None,
        qdrant_api_key: str | None = None,
        qdrant_path: Path | None = None,
        collection_prefix: str = "salespilot_chunks",
        client: QdrantClient | None = None,
    ) -> None:
        self._meta = RagChunkStore(index_path)
        self.collection_prefix = (collection_prefix or "salespilot_chunks").strip() or "salespilot_chunks"
        self._lock = threading.RLock()
        self._known_collections: set[str] = set()
        self._closed = False
        self._is_remote = False

        if client is not None:
            self.client = client
            self._is_remote = bool(qdrant_url and qdrant_url.strip() != ":memory:")
        elif qdrant_url and qdrant_url.strip():
            normalized_url = qdrant_url.strip()
            if normalized_url == ":memory:":
                self.client = QdrantClient(":memory:")
            else:
                self._is_remote = True
                self.client = QdrantClient(url=normalized_url, api_key=qdrant_api_key)
        else:
            effective_path = (
                Path(qdrant_path)
                if qdrant_path is not None
                else index_path.with_name(f"{index_path.stem}-qdrant")
            )
            effective_path.mkdir(parents=True, exist_ok=True)
            self.client = QdrantClient(path=str(effective_path))

    def _collection_name(self, dimensions: int) -> str:
        return f"{self.collection_prefix}_dim_{int(dimensions)}"

    def _collection_exists(self, collection_name: str) -> bool:
        with self._lock:
            if collection_name in self._known_collections:
                return True
            exists = bool(self.client.collection_exists(collection_name=collection_name))
            if exists:
                self._known_collections.add(collection_name)
            return exists

    def _ensure_collection(self, dimensions: int) -> str:
        dim = int(dimensions)
        if dim <= 0:
            raise ValueError("indexed vectors must share one non-zero dimension")
        name = self._collection_name(dim)
        with self._lock:
            if name in self._known_collections:
                return name
            if not self.client.collection_exists(collection_name=name):
                self.client.create_collection(
                    collection_name=name,
                    vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
                )
                if self._is_remote:
                    for field_name, schema_type in (
                        ("org_id", models.PayloadSchemaType.KEYWORD),
                        ("knowledge_base_id", models.PayloadSchemaType.KEYWORD),
                        ("index_version", models.PayloadSchemaType.KEYWORD),
                        ("doc_key", models.PayloadSchemaType.KEYWORD),
                        ("document_id", models.PayloadSchemaType.KEYWORD),
                        ("legacy", models.PayloadSchemaType.BOOL),
                    ):
                        try:
                            self.client.create_payload_index(
                                collection_name=name,
                                field_name=field_name,
                                field_schema=schema_type,
                            )
                        except Exception:
                            pass
            self._known_collections.add(name)
            return name

    def _existing_collections(self) -> list[str]:
        with self._lock:
            prefix = f"{self.collection_prefix}_dim_"
            try:
                cols = self.client.get_collections().collections
                names = [col.name for col in cols if col.name.startswith(prefix)]
            except Exception:
                names = sorted(self._known_collections)
            self._known_collections.update(names)
            return names

    def _delete_points_by_filter(self, collection_name: str, q_filter: models.Filter) -> None:
        with self._lock:
            self.client.delete(
                collection_name=collection_name,
                points_selector=models.FilterSelector(filter=q_filter),
            )

    def replace_document(
        self,
        org_id: str,
        document_id: str,
        version: str,
        digest: str,
        chunks: Sequence[Chunk],
        vectors: Sequence[Sequence[float]],
        *,
        knowledge_base_id: str = LEGACY_KNOWLEDGE_BASE,
        index_version: str = LEGACY_INDEX_VERSION,
        embedding_model_id: str = LEGACY_EMBEDDING_MODEL,
        embedding_model_revision: str = LEGACY_MODEL_REVISION,
        vector_config: dict | None = None,
    ) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors must have the same length")
        dimensions = {len(vector) for vector in vectors}
        if len(dimensions) != 1 or 0 in dimensions:
            raise ValueError("indexed vectors must share one non-zero dimension")
        dim = dimensions.pop()

        self._meta.replace_document(
            org_id,
            document_id,
            version,
            digest,
            chunks,
            vectors,
            knowledge_base_id=knowledge_base_id,
            index_version=index_version,
            embedding_model_id=embedding_model_id,
            embedding_model_revision=embedding_model_revision,
            vector_config=vector_config,
        )

        legacy = index_version == LEGACY_INDEX_VERSION
        kb_scope = LEGACY_KNOWLEDGE_BASE if legacy else knowledge_base_id
        idx_scope = LEGACY_INDEX_VERSION if legacy else index_version
        doc_key = _doc_key(document_id, version)

        try:
            col = self._ensure_collection(dim)
            must: list[models.Condition] = [
                models.FieldCondition(key="org_id", match=models.MatchValue(value=org_id)),
                models.FieldCondition(key="doc_key", match=models.MatchValue(value=doc_key)),
            ]
            if legacy:
                must.append(models.FieldCondition(key="legacy", match=models.MatchValue(value=True)))
            else:
                must.extend([
                    models.FieldCondition(key="knowledge_base_id", match=models.MatchValue(value=kb_scope)),
                    models.FieldCondition(key="index_version", match=models.MatchValue(value=idx_scope)),
                ])
            self._delete_points_by_filter(col, models.Filter(must=must))

            points = [
                models.PointStruct(
                    id=_point_id(org_id, kb_scope, idx_scope, chunk.document_id, chunk.version, chunk.chunk_id),
                    vector=[float(x) for x in vector],
                    payload={
                        "org_id": org_id,
                        "knowledge_base_id": kb_scope,
                        "index_version": idx_scope,
                        "legacy": legacy,
                        "doc_key": doc_key,
                        "document_id": chunk.document_id,
                        "version": chunk.version,
                        "chunk_id": chunk.chunk_id,
                        "model": chunk.model,
                        "page": chunk.page,
                        "section": chunk.section,
                        "ordinal": chunk.ordinal,
                        "text": chunk.text,
                        "truncated": bool(chunk.truncated),
                        "parent_id": chunk.parent_id,
                        "dimensions": dim,
                    },
                )
                for chunk, vector in zip(chunks, vectors, strict=True)
            ]
            with self._lock:
                for start in range(0, len(points), 256):
                    self.client.upsert(collection_name=col, points=points[start:start + 256])
        except Exception as exc:
            raise RagUnavailable("Qdrant 向量索引写入失败，请稍后重试。") from exc

    def remove_document(self, org_id: str, document_id: str, version: str) -> None:
        doc_key = _doc_key(document_id, version)
        q_filter = models.Filter(
            must=[
                models.FieldCondition(key="org_id", match=models.MatchValue(value=org_id)),
                models.FieldCondition(key="doc_key", match=models.MatchValue(value=doc_key)),
            ]
        )
        try:
            for col in self._existing_collections():
                self._delete_points_by_filter(col, q_filter)
        except Exception as exc:
            raise RagUnavailable("Qdrant 向量索引清理失败，请稍后重试。") from exc
        self._meta.remove_document(org_id, document_id, version)

    def remove_document_from_version(
        self,
        org_id: str,
        knowledge_base_id: str,
        index_version: str,
        document_id: str,
        version: str,
    ) -> None:
        legacy = index_version == LEGACY_INDEX_VERSION
        doc_key = _doc_key(document_id, version)
        must: list[models.Condition] = [
            models.FieldCondition(key="org_id", match=models.MatchValue(value=org_id)),
            models.FieldCondition(key="doc_key", match=models.MatchValue(value=doc_key)),
        ]
        if legacy:
            must.append(models.FieldCondition(key="legacy", match=models.MatchValue(value=True)))
        else:
            must.extend([
                models.FieldCondition(key="knowledge_base_id", match=models.MatchValue(value=knowledge_base_id)),
                models.FieldCondition(key="index_version", match=models.MatchValue(value=index_version)),
            ])
        q_filter = models.Filter(must=must)
        try:
            for col in self._existing_collections():
                self._delete_points_by_filter(col, q_filter)
        except Exception as exc:
            raise RagUnavailable("Qdrant 索引版本向量清理失败，请稍后重试。") from exc
        self._meta.remove_document_from_version(org_id, knowledge_base_id, index_version, document_id, version)

    def purge_retired_versions(
        self,
        org_id: str,
        knowledge_base_id: str,
        *,
        keep_superseded: int = 1,
    ) -> tuple[tuple[str, ...], int, int]:
        purged_versions, purged_docs, purged_chunks = self._meta.purge_retired_versions(
            org_id,
            knowledge_base_id,
            keep_superseded=keep_superseded,
        )
        if purged_versions:
            q_filter = models.Filter(
                must=[
                    models.FieldCondition(key="org_id", match=models.MatchValue(value=org_id)),
                    models.FieldCondition(key="knowledge_base_id", match=models.MatchValue(value=knowledge_base_id)),
                    models.FieldCondition(key="index_version", match=models.MatchAny(any=list(purged_versions))),
                ]
            )
            try:
                for col in self._existing_collections():
                    self._delete_points_by_filter(col, q_filter)
            except Exception as exc:
                raise RagUnavailable("Qdrant 退役版本向量清理失败，请稍后重试。") from exc
        return purged_versions, purged_docs, purged_chunks

    def search_vector(
        self,
        org_id: str,
        keys: set[tuple[str, str]],
        query_vector: Sequence[float],
        *,
        knowledge_base_id: str = LEGACY_KNOWLEDGE_BASE,
        index_version: str = LEGACY_INDEX_VERSION,
        limit: int = 250,
    ) -> list[tuple[Chunk, float]]:
        """在 Qdrant 内基于已授权 (document_id, version) 集合做检索前过滤（Pre-filtering）并返回余弦相似度命中。"""
        if not keys or not query_vector:
            return []
        col = self._collection_name(len(query_vector))
        try:
            if not self._collection_exists(col):
                return []
            doc_keys = sorted(_doc_key(doc_id, ver) for doc_id, ver in keys)
            must: list[models.Condition] = [
                models.FieldCondition(key="org_id", match=models.MatchValue(value=org_id)),
                models.FieldCondition(key="doc_key", match=models.MatchAny(any=doc_keys)),
            ]
            if index_version == LEGACY_INDEX_VERSION:
                must.append(models.FieldCondition(key="legacy", match=models.MatchValue(value=True)))
            else:
                must.extend([
                    models.FieldCondition(key="knowledge_base_id", match=models.MatchValue(value=knowledge_base_id)),
                    models.FieldCondition(key="index_version", match=models.MatchValue(value=index_version)),
                ])
            response = self.client.query_points(
                collection_name=col,
                query=[float(x) for x in query_vector],
                query_filter=models.Filter(must=must),
                limit=max(1, int(limit)),
                with_payload=True,
            )
        except Exception as exc:
            raise RagUnavailable("Qdrant 向量检索失败，请稍后重试。") from exc

        hits: list[tuple[Chunk, float]] = []
        for point in response.points:
            payload = point.payload or {}
            score = max(-1.0, min(1.0, float(point.score)))
            hits.append((_chunk_from_payload(org_id, payload), score))
        return hits

    def count_qdrant_points(self, org_id: str | None = None, *, knowledge_base_id: str | None = None) -> int:
        """统计当前 Qdrant 各 Collection 中符合过滤条件的点位数，便于运维诊断与单测校验。"""
        must: list[models.Condition] = []
        if org_id is not None:
            must.append(models.FieldCondition(key="org_id", match=models.MatchValue(value=org_id)))
        if knowledge_base_id is not None:
            must.append(
                models.FieldCondition(key="knowledge_base_id", match=models.MatchValue(value=knowledge_base_id))
            )
        q_filter = models.Filter(must=must) if must else None
        total = 0
        for col in self._existing_collections():
            total += int(self.client.count(collection_name=col, count_filter=q_filter, exact=True).count)
        return total

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self.client.close()
            except Exception:
                pass
            try:
                self._meta.close()
            except Exception:
                pass

    def __getattr__(self, name: str) -> Any:
        return getattr(self._meta, name)
