from __future__ import annotations

import ipaddress
import json
import socket
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

from app.api.errors import ApiProblem

_BLOCKED_HOSTNAMES = frozenset({
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
})
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_METADATA_NET = ipaddress.ip_network("169.254.0.0/16")
_HEADER_NAME_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip_obj.is_loopback or ip_obj.is_private or ip_obj.is_link_local:
        return True
    if ip_obj.is_multicast or ip_obj.is_unspecified or ip_obj.is_reserved:
        return True
    if isinstance(ip_obj, ipaddress.IPv4Address) and (ip_obj in _CGNAT_NET or ip_obj in _METADATA_NET):
        return True
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_forbidden_ip(ip_obj.ipv4_mapped)
    return False


def validate_auth_header_name(header_name: str, auth_type: str) -> str:
    cleaned = header_name.strip() or ("Authorization" if auth_type != "api_key_header" else "X-API-Key")
    if not cleaned or len(cleaned) > 64 or any(ch not in _HEADER_NAME_CHARS for ch in cleaned):
        raise ApiProblem(422, "invalid_mcp_header", "请输入合法的认证请求头名称（仅支持字母、数字与连字符）。")
    return cleaned


def validate_mcp_endpoint_url(raw_url: str, allowed_hosts: tuple[str, ...] = ()) -> str:
    """校验并规范化 MCP 服务端点 URL，拦截回环、云元数据与未授权内网 SSRF 地址。"""
    cleaned = raw_url.strip()
    try:
        parts = urlsplit(cleaned)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.query
            or parts.fragment
            or "?" in cleaned
            or "#" in cleaned
            or any(ch.isspace() or ch in "\\%" for ch in cleaned)
            or any(seg in {".", ".."} for seg in parts.path.split("/"))
            or parts.port == 0
        ):
            raise ValueError
    except (ValueError, UnicodeError):
        raise ApiProblem(422, "invalid_mcp_endpoint_url", "请输入合法的 MCP 服务 HTTP/HTTPS 端点地址。") from None

    host = parts.hostname.strip().lower().rstrip(".")
    whitelist = {item.strip().lower().rstrip(".") for item in allowed_hosts if item.strip()}
    if host not in whitelist:
        if host in _BLOCKED_HOSTNAMES or host.endswith(".localhost"):
            raise ApiProblem(
                422,
                "mcp_endpoint_ssrf_blocked",
                "安全策略禁止接入本机回环、云元数据或未授权内网地址。",
            )
        try:
            ip_obj = ipaddress.ip_address(host)
        except ValueError:
            ip_obj = None
        if ip_obj is not None and _is_forbidden_ip(ip_obj):
            raise ApiProblem(
                422,
                "mcp_endpoint_ssrf_blocked",
                "安全策略禁止接入本机回环、云元数据或未授权内网地址。",
            )
    return parts._replace(netloc=parts.netloc.lower(), path=parts.path.rstrip("/")).geturl()


def verify_resolved_host_safe(url: str, allowed_hosts: tuple[str, ...] = ()) -> None:
    """在发起真实出站连接前校验 DNS 解析结果，防止 DNS Rebinding 绕过 SSRF 检查。"""
    parts = urlsplit(url)
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ApiProblem(422, "invalid_mcp_endpoint_url", "MCP 服务地址缺少有效主机名。")
    whitelist = {item.strip().lower().rstrip(".") for item in allowed_hosts if item.strip()}
    if host in whitelist:
        return
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None:
        if _is_forbidden_ip(ip_obj):
            raise ApiProblem(
                422,
                "mcp_endpoint_ssrf_blocked",
                "安全策略禁止接入本机回环、云元数据或未授权内网地址。",
            )
        return
    try:
        infos = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror:
        return
    for info in infos:
        addr = info[4][0].split("%", 1)[0]
        try:
            resolved = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if _is_forbidden_ip(resolved):
            raise ApiProblem(
                422,
                "mcp_endpoint_ssrf_blocked",
                "目标域名解析到了受限内网或回环地址，连接已被安全策略拦截。",
            )


class McpSecretCipher:
    """使用 SALESPILOT_MODEL_CONFIG_KEY 对 MCP 认证密钥进行绑定式 Fernet 加密。"""

    def __init__(self, key: SecretStr | None):
        try:
            self._cipher = Fernet(key.get_secret_value()) if key is not None else None
        except (ValueError, TypeError):
            raise ValueError("SALESPILOT_MODEL_CONFIG_KEY is not a valid Fernet key") from None

    @property
    def is_ready(self) -> bool:
        return self._cipher is not None

    def encrypt(self, secret: SecretStr, binding: tuple[str, ...]) -> bytes:
        if self._cipher is None:
            raise ApiProblem(503, "mcp_key_storage_unavailable", "服务器尚未配置 MCP 密钥加密主密钥。")
        value = secret.get_secret_value().strip()
        if not value or any(not 33 <= ord(ch) <= 126 for ch in value):
            raise ApiProblem(422, "invalid_mcp_secret", "请输入有效的 MCP 认证密钥（仅支持可见 ASCII 字符）。")
        return self._cipher.encrypt(json.dumps([*binding, value]).encode("utf-8"))

    def decrypt(self, token: bytes | None, expected_binding: tuple[str, ...]) -> str | None:
        if token is None:
            return None
        if self._cipher is None:
            raise ApiProblem(503, "mcp_key_storage_unavailable", "服务器尚未配置 MCP 密钥加密主密钥。")
        try:
            *binding, value = json.loads(self._cipher.decrypt(token).decode("utf-8"))
            if list(binding) != list(expected_binding):
                raise ValueError
            return str(value)
        except (InvalidToken, ValueError, TypeError):
            raise ApiProblem(503, "mcp_key_unreadable", "无法解密已保存的 MCP 密钥，请重新填写并保存。") from None
