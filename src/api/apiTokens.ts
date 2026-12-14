import { jsonRequest, request } from "./salespilot";

export interface ApiTokenView {
  token_id: string;
  name: string;
  token_prefix: string;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  active: boolean;
}

export interface ApiTokenCreatedView extends ApiTokenView {
  token: string;
}

export interface ApiTokenCreateInput {
  name: string;
  expires_in_days: number | null;
}

export const apiTokensApi = {
  async list(): Promise<ApiTokenView[]> {
    return (await request("/api-tokens")).json();
  },
  async create(payload: ApiTokenCreateInput): Promise<ApiTokenCreatedView> {
    return (await request("/api-tokens", jsonRequest(payload, "POST"))).json();
  },
  async revoke(tokenId: string): Promise<void> {
    await request(`/api-tokens/${encodeURIComponent(tokenId)}`, { method: "DELETE" });
  },
};
