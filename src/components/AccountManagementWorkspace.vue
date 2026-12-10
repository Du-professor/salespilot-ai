<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  IconCopy, IconDatabase, IconEdit, IconKey, IconLock, IconLockOpen, IconPlus, IconRefresh,
  IconShieldCheck, IconTrash, IconUserPlus, IconUsers,
} from "@tabler/icons-vue";
import { accountsApi, type EmployeeAccount } from "../api/accounts";
import {
  salesRolesApi, type KnowledgeBasePolicySummary, type SalesRolePermissions, type SalesRoleView,
} from "../api/salesRoles";
import type { AccountRole, DocumentAccessLevel } from "../api/salespilot";
import { workspaceError } from "../api/ragWorkspace";
import { bi, locale, t } from "../i18n";

const emit = defineEmits<{ expired: []; selfReset: [] }>();

type SubTab = "accounts" | "roles";
const activeTab = ref<SubTab>("accounts");

const accounts = ref<EmployeeAccount[]>([]);
const salesRoles = ref<SalesRoleView[]>([]);
const knowledgeBases = ref<KnowledgeBasePolicySummary[]>([]);
const loading = ref(true);
const busy = ref("");
const error = ref("");
const feedback = ref("");
const filterText = ref("");

const createOpen = ref(false);
const createForm = ref<{
  username: string;
  role: AccountRole;
  password: string;
  sales_roles: string[];
}>({
  username: "",
  role: "sales",
  password: "",
  sales_roles: [],
});
const showCreatePassword = ref(false);

const resetTarget = ref<EmployeeAccount | null>(null);
const resetPasswordValue = ref("");
const showResetPassword = ref(false);

const assigningUserId = ref<string | null>(null);
const assigningRoleKeys = ref<string[]>([]);
const inlineRoleDrafts = ref<Record<string, AccountRole>>({});

const issuedCredential = ref<{ title: string; username: string; password: string; note: string } | null>(null);
const copied = ref(false);

// 销售角色表单状态
const roleEditorOpen = ref(false);
const editingRoleKey = ref<string | null>(null);
const roleForm = ref<{
  role_key: string;
  name_zh: string;
  name_en: string;
  description: string;
  max_access_level: DocumentAccessLevel;
  permissions: SalesRolePermissions;
  knowledge_base_ids: string[];
}>({
  role_key: "",
  name_zh: "",
  name_en: "",
  description: "",
  max_access_level: "standard",
  permissions: {
    can_use_selection: true,
    can_view_history: true,
    can_export_reports: true,
    can_download_manuals: true,
    can_use_training: true,
  },
  knowledge_base_ids: [],
});

const rolePresets: Array<{
  role_key: string;
  name_zh: string;
  name_en: string;
  description: string;
  max_access_level: DocumentAccessLevel;
  permissions: SalesRolePermissions;
}> = [
  {
    role_key: "industrial_sales",
    name_zh: "工控行业销售",
    name_en: "Industrial IPC Sales",
    description: "负责工控机及边缘计算选型，允许检索授权产品库与导出报告。",
    max_access_level: "internal",
    permissions: {
      can_use_selection: true,
      can_view_history: true,
      can_export_reports: true,
      can_download_manuals: true,
      can_use_training: true,
    },
  },
  {
    role_key: "commercial_it_sales",
    name_zh: "商用终端销售",
    name_en: "Commercial IT Sales",
    description: "负责商用台式机与办公打印类客户选型，仅访问商用产品库。",
    max_access_level: "internal",
    permissions: {
      can_use_selection: true,
      can_view_history: true,
      can_export_reports: true,
      can_download_manuals: true,
      can_use_training: true,
    },
  },
  {
    role_key: "channel_partner",
    name_zh: "渠道合作伙伴",
    name_en: "Channel Partner",
    description: "支持在线产品选型问答与培训，限制批量下载原厂规格书原件。",
    max_access_level: "standard",
    permissions: {
      can_use_selection: true,
      can_view_history: false,
      can_export_reports: false,
      can_download_manuals: false,
      can_use_training: true,
    },
  },
  {
    role_key: "presales_se",
    name_zh: "售前技术支持",
    name_en: "Pre-Sales SE",
    description: "具备完整选型、历史溯源、手册下载与推荐报告导出能力。",
    max_access_level: "confidential",
    permissions: {
      can_use_selection: true,
      can_view_history: true,
      can_export_reports: true,
      can_download_manuals: true,
      can_use_training: true,
    },
  },
];

const accountRoleLabels = computed<Record<AccountRole, string>>(() => ({
  admin: bi("管理员", "Admin"),
  sales: bi("销售人员", "Sales"),
  catalog_viewer: bi("资料查阅员", "Catalog Viewer"),
}));

const permFlagItems = computed<Array<{ key: keyof SalesRolePermissions; label: string }>>(() => [
  { key: "can_use_selection", label: t("permissions.selection:run") },
  { key: "can_view_history", label: t("permissions.history:read") },
  { key: "can_export_reports", label: t("permissions.report:read") },
  { key: "can_download_manuals", label: t("permissions.manual:download") },
  { key: "can_use_training", label: t("permissions.training:use") },
]);

const roleDisplayMap = computed(() => {
  const map = new Map<string, SalesRoleView>();
  for (const r of salesRoles.value) map.set(r.role_key, r);
  return map;
});

