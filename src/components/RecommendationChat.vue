<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import {
  IconAlertCircle, IconBolt, IconChevronDown, IconDatabase, IconDownload, IconFileText, IconHistory,
  IconLoader2, IconMessageCircle, IconMicrophone, IconPaperclip, IconPhoto,
  IconPlayerStop, IconPlus, IconSend, IconX,
} from "@tabler/icons-vue";
import { ApiError } from "../api/salespilot";
import { modelConfigs, type ActiveModel } from "../api/modelConfigs";
import { skillsApi, type AvailableSkillView } from "../api/skills";
import { generateUuid } from "../api/uuid";
import { bi, locale, t } from "../i18n";
import {
  ragWorkspace, workspaceError, type ChatAttachmentSummary, type ConversationSummary,
  type ConversationTurn, type ConversationUpdate, type KnowledgeBase, type TurnInput,
} from "../api/ragWorkspace";
import ConversationHistoryList from "./ConversationHistoryList.vue";
import RecommendationReply from "./RecommendationReply.vue";

interface DraftAttachment {
  localId: string;
  file: File;
  filename: string;
  kind: "image" | "document";
  previewUrl: string | null;
  status: "uploading" | "ready" | "failed";
  server: ChatAttachmentSummary | null;
  error: string;
}

interface SpeechRecognitionResultItem {
  isFinal: boolean;
  0: { transcript: string };
}

interface SpeechRecognitionEventLike extends Event {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResultItem>;
}

interface SpeechRecognitionErrorEventLike extends Event {
  error?: string;
}

