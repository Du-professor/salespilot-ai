from typing import Annotated, Any, Literal

from pydantic import Field, SecretStr, StrictBool

from app.contracts.common import ContractModel, Identifier

AppLocale = Literal["zh-CN", "en-US"]
RoleKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{1,47}$")]
SkillSlug = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,39}$")]
McpTransport = Literal["streamable_http", "sse"]
McpAuthType = Literal["none", "bearer", "api_key_header"]
SkillStatus = Literal["draft", "published", "disabled"]
SkillSourceType = Literal["builtin", "custom", "mcp_catalog"]
SkillOutputFormat = Literal["markdown", "table", "checklist"]
DocumentAccessLevel = Literal["standard", "internal", "confidential"]


class SalesRolePermissions(ContractModel):
    can_use_selection: StrictBool = True
    can_view_history: StrictBool = True
    can_export_reports: StrictBool = True
    can_download_manuals: StrictBool = True
    can_use_training: StrictBool = True


class SalesRoleCreateInput(ContractModel):
    role_key: RoleKey
    name_zh: Annotated[str, Field(strict=True, min_length=1, max_length=64)]
    name_en: Annotated[str, Field(strict=True, min_length=1, max_length=64)]
    description: Annotated[str, Field(strict=True, max_length=240)] = ""
    permissions: SalesRolePermissions = Field(default_factory=SalesRolePermissions)
    knowledge_base_ids: tuple[Identifier, ...] = Field(default=(), max_length=100)
    max_access_level: DocumentAccessLevel = "standard"


class SalesRoleUpdateInput(ContractModel):
    name_zh: Annotated[str, Field(strict=True, min_length=1, max_length=64)]
    name_en: Annotated[str, Field(strict=True, min_length=1, max_length=64)]
    description: Annotated[str, Field(strict=True, max_length=240)] = ""
    permissions: SalesRolePermissions = Field(default_factory=SalesRolePermissions)
    knowledge_base_ids: tuple[Identifier, ...] = Field(default=(), max_length=100)
    max_access_level: DocumentAccessLevel = "standard"


class SalesRoleView(ContractModel):
    role_key: str
    name_zh: str
    name_en: str
    description: str
    permissions: SalesRolePermissions
    knowledge_base_ids: tuple[Identifier, ...] = ()
    max_access_level: DocumentAccessLevel = "standard"
    member_count: int = 0
    updated_at: str


class KnowledgeBasePolicySummary(ContractModel):
    knowledge_base_id: Identifier
    name: str
    access_policy: Literal["org_published", "restricted"]


class SalesRoleListResponse(ContractModel):
    roles: tuple[SalesRoleView, ...]
    knowledge_bases: tuple[KnowledgeBasePolicySummary, ...]


class AccountSalesRolesUpdate(ContractModel):
    sales_roles: tuple[RoleKey, ...] = Field(default=(), max_length=32)


class UserPreferenceView(ContractModel):
    locale: AppLocale = "zh-CN"
    default_knowledge_base_id: Identifier | None = None
    slash_hint_enabled: StrictBool = True


class UserPreferenceUpdate(ContractModel):
    locale: AppLocale
    default_knowledge_base_id: Identifier | None = None
    slash_hint_enabled: StrictBool = True


class GatewayStatusView(ContractModel):
    mode: Literal["auto", "embedded", "context_forge"]
    active_driver: Literal["embedded", "context_forge"]
    gateway_url: str | None = None
    key_storage_ready: bool
    healthy: bool
    message: str


class McpToolDescriptor(ContractModel):
    name: Annotated[str, Field(strict=True, min_length=1, max_length=128)]
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)
    read_only: bool = True


class McpToolCallResult(ContractModel):
    server_id: Identifier
    tool_name: str
    content_text: str
    is_error: bool = False


class SkillMcpToolBinding(ContractModel):
    server_id: Identifier
    server_name: str = ""
    tool_name: Annotated[str, Field(strict=True, min_length=1, max_length=128)]


class McpServerCreateInput(ContractModel):
    name: Annotated[str, Field(strict=True, min_length=1, max_length=80)]
    transport: McpTransport = "streamable_http"
    endpoint_url: Annotated[str, Field(strict=True, min_length=8, max_length=512)]
    auth_type: McpAuthType = "none"
    auth_header_name: Annotated[str, Field(strict=True, min_length=1, max_length=64)] = "Authorization"
    secret: SecretStr | None = None
    enabled: StrictBool = True


