<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import {
  IconDownload, IconFile, IconFolder, IconFolderPlus, IconLock, IconRefresh, IconSearch, IconShieldCheck, IconTrash, IconUpload, IconX,
} from "@tabler/icons-vue";
import { ApiError, type DocumentAccessLevel } from "../api/salespilot";
import {
  ragWorkspace, workspaceError, type FolderAccessPolicy, type IndexAvailability, type KnowledgeBase, type LibraryEntry, type LibraryFolder,
  type PublishTask,
} from "../api/ragWorkspace";
import { salesRolesApi, type SalesRoleView } from "../api/salesRoles";
import { bi, locale, t } from "../i18n";
import LibraryDetail from "./LibraryDetail.vue";
import LibraryIndexManagement from "./LibraryIndexManagement.vue";
import LibraryRetrievalTest from "./LibraryRetrievalTest.vue";

const MAX_UPLOAD_BYTES = 200_000_000;
const FILE_TYPES = [
  "pdf", "docx", "pptx", "xlsx", "xlsm", "xls", "csv", "tsv",
  "txt", "md", "markdown", "html", "htm", "json", "png", "jpg", "jpeg", "webp",
] as const;

const props = withDefaults(defineProps<{
  canManage: boolean;
  knowledgeBase?: KnowledgeBase;
  accountScope?: string;
  canDownloadManuals?: boolean;
}>(), {
  canDownloadManuals: true,
});
const emit = defineEmits<{ expired: [] }>();

const folders = ref<LibraryFolder[]>([]);
const foldersAvailable = ref(false);
const documents = ref<LibraryEntry[]>([]);
const activeFolder = ref<string | null>(null);
const folderName = ref("");
const creatingFolder = ref(false);
const availableRoles = ref<SalesRoleView[]>([]);
const folderAclOpen = ref(false);
const folderPolicy = ref<FolderAccessPolicy>("inherit");
const folderAllowedRoles = ref<string[]>([]);
const uploadPanelOpen = ref(false);
const moving = ref<LibraryEntry | null>(null);
const destination = ref<string | null>(null);
const loading = ref(true);
const busy = ref(false);
const publishing = ref(false);
const publishTasks = ref<Record<string, PublishTask>>({});
const error = ref("");
const notice = ref("");
const fileInput = ref<HTMLInputElement | null>(null);
const files = ref<File[]>([]);
const uploadIssues = ref<{ name: string; message: string }[]>([]);
const newVersionOf = ref<LibraryEntry | null>(null);
const version = ref("v1");
const selectedDocument = ref<LibraryEntry | null>(null);
const view = ref<"documents" | "retrieval" | "indexes">("documents");
const search = ref("");
const fileType = ref("");
const statusFilter = ref("");
const index = ref<IndexAvailability | null>(null);

let alive = true;
let publishPollTimer: ReturnType<typeof setTimeout> | undefined;

const readyForRetrieval = computed(() => index.value?.ready ?? (
  !props.knowledgeBase || props.knowledgeBase.index_state === "legacy" || Boolean(props.knowledgeBase.active_index_version)
));
const readyForPublish = computed(() => index.value !== null || readyForRetrieval.value);
const scopeId = computed(() => {
  const id = props.knowledgeBase?.knowledge_base_id;
  return id === "default" ? undefined : id;
});

const statusLabel = computed<Record<LibraryEntry["status"], string>>(() => ({
  draft: bi("待发布", "Draft"),
  published: bi("已发布", "Published"),
  withdrawn: bi("已撤回", "Withdrawn"),
  deleting: bi("待完成删除", "Deleting"),
}));
const statusTone = { draft: "unknown", published: "pass", withdrawn: "fail", deleting: "unknown" } as const;
const indexLabel = computed<Record<LibraryEntry["index_status"], string>>(() => ({
  ready: bi("索引完成", "Indexed"),
  pending: bi("待索引", "Pending Index"),
}));
const publishStageLabel = computed<Record<PublishTask["stage"], string>>(() => ({
  queued: bi("排队等待索引", "Queued"),
  parsing: bi("正在解析资料", "Parsing"),
  indexing: bi("正在向量化入库", "Indexing"),
  succeeded: bi("索引完成", "Indexed"),
  failed: bi("发布失败", "Failed"),
}));

function docKey(doc: { document_id: string; version: string }) {
  return doc.document_id + "/" + doc.version;
}
function activeTask(doc: LibraryEntry) {
  return publishTasks.value[docKey(doc)];
}
function isTaskRunning(task: PublishTask | undefined) {
  return task !== undefined && (task.stage === "queued" || task.stage === "parsing" || task.stage === "indexing");
}
function fileExt(filename: string): string {
  const idx = filename.lastIndexOf(".");
  return idx >= 0 ? filename.slice(idx + 1).toUpperCase() : "FILE";
}
function formatBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  return Math.max(1, Math.ceil(bytes / 1024)) + " KB";
}
function indexSummaryText(doc: LibraryEntry): string {
  if (doc.status === "deleting") return bi("待清理索引", "Cleaning Index");
  const task = activeTask(doc);
  if (isTaskRunning(task)) return publishStageLabel.value[task!.stage];
  return indexLabel.value[doc.index_status];
}

const folderById = computed(() => new Map(folders.value.map(folder => [folder.folder_id, folder])));
const currentFolderObj = computed(() => (activeFolder.value ? folderById.value.get(activeFolder.value) ?? null : null));
const subfolders = computed(() => folders.value.filter(folder => folder.parent_id === activeFolder.value));
const currentFolderDocs = computed(() => documents.value.filter(doc => doc.folder_id === activeFolder.value));
const publishedCount = computed(() => currentFolderDocs.value.filter(doc => doc.status === "published").length);
const draftCount = computed(() => currentFolderDocs.value.filter(doc => doc.status === "draft").length);

const hasActiveFilters = computed(() => Boolean(search.value.trim() || fileType.value || statusFilter.value));
const visibleDocuments = computed(() => {
  const query = search.value.trim().toLocaleLowerCase();
  return currentFolderDocs.value.filter(doc => (
    (!query || doc.filename.toLocaleLowerCase().includes(query))
    && (!fileType.value || doc.filename.toLocaleLowerCase().endsWith("." + fileType.value))
    && (!statusFilter.value || doc.status === statusFilter.value)
  ));
});

const crumbs = computed(() => folderTrail(activeFolder.value));
function folderTrail(id: string | null) {
  const trail: LibraryFolder[] = [];
  let folder = id === null ? undefined : folderById.value.get(id);
  while (folder) {
    trail.push(folder);
    folder = folder.parent_id === null ? undefined : folderById.value.get(folder.parent_id);
  }
  return trail.reverse();
}

