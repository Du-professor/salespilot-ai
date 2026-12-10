<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { IconActivityHeartbeat, IconPlus, IconSettings } from "@tabler/icons-vue";
import {
  modelConfigs, type ModelCapability, type ModelConfig, type ModelConfigInput, type ModelProvider, type ModelProviderId,
} from "../api/modelConfigs";
import { workspaceError } from "../api/ragWorkspace";
import { bi, formatDateTime } from "../i18n";

const emit = defineEmits<{ expired: [] }>();
const capabilityTabs = computed<Array<{
  id: ModelCapability; label: string; note: string; intro: string; fallback: string; modelPlaceholder: string;
}>>(() => [
  {
    id: "embedding",
    label: bi("索引模型（vectorModel）", "Embedding Model (vectorModel)"),
    note: bi("向量模型（Embedding）", "Vector Embedding"),
    intro: bi(
      "用于知识库文档切块向量化与语义检索（对应建库弹窗「索引模型」）。测试通过并探测维度后，可在新建或重建知识库时直接选用。",
      "Vectorizes document chunks for semantic search. Tested models appear in knowledge base creation and index rebuild options.",
    ),
    fallback: bi("本地轻量模型（bge-small-zh-v1.5）", "Local lightweight model (bge-small-zh-v1.5)"),
    modelPlaceholder: bi("例如 text-embedding-3-small / bge-m3", "e.g. text-embedding-3-small / bge-m3"),
  },
  {
    id: "chat",
    label: bi("文本理解模型（agentModel）", "Chat / Reasoning Model (agentModel)"),
    note: bi("对话模型", "Chat LLM"),
    intro: bi(
      "用于知识库文档理解、需求追问与产品选型推理（对应建库弹窗「文本理解模型」）。测试通过后可启用为全局默认或按知识库单独绑定。",
      "Powers document comprehension, clarification, and product selection reasoning. Set globally or bind per knowledge base after passing test.",
    ),
    fallback: bi("本地演示", "Local Demo"),
    modelPlaceholder: bi("例如 deepseek-flash / deepseek-chat / gpt-4o-mini", "e.g. deepseek-flash / deepseek-chat / gpt-4o-mini"),
  },
  {
    id: "rerank",
    label: bi("重排模型（Rerank Model）", "Rerank Model"),
    note: bi("跨库精排 / 相关性重排", "Cross-KB Reranking"),
    intro: bi(
      "用于多知识库混合召回后的二次语义精排（Rerank），进一步提升首条规格书与参数匹配准确度。",
      "Re-scores candidate chunks across multiple knowledge bases to improve top-k product and spec relevance.",
    ),
    fallback: bi("未配置（使用内置 RRF 融合排序）", "Not configured (using built-in RRF fusion)"),
    modelPlaceholder: bi("例如 bge-reranker-v2-m3 / rerank-v3.5", "e.g. bge-reranker-v2-m3 / rerank-v3.5"),
  },
  {
    id: "parser",
    label: bi("图片理解模型（vlmModel）", "Vision / Parser Model (vlmModel)"),
    note: bi("文档解析 / 图片理解", "Document & Vision Parsing"),
    intro: bi(
      "用于产品图片手册（PNG/JPG/WEBP）及扫描图文资料识别解析（对应建库弹窗「图片理解模型」）。支持直接接入 DeepSeek、OpenAI、智谱 GLM 等多模态对话 API，或自定义 OCR 解析网关。",
      "Parses product spec images (PNG/JPG/WEBP) and scanned manuals via multimodal chat APIs or custom OCR gateways.",
    ),
    fallback: bi("未配置（仅解析纯文本与常规文档）", "Not configured (text & standard files only)"),
    modelPlaceholder: bi("例如 deepseek-flash / gpt-4o / glm-4v-flash", "e.g. deepseek-flash / gpt-4o / glm-4v-flash"),
  },
]);

