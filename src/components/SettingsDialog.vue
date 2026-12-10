<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { IconCheck, IconLanguage, IconSettings, IconShieldCheck, IconX } from "@tabler/icons-vue";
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

watch(
  () => props.open,
  async isOpen => {
    if (isOpen) {
      draftLocale.value = props.preferences.locale;
      draftDefaultKb.value = props.preferences.default_knowledge_base_id ?? "";
      draftSlashHint.value = props.preferences.slash_hint_enabled;
      void loadBases();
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
