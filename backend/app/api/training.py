from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.session import check_origin, require_permission, require_principal
from app.auth.sessions import Principal
from app.contracts.common import Identifier
from app.contracts.training import (
    CourseCreateInput, CourseDetail, CourseProgressInput, CourseProgressState, CourseSummary, CourseUpdateInput,
    QuizAttemptInput, QuizAttemptResult, QuizDetail, QuizGenerateInput, SparringSessionCreateInput,
    SparringSessionDetail, SparringSessionSummary, SparringTurnInput, TrainingDashboard,
)
from app.infrastructure.sqlite import record_audit
from app.infrastructure.training import TrainingService

router = APIRouter(prefix="/training", tags=["training"])
Actor = Annotated[Principal, Depends(require_principal)]


def _audit(request: Request, actor: Principal, action: str, object_id: str | None = None) -> None:
    req_id = request.headers.get("x-request-id") or uuid4().hex
    with request.app.state.database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action=action,
            request_id=req_id,
            object_id=object_id,
        )


# ── 新销售培训营（课程与学习进度） ──────────────────────────────────────────

@router.get("/courses", response_model=list[CourseSummary])
def list_courses(request: Request, actor: Actor):
    require_permission(actor, "catalog:read")
    require_permission(actor, "training:use")
    return TrainingService(request.app.state).list_courses(actor)


@router.post("/courses", response_model=CourseDetail, status_code=201, dependencies=[Depends(check_origin)])
def create_course(body: CourseCreateInput, request: Request, actor: Actor):
    require_permission(actor, "workspace:manage")
    course = TrainingService(request.app.state).create_course(actor, body)
    _audit(request, actor, "training_course_created", course.course_id)
    return course


@router.get("/courses/{course_id}", response_model=CourseDetail)
def get_course(course_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "catalog:read")
    require_permission(actor, "training:use")
    return TrainingService(request.app.state).get_course(actor, course_id)


@router.patch("/courses/{course_id}", response_model=CourseDetail, dependencies=[Depends(check_origin)])
def update_course(course_id: Identifier, body: CourseUpdateInput, request: Request, actor: Actor):
    require_permission(actor, "workspace:manage")
    course = TrainingService(request.app.state).update_course(actor, course_id, body)
    _audit(request, actor, "training_course_updated", course_id)
    return course


@router.delete("/courses/{course_id}", status_code=204, dependencies=[Depends(check_origin)])
def delete_course(course_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "workspace:manage")
    TrainingService(request.app.state).delete_course(actor, course_id)
    _audit(request, actor, "training_course_deleted", course_id)
    return Response(status_code=204)


@router.post("/courses/{course_id}/study-guide", response_model=CourseDetail, dependencies=[Depends(check_origin)])
def generate_study_guide(course_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "workspace:manage")
    course = TrainingService(request.app.state).generate_study_guide(actor, course_id)
    _audit(request, actor, "training_study_guide_generated", course_id)
    return course


@router.post(
    "/courses/{course_id}/progress",
    response_model=CourseProgressState,
    dependencies=[Depends(check_origin)],
)
def update_course_progress(course_id: Identifier, body: CourseProgressInput, request: Request, actor: Actor):
    require_permission(actor, "training:use")
    state = TrainingService(request.app.state).set_course_progress(actor, course_id, body.completed)
    _audit(request, actor, "training_course_progress_updated", course_id)
    return state


# ── 随堂闯关测验 ────────────────────────────────────────────────────────────

@router.get("/courses/{course_id}/quizzes", response_model=list[QuizDetail])
def list_course_quizzes(course_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "catalog:read")
    require_permission(actor, "training:use")
    return TrainingService(request.app.state).list_course_quizzes(actor, course_id)


