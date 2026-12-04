<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { IconCopy, IconKey, IconPlus, IconRefresh, IconUserPlus, IconUsers } from "@tabler/icons-vue";
import { accountsApi, type EmployeeAccount } from "../api/accounts";
import type { AccountRole } from "../api/salespilot";
import { workspaceError } from "../api/ragWorkspace";

const emit = defineEmits<{ expired: []; selfReset: [] }>();

const accounts = ref<EmployeeAccount[]>([]);
const loading = ref(true);
const busy = ref("");
const error = ref("");
const feedback = ref("");
const filterText = ref("");

const createOpen = ref(false);
const createForm = ref<{ username: string; role: AccountRole; password: string }>({
  username: "",
  role: "sales",
  password: "",
});
const showCreatePassword = ref(false);

const resetTarget = ref<EmployeeAccount | null>(null);
const resetPasswordValue = ref("");
const showResetPassword = ref(false);

// 仅在内存展示一次刚创建/重置后的凭据，方便管理员复制发放，关闭或刷新即清除
const issuedCredential = ref<{ title: string; username: string; password: string; note: string } | null>(null);
const copied = ref(false);

const roleLabels: Record<AccountRole, string> = {
  admin: "管理员",
  sales: "销售人员",
  catalog_viewer: "资料查阅员",
};

