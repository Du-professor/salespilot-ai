<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { IconArrowLeft, IconDownload, IconLock, IconShieldCheck } from "@tabler/icons-vue";
import { ragWorkspace, workspaceError, type ChunkPage, type LibraryDocument } from "../api/ragWorkspace";
import type { DocumentAccessLevel } from "../api/salespilot";
import type { SalesRoleView } from "../api/salesRoles";
import { bi, locale, t } from "../i18n";

const props = withDefaults(defineProps<{
  document: LibraryDocument;
  canManage?: boolean;
  canDownloadManuals?: boolean;
  availableRoles?: SalesRoleView[];
}>(), {
  canManage: false,
  canDownloadManuals: true,
});
const emit = defineEmits<{
  back: [];
  expired: [];
  aclUpdated: [payload: { document_id: string; access_level: DocumentAccessLevel; allowed_roles: string[] }];
}>();
const versions = ref<LibraryDocument[]>([]);
const current = ref(props.document);
const draftAccessLevel = ref<DocumentAccessLevel>(props.document.access_level ?? "standard");
const draftAllowedRoles = ref<string[]>([...(props.document.allowed_roles ?? [])]);
const aclSaving = ref(false);
const aclNotice = ref("");
const page = ref<ChunkPage>({ total: 0, chunks: [] });
const offset = ref(0);
const busy = ref(false);
const error = ref("");
const previewUrl = ref("");
const previewImageUrl = ref("");
const previewText = ref<string | null>(null);
const previewTruncated = ref(false);
const pageSize = 20;
const previews = computed(() => /\.(pdf|txt|md|markdown|csv|tsv|json|html?|png|jpe?g|webp)$/i.test(current.value.filename));
const hasFile = computed(() => current.value.status === "draft" || current.value.status === "published");
const status = computed<Record<LibraryDocument["status"], string>>(() => ({
  draft: bi("待发布", "Draft"),
  published: bi("已发布", "Published"),
  withdrawn: bi("已撤回", "Withdrawn"),
  deleting: bi("待完成删除", "Deleting"),
}));
let mounted = true;

async function run(action: () => Promise<void>) {
  busy.value = true;
  error.value = "";
  try { await action(); }
  catch (failure) { error.value = workspaceError(failure, () => emit("expired")); }
  finally { busy.value = false; }
}

function clearPreview() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value);
  if (previewImageUrl.value) URL.revokeObjectURL(previewImageUrl.value);
  previewUrl.value = "";
  previewImageUrl.value = "";
  previewText.value = null;
  previewTruncated.value = false;
}

async function readChunks(nextOffset: number) {
  page.value = await ragWorkspace.documentChunks(current.value, nextOffset);
  offset.value = nextOffset;
}

function switchVersion(event: Event) {
  const version = (event.target as HTMLSelectElement).value;
  const target = versions.value.find(item => item.version === version);
  if (!target) return;
  void run(async () => {
    clearPreview();
    current.value = target;
    page.value = { total: 0, chunks: [] };
    offset.value = 0;
    await readChunks(0);
  });
}

function preview() {
  void run(async () => {
    clearPreview();
    const blob = await ragWorkspace.documentFile(current.value);
    if (!mounted) return;
    if (/\.pdf$/i.test(current.value.filename)) {
      previewUrl.value = URL.createObjectURL(blob);
    } else if (/\.(png|jpe?g|webp)$/i.test(current.value.filename)) {
      previewImageUrl.value = URL.createObjectURL(blob);
    } else {
      const limit = 96 * 1024;
      const bytes = new Uint8Array(await blob.slice(0, limit).arrayBuffer());
      try {
        previewText.value = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      } catch {
        previewText.value = new TextDecoder("gb18030").decode(bytes);
      }
      previewTruncated.value = blob.size > limit;
    }
  });
}

