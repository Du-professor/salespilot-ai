<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import {
  IconAlertTriangle, IconArrowRight, IconChartBar, IconCheck, IconChevronDown, IconChevronUp, IconDownload,
  IconFileText, IconMessageChatbot, IconPlus, IconRefresh, IconSchool, IconSend, IconSparkles, IconTrash, IconTrophy,
} from "@tabler/icons-vue";
import { ragWorkspace, workspaceError, type KnowledgeBase, type LibraryEntry } from "../api/ragWorkspace";
import {
  trainingApi, type CourseDetail, type CourseSummary, type QuizAttemptResult, type QuizDetail,
  type SparringScenarioType, type SparringSessionDetail, type SparringSessionSummary, type TrainingDashboard,
} from "../api/training";
import { bi, formatDateTime, locale, t } from "../i18n";

type TrainingTab = "courses" | "quizzes" | "sparring" | "dashboard";

const props = withDefaults(defineProps<{
  canManage: boolean;
  accountScope?: string;
  canDownloadManuals?: boolean;
}>(), {
  canDownloadManuals: true,
});
const emit = defineEmits<{ expired: [] }>();

const activeTab = ref<TrainingTab>("courses");
const busy = ref(false);
const aiBusy = ref(false);
const loading = ref(true);
const error = ref("");
const notice = ref("");

const bases = ref<KnowledgeBase[]>([]);
const courses = ref<CourseSummary[]>([]);
const selectedCourse = ref<CourseDetail | null>(null);
const coursesRefreshing = ref(false);
const citationsExpanded = ref(false);

// 新建课程表单（管理员）
const showCreateCourse = ref(false);
const courseTitle = ref("");
const courseDescription = ref("");
const courseKbId = ref("default");
const courseRequired = ref(true);
const courseDocs = ref<LibraryEntry[]>([]);
const selectedDocKeys = ref<string[]>([]);

// 测验状态
const quizCourseId = ref("");
const quizzes = ref<QuizDetail[]>([]);
const activeQuizId = ref("");
const quizAnswers = ref<Record<string, number>>({});
const latestAttempt = ref<QuizAttemptResult | null>(null);
const attemptHistory = ref<QuizAttemptResult[]>([]);
const newQuizTitle = ref("");
const newQuizCount = ref(5);
const newQuizPassScore = ref(80);

// AI 陪练状态
const sparSessions = ref<SparringSessionSummary[]>([]);
const activeSpar = ref<SparringSessionDetail | null>(null);
const sparKbId = ref("default");
const sparCourseId = ref("");
const sparScenario = ref<SparringScenarioType>("vague_discovery");
const sparPersona = ref("");
const sparMaxTurns = ref(5);
const sparInput = ref("");

// 管理员看板状态
const dashboardDays = ref(30);
const dashboard = ref<TrainingDashboard | null>(null);
const dashboardRefreshing = ref(false);

// 二级标签栏与表格横向滚动状态
const tabsRef = ref<HTMLElement | null>(null);
const tabsCanScrollLeft = ref(false);
const tabsCanScrollRight = ref(false);
const tableWrapRef = ref<HTMLElement | null>(null);
const tableScrolledLeft = ref(false);
const tableCanScrollRight = ref(false);

const scenarioLabels = computed<Record<SparringScenarioType, string>>(() => ({
  vague_discovery: bi("模糊需求挖需", "Fuzzy Discovery"),
  tech_objection: bi("技术参数异议攻防", "Technical Spec Objection"),
  custom_persona: bi("自定义客户画像", "Custom Customer Persona"),
}));

const activeQuiz = computed(() => quizzes.value.find(item => item.quiz_id === activeQuizId.value) ?? null);
const sparCourseOptions = computed(() => courses.value.filter(c => c.knowledge_base_id === sparKbId.value));
const publishedCourseDocs = computed(() => courseDocs.value.filter(doc => doc.status === "published"));

async function runAction(action: () => Promise<void>, { isAi = false } = {}) {
  busy.value = true;
  if (isAi) aiBusy.value = true;
  error.value = "";
  notice.value = "";
  try {
    await action();
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    busy.value = false;
    aiBusy.value = false;
  }
}

async function loadBasesAndCourses() {
  const [kbList, courseList] = await Promise.all([
    ragWorkspace.knowledgeBases().catch(() => null),
    trainingApi.listCourses(),
  ]);
    bases.value = kbList && kbList.length
    ? kbList
    : [{
      knowledge_base_id: "default",
      name: bi("默认知识库", "Default Knowledge Base"),
      description: "",
      embedding_model_id: "workspace-default",
      index_state: "legacy",
    }];
  if (!bases.value.some(kb => kb.knowledge_base_id === courseKbId.value)) {
    courseKbId.value = bases.value[0].knowledge_base_id;
  }
  if (!bases.value.some(kb => kb.knowledge_base_id === sparKbId.value)) {
    sparKbId.value = bases.value[0].knowledge_base_id;
  }
  courses.value = courseList;
  if (courseList.length) {
    if (!selectedCourse.value || !courseList.some(c => c.course_id === selectedCourse.value?.course_id)) {
      selectedCourse.value = await trainingApi.getCourse(courseList[0].course_id);
    }
    if (!quizCourseId.value || !courseList.some(c => c.course_id === quizCourseId.value)) {
      quizCourseId.value = courseList[0].course_id;
    }
  } else {
    selectedCourse.value = null;
    quizCourseId.value = "";
  }
}

async function loadDocsForCreateCourse(kbId: string) {
  if (!props.canManage) return;
  const scopeId = kbId === "default" ? undefined : kbId;
  const browser = await ragWorkspace.browseLibrary(scopeId);
  courseDocs.value = browser.documents;
  selectedDocKeys.value = [];
}

async function openCourse(courseId: string) {
  await runAction(async () => {
    citationsExpanded.value = false;
    selectedCourse.value = await trainingApi.getCourse(courseId);
  });
}

async function refreshCourses() {
  if (coursesRefreshing.value) return;
  coursesRefreshing.value = true;
  error.value = "";
  notice.value = "";
  try {
    await loadBasesAndCourses();
    if (selectedCourse.value) {
      selectedCourse.value = await trainingApi.getCourse(selectedCourse.value.course_id);
    }
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    coursesRefreshing.value = false;
  }
}

async function createCourse() {
  const title = courseTitle.value.trim();
  if (!title) return;
  await runAction(async () => {
    const refs = selectedDocKeys.value.map(token => {
      const [document_id, version] = token.split("::");
      return { document_id, version };
    });
    const created = await trainingApi.createCourse({
      title,
      description: courseDescription.value.trim(),
      knowledge_base_id: courseKbId.value,
      document_keys: refs,
      required: courseRequired.value,
      status: "published",
    });
    courseTitle.value = "";
    courseDescription.value = "";
    selectedDocKeys.value = [];
    showCreateCourse.value = false;
    courses.value = await trainingApi.listCourses();
    selectedCourse.value = created;
    quizCourseId.value = created.course_id;
    notice.value = bi(
      `已创建课程「${created.title}」，可点击「AI 提炼卖点讲义」自动生成导学。`,
      `Course "${created.title}" created. Click "Generate AI Study Guide" to summarize selling points.`,
    );
  });
}

async function generateStudyGuide(course: CourseDetail) {
  await runAction(async () => {
    const updated = await trainingApi.generateStudyGuide(course.course_id);
    selectedCourse.value = updated;
    courses.value = await trainingApi.listCourses();
    notice.value = bi("AI 已依据已发布手册完成核心卖点讲义提炼。", "AI generated the study guide from published manuals.");
  }, { isAi: true });
}

