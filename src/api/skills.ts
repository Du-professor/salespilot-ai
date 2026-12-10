import { jsonRequest, post, request } from "./salespilot";
import type { SalesRoleView } from "./salesRoles";

export type McpTransport = "streamable_http" | "sse";
export type McpAuthType = "none" | "bearer" | "api_key_header";
export type SkillStatus = "draft" | "published" | "disabled";
export type SkillSourceType = "builtin" | "custom" | "mcp_catalog";
export type SkillOutputFormat = "markdown" | "table" | "checklist";

export interface GatewayStatusView {
  mode: "auto" | "embedded" | "context_forge";
  active_driver: "embedded" | "context_forge";
  gateway_url: string | null;
  key_storage_ready: boolean;
  healthy: boolean;
  message: string;
}

export interface McpToolDescriptor {
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  read_only: boolean;
}

export interface SkillMcpToolBinding {
  server_id: string;
  server_name: string;
  tool_name: string;
}

export interface McpServerView {
  server_id: string;
  name: string;
  transport: McpTransport;
  endpoint_url: string;
  auth_type: McpAuthType;
  auth_header_name: string;
  has_secret: boolean;
  enabled: boolean;
  tools: McpToolDescriptor[];
  last_status: "untested" | "healthy" | "error";
  last_error: string | null;
  last_synced_at: string | null;
  updated_at: string;
}

export interface McpServerPayload {
  name: string;
  transport: McpTransport;
  endpoint_url: string;
  auth_type: McpAuthType;
  auth_header_name: string;
  secret?: string;
  clear_secret?: boolean;
  enabled: boolean;
}

export interface SkillVersionSpecInput {
  name_zh: string;
  name_en: string;
  summary_zh: string;
  summary_en: string;
  prompt_template_zh: string;
  prompt_template_en: string;
  output_format: SkillOutputFormat;
  bound_mcp_tools: SkillMcpToolBinding[];
  changelog: string;
}

export interface SkillVersionView extends SkillVersionSpecInput {
  version: number;
  raw_skill_md: string;
  created_by: string;
  created_at: string;
}

export interface SkillAdminView {
  skill_id: string;
  slug: string;
  command: string;
  source_type: SkillSourceType;
  status: SkillStatus;
  active_version: number;
  latest_version: number;
  allowed_roles: string[];
  current_version: SkillVersionView;
  updated_at: string;
}

export interface SkillDetailResponse {
  skill: SkillAdminView;
  versions: SkillVersionView[];
}

export interface SkillAdminListResponse {
  gateway: GatewayStatusView;
  skills: SkillAdminView[];
  roles: SalesRoleView[];
  servers: McpServerView[];
}

export interface AvailableSkillView {
  skill_id: string;
  slug: string;
  command: string;
  active_version: number;
  name_zh: string;
  name_en: string;
  summary_zh: string;
  summary_en: string;
  output_format: SkillOutputFormat;
  mcp_tool_count: number;
}

export const skillsApi = {
  async available(): Promise<{ skills: AvailableSkillView[] }> {
    return (await request("/skills/available")).json();
  },
  async listAdmin(): Promise<SkillAdminListResponse> {
    return (await request("/skills")).json();
  },
  async detail(skillId: string): Promise<SkillDetailResponse> {
    return (await request(`/skills/${encodeURIComponent(skillId)}`)).json();
  },
  async createSkill(payload: {
    slug: string;
    status: SkillStatus;
    allowed_roles: string[];
    spec: SkillVersionSpecInput;
  }): Promise<SkillDetailResponse> {
    return (await request("/skills", post(payload))).json();
  },
  async importMarkdown(payload: {
    raw_skill_md: string;
    status: SkillStatus;
    allowed_roles: string[];
  }): Promise<SkillDetailResponse> {
    return (await request("/skills/import-md", post(payload))).json();
  },
  async syncBuiltinCatalog(): Promise<SkillAdminListResponse> {
    return (await request("/skills/sync-catalog", post({}))).json();
  },
  async updateGovernance(
    skillId: string,
    payload: { status: SkillStatus; allowed_roles: string[] },
  ): Promise<SkillDetailResponse> {
    return (await request(`/skills/${encodeURIComponent(skillId)}`, jsonRequest(payload, "PATCH"))).json();
  },
  async createVersion(
    skillId: string,
    payload: { spec: SkillVersionSpecInput; activate: boolean },
  ): Promise<SkillDetailResponse> {
    return (await request(`/skills/${encodeURIComponent(skillId)}/versions`, post(payload))).json();
  },
  async activateVersion(skillId: string, version: number): Promise<SkillDetailResponse> {
    return (await request(`/skills/${encodeURIComponent(skillId)}/activate-version`, post({ version }))).json();
  },
  async deleteSkill(skillId: string): Promise<void> {
    await request(`/skills/${encodeURIComponent(skillId)}`, { method: "DELETE" });
  },
  async listServers(): Promise<{ gateway: GatewayStatusView; servers: McpServerView[] }> {
    return (await request("/mcp-servers")).json();
  },
  async createServer(payload: McpServerPayload): Promise<McpServerView> {
    return (await request("/mcp-servers", post(payload))).json();
  },
  async updateServer(serverId: string, payload: McpServerPayload): Promise<McpServerView> {
    return (await request(`/mcp-servers/${encodeURIComponent(serverId)}`, jsonRequest(payload, "PUT"))).json();
  },
  async syncServer(serverId: string): Promise<McpServerView> {
    return (await request(`/mcp-servers/${encodeURIComponent(serverId)}/sync`, post({}))).json();
  },
  async deleteServer(serverId: string): Promise<void> {
    await request(`/mcp-servers/${encodeURIComponent(serverId)}`, { method: "DELETE" });
  },
};
