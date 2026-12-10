<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  IconArrowBackUp, IconBolt, IconCheck, IconEdit, IconHistory, IconKey,
  IconPlugConnected, IconPlus, IconRefresh, IconShieldLock, IconSparkles, IconTrash, IconUpload,
} from "@tabler/icons-vue";
import {
  skillsApi, type GatewayStatusView, type McpAuthType, type McpServerPayload, type McpServerView,
  type McpTransport, type SkillAdminView, type SkillMcpToolBinding, type SkillOutputFormat,
  type SkillStatus, type SkillVersionSpecInput, type SkillVersionView,
} from "../api/skills";
import type { SalesRoleView } from "../api/salesRoles";
import { workspaceError } from "../api/ragWorkspace";
import { bi, formatDateTime, locale, t } from "../i18n";

const emit = defineEmits<{ expired: [] }>();

type SubTab = "catalog" | "mcp";
const activeTab = ref<SubTab>("catalog");

const gateway = ref<GatewayStatusView | null>(null);
const skills = ref<SkillAdminView[]>([]);
const roles = ref<SalesRoleView[]>([]);
const servers = ref<McpServerView[]>([]);

const loading = ref(true);
const busy = ref("");
const error = ref("");
const feedback = ref("");

const statusFilter = ref<"all" | SkillStatus>("all");
const searchText = ref("");

// 新建技能表单
const createSkillOpen = ref(false);
const createSkillForm = ref<{
  slug: string;
  status: SkillStatus;
  allowed_roles: string[];
  spec: SkillVersionSpecInput;
}>({
  slug: "",
  status: "published",
  allowed_roles: [],
  spec: emptyVersionSpec(),
});

// 导入 SKILL.md 表单
const importOpen = ref(false);
const importForm = ref<{
  raw_skill_md: string;
  status: SkillStatus;
  allowed_roles: string[];
}>({
  raw_skill_md: sampleSkillMarkdown(),
  status: "published",
  allowed_roles: [],
});

// 选中的技能详情与版本回滚面板
const activeSkillId = ref<string | null>(null);
const detailLoading = ref(false);
const detailSkill = ref<SkillAdminView | null>(null);
const detailVersions = ref<SkillVersionView[]>([]);
const govStatus = ref<SkillStatus>("published");
const govAllowedRoles = ref<string[]>([]);
const newVersionOpen = ref(false);
const newVersionActivate = ref(true);
const newVersionSpec = ref<SkillVersionSpecInput>(emptyVersionSpec());
const expandedMdVersion = ref<number | null>(null);

// MCP 服务接入与编辑表单
const serverFormOpen = ref(false);
const editingServerId = ref<string | null>(null);
const serverForm = ref<{
  name: string;
  transport: McpTransport;
  endpoint_url: string;
  auth_type: McpAuthType;
  auth_header_name: string;
  secret: string;
  clear_secret: boolean;
  has_existing_secret: boolean;
  enabled: boolean;
}>({
  name: "",
  transport: "streamable_http",
  endpoint_url: "",
  auth_type: "none",
  auth_header_name: "Authorization",
  secret: "",
  clear_secret: false,
  has_existing_secret: false,
  enabled: true,
});

function emptyVersionSpec(): SkillVersionSpecInput {
  return {
    name_zh: "",
    name_en: "",
    summary_zh: "",
    summary_en: "",
    prompt_template_zh: "",
    prompt_template_en: "",
    output_format: "markdown",
    bound_mcp_tools: [],
    changelog: "",
  };
}

function sampleSkillMarkdown(): string {
  return [
    "---",
    "slug: lead-time",
    "name_zh: 交付周期与备货建议",
    "name_en: Lead Time & Stock Advisory",
    "summary_zh: 根据客户采购批量和交期诉求，梳理标准品与定制件供货建议。",
    "summary_en: Assess lead-time expectations and stocking plans against published product specs.",
    "output_format: checklist",
    "---",
    "",
    "## Prompt (zh-CN)",
    "请结合已发布的产品资料与可用工具数据，评估客户要求的交付数量、定制接口与目标交期，输出可行型号清单与交付前置确认项。",
    "",
    "## Prompt (en-US)",
    "Evaluate requested order quantity, custom I/O requirements, and target delivery window against published specs and available tools.",
  ].join("\n");
}

const roleNameMap = computed(() => {
  const map = new Map<string, string>();
  for (const r of roles.value) {
    map.set(r.role_key, locale.value === "en-US" ? r.name_en : r.name_zh);
  }
  return map;
});

const allDiscoveredTools = computed<SkillMcpToolBinding[]>(() => {
  const list: SkillMcpToolBinding[] = [];
  for (const s of servers.value) {
    for (const tool of s.tools) {
      list.push({ server_id: s.server_id, server_name: s.name, tool_name: tool.name });
    }
  }
  return list;
});

const filteredSkills = computed(() => {
  const q = searchText.value.trim().toLowerCase();
  return skills.value.filter(item => {
    if (statusFilter.value !== "all" && item.status !== statusFilter.value) return false;
    if (!q) return true;
    const v = item.current_version;
    return [item.slug, item.command, v.name_zh, v.name_en, v.summary_zh, v.summary_en]
      .some(text => text.toLowerCase().includes(q));
  });
});

function skillTitle(skill: SkillAdminView): string {
  const v = skill.current_version;
  return locale.value === "en-US" ? v.name_en : v.name_zh;
}

function skillSummary(skill: SkillAdminView): string {
  const v = skill.current_version;
  return locale.value === "en-US" ? (v.summary_en || v.summary_zh) : (v.summary_zh || v.summary_en);
}