@router.post(
    "/courses/{course_id}/quizzes/generate",
    response_model=QuizDetail,
    status_code=201,
    dependencies=[Depends(check_origin)],
)
def generate_quiz(course_id: Identifier, body: QuizGenerateInput, request: Request, actor: Actor):
    require_permission(actor, "workspace:manage")
    quiz = TrainingService(request.app.state).generate_quiz(actor, course_id, body)
    _audit(request, actor, "training_quiz_generated", quiz.quiz_id)
    return quiz


@router.delete("/quizzes/{quiz_id}", status_code=204, dependencies=[Depends(check_origin)])
def delete_quiz(quiz_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "workspace:manage")
    TrainingService(request.app.state).delete_quiz(actor, quiz_id)
    _audit(request, actor, "training_quiz_deleted", quiz_id)
    return Response(status_code=204)


@router.post(
    "/quizzes/{quiz_id}/attempts",
    response_model=QuizAttemptResult,
    status_code=201,
    dependencies=[Depends(check_origin)],
)
def submit_quiz_attempt(quiz_id: Identifier, body: QuizAttemptInput, request: Request, actor: Actor):
    require_permission(actor, "training:use")
    result = TrainingService(request.app.state).submit_quiz_attempt(actor, quiz_id, body)
    _audit(request, actor, "training_quiz_attempted", result.attempt_id)
    return result


@router.get("/quizzes/{quiz_id}/attempts", response_model=list[QuizAttemptResult])
def list_quiz_attempts(quiz_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "training:use")
    return TrainingService(request.app.state).list_quiz_attempts(actor, quiz_id)


# ── AI 销售陪练室 ────────────────────────────────────────────────────────────

@router.get("/sparring/sessions", response_model=list[SparringSessionSummary])
def list_sparring_sessions(request: Request, actor: Actor):
    require_permission(actor, "training:use")
    return TrainingService(request.app.state).list_sparring_sessions(actor)


@router.post(
    "/sparring/sessions",
    response_model=SparringSessionDetail,
    status_code=201,
    dependencies=[Depends(check_origin)],
)
def create_sparring_session(body: SparringSessionCreateInput, request: Request, actor: Actor):
    require_permission(actor, "training:use")
    detail = TrainingService(request.app.state).create_sparring_session(actor, body)
    _audit(request, actor, "training_sparring_started", detail.session_id)
    return detail


@router.get("/sparring/sessions/{session_id}", response_model=SparringSessionDetail)
def get_sparring_session(session_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "training:use")
    return TrainingService(request.app.state).get_sparring_session(actor, session_id)


@router.post(
    "/sparring/sessions/{session_id}/turns",
    response_model=SparringSessionDetail,
    dependencies=[Depends(check_origin)],
)
def send_sparring_turn(session_id: Identifier, body: SparringTurnInput, request: Request, actor: Actor):
    require_permission(actor, "training:use")
    return TrainingService(request.app.state).send_sparring_turn(actor, session_id, body.content)


@router.post(
    "/sparring/sessions/{session_id}/evaluate",
    response_model=SparringSessionDetail,
    dependencies=[Depends(check_origin)],
)
def evaluate_sparring_session(session_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "training:use")
    detail = TrainingService(request.app.state).evaluate_sparring_session(actor, session_id)
    _audit(request, actor, "training_sparring_evaluated", session_id)
    return detail


@router.delete("/sparring/sessions/{session_id}", status_code=204, dependencies=[Depends(check_origin)])
def delete_sparring_session(session_id: Identifier, request: Request, actor: Actor):
    require_permission(actor, "training:use")
    TrainingService(request.app.state).delete_sparring_session(actor, session_id)
    _audit(request, actor, "training_sparring_deleted", session_id)
    return Response(status_code=204)


# ── 管理员看板：培训通关与选型洞察 ──────────────────────────────────────────

@router.get("/dashboard", response_model=TrainingDashboard)
def get_training_dashboard(
    request: Request,
    actor: Actor,
    days: Annotated[int, Query(ge=1, le=90)] = 30,
):
    require_permission(actor, "workspace:manage")
    return TrainingService(request.app.state).build_dashboard(actor, days=days)