interface BrowserSpeechRecognition extends EventTarget {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

type SpeechRecognitionCtor = new () => BrowserSpeechRecognition;

const MAX_ATTACHMENTS_PER_TURN = 5;

const props = withDefaults(defineProps<{
  visible: boolean;
  conversationId: string | null;
  accountScope: string;
  preferredBaseId?: string | null;
  slashHintEnabled?: boolean;
  canDownloadManuals?: boolean;
  canExportReports?: boolean;
}>(), {
  preferredBaseId: null,
  slashHintEnabled: true,
  canDownloadManuals: true,
  canExportReports: true,
});
const emit = defineEmits<{ expired: []; selectConversation: [id: string | null] }>();
const activeModel = ref<ActiveModel | null>(null);
const bases = ref<KnowledgeBase[]>([]);
const basesLoaded = ref(false);
const selectedBaseIds = ref<string[]>(["default"]);
const kbPickerOpen = ref(false);
const composerBox = ref<HTMLElement | null>(null);
const primaryBaseId = computed(() => selectedBaseIds.value[0] ?? "default");
const draftAttachments = ref<DraftAttachment[]>([]);
const draftConversationId = ref<string | null>(null);
const isDragOver = ref(false);
const fileInput = ref<HTMLInputElement | null>(null);
const lightboxItem = ref<ChatAttachmentSummary | null>(null);
const lightboxDialog = ref<HTMLDialogElement | null>(null);
const voiceState = ref<"idle" | "listening" | "transcribing">("idle");
const voiceNotice = ref("");
const availableSkills = ref<AvailableSkillView[]>([]);
const selectedSkill = ref<AvailableSkillView | null>(null);
const slashPickerOpen = ref(false);
const activeSkillIndex = ref(0);
const dismissedSlashToken = ref<string | null>(null);
const canChooseBase = computed(() =>
  !loadingThread.value && !busy.value && !hasUploadingAttachment.value);
const selectableBases = computed(() => bases.value.filter(base =>
  base.knowledge_base_id === "default" || base.active_index_version));
const selectedBaseAvailable = computed(() => {
  if (!basesLoaded.value) return selectedBaseIds.value.length > 0;
  return selectedBaseIds.value.some(id => selectableBases.value.some(base => base.knowledge_base_id === id));
});
const validSelectedBases = computed(() => {
  const byId = new Map(selectableBases.value.map(base => [base.knowledge_base_id, base]));
  return selectedBaseIds.value.map(id => byId.get(id)).filter((b): b is KnowledgeBase => Boolean(b));
});
const selectedBaseLabel = computed(() => {
  const chosen = validSelectedBases.value;
  if (!chosen.length) return t("chat.kbLockedOption");
  if (chosen.length === 1) return chosen[0].name;
  return `${chosen[0].name} · ${t("chat.kbMultiSelected", { count: chosen.length })}`;
});
const hasUploadingAttachment = computed(() =>
  draftAttachments.value.some(item => item.status === "uploading"));
const readyAttachmentIds = computed(() =>
  draftAttachments.value
    .filter(item => item.status === "ready" && item.server)
    .map(item => item.server!.attachment_id));
const canSend = computed(() =>
  !busy.value
  && !loadingThread.value
  && !threadError.value
  && !hasUploadingAttachment.value
  && voiceState.value !== "transcribing"
  && selectedBaseAvailable.value
  && (!!draft.value.trim() || readyAttachmentIds.value.length > 0 || !!selectedSkill.value));
const slashTokenMatch = computed(() => /^\/([a-zA-Z0-9\-]*)$/.exec(draft.value));
const isSlashMenuOpen = computed(() =>
  !busy.value
  && !loadingThread.value
  && !threadError.value
  && (
    slashPickerOpen.value
    || (slashTokenMatch.value !== null && dismissedSlashToken.value !== slashTokenMatch.value[0])
  ));
const filteredSkills = computed(() => {
  const token = (slashTokenMatch.value?.[1] ?? "").trim().toLowerCase();
  if (!token) return availableSkills.value;
  return availableSkills.value.filter(item =>
    item.slug.toLowerCase().includes(token)
    || item.name_zh.toLowerCase().includes(token)
    || item.name_en.toLowerCase().includes(token)
    || item.summary_zh.toLowerCase().includes(token)
    || item.summary_en.toLowerCase().includes(token),
  );
});
const openedId = ref<string | null>(null);
const turns = ref<ConversationTurn[]>([]);
const before = ref<string | null>(null);
const loadingThread = ref(false);
const loadingOlder = ref(false);
const threadError = ref("");
const olderError = ref("");
const draft = ref("");
const busy = ref(false);
const error = ref("");
const transcript = ref<HTMLElement | null>(null);
const input = ref<HTMLTextAreaElement | null>(null);
const historyOpen = ref(false);
const historyItems = ref<ConversationSummary[]>([]);
const historyOffset = ref<number | null>(null);
const historyQuery = ref("");
const historyBusy = ref(false);
const historyMutating = ref(false);
const historyError = ref("");
const historyNotice = ref("");
const historyToggle = ref<HTMLButtonElement | null>(null);
const historyDrawer = ref<HTMLElement | null>(null);
const narrowScreen = window.matchMedia("(max-width: 1050px)");
const narrow = ref(narrowScreen.matches);
const updateWidth = () => { narrow.value = narrowScreen.matches; };
narrowScreen.addEventListener("change", updateWidth);

let mounted = true;
let threadVersion = 0;
let historyVersion = 0;
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let attempt: TurnInput | null = null;
let sending: { id: string; controller: AbortController } | null = null;
let dragCounter = 0;
let speechRec: BrowserSpeechRecognition | null = null;
let mediaRecorder: MediaRecorder | null = null;
let mediaStream: MediaStream | null = null;
let audioChunks: BlobPart[] = [];
const deletionChannel = typeof BroadcastChannel !== "undefined"
  ? new BroadcastChannel("salespilot:conversation-deleted:" + props.accountScope) : null;
deletionChannel?.addEventListener("message", ({ data }) => {
  if (typeof data === "string") clearDeletedConversation(data);
});

function handleDocumentPointerDown(event: PointerEvent) {
  if (!kbPickerOpen.value) return;
  const target = event.target as Node | null;
  if (composerBox.value && target && !composerBox.value.contains(target)) {
    kbPickerOpen.value = false;
  }
}

onBeforeUnmount(() => {
  mounted = false;
  document.removeEventListener("pointerdown", handleDocumentPointerDown);
  narrowScreen.removeEventListener("change", updateWidth);
  clearTimeout(searchTimer);
  deletionChannel?.close();
  sending?.controller.abort();
  stopVoiceSession(true);
  clearDraftAttachments(false);
});

function syncInputHeight() {
  const el = input.value;
  if (!el) return;
  el.style.height = "auto";
  const nextHeight = Math.min(Math.max(el.scrollHeight, 56), 200);
  el.style.height = `${nextHeight}px`;
  el.style.overflowY = el.scrollHeight > 200 ? "auto" : "hidden";
}

onMounted(() => {
  document.addEventListener("pointerdown", handleDocumentPointerDown);
  void nextTick(syncInputHeight);
});

watch(draft, () => {
  if (dismissedSlashToken.value !== null && slashTokenMatch.value?.[0] !== dismissedSlashToken.value) {
    dismissedSlashToken.value = null;
  }
  void nextTick(syncInputHeight);
}, { flush: "post" });

watch(filteredSkills, items => {
  if (activeSkillIndex.value >= items.length) {
    activeSkillIndex.value = Math.max(0, items.length - 1);
  }
});

watch(() => props.accountScope, () => {
  selectedSkill.value = null;
  slashPickerOpen.value = false;
  if (props.visible) void refreshSkills();
});

function showError(failure: unknown) {
  return workspaceError(failure, () => { if (mounted) emit("expired"); });
}

async function refreshModel() {
  activeModel.value = null;
  try {
    activeModel.value = await modelConfigs.active();
  } catch (failure) {
    if (mounted && failure instanceof ApiError && failure.status === 401) emit("expired");
  }
}

function defaultBaseForAccount(): string {
  const options = selectableBases.value;
  if (props.preferredBaseId && options.some(b => b.knowledge_base_id === props.preferredBaseId)) {
    return props.preferredBaseId;
  }
  if (options.some(b => b.knowledge_base_id === "default")) {
    return "default";
  }
  return options[0]?.knowledge_base_id ?? "default";
}

async function refreshBases() {
  try {
    const available = await ragWorkspace.knowledgeBases();
    if (!mounted) return;
    bases.value = available ?? [];
    basesLoaded.value = true;
    const validIds = new Set(selectableBases.value.map(b => b.knowledge_base_id));
    if (!openedId.value && !selectedBaseIds.value.some(id => validIds.has(id))) {
      selectedBaseIds.value = [defaultBaseForAccount()];
    }
  } catch (failure) {
    if (mounted && failure instanceof ApiError && failure.status === 401) emit("expired");
  }
}

function toggleKbPicker() {
  if (!canChooseBase.value) return;
  slashPickerOpen.value = false;
  kbPickerOpen.value = !kbPickerOpen.value;
  if (kbPickerOpen.value) void refreshBases();
}

function toggleBaseSelection(kbId: string) {
  const exists = selectedBaseIds.value.includes(kbId);
  if (exists) {
    if (selectedBaseIds.value.length <= 1) return;
    selectedBaseIds.value = selectedBaseIds.value.filter(id => id !== kbId);
  } else {
    const ordered = selectableBases.value
      .map(b => b.knowledge_base_id)
      .filter(id => id === kbId || selectedBaseIds.value.includes(id));
    selectedBaseIds.value = ordered.length ? ordered : [...selectedBaseIds.value, kbId];
  }
}

function selectAllBases() {
  const all = selectableBases.value.map(b => b.knowledge_base_id);
  if (all.length) selectedBaseIds.value = all;
}

function resetDefaultBase() {
  selectedBaseIds.value = [defaultBaseForAccount()];
}

async function refreshSkills() {
  try {
    const res = await skillsApi.available();
    if (!mounted) return;
    availableSkills.value = res.skills ?? [];
    if (selectedSkill.value) {
      const updated = availableSkills.value.find(item => item.skill_id === selectedSkill.value?.skill_id) ?? null;
      selectedSkill.value = updated;
    }
  } catch (failure) {
    if (mounted && failure instanceof ApiError && failure.status === 401) emit("expired");
  }
}

function chooseSkill(skill: AvailableSkillView) {
  selectedSkill.value = skill;
  slashPickerOpen.value = false;
  dismissedSlashToken.value = null;
  if (/^\/[a-zA-Z0-9\-]*$/.test(draft.value)) {
    draft.value = "";
  }
  void nextTick(() => {
    syncInputHeight();
    input.value?.focus();
  });
}

function toggleSlashPicker() {
  if (busy.value || loadingThread.value || threadError.value) return;
  kbPickerOpen.value = false;
  slashPickerOpen.value = !slashPickerOpen.value;
  if (slashPickerOpen.value) {
    activeSkillIndex.value = 0;
    void refreshSkills();
  }
}

function dismissSlashMenu() {
  if (slashTokenMatch.value) {
    dismissedSlashToken.value = slashTokenMatch.value[0];
  }
  slashPickerOpen.value = false;
}

async function scrollToLatest() {
  await nextTick();
  transcript.value?.scrollTo({ top: transcript.value.scrollHeight });
}

async function loadThread(id: string | null, keepDraft = false) {
  const version = ++threadVersion;
  openedId.value = id;
  turns.value = [];
  before.value = null;
  threadError.value = "";
  olderError.value = "";
  loadingOlder.value = false;
  loadingThread.value = id !== null;
  if (!keepDraft) {
    draft.value = "";
    error.value = "";
    attempt = null;
    selectedSkill.value = null;
    slashPickerOpen.value = false;
    kbPickerOpen.value = false;
    selectedBaseIds.value = [defaultBaseForAccount()];
    clearDraftAttachments(true);
  }
  if (!id) return;
  try {
    const thread = await ragWorkspace.conversation(id);
    if (version !== threadVersion) return;
    selectedBaseIds.value = thread.knowledge_base_ids?.length
      ? [...thread.knowledge_base_ids]
      : [thread.knowledge_base_id ?? "default"];
    turns.value = thread.turns;
    before.value = thread.before;
    loadingThread.value = false;
    await scrollToLatest();
  } catch (failure) {
    if (version === threadVersion) threadError.value = showError(failure);
  } finally {
    if (version === threadVersion) loadingThread.value = false;
  }
}

async function loadOlder() {
  const id = openedId.value;
  if (!id || !before.value || loadingOlder.value) return;
  const version = threadVersion;
  loadingOlder.value = true;
  olderError.value = "";
  try {
    const thread = await ragWorkspace.conversation(id, before.value);
    if (version !== threadVersion) return;
    const area = transcript.value;
    const height = area?.scrollHeight ?? 0;
    const top = area?.scrollTop ?? 0;
    turns.value = [...thread.turns, ...turns.value];
    before.value = thread.before;
    await nextTick();
    if (area && version === threadVersion) area.scrollTop = top + area.scrollHeight - height;
  } catch (failure) {
    if (version === threadVersion) olderError.value = showError(failure);
  } finally {
    if (version === threadVersion) loadingOlder.value = false;
  }
}

async function loadHistory(append = false) {
  clearTimeout(searchTimer);
  const offset = append ? historyOffset.value : 0;
  if (offset === null) return;
  const version = ++historyVersion;
  historyBusy.value = true;
  historyError.value = "";
  try {
    const page = await ragWorkspace.conversations(offset, historyQuery.value.trim());
    if (version !== historyVersion) return;
    const items = append ? [...historyItems.value, ...page.items] : page.items;
    const seen = new Set<string>();
    historyItems.value = items.filter(item => {
      if (seen.has(item.conversation_id)) return false;
      seen.add(item.conversation_id);
      return true;
    });
    historyOffset.value = page.next_offset;
  } catch (failure) {
    if (version === historyVersion) historyError.value = showError(failure);
  } finally {
    if (version === historyVersion) historyBusy.value = false;
  }
}

watch(historyQuery, () => {
  ++historyVersion;
  historyItems.value = [];
  historyOffset.value = null;
  historyNotice.value = "";
  historyError.value = "";
  historyBusy.value = true;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { if (historyOpen.value) void loadHistory(); }, 200);
});