class McpServerUpdateInput(ContractModel):
    name: Annotated[str, Field(strict=True, min_length=1, max_length=80)]
    transport: McpTransport = "streamable_http"
    endpoint_url: Annotated[str, Field(strict=True, min_length=8, max_length=512)]
    auth_type: McpAuthType = "none"
    auth_header_name: Annotated[str, Field(strict=True, min_length=1, max_length=64)] = "Authorization"
    secret: SecretStr | None = None
    clear_secret: StrictBool = False
    enabled: StrictBool = True


class McpServerView(ContractModel):
    server_id: Identifier
    name: str
    transport: McpTransport
    endpoint_url: str
    auth_type: McpAuthType
    auth_header_name: str
    has_secret: bool
    enabled: bool
    tools: tuple[McpToolDescriptor, ...] = ()
    last_status: Literal["untested", "healthy", "error"]
    last_error: str | None = None
    last_synced_at: str | None = None
    updated_at: str


class McpServerListResponse(ContractModel):
    gateway: GatewayStatusView
    servers: tuple[McpServerView, ...]


class SkillVersionSpecInput(ContractModel):
    name_zh: Annotated[str, Field(strict=True, min_length=1, max_length=80)]
    name_en: Annotated[str, Field(strict=True, min_length=1, max_length=80)]
    summary_zh: Annotated[str, Field(strict=True, max_length=240)] = ""
    summary_en: Annotated[str, Field(strict=True, max_length=240)] = ""
    prompt_template_zh: Annotated[str, Field(strict=True, min_length=1, max_length=12000)]
    prompt_template_en: Annotated[str, Field(strict=True, min_length=1, max_length=12000)]
    output_format: SkillOutputFormat = "markdown"
    bound_mcp_tools: tuple[SkillMcpToolBinding, ...] = Field(default=(), max_length=16)
    changelog: Annotated[str, Field(strict=True, max_length=240)] = ""


class SkillCreateInput(ContractModel):
    slug: SkillSlug
    status: SkillStatus = "published"
    allowed_roles: tuple[RoleKey, ...] = Field(default=(), max_length=32)
    spec: SkillVersionSpecInput


class SkillMarkdownImportInput(ContractModel):
    raw_skill_md: Annotated[str, Field(strict=True, min_length=10, max_length=30000)]
    status: SkillStatus = "published"
    allowed_roles: tuple[RoleKey, ...] = Field(default=(), max_length=32)


class SkillCreateVersionInput(ContractModel):
    spec: SkillVersionSpecInput
    activate: StrictBool = True


class SkillActivateVersionInput(ContractModel):
    version: int = Field(ge=1)


class SkillGovernanceUpdateInput(ContractModel):
    status: SkillStatus
    allowed_roles: tuple[RoleKey, ...] = Field(default=(), max_length=32)


class SkillVersionView(ContractModel):
    version: int
    name_zh: str
    name_en: str
    summary_zh: str
    summary_en: str
    prompt_template_zh: str
    prompt_template_en: str
    output_format: SkillOutputFormat
    bound_mcp_tools: tuple[SkillMcpToolBinding, ...] = ()
    raw_skill_md: str
    changelog: str
    created_by: str
    created_at: str


class SkillAdminView(ContractModel):
    skill_id: Identifier
    slug: str
    command: str
    source_type: SkillSourceType
    status: SkillStatus
    active_version: int
    latest_version: int
    allowed_roles: tuple[str, ...] = ()
    current_version: SkillVersionView
    updated_at: str


class SkillDetailResponse(ContractModel):
    skill: SkillAdminView
    versions: tuple[SkillVersionView, ...]


class SkillAdminListResponse(ContractModel):
    gateway: GatewayStatusView
    skills: tuple[SkillAdminView, ...]
    roles: tuple[SalesRoleView, ...]
    servers: tuple[McpServerView, ...]


class AvailableSkillView(ContractModel):
    skill_id: Identifier
    slug: str
    command: str
    active_version: int
    name_zh: str
    name_en: str
    summary_zh: str
    summary_en: str
    output_format: SkillOutputFormat
    mcp_tool_count: int = 0


class AvailableSkillListResponse(ContractModel):
    skills: tuple[AvailableSkillView, ...]
