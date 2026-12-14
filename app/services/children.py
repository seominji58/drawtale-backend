"""아이 프로필 · 어른 연결 (보호자 · 선생님 계정, 2026-11-17 1~3단계, 2026-11-18 다시 설계).

원칙 네 개 (설계 「보호자-교사-계정」 2장):
1. 만들기는 그 자리의 동의로 바로 — 집은 보호자 본인, 학교는 학교가 받은 서명 동의서 (승인 대기 없음)
2. 보호자 쪽으로는 언제나 열림 — 학교 기록을 법정대리인에게 보여 주는 것은 열람권이다
3. 선생님 쪽으로는 보호자가 열 때만 — 집 기록 공유 (share_home)
4. 같은 아이는 한 책장 — 따로 생겼으면 합친다 (merge_children)
"""

import secrets
import uuid
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Character, ChildInvitation, ChildMember, ChildProfile, GuardianConsent, User
from app.models.child import ChildRelation, ConsentMethod, ConsentStatus, MemberStatus
from app.models.mixins import utcnow

# 헷갈리는 글자(0 · O · 1 · I · L)를 뺀 글자
_CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
INVITE_DAYS = 7          # 보호자 → 선생님 코드 (3단계, 아이 번호가 생겨 화면에서는 쓰지 않는다)
GUARDIAN_LINK_DAYS = 30  # 선생님 → 보호자 링크 (알림장으로 보내고 보호자가 시간 날 때 연다)
# 아이가 「오늘은 누구예요?」에서 자기를 찾는 표시 (사진 대신). 만들 때 돌아가며 붙이고 설정에서 바꾼다
ICONS = ("🐰", "🐻", "🐱", "🐶", "🦊", "🐼", "🐸", "🐥", "🐯", "🐨")


def _code(n: int) -> str:
    return "".join(secrets.choice(_CODE_CHARS) for _ in range(n))


def new_number(db: Session) -> str:
    """아이 번호 8자리 (화면에는 #K7M2-Q9KX 처럼 넷씩 끊어 보인다)"""
    for _ in range(20):
        n = _code(8)
        if db.scalars(select(ChildProfile.id).where(ChildProfile.number == n)).first() is None:
            return n
    raise AppError("NUMBER_FAILED", "아이 번호를 만들지 못했어요. 다시 해 주세요.", 500)


def _new_child(db: Session, user: User, nickname: str | None, icon: str | None) -> ChildProfile:
    count = db.scalars(select(ChildMember.id).where(ChildMember.user_id == user.id)).all()
    child = ChildProfile(consent_status=ConsentStatus.active, created_by=user.id, nickname=(nickname or "").strip()[:20] or None,
                         icon=icon or ICONS[len(count) % len(ICONS)], number=new_number(db))
    db.add(child)
    db.flush()
    return child


def _consent(db: Session, child_id: uuid.UUID, user: User, method: str, school_selected: bool = False) -> None:
    db.add(GuardianConsent(child_profile_id=child_id, method=method, confirmed_by=user.id, school_selected=school_selected))


def _link(db: Session, child_id: uuid.UUID, user: User, relation: str) -> ChildMember:
    """연결을 만들거나 끊겼던 연결을 다시 연다. 이미 보호자면 보호자로 남긴다 (보호자가 더 넓다)"""
    m = db.scalars(select(ChildMember).where(ChildMember.child_profile_id == child_id, ChildMember.user_id == user.id)).first()
    if m is None:
        m = ChildMember(child_profile_id=child_id, user_id=user.id, relation=relation, status=MemberStatus.active, share_home=False)
        db.add(m)
    else:
        if not (m.status == MemberStatus.active and m.relation == ChildRelation.guardian):
            m.relation = relation
        m.status, m.ended_at = MemberStatus.active, None
    db.flush()
    return m


def _school_checks(school_selected: bool, written_consent: bool) -> None:
    """학교에서 쓰기 전 확인 두 가지 (설계 4-3 · 7장). 하나라도 아니면 아이를 붙이지 못한다"""
    if not (school_selected and written_consent):
        raise AppError("SCHOOL_CHECK_REQUIRED",
                       "학교 선정과 보호자 서명 동의서를 모두 확인해야 해요. 아니면 보호자께 직접 가입을 부탁해 주세요.", 422)


