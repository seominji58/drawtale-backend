import uuid
from datetime import datetime

from typing import Literal

from pydantic import BaseModel, Field


class ChildSummary(BaseModel):
    """내가 연결된 아이 하나 (GET /children). relation: guardian(보호자) | teacher(교사)"""

    id: uuid.UUID
    nickname: str | None = None
    relation: str
    # 나와 이 아이의 연결 번호 — 선생님이 자기 연결을 끊을 때 (DELETE /children/{id}/members/{member_id})
    member_id: uuid.UUID | None = None
    # 아이가 고른 표시 (「오늘은 누구예요?」)
    icon: str | None = None
    # 아이 번호 — 보호자에게만 (선생님께 알려 주면 선생님이 붙는다). 선생님에게는 None
    number: str | None = None
    # 선생님에게만: 보호자 연결 상태 linked · invited · none. 보호자에게는 None
    guardian_status: str | None = None
    # 내가 볼 수 있는 다 만든 이야기 수 (책장 「학교 12편 · 집 5편」)
    school_stories: int = 0
    home_stories: int = 0


class ChildCreate(BaseModel):
    """아이 추가 (설계 4-2 · 4-3). 선생님(as_relation=teacher)이면 학교 확인 두 가지가 모두 참이어야 한다"""

    as_relation: Literal["guardian", "teacher"] = "guardian"
    nickname: str | None = Field(default=None, max_length=20)
    icon: str | None = Field(default=None, max_length=20)
    school_selected: bool = False
    written_consent: bool = False


class ChildUpdate(BaseModel):
    nickname: str | None = Field(default=None, max_length=20)
    icon: str | None = Field(default=None, max_length=20)


class AttachRequest(BaseModel):
    """선생님이 보호자에게 받은 아이 번호로 붙기 (설계 3-2)"""

    number: str = Field(max_length=20)
    school_selected: bool = False
    written_consent: bool = False


class NumberResponse(BaseModel):
    number: str


class GuardianLinkResponse(BaseModel):
    """선생님 → 보호자 연결 링크의 코드. 화면이 https://www.drawtale.kr/join/{code} 로 만든다"""

    code: str
    expires_at: datetime


class InvitationInfo(BaseModel):
    """링크를 연 사람(로그인 뒤)에게 보여 줄 것"""

    relation: str
    child_nickname: str | None = None
    child_icon: str | None = None


class AcceptRequest(BaseModel):
    """보호자 링크를 받을 때, 이미 있는 내 아이와 합치려면 그 아이 id (설계 3-3)"""

    merge_into: uuid.UUID | None = None


class UseModeUpdate(BaseModel):
    use_mode: Literal["home", "school", "both"]


class InvitationResponse(BaseModel):
    """보호자가 교사에게 주는 연결 코드 (POST /children/{id}/invitations)"""

    code: str
    expires_at: datetime


class MemberResponse(BaseModel):
    """이 아이와 연결된 어른 하나 (GET /children/{id}/members). 이름 · 이메일을 두지 않아 「보호자」 · 「선생님」으로만 보인다"""

    id: uuid.UUID
    relation: str
    share_home: bool
    is_me: bool
    since: datetime


class MemberUpdate(BaseModel):
    """보호자가 선생님 연결에 「집에서 만든 것도 보여 주기」를 켜고 끈다"""

    share_home: bool
