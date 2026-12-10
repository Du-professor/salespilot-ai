import json
import sqlite3
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.errors import ApiProblem
from app.api.knowledge_bases import DEFAULT_BASE_ID, DEFAULT_BASE_NAME, ensure_default_kb_row, index_scope
from app.api.session import check_origin, require_permission, require_principal
from app.auth.kb_guard import normalize_access_level, sync_org_casbin_rules
from app.auth.sessions import Principal
from app.contracts.skills import (
    KnowledgeBasePolicySummary, RoleKey, SalesRoleCreateInput, SalesRoleListResponse,
    SalesRolePermissions, SalesRoleUpdateInput, SalesRoleView,
)
from app.infrastructure.sqlite import record_audit

router = APIRouter(prefix="/sales-roles", tags=["sales-roles"])
Actor = Annotated[Principal, Depends(require_principal)]


def _parse_permissions(raw_json: str | None) -> SalesRolePermissions:
    if not raw_json:
        return SalesRolePermissions()
    try:
        parsed = json.loads(raw_json)
    except ValueError:
        return SalesRolePermissions()
    if not isinstance(parsed, dict):
        return SalesRolePermissions()
    return SalesRolePermissions.model_validate(parsed)


def _list_kb_summaries(connection: sqlite3.Connection, org_id: str) -> tuple[KnowledgeBasePolicySummary, ...]:
    default_scope = index_scope(connection, org_id, DEFAULT_BASE_ID)
    items = [
        KnowledgeBasePolicySummary(
            knowledge_base_id=DEFAULT_BASE_ID,
            name=str(default_scope.get("name") or DEFAULT_BASE_NAME),
            access_policy="restricted" if default_scope.get("access_policy") == "restricted" else "org_published",
        )
    ]
    rows = connection.execute(
        """SELECT knowledge_base_id, name, access_policy
        FROM library_knowledge_bases
        WHERE org_id = ? AND knowledge_base_id != ?
        ORDER BY created_at DESC, knowledge_base_id""",
        (org_id, DEFAULT_BASE_ID),
    ).fetchall()
    for row in rows:
        items.append(
            KnowledgeBasePolicySummary(
                knowledge_base_id=row["knowledge_base_id"],
                name=row["name"],
                access_policy="restricted" if row["access_policy"] == "restricted" else "org_published",
            )
        )
    return tuple(items)


def _validate_kb_ids(
    connection: sqlite3.Connection,
    org_id: str,
    knowledge_base_ids: tuple[str, ...],
) -> tuple[str, ...]:
    deduped = tuple(dict.fromkeys(knowledge_base_ids))
    if not deduped:
        return ()
    known = {item.knowledge_base_id for item in _list_kb_summaries(connection, org_id)}
    missing = [kb_id for kb_id in deduped if kb_id not in known]
    if missing:
        raise ApiProblem(422, "invalid_knowledge_base_id", f"找不到指定的知识库：{', '.join(missing)}")
    return deduped


def _sync_role_kb_grants(
    connection: sqlite3.Connection,
    *,
    org_id: str,
    role_key: str,
    knowledge_base_ids: tuple[str, ...],
    now_iso: str,
) -> None:
    if DEFAULT_BASE_ID in knowledge_base_ids:
        ensure_default_kb_row(connection, org_id, now_iso)
    connection.execute(
        """DELETE FROM library_kb_grants
        WHERE org_id = ? AND subject_type = 'group' AND subject_id = ?""",
        (org_id, role_key),
    )
    if knowledge_base_ids:
        connection.executemany(
            """INSERT INTO library_kb_grants (org_id, knowledge_base_id, subject_type, subject_id, created_at)
            VALUES (?, ?, 'group', ?, ?)""",
            [(org_id, kb_id, role_key, now_iso) for kb_id in knowledge_base_ids],
        )


def _role_view(connection: sqlite3.Connection, org_id: str, row: sqlite3.Row) -> SalesRoleView:
    role_key = row["role_key"]
    kb_rows = connection.execute(
        """SELECT knowledge_base_id FROM library_kb_grants
        WHERE org_id = ? AND subject_type = 'group' AND subject_id = ?
        ORDER BY knowledge_base_id""",
        (org_id, role_key),
    ).fetchall()
    member_row = connection.execute(
        """SELECT COUNT(*) AS cnt FROM account_sales_roles
        WHERE org_id = ? AND role_key = ?""",
        (org_id, role_key),
    ).fetchone()
    return SalesRoleView(
        role_key=role_key,
        name_zh=row["name_zh"],
        name_en=row["name_en"],
        description=row["description"],
        permissions=_parse_permissions(row["permissions_json"]),
        knowledge_base_ids=tuple(item["knowledge_base_id"] for item in kb_rows),
        max_access_level=normalize_access_level(row["max_access_level"] if "max_access_level" in row.keys() else "standard"),
        member_count=int(member_row["cnt"]) if member_row else 0,
        updated_at=row["updated_at"],
    )


@router.get("", response_model=SalesRoleListResponse)
def list_sales_roles(request: Request, actor: Actor) -> SalesRoleListResponse:
    """列出组织内的销售业务角色及知识库可见范围配置（仅管理员可用）。"""
    require_permission(actor, "workspace:manage")
    with request.app.state.database.connect() as connection:
        rows = connection.execute(
            """SELECT role_key, name_zh, name_en, description, permissions_json, max_access_level, updated_at
            FROM sales_roles
            WHERE org_id = ?
            ORDER BY created_at ASC, role_key ASC""",
            (actor.org_id,),
        ).fetchall()
        roles = tuple(_role_view(connection, actor.org_id, row) for row in rows)
        kbs = _list_kb_summaries(connection, actor.org_id)
    return SalesRoleListResponse(roles=roles, knowledge_bases=kbs)