const activeTab = ref<ModelCapability>("chat");
const currentMeta = computed(() => capabilityTabs.value.find(tab => tab.id === activeTab.value) ?? capabilityTabs.value[0]);
const providers = ref<ModelProvider[]>([]);
const configs = ref<ModelConfig[]>([]);
const keyStorageReady = ref(false);
const scopedConfigs = computed(() => configs.value.filter(item => (item.capability ?? "chat") === activeTab.value));
const active = computed(() => scopedConfigs.value.find(item => item.active));
const loading = ref(true);
const busy = ref("");
const feedback = ref("");
const error = ref("");
const editing = ref<ModelConfig | null>(null);
const formOpen = ref(false);
const form = ref({
  name: "", capability: "chat" as ModelCapability, provider: "deepseek" as ModelProviderId,
  modelId: "", baseUrl: "", apiKey: "", clearKey: false,
});
const provider = computed(() => providers.value.find(item => item.provider === form.value.provider));
const canRetainKey = computed(() => editing.value?.has_key && editing.value.provider === form.value.provider
  && editing.value.base_url === form.value.baseUrl.trim().replace(/\/+$/, "") && !form.value.clearKey);
const statusLabels = computed(() => ({
  untested: bi("待测试", "Untested"),
  passed: bi("测试通过", "Passed"),
  failed: bi("测试失败", "Failed"),
}));

async function reload() {
  const result = await modelConfigs.list();
  providers.value = result.providers;
  configs.value = result.configs;
  keyStorageReady.value = result.key_storage_ready;
}

async function run(label: string, operation: () => Promise<void>) {
  busy.value = label;
  feedback.value = "";
  error.value = "";
  try {
    await operation();
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    busy.value = "";
  }
}

function switchTab(next: ModelCapability) {
  if (busy.value) return;
  activeTab.value = next;
  cancel();
  feedback.value = "";
  error.value = "";
}

function begin(item?: ModelConfig) {
  error.value = "";
  feedback.value = "";
  editing.value = item ?? null;
  const preferred = activeTab.value === "embedding" || activeTab.value === "rerank" ? "custom" : "deepseek";
  const firstProvider = providers.value.find(entry => entry.provider === preferred)
    ?? providers.value.find(entry => entry.provider === "openai")
    ?? providers.value[0];
  form.value = {
    name: item?.name ?? "",
    capability: item?.capability ?? activeTab.value,
    provider: item?.provider ?? firstProvider?.provider ?? "custom",
    modelId: item?.model_id ?? "",
    baseUrl: item?.base_url ?? firstProvider?.base_urls[0] ?? "",
    apiKey: "",
    clearKey: false,
  };
  formOpen.value = true;
}

function cancel() {
  error.value = "";
  feedback.value = "";
  form.value.apiKey = "";
  editing.value = null;
  formOpen.value = false;
}

function selectProvider() {
  form.value.baseUrl = provider.value?.base_urls[0] ?? "";
  form.value.apiKey = "";
  form.value.clearKey = false;
}

function save() {
  const values = form.value;
  const input: ModelConfigInput = {
    name: values.name.trim(),
    capability: values.capability,
    provider: values.provider,
    model_id: values.modelId.trim(),
    base_url: values.baseUrl.trim() || null,
  };
  if (values.apiKey.trim()) input.api_key = values.apiKey.trim();
  if (values.clearKey) input.clear_key = true;
  void run("正在保存配置…", async () => {
    await modelConfigs.save(input, editing.value);
    cancel();
    await reload();
    feedback.value = "配置已保存。请点击「测试连接」完成探针验证。";
  });
}

function applyAction(item: ModelConfig, action: "test" | "activate" | "deactivate") {
  const labels = { test: "正在执行连通性与能力探针测试…", activate: "正在启用配置…", deactivate: "正在停用配置…" };
  void run(labels[action], async () => {
    const result = await modelConfigs.action(item, action);
    await reload();
    if (action === "test" && result.test_status === "failed") error.value = result.test_message ?? "测试失败。";
    else feedback.value = action === "test" ? (result.test_message ?? "测试通过。")
      : action === "activate" ? "配置已启用并立即生效。" : "配置已停用。";
  });
}

function remove(item: ModelConfig) {
  if (!window.confirm(`删除「${item.name}」及其已保存的密钥？`)) return;
  void run("正在删除配置…", async () => {
    await modelConfigs.remove(item);
    if (editing.value?.config_id === item.config_id) cancel();
    await reload();
    feedback.value = "配置已删除。";
  });
}