function clearDeletedConversation(id: string) {
  ++historyVersion;
  historyItems.value = historyItems.value.filter(item => item.conversation_id !== id);
  if (sending?.id === id) sending.controller.abort();
  if (openedId.value === id || props.conversationId === id || attempt?.conversation_id === id) reset(false);
  if (historyOpen.value) void loadHistory();
}

async function updateHistoryItem(id: string, changes: ConversationUpdate | null) {
  if (historyMutating.value) return;
  historyMutating.value = true;
  historyError.value = "";
  historyNotice.value = "";
  try {
    if (changes === null) {
      await ragWorkspace.deleteConversation(id);
      if (!mounted) return;
      clearDeletedConversation(id);
      historyNotice.value = "会话已删除。";
      deletionChannel?.postMessage(id);
    } else {
      await ragWorkspace.updateConversation(id, changes);
      if (mounted && historyOpen.value) await loadHistory();
    }
  } catch (failure) {
    if (mounted) historyError.value = showError(failure);
  } finally {
    historyMutating.value = false;
  }
}

function closeHistory(restoreFocus = true) {
  if (historyDrawer.value instanceof HTMLDialogElement) historyDrawer.value.close();
  historyOpen.value = false;
  if (restoreFocus) void nextTick(() => historyToggle.value?.focus());
}

function toggleHistory() {
  if (historyOpen.value) closeHistory();
  else {
    historyOpen.value = true;
    void loadHistory();
  }
}

watch([historyOpen, narrow], async () => {
  await nextTick();
  const drawer = historyDrawer.value;
  if (historyOpen.value && drawer instanceof HTMLDialogElement && !drawer.open) drawer.showModal();
});

watch(() => props.conversationId, id => {
  if (id !== openedId.value) void loadThread(id);
}, { immediate: true });

watch(() => props.visible, visible => {
  if (!visible) {
    closeHistory(false);
    slashPickerOpen.value = false;
    kbPickerOpen.value = false;
    return;
  }
  void refreshModel();
  void refreshBases();
  void refreshSkills();
  if (openedId.value && !busy.value && !loadingThread.value) void loadThread(openedId.value, true);
  void nextTick(syncInputHeight);
});
if (props.visible) {
  void refreshModel();
  void refreshBases();
  void refreshSkills();
}

function restoreConversation(id: string) {
  if (narrow.value) closeHistory();
  if (id === openedId.value) {
    if (!loadingThread.value) void loadThread(id, true);
    return;
  }
  emit("selectConversation", id);
}

function reset(focus = true) {
  void loadThread(null);
  emit("selectConversation", null);
  if (focus) void nextTick(() => input.value?.focus());
}

function resolveTargetConversationId(): string {
  if (props.conversationId) return props.conversationId;
  if (openedId.value) return openedId.value;
  if (!draftConversationId.value) draftConversationId.value = generateUuid();
  return draftConversationId.value;
}

function inferAttachmentKind(file: File): "image" | "document" {
  const mime = (file.type || "").toLowerCase();
  if (mime.startsWith("image/")) return "image";
  const lower = file.name.toLowerCase();
  if (lower.endsWith(".png") || lower.endsWith(".jpg") || lower.endsWith(".jpeg") || lower.endsWith(".webp")) {
    return "image";
  }
  return "document";
}

function revokePreview(item: DraftAttachment) {
  if (item.previewUrl) {
    URL.revokeObjectURL(item.previewUrl);
    item.previewUrl = null;
  }
}

const deletingAttachmentIds = new Set<string>();

function deleteDraftAttachmentRemote(attachmentId?: string | null) {
  if (!attachmentId || deletingAttachmentIds.has(attachmentId)) return;
  deletingAttachmentIds.add(attachmentId);
  void ragWorkspace.deleteChatAttachment(attachmentId).catch(() => {}).finally(() => {
    deletingAttachmentIds.delete(attachmentId);
  });
}

function clearDraftAttachments(deleteRemote = false) {
  const items = draftAttachments.value.splice(0);
  draftConversationId.value = null;
  dragCounter = 0;
  isDragOver.value = false;
  for (const item of items) {
    revokePreview(item);
    if (deleteRemote) deleteDraftAttachmentRemote(item.server?.attachment_id);
  }
}

function triggerFilePicker() {
  if (busy.value || loadingThread.value || threadError.value) return;
  fileInput.value?.click();
}

function onFileInputChange(event: Event) {
  const target = event.target as HTMLInputElement | null;
  const files = target?.files;
  if (files?.length) void addFiles(files);
  if (target) target.value = "";
}

function onDragEnter(event: DragEvent) {
  if (busy.value || loadingThread.value || threadError.value) return;
  if (!event.dataTransfer?.types.includes("Files")) return;
  dragCounter += 1;
  isDragOver.value = true;
}