function statusLabel(status: SkillStatus): string {
  if (status === "published") return t("skillsPage.statusPublished");
  if (status === "disabled") return t("skillsPage.statusDisabled");
  return t("skillsPage.statusDraft");
}

function statusClass(status: SkillStatus): string {
  if (status === "published") return "pass";
  if (status === "disabled") return "fail";
  return "unknown";
}

function toolBindingKey(binding: SkillMcpToolBinding): string {
  return `${binding.server_id}::${binding.tool_name}`;
}

function isToolBound(list: SkillMcpToolBinding[], item: SkillMcpToolBinding): boolean {
  const target = toolBindingKey(item);
  return list.some(entry => toolBindingKey(entry) === target);
}

function toggleToolBinding(list: SkillMcpToolBinding[], item: SkillMcpToolBinding): SkillMcpToolBinding[] {
  const target = toolBindingKey(item);
  if (list.some(entry => toolBindingKey(entry) === target)) {
    return list.filter(entry => toolBindingKey(entry) !== target);
  }
  return [...list, item];
}

function toggleRoleSelection(list: string[], roleKey: string): string[] {
  if (list.includes(roleKey)) return list.filter(item => item !== roleKey);
  return [...list, roleKey];
}

async function reload() {
  const res = await skillsApi.listAdmin();
  gateway.value = res.gateway;
  skills.value = res.skills;
  roles.value = res.roles;
  servers.value = res.servers;
  if (activeSkillId.value) {
    const stillExists = res.skills.some(s => s.skill_id === activeSkillId.value);
    if (stillExists) {
      await openSkillDetail(activeSkillId.value, false);
    } else {
      activeSkillId.value = null;
      detailSkill.value = null;
      detailVersions.value = [];
    }
  }
}

async function runAction(label: string, fn: () => Promise<void>) {
  busy.value = label;
  error.value = "";
  feedback.value = "";
  try {
    await fn();
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    busy.value = "";
  }
}

function syncDetailState(skill: SkillAdminView, versions: SkillVersionView[]) {
  detailSkill.value = skill;
  detailVersions.value = versions;
  govStatus.value = skill.status;
  govAllowedRoles.value = [...skill.allowed_roles];
  const cur = skill.current_version;
  newVersionSpec.value = {
    name_zh: cur.name_zh,
    name_en: cur.name_en,
    summary_zh: cur.summary_zh,
    summary_en: cur.summary_en,
    prompt_template_zh: cur.prompt_template_zh,
    prompt_template_en: cur.prompt_template_en,
    output_format: cur.output_format,
    bound_mcp_tools: cur.bound_mcp_tools.map(tItem => ({ ...tItem })),
    changelog: "",
  };
}

async function openSkillDetail(skillId: string, toggleClose = true) {
  if (toggleClose && activeSkillId.value === skillId) {
    activeSkillId.value = null;
    detailSkill.value = null;
    detailVersions.value = [];
    newVersionOpen.value = false;
    expandedMdVersion.value = null;
    return;
  }
  activeSkillId.value = skillId;
  detailLoading.value = true;
  expandedMdVersion.value = null;
  try {
    const res = await skillsApi.detail(skillId);
    syncDetailState(res.skill, res.versions);
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    detailLoading.value = false;
  }
}

async function quickToggleSkillStatus(skill: SkillAdminView) {
  const nextStatus: SkillStatus = skill.status === "published" ? "disabled" : "published";
  await runAction("toggle-skill", async () => {
    await skillsApi.updateGovernance(skill.skill_id, {
      status: nextStatus,
      allowed_roles: skill.allowed_roles,
    });
    await reload();
    feedback.value = nextStatus === "published"
      ? bi(`已上架 ${skill.command}`, `Published ${skill.command}`)
      : bi(`已下架 ${skill.command}`, `Unpublished ${skill.command}`);
  });
}

async function submitNewSkill() {
  await runAction("create-skill", async () => {
    const res = await skillsApi.createSkill(createSkillForm.value);
    createSkillOpen.value = false;
    createSkillForm.value = {
      slug: "",
      status: "published",
      allowed_roles: [],
      spec: emptyVersionSpec(),
    };
    await reload();
    activeSkillId.value = res.skill.skill_id;
    syncDetailState(res.skill, res.versions);
    feedback.value = bi(`已创建技能 ${res.skill.command}`, `Created skill ${res.skill.command}`);
  });
}

async function handleMdFileUpload(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  try {
    importForm.value.raw_skill_md = await file.text();
  } finally {
    input.value = "";
  }
}

async function submitImportMarkdown() {
  await runAction("import-md", async () => {
    const res = await skillsApi.importMarkdown(importForm.value);
    importOpen.value = false;
    await reload();
    activeSkillId.value = res.skill.skill_id;
    syncDetailState(res.skill, res.versions);
    feedback.value = bi(
      `已导入 ${res.skill.command}（v${res.skill.latest_version}）`,
      `Imported ${res.skill.command} (v${res.skill.latest_version})`,
    );
  });
}

async function handleSyncCatalog() {
  await runAction("sync-catalog", async () => {
    const res = await skillsApi.syncBuiltinCatalog();
    gateway.value = res.gateway;
    skills.value = res.skills;
    roles.value = res.roles;
    servers.value = res.servers;
    feedback.value = bi("内置 SKILL.md 模板已同步。", "Built-in SKILL.md templates synced.");
  });
}