const filteredAccounts = computed(() => {
  const kw = filterText.value.trim().toLowerCase();
  if (!kw) return accounts.value;
  return accounts.value.filter(
    item => item.username.toLowerCase().includes(kw) || roleLabels[item.role].includes(kw),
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

async function reload() {
  const result = await accountsApi.list();
  accounts.value = result.accounts;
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
  createForm.value = { username: "", role: "sales", password: generateStrongPassword() };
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
  void run("正在创建员工账号…", async () => {
    const created = await accountsApi.create({ username, role, password });
    await reload();
    createForm.value = { username: "", role: "sales", password: "" };
    createOpen.value = false;
    copied.value = false;
    issuedCredential.value = {
      title: `已创建员工账号「${created.username}」`,
      username: created.username,
      password,
      note: `角色：${roleLabels[created.role]}（${created.can_manage_workspace ? "请从后台管理员入口登录" : "请从销售工作台入口登录"}）`,
    };
    feedback.value = `员工账号 ${created.username} 创建成功。`;
  });
}

function openReset(item: EmployeeAccount) {
  createOpen.value = false;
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
  void run("正在重置员工密码…", async () => {
    const res = await accountsApi.resetPassword(target.user_id, newPassword);
    resetPasswordValue.value = "";
    resetTarget.value = null;
    if (res.self_reset) {
      emit("selfReset");
      return;
    }
    await reload();
    copied.value = false;
    issuedCredential.value = {
      title: `已重置「${res.username}」的登录密码`,
      username: res.username,
      password: newPassword,
      note: `已强制注销该账号 ${res.revoked_sessions} 个历史会话，需使用新密码重新登录。`,
    };
    feedback.value = `已重置 ${res.username} 的密码并注销 ${res.revoked_sessions} 个旧会话。`;
  });
}

async function copyCredential() {
  if (!issuedCredential.value) return;
  const text = `账号：${issuedCredential.value.username}\n密码：${issuedCredential.value.password}`;
  try {
    await navigator.clipboard.writeText(text);
    copied.value = true;
  } catch {
    error.value = "未能自动写入剪贴板，请手动选中复制。";
  }
}

onMounted(async () => {
  await run("正在加载员工账户列表…", reload);
  loading.value = false;
});
</script>

<template>
  <p class="intro">管理当前组织内的员工账号，支持创建新员工账号、分配角色以及重置员工登录密码（重置后旧会话立即失效）。</p>

  <div class="b2-panel model-current">
    <div>
      <span class="muted">本组织账号总览</span>
      <h2>共 {{ accounts.length }} 个账号</h2>
      <p class="intro">管理员 {{ adminCount }} 人 · 销售/查阅员 {{ staffCount }} 人</p>
    </div>
    <button class="primary-button" type="button" :disabled="!!busy" @click="openCreate">
      <IconUserPlus :size="16" aria-hidden="true" /> 新增员工账号
    </button>
  </div>

  <p v-if="busy" class="intro model-feedback" role="status">{{ busy }}</p>
  <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
  <p v-if="feedback" class="feedback" role="status">{{ feedback }}</p>

  <div v-if="issuedCredential" class="b2-panel credential-callout" role="status">
    <div class="section-heading">
      <strong>{{ issuedCredential.title }}</strong>
      <div class="b2-actions">
        <button class="text-button" type="button" @click="copyCredential">
          <IconCopy :size="15" aria-hidden="true" /> {{ copied ? "已复制" : "复制凭据" }}
        </button>
        <button class="text-button" type="button" @click="issuedCredential = null">关闭</button>
      </div>
    </div>
    <p class="muted">{{ issuedCredential.note }}</p>
    <div class="credential-box">
      <span>账号：<code>{{ issuedCredential.username }}</code></span>
      <span>密码：<code>{{ issuedCredential.password }}</code></span>
    </div>
  </div>

  <form v-if="createOpen" class="b2-panel model-editor" aria-label="新增员工账号表单" @submit.prevent="submitCreate">
    <h2>新增员工账号</h2>
    <div class="accounts-fields">
      <label class="form-field">
        <span>登录账号</span>
        <input
          v-model.trim="createForm.username"
          name="new-username"
          maxlength="64"
          required
          :disabled="!!busy"
          placeholder="例如 sales-zhangsan（2–64 位字母数字开头）"
        />
      </label>
      <label class="form-field">
        <span>账号角色</span>
        <select v-model="createForm.role" name="new-role" :disabled="!!busy">
          <option value="sales">销售人员（sales · 从销售端登录）</option>
          <option value="admin">管理员（admin · 从管理端登录）</option>
          <option value="catalog_viewer">资料查阅员（catalog_viewer · 只读）</option>
        </select>
      </label>
      <label class="form-field accounts-password-field">
        <span>初始密码（8–256 位）</span>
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
            placeholder="至少 8 位字符"
          />
          <button class="text-button" type="button" :disabled="!!busy" @click="showCreatePassword = !showCreatePassword">
            {{ showCreatePassword ? "隐藏" : "显示" }}
          </button>
          <button
            class="text-button"
            type="button"
            :disabled="!!busy"
            @click="createForm.password = generateStrongPassword()"
          >
            随机生成
          </button>
        </div>
      </label>
    </div>
    <div class="b2-actions">
      <button class="primary-button" type="submit" :disabled="!!busy">
        <IconPlus :size="15" aria-hidden="true" /> 创建账号
      </button>
      <button class="text-button" type="button" :disabled="!!busy" @click="cancelCreate">取消</button>
    </div>
  </form>

  <section class="b2-panel" aria-label="员工账号列表">
    <div class="section-heading">
      <h2>员工账户列表</h2>
      <div class="b2-actions">
        <input
          v-model.trim="filterText"
          class="accounts-search-input"
          type="search"
          aria-label="搜索员工账号"
          placeholder="筛选账号或角色…"
          :disabled="loading"
        />
        <button class="text-button" type="button" :disabled="!!busy" @click="run('正在刷新列表…', reload)">
          <IconRefresh :size="15" aria-hidden="true" /> 刷新
        </button>
      </div>
    </div>

    <p v-if="!loading && !filteredAccounts.length" class="intro">未找到匹配的员工账号。</p>

    <ul v-if="filteredAccounts.length" class="workspace-list">
      <li v-for="item in filteredAccounts" :key="item.user_id" class="workspace-row model-row">
        <div class="section-heading">
          <div class="workspace-row-title">
            <IconUsers :size="17" :stroke="1.7" aria-hidden="true" />
            <strong>{{ item.username }}</strong>
            <span class="outcome" :class="item.can_manage_workspace ? 'pass' : 'unknown'">
              {{ item.can_manage_workspace ? "管理员" : roleLabels[item.role] }}
            </span>
            <span v-if="item.is_current_user" class="outcome pass">当前登录</span>
            <span class="outcome unknown">{{ item.auth_type === "oidc" ? "OIDC" : "本地密码" }}</span>
          </div>
          <button
            class="text-button"
            type="button"
            :disabled="!!busy || item.auth_type === 'oidc'"
            :title="item.auth_type === 'oidc' ? 'OIDC 外部认证账号不可在本地重置密码' : '重置该员工登录密码'"
            @click="openReset(item)"
          >
            <IconKey :size="15" aria-hidden="true" /> 重置密码
          </button>
        </div>
        <p class="muted">
          账号 ID：{{ item.user_id }} · 登录入口：{{ item.can_manage_workspace ? "后台管理员端" : "销售工作台端" }}
        </p>

        <form
          v-if="resetTarget?.user_id === item.user_id"
          class="account-reset-box"
          :aria-label="`重置 ${item.username} 密码`"
          @submit.prevent="submitReset"
        >
          <label class="form-field">
            <span>为「{{ item.username }}」设置新密码（8–256 位，保存后将强制该账号全部旧会话下线）</span>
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
                placeholder="输入 8–256 位新密码"
              />
              <button class="text-button" type="button" :disabled="!!busy" @click="showResetPassword = !showResetPassword">
                {{ showResetPassword ? "隐藏" : "显示" }}
              </button>
              <button
                class="text-button"
                type="button"
                :disabled="!!busy"
                @click="resetPasswordValue = generateStrongPassword()"
              >
                随机生成
              </button>
            </div>
          </label>
          <div class="b2-actions">
            <button class="primary-button" type="submit" :disabled="!!busy">确认重置密码</button>
            <button class="text-button" type="button" :disabled="!!busy" @click="cancelReset">取消</button>
          </div>
        </form>
      </li>
    </ul>
  </section>
</template>