const folderChoices = computed(() => folders.value.map(folder => ({
  id: folder.folder_id,
  label: folderTrail(folder.folder_id).map(item => item.name).join(" / "),
})).sort((left, right) => left.label.localeCompare(right.label, "zh-CN")));

function resetFilters() {
  search.value = "";
  fileType.value = "";
  statusFilter.value = "";
}

async function run(action: () => Promise<void>) {
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    await action();
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    busy.value = false;
  }
}

async function refresh() {
  loading.value = true;
  await run(loadBrowser);
  loading.value = false;
}

async function loadBrowser() {
  const result = await ragWorkspace.browseLibrary(scopeId.value);
  folders.value = result.folders;
  foldersAvailable.value = result.foldersAvailable;
  documents.value = result.documents;
  if (activeFolder.value !== null && !folderById.value.has(activeFolder.value)) navigate(null);
}

function resetFiles() {
  files.value = [];
  uploadIssues.value = [];
  if (fileInput.value) fileInput.value.value = "";
}

function openUploadPanel(doc: LibraryEntry | null = null) {
  creatingFolder.value = false;
  targetDocument(doc);
  uploadPanelOpen.value = true;
}

function closeUploadPanel() {
  uploadPanelOpen.value = false;
  targetDocument(null);
}

function docClearanceText(level?: DocumentAccessLevel): string {
  if (level === "confidential") return t("libraryAcl.clearanceConfidential");
  if (level === "internal") return t("libraryAcl.clearanceInternal");
  return t("libraryAcl.clearanceStandard");
}

async function loadRoles() {
  if (!props.canManage) return;
  try {
    const res = await salesRolesApi.list();
    availableRoles.value = res.roles ?? [];
  } catch {
    availableRoles.value = [];
  }
}

function toggleFolderAcl() {
  const folder = currentFolderObj.value;
  if (!folder) return;
  if (!folderAclOpen.value) {
    folderPolicy.value = folder.access_policy ?? "inherit";
    folderAllowedRoles.value = [...(folder.allowed_roles ?? [])];
    folderAclOpen.value = true;
  } else {
    folderAclOpen.value = false;
  }
}

function saveFolderAcl() {
  const folder = currentFolderObj.value;
  if (!folder || !props.canManage) return;
  void run(async () => {
    const updated = await ragWorkspace.updateFolderAcl(folder.folder_id, {
      access_policy: folderPolicy.value,
      allowed_roles: folderPolicy.value === "restricted" ? [...folderAllowedRoles.value] : [],
    });
    folders.value = folders.value.map(item =>
      item.folder_id === updated.folder_id ? { ...item, ...updated } : item,
    );
    folderAclOpen.value = false;
    notice.value = t("libraryAcl.folderAclSaved");
  });
}

function onDocAclUpdated(payload: { document_id: string; access_level: DocumentAccessLevel; allowed_roles: string[] }) {
  documents.value = documents.value.map(item =>
    item.document_id === payload.document_id
      ? { ...item, access_level: payload.access_level, allowed_roles: payload.allowed_roles }
      : item,
  );
  if (selectedDocument.value?.document_id === payload.document_id) {
    selectedDocument.value = {
      ...selectedDocument.value,
      access_level: payload.access_level,
      allowed_roles: payload.allowed_roles,
    };
  }
}

function navigate(folderId: string | null) {
  activeFolder.value = folderId;
  creatingFolder.value = false;
  folderAclOpen.value = false;
  folderName.value = "";
  moving.value = null;
  targetDocument(null);
  error.value = "";
  notice.value = "";
}

function showView(next: "documents" | "retrieval" | "indexes") {
  selectedDocument.value = null;
  view.value = next;
}

async function readIndex() {
  if (!props.canManage || !props.knowledgeBase) return;
  try {
    index.value = await ragWorkspace.indexAvailability(props.knowledgeBase.knowledge_base_id);
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 401) emit("expired");
  }
}

function createFolder() {
  const name = folderName.value.trim();
  if (!name) return;
  void run(async () => {
    const folder = await ragWorkspace.createFolder(name, activeFolder.value, scopeId.value);
    folders.value = [...folders.value, folder];
    folders.value.sort((left, right) => left.name.localeCompare(right.name, locale.value));
    folderName.value = "";
    creatingFolder.value = false;
    notice.value = bi(`已创建「${folder.name}」。`, `Folder "${folder.name}" created.`);
  });
}

function openMove(doc: LibraryEntry) {
  moving.value = doc;
  destination.value = doc.folder_id;
}

function moveDocument() {
  const doc = moving.value;
  const target = destination.value;
  if (!doc || doc.folder_id === target) return;
  void run(async () => {
    await ragWorkspace.moveDocument(doc.document_id, target);
    documents.value = documents.value.map(item => item.document_id === doc.document_id
      ? { ...item, folder_id: target } : item);
    moving.value = null;
    if (newVersionOf.value?.document_id === doc.document_id) targetDocument(null);
    notice.value = bi("已移动资料及其所有版本。", "Moved document and all versions.");
  });
}

function selectFile(event: Event) {
  files.value = Array.from((event.target as HTMLInputElement).files ?? []);
  uploadIssues.value = [];
}

function targetDocument(doc: LibraryEntry | null) {
  resetFiles();
  newVersionOf.value = doc;
  version.value = doc ? "" : "v1";
  if (doc) {
    uploadPanelOpen.value = true;
    setTimeout(() => fileInput.value?.focus(), 0);
  }
}

function upload() {
  const selected = files.value;
  if (!selected.length || !version.value) return;
  const target = newVersionOf.value;
  const folderId = activeFolder.value;
  const tag = version.value;
  void run(async () => {
    const failed: File[] = [];
    uploadIssues.value = [];
    for (const item of selected) {
      try {
        if (item.size === 0 || item.size > MAX_UPLOAD_BYTES) {
          throw new Error(bi(`请选择不超过 ${MAX_UPLOAD_BYTES / 1_000_000} MB 的非空文件。`, `Select a non-empty file <= ${MAX_UPLOAD_BYTES / 1_000_000} MB.`));
        }
        const placement = target ? { document_id: target.document_id }
          : foldersAvailable.value ? { folder_id: folderId } : {};
        const uploaded = await ragWorkspace.uploadDocumentStream({
          file: item, version: tag, ...placement, knowledge_base_id: scopeId.value,
        });
        const assignedFolder = documents.value.find(doc => doc.document_id === uploaded.document_id);
        documents.value = [{ ...uploaded, folder_id: assignedFolder ? assignedFolder.folder_id : folderId },
          ...documents.value.filter(doc => doc.document_id !== uploaded.document_id || doc.version !== uploaded.version)];
      } catch (failure) {
        if (failure instanceof ApiError && failure.status === 401) throw failure;
        failed.push(item);
        uploadIssues.value.push({
          name: item.name,
          message: workspaceError(failure, () => emit("expired")),
        });
      }
    }
    files.value = failed;
    if (fileInput.value) fileInput.value.value = "";
    const saved = selected.length - failed.length;
    if (!failed.length) closeUploadPanel();
    if (saved) notice.value = !readyForPublish.value
      ? bi(`已保存 ${saved} 份草稿。`, `Saved ${saved} draft(s).`)
      : bi(`已保存 ${saved} 份资料。待发布资料可点击行内「发布索引」立即生效。`, `Saved ${saved} document(s). Click "Publish Index" to activate.`);
  });
}