const kbDisplayMap = computed(() => {
  const map = new Map<string, KnowledgeBasePolicySummary>();
  for (const kb of knowledgeBases.value) map.set(kb.knowledge_base_id, kb);
  return map;
});

function formatSalesRoleName(roleKey: string): string {
  const item = roleDisplayMap.value.get(roleKey);
  if (!item) return roleKey;
  return locale.value === "en-US" ? item.name_en : item.name_zh;
}

const filteredAccounts = computed(() => {
  const kw = filterText.value.trim().toLowerCase();
  if (!kw) return accounts.value;
  return accounts.value.filter(item =>
    item.username.toLowerCase().includes(kw)
    || accountRoleLabels.value[item.role].toLowerCase().includes(kw)
    || item.sales_roles.some(rk => rk.toLowerCase().includes(kw) || formatSalesRoleName(rk).toLowerCase().includes(kw)),
  );
});

const adminCount = computed(() => accounts.value.filter(item => item.can_manage_workspace).length);
const staffCount = computed(() => accounts.value.length - adminCount.value);

function generateStrongPassword(length = 8): string {
  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%^&*";
  const bytes = new Uint32Array(length);
  window.crypto.getRandomValues(bytes);
  return Array.from(bytes, n => alphabet[n % alphabet.length]).join("");
}

async function reloadAll() {
  const [accRes, roleRes] = await Promise.all([accountsApi.list(), salesRolesApi.list()]);
  accounts.value = accRes.accounts;
  salesRoles.value = roleRes.roles;
  knowledgeBases.value = roleRes.knowledge_bases;
}

async function run(label: string, operation: () => Promise<void>) {
  busy.value = label;
  error.value = "";
  feedback.value = "";
  try {
    await operation();
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    busy.value = "";
  }
}

function openCreate() {
  createForm.value = {
    username: "",
    role: "sales",
    password: generateStrongPassword(),
    sales_roles: [],
  };
  showCreatePassword.value = true;
  createOpen.value = true;
  resetTarget.value = null;
}

function cancelCreate() {
  createForm.value.password = "";
  createOpen.value = false;
}

function submitCreate() {
  const username = createForm.value.username.trim();
  const role = createForm.value.role;
  const password = createForm.value.password;
  const sales_roles = [...createForm.value.sales_roles];
  void run(bi("正在创建员工账号…", "Creating employee account…"), async () => {
    const created = await accountsApi.create({ username, role, password, sales_roles });
    await reloadAll();
    createForm.value = { username: "", role: "sales", password: "", sales_roles: [] };
    createOpen.value = false;
    copied.value = false;
    issuedCredential.value = {
      title: bi(`已创建员工账号「${created.username}」`, `Created account "${created.username}"`),
      username: created.username,
      password,
      note: bi(
        `角色：${accountRoleLabels.value[created.role]}（${created.can_manage_workspace ? "请从后台管理员入口登录" : "请从销售工作台入口登录"}）`,
        `Role: ${accountRoleLabels.value[created.role]} (${created.can_manage_workspace ? "Sign in via Admin Portal" : "Sign in via Sales Portal"})`,
      ),
    };
    feedback.value = bi(`员工账号 ${created.username} 创建成功。`, `Account ${created.username} created.`);
  });
}

function openReset(item: EmployeeAccount) {
  createOpen.value = false;
  assigningUserId.value = null;
  resetTarget.value = item;
  resetPasswordValue.value = generateStrongPassword();
  showResetPassword.value = true;
}

function cancelReset() {
  resetPasswordValue.value = "";
  resetTarget.value = null;
}

function submitReset() {
  if (!resetTarget.value) return;
  const target = resetTarget.value;
  const newPassword = resetPasswordValue.value;
  void run(bi("正在重置员工密码…", "Resetting password…"), async () => {
    const res = await accountsApi.resetPassword(target.user_id, newPassword);
    resetPasswordValue.value = "";
    resetTarget.value = null;
    if (res.self_reset) {
      emit("selfReset");
      return;
    }
    await reloadAll();
    copied.value = false;
    issuedCredential.value = {
      title: bi(`已重置「${res.username}」的登录密码`, `Reset password for "${res.username}"`),
      username: res.username,
      password: newPassword,
      note: bi(
        `已强制注销该账号 ${res.revoked_sessions} 个历史会话，需使用新密码重新登录。`,
        `Revoked ${res.revoked_sessions} active session(s).`,
      ),
    };
    feedback.value = bi(
      `已重置 ${res.username} 的密码并注销 ${res.revoked_sessions} 个旧会话。`,
      `Reset password for ${res.username} and revoked ${res.revoked_sessions} session(s).`,
    );
  });
}

function switchAccountsTab(tab: SubTab) {
  activeTab.value = tab;
  error.value = "";
  feedback.value = "";
}

function setInlineRoleDraft(userId: string, role: AccountRole) {
  inlineRoleDrafts.value = { ...inlineRoleDrafts.value, [userId]: role };
}

function saveAccountRole(item: EmployeeAccount) {
  const nextRole = inlineRoleDrafts.value[item.user_id] ?? item.role;
  if (nextRole === item.role) return;
  void run(bi("正在调整账号基础角色…", "Updating account base role…"), async () => {
    const updated = await accountsApi.updateAccount(item.user_id, { role: nextRole });
    const nextDrafts = { ...inlineRoleDrafts.value };
    delete nextDrafts[item.user_id];
    inlineRoleDrafts.value = nextDrafts;
    await reloadAll();
    feedback.value = bi(
      `已将账号「${updated.username}」基础角色调整为 ${accountRoleLabels.value[updated.role]}。`,
      `Updated base role for "${updated.username}" to ${accountRoleLabels.value[updated.role]}.`,
    );
  });
}

