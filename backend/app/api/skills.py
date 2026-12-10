from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.session import check_origin, require_permission, require_principal
from app.auth.sessions import Principal
from app.contracts.common import Identifier
from app.contracts.skills import (
    AvailableSkillListResponse,
    McpServerCreateInput,
    McpServerListResponse,
    McpServerUpdateInput,
    McpServerView,
    SkillActivateVersionInput,
    SkillAdminListResponse,
    SkillCreateInput,
    SkillCreateVersionInput,
    SkillDetailResponse,
    SkillGovernanceUpdateInput,
    SkillMarkdownImportInput,
)
from app.mcp_skills.gateway import McpSkillRepository

skills_router = APIRouter(prefix="/skills", tags=["skills"])
mcp_router = APIRouter(prefix="/mcp-servers", tags=["mcp-servers"])
Actor = Annotated[Principal, Depends(require_principal)]
Origin = [Depends(check_origin)]


def _repo(request: Request) -> McpSkillRepository:
    return request.app.state.mcp_skills


@skills_router.get("/available", response_model=AvailableSkillListResponse)
def list_available_skills(request: Request, actor: Actor) -> AvailableSkillListResponse:
    """列出当前用户已上架且按销售角色有权使用的技能命令清单。"""
    require_permission(actor, "selection:run")
    items = _repo(request).list_available_skills(actor)
    return AvailableSkillListResponse(skills=tuple(items))


@skills_router.get("", response_model=SkillAdminListResponse)
def list_admin_skills(request: Request, actor: Actor) -> SkillAdminListResponse:
    """管理员查看网关状态、全部技能仓库、可用销售角色及已接入 MCP 服务。"""
    require_permission(actor, "workspace:manage")
    repo = _repo(request)
    skills, roles, servers = repo.list_admin_catalog(actor)
    return SkillAdminListResponse(
        gateway=repo.gateway_status(),
        skills=tuple(skills),
        roles=tuple(roles),
        servers=tuple(servers),
    )


@skills_router.post("", response_model=SkillDetailResponse, status_code=201, dependencies=Origin)
def create_skill(body: SkillCreateInput, request: Request, actor: Actor) -> SkillDetailResponse:
    require_permission(actor, "workspace:manage")
    return _repo(request).create_skill(actor, request.state.request_id, body)


@skills_router.post("/import-md", response_model=SkillDetailResponse, status_code=201, dependencies=Origin)
def import_skill_markdown(
    body: SkillMarkdownImportInput,
    request: Request,
    actor: Actor,
) -> SkillDetailResponse:
    require_permission(actor, "workspace:manage")
    return _repo(request).import_skill_markdown(actor, request.state.request_id, body)


@skills_router.post("/sync-catalog", response_model=SkillAdminListResponse, dependencies=Origin)
def sync_builtin_catalog(request: Request, actor: Actor) -> SkillAdminListResponse:
    require_permission(actor, "workspace:manage")
    repo = _repo(request)
    repo.sync_builtin_catalog(actor, request.state.request_id)
    skills, roles, servers = repo.list_admin_catalog(actor)
    return SkillAdminListResponse(
        gateway=repo.gateway_status(),
        skills=tuple(skills),
        roles=tuple(roles),
        servers=tuple(servers),
    )


@skills_router.get("/{skill_id}", response_model=SkillDetailResponse)
def get_skill_detail(skill_id: Identifier, request: Request, actor: Actor) -> SkillDetailResponse:
    require_permission(actor, "workspace:manage")
    return _repo(request).get_skill_detail(actor.org_id, skill_id)


@skills_router.patch("/{skill_id}", response_model=SkillDetailResponse, dependencies=Origin)
def update_skill_governance(
    skill_id: Identifier,
    body: SkillGovernanceUpdateInput,
    request: Request,
    actor: Actor,
) -> SkillDetailResponse:
    require_permission(actor, "workspace:manage")
    return _repo(request).update_governance(actor, request.state.request_id, skill_id, body)


@skills_router.post("/{skill_id}/versions", response_model=SkillDetailResponse, status_code=201, dependencies=Origin)
def create_skill_version(
    skill_id: Identifier,
    body: SkillCreateVersionInput,
    request: Request,
    actor: Actor,
) -> SkillDetailResponse:
    require_permission(actor, "workspace:manage")
    return _repo(request).create_version(actor, request.state.request_id, skill_id, body)


@skills_router.post("/{skill_id}/activate-version", response_model=SkillDetailResponse, dependencies=Origin)
def activate_skill_version(
    skill_id: Identifier,
    body: SkillActivateVersionInput,
    request: Request,
    actor: Actor,
) -> SkillDetailResponse:
    require_permission(actor, "workspace:manage")
    return _repo(request).activate_version(actor, request.state.request_id, skill_id, body)


@skills_router.delete("/{skill_id}", status_code=204, dependencies=Origin)
def delete_skill(skill_id: Identifier, request: Request, actor: Actor) -> Response:
    require_permission(actor, "workspace:manage")
    _repo(request).delete_skill(actor, request.state.request_id, skill_id)
    return Response(status_code=204)


@mcp_router.get("", response_model=McpServerListResponse)
def list_mcp_servers(request: Request, actor: Actor) -> McpServerListResponse:
    require_permission(actor, "workspace:manage")
    repo = _repo(request)
    return McpServerListResponse(
        gateway=repo.gateway_status(),
        servers=tuple(repo.list_mcp_servers(actor.org_id)),
    )


@mcp_router.post("", response_model=McpServerView, status_code=201, dependencies=Origin)
def create_mcp_server(body: McpServerCreateInput, request: Request, actor: Actor) -> McpServerView:
    require_permission(actor, "workspace:manage")
    return _repo(request).create_mcp_server(actor, request.state.request_id, body)


@mcp_router.put("/{server_id}", response_model=McpServerView, dependencies=Origin)
def update_mcp_server(
    server_id: Identifier,
    body: McpServerUpdateInput,
    request: Request,
    actor: Actor,
) -> McpServerView:
    require_permission(actor, "workspace:manage")
    return _repo(request).update_mcp_server(actor, request.state.request_id, server_id, body)


@mcp_router.post("/{server_id}/sync", response_model=McpServerView, dependencies=Origin)
def sync_mcp_server(server_id: Identifier, request: Request, actor: Actor) -> McpServerView:
    require_permission(actor, "workspace:manage")
    return _repo(request).sync_mcp_server(actor, request.state.request_id, server_id)


@mcp_router.delete("/{server_id}", status_code=204, dependencies=Origin)
def delete_mcp_server(server_id: Identifier, request: Request, actor: Actor) -> Response:
    require_permission(actor, "workspace:manage")
    _repo(request).delete_mcp_server(actor, request.state.request_id, server_id)
    return Response(status_code=204)