onMounted(() => run(async () => {
  versions.value = await ragWorkspace.documentVersions(props.document.document_id);
  current.value = versions.value.find(item => item.version === props.document.version) ?? versions.value[0] ?? props.document;
  draftAccessLevel.value = current.value.access_level ?? props.document.access_level ?? "standard";
  draftAllowedRoles.value = [...(current.value.allowed_roles ?? props.document.allowed_roles ?? [])];
  await readChunks(0);
}));

function clearanceText(level?: DocumentAccessLevel): string {
  if (level === "confidential") return t("libraryAcl.clearanceConfidential");
  if (level === "internal") return t("libraryAcl.clearanceInternal");
  return t("libraryAcl.clearanceStandard");
}

async function saveDocumentAcl() {
  if (!props.canManage || aclSaving.value) return;
  aclSaving.value = true;
  error.value = "";
  aclNotice.value = "";
  try {
    const updated = await ragWorkspace.updateDocumentAcl(current.value.document_id, {
      access_level: draftAccessLevel.value,
      allowed_roles: [...draftAllowedRoles.value],
    });
    current.value = {
      ...current.value,
      access_level: updated.access_level,
      allowed_roles: updated.allowed_roles,
    };
    versions.value = versions.value.map(item => ({
      ...item,
      access_level: updated.access_level,
      allowed_roles: updated.allowed_roles,
    }));
    aclNotice.value = t("libraryAcl.docAclSaved");
    emit("aclUpdated", {
      document_id: current.value.document_id,
      access_level: updated.access_level,
      allowed_roles: updated.allowed_roles,
    });
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    aclSaving.value = false;
  }
}
onBeforeUnmount(() => { mounted = false; clearPreview(); });
</script>

