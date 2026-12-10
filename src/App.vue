<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import {
  IconAdjustments, IconBooks, IconHistory, IconLanguage, IconLayoutSidebar,
  IconMessageCircle, IconPlugConnected, IconSchool, IconSettings, IconUsers,
} from "@tabler/icons-vue";
import { ApiError, salespilot, type CaptchaChallenge, type LoginPortal, type SessionUser } from "./api/salespilot";
import { preferencesApi, type UserPreferences } from "./api/preferences";
import { workspaceError } from "./api/ragWorkspace";
import { bi, locale, setLocale, t, type AppLocale } from "./i18n";
import LoginForm from "./components/LoginForm.vue";
import RecommendationChat from "./components/RecommendationChat.vue";
import KnowledgeLibrary from "./components/KnowledgeLibrary.vue";
import RecommendationHistory from "./components/RecommendationHistory.vue";
import ModelConfigWorkspace from "./components/ModelConfigWorkspace.vue";
import SkillManagementWorkspace from "./components/SkillManagementWorkspace.vue";
import AccountManagementWorkspace from "./components/AccountManagementWorkspace.vue";
import SalesTrainingWorkspace from "./components/SalesTrainingWorkspace.vue";
import SettingsDialog from "./components/SettingsDialog.vue";

const pages = [
  { id: "selection", titleKey: "nav.selection", icon: IconMessageCircle, adminOnly: false, permission: "selection:run" },
  { id: "library", titleKey: "nav.library", icon: IconBooks, adminOnly: false, permission: "catalog:read" },
  { id: "training", titleKey: "nav.training", icon: IconSchool, adminOnly: false, permission: "training:use" },
  { id: "history", titleKey: "nav.history", icon: IconHistory, adminOnly: false, permission: "history:read" },
  { id: "models", titleKey: "nav.models", icon: IconAdjustments, adminOnly: true, permission: "workspace:manage" },
  { id: "skills", titleKey: "nav.skills", icon: IconPlugConnected, adminOnly: true, permission: "workspace:manage" },
  { id: "accounts", titleKey: "nav.accounts", icon: IconUsers, adminOnly: true, permission: "workspace:manage" },
] as const;

type Page = typeof pages[number]["id"];
const phase = ref<"checking" | "signed_out" | "ready" | "unavailable">("checking");
const account = ref<SessionUser | null>(null);
const preferences = ref<UserPreferences>({
  locale: locale.value,
  default_knowledge_base_id: null,
  slash_hint_enabled: true,
});
const settingsOpen = ref(false);
const settingsSaving = ref(false);
const settingsError = ref("");
const settingsNotice = ref("");
const loginPortal = ref<LoginPortal>("sales");
const lockoutUntil = ref<Record<LoginPortal, number>>({ sales: 0, admin: 0 });
const captchaByPortal = ref<Record<LoginPortal, CaptchaChallenge | null>>({ sales: null, admin: null });
const captchaLoading = ref(false);
const nowMs = ref(Date.now());
let lockoutTimer: number | null = null;
const busy = ref(false);
const error = ref("");
const clearPasswordTrigger = ref(0);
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
function hasPermission(perm: string): boolean {
  const user = account.value;
  if (!user) return false;
  if (user.can_manage_workspace) return true;
  if (!user.permissions || !user.permissions.length) return true;
  return user.permissions.includes(perm);
}

const canDownloadManuals = computed(() => hasPermission("manual:download"));
const canExportReports = computed(() => hasPermission("report:read"));
const visiblePages = computed(() =>
  pages
    .filter(item => {
      if (item.adminOnly) return Boolean(account.value?.can_manage_workspace);
      return !account.value || hasPermission(item.permission);
    })
    .map(item => ({ ...item, title: t(item.titleKey) })),
);
const title = computed(() => visiblePages.value.find(item => item.id === page.value)?.title ?? "");
const unauthenticatedTitle = computed(() =>
  loginPortal.value === "admin" ? t("auth.adminPortalTitle") : t("auth.salesPortalTitle"),
);