async function saveGovernance() {
  if (!detailSkill.value) return;
  const skillId = detailSkill.value.skill_id;
  await runAction("save-gov", async () => {
    const res = await skillsApi.updateGovernance(skillId, {
      status: govStatus.value,
      allowed_roles: govAllowedRoles.value,
    });
    syncDetailState(res.skill, res.versions);
    await reload();
    feedback.value = bi(
      `已更新 ${res.skill.command} 发布状态与角色权限。`,
      `Updated governance for ${res.skill.command}.`,
    );
  });
}

async function submitNewVersion() {
  if (!detailSkill.value) return;
  const skillId = detailSkill.value.skill_id;
  await runAction("new-version", async () => {
    const res = await skillsApi.createVersion(skillId, {
      spec: newVersionSpec.value,
      activate: newVersionActivate.value,
    });
    newVersionOpen.value = false;
    syncDetailState(res.skill, res.versions);
    await reload();
    feedback.value = bi(
      `已发布新版本 v${res.skill.latest_version}${newVersionActivate.value ? " 并设为当前生效" : ""}。`,
      `Published version v${res.skill.latest_version}${newVersionActivate.value ? " and activated" : ""}.`,
    );
  });
}

async function rollbackToVersion(version: number) {
  if (!detailSkill.value) return;
  const skillId = detailSkill.value.skill_id;
  await runAction("activate-version", async () => {
    const res = await skillsApi.activateVersion(skillId, version);
    syncDetailState(res.skill, res.versions);
    await reload();
    feedback.value = bi(
      `已将 ${res.skill.command} 切换/回滚至 v${version}。`,
      `Switched ${res.skill.command} active version to v${version}.`,
    );
  });
}

async function removeSkill(skill: SkillAdminView) {
  if (!window.confirm(t("skillsPage.deleteSkillConfirm", { slug: skill.slug }))) return;
  await runAction("delete-skill", async () => {
    await skillsApi.deleteSkill(skill.skill_id);
    if (activeSkillId.value === skill.skill_id) {
      activeSkillId.value = null;
      detailSkill.value = null;
      detailVersions.value = [];
    }
    await reload();
    feedback.value = bi(`已删除自定义技能 ${skill.command}`, `Deleted custom skill ${skill.command}`);
  });
}

function openCreateServer() {
  editingServerId.value = null;
  serverForm.value = {
    name: "",
    transport: "streamable_http",
    endpoint_url: "",
    auth_type: "none",
    auth_header_name: "Authorization",
    secret: "",
    clear_secret: false,
    has_existing_secret: false,
    enabled: true,
  };
  serverFormOpen.value = true;
}

function openEditServer(server: McpServerView) {
  editingServerId.value = server.server_id;
  serverForm.value = {
    name: server.name,
    transport: server.transport,
    endpoint_url: server.endpoint_url,
    auth_type: server.auth_type,
    auth_header_name: server.auth_header_name,
    secret: "",
    clear_secret: false,
    has_existing_secret: server.has_secret,
    enabled: server.enabled,
  };
  serverFormOpen.value = true;
}

async function submitServerForm() {
  await runAction("save-server", async () => {
    const payload: McpServerPayload = {
      name: serverForm.value.name.trim(),
      transport: serverForm.value.transport,
      endpoint_url: serverForm.value.endpoint_url.trim(),
      auth_type: serverForm.value.auth_type,
      auth_header_name: serverForm.value.auth_header_name.trim() || "Authorization",
      enabled: serverForm.value.enabled,
      ...(serverForm.value.secret ? { secret: serverForm.value.secret } : {}),
      ...(serverForm.value.clear_secret ? { clear_secret: true } : {}),
    };
    if (editingServerId.value) {
      await skillsApi.updateServer(editingServerId.value, payload);
      feedback.value = bi("MCP 插件服务配置已更新。", "MCP server updated.");
    } else {
      await skillsApi.createServer(payload);
      feedback.value = bi("MCP 插件服务已接入。", "MCP server connected.");
    }
    serverFormOpen.value = false;
    editingServerId.value = null;
    await reload();
  });
}

async function syncServerTools(server: McpServerView) {
  await runAction(`sync-${server.server_id}`, async () => {
    const updated = await skillsApi.syncServer(server.server_id);
    await reload();
    if (updated.last_status === "healthy") {
      feedback.value = bi(
        `已从「${updated.name}」同步 ${updated.tools.length} 个 MCP 工具。`,
        `Synced ${updated.tools.length} tools from "${updated.name}".`,
      );
    } else {
      error.value = updated.last_error || bi("MCP 服务同步失败。", "Failed to sync MCP server.");
    }
  });
}

async function removeServer(server: McpServerView) {
  if (!window.confirm(t("skillsPage.deleteServerConfirm", { name: server.name }))) return;
  await runAction(`del-${server.server_id}`, async () => {
    await skillsApi.deleteServer(server.server_id);
    await reload();
    feedback.value = bi(`已删除 MCP 服务「${server.name}」`, `Deleted MCP server "${server.name}"`);
  });
}

