from __future__ import annotations

import json
import sqlite3
from typing import TYPE_CHECKING

import casbin

from app.api.errors import ApiProblem
from app.contracts.rag_workspace import DocumentAccessLevel, LibraryDocument

if TYPE_CHECKING:
    from app.auth.sessions import Principal

ACCESS_LEVEL_RANK: dict[str, int] = {
    "standard": 1,
    "internal": 2,
    "confidential": 3,
}

_CASBIN_MODEL_CONF = """
[request_definition]
r = sub, dom, obj, act, level

[policy_definition]
p = sub, dom, obj, act, max_level

[role_definition]
g = _, _, _

[policy_effect]
e = some(where (p.eft == allow))

[matchers]
m = g(r.sub, p.sub, r.dom) && r.dom == p.dom && r.obj == p.obj && r.act == p.act && clearanceAllow(r.level, p.max_level)
""".strip()


def normalize_access_level(value: str | None) -> DocumentAccessLevel:
    if value in ACCESS_LEVEL_RANK:
        return value  # type: ignore[return-value]
    return "standard"


def parse_roles_json(raw_json: str | None) -> tuple[str, ...]:
    if not raw_json:
        return ()
    try:
        parsed = json.loads(raw_json)
    except ValueError:
        return ()
    if not isinstance(parsed, list):
        return ()
    return tuple(dict.fromkeys(str(item).strip() for item in parsed if str(item).strip()))


def _clearance_allow(required_level: str, granted_max_level: str) -> bool:
    return ACCESS_LEVEL_RANK.get(granted_max_level, 1) >= ACCESS_LEVEL_RANK.get(required_level, 1)


def _new_enforcer() -> casbin.Enforcer:
    model = casbin.Model()
    model.load_model_from_text(_CASBIN_MODEL_CONF)
    enforcer = casbin.Enforcer(model)
    enforcer.add_function("clearanceAllow", _clearance_allow)
    return enforcer


def _build_org_rule_rows(connection: sqlite3.Connection, org_id: str) -> list[tuple[str, str, str, str, str, str]]:
    """从关系表汇总生成组织的 Casbin RBAC/ABAC 规则行（纯读查询）。"""
    rows: list[tuple[str, str, str, str, str, str]] = []

    # 1. 用户 -> 销售角色映射 g(user:uid, role:role_key, org_id)
    user_roles = connection.execute(
        "SELECT user_id, role_key FROM account_sales_roles WHERE org_id = ? ORDER BY user_id, role_key",
        (org_id,),
    ).fetchall()
    for ur in user_roles:
        rows.append(("g", f"user:{ur['user_id']}", f"role:{ur['role_key']}", org_id, "", ""))

    # 2. 销售角色最高密级 p(role:role_key, org_id, clearance, read, max_access_level)
    role_rows = connection.execute(
        "SELECT role_key, max_access_level FROM sales_roles WHERE org_id = ? ORDER BY role_key",
        (org_id,),
    ).fetchall()
    for rr in role_rows:
        lvl = normalize_access_level(rr["max_access_level"])
        rows.append(("p", f"role:{rr['role_key']}", org_id, "clearance", "read", lvl))

    # 3. 知识库角色授权 p(role:role_key, org_id, kb:<kb_id>, read, confidential)
    kb_grants = connection.execute(
        """SELECT knowledge_base_id, subject_id
        FROM library_kb_grants
        WHERE org_id = ? AND subject_type = 'group'
        ORDER BY knowledge_base_id, subject_id""",
        (org_id,),
    ).fetchall()
    for kg in kb_grants:
        rows.append(("p", f"role:{kg['subject_id']}", org_id, f"kb:{kg['knowledge_base_id']}", "read", "confidential"))

    # 4. 受限文件夹角色授权 p(role:role_key, org_id, folder:<folder_id>, read, confidential)
    folder_rows = connection.execute(
        """SELECT folder_id, allowed_roles_json
        FROM library_folders
        WHERE org_id = ? AND access_policy = 'restricted'
        ORDER BY folder_id""",
        (org_id,),
    ).fetchall()
    for fr in folder_rows:
        for role_key in parse_roles_json(fr["allowed_roles_json"]):
            rows.append(("p", f"role:{role_key}", org_id, f"folder:{fr['folder_id']}", "read", "confidential"))

    # 5. 文档专属角色白名单 p(role:role_key, org_id, doc:<doc_id>, read, confidential)
    doc_rows = connection.execute(
        """SELECT document_id, allowed_roles_json
        FROM library_document_acl
        WHERE org_id = ?
        ORDER BY document_id""",
        (org_id,),
    ).fetchall()
    for dr in doc_rows:
        for role_key in parse_roles_json(dr["allowed_roles_json"]):
            rows.append(("p", f"role:{role_key}", org_id, f"doc:{dr['document_id']}", "read", "confidential"))

    return list(dict.fromkeys(rows))


