export type LoginPortal = "sales" | "admin";
export type AccountRole = "admin" | "sales" | "catalog_viewer";
export type DocumentAccessLevel = "standard" | "internal" | "confidential";

export interface SessionUser {
  org_id: string;
  user_id: string;
  username: string;
  role?: AccountRole;
  can_manage_workspace: boolean;
  groups?: string[];
  sales_roles?: string[];
  permissions?: string[];
  max_access_level?: DocumentAccessLevel;
}
export interface UploadedFile { filename: string; content_base64: string }
export interface CaptchaChallenge {
  captcha_id: string;
  image_data_uri: string;
  expires_in: number;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly retryAfter: number | null = null,
    readonly captchaRequired: boolean = false,
  ) {
    super(message);
  }
}

export async function request(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch("/api/v1" + path, { ...init, credentials: "same-origin" });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const rawRetryAfter = response.headers.get("Retry-After");
    const parsedRetryAfter = rawRetryAfter ? Number.parseInt(rawRetryAfter, 10) : Number.NaN;
    const retryAfter = Number.isFinite(parsedRetryAfter) && parsedRetryAfter > 0 ? parsedRetryAfter : null;
    const captchaRequired =
      response.headers.get("X-Captcha-Required") === "true"
      || body?.code === "captcha_required"
      || body?.code === "captcha_invalid";
    throw new ApiError(
      response.status,
      body?.code ?? "request_failed",
      body?.message ?? "请求失败，请稍后重试。",
      retryAfter,
      captchaRequired,
    );
  }
  return response;
}

export function jsonRequest(body: unknown, method: "POST" | "PATCH" | "PUT" = "POST"): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export const post = (body: unknown) => jsonRequest(body);

export const salespilot = {
  async fetchCaptcha(portal?: LoginPortal): Promise<CaptchaChallenge> {
    const payload = portal ? { portal } : {};
    return (await request("/session/captcha", post(payload))).json();
  },
  async login(
    username: string,
    password: string,
    portal?: LoginPortal,
    captcha?: { id: string; answer: string },
  ): Promise<SessionUser> {
    const payload: Record<string, string> = { username, password };
    if (portal) payload.portal = portal;
    if (captcha) {
      payload.captcha_id = captcha.id;
      payload.captcha_answer = captcha.answer;
    }
    return (await request("/session", post(payload))).json();
  },
  async session(): Promise<SessionUser> {
    return (await request("/session")).json();
  },
  async logout(): Promise<void> {
    await request("/session", { method: "DELETE" });
  },
};
