<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import {
  IconAdjustments, IconBooks, IconHistory, IconLayoutSidebar, IconMessageCircle, IconSchool, IconUsers,
} from "@tabler/icons-vue";
import { ApiError, salespilot, type CaptchaChallenge, type LoginPortal, type SessionUser } from "./api/salespilot";
import { workspaceError } from "./api/ragWorkspace";
import LoginForm from "./components/LoginForm.vue";
import RecommendationChat from "./components/RecommendationChat.vue";
import KnowledgeLibrary from "./components/KnowledgeLibrary.vue";
import RecommendationHistory from "./components/RecommendationHistory.vue";
import ModelConfigWorkspace from "./components/ModelConfigWorkspace.vue";
import AccountManagementWorkspace from "./components/AccountManagementWorkspace.vue";
import SalesTrainingWorkspace from "./components/SalesTrainingWorkspace.vue";

const pages = [
  { id: "selection", title: "智能产品选型", icon: IconMessageCircle, adminOnly: false },
  { id: "library", title: "资料库", icon: IconBooks, adminOnly: false },
  { id: "training", title: "培训与陪练", icon: IconSchool, adminOnly: false },
  { id: "history", title: "产品推荐历史记录", icon: IconHistory, adminOnly: false },
  { id: "models", title: "模型 API 配置", icon: IconAdjustments, adminOnly: true },
  { id: "accounts", title: "账户管理", icon: IconUsers, adminOnly: true },
] as const;

type Page = typeof pages[number]["id"];
const phase = ref<"checking" | "signed_out" | "ready" | "unavailable">("checking");
const account = ref<SessionUser | null>(null);
const loginPortal = ref<LoginPortal>("sales");
const lockoutUntil = ref<Record<LoginPortal, number>>({ sales: 0, admin: 0 });
const captchaByPortal = ref<Record<LoginPortal, CaptchaChallenge | null>>({ sales: null, admin: null });
const captchaLoading = ref(false);
const nowMs = ref(Date.now());
let lockoutTimer: number | null = null;
const busy = ref(false);
const error = ref("");
const sidebarVisible = ref(true);
const isNarrowViewport = ref(false);
let narrowMediaQuery: MediaQueryList | null = null;
const page = ref<Page>("selection");
const conversationId = ref<string | null>(null);
const knowledgeBaseId = ref<string | null>(null);
const currentLockoutSeconds = computed(() => {
  const remainingMs = lockoutUntil.value[loginPortal.value] - nowMs.value;
  return remainingMs > 0 ? Math.ceil(remainingMs / 1000) : 0;
});

function refreshLockoutTimer() {
  nowMs.value = Date.now();
  const active =
    lockoutUntil.value.sales > nowMs.value || lockoutUntil.value.admin > nowMs.value;
  if (active && lockoutTimer === null) {
    lockoutTimer = window.setInterval(() => {
      nowMs.value = Date.now();
      if (
        lockoutUntil.value.sales <= nowMs.value
        && lockoutUntil.value.admin <= nowMs.value
        && lockoutTimer !== null
      ) {
        window.clearInterval(lockoutTimer);
        lockoutTimer = null;
      }
    }, 1000);
  } else if (!active && lockoutTimer !== null) {
    window.clearInterval(lockoutTimer);
    lockoutTimer = null;
  }
}
const visiblePages = computed(() =>
  pages.filter(item => !item.adminOnly || account.value?.can_manage_workspace),
);
const title = computed(() => pages.find(item => item.id === page.value)?.title);
const unauthenticatedTitle = computed(() =>
  loginPortal.value === "admin" ? "后台管理员登录" : "销售工作台登录",
);

function syncPage() {
  const hash = window.location.hash.slice(1);
  if (!account.value) {
    if (hash === "admin-login") loginPortal.value = "admin";
    else if (hash === "login" || !hash) loginPortal.value = "sales";
  }
  const library = /^library(?:\/([A-Za-z0-9][A-Za-z0-9._-]{0,127}))?$/.exec(hash);
  if (library || hash === "knowledge") {
    page.value = "library";
    knowledgeBaseId.value = library?.[1] ?? null;
  } else if (hash === "training") {
    page.value = "training";
  } else if (hash === "history") {
    page.value = "history";
  } else if (hash === "models" && (!account.value || account.value.can_manage_workspace)) {
    page.value = "models";
  } else if (hash === "accounts" && (!account.value || account.value.can_manage_workspace)) {
    page.value = "accounts";
  } else {
    page.value = "selection";
    conversationId.value = /^selection\/([A-Za-z0-9][A-Za-z0-9._-]{0,127})$/.exec(hash)?.[1] ?? null;
  }
}

