import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { basename } from 'node:path';

export interface SalesPilotClientOptions {
  endpointUrl: string;
  apiToken: string;
  timeoutMs: number;
}

export interface KnowledgeBaseSummary {
  knowledge_base_id: string;
  name: string;
  description: string;
  index_state: string;
  access_policy: string;
  active_index_version: string | null;
  embedding_model_id: string;
  text_model_name: string | null;
  vision_model_name: string | null;
}

export interface UploadedChatAttachment {
  attachment_id: string;
  filename: string;
  kind: 'image' | 'document';
  status: 'ready' | 'failed';
  media_type: string;
  size_bytes: number;
  error_message: string | null;
}

export interface TurnCitation {
  document_id: string;
  version: string;
  filename: string;
  knowledge_base_id: string;
  knowledge_base_name: string | null;
  page: number | null;
  section: string | null;
  excerpt: string;
}

export interface TurnManual {
  document_id: string;
  version: string;
  filename: string;
}

export interface TurnResponse {
  turn_id: string;
  conversation_id: string;
  created_at: string;
  status: 'recommended' | 'needs_input' | 'insufficient_evidence' | 'spec_query';
  answer: string;
  models: string[];
  citations: TurnCitation[];
  manuals: TurnManual[];
  has_report: boolean;
  knowledge_base_ids: string[];
  attachments: UploadedChatAttachment[];
  invoked_skill?: {
    slug: string;
    command: string;
    name_zh: string;
    name_en: string;
    version: number;
  } | null;
}

export interface RetrievalHitItem {
  chunk_id: string;
  document_id: string;
  version: string;
  filename: string;
  knowledge_base_id: string;
  page: number | null;
  section: string | null;
  text: string;
  score: number;
  vector_score?: number | null;
  bm25_score?: number | null;
  rerank_score?: number | null;
}

export interface RetrievalTestResponse {
  status: string;
  message: string;
  total: number;
  hits: RetrievalHitItem[];
}

export class SalesPilotHttpError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = 'SalesPilotHttpError';
    this.status = status;
    this.code = code;
  }
}

export function normalizeBaseUrl(raw: string): string {
  const trimmed = raw.trim().replace(/\/+$/, '');
  if (!trimmed) {
    throw new Error(
      'SalesPilot endpointUrl is not configured. Set plugin config endpointUrl or SALESPILOT_ENDPOINT_URL.',
    );
  }
  const parsed = new URL(trimmed);
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error(`Unsupported SalesPilot endpoint protocol: ${parsed.protocol}`);
  }
  return trimmed;
}

export function normalizeApiToken(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) {
    throw new Error(
      'SalesPilot apiToken is not configured. Generate a Personal Access Token in Workspace Settings or set SALESPILOT_API_TOKEN.',
    );
  }
  return trimmed;
}

function linkSignals(
  callerSignal: AbortSignal | undefined,
  timeoutMs: number,
): { signal: AbortSignal; cleanup: () => void } {
  const controller = new AbortController();
  const timer = setTimeout(() => {
    controller.abort(new DOMException(`SalesPilot request timed out after ${timeoutMs}ms`, 'TimeoutError'));
  }, timeoutMs);

  const onCallerAbort = () => {
    controller.abort(callerSignal?.reason ?? new DOMException('Aborted', 'AbortError'));
  };

  if (callerSignal) {
    if (callerSignal.aborted) {
      clearTimeout(timer);
      controller.abort(callerSignal.reason ?? new DOMException('Aborted', 'AbortError'));
      return { signal: controller.signal, cleanup: () => {} };
    }
    callerSignal.addEventListener('abort', onCallerAbort, { once: true });
  }

  return {
    signal: controller.signal,
    cleanup: () => {
      clearTimeout(timer);
      callerSignal?.removeEventListener('abort', onCallerAbort);
    },
  };
}

export class SalesPilotClient {
  private readonly baseUrl: string;
  private readonly apiToken: string;
  private readonly timeoutMs: number;

  constructor(options: SalesPilotClientOptions) {
    this.baseUrl = normalizeBaseUrl(options.endpointUrl);
    this.apiToken = normalizeApiToken(options.apiToken);
    this.timeoutMs = options.timeoutMs;
  }

  private async requestJson<T>(
    path: string,
    init: { method?: string; body?: unknown; signal?: AbortSignal } = {},
  ): Promise<T> {
    const { signal, cleanup } = linkSignals(init.signal, this.timeoutMs);
    try {
      const headers: Record<string, string> = {
        Authorization: `Bearer ${this.apiToken}`,
        Accept: 'application/json',
      };
      let payload: string | undefined;
      if (init.body !== undefined) {
        headers['Content-Type'] = 'application/json';
        payload = JSON.stringify(init.body);
      }
      const res = await fetch(`${this.baseUrl}/api/v1${path}`, {
        method: init.method ?? 'GET',
        headers,
        body: payload,
        signal,
      });
      if (!res.ok) {
        await this.throwApiError(res);
      }
      return (await res.json()) as T;
    } catch (err) {
      if (init.signal?.aborted) {
        throw err;
      }
      throw err;
    } finally {
      cleanup();
    }
  }

