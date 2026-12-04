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

type TrainingTab = "courses" | "quizzes" | "sparring" | "dashboard";

const props = defineProps<{ canManage: boolean; accountScope?: string }>();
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

const scenarioLabels: Record<SparringScenarioType, string> = {
  vague_discovery: "模糊需求挖需",
  tech_objection: "技术参数异议攻防",
  custom_persona: "自定义客户画像",
};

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
      name: "默认知识库",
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
    notice.value = `已创建课程「${created.title}」，可点击「AI 提炼卖点讲义」自动生成导学。`;
  });
}

async function generateStudyGuide(course: CourseDetail) {
  await runAction(async () => {
    const updated = await trainingApi.generateStudyGuide(course.course_id);
    selectedCourse.value = updated;
    courses.value = await trainingApi.listCourses();
    notice.value = "AI 已依据已发布手册完成核心卖点讲义提炼。";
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
    notice.value = next ? "已标记为完成学习。" : "已取消完成标记。";
  });
}

async function removeCourse(course: CourseDetail) {
  if (!window.confirm(`确认删除课程「${course.title}」及其关联测验记录？此操作不可恢复。`)) return;
  await runAction(async () => {
    await trainingApi.deleteCourse(course.course_id);
    selectedCourse.value = null;
    await loadBasesAndCourses();
    notice.value = `已删除课程「${course.title}」。`;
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
    notice.value = `已从产品手册生成 ${created.question_count} 道随堂测验题。`;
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
      ? `测验得分 ${result.score} 分，恭喜通关！`
      : `测验得分 ${result.score} 分，未达到 ${result.pass_score} 分通关线，请查看错题关联的手册原文后重考。`;
  });
}

async function removeQuiz(quiz: QuizDetail) {
  if (!window.confirm(`确认删除测验「${quiz.title}」？`)) return;
  await runAction(async () => {
    await trainingApi.deleteQuiz(quiz.quiz_id);
    await loadQuizzes(quizCourseId.value);
    notice.value = "已删除测验。";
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
    notice.value = "AI 客户已进入对话状态，请开始你的需求挖掘与推荐回应。";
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
    notice.value = "AI 陪练评估报告已生成，请查看得分与金牌示范话术。";
  }, { isAi: true });
}

async function removeSparring(sessionId: string) {
  await runAction(async () => {
    await trainingApi.deleteSparringSession(sessionId);
    if (activeSpar.value?.session_id === sessionId) activeSpar.value = null;
    await loadSparringList();
    notice.value = "已删除陪练记录。";
  });
}

// ── 管理员看板与视口滚动辅助 ────────────────────────────────────────────────

type KpiTone = "good" | "warn" | "low" | "neutral";

function rateKpiMeta(rate: number): { tone: KpiTone; badge: string } {
  if (rate >= 0.8) return { tone: "good", badge: "已达标" };
  if (rate >= 0.5) return { tone: "warn", badge: "待跟进" };
  return { tone: "low", badge: "偏低" };
}

