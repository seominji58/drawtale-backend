"""아이 프로필과 어른 연결 (보호자 · 교사 계정 설계 1단계, 2026-11-17).

자료(그림 · 이야기 · 활동 기록)의 주인을 「로그인한 계정」이 아니라 「아이」로 옮기는 기반이다.
학교 태블릿에서 교사 계정으로 만든 이야기를 집에서 보호자 계정으로 볼 수 없던 문제
(설계 검토 문서 「보호자-교사-계정-설계-검토」 1장)를 풀려면, 자료가 아이에게 붙고 어른은
그 아이와 「연결」돼야 한다. 역할은 계정이 아니라 연결마다 둔다 — 한 사람이 자기 아이에게는
보호자, 반 아이들에게는 교사일 수 있다 (pt_docs policy 아동-개인정보-AI안전 2-1).

1단계는 표만 만들고 기존 자료를 옮긴다. 계정마다 「기본 아이 프로필」 하나, 그 계정은 보호자 연결.
화면은 그대로다. 교사 연결 · 초대 코드 · 학교/집 보기 권한은 다음 단계.
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, UniqueConstraint, Uuid, false
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import IdMixin, TimestampMixin


class ChildRelation:
    guardian = "guardian"   # 보호자 (법정대리인) — 동의 · 철회를 할 수 있다
    teacher = "teacher"     # 교사 · 치료사 — 법정대리인이 아니라 동의를 할 수 없다


class MemberStatus:
    pending = "pending"     # 초대했지만 아직 받지 않음 (다음 단계)
    active = "active"
    ended = "ended"         # 연결을 끊었거나 학년이 끝남 — 자료는 아이에게 남는다


class ConsentStatus:
    pending = "pending"     # 교사가 만들고 보호자 동의를 기다림 — 아무것도 할 수 없다 (다음 단계)
    active = "active"
    withdrawn = "withdrawn"


class ChildProfile(IdMixin, TimestampMixin, Base):
    """아이 한 명. 실명 · 생년월일 · 사진을 두지 않는다 (최소 수집, policy 2-2)."""

    __tablename__ = "child_profiles"

    # 화면에 부르는 이름(별명). 실명을 권하지 않는다. 없어도 된다
    nickname: Mapped[str | None] = mapped_column(String(20), default=None)
    # 보호자가 만들면 동의와 함께 active. 교사가 만든 프로필은 동의 전까지 pending (다음 단계)
    consent_status: Mapped[str] = mapped_column(
        String(10), default=ConsentStatus.active, server_default=ConsentStatus.active
    )
    # 아이 번호 (#K7M2-Q9 처럼, 하이픈 없이 8자리 저장). 보호자가 선생님께 알려 주면 선생님이 이 아이에 붙는다
    # (설계 3-2 「보호자가 먼저」). 보호자만 본다. 보호자가 새로 바꿀 수 있다
    number: Mapped[str | None] = mapped_column(String(12), default=None, unique=True)
    # 아이가 고른 표시 (동물 · 색) — 글자를 못 읽는 아이가 「오늘은 누구예요?」에서 자기를 찾는다. 사진은 쓰지 않는다
    icon: Mapped[str | None] = mapped_column(String(20), default=None)
    # 이 프로필을 만든 계정 (만든 사람과 동의한 사람이 다를 수 있다 — guardian_consents)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), default=None
    )


class ChildMember(IdMixin, TimestampMixin, Base):
    """어른과 아이의 연결. 이 연결이 있어야 그 아이의 자료를 본다 (app/core/authz.py)."""

    __tablename__ = "child_members"
    __table_args__ = (UniqueConstraint("child_profile_id", "user_id"),)

    child_profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("child_profiles.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    relation: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default=MemberStatus.active)
    # 교사 연결일 때 집에서 만든 것도 보여 줄지 — 보호자가 정한다. 기본 끔 (다음 단계에서 쓴다)
    share_home: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class ChildInvitation(IdMixin, TimestampMixin, Base):
    """보호자가 교사에게 주는 연결 코드 (3단계, 2026-11-17, 설계 검토 5장 흐름 A).

    보호자가 직접 동의하고 직접 공유하므로 법적 부담이 작다. 한 번 쓰면 끝, 7일 뒤 만료.
    코드를 받은 계정은 그 아이와 교사로 연결된다 (학교에서 만든 것만 보고, 집 것은 보호자가 켜면)."""

    __tablename__ = "child_invitations"

    child_profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("child_profiles.id", ondelete="CASCADE"), index=True
    )
    # 헷갈리는 글자(0 · O · 1 · I · L)를 뺀 6자리
    code: Mapped[str] = mapped_column(String(12), unique=True)
    relation: Mapped[str] = mapped_column(String(10), default=ChildRelation.teacher)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), default=None
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    used_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), default=None
    )


class ConsentMethod:
    guardian_self = "guardian_self"     # 보호자가 직접 가입 · 동의 (본인인증)
    school_written = "school_written"   # 학교가 받은 서명 동의서 (시행령 제17조의2 서면 방법), 교사가 확인 표시


class GuardianConsent(IdMixin, TimestampMixin, Base):
    """이 아이의 개인정보 처리 동의를 어떻게 확인했는지 (설계 「보호자-교사-계정」 7장, 2026-11-18).

    원칙 1 「만들기는 그 자리의 동의로 바로」: 집은 보호자 본인, 학교는 학교가 받은 서명 동의서.
    동의서 원본은 학교가 보관하고, 우리는 누가 · 언제 · 어떤 방법으로 확인했다고 표시했는지만 남긴다 (신원 정보 없음)."""

    __tablename__ = "guardian_consents"

    child_profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("child_profiles.id", ondelete="CASCADE"), index=True
    )
    method: Mapped[str] = mapped_column(String(20))
    # 확인한 계정 (보호자 본인 · 확인 표시를 한 교사)
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), default=None
    )
    # 학교 이용일 때 「학교가 학습지원 소프트웨어로 선정함」 확인 (2026-03 시행 초 · 중등교육법)
    school_selected: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
