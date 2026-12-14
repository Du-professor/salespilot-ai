<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { IconCheck, IconCopy, IconKey, IconLanguage, IconSettings, IconShieldCheck, IconTrash, IconX } from "@tabler/icons-vue";
import { apiTokensApi, type ApiTokenCreatedView, type ApiTokenView } from "../api/apiTokens";
import { ragWorkspace, type KnowledgeBase } from "../api/ragWorkspace";
import type { SessionUser } from "../api/salespilot";
import type { UserPreferences } from "../api/preferences";
import { t, type AppLocale } from "../i18n";
import type { DocumentAccessLevel } from "../api/salespilot";

const props = defineProps<{
  open: boolean;
  account: SessionUser;
  preferences: UserPreferences;
  saving: boolean;
  saveError: string;
  savedNotice: string;
}>();

const emit = defineEmits<{
  close: [];
  save: [payload: UserPreferences];
}>();

const dialogRef = ref<HTMLDialogElement | null>(null);
const bases = ref<KnowledgeBase[]>([]);
const draftLocale = ref<AppLocale>(props.preferences.locale);
const draftDefaultKb = ref<string>(props.preferences.default_knowledge_base_id ?? "");
const draftSlashHint = ref<boolean>(props.preferences.slash_hint_enabled);

const tokenList = ref<ApiTokenView[]>([]);
const tokenLoading = ref(false);
const tokenCreating = ref(false);
const tokenError = ref("");
const newTokenName = ref("");
const newTokenDays = ref<string>("90");
const justCreatedToken = ref<ApiTokenCreatedView | null>(null);
const copiedToken = ref(false);

const roleBadges = computed(() => props.account.sales_roles ?? []);
const permList = computed(() => props.account.permissions ?? []);
const maxAccessLevel = computed<DocumentAccessLevel>(() => props.account.max_access_level ?? "standard");

function clearanceLabel(level: DocumentAccessLevel): string {
  if (level === "confidential") return t("libraryAcl.clearanceConfidential");
  if (level === "internal") return t("libraryAcl.clearanceInternal");
  return t("libraryAcl.clearanceStandard");
}

async function loadBases() {
  try {
    const list = await ragWorkspace.knowledgeBases();
    bases.value = list ?? [];
  } catch {
    bases.value = [];
  }
}

async function loadTokens() {
  tokenLoading.value = true;
  tokenError.value = "";
  try {
    tokenList.value = await apiTokensApi.list();
  } catch (err) {
    tokenError.value = err instanceof Error ? err.message : t("common.requestFailed");
  } finally {
    tokenLoading.value = false;
  }
}

async function createToken() {
  const clean = newTokenName.value.trim();
  if (!clean || tokenCreating.value) return;
  tokenCreating.value = true;
  tokenError.value = "";
  copiedToken.value = false;
  try {
    const parsedDays = newTokenDays.value === "never" ? null : Number.parseInt(newTokenDays.value, 10);
    const created = await apiTokensApi.create({
      name: clean,
      expires_in_days: Number.isFinite(parsedDays) ? parsedDays : null,
    });
    justCreatedToken.value = created;
    newTokenName.value = "";
    await loadTokens();
  } catch (err) {
    tokenError.value = err instanceof Error ? err.message : t("common.requestFailed");
  } finally {
    tokenCreating.value = false;
  }
}

async function copyCreatedToken() {
  const secret = justCreatedToken.value?.token;
  if (!secret) return;
  try {
    await navigator.clipboard.writeText(secret);
    copiedToken.value = true;
  } catch {
    copiedToken.value = false;
  }
}

async function revokeToken(tokenId: string) {
  tokenError.value = "";
  try {
    await apiTokensApi.revoke(tokenId);
    if (justCreatedToken.value?.token_id === tokenId) {
      justCreatedToken.value = null;
    }
    await loadTokens();
  } catch (err) {
    tokenError.value = err instanceof Error ? err.message : t("common.requestFailed");
  }
}

function formatTokenDate(iso: string | null): string {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleDateString();
}

watch(
  () => props.open,
  async isOpen => {
    if (isOpen) {
      draftLocale.value = props.preferences.locale;
      draftDefaultKb.value = props.preferences.default_knowledge_base_id ?? "";
      draftSlashHint.value = props.preferences.slash_hint_enabled;
      justCreatedToken.value = null;
      copiedToken.value = false;
      tokenError.value = "";
      void loadBases();
      void loadTokens();
      await nextTick();
      const el = dialogRef.value;
      if (el && !el.open) el.showModal();
    } else if (dialogRef.value?.open) {
      dialogRef.value.close();
    }
  },
);

function selectLocale(next: AppLocale) {
  draftLocale.value = next;
  emit("save", {
    locale: next,
    default_knowledge_base_id: draftDefaultKb.value || null,
    slash_hint_enabled: draftSlashHint.value,
  });
}