function scoreKpiMeta(score: number | null): { tone: KpiTone; badge: string } {
  if (score === null) return { tone: "neutral", badge: "待积累" };
  if (score >= 80) return { tone: "good", badge: "优秀" };
  if (score >= 60) return { tone: "warn", badge: "待提升" };
  return { tone: "low", badge: "偏低" };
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
          <IconSchool :size="16" aria-hidden="true" /><span>新销售培训营</span>
        </button>
        <button class="training-tab" :class="{ active: activeTab === 'quizzes' }" role="tab"
          :aria-selected="activeTab === 'quizzes'" type="button" @click="switchTab('quizzes')">
          <IconTrophy :size="16" aria-hidden="true" /><span>随堂闯关测验</span>
        </button>
        <button class="training-tab" :class="{ active: activeTab === 'sparring' }" role="tab"
          :aria-selected="activeTab === 'sparring'" type="button" @click="switchTab('sparring')">
          <IconMessageChatbot :size="16" aria-hidden="true" /><span>AI 销售陪练室</span>
        </button>
        <button v-if="canManage" class="training-tab" :class="{ active: activeTab === 'dashboard' }" role="tab"
          :aria-selected="activeTab === 'dashboard'" type="button" @click="switchTab('dashboard')">
          <IconChartBar :size="16" aria-hidden="true" /><span>培训与选型看板</span>
        </button>
      </div>
    </div>

    <p v-if="error" class="b1-error" role="alert">{{ error }}</p>
    <p v-else-if="aiBusy" class="intro" role="status">正在调用 AI 模型结合已发布产品手册处理，请稍候…</p>
    <p v-else-if="notice" class="feedback" role="status">{{ notice }}</p>
    <p v-if="loading" class="intro" role="status">正在读取培训与知识库数据…</p>

    <!-- 1. 新销售培训营 -->
    <template v-else-if="activeTab === 'courses'">
      <section class="b2-panel training-courses-panel" aria-label="产品培训课程">
        <header class="training-dash-header">
          <div class="training-dash-heading">
            <h2>产品培训课程</h2>
            <p class="muted">直接绑定知识库已发布产品手册与课件，由 AI 自动提炼核心卖点与选型红线。</p>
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
              <span>{{ showCreateCourse ? "收起表单" : "新建培训课程" }}</span>
            </button>
            <button
              class="text-button training-refresh-btn"
              type="button"
              :disabled="busy || coursesRefreshing"
              :aria-busy="coursesRefreshing ? 'true' : undefined"
              @click="refreshCourses"
            >
              <IconRefresh :size="15" :class="{ 'is-spinning': coursesRefreshing }" aria-hidden="true" />
              <span>{{ coursesRefreshing ? "刷新中…" : "刷新" }}</span>
            </button>
          </div>
        </header>

        <form v-if="canManage && showCreateCourse" class="training-create-box" @submit.prevent="createCourse">
          <div class="library-fields">
            <label class="form-field">
              <span>课程名称</span>
              <input v-model.trim="courseTitle" maxlength="120" required :disabled="busy" placeholder="如：工控整机核心卖点与选型必修课" />
            </label>
            <label class="form-field">
              <span>关联知识库</span>
              <select v-model="courseKbId" :disabled="busy">
                <option v-for="kb in bases" :key="kb.knowledge_base_id" :value="kb.knowledge_base_id">
                  {{ kb.name }}
                </option>
              </select>
            </label>
          </div>
          <label class="form-field">
            <span>课程简介</span>
            <input v-model.trim="courseDescription" maxlength="1000" :disabled="busy" placeholder="说明面向哪类销售、重点掌握哪些型号与应用场景" />
          </label>
          <div class="training-doc-picker">
            <span class="muted">限定资料范围（不勾选则默认关联该知识库全部已发布资料）：</span>
            <p v-if="!publishedCourseDocs.length" class="muted">当前知识库暂无已发布资料，请先到「资料库」发布文档。</p>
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
              <span>设为新销售必修课</span>
            </label>
            <button class="primary-button" type="submit" :disabled="busy || !courseTitle.trim()">保存课程</button>
          </div>
        </form>

        <p v-if="!courses.length" class="intro">
          {{ canManage ? "暂无培训课程，点击上方「新建培训课程」绑定知识库即可开课。" : "管理员暂未发布培训课程，可先前往「AI 销售陪练室」进行实战练习。" }}
        </p>

        <div v-else class="training-courses-split">
          <aside class="training-course-aside" aria-label="课程目录">
            <div class="training-aside-head">
              <span class="training-aside-label">课程目录</span>
              <span class="training-aside-count">{{ courses.length }} 门</span>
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
                      {{ item.completed ? "已学完" : (item.required ? "必修" : "选修") }}
                    </span>
                  </div>
                  <p class="training-course-kb">{{ item.knowledge_base_name }}</p>
                  <div class="training-course-stats">
                    <span>{{ item.document_count }} 份资料</span>
                    <span aria-hidden="true">·</span>
                    <span>{{ item.quiz_count }} 套测验</span>
                  </div>
                </button>
              </li>
            </ul>
          </aside>

          <article v-if="selectedCourse" class="training-course-detail" aria-label="课程详情与导学讲义">
            <header class="training-detail-header">
              <div class="training-detail-title-group">
                <h3>{{ selectedCourse.title }}</h3>
                <p class="muted">{{ selectedCourse.knowledge_base_name }} · {{ selectedCourse.description || "暂无课程简介" }}</p>
              </div>

              <div class="training-detail-actions">
                <div class="training-detail-actions-main">
                  <button
                    class="text-button training-btn-guide"
                    type="button"
                    :disabled="busy"
                    @click="quizCourseId = selectedCourse.course_id; switchTab('quizzes')"
                  >
                    <span>前往随堂测验</span>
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
                    <span>{{ selectedCourse.progress.completed ? "已完成学习" : "标记为已学完" }}</span>
                  </button>
                  <button
                    v-if="canManage"
                    class="text-button training-btn-subtle"
                    type="button"
                    :disabled="busy"
                    @click="generateStudyGuide(selectedCourse)"
                  >
                    <IconSparkles :size="15" aria-hidden="true" />
                    <span>{{ selectedCourse.study_guide ? "重新生成 AI 讲义" : "AI 提炼卖点讲义" }}</span>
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
                    <span>删除</span>
                  </button>
                </div>
              </div>
            </header>

            <section class="training-attachments-block" aria-label="关联产品手册与课件">
              <h4 class="training-detail-subtitle">关联产品手册与课件</h4>
              <p v-if="!selectedCourse.bound_documents.length" class="muted">当前关联知识库下暂无已发布文档。</p>
              <div v-else class="training-attachment-list">
                <button
                  v-for="doc in selectedCourse.bound_documents"
                  :key="doc.document_id + '/' + doc.version"
                  class="training-attachment-card"
                  type="button"
                  :disabled="busy"
                  @click="downloadBoundDoc(doc)"
                >
                  <span class="training-attachment-icon">
                    <IconFileText :size="17" aria-hidden="true" />
                  </span>
                  <span class="training-attachment-info">
                    <strong class="training-attachment-name">{{ doc.filename || doc.document_id }}</strong>
                    <span class="training-attachment-meta">版本 {{ doc.version }} · 点击下载原件</span>
                  </span>
                  <span class="training-attachment-dl">
                    <IconDownload :size="15" aria-hidden="true" />
                  </span>
                </button>
              </div>
            </section>

            <div v-if="selectedCourse.study_guide" class="training-guide-grid">
              <section class="training-guide-card training-guide-full is-overview" aria-label="核心价值定位">
                <h4 class="training-detail-subtitle">核心价值定位</h4>
                <p class="training-guide-overview-text">{{ selectedCourse.study_guide.summary }}</p>
              </section>

              <section class="training-guide-card" aria-label="核心卖点提炼">
                <h4 class="training-detail-subtitle">核心卖点提炼</h4>
                <ul class="training-guide-list">
                  <li v-for="(pt, idx) in selectedCourse.study_guide.key_selling_points" :key="idx">{{ pt }}</li>
                </ul>
              </section>

              <section class="training-guide-card" aria-label="典型适用场景">
                <h4 class="training-detail-subtitle">典型适用场景</h4>
                <ul class="training-guide-list">
                  <li v-for="(sc, idx) in selectedCourse.study_guide.typical_scenarios" :key="idx">{{ sc }}</li>
                </ul>
              </section>

              <section class="training-guide-card training-guide-full is-redline" aria-label="选型红线与注意事项">
                <h4 class="training-detail-subtitle training-redline-title">
                  <IconAlertTriangle :size="16" aria-hidden="true" />
                  <span>选型红线与注意事项</span>
                </h4>
                <ul class="training-guide-list">
                  <li v-for="(rl, idx) in selectedCourse.study_guide.red_lines" :key="idx">{{ rl }}</li>
                </ul>
              </section>

              <section
                v-if="selectedCourse.study_guide.citations.length"
                class="training-citations-block training-guide-full"
                aria-label="手册原文引用依据"
              >
                <div class="training-citations-head">
                  <h4 class="training-detail-subtitle">手册原文引用依据</h4>
                  <span class="muted">共 {{ selectedCourse.study_guide.citations.length }} 条来源</span>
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
                      ? "收起部分引用"
                      : `展开全部 ${selectedCourse.study_guide.citations.length} 条原文引用` }}
                  </span>
                </button>
              </section>
            </div>
            <p v-else class="intro">尚未生成 AI 卖点导学讲义。{{ canManage ? "点击上方「AI 提炼卖点讲义」自动生成。" : "可直接下载上方原件资料学习。" }}</p>
          </article>
        </div>
      </section>
    </template>

    <!-- 2. 随堂闯关测验 -->
    <template v-else-if="activeTab === 'quizzes'">
      <section class="b2-panel">
        <div class="section-heading">
          <div>
            <h2>随堂闯关测验</h2>
            <p class="muted">题目严格源自绑定产品手册片段；答错后即时展示对应产品手册出处与原文。</p>
          </div>
          <label class="form-field training-inline-select">
            <span>选择课程</span>
            <select v-model="quizCourseId" :disabled="busy || !courses.length">
              <option v-for="c in courses" :key="c.course_id" :value="c.course_id">{{ c.title }}</option>
            </select>
          </label>
        </div>

        <form v-if="canManage && quizCourseId" class="training-create-box" @submit.prevent="generateQuiz">
          <div class="library-filters">
            <label class="form-field">
              <span>测验名称（可选）</span>
              <input v-model.trim="newQuizTitle" maxlength="120" :disabled="busy" placeholder="默认按课程名称自动命名" />
            </label>
            <label class="form-field">
              <span>题目数量</span>
              <select v-model.number="newQuizCount" :disabled="busy">
                <option :value="3">3 题（快速测）</option>
                <option :value="5">5 题（标准测）</option>
                <option :value="8">8 题（强化测）</option>
              </select>
            </label>
            <label class="form-field">
              <span>通关分数线</span>
              <select v-model.number="newQuizPassScore" :disabled="busy">
                <option :value="60">60 分及格</option>
                <option :value="80">80 分通关</option>
                <option :value="100">100 分满分</option>
              </select>
            </label>
          </div>
          <button class="primary-button" type="submit" :disabled="busy">
            <IconSparkles :size="16" aria-hidden="true" /> AI 基于手册生成随堂测验
          </button>
        </form>

        <p v-if="!courses.length" class="intro">请先在「新销售培训营」创建并关联知识库课程。</p>
        <p v-else-if="!quizzes.length" class="intro">当前课程暂无随堂测验。{{ canManage ? "可使用上方按钮让 AI 基于手册生成。" : "请联系管理员出题。" }}</p>

        <div v-else class="training-split">
          <ul class="training-course-list">
            <li v-for="q in quizzes" :key="q.quiz_id">
              <button class="training-course-card" :class="{ selected: activeQuizId === q.quiz_id }"
                type="button" :disabled="busy" @click="selectQuiz(q.quiz_id)">
                <div class="workspace-row-title">
                  <strong>{{ q.title }}</strong>
                  <span class="outcome" :class="q.passed ? 'pass' : 'unknown'">
                    {{ q.passed ? "已通关" : `通关线 ${q.pass_score} 分` }}
                  </span>
                </div>
                <p class="muted">{{ q.question_count }} 题 · {{ q.best_score !== null ? `最高 ${q.best_score} 分` : "未作答" }}</p>
              </button>
            </li>
          </ul>

          <div v-if="activeQuiz" class="training-course-detail">
            <div class="section-heading">
              <div>
                <h3>{{ activeQuiz.title }}</h3>
                <p class="muted">共 {{ activeQuiz.question_count }} 题 · 及格线 {{ activeQuiz.pass_score }} 分</p>
              </div>
              <button v-if="canManage" class="text-button destructive-button" type="button" :disabled="busy"
                @click="removeQuiz(activeQuiz)">
                <IconTrash :size="15" aria-hidden="true" /> 删除测验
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
                  提交答卷并自动批改
                </button>
              </div>
            </form>

            <div v-if="latestAttempt" class="training-review-panel">
              <div class="section-heading">
                <h3>本次成绩：{{ latestAttempt.score }} 分（{{ latestAttempt.correct_count }}/{{ latestAttempt.total_questions }} 正确）</h3>
                <span class="outcome" :class="latestAttempt.passed ? 'pass' : 'fail'">
                  {{ latestAttempt.passed ? "已通关" : "未达通关线" }}
                </span>
              </div>
              <ul class="training-review-list">
                <li v-for="(rev, idx) in latestAttempt.reviews" :key="rev.question_id"
                  class="training-review-item" :class="rev.is_correct ? 'is-pass' : 'is-fail'">
                  <div class="workspace-row-title">
                    <strong>第 {{ idx + 1 }} 题：{{ rev.stem }}</strong>
                    <span class="outcome" :class="rev.is_correct ? 'pass' : 'fail'">{{ rev.is_correct ? "正确" : "待纠正" }}</span>
                  </div>
                  <p class="muted">
                    你的选择：{{ rev.selected_index !== null ? String.fromCharCode(65 + rev.selected_index) : "未选" }} ·
                    正确答案：{{ String.fromCharCode(65 + rev.correct_index) }}
                  </p>
                  <p>{{ rev.explanation }}</p>
                  <div class="training-source-box">
                    <strong>依据手册：《{{ rev.source_filename }}》（{{ rev.source_locator }}）</strong>
                    <p class="muted">{{ rev.source_excerpt }}</p>
                  </div>
                </li>
              </ul>
            </div>

            <div v-else-if="attemptHistory.length" class="training-section-block">
              <h4>最近作答记录</h4>
              <ul class="training-history-list">
                <li v-for="att in attemptHistory.slice(0, 5)" :key="att.attempt_id" class="muted">
                  {{ new Date(att.submitted_at).toLocaleString("zh-CN") }} · {{ att.score }} 分 ·
                  {{ att.passed ? "通关" : "未通过" }}（对 {{ att.correct_count }}/{{ att.total_questions }} 题）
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
            <h2>AI 销售陪练室</h2>
            <p class="muted">AI 模拟真实客户挖需与技术异议，结束后对照产品手册原文给出 4 维评分与金牌示范话术。</p>
          </div>
        </div>

        <form class="training-create-box" @submit.prevent="startSparring">
          <div class="library-filters">
            <label class="form-field">
              <span>演练知识库</span>
              <select v-model="sparKbId" :disabled="busy">
                <option v-for="kb in bases" :key="kb.knowledge_base_id" :value="kb.knowledge_base_id">{{ kb.name }}</option>
              </select>
            </label>
            <label class="form-field">
              <span>对练场景</span>
              <select v-model="sparScenario" :disabled="busy">
                <option value="vague_discovery">模糊需求挖需</option>
                <option value="tech_objection">技术参数异议攻防</option>
                <option value="custom_persona">自定义客户画像</option>
              </select>
            </label>
            <label class="form-field">
              <span>对话轮数上限</span>
              <select v-model.number="sparMaxTurns" :disabled="busy">
                <option :value="3">3 轮快练</option>
                <option :value="5">5 轮标准</option>
                <option :value="6">6 轮深度</option>
              </select>
            </label>
          </div>
          <div class="library-fields">
            <label class="form-field">
              <span>关联课程（可选）</span>
              <select v-model="sparCourseId" :disabled="busy">
                <option value="">不限定（使用整个知识库）</option>
                <option v-for="c in sparCourseOptions" :key="c.course_id" :value="c.course_id">{{ c.title }}</option>
              </select>
            </label>
            <label v-if="sparScenario === 'custom_persona'" class="form-field">
              <span>自定义客户背景与难点</span>
              <input v-model.trim="sparPersona" maxlength="400" required :disabled="busy"
                placeholder="如：预算紧张的新能源电池厂设备经理，担心散热和价格" />
            </label>
          </div>
          <button class="primary-button" type="submit" :disabled="busy">
            <IconMessageChatbot :size="16" aria-hidden="true" /> 开启新陪练回合
          </button>
        </form>

        <div class="training-split">
          <ul class="training-course-list">
            <li v-if="!sparSessions.length" class="muted">暂无陪练历史，可在上方发起第一场陪练。</li>
            <li v-for="s in sparSessions" :key="s.session_id">
              <div class="training-course-card" :class="{ selected: activeSpar?.session_id === s.session_id }">
                <button class="training-card-trigger" type="button" :disabled="busy" @click="openSparring(s.session_id)">
                  <div class="workspace-row-title">
                    <strong>{{ scenarioLabels[s.scenario_type] }}</strong>
                    <span class="outcome" :class="s.status === 'evaluated' ? 'pass' : 'unknown'">
                      {{ s.total_score !== null ? `${s.total_score} 分` : `${s.sales_turn_count}/${s.max_turns} 轮` }}
                    </span>
                  </div>
                  <p class="muted">{{ s.knowledge_base_name }} · {{ new Date(s.updated_at).toLocaleString("zh-CN") }}</p>
                </button>
                <button class="text-button destructive-button training-mini-del" type="button" :disabled="busy"
                  aria-label="删除陪练记录" @click="removeSparring(s.session_id)">
                  <IconTrash :size="14" aria-hidden="true" />
                </button>
              </div>
            </li>
          </ul>

          <div v-if="activeSpar" class="training-course-detail">
            <div class="section-heading">
              <div>
                <h3>{{ scenarioLabels[activeSpar.scenario_type] }} · {{ activeSpar.knowledge_base_name }}</h3>
                <p class="muted">客户画像：{{ activeSpar.customer_persona }}</p>
              </div>
              <span class="outcome" :class="activeSpar.status === 'evaluated' ? 'pass' : 'unknown'">
                {{ activeSpar.status === 'evaluated' ? "已评分" : `第 ${activeSpar.sales_turn_count}/${activeSpar.max_turns} 轮` }}
              </span>
            </div>

            <div class="training-chat-box">
              <div v-for="turn in activeSpar.turns" :key="turn.sequence"
                class="training-bubble" :class="turn.role === 'sales' ? 'is-sales' : 'is-customer'">
                <span class="training-bubble-role">{{ turn.role === 'sales' ? "我（销售）" : "AI 客户" }}</span>
                <p>{{ turn.content }}</p>
              </div>
            </div>

            <form v-if="activeSpar.status === 'active'" class="training-spar-composer" @submit.prevent="sendSparringMessage">
              <textarea v-model.trim="sparInput" rows="3" maxlength="2000"
                :disabled="busy || activeSpar.sales_turn_count >= activeSpar.max_turns"
                :placeholder="activeSpar.sales_turn_count >= activeSpar.max_turns ? '已达到轮数上限，请点击右侧按钮生成评分报告' : '输入你的回复话术（建议先挖需再报核心参数）…'" />
              <div class="b2-actions">
                <button class="primary-button" type="submit"
                  :disabled="busy || !sparInput.trim() || activeSpar.sales_turn_count >= activeSpar.max_turns">
                  <IconSend :size="15" aria-hidden="true" /> 发送回复
                </button>
                <button class="text-button" type="button" :disabled="busy || activeSpar.sales_turn_count < 1"
                  @click="evaluateSparring">
                  <IconSparkles :size="15" aria-hidden="true" /> 结束陪练并生成 AI 评分报告
                </button>
              </div>
            </form>

            <div v-if="activeSpar.evaluation" class="training-eval-panel">
              <div class="section-heading">
                <h3>AI 实战评分报告</h3>
                <strong class="training-total-score">{{ activeSpar.evaluation.total_score }} / 100</strong>
              </div>
              <div class="training-score-bars">
                <div class="training-score-item">
                  <span>参数准确性（手册对照）：<strong>{{ activeSpar.evaluation.parameter_accuracy }}</strong></span>
                  <div class="training-bar"><div :style="{ width: activeSpar.evaluation.parameter_accuracy + '%' }" /></div>
                </div>
                <div class="training-score-item">
                  <span>需求挖掘完整度：<strong>{{ activeSpar.evaluation.discovery_completeness }}</strong></span>
                  <div class="training-bar"><div :style="{ width: activeSpar.evaluation.discovery_completeness + '%' }" /></div>
                </div>
                <div class="training-score-item">
                  <span>异议应对专业度：<strong>{{ activeSpar.evaluation.objection_handling }}</strong></span>
                  <div class="training-bar"><div :style="{ width: activeSpar.evaluation.objection_handling + '%' }" /></div>
                </div>
              </div>
              <div class="training-guide-grid">
                <div class="training-guide-card">
                  <h4>表现亮点</h4>
                  <ul>
                    <li v-for="(item, idx) in activeSpar.evaluation.strengths" :key="idx">{{ item }}</li>
                  </ul>
                </div>
                <div class="training-guide-card">
                  <h4>薄弱点与改进建议</h4>
                  <ul>
                    <li v-for="(item, idx) in activeSpar.evaluation.weaknesses" :key="idx">{{ item }}</li>
                  </ul>
                </div>
              </div>
              <div v-if="activeSpar.evaluation.gold_responses.length" class="training-section-block">
                <h4>金牌示范话术</h4>
                <div v-for="(gold, idx) in activeSpar.evaluation.gold_responses" :key="idx" class="training-source-box">
                  <strong>{{ gold.point }}</strong>
                  <p>{{ gold.recommended_reply }}</p>
                  <p v-if="gold.source_filename" class="muted">引用：《{{ gold.source_filename }}》· {{ gold.source_locator }}</p>
                </div>
              </div>
            </div>
          </div>
          <p v-else class="intro">选择左侧已有陪练记录，或在上方创建新陪练回合。</p>
        </div>
      </section>
    </template>

    <!-- 4. 管理员：培训与选型看板 -->
    <template v-else-if="activeTab === 'dashboard' && canManage">
      <section class="b2-panel training-dashboard-panel" aria-label="培训通关与选型洞察看板">
        <header class="training-dash-header">
          <div class="training-dash-heading">
            <h2>培训通关与选型洞察看板</h2>
            <p class="muted">实时汇总销售团队必修课通关情况、AI 陪练能力短板及选型高频缺口。</p>
          </div>
          <div class="training-dash-controls">
            <select
              v-model.number="dashboardDays"
              class="training-dash-select"
              aria-label="选择选型洞察时间范围"
              :disabled="busy || dashboardRefreshing"
              @change="refreshDashboard"
            >
              <option :value="7">近 7 天选型洞察</option>
              <option :value="30">近 30 天选型洞察</option>
              <option :value="90">近 90 天选型洞察</option>
            </select>
            <button
              class="text-button training-refresh-btn"
              type="button"
              :disabled="busy || dashboardRefreshing"
              :aria-busy="dashboardRefreshing ? 'true' : undefined"
              @click="refreshDashboard"
            >
              <IconRefresh :size="15" :class="{ 'is-spinning': dashboardRefreshing }" aria-hidden="true" />
              <span>{{ dashboardRefreshing ? "刷新中…" : "刷新数据" }}</span>
            </button>
          </div>
        </header>

        <template v-if="dashboard">
          <!-- 层2：核心数据指标卡 -->
          <div class="training-kpi-grid" role="region" aria-label="核心运营指标">
            <article class="training-kpi-card is-neutral">
              <div class="training-kpi-head">
                <span class="training-kpi-label">销售账号总数</span>
                <span class="training-kpi-badge">团队规模</span>
              </div>
              <strong class="training-kpi-value">{{ dashboard.overview.total_sales_members }}</strong>
            </article>

            <article class="training-kpi-card" :class="'is-' + rateKpiMeta(dashboard.overview.avg_course_completion_rate).tone">
              <div class="training-kpi-head">
                <span class="training-kpi-label">必修课平均完成率</span>
                <span class="training-kpi-badge">{{ rateKpiMeta(dashboard.overview.avg_course_completion_rate).badge }}</span>
              </div>
              <strong class="training-kpi-value">{{ Math.round(dashboard.overview.avg_course_completion_rate * 100) }}%</strong>
            </article>

            <article class="training-kpi-card" :class="'is-' + rateKpiMeta(dashboard.overview.quiz_pass_rate).tone">
              <div class="training-kpi-head">
                <span class="training-kpi-label">随堂测验平均通关率</span>
                <span class="training-kpi-badge">{{ rateKpiMeta(dashboard.overview.quiz_pass_rate).badge }}</span>
              </div>
              <strong class="training-kpi-value">{{ Math.round(dashboard.overview.quiz_pass_rate * 100) }}%</strong>
            </article>

            <article class="training-kpi-card" :class="'is-' + scoreKpiMeta(dashboard.overview.avg_sparring_score).tone">
              <div class="training-kpi-head">
                <span class="training-kpi-label">AI 陪练平均得分</span>
                <span class="training-kpi-badge">{{ scoreKpiMeta(dashboard.overview.avg_sparring_score).badge }}</span>
              </div>
              <strong class="training-kpi-value">{{ dashboard.overview.avg_sparring_score ?? "—" }}</strong>
            </article>
          </div>

          <!-- 层3：「成员学习与陪练进度」表格 -->
          <section class="training-dash-section" aria-label="成员学习与陪练进度">
            <h3 class="training-section-title">成员学习与陪练进度</h3>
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
                      <th scope="col" class="col-nowrap col-sticky">成员账号</th>
                      <th scope="col" class="col-nowrap">角色</th>
                      <th scope="col" class="col-nowrap">必修课完成</th>
                      <th scope="col" class="col-nowrap">测验通过 / 均分</th>
                      <th scope="col" class="col-nowrap">陪练次数 / 均分</th>
                      <th scope="col" class="col-weak">高频薄弱项</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="m in dashboard.members" :key="m.user_id">
                      <td class="col-nowrap col-sticky"><strong>{{ m.username }}</strong></td>
                      <td class="col-nowrap">{{ m.role === 'admin' ? '管理员' : (m.role === 'sales' ? '销售' : '只读') }}</td>
                      <td class="col-nowrap">{{ m.completed_courses }} / {{ m.total_required_courses }}（{{ Math.round(m.completion_rate * 100) }}%）</td>
                      <td class="col-nowrap">{{ m.passed_quizzes }} 门 / {{ m.best_avg_quiz_score ?? "—" }} 分</td>
                      <td class="col-nowrap">{{ m.sparring_sessions }} 次 / {{ m.avg_sparring_score ?? "—" }} 分</td>
                      <td class="col-weak">
                        <ul v-if="formatWeakTopics(m.weak_topics).length" class="training-weak-list">
                          <li v-for="(topic, idx) in formatWeakTopics(m.weak_topics)" :key="idx">{{ topic }}</li>
                        </ul>
                        <span v-else class="muted">暂无</span>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          </section>

          <!-- 层4：底部双区选型洞察 -->
          <div class="training-insights-grid">
            <section class="training-insight-card" aria-label="高频选型需求 Top">
              <div class="training-insight-head">
                <h3 class="training-section-title">高频选型需求 Top</h3>
                <span class="training-insight-summary">
                  近 {{ dashboard.retrieval_insights.window_days }} 天共 {{ dashboard.retrieval_insights.total_queries }} 次
                </span>
              </div>
              <p v-if="!dashboard.retrieval_insights.hot_queries.length" class="muted">暂无选型检索日志。</p>
              <ul v-else class="training-insight-list">
                <li v-for="(item, idx) in dashboard.retrieval_insights.hot_queries" :key="idx" class="training-insight-item">
                  <p class="training-insight-query">{{ item.query_preview }}</p>
                  <div class="training-insight-meta">
                    <span class="training-meta-chip">{{ item.count }} 次提问</span>
                    <span class="training-meta-chip">平均命中 {{ item.avg_hit_count }} 条</span>
                  </div>
                </li>
              </ul>
            </section>

            <section class="training-insight-card" aria-label="零命中资料缺口">
              <div class="training-insight-head">
                <h3 class="training-section-title">零命中 / 资料缺口问题</h3>
                <span class="training-insight-summary is-warn">
                  零命中率 {{ Math.round(dashboard.retrieval_insights.zero_hit_rate * 100) }}%
                </span>
              </div>
              <p v-if="!dashboard.retrieval_insights.zero_hit_gaps.length" class="muted">当前周期暂无零命中缺口，知识库覆盖良好。</p>
              <ul v-else class="training-insight-list">
                <li v-for="(item, idx) in dashboard.retrieval_insights.zero_hit_gaps" :key="idx" class="training-insight-item">
                  <p class="training-insight-query">{{ item.query_preview }}</p>
                  <div class="training-insight-meta">
                    <span class="training-meta-chip">缺口 {{ item.count }} 次</span>
                    <span class="training-gap-badge">待补齐资料</span>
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