def sync_org_casbin_rules(connection: sqlite3.Connection, org_id: str) -> None:
    """在写事务内同步最新 RBAC/ABAC 规则至持久化 casbin_rules 表。"""
    rules = _build_org_rule_rows(connection, org_id)
    connection.execute("DELETE FROM casbin_rules WHERE org_id = ?", (org_id,))
    if rules:
        connection.executemany(
            """INSERT INTO casbin_rules (org_id, ptype, v0, v1, v2, v3, v4)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT DO NOTHING""",
            [(org_id, ptype, v0, v1, v2, v3, v4) for ptype, v0, v1, v2, v3, v4 in rules],
        )


def build_org_enforcer(connection: sqlite3.Connection, org_id: str, *, actor: Principal | None = None) -> casbin.Enforcer:
    """构建当前组织的 PyCasbin Enforcer，加载持久化或实时规则并补充用户直赋密级。"""
    enforcer = _new_enforcer()
    persisted = connection.execute(
        "SELECT ptype, v0, v1, v2, v3, v4 FROM casbin_rules WHERE org_id = ? ORDER BY id",
        (org_id,),
    ).fetchall()
    if persisted:
        raw_rules = [(r["ptype"], r["v0"], r["v1"], r["v2"], r["v3"], r["v4"]) for r in persisted]
    else:
        raw_rules = _build_org_rule_rows(connection, org_id)

    for ptype, v0, v1, v2, v3, v4 in raw_rules:
        if ptype == "p":
            enforcer.add_policy(v0, v1, v2, v3, v4)
        elif ptype == "g":
            enforcer.add_grouping_policy(v0, v1, v2)

    if actor is not None:
        sub = f"user:{actor.user_id}"
        for grp in actor.groups:
            enforcer.add_grouping_policy(sub, f"role:{grp}", org_id)
        if not actor.sales_roles:
            enforcer.add_policy(sub, org_id, "clearance", "read", normalize_access_level(actor.max_access_level))
    return enforcer


def effective_max_access_level(connection: sqlite3.Connection, actor: Principal) -> DocumentAccessLevel:
    if actor.allows("workspace:manage"):
        return "confidential"
    if not actor.sales_roles:
        return normalize_access_level(actor.max_access_level)
    placeholders = ", ".join("?" for _ in actor.sales_roles)
    rows = connection.execute(
        f"""SELECT max_access_level FROM sales_roles
        WHERE org_id = ? AND role_key IN ({placeholders})""",
        (actor.org_id, *actor.sales_roles),
    ).fetchall()
    best_rank = 1
    best_level: DocumentAccessLevel = "standard"
    for row in rows:
        lvl = normalize_access_level(row["max_access_level"])
        rank = ACCESS_LEVEL_RANK[lvl]
        if rank > best_rank:
            best_rank = rank
            best_level = lvl
    return best_level


def _load_folder_map(connection: sqlite3.Connection, org_id: str) -> dict[str, tuple[str | None, str, tuple[str, ...]]]:
    rows = connection.execute(
        "SELECT folder_id, parent_id, access_policy, allowed_roles_json FROM library_folders WHERE org_id = ?",
        (org_id,),
    ).fetchall()
    return {
        row["folder_id"]: (
            row["parent_id"],
            "restricted" if row["access_policy"] == "restricted" else "inherit",
            parse_roles_json(row["allowed_roles_json"]),
        )
        for row in rows
    }


def can_access_folder(
    connection: sqlite3.Connection,
    actor: Principal,
    folder_id: str | None,
    *,
    enforcer: casbin.Enforcer | None = None,
    folder_map: dict[str, tuple[str | None, str, tuple[str, ...]]] | None = None,
) -> bool:
    """校验文件夹及全部上级父目录的级联权限。"""
    if folder_id is None or actor.allows("workspace:manage"):
        return True
    folders = folder_map if folder_map is not None else _load_folder_map(connection, actor.org_id)
    active_enforcer = enforcer if enforcer is not None else build_org_enforcer(connection, actor.org_id, actor=actor)
    sub = f"user:{actor.user_id}"
    current_id: str | None = folder_id
    visited: set[str] = set()
    while current_id is not None:
        if current_id in visited:
            return False
        visited.add(current_id)
        entry = folders.get(current_id)
        if entry is None:
            return False
        parent_id, policy, _ = entry
        if policy == "restricted":
            if not active_enforcer.enforce(sub, actor.org_id, f"folder:{current_id}", "read", "standard"):
                return False
        current_id = parent_id
    return True