def default_child(db: Session, user: User) -> ChildProfile:
    """이 계정이 보호자로 연결된 첫 아이. 없으면 만든다 (보호자 본인이 가입 · 동의한 계정, 원칙 1).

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
    child = _new_child(db, user, None, None)
    _link(db, child.id, user, ChildRelation.guardian)
    _consent(db, child.id, user, ConsentMethod.guardian_self)
    return child


def create_child(db: Session, user: User, as_relation: str, nickname: str | None, icon: str | None,
                 school_selected: bool = False, written_consent: bool = False) -> ChildMember:
    """아이 추가. 보호자면 본인 동의(guardian_self), 선생님이면 학교 확인 두 가지(school_written). 바로 쓴다 (원칙 1)"""

    if as_relation == ChildRelation.teacher:
        _school_checks(school_selected, written_consent)
    child = _new_child(db, user, nickname, icon)
    m = _link(db, child.id, user, as_relation)
    if as_relation == ChildRelation.teacher:
        _consent(db, child.id, user, ConsentMethod.school_written, school_selected=True)
    else:
        _consent(db, child.id, user, ConsentMethod.guardian_self)
    db.commit()
    return m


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
    """이 아이의 보호자 연결. 보호자가 아니면(교사 · 남) 없는 아이처럼 404"""

    m = member_of(db, user, child_profile_id)
    if m is None or m.relation != ChildRelation.guardian:
        raise AppError("CHILD_NOT_FOUND", "아이를 찾을 수 없어요.", 404)
    return m


def teacher_of(db: Session, user: User, child_profile_id: uuid.UUID) -> ChildMember:
    m = member_of(db, user, child_profile_id)
    if m is None or m.relation != ChildRelation.teacher:
        raise AppError("CHILD_NOT_FOUND", "아이를 찾을 수 없어요.", 404)
    return m


def has_guardian(db: Session, child_profile_id: uuid.UUID) -> bool:
    return db.scalars(select(ChildMember.id).where(
        ChildMember.child_profile_id == child_profile_id, ChildMember.relation == ChildRelation.guardian,
        ChildMember.status == MemberStatus.active)).first() is not None


def renew_number(db: Session, user: User, child_profile_id: uuid.UUID) -> str:
    """보호자가 아이 번호를 새로 바꾼다 (번호가 퍼졌을 때). 이미 붙은 선생님 연결은 그대로"""
    guardian_of(db, user, child_profile_id)
    child = db.get(ChildProfile, child_profile_id)
    child.number = new_number(db)
    db.commit()
    return child.number


def attach_by_number(db: Session, user: User, number: str, school_selected: bool, written_consent: bool) -> ChildMember:
    """선생님이 보호자에게 받은 아이 번호로 그 아이에 붙는다 (설계 3-2, 승인 없음). 선생님은 학교 기록만 본다 (원칙 3).
    번호로 붙어도 학교 확인 두 가지는 똑같이 한다"""

    _school_checks(school_selected, written_consent)
    clean = "".join(ch for ch in number.upper() if ch.isalnum())
    child = db.scalars(select(ChildProfile).where(ChildProfile.number == clean,
                                                  ChildProfile.consent_status == ConsentStatus.active)).first()
    if child is None:
        raise AppError("NUMBER_INVALID", "아이 번호가 맞지 않아요. 보호자님께 다시 확인해 주세요.", 404)
    existing = member_of(db, user, child.id)
    if existing is not None:
        raise AppError("ALREADY_LINKED", "이미 연결된 아이예요.", 409)
    m = _link(db, child.id, user, ChildRelation.teacher)
    _consent(db, child.id, user, ConsentMethod.school_written, school_selected=True)
    db.commit()
    return m


def _valid_invitation(db: Session, code: str) -> ChildInvitation:
    inv = db.scalars(select(ChildInvitation).where(ChildInvitation.code == code.strip().upper())).first()
    # SQLite(시험)는 시간대를 지워 돌려준다 — 저장할 때 UTC 였으니 UTC 로 본다
    expires = None if inv is None else (inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=utcnow().tzinfo))
    if inv is None or inv.used_at is not None or expires < utcnow():
        raise AppError("INVITE_INVALID", "링크(코드)가 맞지 않거나 기한이 지났어요. 새로 받아 주세요.", 404)
    return inv


def create_invitation(db: Session, user: User, child_profile_id: uuid.UUID) -> ChildInvitation:
    """보호자 → 선생님 코드 (3단계). 아이 번호(attach_by_number)가 생겨 화면에서는 쓰지 않지만 계약은 남긴다"""
    guardian_of(db, user, child_profile_id)
    inv = ChildInvitation(child_profile_id=child_profile_id, code=_unique_code(db, 6), relation=ChildRelation.teacher,
                          created_by=user.id, expires_at=utcnow() + timedelta(days=INVITE_DAYS))
    db.add(inv)
    db.commit()
    return inv


def _unique_code(db: Session, n: int) -> str:
    for _ in range(20):
        code = _code(n)
        if db.scalars(select(ChildInvitation.id).where(ChildInvitation.code == code)).first() is None:
            return code
    raise AppError("CODE_FAILED", "코드를 만들지 못했어요. 다시 해 주세요.", 500)


def create_guardian_link(db: Session, user: User, child_profile_id: uuid.UUID) -> ChildInvitation:
    """선생님 → 보호자 연결 링크 (설계 3-1). 받은 보호자는 그 아이의 보호자가 되어 학교 기록을 전부 본다 (원칙 2).
    아이마다 하나, 한 번만 쓰고 30일 뒤 만료. 새로 만들면 앞 링크는 쓸 수 없게 한다"""
    teacher_of(db, user, child_profile_id)
    now = utcnow()
    db.execute(update(ChildInvitation).where(
        ChildInvitation.child_profile_id == child_profile_id, ChildInvitation.relation == ChildRelation.guardian,
        ChildInvitation.used_at.is_(None)).values(expires_at=now))
    inv = ChildInvitation(child_profile_id=child_profile_id, code=_unique_code(db, 10), relation=ChildRelation.guardian,
                          created_by=user.id, expires_at=now + timedelta(days=GUARDIAN_LINK_DAYS))
    db.add(inv)
    db.commit()
    return inv


def guardian_link_status(db: Session, child_profile_id: uuid.UUID) -> str:
    """선생님 화면 「보호자 연결됨 / 링크 보냄 / 아직」"""
    if has_guardian(db, child_profile_id):
        return "linked"
    inv = db.scalars(select(ChildInvitation).where(
        ChildInvitation.child_profile_id == child_profile_id, ChildInvitation.relation == ChildRelation.guardian,
        ChildInvitation.used_at.is_(None)).order_by(ChildInvitation.created_at.desc())).first()
    if inv is not None:
        expires = inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=utcnow().tzinfo)
        if expires > utcnow():
            return "invited"
    return "none"


def invitation_info(db: Session, code: str) -> ChildInvitation:
    """링크를 연 사람에게 보여 줄 것 (로그인한 뒤에만). 쓴 · 만료된 링크는 INVITE_INVALID"""
    return _valid_invitation(db, code)


def accept_invitation(db: Session, user: User, code: str, merge_into: uuid.UUID | None = None) -> ChildMember:
    """링크 · 코드를 받은 계정을 그 아이와 연결한다.
    - 보호자 링크(relation=guardian): 보호자가 된다. merge_into 가 자기 아이면 학교 아이를 그 아이로 합친다 (원칙 4)
    - 선생님 코드(relation=teacher): 선생님이 된다 (3단계)"""

    inv = _valid_invitation(db, code)
    existing = member_of(db, user, inv.child_profile_id)
    if existing is not None and (existing.relation == inv.relation or existing.relation == ChildRelation.guardian):
        raise AppError("ALREADY_LINKED", "이미 연결된 아이예요.", 409)
    m = _link(db, inv.child_profile_id, user, inv.relation)
    if inv.relation == ChildRelation.guardian:
        _consent(db, inv.child_profile_id, user, ConsentMethod.guardian_self)
    inv.used_at, inv.used_by = utcnow(), user.id
    db.flush()
    if inv.relation == ChildRelation.guardian and merge_into is not None and merge_into != inv.child_profile_id:
        guardian_of(db, user, merge_into)
        merge_children(db, source=inv.child_profile_id, target=merge_into)
        m = member_of(db, user, merge_into)
    db.commit()
    return m


def merge_children(db: Session, source: uuid.UUID, target: uuid.UUID) -> None:
    """source 아이의 그림 · 연결 · 링크 · 동의 기록을 target 으로 옮기고 source 를 지운다 (원칙 4 「같은 아이는 한 책장」).
    같은 어른이 둘 다에 연결돼 있으면 더 넓은 쪽(보호자)으로 하나만 남긴다. commit 은 부르는 쪽이"""

    db.execute(update(Character).where(Character.child_profile_id == source).values(child_profile_id=target))
    for m in db.scalars(select(ChildMember).where(ChildMember.child_profile_id == source)).all():
        other = db.scalars(select(ChildMember).where(ChildMember.child_profile_id == target,
                                                     ChildMember.user_id == m.user_id)).first()
        if other is None:
            m.child_profile_id = target
            continue
        if other.status != MemberStatus.active and m.status == MemberStatus.active:
            other.status, other.ended_at, other.relation = MemberStatus.active, None, m.relation
        elif m.relation == ChildRelation.guardian and m.status == MemberStatus.active:
            other.relation = ChildRelation.guardian
        other.share_home = other.share_home or m.share_home
        db.delete(m)
    db.execute(update(ChildInvitation).where(ChildInvitation.child_profile_id == source).values(child_profile_id=target))
    db.execute(update(GuardianConsent).where(GuardianConsent.child_profile_id == source).values(child_profile_id=target))
    db.flush()
    db.delete(db.get(ChildProfile, source))
    db.flush()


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