function selectionHash() {
  return conversationId.value ? "#selection/" + conversationId.value : "#selection";
}

function selectConversation(id: string | null) {
  conversationId.value = id;
  if (page.value === "selection") window.history.replaceState(window.history.state, "", selectionHash());
}

function navigate(target: Page) {
  page.value = target;
  window.location.hash = target === "selection" ? selectionHash() : target;
  if (isNarrowViewport.value) {
    sidebarVisible.value = false;
  }
}

function switchLoginPortal(next: LoginPortal) {
  loginPortal.value = next;
  error.value = "";
  window.location.hash = next === "admin" ? "admin-login" : "login";
}

function signedOut(targetPortal?: LoginPortal) {
  const wasAdmin = Boolean(account.value?.can_manage_workspace);
  const nextPortal = targetPortal ?? (wasAdmin ? "admin" : loginPortal.value);
  selectConversation(null);
  account.value = null;
  loginPortal.value = nextPortal;
  phase.value = "signed_out";
  window.location.hash = nextPortal === "admin" ? "admin-login" : "login";
}

async function enterWorkspace() {
  phase.value = "checking";
  error.value = "";
  try {
    account.value = await salespilot.session();
    syncPage();
    phase.value = "ready";
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 401) {
      selectConversation(null);
      account.value = null;
      syncPage();
      phase.value = "signed_out";
    } else {
      error.value = workspaceError(failure, () => signedOut());
      phase.value = "unavailable";
    }
  }
}

async function loadCaptcha(portal: LoginPortal) {
  captchaLoading.value = true;
  try {
    const challenge = await salespilot.fetchCaptcha(portal);
    captchaByPortal.value = { ...captchaByPortal.value, [portal]: challenge };
  } catch (failure) {
    if (!error.value) {
      error.value = workspaceError(failure, () => signedOut(portal));
    }
  } finally {
    captchaLoading.value = false;
  }
}

async function login(
  username: string,
  password: string,
  portal: LoginPortal,
  captcha?: { id: string; answer: string },
) {
  busy.value = true;
  error.value = "";
  try {
    const signedIn = await salespilot.login(username, password, portal, captcha);
    lockoutUntil.value = { ...lockoutUntil.value, [portal]: 0 };
    captchaByPortal.value = { ...captchaByPortal.value, [portal]: null };
    refreshLockoutTimer();
    account.value = signedIn;
    if (portal === "admin" && signedIn.can_manage_workspace) {
      page.value = "accounts";
      window.location.hash = "accounts";
    } else {
      page.value = "selection";
      window.location.hash = selectionHash();
    }
    phase.value = "ready";
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 429) {
      const seconds = failure.retryAfter && failure.retryAfter > 0 ? failure.retryAfter : 60;
      const until = Date.now() + seconds * 1000;
      captchaByPortal.value = { ...captchaByPortal.value, [portal]: null };
      if (failure.code === "login_rate_limited") {
        lockoutUntil.value = { sales: until, admin: until };
      } else {
        lockoutUntil.value = { ...lockoutUntil.value, [portal]: until };
      }
      refreshLockoutTimer();
    } else if (
      failure instanceof ApiError
      && (failure.captchaRequired || captchaByPortal.value[portal] !== null)
    ) {
      void loadCaptcha(portal);
    }
    error.value = workspaceError(failure, () => signedOut(portal));
  } finally {
    busy.value = false;
  }
}

async function logout(message = "") {
  const targetPortal: LoginPortal = account.value?.can_manage_workspace ? "admin" : "sales";
  busy.value = true;
  error.value = "";
  try {
    await salespilot.logout();
    signedOut(targetPortal);
    if (message) error.value = message;
  } catch (failure) {
    error.value = workspaceError(failure, () => signedOut(targetPortal));
  } finally {
    busy.value = false;
  }
}

function handleSelfPasswordReset() {
  void logout("已重置当前管理员密码，请使用新密码重新登录。");
}

function applyViewportSidebar(matches: boolean) {
  isNarrowViewport.value = matches;
  sidebarVisible.value = !matches;
}

function onViewportMediaChange(event: MediaQueryListEvent) {
  applyViewportSidebar(event.matches);
}