function onDragOver(event: DragEvent) {
  if (busy.value || loadingThread.value || threadError.value) return;
  if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
}

function onDragLeave(event: DragEvent) {
  if (!event.dataTransfer?.types.includes("Files")) return;
  dragCounter = Math.max(0, dragCounter - 1);
  if (dragCounter === 0) isDragOver.value = false;
}

function onDrop(event: DragEvent) {
  dragCounter = 0;
  isDragOver.value = false;
  if (busy.value || loadingThread.value || threadError.value) return;
  const files = event.dataTransfer?.files;
  if (files?.length) void addFiles(files);
}

function handlePaste(event: ClipboardEvent) {
  if (busy.value || loadingThread.value || threadError.value) return;
  const files: File[] = [];
  const items = event.clipboardData?.items;
  if (items) {
    for (let i = 0; i < items.length; i += 1) {
      const item = items[i];
      if (item.kind === "file") {
        const pastedFile = item.getAsFile();
        if (pastedFile) files.push(pastedFile);
      }
    }
  } else if (event.clipboardData?.files?.length) {
    files.push(...Array.from(event.clipboardData.files));
  }
  if (files.length) {
    event.preventDefault();
    void addFiles(files);
  }
}

async function addFiles(fileList: FileList | File[]) {
  const incoming = Array.from(fileList).filter(file => file.size >= 0);
  if (!incoming.length) return;
  const availableSlots = MAX_ATTACHMENTS_PER_TURN - draftAttachments.value.length;
  if (availableSlots <= 0) {
    error.value = `单轮最多上传 ${MAX_ATTACHMENTS_PER_TURN} 个附件，请先移除部分附件。`;
    return;
  }
  const accepted = incoming.slice(0, availableSlots);
  if (incoming.length > availableSlots) {
    error.value = `单轮最多上传 ${MAX_ATTACHMENTS_PER_TURN} 个附件，已截取前 ${availableSlots} 个。`;
  } else {
    error.value = "";
  }
  const targetConvId = resolveTargetConversationId();
  const knowledgeBase = primaryBaseId.value;
  await Promise.all(accepted.map(async file => {
    const localId = generateUuid();
    const kind = inferAttachmentKind(file);
    const filename = file.name || (kind === "image" ? "clipboard-image.png" : "attachment");
    const entry: DraftAttachment = {
      localId,
      file,
      filename,
      kind,
      previewUrl: kind === "image" ? URL.createObjectURL(file) : null,
      status: "uploading",
      server: null,
      error: "",
    };
    draftAttachments.value.push(entry);
    try {
      const uploaded = await ragWorkspace.uploadChatAttachment(file, targetConvId, knowledgeBase);
      const current = draftAttachments.value.find(item => item.localId === localId);
      if (!mounted || !current) {
        deleteDraftAttachmentRemote(uploaded.attachment_id);
        return;
      }
      current.server = uploaded;
      if (uploaded.status === "ready") {
        current.status = "ready";
        current.error = "";
      } else {
        current.status = "failed";
        current.error = uploaded.error_message || "附件解析失败";
      }
    } catch (failure) {
      const current = draftAttachments.value.find(item => item.localId === localId);
      if (!mounted || !current) return;
      current.status = "failed";
      current.error = showError(failure);
    }
  }));
}

function removeDraftAttachment(localId: string) {
  const index = draftAttachments.value.findIndex(item => item.localId === localId);
  if (index === -1) return;
  const [removed] = draftAttachments.value.splice(index, 1);
  revokePreview(removed);
  deleteDraftAttachmentRemote(removed.server?.attachment_id);
  if (!draftAttachments.value.length && !openedId.value && !props.conversationId) {
    draftConversationId.value = null;
  }
}

function appendSpeechText(snippet: string) {
  const cleaned = snippet.trim();
  if (!cleaned) return;
  const current = draft.value;
  if (!current.trim()) {
    draft.value = cleaned;
  } else {
    const needsSpace = /[A-Za-z0-9]$/.test(current) && /^[A-Za-z0-9]/.test(cleaned);
    draft.value = current + (needsSpace ? " " : "") + cleaned;
  }
  void nextTick(syncInputHeight);
}

function releaseMediaTracks() {
  if (mediaStream) {
    for (const track of mediaStream.getTracks()) track.stop();
    mediaStream = null;
  }
}

function stopVoiceSession(abortOnly = false) {
  if (speechRec) {
    const rec = speechRec;
    speechRec = null;
    rec.onresult = null;
    rec.onerror = null;
    rec.onend = null;
    try {
      if (abortOnly) rec.abort();
      else rec.stop();
    } catch {
      // ignore recognition stop failures
    }
  }
  if (mediaRecorder) {
    const recorder = mediaRecorder;
    if (abortOnly) {
      recorder.ondataavailable = null;
      recorder.onstop = null;
      mediaRecorder = null;
      audioChunks = [];
      releaseMediaTracks();
    } else if (recorder.state !== "inactive") {
      try {
        recorder.stop();
      } catch {
        mediaRecorder = null;
        releaseMediaTracks();
      }
      return;
    }
  }
  releaseMediaTracks();
  if (voiceState.value !== "transcribing") {
    voiceState.value = "idle";
    voiceNotice.value = "";
  }
}

function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  const win = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return win.SpeechRecognition ?? win.webkitSpeechRecognition ?? null;
}

async function startRecorderFallback() {
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
    error.value = "当前浏览器不支持语音输入，建议使用 Chrome / Edge 或直接输入文字。";
    return;
  }
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    audioChunks = [];
    const preferredMime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"]
      .find(type => typeof MediaRecorder.isTypeSupported === "function" && MediaRecorder.isTypeSupported(type));
    const recorder = preferredMime
      ? new MediaRecorder(mediaStream, { mimeType: preferredMime })
      : new MediaRecorder(mediaStream);
    mediaRecorder = recorder;
    recorder.ondataavailable = event => {
      if (event.data && event.data.size > 0) audioChunks.push(event.data);
    };
    recorder.onstop = async () => {
      const chunks = audioChunks.slice();
      const mimeType = recorder.mimeType || "audio/webm";
      audioChunks = [];
      mediaRecorder = null;
      releaseMediaTracks();
      if (!mounted) return;
      if (!chunks.length) {
        voiceState.value = "idle";
        voiceNotice.value = "";
        return;
      }
      voiceState.value = "transcribing";
      voiceNotice.value = "正在转写语音…";
      try {
        const ext = mimeType.includes("mp4") ? "voice.m4a" : mimeType.includes("ogg") ? "voice.ogg" : "voice.webm";
        const blob = new Blob(chunks, { type: mimeType });
        const result = await ragWorkspace.transcribeSpeech(blob, ext);
        if (!mounted) return;
        appendSpeechText(result.text);
        error.value = "";
      } catch (failure) {
        if (!mounted) return;
        if (failure instanceof ApiError && (failure.code === "stt_not_configured" || failure.status === 503)) {
          error.value = "后端尚未配置语音转写服务（STT），请使用 Chrome / Edge 浏览器语音输入或直接输入文字。";
        } else {
          error.value = showError(failure);
        }
      } finally {
        if (mounted) {
          voiceState.value = "idle";
          voiceNotice.value = "";
        }
      }
    };
    recorder.start();
    voiceState.value = "listening";
    voiceNotice.value = "正在录音…再次点击麦克风结束并转写";
  } catch (failure) {
    releaseMediaTracks();
    voiceState.value = "idle";
    voiceNotice.value = "";
    const domName = failure instanceof DOMException ? failure.name : "";
    if (domName === "NotAllowedError" || domName === "PermissionDeniedError") {
      error.value = "麦克风权限被拒绝，请在浏览器地址栏允许访问麦克风后重试。";
    } else if (domName === "NotFoundError" || domName === "DevicesNotFoundError") {
      error.value = "未检测到可用麦克风设备。";
    } else {
      error.value = "无法启动录音，请检查麦克风权限或手动输入文字。";
    }
  }
}