async function toggleCourseCompletion(course: CourseDetail) {
  await runAction(async () => {
    const next = !course.progress.completed;
    const progress = await trainingApi.updateCourseProgress(course.course_id, next);
    selectedCourse.value = {
      ...course,
      completed: progress.completed,
      completed_at: progress.completed_at,
      progress,
    };
    courses.value = await trainingApi.listCourses();
    notice.value = next
      ? bi("已标记为完成学习。", "Course marked as completed.")
      : bi("已取消完成标记。", "Course completion cleared.");
  });
}

async function removeCourse(course: CourseDetail) {
  if (!window.confirm(bi(
    `确认删除课程「${course.title}」及其关联测验记录？此操作不可恢复。`,
    `Delete course "${course.title}" and its quizzes? This cannot be undone.`,
  ))) return;
  await runAction(async () => {
    await trainingApi.deleteCourse(course.course_id);
    selectedCourse.value = null;
    await loadBasesAndCourses();
    notice.value = bi(`已删除课程「${course.title}」。`, `Deleted course "${course.title}".`);
  });
}

function downloadBoundDoc(doc: { document_id: string; version: string; filename?: string | null }) {
  void runAction(async () => {
    await ragWorkspace.downloadManual({
      document_id: doc.document_id,
      version: doc.version,
      filename: doc.filename ?? `${doc.document_id}.bin`,
    });
  });
}

// ── 测验逻辑 ────────────────────────────────────────────────────────────────

async function loadQuizzes(courseId: string) {
  if (!courseId) {
    quizzes.value = [];
    activeQuizId.value = "";
    return;
  }
  const list = await trainingApi.listCourseQuizzes(courseId);
  quizzes.value = list;
  if (list.length) {
    if (!list.some(item => item.quiz_id === activeQuizId.value)) {
      activeQuizId.value = list[0].quiz_id;
    }
    if (activeQuizId.value) {
      attemptHistory.value = await trainingApi.listQuizAttempts(activeQuizId.value);
    }
  } else {
    activeQuizId.value = "";
    attemptHistory.value = [];
  }
  quizAnswers.value = {};
  latestAttempt.value = null;
}

async function generateQuiz() {
  if (!quizCourseId.value) return;
  await runAction(async () => {
    const created = await trainingApi.generateQuiz(quizCourseId.value, {
      title: newQuizTitle.value.trim() || undefined,
      question_count: Number(newQuizCount.value),
      pass_score: Number(newQuizPassScore.value),
    });
    newQuizTitle.value = "";
    await loadQuizzes(quizCourseId.value);
    activeQuizId.value = created.quiz_id;
    notice.value = bi(`已从产品手册生成 ${created.question_count} 道随堂测验题。`, `Generated ${created.question_count} quiz question(s) from manuals.`);
  }, { isAi: true });
}

async function selectQuiz(quizId: string) {
  activeQuizId.value = quizId;
  quizAnswers.value = {};
  latestAttempt.value = null;
  await runAction(async () => {
    attemptHistory.value = await trainingApi.listQuizAttempts(quizId);
  });
}

async function submitAttempt() {
  const quiz = activeQuiz.value;
  if (!quiz) return;
  await runAction(async () => {
    const result = await trainingApi.submitQuizAttempt(quiz.quiz_id, quizAnswers.value);
    latestAttempt.value = result;
    quizzes.value = await trainingApi.listCourseQuizzes(quiz.course_id);
    attemptHistory.value = await trainingApi.listQuizAttempts(quiz.quiz_id);
    notice.value = result.passed
      ? bi(`测验得分 ${result.score} 分，恭喜通关！`, `Scored ${result.score}. Passed!`)
      : bi(`测验得分 ${result.score} 分，未达到 ${result.pass_score} 分通关线，请查看错题关联的手册原文后重考。`, `Scored ${result.score} (pass threshold: ${result.pass_score}). Review cited excerpts and retry.`);
  });
}

async function removeQuiz(quiz: QuizDetail) {
  if (!window.confirm(bi(`确认删除测验「${quiz.title}」？`, `Delete quiz "${quiz.title}"?`))) return;
  await runAction(async () => {
    await trainingApi.deleteQuiz(quiz.quiz_id);
    await loadQuizzes(quizCourseId.value);
    notice.value = bi("已删除测验。", "Quiz deleted.");
  });
}

// ── AI 陪练逻辑 ─────────────────────────────────────────────────────────────

async function loadSparringList() {
  sparSessions.value = await trainingApi.listSparringSessions();
  if (activeSpar.value && !sparSessions.value.some(s => s.session_id === activeSpar.value?.session_id)) {
    activeSpar.value = null;
  }
}

async function startSparring() {
  await runAction(async () => {
    const session = await trainingApi.createSparringSession({
      knowledge_base_id: sparKbId.value,
      course_id: sparCourseId.value || null,
      scenario_type: sparScenario.value,
      custom_persona: sparScenario.value === "custom_persona" ? sparPersona.value.trim() : undefined,
      max_turns: Number(sparMaxTurns.value),
    });
    activeSpar.value = session;
    sparInput.value = "";
    await loadSparringList();
    notice.value = bi("AI 客户已进入对话状态，请开始你的需求挖掘与推荐回应。", "AI customer ready. Start discovery and product pitching.");
  }, { isAi: true });
}

async function openSparring(sessionId: string) {
  await runAction(async () => {
    activeSpar.value = await trainingApi.getSparringSession(sessionId);
  });
}

async function sendSparringMessage() {
  const session = activeSpar.value;
  const content = sparInput.value.trim();
  if (!session || !content) return;
  await runAction(async () => {
    activeSpar.value = await trainingApi.sendSparringTurn(session.session_id, content);
    sparInput.value = "";
    await loadSparringList();
  }, { isAi: true });
}

async function evaluateSparring() {
  const session = activeSpar.value;
  if (!session) return;
  await runAction(async () => {
    activeSpar.value = await trainingApi.evaluateSparringSession(session.session_id);
    await loadSparringList();
    notice.value = bi("AI 陪练评估报告已生成，请查看得分与金牌示范话术。", "AI sparring evaluation complete. Review scores and gold scripts.");
  }, { isAi: true });
}

async function removeSparring(sessionId: string) {
  await runAction(async () => {
    await trainingApi.deleteSparringSession(sessionId);
    if (activeSpar.value?.session_id === sessionId) activeSpar.value = null;
    await loadSparringList();
    notice.value = bi("已删除陪练记录。", "Sparring session deleted.");
  });
}

// ── 管理员看板与视口滚动辅助 ────────────────────────────────────────────────

type KpiTone = "good" | "warn" | "low" | "neutral";

function rateKpiMeta(rate: number): { tone: KpiTone; badge: string } {
  if (rate >= 0.8) return { tone: "good", badge: bi("已达标", "On Track") };
  if (rate >= 0.5) return { tone: "warn", badge: bi("待跟进", "Needs Focus") };
  return { tone: "low", badge: bi("偏低", "Low") };
}

function scoreKpiMeta(score: number | null): { tone: KpiTone; badge: string } {
  if (score === null) return { tone: "neutral", badge: bi("待积累", "No Data") };
  if (score >= 80) return { tone: "good", badge: bi("优秀", "Strong") };
  if (score >= 60) return { tone: "warn", badge: bi("待提升", "Fair") };
  return { tone: "low", badge: bi("偏低", "Low") };
}

function formatWeakTopics(topics: string[]): string[] {
  const result: string[] = [];
  for (const raw of topics) {
    for (const part of raw.split(/[；;]+/)) {
      const cleaned = part.trim();
      if (cleaned) result.push(cleaned);
    }
  }
  return result;
}

function syncTabsScrollState() {
  const el = tabsRef.value;
  if (!el) {
    tabsCanScrollLeft.value = false;
    tabsCanScrollRight.value = false;
    return;
  }
  tabsCanScrollLeft.value = el.scrollLeft > 4;
  tabsCanScrollRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
}