@router.post("", response_model=SalesRoleView, status_code=201, dependencies=[Depends(check_origin)])
def create_sales_role(body: SalesRoleCreateInput, request: Request, actor: Actor) -> SalesRoleView:
    """新建销售业务角色并原子同步其知识库授权范围（仅管理员可用）。"""
    require_permission(actor, "workspace:manage")
    now_iso = datetime.now(UTC).isoformat()
    name_zh = body.name_zh.strip()
    name_en = body.name_en.strip()
    if not name_zh or not name_en:
        raise ApiProblem(422, "invalid_sales_role", "请完整填写角色的中英文名称。")
    permissions_json = body.permissions.model_dump_json()

    with request.app.state.database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        exists = connection.execute(
            "SELECT 1 FROM sales_roles WHERE org_id = ? AND role_key = ?",
            (actor.org_id, body.role_key),
        ).fetchone()
        if exists is not None:
            raise ApiProblem(409, "sales_role_exists", "该销售业务角色标识已存在。")
        kb_ids = _validate_kb_ids(connection, actor.org_id, body.knowledge_base_ids)
        connection.execute(
            """INSERT INTO sales_roles
            (org_id, role_key, name_zh, name_en, description, permissions_json, max_access_level, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (actor.org_id, body.role_key, name_zh, name_en, body.description.strip(), permissions_json, body.max_access_level, now_iso, now_iso),
        )
        _sync_role_kb_grants(
            connection,
            org_id=actor.org_id,
            role_key=body.role_key,
            knowledge_base_ids=kb_ids,
            now_iso=now_iso,
        )
        sync_org_casbin_rules(connection, actor.org_id)
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="sales_role_created",
            object_id=body.role_key,
            request_id=request.state.request_id,
            versions_json=json.dumps({"knowledge_base_ids": list(kb_ids), "max_access_level": body.max_access_level}),
        )
        created = connection.execute(
            """SELECT role_key, name_zh, name_en, description, permissions_json, max_access_level, updated_at
            FROM sales_roles WHERE org_id = ? AND role_key = ?""",
            (actor.org_id, body.role_key),
        ).fetchone()
        return _role_view(connection, actor.org_id, created)


@router.put("/{role_key}", response_model=SalesRoleView, dependencies=[Depends(check_origin)])
def update_sales_role(role_key: RoleKey, body: SalesRoleUpdateInput, request: Request, actor: Actor) -> SalesRoleView:
    """更新销售业务角色的功能权限与知识库数据范围（仅管理员可用）。"""
    require_permission(actor, "workspace:manage")
    now_iso = datetime.now(UTC).isoformat()
    name_zh = body.name_zh.strip()
    name_en = body.name_en.strip()
    if not name_zh or not name_en:
        raise ApiProblem(422, "invalid_sales_role", "请完整填写角色的中英文名称。")
    permissions_json = body.permissions.model_dump_json()

    with request.app.state.database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        exists = connection.execute(
            "SELECT 1 FROM sales_roles WHERE org_id = ? AND role_key = ?",
            (actor.org_id, role_key),
        ).fetchone()
        if exists is None:
            raise ApiProblem(404, "sales_role_not_found", "未找到该销售业务角色。")
        kb_ids = _validate_kb_ids(connection, actor.org_id, body.knowledge_base_ids)
        connection.execute(
            """UPDATE sales_roles
            SET name_zh = ?, name_en = ?, description = ?, permissions_json = ?, max_access_level = ?, updated_at = ?
            WHERE org_id = ? AND role_key = ?""",
            (name_zh, name_en, body.description.strip(), permissions_json, body.max_access_level, now_iso, actor.org_id, role_key),
        )
        _sync_role_kb_grants(
            connection,
            org_id=actor.org_id,
            role_key=role_key,
            knowledge_base_ids=kb_ids,
            now_iso=now_iso,
        )
        sync_org_casbin_rules(connection, actor.org_id)
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="sales_role_updated",
            object_id=role_key,
            request_id=request.state.request_id,
            versions_json=json.dumps({"knowledge_base_ids": list(kb_ids), "max_access_level": body.max_access_level}),
        )
        updated = connection.execute(
            """SELECT role_key, name_zh, name_en, description, permissions_json, max_access_level, updated_at
            FROM sales_roles WHERE org_id = ? AND role_key = ?""",
            (actor.org_id, role_key),
        ).fetchone()
        return _role_view(connection, actor.org_id, updated)


@router.delete("/{role_key}", status_code=204, dependencies=[Depends(check_origin)])
def delete_sales_role(role_key: RoleKey, request: Request, actor: Actor) -> Response:
    """删除指定销售业务角色并清理其账号绑定和知识库授权记录（仅管理员可用）。"""
    require_permission(actor, "workspace:manage")
    with request.app.state.database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        deleted = connection.execute(
            "DELETE FROM sales_roles WHERE org_id = ? AND role_key = ?",
            (actor.org_id, role_key),
        ).rowcount
        if not deleted:
            raise ApiProblem(404, "sales_role_not_found", "未找到该销售业务角色。")
        connection.execute(
            """DELETE FROM library_kb_grants
            WHERE org_id = ? AND subject_type = 'group' AND subject_id = ?""",
            (actor.org_id, role_key),
        )
        sync_org_casbin_rules(connection, actor.org_id)
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="sales_role_deleted",
            object_id=role_key,
            request_id=request.state.request_id,
        )
    return Response(status_code=204)
