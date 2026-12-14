import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import type { Context } from '@deepseek-ai/cordis';
import {
  BUNDLED_SKILL_RANK,
  type SkillCandidate,
  type SkillDefinition,
  type SkillProvider,
} from '@deepseek-ai/dsh-skill';
import { defineTool } from '@deepseek-ai/dsh-tools';
import z from '@deepseek-ai/schemastery';
import { SalesPilotClient } from './client-api.js';

export const name = 'salespilot';
export const inject = ['tools'] as const;

export interface SalesPilotPluginConfig {
  endpointUrl: string;
  apiToken: string;
  defaultKnowledgeBaseIds: string[];
  defaultLocale: 'zh-CN' | 'en-US';
  timeoutMs: number;
  registerBundledSkills: boolean;
}

export const Config = z.object({
  endpointUrl: z
    .string()
    .default('')
    .description('SalesPilot AI server URL (falls back to SALESPILOT_ENDPOINT_URL env var).'),
  apiToken: z
    .string()
    .role('secret')
    .default('')
    .description('SalesPilot Personal Access Token sp_pat_... (falls back to SALESPILOT_API_TOKEN env var).'),
  defaultKnowledgeBaseIds: z
    .array(z.string())
    .default([])
    .description('Default knowledge base IDs used when knowledgeBaseIds is omitted in salespilot_ask.'),
  defaultLocale: z
    .union(['zh-CN', 'en-US'])
    .default('zh-CN')
    .description('Default response locale passed to SalesPilot selection endpoints.'),
  timeoutMs: z
    .number()
    .min(1000)
    .max(300000)
    .default(60000)
    .description('HTTP request timeout in milliseconds (1000-300000).'),
  registerBundledSkills: z
    .boolean()
    .default(true)
    .description('Register the 5 bundled SalesPilot pre-sales workflow skills on ctx.skills.'),
});

const SKILL_SPECS = [
  {
    name: 'salespilot-bom',
    description:
      'Build a structured BOM and accessory compatibility checklist backed by SalesPilot product manuals.',
    dir: 'salespilot-bom',
  },
  {
    name: 'salespilot-compare',
    description:
      'Generate a multi-model specification comparison matrix with exact manual citations from SalesPilot.',
    dir: 'salespilot-compare',
  },
  {
    name: 'salespilot-compliance',
    description:
      'Verify RFP/tender technical clauses line-by-line against SalesPilot manuals and flag partial deviations.',
    dir: 'salespilot-compliance',
  },
  {
    name: 'salespilot-objection',
    description:
      'Draft evidence-backed technical pre-sales responses to customer objections using SalesPilot manuals.',
    dir: 'salespilot-objection',
  },
  {
    name: 'salespilot-rfq-parse',
    description:
      'Extract structured selection parameters, hard constraints, and follow-up questions from RFQ inputs.',
    dir: 'salespilot-rfq-parse',
  },
] as const;

const SKILLS_DIR_URL = new URL('../skills/', import.meta.url);
const PROVIDER_NAME = 'salespilot-bundled';

function createBundledSkillProvider(): SkillProvider {
  const candidates: SkillCandidate[] = SKILL_SPECS.map((spec) => {
    const dirUrl = new URL(`${spec.dir}/`, SKILLS_DIR_URL);
    const mdUrl = new URL('SKILL.md', dirUrl);
    return {
      name: spec.name,
      description: spec.description,
      invocation: { modelInvocable: true, userInvocable: true },
      provider: PROVIDER_NAME,
      source: 'bundled',
      resourceBase: {
        kind: 'directory',
        path: fileURLToPath(dirUrl),
      },
      rank: BUNDLED_SKILL_RANK,
      locator: mdUrl,
    };
  });

  return {
    name: PROVIDER_NAME,
    list: () => Promise.resolve(candidates),
    async get(candidate, options): Promise<SkillDefinition | undefined> {
      const matched = candidates.find((item) => item.name === candidate.name);
      if (!matched) return undefined;
      const content = await readFile(matched.locator as URL, {
        encoding: 'utf8',
        signal: options.signal,
      });
      return {
        name: matched.name,
        description: matched.description,
        invocation: matched.invocation,
        provider: matched.provider,
        source: matched.source,
        resourceBase: matched.resourceBase,
        content,
      };
    },
  };
}