function scrollActiveTabIntoView() {
  const el = tabsRef.value;
  if (!el) return;
  const activeEl = el.querySelector<HTMLElement>(".training-tab.active");
  if (activeEl) {
    activeEl.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
  }
  syncTabsScrollState();
}

function syncTableScrollState() {
  const el = tableWrapRef.value;
  if (!el) {
    tableScrolledLeft.value = false;
    tableCanScrollRight.value = false;
    return;
  }
  tableScrolledLeft.value = el.scrollLeft > 2;
  tableCanScrollRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 2;
}

function formatCitationMeta(locator: string): string {
  const parts = locator.split(/[·|]+/).map(part => part.trim()).filter(Boolean);
  const seen = new Set<string>();
  const unique: string[] = [];
  for (const part of parts) {
    if (!seen.has(part)) {
      seen.add(part);
      unique.push(part);
    }
  }
  return unique.join(" · ") || "正文";
}

function visibleCitations(citations: { document_id: string; version: string; filename: string; locator: string; excerpt: string }[]) {
  if (citationsExpanded.value || citations.length <= 2) return citations;
  return citations.slice(0, 2);
}

function handleResizeSync() {
  scrollActiveTabIntoView();
  syncTableScrollState();
}

async function loadDashboard() {
  if (!props.canManage) return;
  dashboard.value = await trainingApi.getDashboard(Number(dashboardDays.value));
  await nextTick();
  syncTableScrollState();
}

async function refreshDashboard() {
  if (!props.canManage || dashboardRefreshing.value) return;
  dashboardRefreshing.value = true;
  error.value = "";
  notice.value = "";
  try {
    await loadDashboard();
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    dashboardRefreshing.value = false;
  }
}

function switchTab(tab: TrainingTab) {
  activeTab.value = tab;
  error.value = "";
  notice.value = "";
  void nextTick(scrollActiveTabIntoView);
  if (tab === "quizzes") {
    void runAction(() => loadQuizzes(quizCourseId.value));
  } else if (tab === "sparring") {
    void runAction(loadSparringList);
  } else if (tab === "dashboard" && props.canManage) {
    void refreshDashboard();
  }
}

async function initialize() {
  loading.value = true;
  error.value = "";
  try {
    await loadBasesAndCourses();
    if (props.canManage) {
      await loadDocsForCreateCourse(courseKbId.value);
    }
  } catch (failure) {
    error.value = workspaceError(failure, () => emit("expired"));
  } finally {
    loading.value = false;
    await nextTick();
    scrollActiveTabIntoView();
  }
}

watch(courseKbId, kbId => {
  if (showCreateCourse.value && props.canManage) {
    void loadDocsForCreateCourse(kbId);
  }
});

watch(quizCourseId, nextCourseId => {
  if (activeTab.value === "quizzes") {
    void runAction(() => loadQuizzes(nextCourseId));
  }
});

watch(sparKbId, () => {
  if (!sparCourseOptions.value.some(c => c.course_id === sparCourseId.value)) {
    sparCourseId.value = "";
  }
});

watch(() => props.accountScope, () => {
  activeTab.value = "courses";
  selectedCourse.value = null;
  activeSpar.value = null;
  dashboard.value = null;
  void initialize();
});

onMounted(() => {
  window.addEventListener("resize", handleResizeSync, { passive: true });
  void initialize();
});

onBeforeUnmount(() => {
  window.removeEventListener("resize", handleResizeSync);
});
</script>

