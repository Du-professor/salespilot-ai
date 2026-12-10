<script setup lang="ts">
import { onMounted, ref } from "vue";
import { IconChevronRight, IconClock, IconRefresh } from "@tabler/icons-vue";
import { ragWorkspace, workspaceError, type HistoryEntry } from "../api/ragWorkspace";
import { formatDateTime, t } from "../i18n";
import RecommendationReply from "./RecommendationReply.vue";

withDefaults(defineProps<{
  canDownloadManuals?: boolean;
  canExportReports?: boolean;
}>(), {
  canDownloadManuals: true,
  canExportReports: true,
});

const emit = defineEmits<{ expired: [] }>();
const entries = ref<HistoryEntry[]>([]);
const busy = ref(false);
const loadingMore = ref(false);
const hasMore = ref(false);
const error = ref("");

async function load(append = false) {
  if (append) loadingMore.value = true;
  else busy.value = true;
  error.value = "";
  try {
    const page = await ragWorkspace.history(append ? entries.value.length : 0);
    hasMore.value = page.length === 50;
    entries.value = append ? [...entries.value, ...page] : page;
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    busy.value = false;
    loadingMore.value = false;
  }
}

onMounted(() => load());
</script>

<template>
  <section class="b2-panel history-panel" :aria-label="t('historyPage.title')">
    <header class="history-header">
      <div class="history-header-heading">
        <h2>{{ t("historyPage.title") }}</h2>
        <p class="muted">{{ t("historyPage.subtitle") }}</p>
      </div>
      <div class="history-header-actions">
        <button class="text-button history-refresh-btn" type="button" :disabled="busy || loadingMore"
          :aria-busy="busy || undefined" @click="load()">
          <IconRefresh :size="15" :stroke="1.9" :class="{ 'is-spinning': busy }" aria-hidden="true" />
          <span>{{ busy ? t("historyPage.refreshingBtn") : t("historyPage.refreshBtn") }}</span>
        </button>
      </div>
    </header>

    <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
    <p v-if="busy && !entries.length" class="history-state muted" role="status">{{ t("historyPage.loading") }}</p>
    <p v-else-if="!entries.length && !error" class="history-state muted">{{ t("historyPage.empty") }}</p>

    <ul v-if="entries.length" class="history-list">
      <li v-for="entry in entries" :key="entry.turn_id" class="history-card">
        <details class="history-entry">
          <summary class="history-summary">
            <span class="history-chevron" aria-hidden="true">
              <IconChevronRight :size="16" :stroke="2" />
            </span>
            <span class="history-summary-body">
              <strong class="history-request" :title="entry.request_summary">{{ entry.request_summary }}</strong>
              <span class="history-meta">
                <span v-if="entry.reply?.invoked_skill" class="history-skill-pill">
                  {{ entry.reply.invoked_skill.command }} · v{{ entry.reply.invoked_skill.version }}
                </span>
                <span v-if="entry.reply?.models.length" class="history-models">
                  <span v-for="model in entry.reply.models" :key="model" class="history-model-pill">{{ model }}</span>
                </span>
                <span v-else-if="!entry.available" class="outcome unknown">{{ t("historyPage.invalidSources") }}</span>
                <time class="history-time" :datetime="entry.created_at">
                  <IconClock :size="13" :stroke="1.8" aria-hidden="true" />
                  <span>{{ formatDateTime(entry.created_at) }}</span>
                </time>
              </span>
            </span>
          </summary>
          <div class="history-detail-body">
            <RecommendationReply
              v-if="entry.reply"
              :reply="entry.reply"
              variant="history"
              :can-download-manuals="canDownloadManuals"
              :can-export-reports="canExportReports"
              @expired="emit('expired')"
            />
            <p v-else class="history-unavailable muted">{{ t("historyPage.unavailableDetail") }}</p>
          </div>
        </details>
      </li>
    </ul>

    <div v-if="hasMore" class="history-load-more">
      <button class="text-button history-more-btn" type="button" :disabled="busy || loadingMore" @click="load(true)">
        {{ loadingMore ? t("historyPage.loadingMore") : t("historyPage.loadMore") }}
      </button>
    </div>
  </section>
</template>