watch([locale, page, account, loginPortal], () => {
  const pageTitle = account.value ? title.value : unauthenticatedTitle.value;
  document.title = pageTitle ? `${pageTitle} · ${t("common.brand")}` : t("common.brand");
}, { immediate: true });
const accountRoleBadge = computed(() => {
  if (!account.value) return "";
  if (account.value.can_manage_workspace) return t("topbar.adminBadge");
  return account.value.role === "catalog_viewer" ? t("topbar.viewerBadge") : t("topbar.salesBadge");
});

function syncPage() {
  const hash = window.location.hash.slice(1);
  if (!account.value) {
    if (hash === "admin-login") loginPortal.value = "admin";
    else if (hash === "login" || !hash) loginPortal.value = "sales";
  }
  const library = /^library(?:\/([A-Za-z0-9][A-Za-z0-9._-]{0,127}))?$/.exec(hash);
  let candidate: Page = "selection";
  if (library || hash === "knowledge") {
    candidate = "library";
    knowledgeBaseId.value = library?.[1] ?? null;
  } else if (hash === "training") {
    candidate = "training";
  } else if (hash === "history") {
    candidate = "history";
  } else if (hash === "models" && (!account.value || account.value.can_manage_workspace)) {
    candidate = "models";
  } else if (hash === "skills" && (!account.value || account.value.can_manage_workspace)) {
    candidate = "skills";
  } else if (hash === "accounts" && (!account.value || account.value.can_manage_workspace)) {
    candidate = "accounts";
  } else {
    candidate = "selection";
    conversationId.value = /^selection\/([A-Za-z0-9][A-Za-z0-9._-]{0,127})$/.exec(hash)?.[1] ?? null;
  }
  if (account.value && !visiblePages.value.some(item => item.id === candidate)) {
    candidate = visiblePages.value[0]?.id ?? "library";
  }
  page.value = candidate;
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

async function loadUserPreferences() {
  try {
    const loaded = await preferencesApi.get();
    preferences.value = loaded;
    setLocale(loaded.locale);
  } catch {
    preferences.value = { ...preferences.value, locale: locale.value };
  }
}

async function savePreferences(next: UserPreferences) {
  settingsSaving.value = true;
  settingsError.value = "";
  settingsNotice.value = "";
  try {
    const saved = await preferencesApi.update(next);
    preferences.value = saved;
    setLocale(saved.locale);
    settingsNotice.value = t("settings.savedNotice");
    settingsOpen.value = false;
  } catch (failure) {
    settingsError.value = workspaceError(failure, () => signedOut());
  } finally {
    settingsSaving.value = false;
  }
}

function toggleGuestLocale() {
  const next: AppLocale = locale.value === "zh-CN" ? "en-US" : "zh-CN";
  setLocale(next);
  preferences.value = { ...preferences.value, locale: next };
}

function openSettings() {
  settingsError.value = "";
  settingsNotice.value = "";
  settingsOpen.value = true;
}

async function enterWorkspace() {
  phase.value = "checking";
  error.value = "";
  try {
    account.value = await salespilot.session();
    await loadUserPreferences();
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
    await loadUserPreferences();
    if (portal === "admin" && signedIn.can_manage_workspace) {
      page.value = "accounts";
      window.location.hash = "accounts";
    } else {
      const target = hasPermission("selection:run") ? "selection" : (visiblePages.value[0]?.id ?? "library");
      page.value = target;
      window.location.hash = target === "selection" ? selectionHash() : target;
    }
    phase.value = "ready";
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 429) {
      clearPasswordTrigger.value += 1;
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
      && failure.status === 403
      && failure.code === "sales_portal_forbidden_for_admin"
    ) {
      loginPortal.value = "admin";
      window.location.hash = "admin-login";
    } else if (
      failure instanceof ApiError
      && failure.status === 403
      && failure.code === "admin_portal_required"
    ) {
      loginPortal.value = "sales";
      window.location.hash = "login";
    } else if (
      failure instanceof ApiError
      && (failure.captchaRequired || captchaByPortal.value[portal] !== null)
    ) {
      clearPasswordTrigger.value += 1;
      void loadCaptcha(portal);
    } else {
      clearPasswordTrigger.value += 1;
    }
    error.value = workspaceError(failure, () => signedOut(loginPortal.value));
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
  void logout(t("auth.resetSelfLogout"));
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
          :aria-label="t('nav.toggleSidebar')" @click="sidebarVisible = !sidebarVisible">
          <IconLayoutSidebar :size="18" :stroke="2" aria-hidden="true" />
        </button>
        <span>{{ t("common.brand") }}</span>
      </div>
      <div v-if="account" class="header-actions">
        <span class="account-label">{{ account.username }}</span>
        <span class="outcome" :class="account.can_manage_workspace ? 'pass' : 'unknown'">
          {{ accountRoleBadge }}
        </span>
        <span class="header-divider" aria-hidden="true"></span>
        <button class="text-button settings-trigger-btn" type="button" :disabled="busy"
          :aria-label="t('topbar.settings')" @click="openSettings">
          <IconSettings :size="15" aria-hidden="true" />
          <span class="settings-trigger-text">{{ t("topbar.settings") }}</span>
        </button>
        <button class="text-button logout-button" type="button" :disabled="busy" @click="logout()">
          {{ t("topbar.logout") }}
        </button>
      </div>
      <div v-else class="header-actions">
        <button class="text-button lang-switch-btn" type="button"
          :aria-label="t('topbar.langSwitchAria')" @click="toggleGuestLocale">
          <IconLanguage :size="15" aria-hidden="true" />
          <span>{{ t("topbar.langShort") }}</span>
        </button>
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
      <nav v-if="account" v-show="sidebarVisible" id="workspace-nav" class="sidebar" :aria-label="t('nav.workspaceLabel')">
        <p class="nav-label">{{ t("nav.workspaceLabel") }}</p>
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
        <p v-if="phase === 'checking'" class="intro" role="status">{{ t("topbar.checkingSession") }}</p>
        <button v-else-if="phase === 'unavailable'" type="button"
          class="text-button retry-button" @click="enterWorkspace">{{ t("topbar.retryConnection") }}</button>
        <LoginForm
          v-else-if="phase === 'signed_out'"
          :busy="busy"
          :portal="loginPortal"
          :lockout-seconds="currentLockoutSeconds"
          :captcha="captchaByPortal[loginPortal]"
          :captcha-loading="captchaLoading"
          :clear-password-trigger="clearPasswordTrigger"
          @login="login"
          @switch-portal="switchLoginPortal"
          @refresh-captcha="loadCaptcha"
        />
        <template v-else-if="account">
          <RecommendationChat v-if="hasPermission('selection:run')" v-show="page === 'selection'"
            :visible="page === 'selection'"
            :account-scope="JSON.stringify([account.org_id, account.user_id])"
            :conversation-id="conversationId"
            :preferred-base-id="preferences.default_knowledge_base_id"
            :slash-hint-enabled="preferences.slash_hint_enabled"
            :can-download-manuals="canDownloadManuals"
            :can-export-reports="canExportReports"
            @select-conversation="selectConversation" @expired="signedOut" />
          <KnowledgeLibrary v-if="page === 'library'" :base-id="knowledgeBaseId"
            :account-scope="JSON.stringify([account.org_id, account.user_id])"
            :can-manage="account.can_manage_workspace"
            :can-download-manuals="canDownloadManuals" @expired="signedOut" />
          <SalesTrainingWorkspace v-if="page === 'training' && hasPermission('training:use')"
            :account-scope="JSON.stringify([account.org_id, account.user_id])"
            :can-manage="account.can_manage_workspace"
            :can-download-manuals="canDownloadManuals" @expired="signedOut" />
          <RecommendationHistory v-if="page === 'history' && hasPermission('history:read')"
            :can-download-manuals="canDownloadManuals"
            :can-export-reports="canExportReports"
            @expired="signedOut" />
          <ModelConfigWorkspace v-if="page === 'models' && account.can_manage_workspace" @expired="signedOut" />
          <SkillManagementWorkspace v-if="page === 'skills' && account.can_manage_workspace" @expired="signedOut" />
          <AccountManagementWorkspace
            v-if="page === 'accounts' && account.can_manage_workspace"
            @expired="signedOut"
            @self-reset="handleSelfPasswordReset"
          />
          <SettingsDialog
            :open="settingsOpen"
            :account="account"
            :preferences="preferences"
            :saving="settingsSaving"
            :save-error="settingsError"
            :saved-notice="settingsNotice"
            @close="settingsOpen = false"
            @save="savePreferences"
          />
        </template>
      </main>
    </div>
  </div>
</template>