<template>
  <section class="b2-panel library-detail" :aria-label="bi('文档详情', 'Document Details')">
    <button class="text-button" type="button" @click="$emit('back')">
      <IconArrowLeft :size="16" aria-hidden="true" /> {{ bi("返回资料列表", "Back to Documents") }}
    </button>
    <div class="library-detail-heading">
      <h2>{{ current.filename }}</h2>
      <p class="muted">
        {{ status[current.status] }}
        · {{ current.index_status === "ready" ? bi("已建立索引", "Indexed") : bi("待索引", "Pending Index") }}
        · {{ Math.ceil(current.size_bytes / 1024) }} KB
        · {{ clearanceText(current.access_level) }}
      </p>
    </div>
    <div class="library-detail-actions">
      <label class="form-field">
        <span>{{ bi("文档版本", "Version") }}</span>
        <select :value="current.version" :disabled="busy" @change="switchVersion">
          <option v-for="version in (versions.length ? versions : [current])" :key="version.version" :value="version.version">
            {{ version.version }} · {{ status[version.status] }}
          </option>
        </select>
      </label>
      <button v-if="hasFile && previews" class="text-button" type="button" :disabled="busy" @click="preview">
        {{ bi("预览原件", "Preview Source") }}
      </button>
      <button
        v-if="hasFile"
        class="text-button"
        type="button"
        :disabled="busy || !canDownloadManuals"
        :title="!canDownloadManuals ? t('chat.manualPermissionDenied') : undefined"
        @click="run(() => ragWorkspace.downloadManual(current))"
      >
        <IconDownload :size="15" aria-hidden="true" /> {{ bi("下载原件", "Download Source") }}
      </button>
    </div>
    <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
    <section v-if="canManage" class="library-doc-acl-card" :aria-label="t('libraryAcl.docAclTitle')">
      <div class="section-heading">
        <div class="workspace-row-title">
          <IconShieldCheck :size="16" :stroke="1.8" aria-hidden="true" />
          <strong>{{ t("libraryAcl.docAclTitle") }}</strong>
        </div>
        <button class="primary-button" type="button" :disabled="busy || aclSaving" @click="saveDocumentAcl">
          {{ t("libraryAcl.saveDocAclBtn") }}
        </button>
      </div>
      <div class="library-doc-acl-grid">
        <label class="form-field">
          <span>{{ t("libraryAcl.docClearanceLabel") }}</span>
          <select v-model="draftAccessLevel" name="document-clearance-level" :disabled="busy || aclSaving">
            <option value="standard">{{ t("libraryAcl.clearanceStandard") }}</option>
            <option value="internal">{{ t("libraryAcl.clearanceInternal") }}</option>
            <option value="confidential">{{ t("libraryAcl.clearanceConfidential") }}</option>
          </select>
        </label>
        <div v-if="availableRoles?.length" class="role-checkbox-group">
          <span class="role-checkbox-title">
            <IconLock :size="13" aria-hidden="true" /> {{ t("libraryAcl.docWhitelistLabel") }}
          </span>
          <div class="role-checkbox-grid">
            <label v-for="sr in availableRoles" :key="sr.role_key" class="b2-checkbox">
              <input v-model="draftAllowedRoles" type="checkbox" :value="sr.role_key" :disabled="busy || aclSaving" />
              <span>{{ locale === "en-US" ? sr.name_en : sr.name_zh }} (<code>{{ sr.role_key }}</code>)</span>
            </label>
          </div>
        </div>
      </div>
      <p v-if="aclNotice" class="feedback" role="status">{{ aclNotice }}</p>
    </section>
    <iframe v-if="previewUrl" class="library-pdf" :src="previewUrl" sandbox="allow-same-origin" :title="bi('PDF 原件预览', 'PDF Source Preview')"></iframe>
    <img v-if="previewImageUrl" class="library-image-preview" :src="previewImageUrl" :alt="current.filename" />
    <template v-if="previewText !== null">
      <p v-if="previewTruncated" class="muted">{{ bi("此处显示原件前 96 KB，可下载完整文件。", "Showing first 96 KB of source. Download for full content.") }}</p>
      <pre class="library-chunk-text">{{ previewText }}</pre>
    </template>
    <div class="section-heading library-chunks-heading">
      <h2>{{ bi("索引片段", "Indexed Chunks") }}</h2>
      <span v-if="busy" class="muted" role="status">{{ bi("正在读取…", "Loading…") }}</span>
      <span v-else class="muted">{{ bi(`${page.total} 个片段`, `${page.total} chunk(s)`) }}</span>
    </div>
    <p v-if="!page.total && !busy && !error" class="intro">
      {{ current.status === "published" ? bi("当前索引没有此版本的片段。", "No chunks indexed for this version.") : bi("此版本发布后可查看片段。", "Publish this version to inspect chunks.") }}
    </p>
    <ul v-if="page.chunks.length" class="library-chunk-list">
      <li v-for="(chunk, index) in page.chunks" :key="chunk.chunk_id">
        <strong>{{ bi("片段", "Chunk") }} {{ offset + index + 1 }}</strong>
        <p class="muted">
          <span v-if="chunk.page">{{ bi(`第 ${chunk.page} 页`, `p.${chunk.page}`) }}</span>
          <span v-if="chunk.page && chunk.section"> · </span>
          <span v-if="chunk.section">{{ chunk.section }}</span>
        </p>
        <p v-if="chunk.truncated" class="muted">{{ bi("向量化时已按模型输入上限截断", "Truncated at model token limit during embedding") }}</p>
        <p class="library-chunk-text">{{ chunk.text }}</p>
      </li>
    </ul>
    <div v-if="page.total > pageSize" class="b2-actions">
      <button class="text-button" type="button" :disabled="busy || offset === 0"
        @click="run(() => readChunks(offset - pageSize))">{{ bi("上一页", "Previous") }}</button>
      <button class="text-button" type="button" :disabled="busy || offset + pageSize >= page.total"
        @click="run(() => readChunks(offset + pageSize))">{{ bi("下一页", "Next") }}</button>
    </div>
  </section>
</template>
