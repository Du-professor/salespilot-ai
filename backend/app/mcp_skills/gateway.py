from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from uuid import uuid4

import httpx
from pydantic import SecretStr

from app.api.errors import ApiProblem
from app.auth.sessions import Principal
from app.contracts.skills import (
    AvailableSkillView,
    GatewayStatusView,
    McpServerCreateInput,
    McpServerUpdateInput,
    McpServerView,
    McpToolCallResult,
    McpToolDescriptor,
    SalesRolePermissions,
    SalesRoleView,
    SkillActivateVersionInput,
    SkillAdminView,
    SkillCreateInput,
    SkillCreateVersionInput,
    SkillDetailResponse,
    SkillGovernanceUpdateInput,
    SkillMarkdownImportInput,
    SkillMcpToolBinding,
    SkillOutputFormat,
    SkillStatus,
    SkillVersionSpecInput,
    SkillVersionView,
)
from app.infrastructure.sqlite import Database, record_audit

from .catalog_loader import ensure_org_builtin_skills, parse_skill_markdown, render_skill_markdown
from .security import McpSecretCipher, validate_auth_header_name, validate_mcp_endpoint_url, verify_resolved_host_safe

_MAX_TOOL_RESULT_CHARS = 16384
_SLASH_CMD_RE = re.compile(r"^/([a-z][a-z0-9-]{1,39})(?:\s+([\s\S]*))?$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ResolvedSkillTurn:
    skill_id: str
    slug: str
    command: str
    version: int
    name_zh: str
    name_en: str
    prompt_template_zh: str
    prompt_template_en: str
    output_format: SkillOutputFormat
    bound_mcp_tools: tuple[SkillMcpToolBinding, ...]
    cleaned_query: str


def _decode_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except ValueError:
        return []


def _parse_jsonrpc_payload(response: httpx.Response) -> dict[str, Any]:
    """同时兼容 JSON-RPC application/json 与 text/event-stream (SSE) 响应体。"""
    content_type = response.headers.get("content-type", "").lower()
    text = response.text.strip()
    if "text/event-stream" in content_type or text.startswith("data:"):
        last_obj: dict[str, Any] | None = None
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped.startswith("data:"):
                continue
            payload = stripped[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                parsed = json.loads(payload)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                last_obj = parsed
        if last_obj is None:
            raise ValueError("Empty SSE JSON-RPC payload")
        return last_obj
    parsed = response.json()
    if not isinstance(parsed, dict):
        raise ValueError("JSON-RPC payload must be an object")
    return parsed


def _build_mcp_headers(auth_type: str, auth_header_name: str, secret: str | None) -> dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if secret:
        if auth_type == "bearer":
            headers["Authorization"] = f"Bearer {secret}"
        elif auth_type == "api_key_header":
            headers[auth_header_name or "X-API-Key"] = secret
    return headers


def _parse_tools_list(raw_tools: list[Any]) -> tuple[McpToolDescriptor, ...]:
    descriptors: list[McpToolDescriptor] = []
    for item in raw_tools:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        annotations = item.get("annotations") if isinstance(item.get("annotations"), dict) else {}
        if "readOnlyHint" in annotations:
            read_only = bool(annotations.get("readOnlyHint", True))
        else:
            read_only = bool(item.get("read_only", True))
        if isinstance(item.get("inputSchema"), dict):
            schema = item["inputSchema"]
        elif isinstance(item.get("input_schema"), dict):
            schema = item["input_schema"]
        else:
            schema = {}
        descriptors.append(
            McpToolDescriptor(
                name=name[:128],
                description=str(item.get("description") or "")[:400],
                input_schema=schema,
                read_only=read_only,
            )
        )
    return tuple(descriptors)


def _extract_tool_text(result: dict[str, Any]) -> str:
    content = result.get("content")
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
                elif "data" in block:
                    parts.append(json.dumps(block, ensure_ascii=False))
        joined = "\n".join(parts)
        return joined[:_MAX_TOOL_RESULT_CHARS]
    return json.dumps(result, ensure_ascii=False)[:_MAX_TOOL_RESULT_CHARS]


class SkillGatewayPort(Protocol):
    driver_name: Literal["embedded", "context_forge"]

    def health_check(self) -> tuple[bool, str]: ...

    def list_server_tools(
        self,
        *,
        server_id: str,
        name: str,
        endpoint_url: str,
        transport: str,
        auth_type: str,
        auth_header_name: str,
        secret: str | None,
        gateway_ref: str | None = None,
    ) -> tuple[tuple[McpToolDescriptor, ...], str | None]: ...

    def call_tool(
        self,
        *,
        server_id: str,
        endpoint_url: str,
        auth_type: str,
        auth_header_name: str,
        secret: str | None,
        tool_name: str,
        arguments: dict[str, Any],
        gateway_ref: str | None = None,
    ) -> McpToolCallResult: ...


class EmbeddedSqliteSkillAdapter:
    """本地/单机默认 MCP 网关适配器：直连受 SSRF 防护的 Streamable HTTP / SSE MCP 端点。"""

    driver_name: Literal["embedded", "context_forge"] = "embedded"

    def __init__(
        self,
        *,
        allowed_hosts: tuple[str, ...] = (),
        http_transport: httpx.BaseTransport | None = None,
        timeout: float = 8.0,
    ):
        self.allowed_hosts = allowed_hosts
        self.http_transport = http_transport
        self.timeout = timeout

    def health_check(self) -> tuple[bool, str]:
        return True, "嵌入式本地网关驱动运行正常（支持直连校验、工具同步与本地 SQLite 技能版本控制）。"

    def _guard_outbound(self, url: str) -> None:
        if self.http_transport is None:
            verify_resolved_host_safe(url, self.allowed_hosts)

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout, follow_redirects=False, transport=self.http_transport)

    def list_server_tools(
        self,
        *,
        server_id: str,
        name: str,
        endpoint_url: str,
        transport: str,
        auth_type: str,
        auth_header_name: str,
        secret: str | None,
        gateway_ref: str | None = None,
    ) -> tuple[tuple[McpToolDescriptor, ...], str | None]:
        self._guard_outbound(endpoint_url)
        headers = _build_mcp_headers(auth_type, auth_header_name, secret)
        with self._client() as client:
            init_resp = client.post(
                endpoint_url,
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "salespilot-ai", "version": "1.0.0"},
                    },
                },
            )
            session_id = init_resp.headers.get("mcp-session-id")
            if session_id:
                headers["Mcp-Session-Id"] = session_id
            tools_resp = client.post(
                endpoint_url,
                headers=headers,
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            )
            tools_resp.raise_for_status()
            payload = _parse_jsonrpc_payload(tools_resp)
            if "error" in payload and payload["error"]:
                err = payload["error"]
                raise RuntimeError(str(err.get("message") if isinstance(err, dict) else err))
            result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
            raw_tools = result.get("tools") if isinstance(result.get("tools"), list) else []
            return _parse_tools_list(raw_tools), gateway_ref

    def call_tool(
        self,
        *,
        server_id: str,
        endpoint_url: str,
        auth_type: str,
        auth_header_name: str,
        secret: str | None,
        tool_name: str,
        arguments: dict[str, Any],
        gateway_ref: str | None = None,
    ) -> McpToolCallResult:
        self._guard_outbound(endpoint_url)
        headers = _build_mcp_headers(auth_type, auth_header_name, secret)
        with self._client() as client:
            resp = client.post(
                endpoint_url,
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": arguments},
                },
            )
            resp.raise_for_status()
            payload = _parse_jsonrpc_payload(resp)
            if "error" in payload and payload["error"]:
                err = payload["error"]
                return McpToolCallResult(
                    server_id=server_id,
                    tool_name=tool_name,
                    content_text=str(err.get("message") if isinstance(err, dict) else err)[:1000],
                    is_error=True,
                )
            result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
            return McpToolCallResult(
                server_id=server_id,
                tool_name=tool_name,
                content_text=_extract_tool_text(result),
                is_error=bool(result.get("isError", False)),
            )