onMounted(() => {
  if (typeof window.matchMedia === "function") {
    narrowMediaQuery = window.matchMedia("(max-width: 1024px)");
    applyViewportSidebar(narrowMediaQuery.matches);
    narrowMediaQuery.addEventListener("change", onViewportMediaChange);
  }
  syncPage();
  window.addEventListener("hashchange", syncPage);
  void enterWorkspace();
});
onBeforeUnmount(() => {
  if (narrowMediaQuery) {
    narrowMediaQuery.removeEventListener("change", onViewportMediaChange);
    narrowMediaQuery = null;
  }
  window.removeEventListener("hashchange", syncPage);
  if (lockoutTimer !== null) {
    window.clearInterval(lockoutTimer);
    lockoutTimer = null;
  }
});
</script>

<template>
  <div class="app-frame" :class="{ 'selection-frame': account && page === 'selection' }">
    <header class="topbar">
      <div class="brand">
        <button v-if="account" class="icon-button" type="button"
          :aria-expanded="sidebarVisible" aria-controls="workspace-nav"
          aria-label="切换工作区侧栏" @click="sidebarVisible = !sidebarVisible">
          <IconLayoutSidebar :size="18" :stroke="2" aria-hidden="true" />
        </button>
        <span>SalesPilot AI</span>
      </div>
      <div v-if="account" class="header-actions">
        <span class="account-label">{{ account.username }}</span>
        <span class="outcome" :class="account.can_manage_workspace ? 'pass' : 'unknown'">
          {{ account.can_manage_workspace ? "管理员" : "销售" }}
        </span>
        <span class="header-divider" aria-hidden="true"></span>
        <button class="text-button logout-button" type="button" :disabled="busy" @click="logout()">退出登录</button>
      </div>
    </header>

    <div
      class="workspace"
      :class="{
        'sidebar-hidden': !account || !sidebarVisible,
        'is-narrow-drawer': Boolean(account) && isNarrowViewport,
        'auth-workspace': !account,
      }"
    >
      <div
        v-if="account && isNarrowViewport && sidebarVisible"
        class="sidebar-backdrop"
        aria-hidden="true"
        @click="sidebarVisible = false"
      ></div>
      <nav v-if="account" v-show="sidebarVisible" id="workspace-nav" class="sidebar" aria-label="工作空间">
        <p class="nav-label">工作空间</p>
        <button v-for="item in visiblePages" :key="item.id"
          class="nav-item" :class="{ selected: page === item.id }" type="button"
          :aria-current="page === item.id ? 'page' : undefined" @click="navigate(item.id)">
          <component :is="item.icon" :size="17" :stroke="2" aria-hidden="true" />
          {{ item.title }}
        </button>
      </nav>

      <main class="main" aria-labelledby="workspace-title">
        <h1 id="workspace-title" :class="{ 'visually-hidden': account }">{{ account ? title : unauthenticatedTitle }}</h1>
        <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
        <p v-if="phase === 'checking'" class="intro" role="status">正在检查会话…</p>
        <button v-else-if="phase === 'unavailable'" type="button"
          class="text-button retry-button" @click="enterWorkspace">重试连接</button>
        <LoginForm
          v-else-if="phase === 'signed_out'"
          :busy="busy"
          :portal="loginPortal"
          :lockout-seconds="currentLockoutSeconds"
          :captcha="captchaByPortal[loginPortal]"
          :captcha-loading="captchaLoading"
          @login="login"
          @switch-portal="switchLoginPortal"
          @refresh-captcha="loadCaptcha"
        />
        <template v-else-if="account">
          <RecommendationChat v-show="page === 'selection'" :visible="page === 'selection'"
            :account-scope="JSON.stringify([account.org_id, account.user_id])"
            :conversation-id="conversationId" @select-conversation="selectConversation" @expired="signedOut" />
          <KnowledgeLibrary v-if="page === 'library'" :base-id="knowledgeBaseId"
            :account-scope="JSON.stringify([account.org_id, account.user_id])"
            :can-manage="account.can_manage_workspace" @expired="signedOut" />
          <SalesTrainingWorkspace v-if="page === 'training'"
            :account-scope="JSON.stringify([account.org_id, account.user_id])"
            :can-manage="account.can_manage_workspace" @expired="signedOut" />
          <RecommendationHistory v-if="page === 'history'" @expired="signedOut" />
          <ModelConfigWorkspace v-if="page === 'models' && account.can_manage_workspace" @expired="signedOut" />
          <AccountManagementWorkspace
            v-if="page === 'accounts' && account.can_manage_workspace"
            @expired="signedOut"
            @self-reset="handleSelfPasswordReset"
          />
        </template>
      </main>
    </div>
  </div>
</template>