function toggleAccountDisabled(item: EmployeeAccount) {
  const nextDisabled = !item.disabled;
  const prompt = nextDisabled
    ? bi(`确认停用账号「${item.username}」？停用后将立即注销其当前会话并阻止继续登录。`, `Disable account "${item.username}"? Active sessions will be revoked immediately.`)
    : bi(`确认重新启用账号「${item.username}」？`, `Re-enable account "${item.username}"?`);
  if (!window.confirm(prompt)) return;
  void run(bi(nextDisabled ? "正在停用账号…" : "正在启用账号…", nextDisabled ? "Disabling account…" : "Enabling account…"), async () => {
    await accountsApi.updateAccount(item.user_id, { disabled: nextDisabled });
    await reloadAll();
    feedback.value = bi(
      nextDisabled ? `已停用账号「${item.username}」。` : `已重新启用账号「${item.username}」。`,
      nextDisabled ? `Disabled account "${item.username}".` : `Re-enabled account "${item.username}".`,
    );
  });
}

function removeEmployeeAccount(item: EmployeeAccount) {
  const prompt = bi(
    `确认彻底删除账号「${item.username}」？该操作不可撤销，会同时清理其会话和个人历史记录。`,
    `Delete account "${item.username}" permanently? This removes its sessions and personal history.`,
  );
  if (!window.confirm(prompt)) return;
  void run(bi("正在删除账号…", "Deleting account…"), async () => {
    await accountsApi.deleteAccount(item.user_id);
    if (assigningUserId.value === item.user_id) assigningUserId.value = null;
    if (resetTarget.value?.user_id === item.user_id) resetTarget.value = null;
    await reloadAll();
    feedback.value = bi(`已删除员工账号「${item.username}」。`, `Deleted account "${item.username}".`);
  });
}

const uncheckedPublicKbs = computed(() =>
  knowledgeBases.value.filter(
    kb => kb.access_policy !== "restricted" && !roleForm.value.knowledge_base_ids.includes(kb.knowledge_base_id),
  ),
);

function restrictUncheckedKbs() {
  const targets = [...uncheckedPublicKbs.value];
  if (!targets.length) return;
  void run(bi("正在将未勾选知识库设为受限访问…", "Restricting unchecked knowledge bases…"), async () => {
    await Promise.all(
      targets.map(kb => salesRolesApi.setKnowledgeBasePolicy(kb.knowledge_base_id, "restricted")),
    );
    await reloadAll();
    feedback.value = bi(
      `已将 ${targets.length} 个未勾选知识库设为「按角色受限访问」。`,
      `Restricted ${targets.length} unchecked knowledge base(s) to authorized roles only.`,
    );
  });
}

function toggleAssignRoles(item: EmployeeAccount) {
  if (assigningUserId.value === item.user_id) {
    assigningUserId.value = null;
    return;
  }
  resetTarget.value = null;
  assigningUserId.value = item.user_id;
  assigningRoleKeys.value = [...item.sales_roles];
}

function submitAssignRoles(item: EmployeeAccount) {
  const keys = [...assigningRoleKeys.value];
  void run(bi("正在保存销售角色分配…", "Saving sales role assignments…"), async () => {
    await accountsApi.updateSalesRoles(item.user_id, keys);
    await reloadAll();
    assigningUserId.value = null;
    feedback.value = bi(
      `已更新「${item.username}」的销售业务角色分配。`,
      `Updated sales role assignments for "${item.username}".`,
    );
  });
}

function clearanceLabel(level?: DocumentAccessLevel): string {
  if (level === "confidential") return t("accountsPage.clearanceConfidential");
  if (level === "internal") return t("accountsPage.clearanceInternal");
  return t("accountsPage.clearanceStandard");
}

function openRoleEditor(role?: SalesRoleView) {
  if (role) {
    editingRoleKey.value = role.role_key;
    roleForm.value = {
      role_key: role.role_key,
      name_zh: role.name_zh,
      name_en: role.name_en,
      description: role.description,
      max_access_level: role.max_access_level ?? "standard",
      permissions: { ...role.permissions },
      knowledge_base_ids: [...role.knowledge_base_ids],
    };
  } else {
    editingRoleKey.value = null;
    roleForm.value = {
      role_key: "",
      name_zh: "",
      name_en: "",
      description: "",
      max_access_level: "standard",
      permissions: {
        can_use_selection: true,
        can_view_history: true,
        can_export_reports: true,
        can_download_manuals: true,
        can_use_training: true,
      },
      knowledge_base_ids: [],
    };
  }
  roleEditorOpen.value = true;
}

function applyRolePreset(preset: typeof rolePresets[number]) {
  editingRoleKey.value = null;
  roleForm.value = {
    role_key: preset.role_key,
    name_zh: preset.name_zh,
    name_en: preset.name_en,
    description: preset.description,
    max_access_level: preset.max_access_level,
    permissions: { ...preset.permissions },
    knowledge_base_ids: [],
  };
  roleEditorOpen.value = true;
}