function schedulePublishPoll() {
  clearTimeout(publishPollTimer);
  const hasRunning = Object.values(publishTasks.value).some(isTaskRunning);
  if (hasRunning && alive) {
    publishPollTimer = setTimeout(() => void loadPublishTasks(true), 1200);
  }
}

async function loadPublishTasks(fromPoll = false) {
  if (!props.canManage || !alive) return;
  try {
    const previousRunning = new Set(
      Object.values(publishTasks.value).filter(isTaskRunning).map(task => docKey(task)),
    );
    const items = await ragWorkspace.publishTasks(scopeId.value);
    if (!alive) return;
    const latest: Record<string, PublishTask> = {};
    for (const item of items) {
      const key = docKey(item);
      if (!(key in latest)) latest[key] = item;
    }
    publishTasks.value = latest;
    const finishedNow = Array.from(previousRunning).some(key => !isTaskRunning(latest[key]));
    if (fromPoll && finishedNow) {
      await loadBrowser();
      await readIndex();
      const succeeded = Array.from(previousRunning).some(key => latest[key]?.stage === "succeeded");
      if (succeeded) notice.value = bi("索引完成，资料已发布。", "Indexed and published.");
    }
    schedulePublishPoll();
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 401) emit("expired");
  }
}

function publish(doc: LibraryEntry) {
  publishing.value = true;
  void run(async () => {
    try {
      const task = await ragWorkspace.publishDocumentAsync(doc);
      publishTasks.value = { ...publishTasks.value, [docKey(doc)]: task };
      if (task.stage === "succeeded") {
        await loadBrowser();
        await readIndex();
        notice.value = bi("索引完成，资料已发布。", "Indexed and published.");
      } else {
        notice.value = bi("已加入异步索引队列，正在后台解析与向量化…", "Queued for background parsing and indexing…");
        schedulePublishPoll();
      }
    } catch (failure) {
      if (!(failure instanceof ApiError) || failure.status !== 404) throw failure;
      const updated = await ragWorkspace.publishDocument(doc);
      documents.value = documents.value.map(item =>
        item.document_id === updated.document_id && item.version === updated.version
          ? { ...updated, folder_id: item.folder_id } : item);
      notice.value = bi("索引完成，资料已发布。", "Indexed and published.");
      await readIndex();
    }
  }).finally(() => { publishing.value = false; });
}

function removeDocument(doc: LibraryEntry) {
  if (!window.confirm(bi(
    `删除「${doc.filename}」版本 ${doc.version}？原件和索引将被清理，相关引用和报告可能无法打开。此操作不可恢复。`,
    `Delete "${doc.filename}" (${doc.version})? Source file and index chunks will be removed permanently.`,
  ))) return;
  const sameVersion = (item: LibraryEntry) => item.document_id === doc.document_id && item.version === doc.version;
  void run(async () => {
    try {
      await ragWorkspace.deleteDocument(doc);
    } catch (failure) {
      if (failure instanceof ApiError && failure.code === "rag_index_removal_failed") {
        documents.value = documents.value.map(item => sameVersion(item) ? { ...item, status: "deleting" } : item);
      }
      throw failure;
    }
    documents.value = documents.value.filter(item => !sameVersion(item));
    if (newVersionOf.value && sameVersion(newVersionOf.value)) targetDocument(null);
    notice.value = bi("已删除所选资料版本。", "Deleted selected document version.");
  });
}

onMounted(() => {
  void refresh();
  void readIndex();
  void loadPublishTasks();
  if (props.canManage) void loadRoles();
});
onBeforeUnmount(() => {
  alive = false;
  clearTimeout(publishPollTimer);
});
</script>