function toggleVoice() {
  if (busy.value || loadingThread.value || threadError.value || voiceState.value === "transcribing") return;
  if (voiceState.value === "listening") {
    stopVoiceSession(false);
    return;
  }
  error.value = "";
  const RecognitionCtor = getSpeechRecognitionCtor();
  if (RecognitionCtor) {
    try {
      const rec = new RecognitionCtor();
      rec.lang = "zh-CN";
      rec.interimResults = true;
      rec.continuous = true;
      rec.onresult = event => {
        if (!mounted) return;
        let interim = "";
        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          const item = event.results[i];
          const textPart = item?.[0]?.transcript ?? "";
          if (item.isFinal) appendSpeechText(textPart);
          else interim += textPart;
        }
        voiceNotice.value = interim.trim() ? `识别中：${interim.trim()}` : "正在聆听…再次点击结束";
      };
      rec.onerror = event => {
        if (!mounted) return;
        const code = event.error ?? "";
        if (code === "not-allowed" || code === "service-not-allowed") {
          error.value = "麦克风或语音识别权限被拒绝，请在浏览器中允许访问后重试。";
        } else if (code === "audio-capture") {
          error.value = "未检测到可用麦克风设备。";
        } else if (code === "no-speech") {
          error.value = "未检测到清晰语音输入，请重试。";
        } else if (code !== "aborted") {
          error.value = "浏览器语音识别服务不可用，请重试或改用文字输入。";
        }
        speechRec = null;
        voiceState.value = "idle";
        voiceNotice.value = "";
      };
      rec.onend = () => {
        speechRec = null;
        if (mounted && voiceState.value === "listening") {
          voiceState.value = "idle";
          voiceNotice.value = "";
        }
      };
      speechRec = rec;
      voiceState.value = "listening";
      voiceNotice.value = "正在聆听…请清晰口述需求，再次点击结束";
      rec.start();
      return;
    } catch {
      speechRec = null;
      voiceState.value = "idle";
      voiceNotice.value = "";
    }
  }
  void startRecorderFallback();
}

function turnAttachments(turn: ConversationTurn): ChatAttachmentSummary[] {
  return turn.attachments?.length ? turn.attachments : (turn.reply?.attachments ?? []);
}

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function openLightbox(att: ChatAttachmentSummary) {
  lightboxItem.value = att;
  void nextTick(() => {
    const dlg = lightboxDialog.value;
    if (dlg && !dlg.open) dlg.showModal();
  });
}

function closeLightbox() {
  if (lightboxDialog.value?.open) lightboxDialog.value.close();
  lightboxItem.value = null;
}

function onLightboxBackdropClick(event: MouseEvent) {
  if (event.target === lightboxDialog.value) closeLightbox();
}

async function send() {
  const text = draft.value.trim();
  const attachmentIds = readyAttachmentIds.value;
  const activeSkill = selectedSkill.value;
  if (
    (!text && !attachmentIds.length && !activeSkill)
    || busy.value
    || loadingThread.value
    || threadError.value
    || hasUploadingAttachment.value
    || voiceState.value === "transcribing"
    || !selectedBaseAvailable.value
  ) {
    return;
  }
  if (voiceState.value === "listening") stopVoiceSession(false);
  slashPickerOpen.value = false;
  kbPickerOpen.value = false;
  const id = props.conversationId;
  const targetConvId = resolveTargetConversationId();
  const validSet = new Set(selectableBases.value.map(b => b.knowledge_base_id));
  const chosenKbs = selectedBaseIds.value.filter(kb => validSet.has(kb));
  const targetKbs = chosenKbs.length ? chosenKbs : [defaultBaseForAccount()];
  if (
    !attempt
    || attempt.text !== text
    || attempt.knowledge_base_id !== targetKbs[0]
    || JSON.stringify(attempt.knowledge_base_ids ?? []) !== JSON.stringify(targetKbs)
    || attempt.locale !== locale.value
    || attempt.skill_id !== activeSkill?.skill_id
    || JSON.stringify(attempt.attachment_ids ?? []) !== JSON.stringify(attachmentIds)
  ) {
    attempt = {
      conversation_id: targetConvId,
      client_request_id: generateUuid(),
      text,
      knowledge_base_id: targetKbs[0],
      knowledge_base_ids: targetKbs,
      attachment_ids: attachmentIds.length ? [...attachmentIds] : undefined,
      skill_id: activeSkill?.skill_id,
      locale: locale.value,
    };
  }
  const body = attempt;
  const controller = new AbortController();
  sending = { id: body.conversation_id, controller };
  error.value = "";
  busy.value = true;
  try {
    const reply = await ragWorkspace.sendTurn(body, controller.signal);
    if (!mounted || controller.signal.aborted || props.conversationId !== id) return;
    openedId.value = reply.conversation_id;
    const displayText = activeSkill
      ? `${activeSkill.command}${text ? " " + text : ""}`
      : (text || "请结合上传的附件进行产品选型或技术分析。");
    turns.value.push({
      turn_id: reply.turn_id,
      text: displayText,
      attachments: reply.attachments ?? [],
      reply,
    });
    draft.value = "";
    selectedSkill.value = null;
    attempt = null;
    clearDraftAttachments(false);
    if (id !== reply.conversation_id) emit("selectConversation", reply.conversation_id);
    if (historyOpen.value) void loadHistory();
    await scrollToLatest();
  } catch (failure) {
    if (!mounted || controller.signal.aborted || props.conversationId !== id) return;
    if (failure instanceof ApiError && failure.code === "recommendation_sources_changed") attempt = null;
    if (
      failure instanceof ApiError
      && (failure.code === "skill_not_published" || failure.code === "skill_forbidden" || failure.code === "skill_not_found")
    ) {
      selectedSkill.value = null;
      attempt = null;
      void refreshSkills();
    }
    if (failure instanceof ApiError && failure.code === "conversation_knowledge_base_conflict" && id) {
      void loadThread(id, true);
    }
    if (id && failure instanceof ApiError && failure.code === "conversation_not_found") {
      clearDeletedConversation(id);
      error.value = "会话已删除。请开始新对话。";
      return;
    }
    error.value = showError(failure);
    if (id && failure instanceof ApiError && failure.code === "conversation_changed") void loadThread(id, true);
  } finally {
    sending = null;
    busy.value = false;
    if (props.visible && !historyOpen.value) void nextTick(() => input.value?.focus());
  }
}

