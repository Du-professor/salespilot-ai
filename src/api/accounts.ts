import { jsonRequest, post, request, type AccountRole } from "./salespilot";

export interface EmployeeAccount {
  user_id: string;
  username: string;
  role: AccountRole;
  can_manage_workspace: boolean;
  auth_type: "password" | "oidc";
  sales_roles: string[];
  disabled?: boolean;
  is_current_user: boolean;
}

export interface CreateEmployeeInput {
  username: string;
  role: AccountRole;
  password: string;
  sales_roles?: string[];
}

export interface ResetPasswordResult {
  user_id: string;
  username: string;
  revoked_sessions: number;
  self_reset: boolean;
}

export const accountsApi = {
  async list(): Promise<{ accounts: EmployeeAccount[] }> {
    return (await request("/accounts")).json();
  },
  async create(input: CreateEmployeeInput): Promise<EmployeeAccount> {
    return (await request("/accounts", post(input))).json();
  },
  async resetPassword(userId: string, password: string): Promise<ResetPasswordResult> {
    return (await request(`/accounts/${encodeURIComponent(userId)}/reset-password`, post({ password }))).json();
  },
  async updateSalesRoles(userId: string, salesRoles: string[]): Promise<EmployeeAccount> {
    return (
      await request(`/accounts/${encodeURIComponent(userId)}/sales-roles`, jsonRequest({ sales_roles: salesRoles }, "PUT"))
    ).json();
  },
  async updateAccount(userId: string, payload: { role?: AccountRole; disabled?: boolean }): Promise<EmployeeAccount> {
    return (await request(`/accounts/${encodeURIComponent(userId)}`, jsonRequest(payload, "PATCH"))).json();
  },
  async deleteAccount(userId: string): Promise<void> {
    await request(`/accounts/${encodeURIComponent(userId)}`, { method: "DELETE" });
  },
};
