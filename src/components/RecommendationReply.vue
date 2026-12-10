<script setup lang="ts">
import { computed, ref } from "vue";
import {
  IconBolt, IconBook2, IconChevronDown, IconDownload, IconFileDownload,
  IconFileText, IconLoader2, IconPaperclip, IconSparkles,
} from "@tabler/icons-vue";
import { ragWorkspace, workspaceError, type RecommendationTurn } from "../api/ragWorkspace";
import { bi, locale, t } from "../i18n";

const props = withDefaults(defineProps<{
  reply: RecommendationTurn;
  variant?: "chat" | "history";
  canDownloadManuals?: boolean;
  canExportReports?: boolean;
}>(), {
  variant: "chat",
  canDownloadManuals: true,
  canExportReports: true,
});
const emit = defineEmits<{ expired: [] }>();
const error = ref("");
const downloadingKey = ref<string | null>(null);

const answerParagraphs = computed(() =>
  props.reply.answer
    .replace(/\r\n/g, "\n")
    .split(/\n{2,}/)
    .map(block => block.trim())
    .filter(Boolean),
);

type ExcerptBlock =
  | { type: "table"; headers: string[]; rows: string[][] }
  | { type: "list"; items: string[] }
  | { type: "paragraph"; lines: string[] };

function isTableSeparatorLine(line: string): boolean {
  const cleaned = line.trim().replace(/^\|/, "").replace(/\|$/, "").trim();
  if (!cleaned) return false;
  return cleaned.split("|").every(cell => /^:?-{2,}:?$/.test(cell.trim()));
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map(cell => cell.trim());
}

function isTableCandidate(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes("|")) return false;
  const cells = splitTableRow(trimmed);
  return cells.length >= 2 && cells.some(Boolean);
}

function isListLine(line: string): boolean {
  return /^\s*(?:[-*•·]|\d+[.)、])\s+\S/.test(line);
}

function stripListMarker(line: string): string {
  return line.replace(/^\s*(?:[-*•·])\s+/, "").trim();
}

function parseExcerpt(raw: string): ExcerptBlock[] {
  const lines = raw.replace(/\r\n/g, "\n").split("\n");
  const blocks: ExcerptBlock[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }

    // 识别 Markdown / 竖线分隔表格，保留全部单元格文本（兼容单行表格摘录与多行表格）
    if (isTableCandidate(line)) {
      const tableLines: string[] = [];
      while (i < lines.length && isTableCandidate(lines[i])) {
        tableLines.push(lines[i]);
        i += 1;
      }
      const firstLine = tableLines[0].trim();
      const singlePipedRow = tableLines.length === 1 && firstLine.startsWith("|") && firstLine.endsWith("|");
      if (tableLines.length >= 2 || singlePipedRow) {
        const parsedRows: string[][] = [];
        let hasSep = false;
        for (const tLine of tableLines) {
          if (isTableSeparatorLine(tLine)) {
            hasSep = true;
            continue;
          }
          parsedRows.push(splitTableRow(tLine));
        }
        if (parsedRows.length >= 1) {
          const headers = hasSep && parsedRows.length >= 2 ? parsedRows[0] : [];
          const rows = headers.length ? parsedRows.slice(1) : parsedRows;
          blocks.push({ type: "table", headers, rows });
          continue;
        }
      }
      blocks.push({ type: "paragraph", lines: tableLines });
      continue;
    }

    // 识别列表条目
    if (isListLine(line)) {
      const items: string[] = [];
      while (i < lines.length && isListLine(lines[i])) {
        items.push(stripListMarker(lines[i]));
        i += 1;
      }
      blocks.push({ type: "list", items });
      continue;
    }

    // 普通段落
    const paraLines: string[] = [];
    while (i < lines.length && lines[i].trim() && !isTableCandidate(lines[i]) && !isListLine(lines[i])) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    if (paraLines.length) {
      blocks.push({ type: "paragraph", lines: paraLines });
    }
  }

  return blocks;
}

const formattedCitations = computed(() =>
  props.reply.citations.map(source => ({
    source,
    blocks: parseExcerpt(source.excerpt),
  })),
);

async function download(key: string, action: () => Promise<void>) {
  downloadingKey.value = key;
  error.value = "";
  try {
    await action();
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    downloadingKey.value = null;
  }
}
</script>

