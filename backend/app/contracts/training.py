from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints

from app.contracts.common import ContractModel, Identifier, NonNegativeInt, Text

CourseStatus = Literal["draft", "published"]
SparringScenarioType = Literal["vague_discovery", "tech_objection", "custom_persona"]
SparringSessionStatus = Literal["active", "evaluated"]
SparringTurnRole = Literal["customer", "sales"]


class CourseDocumentRef(ContractModel):
    document_id: Identifier
    version: Identifier
    filename: str | None = None


class StudyGuideCitation(ContractModel):
    document_id: Identifier
    version: Identifier
    filename: str
    locator: str
    excerpt: str


class CourseStudyGuide(ContractModel):
    summary: str
    key_selling_points: tuple[str, ...] = ()
    typical_scenarios: tuple[str, ...] = ()
    red_lines: tuple[str, ...] = ()
    citations: tuple[StudyGuideCitation, ...] = ()
    generated_at: datetime


class CourseCreateInput(ContractModel):
    title: Annotated[Text, Field(max_length=120)]
    description: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, max_length=1000)] = ""
    knowledge_base_id: Identifier = "default"
    document_keys: tuple[CourseDocumentRef, ...] = Field(default=(), max_length=40)
    required: StrictBool = True
    status: CourseStatus = "published"


class CourseUpdateInput(ContractModel):
    title: Annotated[Text, Field(max_length=120)] | None = None
    description: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, max_length=1000)] | None = None
    knowledge_base_id: Identifier | None = None
    document_keys: tuple[CourseDocumentRef, ...] | None = Field(default=None, max_length=40)
    required: StrictBool | None = None
    status: CourseStatus | None = None


class CourseProgressInput(ContractModel):
    completed: StrictBool


class CourseProgressState(ContractModel):
    completed: bool
    last_viewed_at: datetime | None = None
    completed_at: datetime | None = None


class CourseSummary(ContractModel):
    course_id: Identifier
    title: str
    description: str
    knowledge_base_id: Identifier
    knowledge_base_name: str
    required: bool
    status: CourseStatus
    has_study_guide: bool
    quiz_count: int = 0
    document_count: int = 0
    completed: bool = False
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CourseDetail(CourseSummary):
    document_keys: tuple[CourseDocumentRef, ...] = ()
    bound_documents: tuple[CourseDocumentRef, ...] = ()
    study_guide: CourseStudyGuide | None = None
    progress: CourseProgressState


class QuizQuestionPublic(ContractModel):
    question_id: Identifier
    stem: str
    options: tuple[str, ...]
    question_type: Literal["single_choice", "scenario"] = "single_choice"


class QuizQuestionAdmin(QuizQuestionPublic):
    correct_index: Annotated[int, Field(strict=True, ge=0, le=5)]
    explanation: str
    source_document_id: Identifier
    source_version: Identifier
    source_filename: str
    source_locator: str
    source_excerpt: str


class QuizGenerateInput(ContractModel):
    title: Annotated[Text, Field(max_length=120)] | None = None
    question_count: Annotated[int, Field(strict=True, ge=3, le=10)] = 5
    pass_score: Annotated[int, Field(strict=True, ge=50, le=100)] = 80


class QuizSummary(ContractModel):
    quiz_id: Identifier
    course_id: Identifier
    title: str
    pass_score: int
    question_count: int
    published: bool
    created_at: datetime
    best_score: int | None = None
    passed: bool = False
    attempt_count: int = 0


class QuizDetail(QuizSummary):
    questions: tuple[QuizQuestionPublic | QuizQuestionAdmin, ...]


class QuizAttemptInput(ContractModel):
    answers: dict[Identifier, Annotated[int, Field(strict=True, ge=0, le=5)]]


class QuizQuestionReview(ContractModel):
    question_id: Identifier
    stem: str
    options: tuple[str, ...]
    selected_index: int | None = None
    correct_index: int
    is_correct: bool
    explanation: str
    source_document_id: Identifier
    source_version: Identifier
    source_filename: str
    source_locator: str
    source_excerpt: str