<template>
  <div class="dl-page">
    <!-- L1: 页头与主操作区（建立明确视觉锚点，主按钮独占强调） -->
    <header class="dl-header">
      <div class="dl-header-main">
        <div class="dl-title-row">
          <h2 class="dl-title">{{ knowledgeBase ? bi("资料管理", "Documents") : bi("产品资料库", "Product Library") }}</h2>
          <div class="dl-meta-pills" :aria-label="bi('当前目录统计', 'Folder stats')">
            <span class="dl-stat-pill">{{ bi(`共 ${currentFolderDocs.length} 份`, `${currentFolderDocs.length} Total`) }}</span>
            <span class="dl-stat-pill is-published">{{ bi(`已发布 ${publishedCount}`, `${publishedCount} Published`) }}</span>
            <span v-if="draftCount > 0" class="dl-stat-pill is-draft">{{ bi(`待发布 ${draftCount}`, `${draftCount} Draft`) }}</span>
          </div>
        </div>
        <nav class="dl-segmented" :aria-label="bi('资料库视图', 'Library views')">
          <button
            class="dl-seg-btn"
            :class="{ active: view === 'documents' && !selectedDocument }"
            type="button"
            :disabled="busy"
            :aria-current="view === 'documents' && !selectedDocument ? 'page' : undefined"
            @click="showView('documents')"
          >
            {{ bi("资料管理", "Documents") }}
          </button>
          <button
            v-if="canManage && foldersAvailable && readyForRetrieval"
            class="dl-seg-btn"
            :class="{ active: view === 'retrieval' }"
            type="button"
            :disabled="busy"
            :aria-current="view === 'retrieval' ? 'page' : undefined"
            @click="showView('retrieval')"
          >
            {{ bi("检索测试", "Retrieval Test") }}
          </button>
          <button
            v-if="canManage && index && knowledgeBase"
            class="dl-seg-btn"
            :class="{ active: view === 'indexes' }"
            type="button"
            :disabled="busy"
            :aria-current="view === 'indexes' ? 'page' : undefined"
            @click="showView('indexes')"
          >
            {{ bi("索引管理", "Index Management") }}
          </button>
        </nav>
      </div>

      <div v-if="view === 'documents' && !selectedDocument" class="dl-header-actions">
        <button class="text-button dl-icon-btn" type="button" :disabled="busy" @click="refresh">
          <IconRefresh :size="15" aria-hidden="true" /> {{ bi("刷新", "Refresh") }}
        </button>
        <button
          v-if="canManage && foldersAvailable"
          class="text-button dl-icon-btn"
          type="button"
          :disabled="busy"
          @click="uploadPanelOpen = false; creatingFolder = !creatingFolder"
        >
          <IconFolderPlus :size="15" aria-hidden="true" /> {{ bi("新建文件夹", "New Folder") }}
        </button>
        <button
          v-if="canManage"
          class="primary-button dl-primary-cta"
          type="button"
          :disabled="busy"
          @click="uploadPanelOpen && !newVersionOf ? closeUploadPanel() : openUploadPanel(null)"
        >
          <IconUpload :size="16" aria-hidden="true" /> {{ bi("上传资料", "Upload Docs") }}
        </button>
      </div>
    </header>

    <!-- 子视图路由 -->
    <LibraryDetail
      v-if="selectedDocument"
      :key="selectedDocument.document_id"
      :document="selectedDocument"
      :can-manage="canManage"
      :can-download-manuals="canDownloadManuals"
      :available-roles="availableRoles"
      @back="selectedDocument = null"
      @expired="emit('expired')"
      @acl-updated="onDocAclUpdated"
    />
    <LibraryRetrievalTest
      v-else-if="view === 'retrieval'"
      :knowledge-base-id="scopeId"
      @expired="emit('expired')"
    />
    <LibraryIndexManagement
      v-else-if="view === 'indexes' && knowledgeBase && index"
      :knowledge-base="knowledgeBase"
      :availability="index"
      :account-scope="accountScope"
      @updated="index = $event"
      @expired="emit('expired')"
    />

    <template v-else>
      <!-- 索引状态提示与全局反馈 -->
      <p v-if="!readyForRetrieval" class="dl-banner is-info" role="status">
        {{ index?.reason ?? bi("等待索引服务接入，当前可先上传并整理草稿。", "Waiting for index adapter; drafts can be uploaded now.") }}
      </p>
      <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
      <p v-if="publishing" class="dl-banner is-info" role="status">{{ bi("正在建立资料索引…", "Building document index…") }}</p>
      <p v-else-if="notice" class="feedback" role="status">{{ notice }}</p>

      <!-- 按需展开面板：上传资料 / 新增版本（不再常驻占用首屏） -->
      <form
        v-if="canManage && uploadPanelOpen"
        class="dl-drawer-card"
        :aria-label="bi('上传产品资料', 'Upload Documents')"
        @submit.prevent="upload"
      >
        <div class="dl-drawer-head">
          <div>
            <h3>{{ newVersionOf ? `${bi("上传新版本", "Upload New Version")} · ${newVersionOf.filename}` : bi("上传产品资料", "Upload Product Documents") }}</h3>
            <p class="muted">
              {{ bi("支持 PDF、DOCX、PPTX、Excel（XLSX/XLSM/XLS）、CSV/TSV、TXT、Markdown、HTML、JSON 及图片手册（PNG/JPG/WEBP），单文件不超过 200 MB", "Supports PDF, DOCX, PPTX, Excel, CSV/TSV, TXT, Markdown, HTML, JSON & Images (PNG/JPG/WEBP), up to 200 MB/file") }}
            </p>
          </div>
          <button class="text-button dl-close-btn" type="button" :disabled="busy" :aria-label="bi('收起上传面板', 'Collapse upload panel')" @click="closeUploadPanel">
            <IconX :size="15" aria-hidden="true" /> {{ bi("收起", "Close") }}
          </button>
        </div>
        <div class="dl-drawer-fields">
          <label class="form-field">
            <span>{{ bi("选择资料文件", "Select Files") }}</span>
            <input
              ref="fileInput"
              type="file"
              accept=".pdf,.docx,.pptx,.xlsx,.xlsm,.xls,.csv,.tsv,.txt,.md,.markdown,.html,.htm,.json,.png,.jpg,.jpeg,.webp"
              :multiple="!newVersionOf"
              :disabled="busy"
              @change="selectFile"
            />
          </label>
          <label class="form-field">
            <span>{{ bi("版本号", "Version") }}</span>
            <input
              v-model.trim="version"
              maxlength="128"
              pattern="[A-Za-z0-9][A-Za-z0-9._\-]*"
              required
              :disabled="busy"
              :placeholder="bi('例如 v1 或 v2', 'e.g. v1 or v2')"
            />
          </label>
        </div>
        <div class="dl-drawer-footer">
          <button class="primary-button" type="submit" :disabled="busy || !files.length || !version">
            <IconUpload :size="16" aria-hidden="true" />
            {{ files.length ? bi(`确认上传（已选 ${files.length} 个文件）`, `Upload (${files.length} selected)`) : bi("确认上传", "Confirm Upload") }}
          </button>
          <button class="text-button" type="button" :disabled="busy" @click="closeUploadPanel">{{ bi("取消", "Cancel") }}</button>
        </div>
        <ul v-if="uploadIssues.length" class="library-upload-issues" role="alert">
          <li v-for="(issue, idx) in uploadIssues" :key="idx">{{ issue.name }} · {{ issue.message }}</li>
        </ul>
      </form>

      <!-- 按需展开面板：新建文件夹 -->
      <form
        v-if="canManage && creatingFolder"
        class="dl-drawer-card dl-inline-card"
        :aria-label="bi('新建文件夹', 'New Folder')"
        @submit.prevent="createFolder"
      >
        <label class="form-field dl-grow">
          <span>{{ bi("新文件夹名称（位于当前目录下）", "New Folder Name (inside current path)") }}</span>
          <input v-model.trim="folderName" maxlength="100" required :disabled="busy" :placeholder="bi('输入目录名称', 'Enter folder name')" />
        </label>
        <div class="dl-inline-actions">
          <button class="primary-button" type="submit" :disabled="busy || !folderName">{{ bi("创建目录", "Create Folder") }}</button>
          <button class="text-button" type="button" :disabled="busy" @click="creatingFolder = false; folderName = ''">{{ bi("取消", "Cancel") }}</button>
        </div>
      </form>

      <!-- L2: 独立目录与筛选工具栏区（与数据表格区明确视觉隔离） -->
      <section class="dl-toolbar-card" :aria-label="bi('目录与筛选工具栏', 'Folder and Filter Toolbar')">
        <div v-if="foldersAvailable" class="dl-directory-bar">
          <nav class="dl-breadcrumb" :aria-label="bi('当前文件夹路径', 'Current Folder Path')">
            <button
              v-if="crumbs.length"
              class="dl-crumb-link"
              type="button"
              :disabled="busy"
              @click="navigate(null)"
            >
              {{ bi("全部资料", "All Documents") }}
            </button>
            <span v-else class="dl-crumb-current" aria-current="location">{{ bi("全部资料", "All Documents") }}</span>
            <template v-for="(folder, idx) in crumbs" :key="folder.folder_id">
              <span class="dl-crumb-sep" aria-hidden="true">/</span>
              <span v-if="idx === crumbs.length - 1" class="dl-crumb-current" aria-current="location">{{ folder.name }}</span>
              <button v-else class="dl-crumb-link" type="button" :disabled="busy" @click="navigate(folder.folder_id)">
                {{ folder.name }}
              </button>
            </template>
            <button
              v-if="canManage && currentFolderObj"
              class="dl-folder-acl-trigger"
              :class="{ 'is-restricted': currentFolderObj.access_policy === 'restricted' }"
              type="button"
              :disabled="busy"
              @click="toggleFolderAcl"
            >
              <IconShieldCheck :size="13" aria-hidden="true" />
              <span>{{ t("libraryAcl.folderAclTitle") }}</span>
              <span v-if="currentFolderObj.access_policy === 'restricted'" class="dl-folder-acl-tag">
                {{ t("libraryAcl.folderRestrictedBadge") }}
              </span>
            </button>
          </nav>

          <form
            v-if="canManage && folderAclOpen && currentFolderObj"
            class="dl-folder-acl-panel"
            :aria-label="t('libraryAcl.folderAclTitle')"
            @submit.prevent="saveFolderAcl"
          >
            <div class="dl-folder-acl-controls">
              <label class="form-field">
                <span>{{ t("libraryAcl.folderAclTitle") }} · {{ currentFolderObj.name }}</span>
                <select v-model="folderPolicy" name="folder-access-policy" :disabled="busy">
                  <option value="inherit">{{ t("libraryAcl.folderPolicyInherit") }}</option>
                  <option value="restricted">{{ t("libraryAcl.folderPolicyRestricted") }}</option>
                </select>
              </label>
              <div v-if="folderPolicy === 'restricted' && availableRoles.length" class="role-checkbox-grid">
                <label v-for="sr in availableRoles" :key="sr.role_key" class="b2-checkbox">
                  <input v-model="folderAllowedRoles" type="checkbox" :value="sr.role_key" :disabled="busy" />
                  <span>{{ locale === "en-US" ? sr.name_en : sr.name_zh }}</span>
                </label>
              </div>
              <div class="dl-inline-actions">
                <button class="primary-button" type="submit" :disabled="busy">{{ t("libraryAcl.saveFolderAclBtn") }}</button>
                <button class="text-button" type="button" :disabled="busy" @click="folderAclOpen = false">{{ bi("取消", "Cancel") }}</button>
              </div>
            </div>
          </form>

          <ul v-if="subfolders.length" class="dl-subfolder-chips" :aria-label="bi('子文件夹', 'Subfolders')">
            <li v-for="folder in subfolders" :key="folder.folder_id">
              <button class="dl-folder-chip" type="button" :disabled="busy" @click="navigate(folder.folder_id)">
                <IconFolder :size="14" aria-hidden="true" />
                <span>{{ folder.name }}</span>
                <IconLock v-if="folder.access_policy === 'restricted'" :size="12" aria-hidden="true"
                  :title="t('libraryAcl.folderRestrictedBadge')" />
              </button>
            </li>
          </ul>
        </div>

        <div class="dl-filter-bar">
          <label class="dl-search-field">
            <IconSearch :size="15" class="dl-search-icon" aria-hidden="true" />
            <input
              v-model="search"
              type="search"
              :aria-label="bi('搜索文件名', 'Search by filename')"
              :placeholder="bi('按文件名快速搜索…', 'Search by filename…')"
            />
          </label>

          <div class="dl-filter-selects">
            <label class="dl-select-wrap">
              <span class="dl-filter-label">{{ bi("类型", "Type") }}</span>
              <select v-model="fileType" :aria-label="bi('按文件类型筛选', 'Filter by file type')">
                <option value="">{{ bi("全部类型", "All Types") }}</option>
                <option v-for="type in FILE_TYPES" :key="type" :value="type">
                  {{ type === "md" ? "Markdown (.md)" : type === "markdown" ? "Markdown (.markdown)" : type.toUpperCase() }}
                </option>
              </select>
            </label>

            <label class="dl-select-wrap">
              <span class="dl-filter-label">{{ bi("状态", "Status") }}</span>
              <select v-model="statusFilter" :aria-label="bi('按发布状态筛选', 'Filter by status')">
                <option value="">{{ bi("全部状态", "All Statuses") }}</option>
                <option v-for="(label, state) in statusLabel" :key="state" :value="state">{{ label }}</option>
              </select>
            </label>
          </div>

          <div class="dl-filter-meta">
            <span class="muted">
              {{ bi("显示", "Showing") }} <strong>{{ visibleDocuments.length }}</strong> / {{ currentFolderDocs.length }} {{ bi("项", "item(s)") }}
            </span>
            <button v-if="hasActiveFilters" class="text-button dl-reset-btn" type="button" @click="resetFilters">
              {{ bi("重置筛选", "Reset Filters") }}
            </button>
          </div>
        </div>
      </section>

      <!-- L3: 独立企业级数据表格区（桌面表格 + 窄屏自适应结构化卡片） -->
      <section class="dl-table-card" :aria-label="bi('资料列表', 'Document List')">
        <div v-if="loading" class="dl-empty-state" role="status">
          <p class="muted">{{ bi("正在加载资料列表…", "Loading documents…") }}</p>
        </div>

        <div v-else-if="!visibleDocuments.length && !error" class="dl-empty-state">
          <p class="dl-empty-title">
            {{ hasActiveFilters ? bi("没有符合当前筛选条件的资料", "No matching documents") : bi("当前目录暂无产品资料", "No product documents here yet") }}
          </p>
          <p class="muted">
            {{ hasActiveFilters
              ? bi("请尝试清空关键词或切换类型、状态筛选条件。", "Try clearing search terms or changing filters.")
              : canManage
                ? bi("点击右上角「上传资料」导入产品手册、表格或课件。", "Click \"Upload Docs\" in the top right to import manuals or specs.")
                : bi("当前目录暂无已发布的产品资料。", "No published product documents are available in this folder.") }}
          </p>
          <div class="dl-empty-actions">
            <button v-if="hasActiveFilters" class="text-button" type="button" @click="resetFilters">{{ bi("清空筛选条件", "Clear Filters") }}</button>
            <button v-else-if="canManage" class="primary-button" type="button" @click="openUploadPanel(null)">
              <IconUpload :size="15" aria-hidden="true" /> {{ bi("立即上传资料", "Upload Documents") }}
            </button>
          </div>
        </div>

        <div v-else class="dl-table-wrap">
          <table class="dl-table">
            <thead>
              <tr>
                <th scope="col" class="col-name">{{ bi("资料名称", "Document") }}</th>
                <th scope="col" class="col-version">{{ bi("版本 / 大小", "Version / Size") }}</th>
                <th scope="col" class="col-status">{{ bi("发布与索引状态", "Publish & Index Status") }}</th>
                <th scope="col" class="col-actions">{{ bi("操作", "Actions") }}</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="doc in visibleDocuments" :key="docKey(doc)">
                <tr class="dl-row" :class="{ 'is-moving': moving?.document_id === doc.document_id && moving?.version === doc.version }">
                  <td class="col-name" :data-label="bi('资料名称', 'Document')">
                    <div class="dl-name-cell">
                      <span class="dl-ext-badge" :data-ext="fileExt(doc.filename)">
                        <IconFile :size="13" aria-hidden="true" />
                        {{ fileExt(doc.filename) }}
                      </span>
                      <div class="dl-name-stack">
                        <button
                          v-if="foldersAvailable"
                          class="dl-doc-link"
                          type="button"
                          :disabled="busy"
                          @click="selectedDocument = doc"
                        >
                          {{ doc.filename }}
                        </button>
                        <strong v-else class="dl-doc-static">{{ doc.filename }}</strong>
                        <div v-if="(doc.access_level && doc.access_level !== 'standard') || (doc.allowed_roles?.length ?? 0) > 0" class="dl-doc-acl-badges">
                          <span v-if="doc.access_level && doc.access_level !== 'standard'" class="dl-clearance-pill" :data-level="doc.access_level">
                            {{ docClearanceText(doc.access_level) }}
                          </span>
                          <span v-if="(doc.allowed_roles?.length ?? 0) > 0" class="dl-clearance-pill is-whitelist">
                            <IconLock :size="11" aria-hidden="true" />
                            {{ t("libraryAcl.docWhitelistCount", { count: doc.allowed_roles!.length }) }}
                          </span>
                        </div>
                        <p
                          v-if="doc.status === 'draft' && activeTask(doc)?.stage === 'failed' && activeTask(doc)?.error_message"
                          class="dl-inline-error"
                          role="alert"
                        >
                          {{ activeTask(doc)!.error_message }}
                        </p>
                      </div>
                    </div>
                  </td>

                  <td class="col-version" :data-label="bi('版本 / 大小', 'Version / Size')">
                    <div class="dl-version-cell">
                      <code class="dl-version-tag">{{ doc.version }}</code>
                      <span class="muted">{{ formatBytes(doc.size_bytes) }}</span>
                    </div>
                  </td>

                  <td class="col-status" :data-label="bi('发布与索引状态', 'Status')">
                    <div class="dl-status-cell">
                      <span class="outcome" :class="statusTone[doc.status]">{{ statusLabel[doc.status] }}</span>
                      <span class="dl-index-sub" :class="{ 'is-running': isTaskRunning(activeTask(doc)) }">
                        {{ indexSummaryText(doc) }}
                      </span>
                    </div>
                  </td>

                  <td class="col-actions" :data-label="bi('操作', 'Actions')">
                    <div class="dl-row-actions">
                      <!-- 草稿突出唯一主动作「发布索引」；非草稿突出「下载」 -->
                      <button
                        v-if="canManage && doc.status === 'draft' && readyForPublish"
                        class="primary-button dl-row-primary"
                        type="button"
                        :disabled="busy || isTaskRunning(activeTask(doc))"
                        @click="publish(doc)"
                      >
                        {{ isTaskRunning(activeTask(doc)) ? publishStageLabel[activeTask(doc)!.stage] : bi("发布索引", "Publish Index") }}
                      </button>

                      <button
                        v-if="doc.status === 'draft' || doc.status === 'published'"
                        class="dl-action-btn"
                        :class="{ 'is-emphasis': doc.status === 'published' }"
                        type="button"
                        :disabled="busy || !canDownloadManuals"
                        :title="!canDownloadManuals ? t('chat.manualPermissionDenied') : undefined"
                        @click="run(() => ragWorkspace.downloadManual(doc))"
                      >
                        <IconDownload :size="14" aria-hidden="true" /> {{ bi("下载", "Download") }}
                      </button>

                      <template v-if="canManage">
                        <button
                          v-if="doc.status !== 'deleting'"
                          class="dl-action-btn"
                          type="button"
                          :disabled="busy"
                          @click="targetDocument(doc)"
                        >
                          {{ bi("新版本", "New Version") }}
                        </button>
                        <button
                          v-if="doc.status !== 'deleting' && folders.length"
                          class="dl-action-btn"
                          type="button"
                          :disabled="busy"
                          @click="openMove(doc)"
                        >
                          {{ bi("移动", "Move") }}
                        </button>
                        <button
                          class="dl-action-btn is-danger"
                          type="button"
                          :disabled="busy"
                          @click="removeDocument(doc)"
                        >
                          <IconTrash :size="14" aria-hidden="true" />
                          {{ doc.status === "deleting" ? bi("重试删除", "Retry Delete") : bi("删除", "Delete") }}
                        </button>
                      </template>
                    </div>
                  </td>
                </tr>

                <!-- 行内目录移动子行 -->
                <tr v-if="moving?.document_id === doc.document_id && moving?.version === doc.version" class="dl-move-row">
                  <td colspan="4">
                    <form class="dl-move-form" :aria-label="bi('移动资料及所有版本', 'Move Document & Versions')" @submit.prevent="moveDocument">
                      <span class="muted">{{ bi(`将「${doc.filename}」及全部版本移动至：`, `Move "${doc.filename}" & versions to:`) }}</span>
                      <select v-model="destination" :disabled="busy" :aria-label="bi('目标文件夹', 'Destination folder')">
                        <option :value="null">{{ bi("全部资料（根目录）", "All Documents (Root)") }}</option>
                        <option v-for="option in folderChoices" :key="option.id" :value="option.id">{{ option.label }}</option>
                      </select>
                      <button class="primary-button dl-row-primary" type="submit" :disabled="busy || destination === doc.folder_id">
                        {{ bi("确认移动", "Move") }}
                      </button>
                      <button class="text-button" type="button" :disabled="busy" @click="moving = null">{{ bi("取消", "Cancel") }}</button>
                    </form>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.dl-page {
  display: grid;
  gap: var(--spacing-16);
}

