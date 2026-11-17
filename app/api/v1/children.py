"""아이 프로필 (보호자 · 교사 계정 2단계, 2026-11-17).

책장(S-12)이 그 기기 브라우저 저장소에만 있어, 학교 태블릿에서 만든 이야기가 보호자 폰 책장에 뜨지 않았다.
자료의 주인이 아이가 되었으니(1단계, app/models/child.py) 아이별 이야기 목록을 서버가 준다.
볼 수 있는 사람은 그 아이와 사용 중인 연결이 있는 어른이다 (app/services/children.member_of).
"""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.stories import story_response
from app.core.auth import current_user
from app.core.authz import can_access
from app.core.errors import AppError
from app.db.session import get_db
from app.models import Character, ChildMember, ChildProfile, Story, User
from app.models.child import ChildRelation, ConsentStatus, MemberStatus
from app.schemas.child import ChildSummary, InvitationResponse, MemberResponse, MemberUpdate
from app.schemas.common import ErrorResponse, JobStatus
from app.schemas.story import StoryResponse
from app.services.children import accept_invitation, create_invitation, end_member, guardian_of, member_of

router = APIRouter(prefix="/children", tags=["children"])
invite_router = APIRouter(prefix="/invitations", tags=["children"])


@router.get("", response_model=list[ChildSummary], summary="내가 연결된 아이 목록")
def list_children(db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[ChildSummary]:
    """연결이 사용 중이고 동의가 된 아이만. 아직 그림을 올린 적 없는 계정은 빈 목록 (그림을 올릴 때 기본 아이가 생긴다)."""

    rows = db.execute(
        select(ChildProfile, ChildMember.relation, ChildMember.id)
        .join(ChildMember, ChildMember.child_profile_id == ChildProfile.id)
        .where(
            ChildMember.user_id == user.id,
            ChildMember.status == MemberStatus.active,
            ChildProfile.consent_status == ConsentStatus.active,
        )
        .order_by(ChildMember.created_at)
    ).all()
    return [ChildSummary(id=c.id, nickname=c.nickname, relation=rel, member_id=mid) for c, rel, mid in rows]


@router.get(
    "/{child_id}/stories",
    response_model=list[StoryResponse],
    responses={404: {"model": ErrorResponse}},
    summary="아이별 이야기 목록 (책장 S-12)",
)
def list_child_stories(
    child_id: uuid.UUID,
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
) -> list[StoryResponse]:
    """다 만든 이야기만, 새것부터. 연결이 없으면 없는 아이처럼 404 (app/core/authz.py 와 같은 원칙)."""

    if member_of(db, user, child_id) is None:
        raise AppError("CHILD_NOT_FOUND", "아이를 찾을 수 없어요.", 404)
    rows = db.execute(
        select(Story, Character)
        .join(Character, Character.id == Story.character_id)
        .where(Character.child_profile_id == child_id, Story.status == JobStatus.succeeded)
        .order_by(Story.created_at.desc())
    ).all()
    # 교사는 학교에서 만든 것(과 보호자가 공유한 집 것)만 — 권한 표는 authz.can_access 한 곳 (3단계)
    seen = [s for s, c in rows if can_access(db, c, user)][:limit]
    return [story_response(s) for s in seen]


@router.post(
    "/{child_id}/invitations",
    response_model=InvitationResponse,
    status_code=status.HTTP_201_CREATED,
    responses={404: {"model": ErrorResponse}},
    summary="선생님 연결 코드 만들기 (보호자만)",
)
def invite(child_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(current_user)) -> InvitationResponse:
    """보호자가 교사에게 줄 6자리 코드. 7일 뒤 만료, 한 번 쓰면 끝 (설계 검토 5장 흐름 A — 보호자가 직접 공유)"""

    inv = create_invitation(db, user, child_id)
    return InvitationResponse(code=inv.code, expires_at=inv.expires_at)


@router.get(
    "/{child_id}/members",
    response_model=list[MemberResponse],
    responses={404: {"model": ErrorResponse}},
    summary="이 아이와 연결된 어른 (보호자만)",
)
def list_members(child_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[MemberResponse]:
    guardian_of(db, user, child_id)
    members = db.scalars(
        select(ChildMember)
        .where(ChildMember.child_profile_id == child_id, ChildMember.status == MemberStatus.active)
        .order_by(ChildMember.created_at)
    ).all()
    return [MemberResponse(id=m.id, relation=m.relation, share_home=m.share_home, is_me=m.user_id == user.id,
                           since=m.created_at) for m in members]


def _member(db: Session, child_id: uuid.UUID, member_id: uuid.UUID) -> ChildMember:
    m = db.get(ChildMember, member_id)
    if m is None or m.child_profile_id != child_id or m.status != MemberStatus.active:
        raise AppError("MEMBER_NOT_FOUND", "연결을 찾을 수 없어요.", 404)
    return m


@router.patch(
    "/{child_id}/members/{member_id}",
    response_model=MemberResponse,
    responses={404: {"model": ErrorResponse}},
    summary="선생님에게 집에서 만든 것도 보여 주기 (보호자만)",
)
def update_member(
    child_id: uuid.UUID, member_id: uuid.UUID, body: MemberUpdate,
    db: Session = Depends(get_db), user: User = Depends(current_user),
) -> MemberResponse:
    guardian_of(db, user, child_id)
    m = _member(db, child_id, member_id)
    m.share_home = body.share_home
    db.commit()
    return MemberResponse(id=m.id, relation=m.relation, share_home=m.share_home, is_me=m.user_id == user.id, since=m.created_at)


@router.delete(
    "/{child_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": ErrorResponse}},
    summary="연결 끊기 (보호자는 누구든, 교사는 자기 연결만)",
)
def remove_member(
    child_id: uuid.UUID, member_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(current_user),
) -> Response:
    me = member_of(db, user, child_id)
    if me is None:
        raise AppError("CHILD_NOT_FOUND", "아이를 찾을 수 없어요.", 404)
    m = _member(db, child_id, member_id)
    # 보호자 자신의 연결은 여기서 끊지 않는다 (아이 지우기 · 동의 철회는 따로, 다음 단계) — 아이 자료에 주인이 없어진다
    if m.relation == ChildRelation.guardian or (me.relation != ChildRelation.guardian and m.id != me.id):
        raise AppError("MEMBER_NOT_FOUND", "연결을 찾을 수 없어요.", 404)
    end_member(db, m)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@invite_router.post(
    "/{code}/accept",
    response_model=ChildSummary,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
    summary="선생님이 연결 코드 넣기",
)
def accept(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ChildSummary:
    m = accept_invitation(db, user, code)
    child = db.get(ChildProfile, m.child_profile_id)
    return ChildSummary(id=child.id, nickname=child.nickname, relation=m.relation, member_id=m.id)
