import { jsonRequest, request } from "./salespilot";
import type { AppLocale } from "../i18n";

export interface UserPreferences {
  locale: AppLocale;
  default_knowledge_base_id: string | null;
  slash_hint_enabled: boolean;
}

export const preferencesApi = {
  async get(): Promise<UserPreferences> {
    return (await request("/preferences")).json();
  },
  async update(payload: UserPreferences): Promise<UserPreferences> {
    return (await request("/preferences", jsonRequest(payload, "PUT"))).json();
  },
};