/* L1: 页头区 */
.dl-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--spacing-16);
  flex-wrap: wrap;
}
.dl-header-main {
  display: grid;
  gap: var(--spacing-12);
  min-width: 0;
}
.dl-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--spacing-8) var(--spacing-12);
}
.dl-title {
  margin: 0;
  font-size: var(--text-subheading);
  font-weight: 700;
  color: var(--color-navy);
  letter-spacing: -0.015em;
}
.dl-meta-pills {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.dl-stat-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 10px;
  border-radius: var(--radius-pills);
  font-size: 12px;
  font-weight: 500;
  color: var(--color-navy-muted);
  background: var(--color-card-white);
  border: 1px solid var(--color-hairline);
}
.dl-stat-pill.is-published {
  color: #0e7a4b;
  background: rgb(14 122 75 / 8%);
  border-color: rgb(14 122 75 / 18%);
}
.dl-stat-pill.is-draft {
  color: #9a5b13;
  background: rgb(180 110 20 / 10%);
  border-color: rgb(180 110 20 / 22%);
}

/* 分段视图切换器 */
.dl-segmented {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px;
  width: fit-content;
  background: var(--color-hover-surface);
  border: 1px solid var(--color-hairline);
  border-radius: var(--radius-buttons);
}
.dl-seg-btn {
  min-height: 30px;
  padding: 4px 12px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--color-navy-muted);
  font-size: 13px;
  font-weight: 500;
  transition: background-color 140ms ease, color 140ms ease, box-shadow 140ms ease;
}
.dl-seg-btn:hover { color: var(--color-navy); }
.dl-seg-btn.active {
  background: var(--color-card-white);
  color: var(--color-navy);
  font-weight: 600;
  box-shadow: 0 1px 3px rgb(10 37 64 / 10%);
}