  private async requestText(path: string, signalArg?: AbortSignal): Promise<string> {
    const { signal, cleanup } = linkSignals(signalArg, this.timeoutMs);
    try {
      const res = await fetch(`${this.baseUrl}/api/v1${path}`, {
        method: 'GET',
        headers: {
          Authorization: `Bearer ${this.apiToken}`,
          Accept: 'text/markdown, text/plain, */*',
        },
        signal,
      });
      if (!res.ok) {
        await this.throwApiError(res);
      }
      return await res.text();
    } finally {
      cleanup();
    }
  }

  private async throwApiError(res: Response): Promise<never> {
    let code = `http_${res.status}`;
    let message = `${res.status} ${res.statusText}`;
    try {
      const data = (await res.json()) as { code?: string; message?: string };
      if (data?.code) code = data.code;
      if (data?.message) message = data.message;
    } catch {
      // keep default HTTP status message
    }
    throw new SalesPilotHttpError(res.status, code, `[SalesPilot ${code}] ${message}`);
  }

  async listKnowledgeBases(signal?: AbortSignal): Promise<KnowledgeBaseSummary[]> {
    return await this.requestJson<KnowledgeBaseSummary[]>('/library/knowledge-bases', { signal });
  }

  async uploadAttachment(
    filePath: string,
    conversationId: string,
    knowledgeBaseId: string,
    signal?: AbortSignal,
  ): Promise<UploadedChatAttachment> {
    const bytes = await readFile(filePath, { signal });
    const name = basename(filePath) || 'attachment.bin';
    const form = new FormData();
    form.set('conversation_id', conversationId);
    form.set('knowledge_base_id', knowledgeBaseId);
    form.set('file', new Blob([bytes]), name);

    const { signal: linkedSignal, cleanup } = linkSignals(signal, this.timeoutMs);
    try {
      const res = await fetch(`${this.baseUrl}/api/v1/recommendations/attachments`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${this.apiToken}`,
          Accept: 'application/json',
        },
        body: form,
        signal: linkedSignal,
      });
      if (!res.ok) {
        await this.throwApiError(res);
      }
      return (await res.json()) as UploadedChatAttachment;
    } finally {
      cleanup();
    }
  }

  async askSelection(
    params: {
      query: string;
      conversationId?: string;
      knowledgeBaseIds: string[];
      attachmentIds?: string[];
      skillSlug?: string;
      locale: 'zh-CN' | 'en-US';
    },
    signal?: AbortSignal,
  ): Promise<TurnResponse> {
    const conversationId = params.conversationId?.trim() || `dsh-${randomUUID().replace(/-/g, '').slice(0, 16)}`;
    const primaryKbId = params.knowledgeBaseIds[0] || 'default';
    const cleanSkill = params.skillSlug?.trim().replace(/^\/+/, '');
    const text = cleanSkill ? `/${cleanSkill} ${params.query.trim()}`.trim() : params.query.trim();

    return await this.requestJson<TurnResponse>('/recommendations/turns', {
      method: 'POST',
      body: {
        conversation_id: conversationId,
        client_request_id: `dsh-req-${randomUUID()}`,
        knowledge_base_id: primaryKbId,
        knowledge_base_ids: params.knowledgeBaseIds,
        text,
        attachment_ids: params.attachmentIds ?? [],
        locale: params.locale,
      },
      signal,
    });
  }

  async retrieveSpecs(
    params: {
      query: string;
      knowledgeBaseId: string;
      mode?: 'selection' | 'raw_retrieval';
      strategy?: 'hybrid' | 'vector' | 'bm25';
      topK?: number;
    },
    signal?: AbortSignal,
  ): Promise<RetrievalTestResponse> {
    return await this.requestJson<RetrievalTestResponse>('/recommendations/retrieve', {
      method: 'POST',
      body: {
        text: params.query.trim(),
        knowledge_base_id: params.knowledgeBaseId,
        mode: params.mode ?? 'raw_retrieval',
        strategy: params.strategy ?? 'hybrid',
        top_k: params.topK ?? 8,
      },
      signal,
    });
  }

  async getReportMarkdown(turnId: string, signal?: AbortSignal): Promise<string> {
    return await this.requestText(`/recommendations/history/${encodeURIComponent(turnId.trim())}/report.md`, signal);
  }
}