<template>
  <section class="training-shell" aria-label="销售培训与陪练工作台">
    <div
      class="training-tabs-shell"
      :class="{ 'has-fade-left': tabsCanScrollLeft, 'has-fade-right': tabsCanScrollRight }"
    >
      <div
        ref="tabsRef"
        class="training-tabs"
        role="tablist"
        aria-label="培训与陪练子模块"
        @scroll.passive="syncTabsScrollState"
      >
        <button class="training-tab" :class="{ active: activeTab === 'courses' }" role="tab"
          :aria-selected="activeTab === 'courses'" type="button" @click="switchTab('courses')">
          <IconSchool :size="16" aria-hidden="true" /><span>{{ bi("新销售培训营", "Onboarding Courses") }}</span>
        </button>
        <button class="training-tab" :class="{ active: activeTab === 'quizzes' }" role="tab"
          :aria-selected="activeTab === 'quizzes'" type="button" @click="switchTab('quizzes')">
          <IconTrophy :size="16" aria-hidden="true" /><span>{{ bi("随堂闯关测验", "Quizzes") }}</span>
        </button>
        <button class="training-tab" :class="{ active: activeTab === 'sparring' }" role="tab"
          :aria-selected="activeTab === 'sparring'" type="button" @click="switchTab('sparring')">
          <IconMessageChatbot :size="16" aria-hidden="true" /><span>{{ bi("AI 销售陪练室", "AI Sparring") }}</span>
        </button>
        <button v-if="canManage" class="training-tab" :class="{ active: activeTab === 'dashboard' }" role="tab"
          :aria-selected="activeTab === 'dashboard'" type="button" @click="switchTab('dashboard')">
          <IconChartBar :size="16" aria-hidden="true" /><span>{{ bi("培训与选型看板", "Training Dashboard") }}</span>
        </button>
      </div>
    </div>

    <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
    <p v-else-if="aiBusy" class="intro" role="status">{{ bi("正在调用 AI 模型结合已发布产品手册处理，请稍候…", "Processing with AI and published manuals…") }}</p>
    <p v-else-if="notice" class="feedback" role="status">{{ notice }}</p>
    <p v-if="loading" class="intro" role="status">{{ bi("正在读取培训与知识库数据…", "Loading training & KB data…") }}</p>

    <!-- 1. 新销售培训营 -->
    <template v-else-if="activeTab === 'courses'">
      <section class="b2-panel training-courses-panel" :aria-label="bi('产品培训课程', 'Product Training Courses')">
        <header class="training-dash-header">
          <div class="training-dash-heading">
            <h2>{{ bi("产品培训课程", "Product Training Courses") }}</h2>
            <p class="muted">{{ bi("直接绑定知识库已发布产品手册与课件，由 AI 自动提炼核心卖点与选型红线。", "Bind published KB manuals so AI summarizes key selling points and red-lines.") }}</p>
          </div>
          <div class="training-dash-controls">
            <button
              v-if="canManage"
              class="primary-button training-header-cta"
              type="button"
              :disabled="busy || coursesRefreshing"
              @click="showCreateCourse = !showCreateCourse; if (showCreateCourse) void loadDocsForCreateCourse(courseKbId)"
            >
              <IconPlus :size="15" aria-hidden="true" />
              <span>{{ showCreateCourse ? bi("收起表单", "Collapse Form") : bi("新建培训课程", "New Course") }}</span>
            </button>
            <button
              class="text-button training-refresh-btn"
              type="button"
              :disabled="busy || coursesRefreshing"
              :aria-busy="coursesRefreshing ? 'true' : undefined"
              @click="refreshCourses"
            >
              <IconRefresh :size="15" :class="{ 'is-spinning': coursesRefreshing }" aria-hidden="true" />
              <span>{{ coursesRefreshing ? bi("刷新中…", "Refreshing…") : bi("刷新", "Refresh") }}</span>
            </button>
          </div>
        </header>

        <form v-if="canManage && showCreateCourse" class="training-create-box" @submit.prevent="createCourse">
          <div class="library-fields">
            <label class="form-field">
              <span>{{ bi("课程名称", "Course Title") }}</span>
              <input v-model.trim="courseTitle" maxlength="120" required :disabled="busy" :placeholder="bi('如：工控整机核心卖点与选型必修课', 'e.g. IPC Core Selling Points')" />
            </label>
            <label class="form-field">
              <span>{{ bi("关联知识库", "Knowledge Base") }}</span>
              <select v-model="courseKbId" :disabled="busy">
                <option v-for="kb in bases" :key="kb.knowledge_base_id" :value="kb.knowledge_base_id">
                  {{ kb.name }}
                </option>
              </select>
            </label>
          </div>
          <label class="form-field">
            <span>{{ bi("课程简介", "Description") }}</span>
            <input v-model.trim="courseDescription" maxlength="1000" :disabled="busy" :placeholder="bi('说明面向哪类销售、重点掌握哪些型号与应用场景', 'Target audience, key models & use cases')" />
          </label>
          <div class="training-doc-picker">
            <span class="muted">{{ bi("限定资料范围（不勾选则默认关联该知识库全部已发布资料）：", "Scope documents (leave unchecked to include all published docs in KB):") }}</span>
            <p v-if="!publishedCourseDocs.length" class="muted">{{ bi("当前知识库暂无已发布资料，请先到「资料库」发布文档。", "No published docs in this KB yet. Publish under Knowledge Library.") }}</p>
            <div v-else class="training-doc-checks">
              <label v-for="doc in publishedCourseDocs" :key="doc.document_id + '/' + doc.version" class="training-check-item">
                <input v-model="selectedDocKeys" type="checkbox" :value="doc.document_id + '::' + doc.version" :disabled="busy" />
                <span>{{ doc.filename }} ({{ doc.version }})</span>
              </label>
            </div>
          </div>
          <div class="b2-actions">
            <label class="training-check-item">
              <input v-model="courseRequired" type="checkbox" :disabled="busy" />
              <span>{{ bi("设为新销售必修课", "Mark as Required") }}</span>
            </label>
            <button class="primary-button" type="submit" :disabled="busy || !courseTitle.trim()">{{ bi("保存课程", "Save Course") }}</button>
          </div>
        </form>

        <p v-if="!courses.length" class="intro">
          {{ canManage ? bi("暂无培训课程，点击上方「新建培训课程」绑定知识库即可开课。", "No courses yet. Click \"New Course\" to create one.") : bi("管理员暂未发布培训课程，可先前往「AI 销售陪练室」进行实战练习。", "No published courses yet. Practice in AI Sparring first.") }}
        </p>

        <div v-else class="training-courses-split">
          <aside class="training-course-aside" :aria-label="bi('课程目录', 'Course Catalog')">
            <div class="training-aside-head">
              <span class="training-aside-label">{{ bi("课程目录", "Courses") }}</span>
              <span class="training-aside-count">{{ bi(`${courses.length} 门`, `${courses.length}`) }}</span>
            </div>
            <ul class="training-course-list">
              <li v-for="item in courses" :key="item.course_id">
                <button
                  class="training-course-card"
                  :class="{ selected: selectedCourse?.course_id === item.course_id }"
                  type="button"
                  :disabled="busy"
                  @click="openCourse(item.course_id)"
                >
                  <div class="training-course-card-head">
                    <strong class="training-course-title">{{ item.title }}</strong>
                    <span class="training-course-status" :class="item.completed ? 'is-done' : (item.required ? 'is-req' : 'is-opt')">
                      {{ item.completed ? bi("已学完", "Done") : (item.required ? bi("必修", "Required") : bi("选修", "Optional")) }}
                    </span>
                  </div>
                  <p class="training-course-kb">{{ item.knowledge_base_name }}</p>
                  <div class="training-course-stats">
                    <span>{{ bi(`${item.document_count} 份资料`, `${item.document_count} doc(s)`) }}</span>
                    <span aria-hidden="true">·</span>
                    <span>{{ bi(`${item.quiz_count} 套测验`, `${item.quiz_count} quiz(zes)`) }}</span>
                  </div>
                </button>
              </li>
            </ul>
          </aside>

          <article v-if="selectedCourse" class="training-course-detail" :aria-label="bi('课程详情与导学讲义', 'Course Detail & Guide')">
            <header class="training-detail-header">
              <div class="training-detail-title-group">
                <h3>{{ selectedCourse.title }}</h3>
                <p class="muted">{{ selectedCourse.knowledge_base_name }} · {{ selectedCourse.description || bi("暂无课程简介", "No description") }}</p>
              </div>

              <div class="training-detail-actions">
                <div class="training-detail-actions-main">
                  <button
                    class="text-button training-btn-guide"
                    type="button"
                    :disabled="busy"
                    @click="quizCourseId = selectedCourse.course_id; switchTab('quizzes')"
                  >
                    <span>{{ bi("前往随堂测验", "Take Quiz") }}</span>
                    <IconArrowRight :size="15" aria-hidden="true" />
                  </button>
                  <button
                    class="text-button training-btn-complete"
                    :class="{ 'is-completed': selectedCourse.progress.completed }"
                    type="button"
                    :disabled="busy"
                    @click="toggleCourseCompletion(selectedCourse)"
                  >
                    <IconCheck :size="15" aria-hidden="true" />
                    <span>{{ selectedCourse.progress.completed ? bi("已完成学习", "Completed") : bi("标记为已学完", "Mark Completed") }}</span>
                  </button>
                  <button
                    v-if="canManage"
                    class="text-button training-btn-subtle"
                    type="button"
                    :disabled="busy"
                    @click="generateStudyGuide(selectedCourse)"
                  >
                    <IconSparkles :size="15" aria-hidden="true" />
                    <span>{{ selectedCourse.study_guide ? bi("重新生成 AI 讲义", "Regenerate Guide") : bi("AI 提炼卖点讲义", "Generate AI Guide") }}</span>
                  </button>
                </div>

                <div v-if="canManage" class="training-detail-actions-danger">
                  <button
                    class="text-button training-btn-danger-ghost"
                    type="button"
                    :disabled="busy"
                    @click="removeCourse(selectedCourse)"
                  >
                    <IconTrash :size="15" aria-hidden="true" />
                    <span>{{ bi("删除", "Delete") }}</span>
                  </button>
                </div>
              </div>
            </header>

            <section class="training-attachments-block" :aria-label="bi('关联产品手册与课件', 'Linked Manuals')">
              <h4 class="training-detail-subtitle">{{ bi("关联产品手册与课件", "Linked Manuals & Materials") }}</h4>
              <p v-if="!selectedCourse.bound_documents.length" class="muted">{{ bi("当前关联知识库下暂无可访问的已发布文档。", "No accessible published documents for this course.") }}</p>
              <div v-else class="training-attachment-list">
                <button
                  v-for="doc in selectedCourse.bound_documents"
                  :key="doc.document_id + '/' + doc.version"
                  class="training-attachment-card"
                  type="button"
                  :disabled="busy || !canDownloadManuals"
                  :title="!canDownloadManuals ? t('chat.manualPermissionDenied') : undefined"
                  @click="downloadBoundDoc(doc)"
                >
                  <span class="training-attachment-icon">
                    <IconFileText :size="17" aria-hidden="true" />
                  </span>
                  <span class="training-attachment-info">
                    <strong class="training-attachment-name">{{ doc.filename || doc.document_id }}</strong>
                    <span class="training-attachment-meta">
                      {{ bi(`版本 ${doc.version}`, `Version ${doc.version}`) }} · {{ canDownloadManuals ? bi("点击下载原件", "Click to download") : t("chat.manualPermissionDenied") }}
                    </span>
                  </span>
                  <span class="training-attachment-dl">
                    <IconDownload :size="15" aria-hidden="true" />
                  </span>
                </button>
              </div>
            </section>

            <div v-if="selectedCourse.study_guide" class="training-guide-grid">
              <section class="training-guide-card training-guide-full is-overview" :aria-label="bi('核心价值定位', 'Core Value Proposition')">
                <h4 class="training-detail-subtitle">{{ bi("核心价值定位", "Core Value Proposition") }}</h4>
                <p class="training-guide-overview-text">{{ selectedCourse.study_guide.summary }}</p>
              </section>

              <section class="training-guide-card" :aria-label="bi('核心卖点提炼', 'Key Selling Points')">
                <h4 class="training-detail-subtitle">{{ bi("核心卖点提炼", "Key Selling Points") }}</h4>
                <ul class="training-guide-list">
                  <li v-for="(pt, idx) in selectedCourse.study_guide.key_selling_points" :key="idx">{{ pt }}</li>
                </ul>
              </section>

              <section class="training-guide-card" :aria-label="bi('典型适用场景', 'Typical Scenarios')">
                <h4 class="training-detail-subtitle">{{ bi("典型适用场景", "Typical Scenarios") }}</h4>
                <ul class="training-guide-list">
                  <li v-for="(sc, idx) in selectedCourse.study_guide.typical_scenarios" :key="idx">{{ sc }}</li>
                </ul>
              </section>

              <section class="training-guide-card training-guide-full is-redline" :aria-label="bi('选型红线与注意事项', 'Selection Red-Lines')">
                <h4 class="training-detail-subtitle training-redline-title">
                  <IconAlertTriangle :size="16" aria-hidden="true" />
                  <span>{{ bi("选型红线与注意事项", "Selection Red-Lines & Caveats") }}</span>
                </h4>
                <ul class="training-guide-list">
                  <li v-for="(rl, idx) in selectedCourse.study_guide.red_lines" :key="idx">{{ rl }}</li>
                </ul>
              </section>

              <section
                v-if="selectedCourse.study_guide.citations.length"
                class="training-citations-block training-guide-full"
                :aria-label="bi('手册原文引用依据', 'Manual Citations')"
              >
                <div class="training-citations-head">
                  <h4 class="training-detail-subtitle">{{ bi("手册原文引用依据", "Manual Citations") }}</h4>
                  <span class="muted">{{ bi(`共 ${selectedCourse.study_guide.citations.length} 条来源`, `${selectedCourse.study_guide.citations.length} source(s)`) }}</span>
                </div>
                <ul class="training-citation-list">
                  <li
                    v-for="(cit, idx) in visibleCitations(selectedCourse.study_guide.citations)"
                    :key="idx"
                    class="training-citation-item"
                  >
                    <div class="training-citation-source">
                      <strong>{{ cit.filename }}</strong>
                      <span class="training-citation-locator">{{ formatCitationMeta(cit.locator) }}</span>
                    </div>
                    <p class="training-citation-excerpt">{{ cit.excerpt }}</p>
                  </li>
                </ul>
                <button
                  v-if="selectedCourse.study_guide.citations.length > 2"
                  class="text-button training-citations-toggle"
                  type="button"
                  @click="citationsExpanded = !citationsExpanded"
                >
                  <IconChevronUp v-if="citationsExpanded" :size="15" aria-hidden="true" />
                  <IconChevronDown v-else :size="15" aria-hidden="true" />
                  <span>
                    {{ citationsExpanded
                      ? bi("收起部分引用", "Show Fewer Citations")
                      : bi(`展开全部 ${selectedCourse.study_guide.citations.length} 条原文引用`, `Show All ${selectedCourse.study_guide.citations.length} Citations`) }}
                  </span>
                </button>
              </section>
            </div>
            <p v-else class="intro">{{ bi("尚未生成 AI 卖点导学讲义。", "No AI study guide yet. ") }}{{ canManage ? bi("点击上方「AI 提炼卖点讲义」自动生成。", "Click \"Generate AI Guide\" above.") : bi("可直接下载上方原件资料学习。", "Download manuals above to review.") }}</p>
          </article>
        </div>
      </section>
    </template>

    <!-- 2. 随堂闯关测验 -->
    <template v-else-if="activeTab === 'quizzes'">
      <section class="b2-panel">
        <div class="section-heading">
          <div>
            <h2>{{ bi("随堂闯关测验", "Knowledge Quizzes") }}</h2>
            <p class="muted">{{ bi("题目严格源自绑定产品手册片段；答错后即时展示对应产品手册出处与原文。", "Questions are strictly grounded in bound manuals with instant source explanations.") }}</p>
          </div>
          <label class="form-field training-inline-select">
            <span>{{ bi("选择课程", "Select Course") }}</span>
            <select v-model="quizCourseId" :disabled="busy || !courses.length">
              <option v-for="c in courses" :key="c.course_id" :value="c.course_id">{{ c.title }}</option>
            </select>
          </label>
        </div>

        <form v-if="canManage && quizCourseId" class="training-create-box" @submit.prevent="generateQuiz">
          <div class="library-filters">
            <label class="form-field">
              <span>{{ bi("测验名称（可选）", "Quiz Title (Optional)") }}</span>
              <input v-model.trim="newQuizTitle" maxlength="120" :disabled="busy" :placeholder="bi('默认按课程名称自动命名', 'Auto-named after course')" />
            </label>
            <label class="form-field">
              <span>{{ bi("题目数量", "Questions") }}</span>
              <select v-model.number="newQuizCount" :disabled="busy">
                <option :value="3">{{ bi("3 题（快速测）", "3 Questions (Quick)") }}</option>
                <option :value="5">{{ bi("5 题（标准测）", "5 Questions (Standard)") }}</option>
                <option :value="8">{{ bi("8 题（强化测）", "8 Questions (Deep)") }}</option>
              </select>
            </label>
            <label class="form-field">
              <span>{{ bi("通关分数线", "Pass Score") }}</span>
              <select v-model.number="newQuizPassScore" :disabled="busy">
                <option :value="60">{{ bi("60 分及格", "60") }}</option>
                <option :value="80">{{ bi("80 分通关", "80") }}</option>
                <option :value="100">{{ bi("100 分满分", "100") }}</option>
              </select>
            </label>
          </div>
          <button class="primary-button" type="submit" :disabled="busy">
            <IconSparkles :size="16" aria-hidden="true" /> {{ bi("AI 基于手册生成随堂测验", "Generate Quiz with AI") }}
          </button>
        </form>

        <p v-if="!courses.length" class="intro">{{ bi("请先在「新销售培训营」创建并关联知识库课程。", "Create a course under Onboarding Courses first.") }}</p>
        <p v-else-if="!quizzes.length" class="intro">{{ bi("当前课程暂无随堂测验。", "No quizzes for this course yet. ") }}{{ canManage ? bi("可使用上方按钮让 AI 基于手册生成。", "Generate one with AI above.") : bi("请联系管理员出题。", "Contact an admin to add quizzes.") }}</p>

        <div v-else class="training-split">
          <ul class="training-course-list">
            <li v-for="q in quizzes" :key="q.quiz_id">
              <button class="training-course-card" :class="{ selected: activeQuizId === q.quiz_id }"
                type="button" :disabled="busy" @click="selectQuiz(q.quiz_id)">
                <div class="workspace-row-title">
                  <strong>{{ q.title }}</strong>
                  <span class="outcome" :class="q.passed ? 'pass' : 'unknown'">
                    {{ q.passed ? bi("已通关", "Passed") : bi(`通关线 ${q.pass_score} 分`, `Pass >= ${q.pass_score}`) }}
                  </span>
                </div>
                <p class="muted">{{ bi(`${q.question_count} 题`, `${q.question_count} Qs`) }} · {{ q.best_score !== null ? bi(`最高 ${q.best_score} 分`, `Best: ${q.best_score}`) : bi("未作答", "Not Attempted") }}</p>
              </button>
            </li>
          </ul>

          <div v-if="activeQuiz" class="training-course-detail">
            <div class="section-heading">
              <div>
                <h3>{{ activeQuiz.title }}</h3>
                <p class="muted">{{ bi(`共 ${activeQuiz.question_count} 题 · 及格线 ${activeQuiz.pass_score} 分`, `${activeQuiz.question_count} questions · Pass >= ${activeQuiz.pass_score}`) }}</p>
              </div>
              <button v-if="canManage" class="text-button destructive-button" type="button" :disabled="busy"
                @click="removeQuiz(activeQuiz)">
                <IconTrash :size="15" aria-hidden="true" /> {{ bi("删除测验", "Delete Quiz") }}
              </button>
            </div>

            <form class="training-quiz-form" @submit.prevent="submitAttempt">
              <div v-for="(q, idx) in activeQuiz.questions" :key="q.question_id" class="training-question-card">
                <p class="training-question-stem">{{ idx + 1 }}. {{ q.stem }}</p>
                <div class="training-options">
                  <label v-for="(opt, optIdx) in q.options" :key="optIdx" class="training-option-row">
                    <input v-model="quizAnswers[q.question_id]" type="radio" :name="q.question_id" :value="optIdx" :disabled="busy" />
                    <span>{{ String.fromCharCode(65 + optIdx) }}. {{ opt }}</span>
                  </label>
                </div>
              </div>
              <div class="b2-actions">
                <button class="primary-button" type="submit"
                  :disabled="busy || Object.keys(quizAnswers).length < activeQuiz.questions.length">
                  {{ bi("提交答卷并自动批改", "Submit & Grade") }}
                </button>
              </div>
            </form>

            <div v-if="latestAttempt" class="training-review-panel">
              <div class="section-heading">
                <h3>{{ bi(`本次成绩：${latestAttempt.score} 分（${latestAttempt.correct_count}/${latestAttempt.total_questions} 正确）`, `Score: ${latestAttempt.score} (${latestAttempt.correct_count}/${latestAttempt.total_questions} correct)`) }}</h3>
                <span class="outcome" :class="latestAttempt.passed ? 'pass' : 'fail'">
                  {{ latestAttempt.passed ? bi("已通关", "Passed") : bi("未达通关线", "Not Passed") }}
                </span>
              </div>
              <ul class="training-review-list">
                <li v-for="(rev, idx) in latestAttempt.reviews" :key="rev.question_id"
                  class="training-review-item" :class="rev.is_correct ? 'is-pass' : 'is-fail'">
                  <div class="workspace-row-title">
                    <strong>{{ bi(`第 ${idx + 1} 题`, `Q${idx + 1}`) }}：{{ rev.stem }}</strong>
                    <span class="outcome" :class="rev.is_correct ? 'pass' : 'fail'">{{ rev.is_correct ? bi("正确", "Correct") : bi("待纠正", "Incorrect") }}</span>
                  </div>
                  <p class="muted">
                    {{ bi("你的选择：", "Your answer: ") }}{{ rev.selected_index !== null ? String.fromCharCode(65 + rev.selected_index) : bi("未选", "None") }} ·
                    {{ bi("正确答案：", "Correct: ") }}{{ String.fromCharCode(65 + rev.correct_index) }}
                  </p>
                  <p>{{ rev.explanation }}</p>
                  <div class="training-source-box">
                    <strong>{{ bi(`依据手册：《${rev.source_filename}》（${rev.source_locator}）`, `Source: ${rev.source_filename} (${rev.source_locator})`) }}</strong>
                    <p class="muted">{{ rev.source_excerpt }}</p>
                  </div>
                </li>
              </ul>
            </div>

            <div v-else-if="attemptHistory.length" class="training-section-block">
              <h4>{{ bi("最近作答记录", "Recent Attempts") }}</h4>
              <ul class="training-history-list">
                <li v-for="att in attemptHistory.slice(0, 5)" :key="att.attempt_id" class="muted">
                  {{ formatDateTime(att.submitted_at) }} · {{ bi(`${att.score} 分`, `${att.score} pts`) }} ·
                  {{ att.passed ? bi("通关", "Passed") : bi("未通过", "Failed") }}（{{ bi(`对 ${att.correct_count}/${att.total_questions} 题`, `${att.correct_count}/${att.total_questions} correct`) }}）
                </li>
              </ul>
            </div>
          </div>
        </div>
      </section>
    </template>

    <!-- 3. AI 销售陪练室 -->
    <template v-else-if="activeTab === 'sparring'">
      <section class="b2-panel">
        <div class="section-heading">
          <div>
            <h2>{{ bi("AI 销售陪练室", "AI Sales Sparring") }}</h2>
            <p class="muted">{{ bi("AI 模拟真实客户挖需与技术异议，结束后对照产品手册原文给出 4 维评分与金牌示范话术。", "Practice customer discovery & objection handling with AI roleplay and cited feedback.") }}</p>
          </div>
        </div>

        <form class="training-create-box" @submit.prevent="startSparring">
          <div class="library-filters">
            <label class="form-field">
              <span>{{ bi("演练知识库", "Knowledge Base") }}</span>
              <select v-model="sparKbId" :disabled="busy">
                <option v-for="kb in bases" :key="kb.knowledge_base_id" :value="kb.knowledge_base_id">{{ kb.name }}</option>
              </select>
            </label>
            <label class="form-field">
              <span>{{ bi("对练场景", "Scenario") }}</span>
              <select v-model="sparScenario" :disabled="busy">
                <option value="vague_discovery">{{ scenarioLabels.vague_discovery }}</option>
                <option value="tech_objection">{{ scenarioLabels.tech_objection }}</option>
                <option value="custom_persona">{{ scenarioLabels.custom_persona }}</option>
              </select>
            </label>
            <label class="form-field">
              <span>{{ bi("对话轮数上限", "Max Turns") }}</span>
              <select v-model.number="sparMaxTurns" :disabled="busy">
                <option :value="3">{{ bi("3 轮快练", "3 Turns (Quick)") }}</option>
                <option :value="5">{{ bi("5 轮标准", "5 Turns (Standard)") }}</option>
                <option :value="6">{{ bi("6 轮深度", "6 Turns (Deep)") }}</option>
              </select>
            </label>
          </div>
          <div class="library-fields">
            <label class="form-field">
              <span>{{ bi("关联课程（可选）", "Linked Course (Optional)") }}</span>
              <select v-model="sparCourseId" :disabled="busy">
                <option value="">{{ bi("不限定（使用整个知识库）", "Any (Entire KB)") }}</option>
                <option v-for="c in sparCourseOptions" :key="c.course_id" :value="c.course_id">{{ c.title }}</option>
              </select>
            </label>
            <label v-if="sparScenario === 'custom_persona'" class="form-field">
              <span>{{ bi("自定义客户背景与难点", "Custom Persona & Pain Points") }}</span>
              <input v-model.trim="sparPersona" maxlength="400" required :disabled="busy"
                :placeholder="bi('如：预算紧张的新能源电池厂设备经理，担心散热和价格', 'e.g. Budget-tight EV battery plant manager worried about thermal limits')" />
            </label>
          </div>
          <button class="primary-button" type="submit" :disabled="busy">
            <IconMessageChatbot :size="16" aria-hidden="true" /> {{ bi("开启新陪练回合", "Start New Sparring Session") }}
          </button>
        </form>

        <div class="training-split">
          <ul class="training-course-list">
            <li v-if="!sparSessions.length" class="muted">{{ bi("暂无陪练历史，可在上方发起第一场陪练。", "No sparring history yet. Start a session above.") }}</li>
            <li v-for="s in sparSessions" :key="s.session_id">
              <div class="training-course-card" :class="{ selected: activeSpar?.session_id === s.session_id }">
                <button class="training-card-trigger" type="button" :disabled="busy" @click="openSparring(s.session_id)">
                  <div class="workspace-row-title">
                    <strong>{{ scenarioLabels[s.scenario_type] }}</strong>
                    <span class="outcome" :class="s.status === 'evaluated' ? 'pass' : 'unknown'">
                      {{ s.total_score !== null ? bi(`${s.total_score} 分`, `${s.total_score} pts`) : bi(`${s.sales_turn_count}/${s.max_turns} 轮`, `${s.sales_turn_count}/${s.max_turns}`) }}
                    </span>
                  </div>
                  <p class="muted">{{ s.knowledge_base_name }} · {{ formatDateTime(s.updated_at) }}</p>
                </button>
                <button class="text-button destructive-button training-mini-del" type="button" :disabled="busy"
                  :aria-label="bi('删除陪练记录', 'Delete sparring session')" @click="removeSparring(s.session_id)">
                  <IconTrash :size="14" aria-hidden="true" />
                </button>
              </div>
            </li>
          </ul>

          <div v-if="activeSpar" class="training-course-detail">
            <div class="section-heading">
              <div>
                <h3>{{ scenarioLabels[activeSpar.scenario_type] }} · {{ activeSpar.knowledge_base_name }}</h3>
                <p class="muted">{{ bi("客户画像：", "Customer Persona: ") }}{{ activeSpar.customer_persona }}</p>
              </div>
              <span class="outcome" :class="activeSpar.status === 'evaluated' ? 'pass' : 'unknown'">
                {{ activeSpar.status === 'evaluated' ? bi("已评分", "Evaluated") : bi(`第 ${activeSpar.sales_turn_count}/${activeSpar.max_turns} 轮`, `Turn ${activeSpar.sales_turn_count}/${activeSpar.max_turns}`) }}
              </span>
            </div>

            <div class="training-chat-box">
              <div v-for="turn in activeSpar.turns" :key="turn.sequence"
                class="training-bubble" :class="turn.role === 'sales' ? 'is-sales' : 'is-customer'">
                <span class="training-bubble-role">{{ turn.role === 'sales' ? bi("我（销售）", "You (Sales)") : bi("AI 客户", "AI Customer") }}</span>
                <p>{{ turn.content }}</p>
              </div>
            </div>

            <form v-if="activeSpar.status === 'active'" class="training-spar-composer" @submit.prevent="sendSparringMessage">
              <textarea v-model.trim="sparInput" rows="3" maxlength="2000"
                :disabled="busy || activeSpar.sales_turn_count >= activeSpar.max_turns"
                :placeholder="activeSpar.sales_turn_count >= activeSpar.max_turns ? bi('已达到轮数上限，请点击右侧按钮生成评分报告', 'Max turns reached. Click evaluate to score.') : bi('输入你的回复话术（建议先挖需再报核心参数）…', 'Enter your sales pitch (discover needs before specs)…')" />
              <div class="b2-actions">
                <button class="primary-button" type="submit"
                  :disabled="busy || !sparInput.trim() || activeSpar.sales_turn_count >= activeSpar.max_turns">
                  <IconSend :size="15" aria-hidden="true" /> {{ bi("发送回复", "Send Reply") }}
                </button>
                <button class="text-button" type="button" :disabled="busy || activeSpar.sales_turn_count < 1"
                  @click="evaluateSparring">
                  <IconSparkles :size="15" aria-hidden="true" /> {{ bi("结束陪练并生成 AI 评分报告", "End & Evaluate") }}
                </button>
              </div>
            </form>

            <div v-if="activeSpar.evaluation" class="training-eval-panel">
              <div class="section-heading">
                <h3>{{ bi("AI 实战评分报告", "AI Sparring Evaluation") }}</h3>
                <strong class="training-total-score">{{ activeSpar.evaluation.total_score }} / 100</strong>
              </div>
              <div class="training-score-bars">
                <div class="training-score-item">
                  <span>{{ bi("参数准确性（手册对照）：", "Spec Accuracy: ") }}<strong>{{ activeSpar.evaluation.parameter_accuracy }}</strong></span>
                  <div class="training-bar"><div :style="{ width: activeSpar.evaluation.parameter_accuracy + '%' }" /></div>
                </div>
                <div class="training-score-item">
                  <span>{{ bi("需求挖掘完整度：", "Discovery Completeness: ") }}<strong>{{ activeSpar.evaluation.discovery_completeness }}</strong></span>
                  <div class="training-bar"><div :style="{ width: activeSpar.evaluation.discovery_completeness + '%' }" /></div>
                </div>
                <div class="training-score-item">
                  <span>{{ bi("异议应对专业度：", "Objection Handling: ") }}<strong>{{ activeSpar.evaluation.objection_handling }}</strong></span>
                  <div class="training-bar"><div :style="{ width: activeSpar.evaluation.objection_handling + '%' }" /></div>
                </div>
              </div>
              <div class="training-guide-grid">
                <div class="training-guide-card">
                  <h4>{{ bi("表现亮点", "Strengths") }}</h4>
                  <ul>
                    <li v-for="(item, idx) in activeSpar.evaluation.strengths" :key="idx">{{ item }}</li>
                  </ul>
                </div>
                <div class="training-guide-card">
                  <h4>{{ bi("薄弱点与改进建议", "Areas to Improve") }}</h4>
                  <ul>
                    <li v-for="(item, idx) in activeSpar.evaluation.weaknesses" :key="idx">{{ item }}</li>
                  </ul>
                </div>
              </div>
              <div v-if="activeSpar.evaluation.gold_responses.length" class="training-section-block">
                <h4>{{ bi("金牌示范话术", "Gold-Standard Scripts") }}</h4>
                <div v-for="(gold, idx) in activeSpar.evaluation.gold_responses" :key="idx" class="training-source-box">
                  <strong>{{ gold.point }}</strong>
                  <p>{{ gold.recommended_reply }}</p>
                  <p v-if="gold.source_filename" class="muted">{{ bi(`引用：《${gold.source_filename}》· ${gold.source_locator}`, `Ref: ${gold.source_filename} · ${gold.source_locator}`) }}</p>
                </div>
              </div>
            </div>
          </div>
          <p v-else class="intro">{{ bi("选择左侧已有陪练记录，或在上方创建新陪练回合。", "Select a sparring session on the left or start a new one above.") }}</p>
        </div>
      </section>
    </template>

    <!-- 4. 管理员：培训与选型看板 -->
    <template v-else-if="activeTab === 'dashboard' && canManage">
      <section class="b2-panel training-dashboard-panel" :aria-label="bi('培训通关与选型洞察看板', 'Training & Insights Dashboard')">
        <header class="training-dash-header">
          <div class="training-dash-heading">
            <h2>{{ bi("培训通关与选型洞察看板", "Training & Insights Dashboard") }}</h2>
            <p class="muted">{{ bi("实时汇总销售团队必修课通关情况、AI 陪练能力短板及选型高频缺口。", "Live team course progress, sparring scores, and retrieval knowledge gaps.") }}</p>
          </div>
          <div class="training-dash-controls">
            <select
              v-model.number="dashboardDays"
              class="training-dash-select"
              :aria-label="bi('选择选型洞察时间范围', 'Select insights window')"
              :disabled="busy || dashboardRefreshing"
              @change="refreshDashboard"
            >
              <option :value="7">{{ bi("近 7 天选型洞察", "Last 7 Days") }}</option>
              <option :value="30">{{ bi("近 30 天选型洞察", "Last 30 Days") }}</option>
              <option :value="90">{{ bi("近 90 天选型洞察", "Last 90 Days") }}</option>
            </select>
            <button
              class="text-button training-refresh-btn"
              type="button"
              :disabled="busy || dashboardRefreshing"
              :aria-busy="dashboardRefreshing ? 'true' : undefined"
              @click="refreshDashboard"
            >
              <IconRefresh :size="15" :class="{ 'is-spinning': dashboardRefreshing }" aria-hidden="true" />
              <span>{{ dashboardRefreshing ? bi("刷新中…", "Refreshing…") : bi("刷新数据", "Refresh") }}</span>
            </button>
          </div>
        </header>

        <template v-if="dashboard">
          <!-- 层2：核心数据指标卡 -->
          <div class="training-kpi-grid" role="region" :aria-label="bi('核心运营指标', 'Key Metrics')">
            <article class="training-kpi-card is-neutral">
              <div class="training-kpi-head">
                <span class="training-kpi-label">{{ bi("销售账号总数", "Sales Accounts") }}</span>
                <span class="training-kpi-badge">{{ bi("团队规模", "Team Size") }}</span>
              </div>
              <strong class="training-kpi-value">{{ dashboard.overview.total_sales_members }}</strong>
            </article>

            <article class="training-kpi-card" :class="'is-' + rateKpiMeta(dashboard.overview.avg_course_completion_rate).tone">
              <div class="training-kpi-head">
                <span class="training-kpi-label">{{ bi("必修课平均完成率", "Avg Course Completion") }}</span>
                <span class="training-kpi-badge">{{ rateKpiMeta(dashboard.overview.avg_course_completion_rate).badge }}</span>
              </div>
              <strong class="training-kpi-value">{{ Math.round(dashboard.overview.avg_course_completion_rate * 100) }}%</strong>
            </article>

            <article class="training-kpi-card" :class="'is-' + rateKpiMeta(dashboard.overview.quiz_pass_rate).tone">
              <div class="training-kpi-head">
                <span class="training-kpi-label">{{ bi("随堂测验平均通关率", "Avg Quiz Pass Rate") }}</span>
                <span class="training-kpi-badge">{{ rateKpiMeta(dashboard.overview.quiz_pass_rate).badge }}</span>
              </div>
              <strong class="training-kpi-value">{{ Math.round(dashboard.overview.quiz_pass_rate * 100) }}%</strong>
            </article>

            <article class="training-kpi-card" :class="'is-' + scoreKpiMeta(dashboard.overview.avg_sparring_score).tone">
              <div class="training-kpi-head">
                <span class="training-kpi-label">{{ bi("AI 陪练平均得分", "Avg Sparring Score") }}</span>
                <span class="training-kpi-badge">{{ scoreKpiMeta(dashboard.overview.avg_sparring_score).badge }}</span>
              </div>
              <strong class="training-kpi-value">{{ dashboard.overview.avg_sparring_score ?? "—" }}</strong>
            </article>
          </div>

          <!-- 层3：「成员学习与陪练进度」表格 -->
          <section class="training-dash-section" :aria-label="bi('成员学习与陪练进度', 'Member Progress')">
            <h3 class="training-section-title">{{ bi("成员学习与陪练进度", "Member Progress") }}</h3>
            <div
              class="training-table-shell"
              :class="{ 'is-scrolled-left': tableScrolledLeft, 'has-scroll-right': tableCanScrollRight }"
            >
              <div
                ref="tableWrapRef"
                class="training-table-wrap"
                @scroll.passive="syncTableScrollState"
              >
                <table class="training-table">
                  <thead>
                    <tr>
                      <th scope="col" class="col-nowrap col-sticky">{{ bi("成员账号", "Username") }}</th>
                      <th scope="col" class="col-nowrap">{{ bi("角色", "Role") }}</th>
                      <th scope="col" class="col-nowrap">{{ bi("必修课完成", "Courses") }}</th>
                      <th scope="col" class="col-nowrap">{{ bi("测验通过 / 均分", "Quizzes / Avg") }}</th>
                      <th scope="col" class="col-nowrap">{{ bi("陪练次数 / 均分", "Sparring / Avg") }}</th>
                      <th scope="col" class="col-weak">{{ bi("高频薄弱项", "Weak Topics") }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="m in dashboard.members" :key="m.user_id">
                      <td class="col-nowrap col-sticky"><strong>{{ m.username }}</strong></td>
                      <td class="col-nowrap">{{ m.role === 'admin' ? bi('管理员', 'Admin') : (m.role === 'sales' ? bi('销售', 'Sales') : bi('只读', 'Viewer')) }}</td>
                      <td class="col-nowrap">{{ m.completed_courses }} / {{ m.total_required_courses }}（{{ Math.round(m.completion_rate * 100) }}%）</td>
                      <td class="col-nowrap">{{ bi(`${m.passed_quizzes} 门`, `${m.passed_quizzes}`) }} / {{ m.best_avg_quiz_score ?? "—" }}{{ bi(" 分", "") }}</td>
                      <td class="col-nowrap">{{ bi(`${m.sparring_sessions} 次`, `${m.sparring_sessions}`) }} / {{ m.avg_sparring_score ?? "—" }}{{ bi(" 分", "") }}</td>
                      <td class="col-weak">
                        <ul v-if="formatWeakTopics(m.weak_topics).length" class="training-weak-list">
                          <li v-for="(topic, idx) in formatWeakTopics(m.weak_topics)" :key="idx">{{ topic }}</li>
                        </ul>
                        <span v-else class="muted">{{ bi("暂无", "None") }}</span>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          </section>

          <!-- 层4：底部双区选型洞察 -->
          <div class="training-insights-grid">
            <section class="training-insight-card" :aria-label="bi('高频选型需求 Top', 'Top Selection Queries')">
              <div class="training-insight-head">
                <h3 class="training-section-title">{{ bi("高频选型需求 Top", "Top Selection Queries") }}</h3>
                <span class="training-insight-summary">
                  {{ bi(`近 ${dashboard.retrieval_insights.window_days} 天共 ${dashboard.retrieval_insights.total_queries} 次`, `${dashboard.retrieval_insights.total_queries} queries / ${dashboard.retrieval_insights.window_days}d`) }}
                </span>
              </div>
              <p v-if="!dashboard.retrieval_insights.hot_queries.length" class="muted">{{ bi("暂无选型检索日志。", "No selection retrieval logs yet.") }}</p>
              <ul v-else class="training-insight-list">
                <li v-for="(item, idx) in dashboard.retrieval_insights.hot_queries" :key="idx" class="training-insight-item">
                  <p class="training-insight-query">{{ item.query_preview }}</p>
                  <div class="training-insight-meta">
                    <span class="training-meta-chip">{{ bi(`${item.count} 次提问`, `${item.count} asks`) }}</span>
                    <span class="training-meta-chip">{{ bi(`平均命中 ${item.avg_hit_count} 条`, `Avg ${item.avg_hit_count} hits`) }}</span>
                  </div>
                </li>
              </ul>
            </section>

            <section class="training-insight-card" :aria-label="bi('零命中资料缺口', 'Zero-Hit Knowledge Gaps')">
              <div class="training-insight-head">
                <h3 class="training-section-title">{{ bi("零命中 / 资料缺口问题", "Zero-Hit Knowledge Gaps") }}</h3>
                <span class="training-insight-summary is-warn">
                  {{ bi("零命中率", "Zero-Hit Rate") }} {{ Math.round(dashboard.retrieval_insights.zero_hit_rate * 100) }}%
                </span>
              </div>
              <p v-if="!dashboard.retrieval_insights.zero_hit_gaps.length" class="muted">{{ bi("当前周期暂无零命中缺口，知识库覆盖良好。", "No zero-hit knowledge gaps in this window.") }}</p>
              <ul v-else class="training-insight-list">
                <li v-for="(item, idx) in dashboard.retrieval_insights.zero_hit_gaps" :key="idx" class="training-insight-item">
                  <p class="training-insight-query">{{ item.query_preview }}</p>
                  <div class="training-insight-meta">
                    <span class="training-meta-chip">{{ bi(`缺口 ${item.count} 次`, `${item.count} miss(es)`) }}</span>
                    <span class="training-gap-badge">{{ bi("待补齐资料", "Docs Needed") }}</span>
                  </div>
                </li>
              </ul>
            </section>
          </div>
        </template>
      </section>
    </template>
  </section>
</template>