onMounted(async () => {
  await run("正在读取模型配置…", reload);
  loading.value = false;
});
</script>

<template>
  <nav class="library-view-nav" :aria-label="bi('模型能力分类', 'Model Capabilities')">
    <button v-for="tab in capabilityTabs" :key="tab.id" class="text-button model-capability-tab" type="button" :disabled="!!busy"
      :aria-current="activeTab === tab.id ? 'page' : undefined" @click="switchTab(tab.id)">
      <span class="model-tab-title">{{ tab.label }}</span>
      <span class="model-tab-note">{{ tab.note }}</span>
    </button>
  </nav>
  <p class="intro">{{ currentMeta.intro }}</p>
  <div class="b2-panel model-current">
    <div>
      <span class="muted">{{ bi("当前启用", "Active") }}（{{ currentMeta.label }} · {{ currentMeta.note }}）</span>
      <h2>{{ active?.name ?? currentMeta.fallback }}</h2>
      <p v-if="active" class="intro">{{ active.model_id }}<template v-if="active.dimensions"> · {{ active.dimensions }} {{ bi("维", "dim") }}</template></p>
    </div>
    <button class="primary-button" type="button" :disabled="!!busy || !providers.length" @click="begin()">
      <IconPlus :size="16" /> {{ bi("新增配置", "New Config") }}
    </button>
  </div>

  <p v-if="busy" class="intro model-feedback" role="status">{{ busy }}</p>
  <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
  <p v-if="feedback" class="feedback" role="status">{{ feedback }}</p>

  <form v-if="formOpen" class="b2-panel model-editor" :aria-label="bi('模型配置表单', 'Model Config Form')" @submit.prevent="save">
    <h2>{{ editing ? bi("编辑", "Edit") : bi("新增", "Create") }} · {{ currentMeta.label }}</h2>
    <div class="model-fields">
      <label class="form-field">
        <span>{{ bi("配置名称", "Config Name") }}</span>
        <input v-model="form.name" maxlength="80" required :placeholder="bi('例如 云端 BGE-M3 / MinerU 解析网关', 'e.g. Cloud BGE-M3 / MinerU Parser')" :disabled="!!busy" />
      </label>
      <label class="form-field">
        <span>{{ bi("供应商", "Provider") }}</span>
        <select v-model="form.provider" :disabled="!!busy" @change="selectProvider">
          <option v-for="item in providers" :key="item.provider" :value="item.provider">{{ item.label }}</option>
        </select>
      </label>
      <label class="form-field">
        <span>{{ bi("模型 / 服务标识", "Model / Service ID") }}</span>
        <input v-model="form.modelId" maxlength="200" required :placeholder="currentMeta.modelPlaceholder" :disabled="!!busy" />
      </label>
      <label class="form-field">
        <span>{{ bi("API 基础地址", "API Base URL") }}</span>
        <input v-model="form.baseUrl" maxlength="300" list="model-base-urls" type="url"
          :placeholder="bi('例如 http://127.0.0.1:8000/v1', 'e.g. http://127.0.0.1:8000/v1')" :disabled="!!busy" />
        <datalist id="model-base-urls">
          <option v-for="url in provider?.base_urls" :key="url" :value="url" />
        </datalist>
        <small v-if="form.provider === 'custom'" class="muted">{{ bi("填写部署环境允许的兼容接口地址（由 SALESPILOT_MODEL_ALLOWED_BASE_URLS 控制白名单）。", "Enter a compatible endpoint allowed by SALESPILOT_MODEL_ALLOWED_BASE_URLS.") }}</small>
      </label>
      <label class="form-field">
        <span>{{ bi("API 密钥", "API Key") }} <span v-if="canRetainKey" class="field-unit">{{ bi("已配置", "Configured") }}</span></span>
        <input v-model="form.apiKey" type="password" autocomplete="new-password" maxlength="4000"
          :required="provider?.requires_key && !canRetainKey" :disabled="!!busy || !keyStorageReady || form.clearKey"
          :placeholder="canRetainKey ? bi('留空保留原密钥', 'Leave blank to keep existing key') : provider?.requires_key ? bi('填写供应商 API 密钥', 'Enter provider API key') : bi('按服务认证要求选填', 'Optional if endpoint requires auth')" />
        <small v-if="!keyStorageReady" class="muted">{{ bi("服务器需配置模型密钥加密主密钥后才能保存 API 密钥。", "Server encryption master key must be configured before saving API keys.") }}</small>
      </label>
      <label v-if="canRetainKey && !provider?.requires_key || form.clearKey" class="b2-checkbox">
        <input v-model="form.clearKey" type="checkbox" :disabled="!!busy || !!form.apiKey" />{{ bi("清除保存的密钥", "Clear saved key") }}
      </label>
    </div>
    <p v-if="provider?.requires_key" class="intro">{{ bi("启用云端服务后，对应阶段的文本或文档内容会发送至该受信任端点。", "When enabled, stage text or documents will be sent to this trusted endpoint.") }}</p>
    <div class="b2-actions">
      <button class="primary-button" type="submit" :disabled="!!busy || (provider?.requires_key && !keyStorageReady && !canRetainKey)">{{ bi("保存配置", "Save Config") }}</button>
      <button class="text-button" type="button" :disabled="!!busy" @click="cancel">{{ bi("取消", "Cancel") }}</button>
    </div>
  </form>

  <section class="b2-panel" :aria-label="bi('已保存模型', 'Saved Models')">
    <div class="section-heading">
      <h2>{{ bi("已保存配置", "Saved Configs") }}（{{ currentMeta.label }}）</h2>
      <button v-if="!loading" type="button" class="text-button" :disabled="!!busy" @click="run(bi('正在刷新配置…', 'Refreshing configs…'), reload)">{{ bi("刷新列表", "Refresh") }}</button>
    </div>
    <p v-if="!loading && !scopedConfigs.length" class="intro">{{ bi("当前分类还没有保存配置。", "No configs saved in this category yet.") }}</p>
    <ul v-if="scopedConfigs.length" class="workspace-list">
      <li v-for="item in scopedConfigs" :key="item.config_id" class="workspace-row model-row">
        <div class="workspace-row-title">
          <IconSettings :size="17" :stroke="1.7" />
          <strong>{{ item.name }}</strong>
          <span v-if="item.active" class="outcome pass">{{ bi("使用中", "Active") }}</span>
          <span class="outcome" :class="{ pass: item.test_status === 'passed', fail: item.test_status === 'failed', unknown: item.test_status === 'untested' }">
            {{ statusLabels[item.test_status] }}
          </span>
        </div>
        <p class="muted">
          {{ providers.find(p => p.provider === item.provider)?.label }} · {{ item.model_id }}
          <template v-if="item.dimensions"> · {{ item.dimensions }} {{ bi("维", "dim") }}</template>
          · {{ item.has_key ? bi("密钥已配置", "Key Configured") : bi("无密钥", "No Key") }}
        </p>
        <p class="muted model-url">{{ item.base_url }}</p>
        <p v-if="item.test_message" class="intro">{{ item.test_message }}<template v-if="item.test_at"> · {{ formatDateTime(item.test_at * 1000) }}</template></p>
        <div class="b2-actions">
          <button class="text-button" type="button" :disabled="!!busy" @click="applyAction(item, 'test')">
            <IconActivityHeartbeat :size="15" /> {{ bi("测试连接", "Test") }}
          </button>
          <button v-if="item.active" class="text-button" type="button" :disabled="!!busy" @click="applyAction(item, 'deactivate')">{{ bi("停用", "Deactivate") }}</button>
          <template v-else>
            <button class="primary-button" type="button" :disabled="!!busy || item.test_status !== 'passed'" @click="applyAction(item, 'activate')">{{ bi("启用", "Activate") }}</button>
            <button class="text-button" type="button" :disabled="!!busy" @click="begin(item)">{{ bi("编辑", "Edit") }}</button>
            <button class="text-button" type="button" :disabled="!!busy" @click="remove(item)">{{ bi("删除", "Delete") }}</button>
          </template>
        </div>
      </li>
    </ul>
  </section>
</template>
