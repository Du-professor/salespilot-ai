from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.session import check_origin, require_principal
from app.auth.sessions import Principal
from app.contracts.skills import UserPreferenceUpdate, UserPreferenceView
from app.infrastructure.sqlite import record_audit

router = APIRouter(prefix="/preferences", tags=["preferences"])
Actor = Annotated[Principal, Depends(require_principal)]


@router.get("", response_model=UserPreferenceView)
def get_preferences(request: Request, actor: Actor) -> UserPreferenceView:
    """读取当前登录账号的界面语言与选型偏好。"""
    with request.app.state.database.connect() as connection:
        row = connection.execute(
            """SELECT locale, default_knowledge_base_id, slash_hint_enabled
            FROM user_preferences
            WHERE org_id = ? AND user_id = ?""",
            (actor.org_id, actor.user_id),
        ).fetchone()
    if row is None:
        return UserPreferenceView()
    return UserPreferenceView(
        locale=row["locale"],
        default_knowledge_base_id=row["default_knowledge_base_id"],
        slash_hint_enabled=bool(row["slash_hint_enabled"]),
    )


@router.put("", response_model=UserPreferenceView, dependencies=[Depends(check_origin)])
def update_preferences(body: UserPreferenceUpdate, request: Request, actor: Actor) -> UserPreferenceView:
    """保存当前登录账号的界面语言（中/英）与选型偏好设置。"""
    now_iso = datetime.now(UTC).isoformat()
    with request.app.state.database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """INSERT INTO user_preferences
            (org_id, user_id, locale, default_knowledge_base_id, slash_hint_enabled, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (org_id, user_id) DO UPDATE SET
                locale = excluded.locale,
                default_knowledge_base_id = excluded.default_knowledge_base_id,
                slash_hint_enabled = excluded.slash_hint_enabled,
                updated_at = excluded.updated_at""",
            (
                actor.org_id,
                actor.user_id,
                body.locale,
                body.default_knowledge_base_id,
                1 if body.slash_hint_enabled else 0,
                now_iso,
            ),
        )
        record_audit(
            connection,
            org_id=actor.org_id,
            user_id=actor.user_id,
            action="user_preferences_updated",
            request_id=request.state.request_id,
            versions_json=body.model_dump_json(),
        )
    return UserPreferenceView(
        locale=body.locale,
        default_knowledge_base_id=body.default_knowledge_base_id,
        slash_hint_enabled=body.slash_hint_enabled,
    )