class ContextForgeHttpAdapter:
    """IBM/mcp-context-forge 网关适配器（默认对接容器化 :4444 REST + /rpc 接口）。"""

    driver_name: Literal["embedded", "context_forge"] = "context_forge"

    def __init__(
        self,
        *,
        gateway_url: str,
        gateway_token: str | None = None,
        http_transport: httpx.BaseTransport | None = None,
        timeout: float = 8.0,
    ):
        self.gateway_url = gateway_url.rstrip("/")
        self.gateway_token = gateway_token
        self.http_transport = http_transport
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.gateway_token:
            headers["Authorization"] = f"Bearer {self.gateway_token}"
        return headers

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout, follow_redirects=False, transport=self.http_transport)

    def health_check(self) -> tuple[bool, str]:
        try:
            with self._client() as client:
                resp = client.get(f"{self.gateway_url}/health", headers=self._headers())
            if resp.status_code < 400:
                return True, f"ContextForge 网关已连接（{self.gateway_url}）。"
            return False, f"ContextForge 网关返回状态码 HTTP {resp.status_code}。"
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            return False, f"ContextForge 网关不可达（{exc.__class__.__name__}）。"

    def list_server_tools(
        self,
        *,
        server_id: str,
        name: str,
        endpoint_url: str,
        transport: str,
        auth_type: str,
        auth_header_name: str,
        secret: str | None,
        gateway_ref: str | None = None,
    ) -> tuple[tuple[McpToolDescriptor, ...], str | None]:
        transport_name = "STREAMABLEHTTP" if transport == "streamable_http" else "SSE"
        upstream_headers: dict[str, str] = {}
        if secret:
            if auth_type == "bearer":
                upstream_headers["Authorization"] = f"Bearer {secret}"
            elif auth_type == "api_key_header":
                upstream_headers[auth_header_name or "X-API-Key"] = secret

        with self._client() as client:
            resolved_ref = gateway_ref
            if not resolved_ref:
                reg = client.post(
                    f"{self.gateway_url}/gateways",
                    headers=self._headers(),
                    json={
                        "name": f"{name}-{server_id[:8]}",
                        "url": endpoint_url,
                        "transport": transport_name,
                        "headers": upstream_headers,
                    },
                )
                if reg.status_code < 400:
                    data = reg.json()
                    if isinstance(data, dict) and data.get("id"):
                        resolved_ref = str(data["id"])
            tools_resp = client.get(f"{self.gateway_url}/tools", headers=self._headers())
            tools_resp.raise_for_status()
            tools_data = tools_resp.json()
            raw_items = tools_data if isinstance(tools_data, list) else tools_data.get("tools", [])
            if resolved_ref and isinstance(raw_items, list):
                filtered = [item for item in raw_items if not item.get("gatewayId") or str(item.get("gatewayId")) == resolved_ref]
                if filtered:
                    raw_items = filtered
            return _parse_tools_list(raw_items), resolved_ref

    def call_tool(
        self,
        *,
        server_id: str,
        endpoint_url: str,
        auth_type: str,
        auth_header_name: str,
        secret: str | None,
        tool_name: str,
        arguments: dict[str, Any],
        gateway_ref: str | None = None,
    ) -> McpToolCallResult:
        with self._client() as client:
            resp = client.post(
                f"{self.gateway_url}/rpc",
                headers=self._headers(),
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": arguments},
                },
            )
            resp.raise_for_status()
            payload = _parse_jsonrpc_payload(resp)
            if "error" in payload and payload["error"]:
                err = payload["error"]
                return McpToolCallResult(
                    server_id=server_id,
                    tool_name=tool_name,
                    content_text=str(err.get("message") if isinstance(err, dict) else err)[:1000],
                    is_error=True,
                )
            result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
            return McpToolCallResult(
                server_id=server_id,
                tool_name=tool_name,
                content_text=_extract_tool_text(result),
                is_error=bool(result.get("isError", False)),
            )