/* 右侧操作栏：主按钮视觉强对比 */
.dl-header-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--spacing-8);
}
.dl-icon-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 36px;
}
.dl-primary-cta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 38px;
  padding: 0 16px;
  font-weight: 600;
}

/* 提示条 */
.dl-banner {
  margin: 0;
  padding: 10px 14px;
  border-radius: var(--radius-inputs);
  font-size: 13px;
  background: var(--color-violet-soft);
  color: var(--color-navy);
  border: 1px solid rgb(99 91 255 / 20%);
}

/* 按需展开的操作抽屉卡片 */
.dl-drawer-card {
  display: grid;
  gap: var(--spacing-12);
  padding: var(--spacing-16);
  background: var(--color-card-white);
  border: 1px solid rgb(99 91 255 / 28%);
  border-radius: var(--radius-cards);
  box-shadow: var(--elevation-card);
}
.dl-drawer-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--spacing-12);
}
.dl-drawer-head h3 {
  margin: 0 0 4px;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-navy);
}
.dl-drawer-head p { margin: 0; font-size: 12.5px; }
.dl-close-btn { display: inline-flex; align-items: center; gap: 4px; flex: none; }
.dl-drawer-fields {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(180px, 0.6fr);
  gap: var(--spacing-12);
}
.dl-drawer-footer { display: flex; align-items: center; flex-wrap: wrap; gap: var(--spacing-8); }
.dl-inline-card {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: var(--spacing-12);
}
.dl-grow { flex: 1 1 260px; min-width: 0; }
.dl-inline-actions { display: flex; align-items: center; gap: var(--spacing-8); }