onMounted(async () => {
  try {
    await reload();
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <section class="panel" aria-label="技能与 MCP 管理">
    <p class="intro">{{ t("skillsPage.intro") }}</p>

    <div class="training-tabs-shell accounts-tabs-shell">
      <div class="training-tabs" role="tablist">
        <button
          class="training-tab"
          :class="{ active: activeTab === 'catalog' }"
          type="button"
          role="tab"
          :aria-selected="activeTab === 'catalog'"
          @click="activeTab = 'catalog'; error = ''; feedback = '';"
        >
          <IconSparkles :size="16" aria-hidden="true" />
          {{ t("skillsPage.tabCatalog") }}
        </button>
        <button
          class="training-tab"
          :class="{ active: activeTab === 'mcp' }"
          type="button"
          role="tab"
          :aria-selected="activeTab === 'mcp'"
          @click="activeTab = 'mcp'; error = ''; feedback = '';"
        >
          <IconPlugConnected :size="16" aria-hidden="true" />
          {{ t("skillsPage.tabMcp") }}
        </button>
      </div>
    </div>

    <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
    <p v-if="feedback" class="b1-feedback" role="status">{{ feedback }}</p>
    <p v-if="loading" class="intro">{{ t("common.loading") }}</p>

    <!-- 子标签 1：Skill 技能仓库 -->
    <section v-else-if="activeTab === 'catalog'" class="b2-panel skills-workspace-panel">
      <div class="accounts-header">
        <div class="skills-heading-meta">
          <h2 class="section-heading">{{ t("skillsPage.tabCatalog") }}</h2>
          <span v-if="gateway" class="outcome" :class="gateway.healthy ? 'pass' : 'fail'" :title="gateway.message">
            {{ gateway.active_driver === "context_forge" ? t("skillsPage.gatewayContextForge") : t("skillsPage.gatewayEmbedded") }}
          </span>
        </div>
        <div class="accounts-header-actions">
          <button
            class="primary-button"
            type="button"
            :disabled="!!busy"
            @click="createSkillOpen = !createSkillOpen; importOpen = false"
          >
            <IconPlus :size="15" aria-hidden="true" />
            {{ t("skillsPage.newSkillBtn") }}
          </button>
          <button
            class="text-button"
            type="button"
            :disabled="!!busy"
            @click="importOpen = !importOpen; createSkillOpen = false"
          >
            <IconUpload :size="15" aria-hidden="true" />
            {{ t("skillsPage.importMdBtn") }}
          </button>
          <button class="text-button" type="button" :disabled="!!busy" @click="handleSyncCatalog">
            <IconRefresh :size="15" aria-hidden="true" />
            {{ t("skillsPage.syncCatalogBtn") }}
          </button>
        </div>
      </div>

      <!-- 筛选与搜索条 -->
      <div class="skills-filter-bar">
        <div class="skills-filter-pills">
          <button
            v-for="opt in ([
              ['all', t('skillsPage.filterAll')],
              ['published', t('skillsPage.filterPublished')],
              ['disabled', t('skillsPage.filterDisabled')],
              ['draft', t('skillsPage.filterDraft')],
            ] as const)"
            :key="opt[0]"
            type="button"
            class="text-button"
            :class="{ 'is-active-filter': statusFilter === opt[0] }"
            @click="statusFilter = opt[0]"
          >
            {{ opt[1] }}
          </button>
        </div>
        <input
          v-model="searchText"
          class="accounts-search-input"
          type="search"
          :placeholder="t('skillsPage.searchPlaceholder')"
          :aria-label="t('skillsPage.searchPlaceholder')"
        />
      </div>

      <!-- 新建技能表单 -->
      <form v-if="createSkillOpen" class="role-editor-box" @submit.prevent="submitNewSkill">
        <h3>{{ t("skillsPage.newSkillBtn") }}</h3>
        <div class="accounts-fields">
          <label class="form-field">
            <span>{{ bi("斜杠命令（slug）", "Slash Command (slug)") }}</span>
            <input
              v-model.trim="createSkillForm.slug"
              name="skill-slug"
              required
              maxlength="40"
              pattern="[a-z][a-z0-9\-]{1,39}"
              :disabled="!!busy"
              :placeholder="bi('例如 warranty-check（小写字母开头）', 'e.g. warranty-check')"
            />
          </label>
          <label class="form-field">
            <span>{{ bi("初始发布状态", "Initial Status") }}</span>
            <select v-model="createSkillForm.status" :disabled="!!busy">
              <option value="published">{{ t("skillsPage.statusPublished") }}</option>
              <option value="draft">{{ t("skillsPage.statusDraft") }}</option>
              <option value="disabled">{{ t("skillsPage.statusDisabled") }}</option>
            </select>
          </label>
          <label class="form-field">
            <span>{{ bi("中文名称", "Chinese Name") }}</span>
            <input v-model.trim="createSkillForm.spec.name_zh" required maxlength="80" :disabled="!!busy" />
          </label>
          <label class="form-field">
            <span>{{ bi("英文名称", "English Name") }}</span>
            <input v-model.trim="createSkillForm.spec.name_en" required maxlength="80" :disabled="!!busy" />
          </label>
          <label class="form-field">
            <span>{{ bi("中文简介", "Chinese Summary") }}</span>
            <input v-model.trim="createSkillForm.spec.summary_zh" maxlength="240" :disabled="!!busy" />
          </label>
          <label class="form-field">
            <span>{{ bi("英文简介", "English Summary") }}</span>
            <input v-model.trim="createSkillForm.spec.summary_en" maxlength="240" :disabled="!!busy" />
          </label>
          <label class="form-field">
            <span>{{ bi("输出格式偏好", "Output Format") }}</span>
            <select v-model="createSkillForm.spec.output_format" :disabled="!!busy">
              <option value="markdown">Markdown</option>
              <option value="table">{{ bi("对比表格 (Table)", "Table") }}</option>
              <option value="checklist">{{ bi("核查清单 (Checklist)", "Checklist") }}</option>
            </select>
          </label>
          <label class="form-field">
            <span>{{ bi("版本说明", "Changelog") }}</span>
            <input
              v-model.trim="createSkillForm.spec.changelog"
              maxlength="240"
              :disabled="!!busy"
              :placeholder="bi('例如：初始创建 v1', 'e.g. Initial release v1')"
            />
          </label>
          <label class="form-field accounts-password-field">
            <span>{{ bi("中文执行 Prompt 模板", "Prompt Template (zh-CN)") }}</span>
            <textarea v-model="createSkillForm.spec.prompt_template_zh" rows="3" required :disabled="!!busy"></textarea>
          </label>
          <label class="form-field accounts-password-field">
            <span>{{ bi("英文执行 Prompt 模板", "Prompt Template (en-US)") }}</span>
            <textarea v-model="createSkillForm.spec.prompt_template_en" rows="3" required :disabled="!!busy"></textarea>
          </label>
        </div>

        <div class="role-editor-split">
          <div class="role-checkbox-group">
            <span class="role-checkbox-title">{{ bi("销售角色可见授权（不勾即全员可用）", "Authorized Roles (none = all sales)") }}</span>
            <div class="role-checkbox-grid">
              <label v-for="r in roles" :key="r.role_key" class="checkbox-field">
                <input
                  type="checkbox"
                  :checked="createSkillForm.allowed_roles.includes(r.role_key)"
                  @change="createSkillForm.allowed_roles = toggleRoleSelection(createSkillForm.allowed_roles, r.role_key)"
                />
                <span>{{ locale === "en-US" ? r.name_en : r.name_zh }}</span>
              </label>
              <span v-if="!roles.length" class="muted">{{ bi("暂未定义销售角色（默认全员可见）", "No custom sales roles defined yet") }}</span>
            </div>
          </div>
          <div class="role-checkbox-group">
            <span class="role-checkbox-title">{{ bi("绑定 MCP 工具（可选）", "Bind MCP Tools (Optional)") }}</span>
            <div class="role-checkbox-grid">
              <label v-for="tool in allDiscoveredTools" :key="toolBindingKey(tool)" class="checkbox-field">
                <input
                  type="checkbox"
                  :checked="isToolBound(createSkillForm.spec.bound_mcp_tools, tool)"
                  @change="createSkillForm.spec.bound_mcp_tools = toggleToolBinding(createSkillForm.spec.bound_mcp_tools, tool)"
                />
                <span><code>{{ tool.tool_name }}</code> <small class="muted">({{ tool.server_name }})</small></span>
              </label>
              <span v-if="!allDiscoveredTools.length" class="muted">{{ bi("请先在「MCP 插件服务」接入并同步工具。", "Connect and sync an MCP server first.") }}</span>
            </div>
          </div>
        </div>

        <div class="library-actions">
          <button class="primary-button" type="submit" :disabled="!!busy">{{ t("common.create") }}</button>
          <button class="text-button" type="button" @click="createSkillOpen = false">{{ t("common.cancel") }}</button>
        </div>
      </form>

      <!-- 导入 SKILL.md 表单 -->
      <form v-if="importOpen" class="role-editor-box" @submit.prevent="submitImportMarkdown">
        <div class="accounts-header">
          <h3>{{ t("skillsPage.importMdBtn") }}</h3>
          <label class="text-button skills-file-label">
            <IconUpload :size="14" aria-hidden="true" />
            {{ bi("选择本地 .md 文件", "Choose .md File") }}
            <input type="file" accept=".md,.txt,text/markdown,text/plain" hidden @change="handleMdFileUpload" />
          </label>
        </div>
        <div class="accounts-fields">
          <label class="form-field accounts-password-field">
            <span>{{ bi("SKILL.md 原文（若 slug 已存在则自动追加为新版本快照）", "SKILL.md Content (appends new version if slug exists)") }}</span>
            <textarea v-model="importForm.raw_skill_md" rows="10" required :disabled="!!busy" class="skills-md-textarea"></textarea>
          </label>
          <label class="form-field">
            <span>{{ bi("导入后状态", "Status After Import") }}</span>
            <select v-model="importForm.status" :disabled="!!busy">
              <option value="published">{{ t("skillsPage.statusPublished") }}</option>
              <option value="draft">{{ t("skillsPage.statusDraft") }}</option>
              <option value="disabled">{{ t("skillsPage.statusDisabled") }}</option>
            </select>
          </label>
        </div>
        <div class="library-actions">
          <button class="primary-button" type="submit" :disabled="!!busy">{{ bi("解析并导入", "Parse & Import") }}</button>
          <button class="text-button" type="button" @click="importOpen = false">{{ t("common.cancel") }}</button>
        </div>
      </form>

      <!-- 技能仓库列表 -->
      <div class="skills-catalog-list">
        <div v-for="skill in filteredSkills" :key="skill.skill_id" class="skill-card-item">
          <div class="skill-card-head">
            <div class="skill-card-identity">
              <code class="skill-command-chip"><IconBolt :size="13" aria-hidden="true" />{{ skill.command }}</code>
              <strong>{{ skillTitle(skill) }}</strong>
              <span class="outcome unknown">
                {{ skill.source_type === "builtin" ? t("skillsPage.sourceBuiltin") : t("skillsPage.sourceCustom") }}
              </span>
              <span class="outcome" :class="statusClass(skill.status)">
                {{ statusLabel(skill.status) }} · v{{ skill.active_version }}
              </span>
              <span v-if="skill.latest_version > skill.active_version" class="outcome unknown">
                {{ bi(`最新 v${skill.latest_version}`, `Latest v${skill.latest_version}`) }}
              </span>
            </div>
            <div class="account-row-actions">
              <button
                class="text-button"
                type="button"
                :disabled="!!busy"
                @click="quickToggleSkillStatus(skill)"
              >
                {{ skill.status === "published" ? t("skillsPage.disableBtn") : t("skillsPage.publishBtn") }}
              </button>
              <button
                class="text-button"
                type="button"
                :disabled="!!busy"
                @click="openSkillDetail(skill.skill_id)"
              >
                <IconHistory :size="14" aria-hidden="true" />
                {{ t("skillsPage.manageVersionsBtn") }}
              </button>
              <button
                v-if="skill.source_type !== 'builtin'"
                class="text-button danger-text-button"
                type="button"
                :disabled="!!busy"
                @click="removeSkill(skill)"
              >
                <IconTrash :size="14" aria-hidden="true" />
                {{ t("common.delete") }}
              </button>
            </div>
          </div>

          <p class="skill-card-summary muted">{{ skillSummary(skill) }}</p>

          <div class="sales-role-meta-row">
            <span class="muted">{{ bi("授权范围：", "Visibility:") }}</span>
            <span v-if="!skill.allowed_roles.length" class="outcome unknown">{{ t("skillsPage.allRolesVisible") }}</span>
            <span v-for="rk in skill.allowed_roles" :key="rk" class="outcome pass">
              {{ roleNameMap.get(rk) ?? rk }}
            </span>
            <span v-if="skill.current_version.bound_mcp_tools.length" class="outcome unknown">
              {{ t("skillsPage.boundToolsCount", { count: String(skill.current_version.bound_mcp_tools.length) }) }}
            </span>
          </div>

          <!-- 展开的版本维护与角色授权抽屉 -->
          <div v-if="activeSkillId === skill.skill_id" class="skill-detail-drawer">
            <p v-if="detailLoading" class="muted">{{ t("common.loading") }}</p>
            <template v-else-if="detailSkill">
              <div class="skill-detail-section">
                <div class="accounts-header">
                  <h4>{{ t("skillsPage.governanceTitle") }}</h4>
                  <div class="library-actions">
                    <button class="text-button" type="button" :disabled="!!busy" @click="newVersionOpen = !newVersionOpen">
                      <IconPlus :size="14" aria-hidden="true" />
                      {{ t("skillsPage.newVersionTitle") }}
                    </button>
                  </div>
                </div>
                <div class="skill-gov-controls">
                  <label class="form-field">
                    <span>{{ bi("当前上架状态", "Status") }}</span>
                    <select v-model="govStatus" :disabled="!!busy">
                      <option value="published">{{ t("skillsPage.statusPublished") }}</option>
                      <option value="disabled">{{ t("skillsPage.statusDisabled") }}</option>
                      <option value="draft">{{ t("skillsPage.statusDraft") }}</option>
                    </select>
                  </label>
                  <div class="role-checkbox-group">
                    <span class="role-checkbox-title">{{ bi("允许调用的销售角色（不勾则对全员销售开放）", "Allowed Sales Roles (empty = all sales)") }}</span>
                    <div class="role-checkbox-grid skill-inline-roles">
                      <label v-for="r in roles" :key="r.role_key" class="checkbox-field">
                        <input
                          type="checkbox"
                          :checked="govAllowedRoles.includes(r.role_key)"
                          @change="govAllowedRoles = toggleRoleSelection(govAllowedRoles, r.role_key)"
                        />
                        <span>{{ locale === "en-US" ? r.name_en : r.name_zh }}</span>
                      </label>
                      <span v-if="!roles.length" class="muted">{{ bi("暂未创建自定义销售角色（默认全员可见）", "No custom sales roles yet") }}</span>
                    </div>
                  </div>
                </div>
                <div>
                  <button class="primary-button" type="button" :disabled="!!busy" @click="saveGovernance">
                    {{ t("skillsPage.saveGovernanceBtn") }}
                  </button>
                </div>
              </div>

              <!-- 发布新版本快照 -->
              <form v-if="newVersionOpen" class="role-editor-box" @submit.prevent="submitNewVersion">
                <h4>{{ t("skillsPage.newVersionTitle") }}（v{{ detailSkill.latest_version + 1 }}）</h4>
                <div class="accounts-fields">
                  <label class="form-field">
                    <span>{{ bi("中文名称", "Chinese Name") }}</span>
                    <input v-model.trim="newVersionSpec.name_zh" required maxlength="80" :disabled="!!busy" />
                  </label>
                  <label class="form-field">
                    <span>{{ bi("英文名称", "English Name") }}</span>
                    <input v-model.trim="newVersionSpec.name_en" required maxlength="80" :disabled="!!busy" />
                  </label>
                  <label class="form-field">
                    <span>{{ bi("中文简介", "Chinese Summary") }}</span>
                    <input v-model.trim="newVersionSpec.summary_zh" maxlength="240" :disabled="!!busy" />
                  </label>
                  <label class="form-field">
                    <span>{{ bi("英文简介", "English Summary") }}</span>
                    <input v-model.trim="newVersionSpec.summary_en" maxlength="240" :disabled="!!busy" />
                  </label>
                  <label class="form-field">
                    <span>{{ bi("输出格式", "Output Format") }}</span>
                    <select v-model="newVersionSpec.output_format" :disabled="!!busy">
                      <option value="markdown">Markdown</option>
                      <option value="table">{{ bi("对比表格 (Table)", "Table") }}</option>
                      <option value="checklist">{{ bi("核查清单 (Checklist)", "Checklist") }}</option>
                    </select>
                  </label>
                  <label class="form-field">
                    <span>{{ bi("变更说明", "Changelog") }}</span>
                    <input
                      v-model.trim="newVersionSpec.changelog"
                      maxlength="240"
                      :disabled="!!busy"
                      :placeholder="bi('简述本版本调整内容', 'Describe what changed')"
                    />
                  </label>
                  <label class="form-field accounts-password-field">
                    <span>{{ bi("中文执行 Prompt 模板", "Prompt Template (zh-CN)") }}</span>
                    <textarea v-model="newVersionSpec.prompt_template_zh" rows="4" required :disabled="!!busy"></textarea>
                  </label>
                  <label class="form-field accounts-password-field">
                    <span>{{ bi("英文执行 Prompt 模板", "Prompt Template (en-US)") }}</span>
                    <textarea v-model="newVersionSpec.prompt_template_en" rows="4" required :disabled="!!busy"></textarea>
                  </label>
                </div>
                <div v-if="allDiscoveredTools.length" class="role-checkbox-group">
                  <span class="role-checkbox-title">{{ bi("绑定只读 MCP 工具", "Bind Read-Only MCP Tools") }}</span>
                  <div class="role-checkbox-grid skill-inline-roles">
                    <label v-for="tool in allDiscoveredTools" :key="toolBindingKey(tool)" class="checkbox-field">
                      <input
                        type="checkbox"
                        :checked="isToolBound(newVersionSpec.bound_mcp_tools, tool)"
                        @change="newVersionSpec.bound_mcp_tools = toggleToolBinding(newVersionSpec.bound_mcp_tools, tool)"
                      />
                      <span><code>{{ tool.tool_name }}</code> <small class="muted">({{ tool.server_name }})</small></span>
                    </label>
                  </div>
                </div>
                <label class="checkbox-field">
                  <input v-model="newVersionActivate" type="checkbox" />
                  <span>{{ bi("发布后立即设为当前生效版本", "Activate immediately after publishing") }}</span>
                </label>
                <div class="library-actions">
                  <button class="primary-button" type="submit" :disabled="!!busy">
                    {{ bi("发布新版本", "Publish Version") }}
                  </button>
                  <button class="text-button" type="button" @click="newVersionOpen = false">{{ t("common.cancel") }}</button>
                </div>
              </form>

              <!-- 历史不可变版本快照列表 -->
              <div class="skill-detail-section">
                <h4>{{ t("skillsPage.historyTitle") }}</h4>
                <div class="skill-version-timeline">
                  <div v-for="ver in detailVersions" :key="ver.version" class="skill-version-row">
                    <div class="skill-version-head">
                      <div class="skill-card-identity">
                        <code>v{{ ver.version }}</code>
                        <strong>{{ locale === "en-US" ? ver.name_en : ver.name_zh }}</strong>
                        <span v-if="ver.version === detailSkill.active_version" class="outcome pass">
                          <IconCheck :size="12" aria-hidden="true" />
                          {{ t("skillsPage.activeVersionTag") }}
                        </span>
                        <span class="muted">{{ ver.changelog || "-" }}</span>
                      </div>
                      <div class="account-row-actions">
                        <span class="muted">{{ formatDateTime(ver.created_at) }}</span>
                        <button
                          class="text-button"
                          type="button"
                          @click="expandedMdVersion = expandedMdVersion === ver.version ? null : ver.version"
                        >
                          {{ t("skillsPage.viewSkillMd") }}
                        </button>
                        <button
                          v-if="ver.version !== detailSkill.active_version"
                          class="text-button"
                          type="button"
                          :disabled="!!busy"
                          @click="rollbackToVersion(ver.version)"
                        >
                          <IconArrowBackUp :size="14" aria-hidden="true" />
                          {{ t("skillsPage.rollbackBtn") }}
                        </button>
                      </div>
                    </div>
                    <pre v-if="expandedMdVersion === ver.version" class="skill-md-preview">{{ ver.raw_skill_md }}</pre>
                  </div>
                </div>
              </div>
            </template>
          </div>
        </div>
        <p v-if="!filteredSkills.length" class="muted">{{ t("common.noData") }}</p>
      </div>
    </section>

    <!-- 子标签 2：MCP 插件服务 -->
    <section v-else class="b2-panel skills-workspace-panel">
      <div class="accounts-header">
        <div class="skills-heading-meta">
          <h2 class="section-heading">{{ t("skillsPage.tabMcp") }}</h2>
          <span v-if="gateway" class="outcome" :class="gateway.healthy ? 'pass' : 'fail'">
            {{ gateway.active_driver === "context_forge" ? t("skillsPage.gatewayContextForge") : t("skillsPage.gatewayEmbedded") }}
          </span>
        </div>
        <div class="accounts-header-actions">
          <button class="primary-button" type="button" :disabled="!!busy" @click="openCreateServer">
            <IconPlus :size="15" aria-hidden="true" />
            {{ t("skillsPage.addServerBtn") }}
          </button>
        </div>
      </div>

      <p v-if="gateway && !gateway.key_storage_ready" class="b1-error" role="status">
        {{ t("skillsPage.keyStorageUnavailable") }}
      </p>
      <div class="skills-ssrf-note">
        <IconShieldLock :size="16" aria-hidden="true" />
        <span>{{ t("skillsPage.ssrfNotice") }}</span>
      </div>

      <!-- 接入 / 编辑 MCP 服务表单 -->
      <form v-if="serverFormOpen" class="role-editor-box" @submit.prevent="submitServerForm">
        <h3>{{ editingServerId ? bi("编辑 MCP 插件服务", "Edit MCP Server") : t("skillsPage.addServerBtn") }}</h3>
        <div class="accounts-fields">
          <label class="form-field">
            <span>{{ bi("服务名称", "Server Name") }}</span>
            <input v-model.trim="serverForm.name" name="mcp-server-name" required maxlength="80" :disabled="!!busy" />
          </label>
          <label class="form-field">
            <span>{{ bi("传输协议", "Transport") }}</span>
            <select v-model="serverForm.transport" :disabled="!!busy">
              <option value="streamable_http">Streamable HTTP</option>
              <option value="sse">SSE</option>
            </select>
          </label>
          <label class="form-field accounts-password-field">
            <span>{{ bi("MCP 服务端点 URL", "Endpoint URL") }}</span>
            <input
              v-model.trim="serverForm.endpoint_url"
              name="mcp-endpoint-url"
              type="url"
              required
              maxlength="512"
              :disabled="!!busy"
              placeholder="https://mcp.example.com/mcp"
            />
          </label>
          <label class="form-field">
            <span>{{ bi("认证方式", "Authentication") }}</span>
            <select v-model="serverForm.auth_type" :disabled="!!busy">
              <option value="none">{{ bi("无认证", "None") }}</option>
              <option value="bearer">Bearer Token</option>
              <option value="api_key_header">API Key Header</option>
            </select>
          </label>
          <label v-if="serverForm.auth_type === 'api_key_header'" class="form-field">
            <span>{{ bi("认证请求头名称", "Auth Header Name") }}</span>
            <input v-model.trim="serverForm.auth_header_name" maxlength="64" :disabled="!!busy" placeholder="X-API-Key" />
          </label>
          <label v-if="serverForm.auth_type !== 'none'" class="form-field accounts-password-field">
            <span>{{ bi("认证密钥（Fernet 加密落盘，保存后不再回显）", "Secret / Token (Fernet encrypted at rest)") }}</span>
            <input
              v-model.trim="serverForm.secret"
              name="mcp-secret"
              type="password"
              autocomplete="off"
              :required="serverForm.auth_type !== 'none' && (!serverForm.has_existing_secret || serverForm.clear_secret)"
              :disabled="!!busy || serverForm.clear_secret"
              :placeholder="serverForm.has_existing_secret ? bi('留空则沿用已保存密钥', 'Leave blank to keep stored secret') : bi('输入 Bearer Token 或 API Key', 'Enter token or API key')"
            />
          </label>
        </div>
        <div class="library-actions">
          <label class="checkbox-field">
            <input v-model="serverForm.enabled" type="checkbox" />
            <span>{{ bi("启用该服务工具调用", "Enable tool execution") }}</span>
          </label>
          <label v-if="editingServerId && serverForm.has_existing_secret && serverForm.auth_type !== 'none'" class="checkbox-field">
            <input v-model="serverForm.clear_secret" type="checkbox" />
            <span>{{ bi("清除旧密钥", "Clear stored secret") }}</span>
          </label>
        </div>
        <div class="library-actions">
          <button class="primary-button" type="submit" :disabled="!!busy">{{ t("common.save") }}</button>
          <button class="text-button" type="button" @click="serverFormOpen = false">{{ t("common.cancel") }}</button>
        </div>
      </form>

      <!-- MCP 服务列表 -->
      <div v-if="servers.length" class="skills-catalog-list">
        <div v-for="srv in servers" :key="srv.server_id" class="skill-card-item">
          <div class="skill-card-head">
            <div class="skill-card-identity">
              <strong>{{ srv.name }}</strong>
              <span class="outcome unknown">{{ srv.transport === "streamable_http" ? "Streamable HTTP" : "SSE" }}</span>
              <span class="outcome" :class="srv.last_status === 'healthy' ? 'pass' : (srv.last_status === 'error' ? 'fail' : 'unknown')">
                {{ srv.last_status === "healthy" ? bi("已连通", "Healthy") : (srv.last_status === "error" ? bi("连接异常", "Error") : bi("待同步", "Untested")) }}
              </span>
              <span v-if="srv.has_secret" class="outcome pass">
                <IconKey :size="12" aria-hidden="true" />
                {{ t("skillsPage.secretSaved") }}
              </span>
              <span v-else class="outcome unknown">{{ t("skillsPage.secretNotSet") }}</span>
            </div>
            <div class="account-row-actions">
              <button class="text-button" type="button" :disabled="!!busy" @click="syncServerTools(srv)">
                <IconRefresh :size="14" aria-hidden="true" />
                {{ t("skillsPage.syncToolsBtn") }}
              </button>
              <button class="text-button" type="button" :disabled="!!busy" @click="openEditServer(srv)">
                <IconEdit :size="14" aria-hidden="true" />
                {{ t("common.edit") }}
              </button>
              <button class="text-button danger-text-button" type="button" :disabled="!!busy" @click="removeServer(srv)">
                <IconTrash :size="14" aria-hidden="true" />
                {{ t("common.delete") }}
              </button>
            </div>
          </div>

          <div class="sales-role-meta-row">
            <code>{{ srv.endpoint_url }}</code>
            <span v-if="srv.last_synced_at" class="muted">{{ formatDateTime(srv.last_synced_at) }}</span>
          </div>
          <p v-if="srv.last_error" class="b1-error">{{ srv.last_error }}</p>
          <div v-if="srv.tools.length" class="skills-tool-chips">
            <span v-for="tool in srv.tools" :key="tool.name" class="outcome unknown" :title="tool.description">
              <code>{{ tool.name }}</code>
            </span>
          </div>
        </div>
      </div>
      <p v-else class="muted">{{ t("skillsPage.noServers") }}</p>
    </section>
  </section>
</template>
