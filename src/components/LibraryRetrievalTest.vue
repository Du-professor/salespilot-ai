<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  ragWorkspace, workspaceError, type IndexVersion, type RetrievalDiagnostic, type RetrievalHit,
} from "../api/ragWorkspace";
import { bi } from "../i18n";

const emit = defineEmits<{ expired: [] }>();
const props = defineProps<{ knowledgeBaseId?: string }>();
const text = ref("");
const comparison = ref("");
const mode = ref<"selection" | "raw_retrieval">("selection");
const strategy = ref<"hybrid" | "vector" | "bm25">("hybrid");
const compareVersion = ref("");
const indexVersions = ref<IndexVersion[]>([]);
const busy = ref(false);
const error = ref("");
const results = ref<{ label: string; query: string; result: RetrievalDiagnostic }[]>([]);
const hitKeys = computed(() => results.value.map(item => new Set(item.result.hits.map(key))));

function key(hit: RetrievalHit) {
  return JSON.stringify([hit.document_id, hit.version, hit.chunk_id]);
}

async function loadVersions() {
  try {
    const all = await ragWorkspace.indexVersions(props.knowledgeBaseId ?? "default");
    indexVersions.value = all.filter(item => ["ready", "active", "superseded", "legacy"].includes(item.state));
  } catch {
    indexVersions.value = [];
  }
}

async function run() {
  const query = text.value.trim();
  if (!query || busy.value) return;
  busy.value = true;
  error.value = "";
  results.value = [];
  try {
    const baseOptions = { mode: mode.value, strategy: strategy.value };
    if (compareVersion.value) {
      results.value = await Promise.all([
        (async () => ({
          label: bi("当前活动索引", "Active Index"),
          query,
          result: await ragWorkspace.inspectRetrieval(query, props.knowledgeBaseId, baseOptions),
        }))(),
        (async () => ({
          label: `${bi("对比版本", "Compare Version")} · ${compareVersion.value}`,
          query,
          result: await ragWorkspace.inspectRetrieval(query, props.knowledgeBaseId, {
            ...baseOptions, index_version: compareVersion.value,
          }),
        }))(),
      ]);
    } else {
      const queries = comparison.value.trim() ? [query, comparison.value.trim()] : [query];
      results.value = await Promise.all(queries.map(async (input, index) => ({
        label: queries.length > 1 ? `${bi("询盘", "Query")} ${index === 0 ? "A" : "B"}` : bi("召回结果", "Retrieval Results"),
        query: input,
        result: await ragWorkspace.inspectRetrieval(input, props.knowledgeBaseId, baseOptions),
      })));
    }
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    busy.value = false;
  }
}

onMounted(() => void loadVersions());
</script>

