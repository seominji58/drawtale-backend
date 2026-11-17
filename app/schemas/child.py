import uuid
from datetime import datetime

from pydantic import BaseModel


class ChildSummary(BaseModel):
    """내가 연결된 아이 하나 (GET /children). relation: guardian(보호자) | teacher(교사)"""

    id: uuid.UUID
    nickname: str | None = None
    relation: str
    # 나와 이 아이의 연결 번호 — 선생님이 자기 연결을 끊을 때 (DELETE /children/{id}/members/{member_id})
    member_id: uuid.UUID | None = None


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
