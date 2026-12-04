<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { IconArrowLeft, IconArrowRight, IconBooks, IconPlus } from "@tabler/icons-vue";
import {
  ragWorkspace, workspaceError, type EmbeddingModelOption, type KnowledgeBase, type SelectableModelConfig,
} from "../api/ragWorkspace";
import DocumentLibrary from "./DocumentLibrary.vue";

const props = defineProps<{ canManage: boolean; baseId: string | null; accountScope?: string }>();
const emit = defineEmits<{ expired: [] }>();
const bases = ref<KnowledgeBase[]>([]);
const legacy = ref(false);
const loading = ref(true);
const error = ref("");
const search = ref("");
const dialog = ref<HTMLDialogElement | null>(null);
const name = ref("");
const description = ref("");
const modelId = ref("");
const textModelConfigId = ref("");
const visionModelConfigId = ref("");
const models = ref<EmbeddingModelOption[]>([]);
const textModels = ref<SelectableModelConfig[]>([]);
const visionModels = ref<SelectableModelConfig[]>([]);
const selectableModels = computed(() => models.value.filter(model => model.selectable));
const loadingModels = ref(false);
const creating = ref(false);
const formError = ref("");
const renameDialog = ref<HTMLDialogElement | null>(null);
const renameTarget = ref<KnowledgeBase | null>(null);
const renameName = ref("");
const renameDescription = ref("");
const renameTextModelConfigId = ref("");
const renameVisionModelConfigId = ref("");
const renaming = ref(false);
const renameError = ref("");
const selected = computed(() => bases.value.find(base => base.knowledge_base_id === props.baseId));
const filtered = computed(() => {
  const term = search.value.trim().toLocaleLowerCase();
  return bases.value.filter(base => base.name.toLocaleLowerCase().includes(term));
});

function href(id: string) {
  return "#library/" + encodeURIComponent(id);
}

function modelLabel(id: string) {
  return models.value.find(model => model.model_id === id)?.name
    ?? (id === "workspace-default" ? "工作区默认配置" : id);
}

function formatModelOption(model: SelectableModelConfig) {
  return `${model.name} · ${model.model_id}${model.active ? "（当前启用）" : ""}`;
}

function goModelConfig() {
  dialog.value?.close();
  renameDialog.value?.close();
  window.location.hash = "#models";
}

async function loadCatalog() {
  loadingModels.value = true;
  try {
    const catalog = await ragWorkspace.knowledgeBaseModels();
    models.value = catalog.embedding_models;
    textModels.value = catalog.text_models;
    visionModels.value = catalog.vision_models;
  } finally {
    loadingModels.value = false;
  }
}

async function load() {
  error.value = "";
  loading.value = true;
  try {
    const result = await ragWorkspace.knowledgeBases();
    bases.value = result ?? [];
    legacy.value = result === null;
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    loading.value = false;
  }
}

async function open() {
  name.value = "";
  description.value = "";
  modelId.value = "";
  textModelConfigId.value = "";
  visionModelConfigId.value = "";
  formError.value = "";
  dialog.value?.showModal();
  try {
    await loadCatalog();
    modelId.value = selectableModels.value[0]?.model_id ?? "";
    const defaultText = textModels.value.find(item => item.active) ?? textModels.value[0];
    textModelConfigId.value = defaultText?.config_id ?? "";
  } catch (failure) {
    formError.value = workspaceError(failure, () => emit("expired"));
  }
}

async function create() {
  if (!name.value.trim() || !modelId.value || creating.value || loadingModels.value) return;
  creating.value = true;
  formError.value = "";
  try {
    const base = await ragWorkspace.createKnowledgeBase({
      name: name.value.trim(),
      description: description.value.trim(),
      embedding_model_id: modelId.value,
      text_model_config_id: textModelConfigId.value || null,
      vision_model_config_id: visionModelConfigId.value || null,
    });
    bases.value = [bases.value[0], base, ...bases.value.slice(1)];
    dialog.value?.close();
    window.location.hash = href(base.knowledge_base_id);
  } catch (failure) {
    formError.value = workspaceError(failure, () => emit("expired"));
  } finally {
    creating.value = false;
  }
}