function submit() {
  emit("save", {
    locale: draftLocale.value,
    default_knowledge_base_id: draftDefaultKb.value || null,
    slash_hint_enabled: draftSlashHint.value,
  });
}

function onBackdropClick(event: MouseEvent) {
  if (event.target === dialogRef.value) emit("close");
}

function permissionLabel(perm: string): string {
  const map: Record<string, string> = {
    "workspace:manage": t("permissions.workspace:manage"),
    "catalog:read": t("permissions.catalog:read"),
    "selection:run": t("permissions.selection:run"),
    "history:read": t("permissions.history:read"),
    "report:read": t("permissions.report:read"),
    "manual:download": t("permissions.manual:download"),
    "training:use": t("permissions.training:use"),
  };
  return map[perm] ?? perm;
}
</script>

<template>
  <dialog ref="dialogRef" class="settings-dialog" aria-labelledby="settings-dialog-title"
    @cancel.prevent="emit('close')" @click="onBackdropClick">
    <form class="settings-dialog-card" @submit.prevent="submit">
      <header class="settings-dialog-head">
        <div class="settings-dialog-title">
          <IconSettings :size="19" :stroke="1.9" aria-hidden="true" />
          <div>
            <h2 id="settings-dialog-title">{{ t("settings.title") }}</h2>
            <p class="muted">{{ t("settings.subtitle") }}</p>
          </div>
        </div>
        <button class="icon-button" type="button" :aria-label="t('common.close')" @click="emit('close')">
          <IconX :size="16" aria-hidden="true" />
        </button>
      </header>

      <div class="settings-dialog-body">
        <section class="settings-section">
          <h3 class="settings-section-title">
            <IconLanguage :size="16" aria-hidden="true" />
            <span>{{ t("settings.languageSection") }}</span>
          </h3>
          <p class="muted settings-section-hint">{{ t("settings.languageHint") }}</p>
          <div class="settings-lang-grid" role="radiogroup" :aria-label="t('settings.languageSection')">
            <button type="button" class="settings-lang-card" :class="{ active: draftLocale === 'zh-CN' }"
              role="radio" :aria-checked="draftLocale === 'zh-CN'" :disabled="saving" @click="selectLocale('zh-CN')">
              <div class="settings-lang-head">
                <strong>{{ t("settings.zhLabel") }}</strong>
                <IconCheck v-if="draftLocale === 'zh-CN'" :size="16" aria-hidden="true" />
              </div>
              <span>{{ t("settings.zhDesc") }}</span>
            </button>
            <button type="button" class="settings-lang-card" :class="{ active: draftLocale === 'en-US' }"
              role="radio" :aria-checked="draftLocale === 'en-US'" :disabled="saving" @click="selectLocale('en-US')">
              <div class="settings-lang-head">
                <strong>{{ t("settings.enLabel") }}</strong>
                <IconCheck v-if="draftLocale === 'en-US'" :size="16" aria-hidden="true" />
              </div>
              <span>{{ t("settings.enDesc") }}</span>
            </button>
          </div>
        </section>

        <section class="settings-section">
          <h3 class="settings-section-title">{{ t("settings.selectionSection") }}</h3>
          <label class="form-field">
            <span>{{ t("settings.defaultKbLabel") }}</span>
            <select v-model="draftDefaultKb" :disabled="saving">
              <option value="">{{ t("settings.defaultKbAuto") }}</option>
              <option v-for="base in bases" :key="base.knowledge_base_id" :value="base.knowledge_base_id">
                {{ base.name }}
              </option>
            </select>
          </label>
          <label class="b2-checkbox settings-checkbox">
            <input v-model="draftSlashHint" type="checkbox" :disabled="saving" />
            <span>
              <strong>{{ t("settings.slashHintLabel") }}</strong>
              <small class="muted">{{ t("settings.slashHintDesc") }}</small>
            </span>
          </label>
        </section>

        <section class="settings-section settings-access-box">
          <h3 class="settings-section-title">
            <IconShieldCheck :size="16" aria-hidden="true" />
            <span>{{ t("settings.accessSection") }}</span>
          </h3>
          <div class="settings-access-row">
            <span class="muted">{{ t("settings.salesRolesLabel") }}</span>
            <div v-if="roleBadges.length" class="settings-chip-row">
              <span v-for="rk in roleBadges" :key="rk" class="outcome pass">{{ rk }}</span>
            </div>
            <span v-else class="muted">{{ t("settings.noSalesRoles") }}</span>
          </div>
          <div class="settings-access-row">
            <span class="muted">{{ t("settings.clearanceLabel") }}</span>
            <div class="settings-chip-row">
              <span class="outcome" :class="maxAccessLevel === 'standard' ? 'unknown' : 'pass'">
                {{ clearanceLabel(maxAccessLevel) }}
              </span>
            </div>
          </div>
          <div class="settings-access-row">
            <span class="muted">{{ t("settings.permissionsLabel") }}</span>
            <div class="settings-chip-row">
              <span v-for="perm in permList" :key="perm" class="outcome unknown">{{ permissionLabel(perm) }}</span>
            </div>
          </div>
        </section>

        <section class="settings-section settings-tokens-box">
          <h3 class="settings-section-title">
            <IconKey :size="16" aria-hidden="true" />
            <span>{{ t("settings.apiTokenSection") }}</span>
          </h3>
          <p class="muted settings-section-hint">{{ t("settings.apiTokenHint") }}</p>
          <div class="settings-token-form">
            <input
              v-model="newTokenName"
              type="text"
              maxlength="64"
              :placeholder="t('settings.apiTokenNamePlaceholder')"
              :disabled="tokenCreating"
              @keydown.enter.prevent="createToken"
            />
            <select v-model="newTokenDays" :aria-label="t('settings.apiTokenExpiryLabel')" :disabled="tokenCreating">
              <option value="30">{{ t("settings.apiTokenExpiry30") }}</option>
              <option value="90">{{ t("settings.apiTokenExpiry90") }}</option>
              <option value="365">{{ t("settings.apiTokenExpiry365") }}</option>
              <option value="never">{{ t("settings.apiTokenExpiryNever") }}</option>
            </select>
            <button
              type="button"
              class="secondary-button"
              :disabled="tokenCreating || !newTokenName.trim()"
              @click="createToken"
            >
              {{ tokenCreating ? t("settings.apiTokenCreatingBtn") : t("settings.apiTokenCreateBtn") }}
            </button>
          </div>

          <div v-if="justCreatedToken" class="settings-token-secret" role="status">
            <div class="settings-token-secret-head">
              <strong>{{ t("settings.apiTokenSecretTitle") }}</strong>
              <button type="button" class="text-button" @click="copyCreatedToken">
                <IconCopy :size="14" aria-hidden="true" />
                <span>{{ copiedToken ? t("settings.apiTokenCopiedBtn") : t("settings.apiTokenCopyBtn") }}</span>
              </button>
            </div>
            <code>{{ justCreatedToken.token }}</code>
          </div>

          <p v-if="tokenError" class="b1-error" role="alert">{{ tokenError }}</p>

          <div v-if="tokenList.length" class="settings-token-list">
            <div v-for="tok in tokenList" :key="tok.token_id" class="settings-token-item">
              <div class="settings-token-main">
                <div class="settings-token-head">
                  <strong>{{ tok.name }}</strong>
                  <span class="outcome" :class="tok.active ? 'pass' : 'unknown'">
                    {{ tok.revoked_at ? t("settings.apiTokenRevokedTag") : tok.active ? t("settings.apiTokenActiveTag") : t("settings.apiTokenExpiredTag") }}
                  </span>
                </div>
                <div class="settings-token-meta muted">
                  <code>{{ tok.token_prefix }}…</code>
                  <span>·</span>
                  <span>{{ tok.last_used_at ? `${t("settings.apiTokenLastUsed")} ${formatTokenDate(tok.last_used_at)}` : t("settings.apiTokenNeverUsed") }}</span>
                  <span>·</span>
                  <span>{{ tok.expires_at ? `${t("settings.apiTokenExpiresAt")} ${formatTokenDate(tok.expires_at)}` : t("settings.apiTokenNeverExpires") }}</span>
                </div>
              </div>
              <button
                v-if="!tok.revoked_at"
                type="button"
                class="text-button danger-text"
                :aria-label="`${t('settings.apiTokenRevokeBtn')} ${tok.name}`"
                @click="revokeToken(tok.token_id)"
              >
                <IconTrash :size="14" aria-hidden="true" />
                <span>{{ t("settings.apiTokenRevokeBtn") }}</span>
              </button>
            </div>
          </div>
          <p v-else-if="!tokenLoading" class="muted settings-section-hint">{{ t("settings.apiTokenEmpty") }}</p>
        </section>

        <p v-if="saveError" class="b1-error" role="alert">{{ saveError }}</p>
        <p v-else-if="savedNotice" class="feedback" role="status">{{ savedNotice }}</p>
      </div>

      <footer class="settings-dialog-foot">
        <button class="text-button" type="button" :disabled="saving" @click="emit('close')">
          {{ t("common.close") }}
        </button>
        <button class="primary-button" type="submit" :disabled="saving">
          {{ saving ? t("settings.savingBtn") : t("settings.saveBtn") }}
        </button>
      </footer>
    </form>
  </dialog>
</template>