function sendOnEnter(event: KeyboardEvent) {
  if (event.isComposing || event.shiftKey || event.keyCode === 229) return;
  event.preventDefault();
  void send();
}

function onTextareaKeydown(event: KeyboardEvent) {
  if (isSlashMenuOpen.value) {
    const items = filteredSkills.value;
    if (event.key === "ArrowDown" && items.length) {
      event.preventDefault();
      activeSkillIndex.value = (activeSkillIndex.value + 1) % items.length;
      return;
    }
    if (event.key === "ArrowUp" && items.length) {
      event.preventDefault();
      activeSkillIndex.value = (activeSkillIndex.value - 1 + items.length) % items.length;
      return;
    }
    if ((event.key === "Enter" || event.key === "Tab") && !event.isComposing && event.keyCode !== 229) {
      if (items[activeSkillIndex.value]) {
        event.preventDefault();
        chooseSkill(items[activeSkillIndex.value]);
        return;
      }
    }
    if (event.key === "Escape") {
      event.preventDefault();
      dismissSlashMenu();
      return;
    }
  }
  if (kbPickerOpen.value && event.key === "Escape") {
    event.preventDefault();
    kbPickerOpen.value = false;
    return;
  }
  if (event.key === "Enter") {
    sendOnEnter(event);
  }
}
</script>

