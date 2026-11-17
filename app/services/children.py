"""아이 프로필 · 어른 연결 (보호자 · 교사 계정 1단계, 2026-11-17).

1단계에서는 계정마다 「기본 아이」 하나를 두고, 그 계정이 보호자로 연결된다. 새로 올리는 그림도
그 아이에게 붙는다. 아이를 여럿 두거나 교사를 연결하는 것은 다음 단계 (아이 고르기 · 초대 코드).
"""

import secrets
import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import ChildInvitation, ChildMember, ChildProfile, User
from app.models.child import ChildRelation, ConsentStatus, MemberStatus
from app.models.mixins import utcnow

# 헷갈리는 글자(0 · O · 1 · I · L)를 뺀 글자로 6자리. 7일 뒤 만료, 한 번 쓰면 끝 (3단계)
_CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
INVITE_DAYS = 7


def default_child(db: Session, user: User) -> ChildProfile:
    """이 계정이 보호자로 연결된 첫 아이. 없으면 만든다 (보호자가 만든 프로필은 바로 쓴다).

    commit 은 부르는 쪽이 한다 (그림 저장과 한 번에)."""

    child = db.scalars(
        select(ChildProfile)
        .join(ChildMember, ChildMember.child_profile_id == ChildProfile.id)
        .where(
            ChildMember.user_id == user.id,
            ChildMember.relation == ChildRelation.guardian,
            ChildMember.status == MemberStatus.active,
        )
        .order_by(ChildMember.created_at)
        .limit(1)
    ).first()
    if child is not None:
        return child
    child = ChildProfile(consent_status=ConsentStatus.active, created_by=user.id)
    db.add(child)
    db.flush()
    db.add(ChildMember(child_profile_id=child.id, user_id=user.id, relation=ChildRelation.guardian,
                       status=MemberStatus.active))
    db.flush()
    return child


def member_of(db: Session, user: User | None, child_profile_id: uuid.UUID | None) -> ChildMember | None:
    """이 계정과 이 아이의 사용 중인 연결. 없으면 None (로그인하지 않았거나 연결이 없거나 끊김).

    동의를 기다리거나 철회된 아이는 누구도 쓸 수 없다 (policy 2-1-2) — 그때도 None."""

    if user is None or child_profile_id is None:
        return None
    return db.scalars(
        select(ChildMember)
        .join(ChildProfile, ChildProfile.id == ChildMember.child_profile_id)
        .where(
            ChildMember.child_profile_id == child_profile_id,
            ChildMember.user_id == user.id,
            ChildMember.status == MemberStatus.active,
            ChildProfile.consent_status == ConsentStatus.active,
        )
    ).first()


def guardian_of(db: Session, user: User, child_profile_id: uuid.UUID) -> ChildMember:
    """이 아이의 보호자 연결. 보호자가 아니면(교사 · 남) 없는 아이처럼 404 — 초대 · 연결 관리는 보호자만 한다"""

    m = member_of(db, user, child_profile_id)
    if m is None or m.relation != ChildRelation.guardian:
        raise AppError("CHILD_NOT_FOUND", "아이를 찾을 수 없어요.", 404)
    return m


def create_invitation(db: Session, user: User, child_profile_id: uuid.UUID) -> ChildInvitation:
    guardian_of(db, user, child_profile_id)
    for _ in range(10):
        code = "".join(secrets.choice(_CODE_CHARS) for _ in range(6))
        if db.scalars(select(ChildInvitation.id).where(ChildInvitation.code == code)).first() is None:
            break
    inv = ChildInvitation(child_profile_id=child_profile_id, code=code, relation=ChildRelation.teacher,
                          created_by=user.id, expires_at=utcnow() + timedelta(days=INVITE_DAYS))
    db.add(inv)
    db.commit()
    return inv


def accept_invitation(db: Session, user: User, code: str) -> ChildMember:
    """코드를 받은 계정을 그 아이와 교사로 연결한다. 잘못 · 만료 · 이미 쓴 코드는 같은 답(INVITE_INVALID)."""

    inv = db.scalars(select(ChildInvitation).where(ChildInvitation.code == code.strip().upper())).first()
    # SQLite(시험)는 시간대를 지워 돌려준다 — 저장할 때 UTC 였으니 UTC 로 본다
    expires = None if inv is None else (inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=utcnow().tzinfo))
    if inv is None or inv.used_at is not None or expires < utcnow():
        raise AppError("INVITE_INVALID", "코드가 맞지 않거나 기한이 지났어요. 보호자님께 새 코드를 받아 주세요.", 404)
    existing = db.scalars(select(ChildMember).where(
        ChildMember.child_profile_id == inv.child_profile_id, ChildMember.user_id == user.id)).first()
    if existing is not None and existing.status == MemberStatus.active:
        raise AppError("ALREADY_LINKED", "이미 연결된 아이예요.", 409)
    if existing is not None:   # 예전에 끊긴 연결이면 다시 연다 (집 공유는 다시 끔)
        existing.relation, existing.status, existing.share_home, existing.ended_at = inv.relation, MemberStatus.active, False, None
        member = existing
    else:
        member = ChildMember(child_profile_id=inv.child_profile_id, user_id=user.id, relation=inv.relation,
                             status=MemberStatus.active, share_home=False)
        db.add(member)
    inv.used_at, inv.used_by = utcnow(), user.id
    db.commit()
    return member


def end_member(db: Session, member: ChildMember) -> None:
    """연결을 끊는다. 자료는 아이에게 남는다 (교사가 학교에서 올린 그림도)"""

    member.status, member.ended_at = MemberStatus.ended, utcnow()
    db.commit()


def child_for_upload(db: Session, user: User, child_profile_id: uuid.UUID | None) -> tuple[uuid.UUID, str]:
    """그림을 붙일 아이와 「어디서 만들었나」. 아이를 고르지 않으면 계정의 기본 아이(집).
    고른 아이와 연결이 없으면 404. 교사 연결로 올리면 학교, 보호자 연결이면 집"""

    if child_profile_id is None:
        return default_child(db, user).id, "home"
    m = member_of(db, user, child_profile_id)
    if m is None:
        raise AppError("CHILD_NOT_FOUND", "아이를 찾을 수 없어요.", 404)
    return child_profile_id, "school" if m.relation == ChildRelation.teacher else "home"