class McpSkillRepository:
    """统一管理 MCP 插件注册同步、双驱动工具调用、Skill 仓库及版本回滚。"""

    def __init__(
        self,
        database: Database,
        *,
        cipher: McpSecretCipher,
        allowed_hosts: tuple[str, ...] = (),
        gateway_mode: Literal["auto", "embedded", "context_forge"] = "auto",
        gateway_url: str | None = None,
        gateway_token: str | None = None,
        http_transport: httpx.BaseTransport | None = None,
    ):
        self.database = database
        self.cipher = cipher
        self.allowed_hosts = allowed_hosts
        self.gateway_mode = gateway_mode
        self.gateway_url = (gateway_url or "").strip().rstrip("/") or None
        self.gateway_token = gateway_token
        self.http_transport = http_transport

    def _select_gateway(self) -> SkillGatewayPort:
        use_cf = (
            self.gateway_mode == "context_forge" and bool(self.gateway_url)
        ) or (self.gateway_mode == "auto" and bool(self.gateway_url))
        if use_cf and self.gateway_url:
            return ContextForgeHttpAdapter(
                gateway_url=self.gateway_url,
                gateway_token=self.gateway_token,
                http_transport=self.http_transport,
            )
        return EmbeddedSqliteSkillAdapter(
            allowed_hosts=self.allowed_hosts,
            http_transport=self.http_transport,
        )

    def gateway_status(self) -> GatewayStatusView:
        adapter = self._select_gateway()
        healthy, message = adapter.health_check()
        if self.gateway_mode == "context_forge" and not self.gateway_url:
            healthy = False
            message = "已选择 ContextForge 网关模式，但尚未配置 SALESPILOT_MCP_GATEWAY_URL。"
        return GatewayStatusView(
            mode=self.gateway_mode,
            active_driver=adapter.driver_name,
            gateway_url=self.gateway_url if adapter.driver_name == "context_forge" else None,
            key_storage_ready=self.cipher.is_ready,
            healthy=healthy,
            message=message,
        )

    @staticmethod
    def _server_view(row: sqlite3.Row) -> McpServerView:
        raw_tools = _decode_json_list(row["tools_json"])
        tools = _parse_tools_list(raw_tools)
        return McpServerView(
            server_id=row["server_id"],
            name=row["name"],
            transport=row["transport"],
            endpoint_url=row["endpoint_url"],
            auth_type=row["auth_type"],
            auth_header_name=row["auth_header_name"],
            has_secret=row["encrypted_secret"] is not None,
            enabled=bool(row["enabled"]),
            tools=tools,
            last_status=row["last_status"],
            last_error=row["last_error"],
            last_synced_at=row["last_synced_at"],
            updated_at=row["updated_at"],
        )

    def list_mcp_servers(self, org_id: str) -> list[McpServerView]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """SELECT * FROM mcp_servers WHERE org_id = ?
                ORDER BY enabled DESC, name ASC, server_id ASC""",
                (org_id,),
            ).fetchall()
            return [self._server_view(row) for row in rows]

    def create_mcp_server(self, actor: Principal, request_id: str, body: McpServerCreateInput) -> McpServerView:
        name = body.name.strip()
        if not name:
            raise ApiProblem(422, "invalid_mcp_name", "请填写 MCP 服务名称。")
        endpoint_url = validate_mcp_endpoint_url(body.endpoint_url, self.allowed_hosts)
        header_name = validate_auth_header_name(body.auth_header_name, body.auth_type)
        if body.auth_type != "none" and body.secret is None:
            raise ApiProblem(422, "mcp_secret_required", "已启用认证方式，请填写认证 Token 或 API Key。")
        server_id = f"mcp-{uuid4().hex[:12]}"
        encrypted = (
            self.cipher.encrypt(body.secret, (actor.org_id, server_id, endpoint_url))
            if body.secret is not None and body.auth_type != "none"
            else None
        )
        now_iso = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            dup = connection.execute(
                "SELECT 1 FROM mcp_servers WHERE org_id = ? AND name = ?",
                (actor.org_id, name),
            ).fetchone()
            if dup is not None:
                raise ApiProblem(409, "mcp_server_name_exists", "同名 MCP 服务已存在，请更换名称。")
            connection.execute(
                """INSERT INTO mcp_servers
                (org_id, server_id, name, transport, endpoint_url, auth_type, auth_header_name,
                 encrypted_secret, enabled, tools_json, last_status, last_error, last_synced_at,
                 gateway_ref, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 'untested', NULL, NULL, NULL, ?, ?)""",
                (
                    actor.org_id,
                    server_id,
                    name,
                    body.transport,
                    endpoint_url,
                    body.auth_type,
                    header_name,
                    encrypted,
                    int(body.enabled),
                    now_iso,
                    now_iso,
                ),
            )
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="mcp_server_created",
                object_id=server_id,
                request_id=request_id,
                versions_json=json.dumps({"name": name, "transport": body.transport}),
            )
            row = connection.execute(
                "SELECT * FROM mcp_servers WHERE org_id = ? AND server_id = ?",
                (actor.org_id, server_id),
            ).fetchone()
            return self._server_view(row)

    def update_mcp_server(
        self,
        actor: Principal,
        request_id: str,
        server_id: str,
        body: McpServerUpdateInput,
    ) -> McpServerView:
        name = body.name.strip()
        if not name:
            raise ApiProblem(422, "invalid_mcp_name", "请填写 MCP 服务名称。")
        if body.clear_secret and body.secret is not None:
            raise ApiProblem(422, "conflicting_mcp_secret", "请勿同时填写新密钥与清除旧密钥。")
        endpoint_url = validate_mcp_endpoint_url(body.endpoint_url, self.allowed_hosts)
        header_name = validate_auth_header_name(body.auth_header_name, body.auth_type)
        now_iso = datetime.now(UTC).isoformat()

        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM mcp_servers WHERE org_id = ? AND server_id = ?",
                (actor.org_id, server_id),
            ).fetchone()
            if existing is None:
                raise ApiProblem(404, "mcp_server_not_found", "找不到该 MCP 插件服务。")
            dup = connection.execute(
                "SELECT 1 FROM mcp_servers WHERE org_id = ? AND name = ? AND server_id != ?",
                (actor.org_id, name, server_id),
            ).fetchone()
            if dup is not None:
                raise ApiProblem(409, "mcp_server_name_exists", "同名 MCP 服务已存在，请更换名称。")

            encrypted = existing["encrypted_secret"]
            if body.auth_type == "none" or body.clear_secret:
                encrypted = None
            elif body.secret is not None:
                encrypted = self.cipher.encrypt(body.secret, (actor.org_id, server_id, endpoint_url))
            elif existing["endpoint_url"] != endpoint_url and encrypted is not None:
                old_secret = self.cipher.decrypt(encrypted, (actor.org_id, server_id, existing["endpoint_url"]))
                encrypted = (
                    self.cipher.encrypt(SecretStr(old_secret), (actor.org_id, server_id, endpoint_url))
                    if old_secret is not None
                    else None
                )

            if body.auth_type != "none" and encrypted is None:
                raise ApiProblem(422, "mcp_secret_required", "已启用认证方式，请填写认证 Token 或 API Key。")

            connection.execute(
                """UPDATE mcp_servers
                SET name = ?, transport = ?, endpoint_url = ?, auth_type = ?, auth_header_name = ?,
                    encrypted_secret = ?, enabled = ?, updated_at = ?
                WHERE org_id = ? AND server_id = ?""",
                (
                    name,
                    body.transport,
                    endpoint_url,
                    body.auth_type,
                    header_name,
                    encrypted,
                    int(body.enabled),
                    now_iso,
                    actor.org_id,
                    server_id,
                ),
            )
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="mcp_server_updated",
                object_id=server_id,
                request_id=request_id,
            )
            row = connection.execute(
                "SELECT * FROM mcp_servers WHERE org_id = ? AND server_id = ?",
                (actor.org_id, server_id),
            ).fetchone()
            return self._server_view(row)

    def sync_mcp_server(self, actor: Principal, request_id: str, server_id: str) -> McpServerView:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM mcp_servers WHERE org_id = ? AND server_id = ?",
                (actor.org_id, server_id),
            ).fetchone()
            if row is None:
                raise ApiProblem(404, "mcp_server_not_found", "找不到该 MCP 插件服务。")

        secret = self.cipher.decrypt(
            row["encrypted_secret"],
            (actor.org_id, server_id, row["endpoint_url"]),
        )
        adapter = self._select_gateway()
        now_iso = datetime.now(UTC).isoformat()
        last_status = "healthy"
        last_error: str | None = None
        gateway_ref = row["gateway_ref"]
        tools_json = row["tools_json"]

        try:
            tools, next_ref = adapter.list_server_tools(
                server_id=server_id,
                name=row["name"],
                endpoint_url=row["endpoint_url"],
                transport=row["transport"],
                auth_type=row["auth_type"],
                auth_header_name=row["auth_header_name"],
                secret=secret,
                gateway_ref=gateway_ref,
            )
            tools_json = json.dumps([item.model_dump() for item in tools], ensure_ascii=False)
            gateway_ref = next_ref
        except ApiProblem:
            raise
        except Exception as exc:
            last_status = "error"
            last_error = f"{exc.__class__.__name__}: {str(exc)[:240]}"

        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """UPDATE mcp_servers
                SET tools_json = ?, last_status = ?, last_error = ?, last_synced_at = ?,
                    gateway_ref = ?, updated_at = ?
                WHERE org_id = ? AND server_id = ?""",
                (tools_json, last_status, last_error, now_iso, gateway_ref, now_iso, actor.org_id, server_id),
            )
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="mcp_server_synced",
                object_id=server_id,
                request_id=request_id,
                versions_json=json.dumps({"status": last_status}),
            )
            updated = connection.execute(
                "SELECT * FROM mcp_servers WHERE org_id = ? AND server_id = ?",
                (actor.org_id, server_id),
            ).fetchone()
            return self._server_view(updated)

    def delete_mcp_server(self, actor: Principal, request_id: str, server_id: str) -> None:
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            deleted = connection.execute(
                "DELETE FROM mcp_servers WHERE org_id = ? AND server_id = ?",
                (actor.org_id, server_id),
            ).rowcount
            if not deleted:
                raise ApiProblem(404, "mcp_server_not_found", "找不到该 MCP 插件服务。")
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="mcp_server_deleted",
                object_id=server_id,
                request_id=request_id,
            )

    def invoke_bound_tools(
        self,
        *,
        org_id: str,
        bindings: tuple[SkillMcpToolBinding, ...],
        user_query: str,
        max_calls: int = 3,
    ) -> list[McpToolCallResult]:
        """受限执行技能绑定的只读 MCP 工具（超限截断、失败降级，不影响主 RAG 验证链路）。"""
        if not bindings:
            return []
        adapter = self._select_gateway()
        results: list[McpToolCallResult] = []
        with self.database.connect() as connection:
            server_rows: dict[str, sqlite3.Row] = {}
            for binding in bindings[:max_calls]:
                row = server_rows.get(binding.server_id)
                if row is None:
                    row = connection.execute(
                        "SELECT * FROM mcp_servers WHERE org_id = ? AND server_id = ? AND enabled = 1",
                        (org_id, binding.server_id),
                    ).fetchone()
                    if row is None:
                        continue
                    server_rows[binding.server_id] = row
                declared_tools = {t.name: t for t in _parse_tools_list(_decode_json_list(row["tools_json"]))}
                tool_meta = declared_tools.get(binding.tool_name)
                if tool_meta is not None and not tool_meta.read_only:
                    results.append(
                        McpToolCallResult(
                            server_id=binding.server_id,
                            tool_name=binding.tool_name,
                            content_text="已跳过非只读工具调用（选型问答仅允许只读 MCP 工具）。",
                            is_error=True,
                        )
                    )
                    continue
                try:
                    secret = self.cipher.decrypt(
                        row["encrypted_secret"],
                        (org_id, binding.server_id, row["endpoint_url"]),
                    )
                    res = adapter.call_tool(
                        server_id=binding.server_id,
                        endpoint_url=row["endpoint_url"],
                        auth_type=row["auth_type"],
                        auth_header_name=row["auth_header_name"],
                        secret=secret,
                        tool_name=binding.tool_name,
                        arguments={"query": user_query[:1000]},
                        gateway_ref=row["gateway_ref"],
                    )
                    results.append(res)
                except Exception as exc:
                    results.append(
                        McpToolCallResult(
                            server_id=binding.server_id,
                            tool_name=binding.tool_name,
                            content_text=f"工具调用降级（{exc.__class__.__name__}）",
                            is_error=True,
                        )
                    )
        return results

    @staticmethod
    def _parse_bound_tools(raw_json: str | None) -> tuple[SkillMcpToolBinding, ...]:
        items: list[SkillMcpToolBinding] = []
        for item in _decode_json_list(raw_json):
            if isinstance(item, dict) and item.get("server_id") and item.get("tool_name"):
                items.append(
                    SkillMcpToolBinding(
                        server_id=str(item["server_id"]),
                        server_name=str(item.get("server_name") or ""),
                        tool_name=str(item["tool_name"]),
                    )
                )
        return tuple(items)

    @classmethod
    def _version_view(cls, row: sqlite3.Row) -> SkillVersionView:
        return SkillVersionView(
            version=int(row["version"]),
            name_zh=row["name_zh"],
            name_en=row["name_en"],
            summary_zh=row["summary_zh"],
            summary_en=row["summary_en"],
            prompt_template_zh=row["prompt_template_zh"],
            prompt_template_en=row["prompt_template_en"],
            output_format=row["output_format"],
            bound_mcp_tools=cls._parse_bound_tools(row["bound_mcp_tools_json"]),
            raw_skill_md=row["raw_skill_md"],
            changelog=row["changelog"],
            created_by=row["created_by"],
            created_at=row["created_at"],
        )

    @classmethod
    def _skill_admin_view(cls, skill_row: sqlite3.Row, version_row: sqlite3.Row) -> SkillAdminView:
        allowed_roles = tuple(str(x) for x in _decode_json_list(skill_row["allowed_roles_json"]))
        return SkillAdminView(
            skill_id=skill_row["skill_id"],
            slug=skill_row["slug"],
            command=f"/{skill_row['slug']}",
            source_type=skill_row["source_type"],
            status=skill_row["status"],
            active_version=int(skill_row["active_version"]),
            latest_version=int(skill_row["latest_version"]),
            allowed_roles=allowed_roles,
            current_version=cls._version_view(version_row),
            updated_at=skill_row["updated_at"],
        )

    @staticmethod
    def _validate_roles(connection: sqlite3.Connection, org_id: str, role_keys: tuple[str, ...]) -> tuple[str, ...]:
        deduped = tuple(dict.fromkeys(role_keys))
        if not deduped:
            return ()
        rows = connection.execute(
            "SELECT role_key FROM sales_roles WHERE org_id = ?",
            (org_id,),
        ).fetchall()
        known = {row["role_key"] for row in rows}
        unknown = [item for item in deduped if item not in known]
        if unknown:
            raise ApiProblem(422, "unknown_sales_role", f"找不到指定销售角色：{', '.join(unknown)}")
        return deduped

    @staticmethod
    def _validate_tool_bindings(
        connection: sqlite3.Connection,
        org_id: str,
        bindings: tuple[SkillMcpToolBinding, ...],
    ) -> tuple[SkillMcpToolBinding, ...]:
        if not bindings:
            return ()
        rows = connection.execute(
            "SELECT server_id, name FROM mcp_servers WHERE org_id = ?",
            (org_id,),
        ).fetchall()
        server_names = {row["server_id"]: row["name"] for row in rows}
        normalized: list[SkillMcpToolBinding] = []
        seen: set[tuple[str, str]] = set()
        for item in bindings:
            if item.server_id not in server_names:
                raise ApiProblem(422, "mcp_server_not_found", f"绑定的 MCP 服务不存在：{item.server_id}")
            key = (item.server_id, item.tool_name.strip())
            if not key[1] or key in seen:
                continue
            seen.add(key)
            normalized.append(
                SkillMcpToolBinding(
                    server_id=item.server_id,
                    server_name=server_names[item.server_id],
                    tool_name=key[1],
                )
            )
        return tuple(normalized)

    @staticmethod
    def _list_sales_roles(connection: sqlite3.Connection, org_id: str) -> tuple[SalesRoleView, ...]:
        rows = connection.execute(
            "SELECT role_key, name_zh, name_en, description, permissions_json, updated_at FROM sales_roles WHERE org_id = ? ORDER BY created_at ASC, role_key ASC",
            (org_id,),
        ).fetchall()
        result: list[SalesRoleView] = []
        for row in rows:
            try:
                perms = SalesRolePermissions.model_validate(json.loads(row["permissions_json"] or "{}"))
            except ValueError:
                perms = SalesRolePermissions()
            result.append(
                SalesRoleView(
                    role_key=row["role_key"],
                    name_zh=row["name_zh"],
                    name_en=row["name_en"],
                    description=row["description"],
                    permissions=perms,
                    updated_at=row["updated_at"],
                )
            )
        return tuple(result)

    def _insert_version(
        self,
        connection: sqlite3.Connection,
        *,
        org_id: str,
        skill_id: str,
        slug: str,
        version: int,
        spec: SkillVersionSpecInput,
        raw_skill_md: str | None,
        created_by: str,
        now_iso: str,
    ) -> None:
        bindings = self._validate_tool_bindings(connection, org_id, spec.bound_mcp_tools)
        rendered_md = raw_skill_md or render_skill_markdown(
            slug=slug,
            name_zh=spec.name_zh.strip(),
            name_en=spec.name_en.strip(),
            summary_zh=spec.summary_zh.strip(),
            summary_en=spec.summary_en.strip(),
            prompt_template_zh=spec.prompt_template_zh.strip(),
            prompt_template_en=spec.prompt_template_en.strip(),
            output_format=spec.output_format,
        )
        connection.execute(
            """INSERT INTO agent_skill_versions
            (org_id, skill_id, version, name_zh, name_en, summary_zh, summary_en,
             prompt_template_zh, prompt_template_en, output_format, bound_mcp_tools_json,
             parameters_schema_json, raw_skill_md, changelog, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', ?, ?, ?, ?)""",
            (
                org_id,
                skill_id,
                version,
                spec.name_zh.strip(),
                spec.name_en.strip(),
                spec.summary_zh.strip(),
                spec.summary_en.strip(),
                spec.prompt_template_zh.strip(),
                spec.prompt_template_en.strip(),
                spec.output_format,
                json.dumps([item.model_dump() for item in bindings], ensure_ascii=False),
                rendered_md,
                spec.changelog.strip() or f"v{version}",
                created_by,
                now_iso,
            ),
        )

    def list_admin_catalog(self, actor: Principal) -> tuple[list[SkillAdminView], list[SalesRoleView], list[McpServerView]]:
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            ensure_org_builtin_skills(connection, actor.org_id, created_by="system")
            skill_rows = connection.execute(
                """SELECT s.*, v.version, v.name_zh, v.name_en, v.summary_zh, v.summary_en,
                          v.prompt_template_zh, v.prompt_template_en, v.output_format,
                          v.bound_mcp_tools_json, v.raw_skill_md, v.changelog,
                          v.created_by AS v_created_by, v.created_at AS v_created_at
                FROM agent_skills s
                JOIN agent_skill_versions v
                  ON s.org_id = v.org_id AND s.skill_id = v.skill_id AND s.active_version = v.version
                WHERE s.org_id = ?
                ORDER BY CASE WHEN s.source_type = 'builtin' THEN 0 ELSE 1 END, s.slug ASC""",
                (actor.org_id,),
            ).fetchall()
            skills = [self._skill_admin_view(row, row) for row in skill_rows]
            roles = list(self._list_sales_roles(connection, actor.org_id))
            server_rows = connection.execute(
                "SELECT * FROM mcp_servers WHERE org_id = ? ORDER BY enabled DESC, name ASC",
                (actor.org_id,),
            ).fetchall()
            servers = [self._server_view(row) for row in server_rows]
            return skills, roles, servers

    def sync_builtin_catalog(self, actor: Principal, request_id: str) -> int:
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            added = ensure_org_builtin_skills(connection, actor.org_id, created_by=actor.user_id)
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="skills_builtin_synced",
                object_id="builtin_catalog",
                request_id=request_id,
                versions_json=json.dumps({"added": added}),
            )
            return added

    def get_skill_detail(self, org_id: str, skill_id: str) -> SkillDetailResponse:
        with self.database.connect() as connection:
            skill_row = connection.execute(
                "SELECT * FROM agent_skills WHERE org_id = ? AND skill_id = ?",
                (org_id, skill_id),
            ).fetchone()
            if skill_row is None:
                raise ApiProblem(404, "skill_not_found", "找不到该技能。")
            version_rows = connection.execute(
                """SELECT * FROM agent_skill_versions
                WHERE org_id = ? AND skill_id = ?
                ORDER BY version DESC""",
                (org_id, skill_id),
            ).fetchall()
            versions = tuple(self._version_view(row) for row in version_rows)
            current = next(
                (row for row in version_rows if int(row["version"]) == int(skill_row["active_version"])),
                version_rows[0],
            )
            return SkillDetailResponse(
                skill=self._skill_admin_view(skill_row, current),
                versions=versions,
            )

    def create_skill(self, actor: Principal, request_id: str, body: SkillCreateInput) -> SkillDetailResponse:
        now_iso = datetime.now(UTC).isoformat()
        skill_id = f"skill-{body.slug}-{uuid4().hex[:8]}"
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            dup = connection.execute(
                "SELECT 1 FROM agent_skills WHERE org_id = ? AND slug = ?",
                (actor.org_id, body.slug),
            ).fetchone()
            if dup is not None:
                raise ApiProblem(409, "skill_slug_exists", f"命令 /{body.slug} 已被占用，请更换命令标识。")
            allowed_roles = self._validate_roles(connection, actor.org_id, body.allowed_roles)
            connection.execute(
                """INSERT INTO agent_skills
                (org_id, skill_id, slug, source_type, status, active_version, latest_version,
                 allowed_roles_json, created_by, created_at, updated_at)
                VALUES (?, ?, ?, 'custom', ?, 1, 1, ?, ?, ?, ?)""",
                (
                    actor.org_id,
                    skill_id,
                    body.slug,
                    body.status,
                    json.dumps(list(allowed_roles)),
                    actor.user_id,
                    now_iso,
                    now_iso,
                ),
            )
            self._insert_version(
                connection,
                org_id=actor.org_id,
                skill_id=skill_id,
                slug=body.slug,
                version=1,
                spec=body.spec,
                raw_skill_md=None,
                created_by=actor.user_id,
                now_iso=now_iso,
            )
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="skill_created",
                object_id=skill_id,
                request_id=request_id,
                versions_json=json.dumps({"slug": body.slug, "version": 1}),
            )
        return self.get_skill_detail(actor.org_id, skill_id)

    def import_skill_markdown(
        self,
        actor: Principal,
        request_id: str,
        body: SkillMarkdownImportInput,
    ) -> SkillDetailResponse:
        parsed = parse_skill_markdown(body.raw_skill_md)
        now_iso = datetime.now(UTC).isoformat()
        spec = SkillVersionSpecInput(
            name_zh=parsed.name_zh,
            name_en=parsed.name_en,
            summary_zh=parsed.summary_zh,
            summary_en=parsed.summary_en,
            prompt_template_zh=parsed.prompt_template_zh,
            prompt_template_en=parsed.prompt_template_en,
            output_format=parsed.output_format,
            bound_mcp_tools=(),
            changelog="通过 SKILL.md 导入",
        )
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            allowed_roles = self._validate_roles(connection, actor.org_id, body.allowed_roles)
            existing = connection.execute(
                "SELECT * FROM agent_skills WHERE org_id = ? AND slug = ?",
                (actor.org_id, parsed.slug),
            ).fetchone()
            if existing is None:
                skill_id = f"skill-{parsed.slug}-{uuid4().hex[:8]}"
                connection.execute(
                    """INSERT INTO agent_skills
                    (org_id, skill_id, slug, source_type, status, active_version, latest_version,
                     allowed_roles_json, created_by, created_at, updated_at)
                    VALUES (?, ?, ?, 'custom', ?, 1, 1, ?, ?, ?, ?)""",
                    (
                        actor.org_id,
                        skill_id,
                        parsed.slug,
                        body.status,
                        json.dumps(list(allowed_roles)),
                        actor.user_id,
                        now_iso,
                        now_iso,
                    ),
                )
                self._insert_version(
                    connection,
                    org_id=actor.org_id,
                    skill_id=skill_id,
                    slug=parsed.slug,
                    version=1,
                    spec=spec,
                    raw_skill_md=parsed.raw_skill_md,
                    created_by=actor.user_id,
                    now_iso=now_iso,
                )
                version_num = 1
            else:
                skill_id = existing["skill_id"]
                version_num = int(existing["latest_version"]) + 1
                self._insert_version(
                    connection,
                    org_id=actor.org_id,
                    skill_id=skill_id,
                    slug=parsed.slug,
                    version=version_num,
                    spec=spec,
                    raw_skill_md=parsed.raw_skill_md,
                    created_by=actor.user_id,
                    now_iso=now_iso,
                )
                next_active = version_num if body.status == "published" else int(existing["active_version"])
                connection.execute(
                    """UPDATE agent_skills
                    SET status = ?, active_version = ?, latest_version = ?, allowed_roles_json = ?, updated_at = ?
                    WHERE org_id = ? AND skill_id = ?""",
                    (
                        body.status,
                        next_active,
                        version_num,
                        json.dumps(list(allowed_roles)),
                        now_iso,
                        actor.org_id,
                        skill_id,
                    ),
                )
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="skill_markdown_imported",
                object_id=skill_id,
                request_id=request_id,
                versions_json=json.dumps({"slug": parsed.slug, "version": version_num}),
            )
        return self.get_skill_detail(actor.org_id, skill_id)

    def update_governance(
        self,
        actor: Principal,
        request_id: str,
        skill_id: str,
        body: SkillGovernanceUpdateInput,
    ) -> SkillDetailResponse:
        now_iso = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT 1 FROM agent_skills WHERE org_id = ? AND skill_id = ?",
                (actor.org_id, skill_id),
            ).fetchone()
            if existing is None:
                raise ApiProblem(404, "skill_not_found", "找不到该技能。")
            allowed_roles = self._validate_roles(connection, actor.org_id, body.allowed_roles)
            connection.execute(
                """UPDATE agent_skills
                SET status = ?, allowed_roles_json = ?, updated_at = ?
                WHERE org_id = ? AND skill_id = ?""",
                (body.status, json.dumps(list(allowed_roles)), now_iso, actor.org_id, skill_id),
            )
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="skill_governance_updated",
                object_id=skill_id,
                request_id=request_id,
                versions_json=json.dumps({"status": body.status, "allowed_roles": list(allowed_roles)}),
            )
        return self.get_skill_detail(actor.org_id, skill_id)

    def create_version(
        self,
        actor: Principal,
        request_id: str,
        skill_id: str,
        body: SkillCreateVersionInput,
    ) -> SkillDetailResponse:
        now_iso = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM agent_skills WHERE org_id = ? AND skill_id = ?",
                (actor.org_id, skill_id),
            ).fetchone()
            if existing is None:
                raise ApiProblem(404, "skill_not_found", "找不到该技能。")
            next_version = int(existing["latest_version"]) + 1
            self._insert_version(
                connection,
                org_id=actor.org_id,
                skill_id=skill_id,
                slug=existing["slug"],
                version=next_version,
                spec=body.spec,
                raw_skill_md=None,
                created_by=actor.user_id,
                now_iso=now_iso,
            )
            next_active = next_version if body.activate else int(existing["active_version"])
            connection.execute(
                """UPDATE agent_skills
                SET active_version = ?, latest_version = ?, updated_at = ?
                WHERE org_id = ? AND skill_id = ?""",
                (next_active, next_version, now_iso, actor.org_id, skill_id),
            )
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="skill_version_created",
                object_id=skill_id,
                request_id=request_id,
                versions_json=json.dumps({"version": next_version, "activated": body.activate}),
            )
        return self.get_skill_detail(actor.org_id, skill_id)

    def activate_version(
        self,
        actor: Principal,
        request_id: str,
        skill_id: str,
        body: SkillActivateVersionInput,
    ) -> SkillDetailResponse:
        now_iso = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT 1 FROM agent_skills WHERE org_id = ? AND skill_id = ?",
                (actor.org_id, skill_id),
            ).fetchone()
            if existing is None:
                raise ApiProblem(404, "skill_not_found", "找不到该技能。")
            target = connection.execute(
                "SELECT 1 FROM agent_skill_versions WHERE org_id = ? AND skill_id = ? AND version = ?",
                (actor.org_id, skill_id, body.version),
            ).fetchone()
            if target is None:
                raise ApiProblem(404, "skill_version_not_found", f"未找到该技能的历史版本 v{body.version}。")
            connection.execute(
                """UPDATE agent_skills SET active_version = ?, updated_at = ?
                WHERE org_id = ? AND skill_id = ?""",
                (body.version, now_iso, actor.org_id, skill_id),
            )
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="skill_version_activated",
                object_id=skill_id,
                request_id=request_id,
                versions_json=json.dumps({"active_version": body.version}),
            )
        return self.get_skill_detail(actor.org_id, skill_id)

    def delete_skill(self, actor: Principal, request_id: str, skill_id: str) -> None:
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT source_type FROM agent_skills WHERE org_id = ? AND skill_id = ?",
                (actor.org_id, skill_id),
            ).fetchone()
            if existing is None:
                raise ApiProblem(404, "skill_not_found", "找不到该技能。")
            if existing["source_type"] == "builtin":
                raise ApiProblem(409, "builtin_skill_protected", "内置技能模板受保护，如需停用请直接点击“下架”。")
            connection.execute(
                "DELETE FROM agent_skills WHERE org_id = ? AND skill_id = ?",
                (actor.org_id, skill_id),
            )
            record_audit(
                connection,
                org_id=actor.org_id,
                user_id=actor.user_id,
                action="skill_deleted",
                object_id=skill_id,
                request_id=request_id,
            )

    def list_available_skills(self, actor: Principal) -> list[AvailableSkillView]:
        """按发布状态与当前用户销售角色返回可用 Skill（供销售端 / 命令与管理员预览）。"""
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            ensure_org_builtin_skills(connection, actor.org_id, created_by="system")
            rows = connection.execute(
                """SELECT s.skill_id, s.slug, s.active_version, s.allowed_roles_json,
                          v.name_zh, v.name_en, v.summary_zh, v.summary_en,
                          v.output_format, v.bound_mcp_tools_json
                FROM agent_skills s
                JOIN agent_skill_versions v
                  ON s.org_id = v.org_id AND s.skill_id = v.skill_id AND s.active_version = v.version
                WHERE s.org_id = ? AND s.status = 'published'
                ORDER BY CASE WHEN s.source_type = 'builtin' THEN 0 ELSE 1 END, s.slug ASC""",
                (actor.org_id,),
            ).fetchall()

        user_roles = set(actor.sales_roles)
        is_workspace_admin = actor.allows("workspace:manage")
        visible: list[AvailableSkillView] = []
        for row in rows:
            allowed_roles = {str(x) for x in _decode_json_list(row["allowed_roles_json"])}
            if allowed_roles and not is_workspace_admin and not (allowed_roles & user_roles):
                continue
            tools = _decode_json_list(row["bound_mcp_tools_json"])
            visible.append(
                AvailableSkillView(
                    skill_id=row["skill_id"],
                    slug=row["slug"],
                    command=f"/{row['slug']}",
                    active_version=int(row["active_version"]),
                    name_zh=row["name_zh"],
                    name_en=row["name_en"],
                    summary_zh=row["summary_zh"],
                    summary_en=row["summary_en"],
                    output_format=row["output_format"],
                    mcp_tool_count=len(tools),
                )
            )
        return visible

    def resolve_skill_for_turn(
        self,
        actor: Principal,
        *,
        skill_id: str | None,
        raw_text: str,
    ) -> ResolvedSkillTurn | None:
        """解析选型对话中显式选中或通过 /slug 输入的技能，严格校验上架状态与销售角色权限。"""
        trimmed = raw_text.strip()
        cmd_match = _SLASH_CMD_RE.match(trimmed)
        matched_slug = cmd_match.group(1).lower() if cmd_match else None
        if not skill_id and not matched_slug:
            return None

        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            ensure_org_builtin_skills(connection, actor.org_id, created_by="system")
            if skill_id:
                skill_row = connection.execute(
                    "SELECT * FROM agent_skills WHERE org_id = ? AND skill_id = ?",
                    (actor.org_id, skill_id),
                ).fetchone()
                if skill_row is None:
                    raise ApiProblem(404, "skill_not_found", "所选技能不存在或已被删除。")
            else:
                skill_row = connection.execute(
                    "SELECT * FROM agent_skills WHERE org_id = ? AND slug = ?",
                    (actor.org_id, matched_slug),
                ).fetchone()
                if skill_row is None:
                    return None

            slug = str(skill_row["slug"])
            if skill_row["status"] != "published":
                raise ApiProblem(409, "skill_not_published", f"技能 /{slug} 当前未上架，无法调用。")

            allowed_roles = {str(x) for x in _decode_json_list(skill_row["allowed_roles_json"])}
            if allowed_roles and not actor.allows("workspace:manage") and not (allowed_roles & set(actor.sales_roles)):
                raise ApiProblem(403, "skill_forbidden", f"当前销售角色无权调用技能 /{slug}。")

            version_row = connection.execute(
                """SELECT * FROM agent_skill_versions
                WHERE org_id = ? AND skill_id = ? AND version = ?""",
                (actor.org_id, skill_row["skill_id"], int(skill_row["active_version"])),
            ).fetchone()
            if version_row is None:
                raise ApiProblem(404, "skill_version_not_found", f"找不到技能 /{slug} 的当前激活版本。")

        cleaned_query = trimmed
        if cmd_match and cmd_match.group(1).lower() == slug.lower():
            cleaned_query = (cmd_match.group(2) or "").strip()

        return ResolvedSkillTurn(
            skill_id=skill_row["skill_id"],
            slug=slug,
            command=f"/{slug}",
            version=int(skill_row["active_version"]),
            name_zh=version_row["name_zh"],
            name_en=version_row["name_en"],
            prompt_template_zh=version_row["prompt_template_zh"],
            prompt_template_en=version_row["prompt_template_en"],
            output_format=version_row["output_format"],
            bound_mcp_tools=self._parse_bound_tools(version_row["bound_mcp_tools_json"]),
            cleaned_query=cleaned_query,
        )