/* L2: 独立目录与筛选工具栏区 */
.dl-toolbar-card {
  display: grid;
  background: var(--color-card-white);
  border: 1px solid var(--color-hairline);
  border-radius: var(--radius-cards);
  box-shadow: 0 1px 2px rgb(10 37 64 / 4%);
  overflow: hidden;
}
.dl-directory-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--spacing-8) var(--spacing-16);
  padding: 10px var(--spacing-16);
  background: var(--color-haze);
  border-bottom: 1px solid var(--color-hairline);
}
.dl-breadcrumb {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13px;
}
.dl-crumb-link {
  border: 0;
  padding: 2px 4px;
  background: transparent;
  color: var(--color-violet);
  font-weight: 500;
  border-radius: 4px;
}
.dl-crumb-link:hover { background: var(--color-violet-soft); }
.dl-crumb-current { font-weight: 600; color: var(--color-navy); }
.dl-crumb-sep { color: var(--color-navy-placeholder); }

.dl-subfolder-chips {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.dl-folder-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border: 1px solid var(--color-hairline-strong);
  border-radius: var(--radius-pills);
  background: var(--color-card-white);
  color: var(--color-navy);
  font-size: 12.5px;
  font-weight: 500;
  transition: border-color 140ms ease, background-color 140ms ease;
}
.dl-folder-chip:hover {
  border-color: var(--color-violet);
  background: var(--color-violet-soft);
  color: var(--color-violet);
}

.dl-filter-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--spacing-12);
  padding: 12px var(--spacing-16);
}
.dl-search-field {
  position: relative;
  flex: 1 1 240px;
  min-width: 180px;
  display: flex;
  align-items: center;
}
.dl-search-icon {
  position: absolute;
  left: 11px;
  color: var(--color-navy-placeholder);
  pointer-events: none;
}
.dl-search-field input {
  width: 100%;
  min-height: 36px;
  padding: 6px 12px 6px 34px;
  border: 1px solid var(--color-hairline-strong);
  border-radius: var(--radius-inputs);
  background: var(--color-card-white);
  font-size: 13.5px;
}
.dl-search-field input:focus {
  outline: none;
  border-color: var(--color-violet);
  box-shadow: 0 0 0 3px var(--color-violet-ring);
}
.dl-filter-selects {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--spacing-8);
}
.dl-select-wrap {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding-left: 10px;
  border: 1px solid var(--color-hairline-strong);
  border-radius: var(--radius-inputs);
  background: var(--color-card-white);
  min-height: 36px;
}
.dl-select-wrap:focus-within {
  border-color: var(--color-violet);
  box-shadow: 0 0 0 3px var(--color-violet-ring);
}
.dl-filter-label {
  font-size: 12px;
  font-weight: 500;
  color: var(--color-navy-muted);
  white-space: nowrap;
}
.dl-select-wrap select {
  border: 0;
  background: transparent;
  padding: 6px 10px 6px 2px;
  font-size: 13px;
  color: var(--color-navy);
  min-height: 34px;
}
.dl-select-wrap select:focus { outline: none; }
.dl-filter-meta {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: var(--spacing-8);
  font-size: 12.5px;
  white-space: nowrap;
}
.dl-reset-btn { min-height: 30px; padding: 2px 10px; font-size: 12.5px; }