<template>
  <div class="reply" :class="{ 'reply--history': variant === 'history' }">
    <div v-if="reply.invoked_skill" class="reply-skill-banner">
      <span class="reply-skill-pill">
        <IconBolt :size="13" aria-hidden="true" />
        <code>{{ reply.invoked_skill.command }}</code>
        <span>{{ locale === "en-US" ? reply.invoked_skill.name_en : reply.invoked_skill.name_zh }}</span>
        <small>v{{ reply.invoked_skill.version }}</small>
      </span>
      <span v-if="reply.invoked_skill.mcp_tools_called?.length" class="reply-skill-mcp">
        {{ t("chat.mcpToolsCalled", { tools: reply.invoked_skill.mcp_tools_called.join(", ") }) }}
      </span>
    </div>
    <p v-if="variant !== 'history' && reply.models.length" class="reply-models">{{ reply.models.join(" · ") }}</p>

    <section class="reply-section reply-conclusion" :aria-label="variant === 'history' ? t('chat.conclusionTitle') : undefined">
      <h3 v-if="variant === 'history'" class="reply-section-title">
        <IconSparkles :size="14" :stroke="1.9" aria-hidden="true" />
        <span>{{ t("chat.conclusionTitle") }}</span>
      </h3>
      <div class="reply-text">
        <p v-for="(paragraph, idx) in answerParagraphs" :key="idx">{{ paragraph }}</p>
      </div>
    </section>

    <section v-if="reply.citations.length" class="reply-section reply-sources-wrap" :aria-label="t('chat.citationsTitle')">
      <details class="reply-sources">
        <summary class="reply-sources-trigger">
          <span class="reply-sources-trigger-left">
            <IconBook2 :size="15" :stroke="1.8" aria-hidden="true" />
            <span>{{ t("chat.citationsTitle") }}</span>
            <span class="reply-sources-count">{{ reply.citations.length }}</span>
          </span>
          <IconChevronDown :size="15" :stroke="2" class="reply-sources-chevron" aria-hidden="true" />
        </summary>
        <ul class="reply-sources-list">
          <li v-for="({ source, blocks }, index) in formattedCitations" :key="index" class="reply-source-item">
            <div class="reply-source-head">
              <span class="reply-source-file">
                <IconFileText :size="14" :stroke="1.8" aria-hidden="true" />
                <strong>{{ source.filename }}</strong>
              </span>
              <span class="reply-source-badges">
                <span v-if="source.knowledge_base_name" class="reply-source-badge is-kb">{{ source.knowledge_base_name }}</span>
                <span class="reply-source-badge is-version">{{ source.version }}</span>
                <span v-if="source.page" class="reply-source-badge">{{ bi(`第 ${source.page} 页`, `p.${source.page}`) }}</span>
                <span v-if="source.section" class="reply-source-badge is-section">{{ source.section }}</span>
              </span>
            </div>
            <blockquote class="reply-source-excerpt">
              <template v-for="(block, bIdx) in blocks" :key="bIdx">
                <div v-if="block.type === 'table'" class="reply-excerpt-table-wrap">
                  <table class="reply-excerpt-table"
                    :class="{ 'reply-excerpt-table--kv': !block.headers.length && block.rows.every(r => r.length === 2) }">
                    <thead v-if="block.headers.length">
                      <tr>
                        <th v-for="(cell, cIdx) in block.headers" :key="cIdx">{{ cell }}</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr v-for="(row, rIdx) in block.rows" :key="rIdx">
                        <td v-for="(cell, cIdx) in row" :key="cIdx">{{ cell }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <ul v-else-if="block.type === 'list'" class="reply-excerpt-list">
                  <li v-for="(item, lIdx) in block.items" :key="lIdx">{{ item }}</li>
                </ul>
                <p v-else class="reply-excerpt-paragraph">{{ block.lines.join("\n") }}</p>
              </template>
            </blockquote>
          </li>
        </ul>
      </details>
    </section>

    <section v-if="reply.manuals.length || reply.has_report" class="reply-section reply-deliverables"
      :aria-label="t('chat.deliverablesTitle')">
      <h3 v-if="variant === 'history'" class="reply-section-title">
        <IconPaperclip :size="14" :stroke="1.9" aria-hidden="true" />
        <span>{{ t("chat.deliverablesTitle") }}</span>
      </h3>
      <div class="reply-downloads">
        <button v-if="reply.has_report" class="reply-report-btn" type="button"
          :disabled="downloadingKey !== null || !canExportReports"
          :title="!canExportReports ? t('chat.reportPermissionDenied') : undefined"
          :aria-busy="downloadingKey === 'report' || undefined"
          @click="download('report', () => ragWorkspace.downloadReport(reply.turn_id))">
          <IconLoader2 v-if="downloadingKey === 'report'" :size="15" class="is-spinning" aria-hidden="true" />
          <IconFileDownload v-else :size="16" :stroke="1.9" aria-hidden="true" />
          <span>{{ downloadingKey === "report" ? t("chat.downloadingReport") : t("chat.downloadReport") }}</span>
        </button>
        <button v-for="manual in reply.manuals" :key="manual.document_id + '/' + manual.version"
          class="reply-manual-chip" type="button"
          :disabled="downloadingKey !== null || !canDownloadManuals"
          :title="!canDownloadManuals ? t('chat.manualPermissionDenied') : undefined"
          :aria-busy="downloadingKey === manual.document_id + '/' + manual.version || undefined"
          @click="download(manual.document_id + '/' + manual.version, () => ragWorkspace.downloadManual(manual))">
          <IconLoader2 v-if="downloadingKey === manual.document_id + '/' + manual.version" :size="14"
            class="is-spinning reply-manual-icon" aria-hidden="true" />
          <IconFileText v-else :size="15" :stroke="1.8" class="reply-manual-icon" aria-hidden="true" />
          <span class="reply-manual-name">{{ manual.filename }}</span>
          <span class="reply-manual-ver">{{ manual.version }}</span>
          <IconDownload :size="14" :stroke="1.9" class="reply-manual-dl" aria-hidden="true" />
        </button>
      </div>
    </section>

    <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
  </div>
</template>
