import { jsonRequest, post, request } from "./salespilot";

export interface CourseDocumentRef {
  document_id: string;
  version: string;
  filename?: string | null;
}

export interface StudyGuideCitation {
  document_id: string;
  version: string;
  filename: string;
  locator: string;
  excerpt: string;
}

export interface CourseStudyGuide {
  summary: string;
  key_selling_points: string[];
  typical_scenarios: string[];
  red_lines: string[];
  citations: StudyGuideCitation[];
  generated_at: string;
}

export interface CourseSummary {
  course_id: string;
  title: string;
  description: string;
  knowledge_base_id: string;
  knowledge_base_name: string;
  required: boolean;
  status: "draft" | "published";
  has_study_guide: boolean;
  quiz_count: number;
  document_count: number;
  completed: boolean;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface CourseProgressState {
  completed: boolean;
  last_viewed_at: string | null;
  completed_at: string | null;
}

export interface CourseDetail extends CourseSummary {
  document_keys: CourseDocumentRef[];
  bound_documents: CourseDocumentRef[];
  study_guide: CourseStudyGuide | null;
  progress: CourseProgressState;
}

export interface CourseCreateInput {
  title: string;
  description?: string;
  knowledge_base_id: string;
  document_keys?: CourseDocumentRef[];
  required: boolean;
  status: "draft" | "published";
}

export interface QuizQuestionPublic {
  question_id: string;
  stem: string;
  options: string[];
  question_type: "single_choice" | "scenario";
  correct_index?: number;
  explanation?: string;
  source_filename?: string;
  source_locator?: string;
  source_excerpt?: string;
}

export interface QuizDetail {
  quiz_id: string;
  course_id: string;
  title: string;
  pass_score: number;
  question_count: number;
  published: boolean;
  created_at: string;
  best_score: number | null;
  passed: boolean;
  attempt_count: number;
  questions: QuizQuestionPublic[];
}

export interface QuizQuestionReview {
  question_id: string;
  stem: string;
  options: string[];
  selected_index: number | null;
  correct_index: number;
  is_correct: boolean;
  explanation: string;
  source_document_id: string;
  source_version: string;
  source_filename: string;
  source_locator: string;
  source_excerpt: string;
}

export interface QuizAttemptResult {
  attempt_id: string;
  quiz_id: string;
  course_id: string;
  user_id: string;
  score: number;
  pass_score: number;
  passed: boolean;
  correct_count: number;
  total_questions: number;
  reviews: QuizQuestionReview[];
  submitted_at: string;
}

export type SparringScenarioType = "vague_discovery" | "tech_objection" | "custom_persona";

export interface SparringTurnView {
  sequence: number;
  role: "customer" | "sales";
  content: string;
  created_at: string;
}

export interface SparringGoldResponse {
  point: string;
  recommended_reply: string;
  source_filename: string;
  source_locator: string;
}

export interface SparringEvaluation {
  total_score: number;
  parameter_accuracy: number;
  discovery_completeness: number;
  objection_handling: number;
  strengths: string[];
  weaknesses: string[];
  gold_responses: SparringGoldResponse[];
  citations: StudyGuideCitation[];
  evaluated_at: string;
}

export interface SparringSessionSummary {
  session_id: string;
  knowledge_base_id: string;
  knowledge_base_name: string;
  course_id: string | null;
  scenario_type: SparringScenarioType;
  customer_persona: string;
  status: "active" | "evaluated";
  max_turns: number;
  sales_turn_count: number;
  total_score: number | null;
  created_at: string;
  updated_at: string;
}

export interface SparringSessionDetail extends SparringSessionSummary {
  opening_message: string;
  turns: SparringTurnView[];
  evaluation: SparringEvaluation | null;
}

export interface MemberTrainingProgress {
  user_id: string;
  username: string;
  role: string;
  completed_courses: number;
  total_required_courses: number;
  completion_rate: number;
  quiz_attempts: number;
  passed_quizzes: number;
  best_avg_quiz_score: number | null;
  sparring_sessions: number;
  avg_sparring_score: number | null;
  weak_topics: string[];
}

export interface HotQueryItem {
  query_preview: string;
  count: number;
  avg_hit_count: number;
  knowledge_base_id: string;
  last_seen_at: string;
}

export interface ZeroHitGapItem {
  query_preview: string;
  count: number;
  knowledge_base_id: string;
  last_status: string;
  last_seen_at: string;
}

export interface TrainingDashboard {
  overview: {
    total_sales_members: number;
    total_courses: number;
    required_courses: number;
    avg_course_completion_rate: number;
    quiz_pass_rate: number;
    total_sparring_sessions: number;
    evaluated_sparring_sessions: number;
    avg_sparring_score: number | null;
  };
  members: MemberTrainingProgress[];
  retrieval_insights: {
    window_days: number;
    total_queries: number;
    zero_hit_count: number;
    zero_hit_rate: number;
    hot_queries: HotQueryItem[];
    zero_hit_gaps: ZeroHitGapItem[];
  };
}

export const trainingApi = {
  async listCourses(): Promise<CourseSummary[]> {
    return (await request("/training/courses")).json();
  },
  async createCourse(body: CourseCreateInput): Promise<CourseDetail> {
    return (await request("/training/courses", post(body))).json();
  },
  async getCourse(courseId: string): Promise<CourseDetail> {
    return (await request("/training/courses/" + encodeURIComponent(courseId))).json();
  },
  async updateCourse(courseId: string, body: Partial<CourseCreateInput>): Promise<CourseDetail> {
    return (await request("/training/courses/" + encodeURIComponent(courseId), jsonRequest(body, "PATCH"))).json();
  },
  async deleteCourse(courseId: string): Promise<void> {
    await request("/training/courses/" + encodeURIComponent(courseId), { method: "DELETE" });
  },
  async generateStudyGuide(courseId: string): Promise<CourseDetail> {
    return (await request("/training/courses/" + encodeURIComponent(courseId) + "/study-guide", post({}))).json();
  },
  async updateCourseProgress(courseId: string, completed: boolean): Promise<CourseProgressState> {
    return (await request("/training/courses/" + encodeURIComponent(courseId) + "/progress", post({ completed }))).json();
  },
  async listCourseQuizzes(courseId: string): Promise<QuizDetail[]> {
    return (await request("/training/courses/" + encodeURIComponent(courseId) + "/quizzes")).json();
  },
  async generateQuiz(
    courseId: string,
    body: { title?: string; question_count: number; pass_score: number },
  ): Promise<QuizDetail> {
    return (await request("/training/courses/" + encodeURIComponent(courseId) + "/quizzes/generate", post(body))).json();
  },
  async deleteQuiz(quizId: string): Promise<void> {
    await request("/training/quizzes/" + encodeURIComponent(quizId), { method: "DELETE" });
  },
  async submitQuizAttempt(quizId: string, answers: Record<string, number>): Promise<QuizAttemptResult> {
    return (await request("/training/quizzes/" + encodeURIComponent(quizId) + "/attempts", post({ answers }))).json();
  },
  async listQuizAttempts(quizId: string): Promise<QuizAttemptResult[]> {
    return (await request("/training/quizzes/" + encodeURIComponent(quizId) + "/attempts")).json();
  },
  async listSparringSessions(): Promise<SparringSessionSummary[]> {
    return (await request("/training/sparring/sessions")).json();
  },
  async createSparringSession(body: {
    knowledge_base_id: string;
    course_id?: string | null;
    scenario_type: SparringScenarioType;
    custom_persona?: string;
    max_turns: number;
  }): Promise<SparringSessionDetail> {
    return (await request("/training/sparring/sessions", post(body))).json();
  },
  async getSparringSession(sessionId: string): Promise<SparringSessionDetail> {
    return (await request("/training/sparring/sessions/" + encodeURIComponent(sessionId))).json();
  },
  async sendSparringTurn(sessionId: string, content: string): Promise<SparringSessionDetail> {
    return (
      await request("/training/sparring/sessions/" + encodeURIComponent(sessionId) + "/turns", post({ content }))
    ).json();
  },
  async evaluateSparringSession(sessionId: string): Promise<SparringSessionDetail> {
    return (
      await request("/training/sparring/sessions/" + encodeURIComponent(sessionId) + "/evaluate", post({}))
    ).json();
  },
  async deleteSparringSession(sessionId: string): Promise<void> {
    await request("/training/sparring/sessions/" + encodeURIComponent(sessionId), { method: "DELETE" });
  },
  async getDashboard(days = 30): Promise<TrainingDashboard> {
    return (await request("/training/dashboard?days=" + days)).json();
  },
};