/* L3: 独立数据表格区 */
.dl-table-card {
  background: var(--color-card-white);
  border: 1px solid var(--color-hairline);
  border-radius: var(--radius-cards);
  box-shadow: var(--elevation-card);
  overflow: hidden;
}
.dl-table-wrap { width: 100%; overflow-x: auto; }
.dl-table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
  font-size: 13.5px;
}
.dl-table thead th {
  padding: 11px 16px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--color-navy-muted);
  background: var(--color-haze);
  border-bottom: 1px solid var(--color-hairline);
  white-space: nowrap;
}
.dl-table thead th.col-actions { text-align: right; }
.dl-row td {
  padding: 14px 16px;
  border-bottom: 1px solid var(--color-hairline);
  vertical-align: middle;
}
.dl-row:last-child td { border-bottom: 0; }
.dl-row:hover td { background: rgb(246 249 252 / 75%); }
.dl-row.is-moving td { background: var(--color-violet-soft); }

.dl-name-cell {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  min-width: 220px;
}
.dl-ext-badge {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 2px;
  padding: 2px 7px;
  border-radius: 5px;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  color: var(--color-navy-muted);
  background: var(--color-hover-surface);
  border: 1px solid var(--color-hairline);
}
.dl-ext-badge[data-ext="PDF"] { color: #b91c1c; background: rgb(185 28 28 / 8%); border-color: rgb(185 28 28 / 18%); }
.dl-ext-badge[data-ext="XLSX"],
.dl-ext-badge[data-ext="XLSM"],
.dl-ext-badge[data-ext="XLS"],
.dl-ext-badge[data-ext="CSV"] { color: #0e7a4b; background: rgb(14 122 75 / 8%); border-color: rgb(14 122 75 / 18%); }
.dl-ext-badge[data-ext="DOCX"] { color: #1d4ed8; background: rgb(29 78 216 / 8%); border-color: rgb(29 78 216 / 18%); }

.dl-name-stack { display: grid; gap: 3px; min-width: 0; }
.dl-doc-link {
  border: 0;
  padding: 0;
  background: transparent;
  color: var(--color-navy);
  font-weight: 600;
  text-align: left;
  overflow-wrap: anywhere;
  transition: color 140ms ease;
}
.dl-doc-link:hover { color: var(--color-violet); text-decoration: underline; }
.dl-doc-static { color: var(--color-navy); font-weight: 600; overflow-wrap: anywhere; }
.dl-inline-error { margin: 0; font-size: 12px; color: var(--color-danger); }

.dl-version-cell {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}
.dl-version-tag {
  padding: 2px 7px;
  border-radius: 5px;
  font-family: var(--font-mono);
  font-size: 12px;
  background: var(--color-haze);
  border: 1px solid var(--color-hairline);
  color: var(--color-navy);
}

.dl-status-cell {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
}
.dl-index-sub { font-size: 12.5px; color: var(--color-navy-muted); white-space: nowrap; }
.dl-index-sub.is-running { color: var(--color-violet); font-weight: 500; }

/* 行内操作分层 */
.dl-row-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 6px;
}
.dl-row-primary { min-height: 30px; padding: 4px 12px; font-size: 12.5px; }
.dl-action-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: 30px;
  padding: 4px 9px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--color-navy-muted);
  font-size: 12.5px;
  font-weight: 500;
  transition: background-color 140ms ease, color 140ms ease, border-color 140ms ease;
}
.dl-action-btn:hover { background: var(--color-hover-surface); color: var(--color-navy); }
.dl-action-btn.is-emphasis {
  color: var(--color-violet);
  background: var(--color-violet-soft);
  border-color: rgb(99 91 255 / 18%);
}
.dl-action-btn.is-emphasis:hover { background: rgb(99 91 255 / 16%); }
.dl-action-btn.is-danger:hover {
  color: var(--color-danger);
  background: var(--color-danger-soft);
  border-color: rgb(223 27 65 / 22%);
}

/* 行内移动表单 */
.dl-move-row td {
  padding: 10px 16px;
  background: var(--color-haze);
  border-bottom: 1px solid var(--color-hairline);
}
.dl-move-form {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--spacing-8);
  font-size: 13px;
}
.dl-move-form select {
  min-height: 32px;
  padding: 4px 10px;
  border: 1px solid var(--color-hairline-strong);
  border-radius: 6px;
  background: var(--color-card-white);
}

/* 空态 */
.dl-empty-state {
  padding: 48px var(--spacing-24);
  text-align: center;
  display: grid;
  justify-items: center;
  gap: var(--spacing-8);
}
.dl-empty-title { margin: 0; font-size: 15px; font-weight: 600; color: var(--color-navy); }
.dl-empty-state p { margin: 0; }
.dl-empty-actions { margin-top: var(--spacing-8); }

/* 中等窄屏适配（平板） */
@media (max-width: 960px) {
  .dl-drawer-fields { grid-template-columns: minmax(0, 1fr); }
  .dl-filter-meta { margin-left: 0; width: 100%; justify-content: space-between; }
}

/* 常见窄屏适配（手机端：表格自动降级为结构化卡片，零横向溢出） */
@media (max-width: 768px) {
  .dl-header { flex-direction: column; align-items: stretch; }
  .dl-header-actions { width: 100%; }
  .dl-primary-cta { flex: 1 1 auto; justify-content: center; }

  .dl-filter-bar { flex-direction: column; align-items: stretch; }
  .dl-search-field { flex: none; width: 100%; min-width: 0; }
  .dl-filter-selects { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .dl-select-wrap { width: 100%; justify-content: space-between; }
  .dl-select-wrap select { min-width: 0; flex: 1; }

  .dl-table-wrap { overflow-x: visible; }
  .dl-table,
  .dl-table tbody,
  .dl-table tr,
  .dl-table td { display: block; width: 100%; }
  .dl-table thead { display: none; }

  .dl-row {
    padding: 14px;
    border-bottom: 1px solid var(--color-hairline);
    display: grid !important;
    gap: 10px;
  }
  .dl-row:last-child { border-bottom: 0; }
  .dl-row td {
    padding: 0;
    border: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }
  .dl-row td.col-name { display: block; }
  .dl-row td.col-version::before,
  .dl-row td.col-status::before {
    content: attr(data-label);
    font-size: 12px;
    color: var(--color-navy-muted);
    flex: none;
  }
  .dl-row td.col-actions {
    padding-top: 10px;
    border-top: 1px dashed var(--color-hairline);
    justify-content: flex-start;
  }
  .dl-row-actions { width: 100%; justify-content: flex-start; }
  .dl-move-row td { padding: 12px 14px; }
}
</style>