function submitRoleForm() {
  const payload = {
    name_zh: roleForm.value.name_zh.trim(),
    name_en: roleForm.value.name_en.trim(),
    description: roleForm.value.description.trim(),
    max_access_level: roleForm.value.max_access_level,
    permissions: { ...roleForm.value.permissions },
    knowledge_base_ids: [...roleForm.value.knowledge_base_ids],
  };
  void run(bi("正在保存销售业务角色…", "Saving sales role…"), async () => {
    if (editingRoleKey.value) {
      await salesRolesApi.update(editingRoleKey.value, payload);
      feedback.value = bi(`已更新销售角色「${payload.name_zh}」。`, `Updated sales role "${payload.name_en}".`);
    } else {
      await salesRolesApi.create({ ...payload, role_key: roleForm.value.role_key.trim() });
      feedback.value = bi(`已创建销售角色「${payload.name_zh}」。`, `Created sales role "${payload.name_en}".`);
    }
    await reloadAll();
    roleEditorOpen.value = false;
  });
}

function deleteRole(role: SalesRoleView) {
  const label = locale.value === "en-US" ? role.name_en : role.name_zh;
  if (!window.confirm(t("accountsPage.deleteRoleConfirm", { name: label }))) return;
  void run(bi("正在删除销售角色…", "Deleting sales role…"), async () => {
    await salesRolesApi.remove(role.role_key);
    await reloadAll();
    feedback.value = bi(`已删除销售角色「${label}」。`, `Deleted sales role "${label}".`);
  });
}

function toggleKbPolicy(kb: KnowledgeBasePolicySummary) {
  const nextPolicy = kb.access_policy === "restricted" ? "org_published" : "restricted";
  void run(bi("正在更新知识库访问策略…", "Updating knowledge base visibility policy…"), async () => {
    await salesRolesApi.setKnowledgeBasePolicy(kb.knowledge_base_id, nextPolicy);
    await reloadAll();
    feedback.value = bi(
      `知识库「${kb.name}」已设为${nextPolicy === "restricted" ? "按角色受限访问" : "全员公开可见"}。`,
      `Knowledge base "${kb.name}" set to ${nextPolicy}.`,
    );
  });
}

async function copyCredential() {
  if (!issuedCredential.value) return;
  const text = `${bi("账号", "Username")}: ${issuedCredential.value.username}\n${bi("密码", "Password")}: ${issuedCredential.value.password}`;
  try {
    await navigator.clipboard.writeText(text);
    copied.value = true;
  } catch {
    error.value = bi("未能自动写入剪贴板，请手动选中复制。", "Could not write to clipboard.");
  }
}

onMounted(async () => {
  await run(bi("正在加载账户与权限配置…", "Loading accounts & role permissions…"), reloadAll);
  loading.value = false;
});
</script>