class QuizAttemptResult(ContractModel):
    attempt_id: Identifier
    quiz_id: Identifier
    course_id: Identifier
    user_id: str
    score: int
    pass_score: int
    passed: bool
    correct_count: int
    total_questions: int
    reviews: tuple[QuizQuestionReview, ...]
    submitted_at: datetime


class SparringSessionCreateInput(ContractModel):
    knowledge_base_id: Identifier = "default"
    course_id: Identifier | None = None
    scenario_type: SparringScenarioType = "vague_discovery"
    custom_persona: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, max_length=400)] = ""
    max_turns: Annotated[int, Field(strict=True, ge=3, le=6)] = 5


class SparringTurnInput(ContractModel):
    content: Annotated[Text, Field(max_length=2000)]


class SparringTurnView(ContractModel):
    sequence: int
    role: SparringTurnRole
    content: str
    created_at: datetime


class SparringGoldResponse(ContractModel):
    point: str
    recommended_reply: str
    source_filename: str = ""
    source_locator: str = ""


class SparringEvaluation(ContractModel):
    total_score: Annotated[int, Field(strict=True, ge=0, le=100)]
    parameter_accuracy: Annotated[int, Field(strict=True, ge=0, le=100)]
    discovery_completeness: Annotated[int, Field(strict=True, ge=0, le=100)]
    objection_handling: Annotated[int, Field(strict=True, ge=0, le=100)]
    strengths: tuple[str, ...] = ()
    weaknesses: tuple[str, ...] = ()
    gold_responses: tuple[SparringGoldResponse, ...] = ()
    citations: tuple[StudyGuideCitation, ...] = ()
    evaluated_at: datetime


class SparringSessionSummary(ContractModel):
    session_id: Identifier
    knowledge_base_id: Identifier
    knowledge_base_name: str
    course_id: Identifier | None = None
    scenario_type: SparringScenarioType
    customer_persona: str
    status: SparringSessionStatus
    max_turns: int
    sales_turn_count: int = 0
    total_score: int | None = None
    created_at: datetime
    updated_at: datetime


class SparringSessionDetail(SparringSessionSummary):
    opening_message: str
    turns: tuple[SparringTurnView, ...]
    evaluation: SparringEvaluation | None = None


class DashboardOverview(ContractModel):
    total_sales_members: NonNegativeInt = 0
    total_courses: NonNegativeInt = 0
    required_courses: NonNegativeInt = 0
    avg_course_completion_rate: float = 0.0
    quiz_pass_rate: float = 0.0
    total_sparring_sessions: NonNegativeInt = 0
    evaluated_sparring_sessions: NonNegativeInt = 0
    avg_sparring_score: float | None = None


class MemberTrainingProgress(ContractModel):
    user_id: str
    username: str
    role: str
    completed_courses: NonNegativeInt = 0
    total_required_courses: NonNegativeInt = 0
    completion_rate: float = 0.0
    quiz_attempts: NonNegativeInt = 0
    passed_quizzes: NonNegativeInt = 0
    best_avg_quiz_score: float | None = None
    sparring_sessions: NonNegativeInt = 0
    avg_sparring_score: float | None = None
    weak_topics: tuple[str, ...] = ()


class HotQueryItem(ContractModel):
    query_preview: str
    count: NonNegativeInt
    avg_hit_count: float
    knowledge_base_id: Identifier
    last_seen_at: datetime


class ZeroHitGapItem(ContractModel):
    query_preview: str
    count: NonNegativeInt
    knowledge_base_id: Identifier
    last_status: str
    last_seen_at: datetime


class RetrievalInsights(ContractModel):
    window_days: int
    total_queries: NonNegativeInt = 0
    zero_hit_count: NonNegativeInt = 0
    zero_hit_rate: float = 0.0
    hot_queries: tuple[HotQueryItem, ...] = ()
    zero_hit_gaps: tuple[ZeroHitGapItem, ...] = ()


class TrainingDashboard(ContractModel):
    overview: DashboardOverview
    members: tuple[MemberTrainingProgress, ...] = ()
    retrieval_insights: RetrievalInsights
