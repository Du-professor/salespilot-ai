import { jsonRequest, post, request, type DocumentAccessLevel } from "./salespilot";

export interface SalesRolePermissions {
  can_use_selection: boolean;
  can_view_history: boolean;
  can_export_reports: boolean;
  can_download_manuals: boolean;
  can_use_training: boolean;
}

export interface SalesRoleView {
  role_key: string;
  name_zh: string;
  name_en: string;
  description: string;
  permissions: SalesRolePermissions;
  max_access_level?: DocumentAccessLevel;
  knowledge_base_ids: string[];
  member_count: number;
  updated_at: string;
}

export interface KnowledgeBasePolicySummary {
  knowledge_base_id: string;
  name: string;
  access_policy: "org_published" | "restricted";
}

export interface SalesRoleListResponse {
  roles: SalesRoleView[];
  knowledge_bases: KnowledgeBasePolicySummary[];
}

export interface SalesRoleInput {
  role_key?: string;
  name_zh: string;
  name_en: string;
  description: string;
  permissions: SalesRolePermissions;
  max_access_level?: DocumentAccessLevel;
  knowledge_base_ids: string[];
}

export const salesRolesApi = {
  async list(): Promise<SalesRoleListResponse> {
    return (await request("/sales-roles")).json();
  },
  async create(input: Required<SalesRoleInput>): Promise<SalesRoleView> {
    return (await request("/sales-roles", post(input))).json();
  },
  async update(roleKey: string, input: Omit<SalesRoleInput, "role_key">): Promise<SalesRoleView> {
    return (await request(`/sales-roles/${encodeURIComponent(roleKey)}`, jsonRequest(input, "PUT"))).json();
  },
  async remove(roleKey: string): Promise<void> {
    await request(`/sales-roles/${encodeURIComponent(roleKey)}`, { method: "DELETE" });
  },
  async setKnowledgeBasePolicy(
    knowledgeBaseId: string,
    accessPolicy: "org_published" | "restricted",
  ): Promise<void> {
    const current: {
      access_policy: "org_published" | "restricted";
      grants: Array<{ subject_type: string; subject_id: string }>;
    } = await (await request(`/library/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/acl`)).json();
    await request(
      `/library/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/acl`,
      jsonRequest({ access_policy: accessPolicy, grants: current.grants ?? [] }, "PUT"),
    );
  },
};