def _load_doc_acl_map(connection: sqlite3.Connection, org_id: str) -> dict[str, tuple[DocumentAccessLevel, tuple[str, ...]]]:
    rows = connection.execute(
        "SELECT document_id, access_level, allowed_roles_json FROM library_document_acl WHERE org_id = ?",
        (org_id,),
    ).fetchall()
    return {
        row["document_id"]: (normalize_access_level(row["access_level"]), parse_roles_json(row["allowed_roles_json"]))
        for row in rows
    }


def _load_doc_folder_map(connection: sqlite3.Connection, org_id: str) -> dict[str, str | None]:
    rows = connection.execute(
        "SELECT document_id, folder_id FROM library_document_locations WHERE org_id = ?",
        (org_id,),
    ).fetchall()
    return {row["document_id"]: row["folder_id"] for row in rows}


def can_access_document_id(
    connection: sqlite3.Connection,
    actor: Principal,
    document_id: str,
    *,
    enforcer: casbin.Enforcer | None = None,
    folder_map: dict[str, tuple[str | None, str, tuple[str, ...]]] | None = None,
    doc_folder_id: str | None = None,
    doc_access_level: str | None = None,
    doc_allowed_roles: tuple[str, ...] | None = None,
) -> bool:
    """结合 PyCasbin 执行文件夹树级联、文档密级 ABAC 及专属角色白名单核验。"""
    if actor.allows("workspace:manage"):
        return True
    active_enforcer = enforcer if enforcer is not None else build_org_enforcer(connection, actor.org_id, actor=actor)
    if doc_folder_id is None:
        loc_row = connection.execute(
            "SELECT folder_id FROM library_document_locations WHERE org_id = ? AND document_id = ?",
            (actor.org_id, document_id),
        ).fetchone()
        doc_folder_id = loc_row["folder_id"] if loc_row else None
    if doc_folder_id is not None and not can_access_folder(
        connection, actor, doc_folder_id, enforcer=active_enforcer, folder_map=folder_map,
    ):
        return False

    if doc_access_level is None or doc_allowed_roles is None:
        acl_row = connection.execute(
            "SELECT access_level, allowed_roles_json FROM library_document_acl WHERE org_id = ? AND document_id = ?",
            (actor.org_id, document_id),
        ).fetchone()
        resolved_level = normalize_access_level(acl_row["access_level"] if acl_row else "standard")
        resolved_roles = parse_roles_json(acl_row["allowed_roles_json"] if acl_row else None)
    else:
        resolved_level = normalize_access_level(doc_access_level)
        resolved_roles = doc_allowed_roles

    sub = f"user:{actor.user_id}"
    if not active_enforcer.enforce(sub, actor.org_id, "clearance", "read", resolved_level):
        return False

    if resolved_roles:
        if not active_enforcer.enforce(sub, actor.org_id, f"doc:{document_id}", "read", "standard"):
            return False
    return True


def require_document_access(connection: sqlite3.Connection, actor: Principal, document_id: str) -> None:
    if not can_access_document_id(connection, actor, document_id):
        raise ApiProblem(404, "document_not_found", "找不到可访问的资料版本。")


def authorized_published_documents(
    connection: sqlite3.Connection,
    actor: Principal,
    *,
    base_id: str | None = None,
    allowed_bases: set[str] | None = None,
) -> tuple[LibraryDocument, ...]:
    """返回经过知识库、文件夹继承与文档密级/白名单三重 PyCasbin 过滤后的已发布资料清单。"""
    from app.infrastructure.library import document_view, published_documents

    raw_docs = published_documents(connection, actor.org_id, base_id=base_id, allowed_bases=allowed_bases)
    if not raw_docs:
        return ()

    doc_acl = _load_doc_acl_map(connection, actor.org_id)
    if actor.allows("workspace:manage"):
        enriched: list[LibraryDocument] = []
        for doc in raw_docs:
            lvl, roles = doc_acl.get(doc.document_id, ("standard", ()))
            if lvl != doc.access_level or roles != doc.allowed_roles:
                enriched.append(doc.model_copy(update={"access_level": lvl, "allowed_roles": roles}))
            else:
                enriched.append(doc)
        return tuple(enriched)

    enforcer = build_org_enforcer(connection, actor.org_id, actor=actor)
    folder_map = _load_folder_map(connection, actor.org_id)
    doc_folders = _load_doc_folder_map(connection, actor.org_id)

    authorized: list[LibraryDocument] = []
    for doc in raw_docs:
        lvl, roles = doc_acl.get(doc.document_id, ("standard", ()))
        if can_access_document_id(
            connection,
            actor,
            doc.document_id,
            enforcer=enforcer,
            folder_map=folder_map,
            doc_folder_id=doc_folders.get(doc.document_id),
            doc_access_level=lvl,
            doc_allowed_roles=roles,
        ):
            if lvl != doc.access_level or roles != doc.allowed_roles:
                authorized.append(doc.model_copy(update={"access_level": lvl, "allowed_roles": roles}))
            else:
                authorized.append(doc)
    return tuple(authorized)