<template>
  <section class="b2-panel library-retrieval" :aria-label="bi('检索测试', 'Retrieval Diagnostics')">
    <form class="library-retrieval-form" @submit.prevent="run">
      <div class="library-retrieval-controls">
        <label class="form-field">
          <span>{{ bi("诊断模式", "Diagnostic Mode") }}</span>
          <select v-model="mode" name="retrieval-mode" :disabled="busy">
            <option value="selection">{{ bi("选型链路诊断", "Selection Pipeline") }}</option>
            <option value="raw_retrieval">{{ bi("纯召回测试（不限品类）", "Raw Chunk Recall") }}</option>
          </select>
        </label>
        <label class="form-field">
          <span>{{ bi("检索策略", "Strategy") }}</span>
          <select v-model="strategy" name="retrieval-strategy" :disabled="busy">
            <option value="hybrid">{{ bi("混合检索（向量 + BM25 RRF）", "Hybrid (Vector + BM25 RRF)") }}</option>
            <option value="vector">{{ bi("仅向量检索", "Vector Only") }}</option>
            <option value="bm25">{{ bi("仅关键词（BM25）", "Keyword (BM25)") }}</option>
          </select>
        </label>
        <label v-if="indexVersions.length > 1" class="form-field">
          <span>{{ bi("跨索引版本 A/B 对比（选填）", "Cross-Index A/B Compare (Optional)") }}</span>
          <select v-model="compareVersion" name="retrieval-compare-version" :disabled="busy">
            <option value="">{{ bi("不对比索引版本", "Single Active Index") }}</option>
            <option v-for="ver in indexVersions" :key="ver.index_version" :value="ver.index_version">
              {{ ver.embedding_model_id }} · {{ ver.index_version }}（{{ bi(`${ver.document_count} 份`, `${ver.document_count} docs`) }}）
            </option>
          </select>
        </label>
      </div>
      <p class="muted field-note">
        {{ mode === "selection"
          ? bi("选型链路模式会执行完整需求拆解与槽位检查；若仅核对单份规格书或型号关键词召回，建议切换为「纯召回测试（不限品类）」。", "Selection Pipeline runs intent & constraint checks. Use Raw Chunk Recall to test single-doc or model keyword recall.")
          : bi("纯召回模式直接测试分块向量与关键词召回排序，不受行业槽位追问限制。", "Raw Chunk Recall tests direct chunk vector & keyword ranking without selection slot prompting.") }}
      </p>
      <label class="form-field">
        <span>{{ bi("测试询盘", "Test Query") }}</span>
        <textarea v-model="text" name="retrieval-query" rows="3" maxlength="4000" required :disabled="busy"
          :placeholder="bi('需要一款 GigE 工业相机，至少 8 MP、100 fps。', 'Need a GigE industrial camera with >= 8 MP and 100 fps.')" />
      </label>
      <label v-if="!compareVersion" class="form-field">
        <span>{{ bi("对比询盘（选填）", "Comparison Query (Optional)") }}</span>
        <textarea v-model="comparison" name="retrieval-comparison" rows="3" maxlength="4000" :disabled="busy"
          :placeholder="bi('可将原询盘加上「请附手册和推荐报告」后再对比。', 'Enter a second query to compare chunk hits side-by-side.')" />
      </label>
      <button class="primary-button" type="submit" :disabled="busy || !text.trim()">
        {{ busy ? bi("正在检索…", "Searching…") : bi("测试召回", "Run Diagnostics") }}
      </button>
    </form>
    <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
    <div v-if="results.length" class="library-retrieval-results" :class="{ 'library-retrieval-compare': results.length > 1 }">
      <section v-for="(item, index) in results" :key="index" class="library-retrieval-result">
        <h2>{{ item.label }}</h2>
        <p class="library-retrieval-query">{{ item.query }}</p>
        <p class="muted" role="status">{{ item.result.message }}</p>
        <p v-if="item.result.total" class="muted">
          {{ bi(`共 ${item.result.total} 个候选片段`, `${item.result.total} candidate chunk(s)`) }}<template v-if="item.result.hits.length < item.result.total">{{ bi(`，显示前 ${item.result.hits.length} 个`, `, showing top ${item.result.hits.length}`) }}</template>
        </p>
        <ol v-if="item.result.hits.length" class="library-chunk-list">
          <li v-for="hit in item.result.hits" :key="key(hit)">
            <strong>{{ hit.filename }} · {{ hit.version }}</strong>
            <p class="muted">
              <span v-if="hit.page">{{ bi(`第 ${hit.page} 页`, `p.${hit.page}`) }} · </span>
              <span v-if="hit.section">{{ hit.section }} · </span>
              {{ bi("综合分", "Score") }} {{ hit.score.toFixed(3) }}
              <template v-if="hit.vector_score != null"> · {{ bi("向量", "Vector") }} {{ hit.vector_score.toFixed(3) }}</template>
              <template v-if="hit.bm25_score != null"> · BM25 {{ hit.bm25_score.toFixed(3) }}</template>
              <template v-if="hit.rerank_score != null"> · {{ bi("重排", "Rerank") }} {{ hit.rerank_score.toFixed(3) }}</template>
            </p>
            <span v-if="hit.truncated" class="outcome unknown">{{ bi("向量化已截断", "Embedding Truncated") }}</span>
            <span v-if="results.length > 1 && !hitKeys[1 - index]?.has(key(hit))" class="outcome unknown">{{ bi("仅本次展示", "Unique Hit") }}</span>
            <p class="library-chunk-text">{{ hit.text }}</p>
          </li>
        </ol>
      </section>
    </div>
  </section>
</template>