function resolveClient(config: Partial<SalesPilotPluginConfig>): SalesPilotClient {
  const endpointUrl = (config.endpointUrl || process.env.SALESPILOT_ENDPOINT_URL || '').trim();
  const apiToken = (config.apiToken || process.env.SALESPILOT_API_TOKEN || '').trim();
  return new SalesPilotClient({
    endpointUrl,
    apiToken,
    timeoutMs: config.timeoutMs ?? 60000,
  });
}

function formatCitationLine(item: {
  knowledgeBaseName: string;
  filename: string;
  version: string;
  page: number;
  section: string;
}): string {
  const prefix = item.knowledgeBaseName ? `[${item.knowledgeBaseName}] ` : '';
  const pagePart = item.page > 0 ? `p.${item.page}` : 'page n/a';
  const secPart = item.section ? ` · ${item.section}` : '';
  return `- ${prefix}${item.filename} (${item.version}, ${pagePart}${secPart})`;
}

export function apply(ctx: Context, config: SalesPilotPluginConfig): void {
  const listKbsTool = defineTool({
    name: 'salespilot_list_kbs',
    description:
      'List all SalesPilot AI knowledge bases accessible to the configured user token, including index readiness and bound model names.',
    parameters: {},
    isConcurrencySafe: () => true,
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          knowledgeBases: {
            type: 'array',
            required: true,
            items: {
              type: 'object',
              additionalProperties: false,
              properties: {
                id: { type: 'string', required: true },
                name: { type: 'string', required: true },
                description: { type: 'string', required: true },
                indexState: { type: 'string', required: true },
                accessPolicy: { type: 'string', required: true },
                activeIndexVersion: { type: 'string', required: true },
                embeddingModelId: { type: 'string', required: true },
              },
            },
          },
        },
      },
      render: (_args, value) => {
        if (!value.knowledgeBases.length) {
          return [{ type: 'text', text: 'No accessible SalesPilot knowledge bases found for this token.' }];
        }
        const lines = value.knowledgeBases.map(
          (kb) =>
            `- **${kb.name}** (\`${kb.id}\`) · state=${kb.indexState} · policy=${kb.accessPolicy}${
              kb.description ? ` — ${kb.description}` : ''
            }`,
        );
        return [{ type: 'text', text: `Accessible SalesPilot knowledge bases:\n${lines.join('\n')}` }];
      },
    },
    async execute(_args, exec) {
      const client = resolveClient(config);
      const list = await client.listKnowledgeBases(exec.signal);
      return {
        knowledgeBases: list.map((kb) => ({
          id: kb.knowledge_base_id,
          name: kb.name,
          description: kb.description ?? '',
          indexState: kb.index_state,
          accessPolicy: kb.access_policy,
          activeIndexVersion: kb.active_index_version ?? '',
          embeddingModelId: kb.embedding_model_id,
        })),
      };
    },
  });

  const askTool = defineTool({
    name: 'salespilot_ask',
    description:
      'Run grounded enterprise product selection, VLM fault troubleshooting, or presales skill execution against one or more SalesPilot AI knowledge bases. Supports follow-up conversationId, slash skill slug (bom, compare, compliance, objection, rfq-parse), and local file/image attachmentPaths.',
    parameters: {
      query: {
        type: 'string',
        required: true,
        description: 'Customer requirement, fault symptom, or technical question.',
      },
      knowledgeBaseIds: {
        type: 'array',
        items: { type: 'string' },
        description:
          'Target knowledge base IDs (defaults to plugin defaultKnowledgeBaseIds or ["default"]).',
      },
      conversationId: {
        type: 'string',
        description: 'Optional conversationId returned by a previous call to continue multi-turn context.',
      },
      skill: {
        type: 'string',
        description: 'Optional SalesPilot slash skill slug (e.g. "bom", "compare", "compliance", "objection", "rfq-parse").',
      },
      attachmentPaths: {
        type: 'array',
        items: { type: 'string' },
        description:
          'Optional absolute local file paths (PDF, DOCX, XLSX, TXT, PNG, JPG, WEBP) uploaded ephemerally to the conversation.',
      },
      locale: {
        type: 'string',
        enum: ['zh-CN', 'en-US'],
        description: 'Response locale override (zh-CN or en-US).',
      },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          turnId: { type: 'string', required: true },
          conversationId: { type: 'string', required: true },
          status: { type: 'string', required: true },
          answer: { type: 'string', required: true },
          models: { type: 'array', required: true, items: { type: 'string' } },
          hasReport: { type: 'boolean', required: true },
          invokedSkill: { type: 'string', required: true },
          citations: {
            type: 'array',
            required: true,
            items: {
              type: 'object',
              additionalProperties: false,
              properties: {
                documentId: { type: 'string', required: true },
                version: { type: 'string', required: true },
                filename: { type: 'string', required: true },
                knowledgeBaseId: { type: 'string', required: true },
                knowledgeBaseName: { type: 'string', required: true },
                page: { type: 'integer', required: true },
                section: { type: 'string', required: true },
                excerpt: { type: 'string', required: true },
              },
            },
          },
          manuals: {
            type: 'array',
            required: true,
            items: {
              type: 'object',
              additionalProperties: false,
              properties: {
                documentId: { type: 'string', required: true },
                version: { type: 'string', required: true },
                filename: { type: 'string', required: true },
              },
            },
          },
        },
      },
      render: (_args, value) => {
        const blocks: string[] = [value.answer];
        if (value.models.length) {
          blocks.push(`**Recommended Models:** ${value.models.join(', ')}`);
        }
        if (value.citations.length) {
          const cites = value.citations.map(
            (c) => `${formatCitationLine(c)}\n  > ${c.excerpt.replace(/\s+/g, ' ').trim()}`,
          );
          blocks.push(`**Manual Citations:**\n${cites.join('\n')}`);
        }
        blocks.push(
          `_turnId=\`${value.turnId}\` · conversationId=\`${value.conversationId}\` · status=${value.status}${
            value.hasReport ? ' · Markdown report available via salespilot_get_report' : ''
          }_`,
        );
        return [{ type: 'text', text: blocks.join('\n\n') }];
      },
    },
    async execute(args, exec) {
      const client = resolveClient(config);
      const kbIds =
        args.knowledgeBaseIds && args.knowledgeBaseIds.length > 0
          ? args.knowledgeBaseIds
          : config.defaultKnowledgeBaseIds.length > 0
            ? config.defaultKnowledgeBaseIds
            : ['default'];
      const conversationId = args.conversationId?.trim() || `dsh-${randomUUID().replace(/-/g, '').slice(0, 16)}`;

      const attachmentIds: string[] = [];
      if (args.attachmentPaths && args.attachmentPaths.length > 0) {
        const primaryKb = kbIds[0] || 'default';
        for (const filePath of args.attachmentPaths) {
          const uploaded = await client.uploadAttachment(filePath, conversationId, primaryKb, exec.signal);
          attachmentIds.push(uploaded.attachment_id);
        }
      }

      const res = await client.askSelection(
        {
          query: args.query,
          conversationId,
          knowledgeBaseIds: kbIds,
          attachmentIds,
          skillSlug: args.skill,
          locale: args.locale === 'en-US' || args.locale === 'zh-CN' ? args.locale : config.defaultLocale,
        },
        exec.signal,
      );

      return {
        turnId: res.turn_id,
        conversationId: res.conversation_id,
        status: res.status,
        answer: res.answer,
        models: res.models ?? [],
        hasReport: Boolean(res.has_report),
        invokedSkill: res.invoked_skill?.slug ?? '',
        citations: (res.citations ?? []).map((c) => ({
          documentId: c.document_id,
          version: c.version,
          filename: c.filename,
          knowledgeBaseId: c.knowledge_base_id,
          knowledgeBaseName: c.knowledge_base_name ?? '',
          page: typeof c.page === 'number' ? c.page : 0,
          section: c.section ?? '',
          excerpt: c.excerpt,
        })),
        manuals: (res.manuals ?? []).map((m) => ({
          documentId: m.document_id,
          version: m.version,
          filename: m.filename,
        })),
      };
    },
  });

  const retrieveTool = defineTool({
    name: 'salespilot_retrieve_specs',
    description:
      'Retrieve raw manual text excerpts and relevance scores directly from a SalesPilot AI knowledge base while enforcing the caller token Casbin RBAC clearance.',
    parameters: {
      query: {
        type: 'string',
        required: true,
        description: 'Specification keyword, error code, or part number to look up.',
      },
      knowledgeBaseId: {
        type: 'string',
        description: 'Target knowledge base ID (defaults to first defaultKnowledgeBaseId or "default").',
      },
      strategy: {
        type: 'string',
        enum: ['hybrid', 'vector', 'bm25'],
        description: 'Retrieval strategy (default "hybrid").',
      },
      topK: {
        type: 'integer',
        description: 'Number of chunks to return (1-32, default 8).',
      },
    },
    isConcurrencySafe: () => true,
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          status: { type: 'string', required: true },
          message: { type: 'string', required: true },
          total: { type: 'integer', required: true },
          hits: {
            type: 'array',
            required: true,
            items: {
              type: 'object',
              additionalProperties: false,
              properties: {
                chunkId: { type: 'string', required: true },
                documentId: { type: 'string', required: true },
                version: { type: 'string', required: true },
                filename: { type: 'string', required: true },
                knowledgeBaseId: { type: 'string', required: true },
                page: { type: 'integer', required: true },
                section: { type: 'string', required: true },
                score: { type: 'number', required: true },
                text: { type: 'string', required: true },
              },
            },
          },
        },
      },
      render: (_args, value) => {
        if (!value.hits.length) {
          return [{ type: 'text', text: `No matching manual chunks found (${value.message}).` }];
        }
        const rows = value.hits.map(
          (h, idx) =>
            `${idx + 1}. **${h.filename}** (${h.version}, p.${h.page || '?'}${
              h.section ? ` · ${h.section}` : ''
            }, score=${h.score.toFixed(3)})\n   ${h.text.replace(/\s+/g, ' ').trim()}`,
        );
        return [{ type: 'text', text: `Retrieved ${value.hits.length}/${value.total} chunks:\n${rows.join('\n')}` }];
      },
    },
    async execute(args, exec) {
      const client = resolveClient(config);
      const kbId = args.knowledgeBaseId?.trim() || config.defaultKnowledgeBaseIds[0] || 'default';
      const topK =
        typeof args.topK === 'number' && Number.isFinite(args.topK)
          ? Math.max(1, Math.min(32, Math.trunc(args.topK)))
          : 8;
      const res = await client.retrieveSpecs(
        {
          query: args.query,
          knowledgeBaseId: kbId,
          mode: 'raw_retrieval',
          strategy:
            args.strategy === 'vector' || args.strategy === 'bm25' || args.strategy === 'hybrid'
              ? args.strategy
              : 'hybrid',
          topK,
        },
        exec.signal,
      );
      return {
        status: res.status,
        message: res.message,
        total: res.total,
        hits: (res.hits ?? []).map((h) => ({
          chunkId: h.chunk_id,
          documentId: h.document_id,
          version: h.version,
          filename: h.filename,
          knowledgeBaseId: h.knowledge_base_id,
          page: typeof h.page === 'number' ? h.page : 0,
          section: h.section ?? '',
          score: h.score,
          text: h.text,
        })),
      };
    },
  });

  const getReportTool = defineTool({
    name: 'salespilot_get_report',
    description:
      'Fetch the archived Markdown selection report (with recommended models, explanation, and manual citations) for a SalesPilot turnId.',
    parameters: {
      turnId: {
        type: 'string',
        required: true,
        description: 'Turn ID returned by salespilot_ask when hasReport is true.',
      },
    },
    isConcurrencySafe: () => true,
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          turnId: { type: 'string', required: true },
          markdown: { type: 'string', required: true },
        },
      },
      render: (_args, value) => [{ type: 'text', text: value.markdown }],
    },
    async execute(args, exec) {
      const client = resolveClient(config);
      const markdown = await client.getReportMarkdown(args.turnId, exec.signal);
      return {
        turnId: args.turnId,
        markdown,
      };
    },
  });

  ctx.tools.register(listKbsTool);
  ctx.tools.register(askTool);
  ctx.tools.register(retrieveTool);
  ctx.tools.register(getReportTool);

  if (config.registerBundledSkills !== false) {
    ctx.inject(['skills'], (skillCtx) => {
      skillCtx.skills.registerProvider(() => createBundledSkillProvider());
    });
  }
}

export default {
  name,
  inject,
  Config,
  apply,
};
