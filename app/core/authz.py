"""누가 무엇을 볼 수 있는지 정한다.

그림과 이야기에는 아이가 그린 것이 담긴다. 주소(UUID)를 아는 것만으로 남의 것을
보거나 고칠 수 있으면 안 된다.

규칙은 하나다. **자료에 주인이 있으면 그 주인만 손댈 수 있다.**

- 자료의 주인은 아이다 (보호자 · 교사 계정 1단계, 2026-11-17). 그림에 `child_profile_id` 가 있으면
  **그 아이와 연결된 어른**(app/services/children.member_of)이 접근한다. 올린 계정(`user_id`)도 그대로 접근한다
  — 1단계는 예전 방식도 함께 허용해, 배포하는 순간 예전 이야기가 안 보이는 일이 없게 한다
- 로그인하고 올린 그림 → `user_id` 가 찍힌다. 그 계정만 접근한다
- 로그인하지 않고 올린 그림 → 주인이 없다. 주소를 아는 사람이 쓴다
  (아이는 계정 없이도 끝까지 갈 수 있어야 한다 — F-ACC-01)

남의 것이면 403이 아니라 **404** 를 돌려준다. 403 은 「그 자료가 있긴 하다」를
알려주는 셈이기 때문이다.
"""

import uuid

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Character, Story, User
from app.models.child import ChildRelation
from app.services.children import member_of


def _deny() -> AppError:
    return AppError("CHARACTER_NOT_FOUND", "캐릭터를 찾을 수 없어요.", 404)


def can_access(db: Session, character: Character, user: User | None, write: bool = False) -> bool:
    """이 계정이 이 그림(과 그 이야기)을 볼 수(write=False) · 고치고 지울 수(write=True) 있나.

    권한 표 (설계 검토 「보호자-교사-계정」 4장, 3단계 2026-11-17):
    | | 올린 계정 | 보호자 연결 | 교사 연결 |
    | 보기 | ✅ | ✅ | 학교에서 만든 것(context=school) · 보호자가 「집에서 만든 것도 공유」를 켰으면 집 것도 |
    | 고치기 · 지우기 | ✅ | ✅ | ❌ (자기가 올린 것은 「올린 계정」으로 ✅) |
    주인 없는 예전 그림(비회원 시절)은 누구나 (주소를 아는 사람). 학교/집 표시가 없는 예전 그림은 집 것으로 본다"""

    if character.user_id is None and character.child_profile_id is None:
        return True
    if user is None:
        return False
    if character.user_id == user.id:                       # 올린 계정
        return True
    member = member_of(db, user, character.child_profile_id)
    if member is None:
        return False
    if member.relation == ChildRelation.guardian:
        return True
    if write:
        return False
    return character.context == "school" or member.share_home


def owned_character(db: Session, character_id: uuid.UUID, user: User | None, write: bool = False) -> Character:
    """캐릭터를 가져오되, 남의 것이면 없는 것처럼 답한다. write: 고치기 · 지우기 (볼 수만 있으면 그것도 없는 것처럼)"""

    character = db.get(Character, character_id)
    if character is None or not can_access(db, character, user, write):
        raise _deny()
    return character


def owned_story(db: Session, story_id: uuid.UUID, user: User | None, write: bool = False) -> Story:
    """이야기는 그림을 따라간다. 그림 주인이 이야기 주인이다."""

    story = db.get(Story, story_id)
    if story is None:
        raise AppError("STORY_NOT_FOUND", "이야기를 찾을 수 없어요.", 404)
    character = db.get(Character, story.character_id)
    if character is not None and not can_access(db, character, user, write):
        raise AppError("STORY_NOT_FOUND", "이야기를 찾을 수 없어요.", 404)
    return story