<template>
  <div class="chat-workspace" :class="{ 'chat-history-expanded': historyOpen && !narrow }">
    <component :is="narrow ? 'dialog' : 'aside'" v-if="historyOpen" id="chat-history"
      ref="historyDrawer" class="chat-history" aria-labelledby="chat-history-title" @cancel.prevent="closeHistory()">
      <div class="chat-history-layout">
        <div class="chat-history-header">
          <h2 id="chat-history-title">{{ t("chat.historyDrawerTitle") }}</h2>
          <button class="icon-button" type="button" :aria-label="t('chat.closeHistoryAria')" autofocus @click="closeHistory()">
            <IconX :size="16" aria-hidden="true" />
          </button>
        </div>
        <div class="chat-history-scroll">
          <p v-if="historyError" class="b1-error" role="alert">{{ historyError }}</p>
          <p v-if="historyNotice" class="muted chat-history-empty" role="status">{{ historyNotice }}</p>
          <ConversationHistoryList v-model:search="historyQuery" :items="historyItems" :selected-id="openedId"
            :selecting-disabled="busy" :mutating="historyMutating" @open="restoreConversation"
            @update="updateHistoryItem" @remove="updateHistoryItem($event, null)" />
          <button v-if="historyError" class="text-button" type="button" @click="loadHistory()">{{ t("chat.refreshHistory") }}</button>
          <p v-else-if="!historyItems.length" class="muted chat-history-empty" role="status">
            {{ historyBusy ? t("chat.historyLoading") : historyQuery.trim() ? t("chat.historyNoMatch") :
              t("chat.historyEmpty") }}
          </p>
          <button v-if="historyOffset !== null && !historyError" class="text-button" type="button"
            :disabled="historyBusy" @click="loadHistory(true)">{{ t("chat.loadMoreHistory") }}</button>
        </div>
      </div>
    </component>
    <section class="chat-panel" :aria-label="t('nav.selection')">
      <div class="chat-header">
        <div class="chat-header-inner">
          <div class="chat-agent-heading">
            <strong><IconMessageCircle :size="17" :stroke="1.8" aria-hidden="true" /> {{ t("chat.agentTitle") }}</strong>
            <span v-if="activeModel" class="chat-model-label"
              :title="activeModel.model_id ? `${activeModel.name} · ${activeModel.model_id}` : activeModel.name">
              {{ activeModel.name }}<template v-if="activeModel.model_id"> · {{ activeModel.model_id }}</template>
            </span>
          </div>
          <div class="chat-actions">
            <button ref="historyToggle" class="text-button chat-history-btn" :class="{ 'is-active': historyOpen }"
              type="button" :aria-expanded="historyOpen"
              :aria-controls="historyOpen ? 'chat-history' : undefined" :aria-haspopup="narrow ? 'dialog' : undefined"
              @click="toggleHistory">
              <IconHistory :size="15" aria-hidden="true" /> <span>{{ t("chat.historyBtn") }}</span>
            </button>
            <button class="text-button chat-new-btn" type="button" :disabled="busy" @click="reset()">
              <IconPlus :size="15" aria-hidden="true" /> <span>{{ t("chat.newChatBtn") }}</span>
            </button>
          </div>
        </div>
      </div>
      <div ref="transcript" class="chat-transcript" role="log" :aria-label="t('nav.selection')">
        <div class="chat-messages">
          <div v-if="loadingThread" class="chat-empty muted" role="status">{{ t("chat.loadingThread") }}</div>
          <div v-else-if="threadError" class="chat-empty">
            <p role="alert">{{ threadError }}</p>
            <button class="text-button" type="button" @click="loadThread(openedId, true)">{{ t("common.retry") }}</button>
          </div>
          <div v-else-if="!turns.length" class="chat-empty">
            <IconMessageCircle :size="26" :stroke="1.6" aria-hidden="true" />
            <h2>{{ t("chat.emptyHeading") }}</h2>
            <p>{{ t("chat.emptyDesc") }}</p>
            <div v-if="availableSkills.length && slashHintEnabled" class="chat-empty-skills">
              <button
                v-for="skill in availableSkills.slice(0, 5)"
                :key="skill.skill_id"
                type="button"
                class="chat-empty-skill-chip"
                :title="locale === 'en-US' ? skill.summary_en : skill.summary_zh"
                @click="chooseSkill(skill)"
              >
                <IconBolt :size="13" aria-hidden="true" />
                <code>{{ skill.command }}</code>
                <span>{{ locale === "en-US" ? skill.name_en : skill.name_zh }}</span>
              </button>
            </div>
          </div>
          <div v-if="before" class="chat-older">
            <p v-if="olderError" class="b1-error" role="alert">{{ olderError }}</p>
            <button class="text-button" type="button" :disabled="loadingOlder" @click="loadOlder">
              {{ loadingOlder ? t("chat.loadingOlder") : t("chat.loadOlder") }}
            </button>
          </div>
          <div v-for="turn in turns" :key="turn.turn_id" class="chat-turn">
            <div class="chat-user">
              <span class="chat-speaker">{{ t("chat.speakerUser") }}</span>
              <p>{{ turn.text }}</p>
              <div v-if="turnAttachments(turn).length" class="chat-user-attachments">
                <template v-for="att in turnAttachments(turn)" :key="att.attachment_id">
                  <button v-if="att.kind === 'image'" class="chat-user-thumb" type="button"
                    :title="bi('点击查看大图：', 'Preview image: ') + att.filename" @click="openLightbox(att)">
                    <img :src="ragWorkspace.chatAttachmentContentUrl(att.attachment_id)" :alt="att.filename"
                      loading="lazy" />
                    <span class="chat-user-thumb-name">{{ att.filename }}</span>
                  </button>
                  <button v-else class="chat-user-file-chip" type="button"
                    :title="bi('下载附件：', 'Download attachment: ') + att.filename" @click="ragWorkspace.downloadChatAttachment(att)">
                    <IconFileText :size="15" aria-hidden="true" />
                    <span class="chat-user-file-name">{{ att.filename }}</span>
                    <span class="chat-user-file-size">{{ formatBytes(att.size_bytes) }}</span>
                    <IconDownload :size="14" aria-hidden="true" />
                  </button>
                </template>
              </div>
            </div>
            <div class="chat-agent">
              <span class="chat-speaker">{{ t("chat.speakerAgent") }}</span>
              <RecommendationReply v-if="turn.reply" :reply="turn.reply"
                :can-download-manuals="canDownloadManuals"
                :can-export-reports="canExportReports"
                @expired="emit('expired')" />
              <p v-else class="chat-unavailable muted">{{ t("chat.unavailableReply") }}</p>
            </div>
          </div>
        </div>
      </div>
      <form class="chat-composer" @submit.prevent="send">
        <div class="chat-composer-inner">
          <div ref="composerBox" class="chat-composer-box"
            :class="{ 'is-disabled': loadingThread || !!threadError, 'is-busy': busy, 'is-dragover': isDragOver }"
            @dragenter.prevent="onDragEnter" @dragover.prevent="onDragOver"
            @dragleave="onDragLeave" @drop.prevent="onDrop">
            <!-- 斜杠 Skill 快捷命令浮层 -->
            <div v-if="isSlashMenuOpen" class="chat-slash-popover" role="listbox" :aria-label="t('chat.slashMenuTitle')">
              <div class="chat-slash-popover-head">
                <span>{{ t("chat.slashMenuTitle") }}</span>
                <button class="icon-button" type="button" :aria-label="t('common.close')" @click="dismissSlashMenu">
                  <IconX :size="14" aria-hidden="true" />
                </button>
              </div>
              <div v-if="filteredSkills.length" class="chat-slash-popover-list">
                <button
                  v-for="(skill, idx) in filteredSkills"
                  :key="skill.skill_id"
                  type="button"
                  role="option"
                  :aria-selected="idx === activeSkillIndex"
                  class="chat-slash-option"
                  :class="{ 'is-active': idx === activeSkillIndex }"
                  @mousedown.prevent="chooseSkill(skill)"
                  @mouseenter="activeSkillIndex = idx"
                >
                  <div class="chat-slash-option-main">
                    <code class="chat-slash-cmd">{{ skill.command }}</code>
                    <strong>{{ locale === "en-US" ? skill.name_en : skill.name_zh }}</strong>
                    <span class="chat-slash-ver">v{{ skill.active_version }}</span>
                    <span v-if="skill.mcp_tool_count > 0" class="chat-slash-mcp">MCP</span>
                  </div>
                  <span class="chat-slash-option-desc">
                    {{ locale === "en-US" ? (skill.summary_en || skill.summary_zh) : (skill.summary_zh || skill.summary_en) }}
                  </span>
                </button>
              </div>
              <p v-else class="chat-slash-empty muted">{{ t("chat.slashMenuEmpty") }}</p>
            </div>

            <!-- 跨多知识库联合检索选择浮层 -->
            <div v-if="kbPickerOpen && selectableBases.length" class="chat-kb-popover" role="dialog"
              :aria-label="t('chat.kbPopoverTitle')">
              <div class="chat-kb-popover-head">
                <div>
                  <strong>{{ t("chat.kbPopoverTitle") }}</strong>
                  <p class="muted">{{ t("chat.kbPopoverHint") }}</p>
                </div>
                <div class="chat-kb-popover-actions">
                  <button class="text-button" type="button" @click="selectAllBases">{{ t("chat.kbSelectAll") }}</button>
                  <button class="text-button" type="button" @click="resetDefaultBase">{{ t("chat.kbResetDefault") }}</button>
                  <button class="icon-button" type="button" :aria-label="t('common.close')" @click="kbPickerOpen = false">
                    <IconX :size="14" aria-hidden="true" />
                  </button>
                </div>
              </div>
              <div class="chat-kb-popover-list">
                <label v-for="base in selectableBases" :key="base.knowledge_base_id" class="chat-kb-option"
                  :class="{ 'is-selected': selectedBaseIds.includes(base.knowledge_base_id) }">
                  <input
                    type="checkbox"
                    :checked="selectedBaseIds.includes(base.knowledge_base_id)"
                    :disabled="selectedBaseIds.includes(base.knowledge_base_id) && selectedBaseIds.length <= 1"
                    @change="toggleBaseSelection(base.knowledge_base_id)"
                  />
                  <span class="chat-kb-option-body">
                    <strong>{{ base.name }}</strong>
                    <small v-if="base.description" class="muted">{{ base.description }}</small>
                  </span>
                  <code class="chat-kb-option-id">{{ base.knowledge_base_id }}</code>
                </label>
              </div>
            </div>

            <!-- 已选定技能胶囊 -->
            <div v-if="selectedSkill" class="chat-selected-skill-bar">
              <span class="chat-selected-skill-pill">
                <IconBolt :size="14" aria-hidden="true" />
                <code>{{ selectedSkill.command }}</code>
                <span>{{ locale === "en-US" ? selectedSkill.name_en : selectedSkill.name_zh }}</span>
                <small>v{{ selectedSkill.active_version }}</small>
              </span>
              <button
                type="button"
                class="icon-button"
                :aria-label="t('chat.removeSkillAria')"
                :disabled="busy"
                @click="selectedSkill = null"
              >
                <IconX :size="14" aria-hidden="true" />
              </button>
            </div>

            <input ref="fileInput" class="visually-hidden" type="file" multiple
              accept="image/png,image/jpeg,image/webp,.pdf,.docx,.pptx,.xlsx,.xlsm,.xls,.csv,.tsv,.txt,.md,.markdown,.html,.htm,.json"
              @change="onFileInputChange" />
            <div v-if="draftAttachments.length" class="chat-attachment-strip" role="list" aria-label="待发送附件">
              <div v-for="item in draftAttachments" :key="item.localId" class="chat-attachment-chip"
                :class="`is-${item.status}`" role="listitem">
                <div class="chat-attachment-thumb">
                  <img v-if="item.kind === 'image' && item.previewUrl" :src="item.previewUrl" :alt="item.filename" />
                  <IconPhoto v-else-if="item.kind === 'image'" :size="18" aria-hidden="true" />
                  <IconFileText v-else :size="18" aria-hidden="true" />
                </div>
                <div class="chat-attachment-meta">
                  <span class="chat-attachment-name" :title="item.filename">{{ item.filename }}</span>
                  <span v-if="item.status === 'uploading'" class="chat-attachment-status">
                    <IconLoader2 :size="12" class="is-spinning" aria-hidden="true" /> 解析中…
                  </span>
                  <span v-else-if="item.status === 'ready'" class="chat-attachment-status is-ready">
                    已就绪 · {{ formatBytes(item.file.size) }}
                  </span>
                  <span v-else class="chat-attachment-status is-failed" :title="item.error">
                    <IconAlertCircle :size="12" aria-hidden="true" /> {{ item.error || "解析失败" }}
                  </span>
                </div>
                <button class="chat-attachment-remove" type="button" :disabled="busy"
                  :aria-label="`移除附件 ${item.filename}`" @click="removeDraftAttachment(item.localId)">
                  <IconX :size="14" aria-hidden="true" />
                </button>
              </div>
            </div>
            <label class="chat-input-field">
              <span class="visually-hidden">{{ bi("客户需求 / 技术问题", "Requirements / Technical Inquiry") }}</span>
              <textarea ref="input" v-model="draft" maxlength="4000" rows="2"
                :readonly="busy || loadingThread || !!threadError"
                :placeholder="t('chat.inputPlaceholder')"
                @input="syncInputHeight" @paste="handlePaste" @keydown="onTextareaKeydown"></textarea>
            </label>
            <p v-if="voiceNotice" class="chat-voice-notice" role="status">{{ voiceNotice }}</p>
            <div class="chat-composer-toolbar">
              <div class="chat-composer-tools">
                <button
                  class="chat-tool-btn chat-skill-trigger"
                  :class="{ 'is-active': slashPickerOpen }"
                  type="button"
                  :disabled="busy || loadingThread || !!threadError || !availableSkills.length"
                  :title="t('chat.skillBtnTitle')"
                  :aria-expanded="isSlashMenuOpen"
                  @click="toggleSlashPicker"
                >
                  <IconBolt :size="15" aria-hidden="true" />
                  <span>{{ t("chat.skillBtn") }}</span>
                </button>
                <button class="chat-tool-btn" type="button"
                  :disabled="busy || loadingThread || !!threadError || draftAttachments.length >= MAX_ATTACHMENTS_PER_TURN"
                  :title="bi('上传客户需求表、技术规格书或现场故障截图（支持 PNG/JPG/WEBP/PDF/DOCX/XLSX/PPTX/TXT）', 'Upload requirements, spec sheets, or screenshots (PNG/JPG/WEBP/PDF/DOCX/XLSX/PPTX/TXT)')"
                  @click="triggerFilePicker">
                  <IconPaperclip :size="15" aria-hidden="true" />
                  <span>{{ t("chat.attachmentBtn") }}</span>
                </button>
                <button class="chat-tool-btn chat-voice-btn"
                  :class="{ 'is-recording': voiceState === 'listening', 'is-transcribing': voiceState === 'transcribing' }"
                  type="button"
                  :disabled="busy || loadingThread || !!threadError || voiceState === 'transcribing'"
                  :aria-pressed="voiceState === 'listening'"
                  :title="voiceState === 'listening' ? bi('点击停止语音输入', 'Stop voice input') : bi('点击开始语音输入', 'Start voice input')"
                  @click="toggleVoice">
                  <IconPlayerStop v-if="voiceState === 'listening'" :size="15" aria-hidden="true" />
                  <IconLoader2 v-else-if="voiceState === 'transcribing'" :size="15" class="is-spinning" aria-hidden="true" />
                  <IconMicrophone v-else :size="15" aria-hidden="true" />
                  <span>{{ voiceState === "listening" ? t("chat.voiceStopBtn") : voiceState === "transcribing" ? t("chat.voiceTranscribingBtn") : t("chat.voiceBtn") }}</span>
                </button>
                <div v-if="bases.length || primaryBaseId !== 'default'" class="chat-kb-picker-wrap">
                  <button
                    class="chat-kb-trigger"
                    :class="{ 'is-open': kbPickerOpen, 'is-multi': validSelectedBases.length > 1, 'is-locked': !canChooseBase }"
                    type="button"
                    name="chat-knowledge-base"
                    :aria-label="t('chat.kbPrefix')"
                    :aria-expanded="kbPickerOpen"
                    :disabled="!canChooseBase"
                    @click="toggleKbPicker"
                  >
                    <IconDatabase :size="15" :stroke="1.8" class="chat-kb-icon" aria-hidden="true" />
                    <span class="chat-kb-prefix">{{ t("chat.kbPrefix") }}</span>
                    <span class="chat-kb-trigger-label">{{ selectedBaseLabel }}</span>
                    <span v-if="validSelectedBases.length > 1" class="chat-kb-count-badge">{{ validSelectedBases.length }}</span>
                    <IconChevronDown :size="14" aria-hidden="true" class="chat-kb-chevron" />
                  </button>
                </div>
                <span v-if="busy" class="chat-busy-status" role="status">{{ t("chat.busyStatus") }}</span>
              </div>
              <div class="chat-composer-submit">
                <span v-if="!busy && slashHintEnabled" class="chat-shortcut-hint">{{ t("chat.shortcutHint") }}</span>
                <button class="primary-button chat-send-btn" :class="{ 'is-busy': busy, 'is-ready': canSend }"
                  type="submit" :disabled="!canSend" :aria-busy="busy || undefined">
                  <IconLoader2 v-if="busy" :size="16" class="is-spinning" aria-hidden="true" />
                  <IconSend v-else :size="15" aria-hidden="true" />
                  <span>{{ busy ? t("chat.sendingBtn") : t("chat.sendBtn") }}</span>
                </button>
              </div>
            </div>
          </div>
          <p v-if="error" class="b1-error chat-composer-error" role="alert">{{ error }}</p>
        </div>
      </form>
      <dialog ref="lightboxDialog" class="chat-lightbox" aria-label="附件图片预览"
        @cancel.prevent="closeLightbox" @click="onLightboxBackdropClick">
        <div v-if="lightboxItem" class="chat-lightbox-card">
          <div class="chat-lightbox-head">
            <strong class="chat-lightbox-title">{{ lightboxItem.filename }}</strong>
            <div class="chat-lightbox-actions">
              <button class="text-button" type="button" @click="ragWorkspace.downloadChatAttachment(lightboxItem)">
                <IconDownload :size="15" aria-hidden="true" /> 下载原图
              </button>
              <button class="icon-button" type="button" aria-label="关闭大图预览" autofocus @click="closeLightbox">
                <IconX :size="16" aria-hidden="true" />
              </button>
            </div>
          </div>
          <img class="chat-lightbox-img" :src="ragWorkspace.chatAttachmentContentUrl(lightboxItem.attachment_id)"
            :alt="lightboxItem.filename" />
        </div>
      </dialog>
    </section>
  </div>
</template>