<template>
  <p class="intro">{{ t("accountsPage.intro") }}</p>

  <div class="training-tabs-shell accounts-tabs-shell">
    <div class="training-tabs" role="tablist" :aria-label="t('nav.accounts')">
      <button type="button" class="training-tab" :class="{ active: activeTab === 'accounts' }" role="tab"
        :aria-selected="activeTab === 'accounts'" @click="switchAccountsTab('accounts')">
        <IconUsers :size="16" aria-hidden="true" />
        <span>{{ t("accountsPage.tabAccounts") }}</span>
      </button>
      <button type="button" class="training-tab" :class="{ active: activeTab === 'roles' }" role="tab"
        :aria-selected="activeTab === 'roles'" @click="switchAccountsTab('roles')">
        <IconShieldCheck :size="16" aria-hidden="true" />
        <span>{{ t("accountsPage.tabSalesRoles") }}</span>
      </button>
    </div>
  </div>

  <p v-if="busy" class="intro model-feedback" role="status">{{ busy }}</p>
  <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
  <p v-if="feedback" class="feedback" role="status">{{ feedback }}</p>

  <!-- 1. 员工账号管理 -->
  <template v-if="activeTab === 'accounts'">
    <div class="b2-panel model-current">
      <div>
        <span class="muted">{{ t("accountsPage.overviewLabel") }}</span>
        <h2>{{ t("accountsPage.overviewCount", { total: accounts.length }) }}</h2>
        <p class="intro">{{ t("accountsPage.overviewBreakdown", { admins: adminCount, staff: staffCount }) }}</p>
      </div>
      <button class="primary-button" type="button" :disabled="!!busy" @click="openCreate">
        <IconUserPlus :size="16" aria-hidden="true" /> {{ t("accountsPage.createAccountBtn") }}
      </button>
    </div>

    <div v-if="issuedCredential" class="b2-panel credential-callout" role="status">
      <div class="section-heading">
        <strong>{{ issuedCredential.title }}</strong>
        <div class="b2-actions">
          <button class="text-button" type="button" @click="copyCredential">
            <IconCopy :size="15" aria-hidden="true" /> {{ copied ? bi("已复制", "Copied") : bi("复制凭据", "Copy") }}
          </button>
          <button class="text-button" type="button" @click="issuedCredential = null">{{ t("common.close") }}</button>
        </div>
      </div>
      <p class="muted">{{ issuedCredential.note }}</p>
      <div class="credential-box">
        <span>{{ bi("账号", "User") }}：<code>{{ issuedCredential.username }}</code></span>
        <span>{{ bi("密码", "Pass") }}：<code>{{ issuedCredential.password }}</code></span>
      </div>
    </div>

    <form v-if="createOpen" class="b2-panel model-editor" :aria-label="t('accountsPage.createAccountBtn')"
      @submit.prevent="submitCreate">
      <h2>{{ t("accountsPage.createAccountBtn") }}</h2>
      <div class="accounts-fields">
        <label class="form-field">
          <span>{{ bi("登录账号", "Username") }}</span>
          <input
            v-model.trim="createForm.username"
            name="new-username"
            maxlength="64"
            required
            :disabled="!!busy"
            :placeholder="bi('例如 sales-zhangsan（2–64 位字母数字开头）', 'e.g. sales-alex (2–64 chars)')"
          />
        </label>
        <label class="form-field">
          <span>{{ bi("系统基础角色", "Base Account Type") }}</span>
          <select v-model="createForm.role" name="new-role" :disabled="!!busy">
            <option value="sales">{{ bi("销售人员（sales · 从销售端登录）", "Sales (sales · Sales Portal)") }}</option>
            <option value="admin">{{ bi("管理员（admin · 从管理端登录）", "Admin (admin · Admin Portal)") }}</option>
            <option value="catalog_viewer">{{ bi("资料查阅员（catalog_viewer · 只读）", "Catalog Viewer (read-only)") }}</option>
          </select>
        </label>
        <label class="form-field accounts-password-field">
          <span>{{ bi("初始密码（8–256 位）", "Initial Password (8–256 chars)") }}</span>
          <div class="password-input-row">
            <input
              v-model="createForm.password"
              name="new-password"
              :type="showCreatePassword ? 'text' : 'password'"
              minlength="8"
              maxlength="256"
              required
              autocomplete="new-password"
              :disabled="!!busy"
              :placeholder="bi('至少 8 位字符', 'At least 8 chars')"
            />
            <button class="text-button" type="button" :disabled="!!busy" @click="showCreatePassword = !showCreatePassword">
              {{ showCreatePassword ? bi("隐藏", "Hide") : bi("显示", "Show") }}
            </button>
            <button
              class="text-button"
              type="button"
              :disabled="!!busy"
              @click="createForm.password = generateStrongPassword()"
            >
              {{ bi("随机生成", "Generate") }}
            </button>
          </div>
        </label>
      </div>
      <div v-if="salesRoles.length && createForm.role !== 'admin'" class="role-checkbox-group">
        <span class="role-checkbox-title">{{ t("accountsPage.assignRolesLabel") }}</span>
        <div class="role-checkbox-grid">
          <label v-for="sr in salesRoles" :key="sr.role_key" class="b2-checkbox">
            <input v-model="createForm.sales_roles" type="checkbox" :value="sr.role_key" :disabled="!!busy" />
            <span>{{ locale === "en-US" ? sr.name_en : sr.name_zh }} (<code>{{ sr.role_key }}</code>)</span>
          </label>
        </div>
      </div>
      <div class="b2-actions">
        <button class="primary-button" type="submit" :disabled="!!busy">
          <IconPlus :size="15" aria-hidden="true" /> {{ bi("创建账号", "Create Account") }}
        </button>
        <button class="text-button" type="button" :disabled="!!busy" @click="cancelCreate">{{ t("common.cancel") }}</button>
      </div>
    </form>

    <section class="b2-panel" :aria-label="t('accountsPage.listTitle')">
      <div class="section-heading">
        <h2>{{ t("accountsPage.listTitle") }}</h2>
        <div class="b2-actions">
          <input
            v-model.trim="filterText"
            class="accounts-search-input"
            type="search"
            :aria-label="t('accountsPage.searchPlaceholder')"
            :placeholder="t('accountsPage.searchPlaceholder')"
            :disabled="loading"
          />
          <button class="text-button" type="button" :disabled="!!busy" @click="run(t('common.refreshing'), reloadAll)">
            <IconRefresh :size="15" aria-hidden="true" /> {{ t("common.refresh") }}
          </button>
        </div>
      </div>

      <p v-if="!loading && !filteredAccounts.length" class="intro">{{ t("accountsPage.emptyMatch") }}</p>

      <ul v-if="filteredAccounts.length" class="workspace-list">
        <li v-for="item in filteredAccounts" :key="item.user_id" class="workspace-row model-row">
          <div class="section-heading">
            <div class="workspace-row-title">
              <IconUsers :size="17" :stroke="1.7" aria-hidden="true" />
              <strong>{{ item.username }}</strong>
              <span class="outcome" :class="item.can_manage_workspace ? 'pass' : 'unknown'">
                {{ item.can_manage_workspace ? t("topbar.adminBadge") : accountRoleLabels[item.role] }}
              </span>
              <span v-for="rk in item.sales_roles" :key="rk" class="outcome pass">
                {{ formatSalesRoleName(rk) }}
              </span>
              <span v-if="item.disabled" class="outcome fail">{{ bi("已停用", "Disabled") }}</span>
              <span v-if="item.is_current_user" class="outcome pass">{{ bi("当前登录", "You") }}</span>
              <span class="outcome unknown">{{ item.auth_type === "oidc" ? "OIDC" : bi("本地密码", "Password") }}</span>
            </div>
            <div class="b2-actions">
              <label v-if="!item.is_current_user" class="account-inline-role-row">
                <span class="muted">{{ bi("基础角色", "Role") }}</span>
                <select
                  class="account-inline-select"
                  :aria-label="bi('基础角色', 'Base Role') + ' ' + item.username"
                  :value="inlineRoleDrafts[item.user_id] ?? item.role"
                  :disabled="!!busy"
                  @change="setInlineRoleDraft(item.user_id, ($event.target as HTMLSelectElement).value as AccountRole)"
                >
                  <option value="sales">{{ accountRoleLabels.sales }}</option>
                  <option value="catalog_viewer">{{ accountRoleLabels.catalog_viewer }}</option>
                  <option value="admin">{{ accountRoleLabels.admin }}</option>
                </select>
                <button
                  v-if="(inlineRoleDrafts[item.user_id] ?? item.role) !== item.role"
                  class="text-button"
                  type="button"
                  :disabled="!!busy"
                  @click="saveAccountRole(item)"
                >
                  {{ bi("保存角色", "Save Role") }}
                </button>
              </label>
              <button
                v-if="!item.can_manage_workspace"
                class="text-button"
                type="button"
                :disabled="!!busy"
                @click="toggleAssignRoles(item)"
              >
                <IconShieldCheck :size="15" aria-hidden="true" /> {{ bi("分配角色", "Assign Roles") }}
              </button>
              <button
                class="text-button"
                type="button"
                :disabled="!!busy || item.auth_type === 'oidc'"
                :title="item.auth_type === 'oidc' ? bi('OIDC 外部认证账号不可在本地重置密码', 'Managed by OIDC') : t('accountsPage.resetPasswordBtn')"
                @click="openReset(item)"
              >
                <IconKey :size="15" aria-hidden="true" /> {{ t("accountsPage.resetPasswordBtn") }}
              </button>
              <button
                v-if="!item.is_current_user"
                class="text-button"
                type="button"
                :disabled="!!busy"
                @click="toggleAccountDisabled(item)"
              >
                <IconLockOpen v-if="item.disabled" :size="15" aria-hidden="true" />
                <IconLock v-else :size="15" aria-hidden="true" />
                {{ item.disabled ? bi("启用账号", "Enable") : bi("停用账号", "Disable") }}
              </button>
              <button
                v-if="!item.is_current_user"
                class="text-button danger"
                type="button"
                :disabled="!!busy"
                @click="removeEmployeeAccount(item)"
              >
                <IconTrash :size="15" aria-hidden="true" /> {{ bi("删除", "Delete") }}
              </button>
            </div>
          </div>
          <p class="muted">
            {{ bi("账号 ID", "User ID") }}：{{ item.user_id }} ·
            {{ bi("登录入口", "Portal") }}：{{ item.can_manage_workspace ? bi("后台管理员端", "Admin Portal") : bi("销售工作台端", "Sales Portal") }}
          </p>

          <form v-if="assigningUserId === item.user_id" class="account-reset-box"
            :aria-label="t('accountsPage.assignRolesLabel')" @submit.prevent="submitAssignRoles(item)">
            <span class="role-checkbox-title">{{ t("accountsPage.assignRolesLabel") }}</span>
            <p v-if="!salesRoles.length" class="muted">{{ t("accountsPage.noRolesCreated") }}</p>
            <div v-else class="role-checkbox-grid">
              <label v-for="sr in salesRoles" :key="sr.role_key" class="b2-checkbox">
                <input v-model="assigningRoleKeys" type="checkbox" :value="sr.role_key" :disabled="!!busy" />
                <span>{{ locale === "en-US" ? sr.name_en : sr.name_zh }} (<code>{{ sr.role_key }}</code>)</span>
              </label>
            </div>
            <div class="b2-actions">
              <button class="primary-button" type="submit" :disabled="!!busy">{{ t("accountsPage.saveRolesBtn") }}</button>
              <button class="text-button" type="button" :disabled="!!busy" @click="assigningUserId = null">
                {{ t("common.cancel") }}
              </button>
            </div>
          </form>

          <form
            v-if="resetTarget?.user_id === item.user_id"
            class="account-reset-box"
            :aria-label="`${t('accountsPage.resetPasswordBtn')} ${item.username}`"
            @submit.prevent="submitReset"
          >
            <label class="form-field">
              <span>{{ bi(`为「${item.username}」设置新密码（8–256 位，保存后将强制该账号全部旧会话下线）`, `Set new password for "${item.username}" (8–256 chars; revokes active sessions)`) }}</span>
              <div class="password-input-row">
                <input
                  v-model="resetPasswordValue"
                  name="reset-password"
                  :type="showResetPassword ? 'text' : 'password'"
                  minlength="8"
                  maxlength="256"
                  required
                  autocomplete="new-password"
                  :disabled="!!busy"
                  :placeholder="bi('输入 8–256 位新密码', '8–256 characters')"
                />
                <button class="text-button" type="button" :disabled="!!busy" @click="showResetPassword = !showResetPassword">
                  {{ showResetPassword ? bi("隐藏", "Hide") : bi("显示", "Show") }}
                </button>
                <button
                  class="text-button"
                  type="button"
                  :disabled="!!busy"
                  @click="resetPasswordValue = generateStrongPassword()"
                >
                  {{ bi("随机生成", "Generate") }}
                </button>
              </div>
            </label>
            <div class="b2-actions">
              <button class="primary-button" type="submit" :disabled="!!busy">{{ bi("确认重置密码", "Confirm Reset") }}</button>
              <button class="text-button" type="button" :disabled="!!busy" @click="cancelReset">{{ t("common.cancel") }}</button>
            </div>
          </form>
        </li>
      </ul>
    </section>
  </template>

  <!-- 2. 销售角色与数据权限 -->
  <template v-else>
    <section class="b2-panel" :aria-label="t('accountsPage.rolesSectionTitle')">
      <div class="section-heading">
        <div>
          <h2>{{ t("accountsPage.rolesSectionTitle") }}</h2>
          <p class="intro">{{ t("accountsPage.rolesSectionIntro") }}</p>
        </div>
        <button class="primary-button" type="button" :disabled="!!busy" @click="openRoleEditor()">
          <IconPlus :size="16" aria-hidden="true" /> {{ t("accountsPage.createRoleBtn") }}
        </button>
      </div>

      <div class="role-presets-bar">
        <span class="muted">{{ t("accountsPage.presetTitle") }}</span>
        <button v-for="preset in rolePresets" :key="preset.role_key" type="button" class="text-button"
          :disabled="!!busy || roleDisplayMap.has(preset.role_key)" @click="applyRolePreset(preset)">
          <IconPlus :size="14" aria-hidden="true" />
          {{ locale === "en-US" ? preset.name_en : preset.name_zh }}
        </button>
      </div>

      <form v-if="roleEditorOpen" class="role-editor-box" @submit.prevent="submitRoleForm">
        <h3>{{ editingRoleKey ? bi(`编辑角色：${editingRoleKey}`, `Edit Role: ${editingRoleKey}`) : t("accountsPage.createRoleBtn") }}</h3>
        <div class="accounts-fields">
          <label class="form-field">
            <span>{{ t("accountsPage.roleKeyLabel") }}</span>
            <input v-model.trim="roleForm.role_key" name="sales-role-key" required maxlength="48"
              pattern="[a-z][a-z0-9_\-]{1,47}" :disabled="!!busy || !!editingRoleKey"
              :placeholder="bi('例如 industrial_sales（小写字母开头）', 'e.g. industrial_sales')" />
          </label>
          <label class="form-field">
            <span>{{ t("accountsPage.roleNameZhLabel") }}</span>
            <input v-model.trim="roleForm.name_zh" name="sales-role-name-zh" required maxlength="64" :disabled="!!busy"
              placeholder="例如：工控行业销售" />
          </label>
          <label class="form-field">
            <span>{{ t("accountsPage.roleNameEnLabel") }}</span>
            <input v-model.trim="roleForm.name_en" name="sales-role-name-en" required maxlength="64" :disabled="!!busy"
              placeholder="e.g. Industrial IPC Sales" />
          </label>
          <label class="form-field">
            <span>{{ t("accountsPage.roleDescLabel") }}</span>
            <input v-model.trim="roleForm.description" name="sales-role-desc" maxlength="240" :disabled="!!busy"
              :placeholder="bi('简要说明该销售角色的职责范围', 'Role scope description')" />
          </label>
          <label class="form-field">
            <span>{{ t("accountsPage.roleMaxClearanceLabel") }}</span>
            <select v-model="roleForm.max_access_level" name="sales-role-max-clearance" :disabled="!!busy">
              <option value="standard">{{ t("accountsPage.clearanceStandard") }}</option>
              <option value="internal">{{ t("accountsPage.clearanceInternal") }}</option>
              <option value="confidential">{{ t("accountsPage.clearanceConfidential") }}</option>
            </select>
          </label>
        </div>

        <div class="role-editor-split">
          <div class="role-checkbox-group">
            <span class="role-checkbox-title">{{ t("accountsPage.rolePermsLabel") }}</span>
            <div class="role-checkbox-grid">
              <label v-for="item in permFlagItems" :key="item.key" class="b2-checkbox">
                <input v-model="roleForm.permissions[item.key]" type="checkbox" :disabled="!!busy" />
                <span>{{ item.label }}</span>
              </label>
            </div>
            <div v-if="uncheckedPublicKbs.length" class="kb-unchecked-public-hint">
              <span>
                {{
                  bi(
                    `提示：以下 ${uncheckedPublicKbs.length} 个未勾选知识库当前为「全员公开可见」，未勾选时所有销售仍可默认访问：`,
                    `Note: ${uncheckedPublicKbs.length} unchecked KB(s) use "Public to Org" visibility and remain accessible by default:`,
                  )
                }}
                {{ uncheckedPublicKbs.map(kb => kb.name).join(locale === "en-US" ? ", " : "、") }}
              </span>
              <button type="button" class="text-button" :disabled="!!busy" @click="restrictUncheckedKbs">
                {{ bi("一键设为受限", "Restrict Unchecked KBs") }}
              </button>
            </div>
          </div>

          <div class="role-checkbox-group">
            <span class="role-checkbox-title">{{ t("accountsPage.roleKbsLabel") }}</span>
            <div class="role-checkbox-grid">
              <label v-for="kb in knowledgeBases" :key="kb.knowledge_base_id" class="b2-checkbox">
                <input v-model="roleForm.knowledge_base_ids" type="checkbox" :value="kb.knowledge_base_id"
                  :disabled="!!busy" />
                <span>
                  {{ kb.name }}
                  <em class="kb-policy-inline">{{ kb.access_policy === "restricted" ? t("accountsPage.kbPolicyRestricted") : t("accountsPage.kbPolicyPublic") }}</em>
                </span>
              </label>
            </div>
            <div v-if="uncheckedPublicKbs.length" class="kb-unchecked-public-hint">
              <span>
                {{
                  bi(
                    `提示：以下 ${uncheckedPublicKbs.length} 个未勾选知识库当前为「全员公开可见」，未勾选时所有销售仍可默认访问：`,
                    `Note: ${uncheckedPublicKbs.length} unchecked KB(s) use "Public to Org" visibility and remain accessible by default:`,
                  )
                }}
                {{ uncheckedPublicKbs.map(kb => kb.name).join(locale === "en-US" ? ", " : "、") }}
              </span>
              <button type="button" class="text-button" :disabled="!!busy" @click="restrictUncheckedKbs">
                {{ bi("一键设为受限", "Restrict Unchecked KBs") }}
              </button>
            </div>
          </div>
        </div>

        <div class="b2-actions">
          <button class="primary-button" type="submit" :disabled="!!busy">{{ t("common.save") }}</button>
          <button class="text-button" type="button" :disabled="!!busy" @click="roleEditorOpen = false">
            {{ t("common.cancel") }}
          </button>
        </div>
      </form>

      <p v-if="!loading && !salesRoles.length" class="intro">{{ t("accountsPage.noRolesCreated") }}</p>

      <ul v-else class="workspace-list">
        <li v-for="sr in salesRoles" :key="sr.role_key" class="workspace-row sales-role-card">
          <div class="section-heading">
            <div class="workspace-row-title">
              <IconShieldCheck :size="17" :stroke="1.8" aria-hidden="true" />
              <strong>{{ locale === "en-US" ? sr.name_en : sr.name_zh }}</strong>
              <code>{{ sr.role_key }}</code>
              <span class="outcome" :class="(sr.max_access_level ?? 'standard') === 'standard' ? 'unknown' : 'pass'">
                {{ clearanceLabel(sr.max_access_level) }}
              </span>
              <span class="outcome unknown">{{ bi(`${sr.member_count} 位成员`, `${sr.member_count} member(s)`) }}</span>
            </div>
            <div class="b2-actions">
              <button class="text-button" type="button" :disabled="!!busy" @click="openRoleEditor(sr)">
                <IconEdit :size="15" aria-hidden="true" /> {{ t("common.edit") }}
              </button>
              <button class="text-button destructive-button" type="button" :disabled="!!busy" @click="deleteRole(sr)">
                <IconTrash :size="15" aria-hidden="true" /> {{ t("common.delete") }}
              </button>
            </div>
          </div>
          <p v-if="sr.description" class="muted">{{ sr.description }}</p>
          <div class="sales-role-meta-row">
            <span class="muted">{{ t("accountsPage.roleKbsLabel") }}：</span>
            <template v-if="sr.knowledge_base_ids.length">
              <span v-for="kbId in sr.knowledge_base_ids" :key="kbId" class="outcome pass">
                {{ kbDisplayMap.get(kbId)?.name ?? kbId }}
              </span>
            </template>
            <span v-else class="muted">{{ bi("未额外指定受限知识库（仅访问全员公开库）", "No restricted KBs (public KBs only)") }}</span>
          </div>
          <div class="sales-role-meta-row">
            <span class="muted">{{ t("accountsPage.rolePermsLabel") }}：</span>
            <span v-for="item in permFlagItems" :key="item.key" class="outcome"
              :class="sr.permissions[item.key] ? 'pass' : 'unknown'">
              {{ item.label }}: {{ sr.permissions[item.key] ? t("common.enabled") : t("common.disabled") }}
            </span>
          </div>
        </li>
      </ul>
    </section>

    <section class="b2-panel" :aria-label="bi('知识库访问策略控制', 'Knowledge Base Visibility Control')">
      <div class="section-heading">
        <div>
          <h2>{{ bi("知识库访问策略（含默认库）", "Knowledge Base Access Policy") }}</h2>
          <p class="intro">{{ bi("将指定知识库设为「按角色受限」后，仅允许在上方角色中显式勾选授权的销售员工检索与访问；默认库亦可按此规则隔离。", "Restricted knowledge bases are visible only to roles explicitly granted above, including the default knowledge base.") }}</p>
        </div>
        <button class="text-button" type="button" :disabled="!!busy" @click="run(t('common.refreshing'), reloadAll)">
          <IconRefresh :size="15" aria-hidden="true" /> {{ t("common.refresh") }}
        </button>
      </div>
      <ul class="workspace-list">
        <li v-for="kb in knowledgeBases" :key="kb.knowledge_base_id" class="workspace-row kb-policy-row">
          <div class="section-heading">
            <div class="workspace-row-title">
              <IconDatabase :size="16" aria-hidden="true" />
              <strong>{{ kb.name }}</strong>
              <code>{{ kb.knowledge_base_id }}</code>
              <span class="outcome" :class="kb.access_policy === 'restricted' ? 'pass' : 'unknown'">
                {{ kb.access_policy === "restricted" ? t("accountsPage.kbPolicyRestricted") : t("accountsPage.kbPolicyPublic") }}
              </span>
            </div>
            <button class="text-button" type="button" :disabled="!!busy" @click="toggleKbPolicy(kb)">
              <IconLock v-if="kb.access_policy !== 'restricted'" :size="15" aria-hidden="true" />
              <IconLockOpen v-else :size="15" aria-hidden="true" />
              <span>{{ kb.access_policy === "restricted" ? t("accountsPage.kbToggleToPublic") : t("accountsPage.kbToggleToRestricted") }}</span>
            </button>
          </div>
        </li>
      </ul>
    </section>
  </template>
</template>