async function openRename(base: KnowledgeBase) {
  renameTarget.value = base;
  renameName.value = base.name;
  renameDescription.value = base.description ?? "";
  renameTextModelConfigId.value = base.text_model_config_id ?? "";
  renameVisionModelConfigId.value = base.vision_model_config_id ?? "";
  renameError.value = "";
  renameDialog.value?.showModal();
  try {
    await loadCatalog();
  } catch (failure) {
    renameError.value = workspaceError(failure, () => emit("expired"));
  }
}

async function saveRename() {
  if (!renameTarget.value || !renameName.value.trim() || renaming.value) return;
  renaming.value = true;
  renameError.value = "";
  try {
    const updated = await ragWorkspace.updateKnowledgeBase(renameTarget.value.knowledge_base_id, {
      name: renameName.value.trim(),
      description: renameDescription.value.trim(),
      text_model_config_id: renameTextModelConfigId.value || null,
      vision_model_config_id: renameVisionModelConfigId.value || null,
    });
    bases.value = bases.value.map(item =>
      item.knowledge_base_id === updated.knowledge_base_id ? updated : item
    );
    renameDialog.value?.close();
  } catch (failure) {
    renameError.value = workspaceError(failure, () => emit("expired"));
  } finally {
    renaming.value = false;
  }
}

onMounted(load);
watch(() => props.baseId, id => { if (id === null) void load(); });
</script>

<template>
  <p v-if="loading" class="intro" role="status">正在读取知识库…</p>
  <div v-else-if="error" class="b2-panel">
    <p class="b1-error" role="alert">{{ error }}</p>
    <button class="text-button" type="button" @click="load">重试</button>
  </div>
  <DocumentLibrary v-else-if="legacy" :can-manage="canManage" @expired="emit('expired')" />
  <template v-else-if="selected">
    <div class="knowledge-base-header">
      <a class="text-button" href="#library"><IconArrowLeft :size="16" aria-hidden="true" /> 全部知识库</a>
      <div>
        <h2>{{ selected.name }}</h2>
        <p v-if="selected.description" class="muted">{{ selected.description }}</p>
      </div>
      <button v-if="canManage" class="text-button" type="button" @click="openRename(selected)">编辑设置</button>
    </div>
    <DocumentLibrary :key="selected.knowledge_base_id" :knowledge-base="selected"
      :can-manage="canManage" :account-scope="accountScope" @expired="emit('expired')" />
  </template>
  <div v-else-if="baseId" class="b2-panel">
    <p class="b1-error" role="alert">找不到可访问的知识库。</p>
    <a class="text-button knowledge-base-return" href="#library">返回全部知识库</a>
  </div>
  <section v-else aria-label="全部知识库">
    <div class="knowledge-base-toolbar">
      <label class="form-field">
        <span>知识库名称</span>
        <input v-model="search" type="search" placeholder="搜索知识库" />
      </label>
      <button v-if="canManage" class="primary-button" type="button" @click="open">
        <IconPlus :size="18" aria-hidden="true" /> 新建知识库
      </button>
    </div>
    <p v-if="!filtered.length" class="intro">没有符合搜索条件的知识库。</p>
    <ul v-else class="workspace-list knowledge-base-list">
      <li v-for="base in filtered" :key="base.knowledge_base_id">
        <a class="knowledge-base-card workspace-row" :href="href(base.knowledge_base_id)">
          <span class="knowledge-base-card-title">
            <IconBooks :size="23" :stroke="1.5" aria-hidden="true" />
            <strong>{{ base.name }}</strong>
            <IconArrowRight class="knowledge-base-arrow" :size="17" aria-hidden="true" />
          </span>
          <span v-if="base.description" class="knowledge-base-description">{{ base.description }}</span>
          <span class="knowledge-base-card-meta">
            <span class="muted">{{ modelLabel(base.embedding_model_id) }}</span>
            <span v-if="base.text_model_name" class="outcome unknown">文本理解：{{ base.text_model_name }}</span>
            <span v-if="base.vision_model_name" class="outcome unknown">图片理解：{{ base.vision_model_name }}</span>
            <span v-if="base.index_state === 'awaiting_adapter'" class="outcome unknown">索引待接入</span>
          </span>
        </a>
      </li>
    </ul>
  </section>
  <dialog v-if="canManage" ref="dialog" class="knowledge-base-dialog" aria-labelledby="knowledge-create-title"
    @cancel="creating && $event.preventDefault()">
    <h2 id="knowledge-create-title">新建通用知识库</h2>
    <form class="knowledge-base-form" @submit.prevent="create">
      <label class="form-field">
        <span><span class="required-mark" aria-hidden="true">*</span>名称</span>
        <input v-model="name" name="knowledge-base-name" placeholder="给知识库取一个名字" maxlength="100" required
          autofocus :disabled="creating" />
      </label>
      <label class="form-field">
        <span>说明（选填）</span>
        <textarea v-model="description" name="knowledge-base-description" rows="2" maxlength="500"
          placeholder="描述适用行业或资料范围" :disabled="creating" />
      </label>
      <label class="form-field">
        <span class="field-label-row">
          <span><span class="required-mark" aria-hidden="true">*</span>索引模型（vectorModel）</span>
          <span class="field-help-tip" tabindex="0"
            title="用于将文档片段向量化并执行语义检索，对应「模型 API 配置 → 索引模型（vectorModel）」与本地离线模型。"
            aria-label="索引模型说明">?</span>
        </span>
        <select v-model="modelId" name="knowledge-base-model" required :disabled="loadingModels || creating">
          <option value="" disabled>{{ loadingModels ? "正在读取模型…" : "选择索引模型" }}</option>
          <option v-for="model in selectableModels" :key="model.model_id" :value="model.model_id">
            {{ model.name }}
          </option>
        </select>
      </label>
      <p v-if="!loadingModels && !formError && selectableModels.length < models.length" class="muted field-note">
        本地索引模型通过可用性检查后会出现在此处，也可在「模型 API 配置 → 索引模型（vectorModel）」添加远程向量模型。
      </p>
      <label class="form-field">
        <span class="field-label-row">
          <span><span class="required-mark" aria-hidden="true">*</span>文本理解模型（agentModel）</span>
          <span class="field-help-tip" tabindex="0"
            title="用于该知识库的文档理解与选型推理，对应「模型 API 配置 → 文本理解模型（agentModel）」。未指定时跟随工作区当前启用模型。"
            aria-label="文本理解模型说明">?</span>
        </span>
        <select v-model="textModelConfigId" name="knowledge-base-text-model" :disabled="loadingModels || creating">
          <option value="">跟随工作区当前启用模型</option>
          <option v-for="model in textModels" :key="model.config_id" :value="model.config_id">
            {{ formatModelOption(model) }}
          </option>
        </select>
      </label>
      <p v-if="!loadingModels && !textModels.length" class="muted field-note">
        暂无已测试的文本理解模型，
        <button class="field-hint-link" type="button" @click="goModelConfig">前往模型 API 配置添加</button>
      </p>
      <label class="form-field">
        <span class="field-label-row">
          <span>图片理解模型（vlmModel）</span>
          <span class="field-help-tip" tabindex="0"
            title="用于识别产品图片手册及扫描图文资料，对应「模型 API 配置 → 图片理解模型（vlmModel）」。留空则跟随工作区启用配置。"
            aria-label="图片理解模型说明">?</span>
        </span>
        <select v-model="visionModelConfigId" name="knowledge-base-vision-model" :disabled="loadingModels || creating">
          <option value="">跟随工作区配置（暂不单独指定）</option>
          <option v-for="model in visionModels" :key="model.config_id" :value="model.config_id">
            {{ formatModelOption(model) }}
          </option>
        </select>
      </label>
      <p v-if="!loadingModels && !visionModels.length" class="muted field-note">
        未配置图片理解模型？
        <button class="field-hint-link" type="button" @click="goModelConfig">前往模型 API 配置添加</button>
      </p>
      <p v-if="formError" class="b1-error" role="alert">{{ formError }}</p>
      <div class="b2-actions">
        <button class="text-button" type="button" :disabled="creating" @click="dialog?.close()">取消</button>
        <button class="primary-button" type="submit"
          :disabled="creating || loadingModels || !name.trim() || !modelId">{{ creating ? "正在创建…" : "创建" }}</button>
      </div>
    </form>
  </dialog>
  <dialog v-if="canManage" ref="renameDialog" class="knowledge-base-dialog" aria-labelledby="knowledge-rename-title"
    @cancel="renaming && $event.preventDefault()">
    <h2 id="knowledge-rename-title">编辑知识库设置</h2>
    <form class="knowledge-base-form" @submit.prevent="saveRename">
      <label class="form-field">
        <span><span class="required-mark" aria-hidden="true">*</span>名称</span>
        <input v-model="renameName" name="knowledge-base-rename-name" maxlength="100" required autofocus :disabled="renaming" />
      </label>
      <label class="form-field">
        <span>说明（选填）</span>
        <textarea v-model="renameDescription" name="knowledge-base-rename-description" rows="2" maxlength="500" :disabled="renaming" />
      </label>
      <p v-if="renameTarget" class="muted field-note">
        索引模型（vectorModel）：{{ modelLabel(renameTarget.embedding_model_id) }}（如需变更请前往下方「索引管理」重建索引）
      </p>
      <label class="form-field">
        <span class="field-label-row">
          <span><span class="required-mark" aria-hidden="true">*</span>文本理解模型（agentModel）</span>
          <span class="field-help-tip" tabindex="0"
            title="用于该知识库的文档理解与选型推理，对应「模型 API 配置 → 文本理解模型（agentModel）」。未指定时跟随工作区当前启用模型。"
            aria-label="文本理解模型说明">?</span>
        </span>
        <select v-model="renameTextModelConfigId" name="knowledge-base-rename-text-model" :disabled="loadingModels || renaming">
          <option value="">跟随工作区当前启用模型</option>
          <option v-for="model in textModels" :key="model.config_id" :value="model.config_id">
            {{ formatModelOption(model) }}
          </option>
        </select>
      </label>
      <label class="form-field">
        <span class="field-label-row">
          <span>图片理解模型（vlmModel）</span>
          <span class="field-help-tip" tabindex="0"
            title="用于识别产品图片手册及扫描图文资料，对应「模型 API 配置 → 图片理解模型（vlmModel）」。留空则跟随工作区启用配置。"
            aria-label="图片理解模型说明">?</span>
        </span>
        <select v-model="renameVisionModelConfigId" name="knowledge-base-rename-vision-model" :disabled="loadingModels || renaming">
          <option value="">跟随工作区配置（暂不单独指定）</option>
          <option v-for="model in visionModels" :key="model.config_id" :value="model.config_id">
            {{ formatModelOption(model) }}
          </option>
        </select>
      </label>
      <p v-if="renameError" class="b1-error" role="alert">{{ renameError }}</p>
      <div class="b2-actions">
        <button class="text-button" type="button" :disabled="renaming" @click="renameDialog?.close()">取消</button>
        <button class="primary-button" type="submit"
          :disabled="renaming || !renameName.trim()">{{ renaming ? "正在保存…" : "保存" }}</button>
      </div>
    </form>
  </dialog>
</template>
