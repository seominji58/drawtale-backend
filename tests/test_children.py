"""아이 프로필 · 어른 연결 1단계 (보호자 · 교사 계정 설계, 2026-11-17).

자료의 주인은 아이이고, 그 아이와 연결된 어른이 본다. 1단계는 계정마다 기본 아이 하나를 두고
예전 방식(올린 계정)도 함께 허용한다 — 화면 · API 동작은 그대로여야 한다.
"""

import uuid

from sqlalchemy import select

from app.core.auth import issue_token
from app.db.session import SessionLocal
from app.models import Character, ChildMember, ChildProfile, User
from app.models.child import ChildRelation, ConsentStatus, MemberStatus
from app.models.mixins import utcnow


def _account() -> tuple[uuid.UUID, dict]:
    with SessionLocal() as db:
        user = User(terms_agreed_at=utcnow())
        db.add(user)
        db.flush()
        token = issue_token(db, user)
        db.commit()
        return user.id, {"Authorization": f"Bearer {token}"}


def _upload(client, png_bytes, headers) -> str:
    res = client.post("/api/v1/characters", files={"image": ("d.png", png_bytes, "image/png")}, headers=headers)
    assert res.status_code == 202
    return res.json()["character_id"]


def _child_of(character_id: str) -> uuid.UUID:
    with SessionLocal() as db:
        return db.get(Character, uuid.UUID(character_id)).child_profile_id


def _link(child_id: uuid.UUID, user_id: uuid.UUID, relation: str, status: str = MemberStatus.active) -> None:
    with SessionLocal() as db:
        db.add(ChildMember(child_profile_id=child_id, user_id=user_id, relation=relation, status=status))
        db.commit()


def test_upload_goes_to_the_accounts_default_child(client, png_bytes):
    """그림은 계정의 기본 아이에게 붙고, 그 계정은 보호자로 연결된다. 두 번째 그림도 같은 아이."""

    uid, h = _account()
    a, b = _upload(client, png_bytes, h), _upload(client, png_bytes, h)
    child = _child_of(a)
    assert child is not None and child == _child_of(b)
    with SessionLocal() as db:
        members = list(db.scalars(select(ChildMember).where(ChildMember.child_profile_id == child)))
        assert [(m.user_id, m.relation, m.status) for m in members] == [(uid, ChildRelation.guardian, MemberStatus.active)]
        assert db.get(ChildProfile, child).consent_status == ConsentStatus.active


def test_another_adult_linked_to_the_child_can_see_it(client, png_bytes):
    """교사가 학교에서 올린 그림을 보호자도 본다 — 같은 아이와 연결돼 있으면 (이번 설계의 목적)."""

    teacher_id, teacher = _account()
    character = _upload(client, png_bytes, teacher)
    guardian_id, guardian = _account()
    url = f"/api/v1/characters/{character}"
    assert client.get(url, headers=guardian).status_code == 404        # 연결 전에는 없는 것처럼
    _link(_child_of(character), guardian_id, ChildRelation.guardian)
    assert client.get(url, headers=guardian).status_code == 200


def test_ended_or_pending_link_cannot_see(client, png_bytes):
    _, owner = _account()
    character = _upload(client, png_bytes, owner)
    child = _child_of(character)
    ended_id, ended = _account()
    pending_id, pending = _account()
    _link(child, ended_id, ChildRelation.teacher, MemberStatus.ended)
    _link(child, pending_id, ChildRelation.teacher, MemberStatus.pending)
    url = f"/api/v1/characters/{character}"
    assert client.get(url, headers=ended).status_code == 404
    assert client.get(url, headers=pending).status_code == 404


def test_child_waiting_for_consent_is_closed_to_linked_adults(client, png_bytes):
    """동의를 기다리거나 철회된 아이의 자료는 연결된 어른도 못 쓴다 (policy 2-1-2)."""

    _, owner = _account()
    character = _upload(client, png_bytes, owner)
    child = _child_of(character)
    other_id, other = _account()
    _link(child, other_id, ChildRelation.teacher)
    with SessionLocal() as db:
        db.get(ChildProfile, child).consent_status = ConsentStatus.pending
        db.commit()
    assert client.get(f"/api/v1/characters/{character}", headers=other).status_code == 404


def test_old_character_without_child_still_belongs_to_uploader(client, png_bytes):
    """마이그레이션 전 자료처럼 아이가 비어 있어도 올린 계정은 그대로 본다 (1단계는 예전 방식도 허용)."""

    _, owner = _account()
    character = _upload(client, png_bytes, owner)
    with SessionLocal() as db:
        db.get(Character, uuid.UUID(character)).child_profile_id = None
        db.commit()
    url = f"/api/v1/characters/{character}"
    assert client.get(url, headers=owner).status_code == 200
    assert client.get(url, headers=_account()[1]).status_code == 404


def test_deleting_account_removes_its_child_and_links(client, png_bytes):
    uid, h = _account()
    child = _child_of(_upload(client, png_bytes, h))
    assert client.delete("/api/v1/auth/me", headers=h).status_code in (200, 204)
    with SessionLocal() as db:
        assert db.get(ChildProfile, child) is None
        assert db.scalars(select(ChildMember).where(ChildMember.user_id == uid)).first() is None


# ---- 2단계: 아이 목록 · 아이별 이야기 목록 · 이야기 지우기 ----

def _story(character_id: str, status: str = "succeeded", place: str = "숲") -> str:
    from app.models import Story

    with SessionLocal() as db:
        s = Story(character_id=uuid.UUID(character_id), status=status, place=place, problem="길을 잃었어요",
                  action="걸었어요", result="찾았어요", text="옛날에")
        db.add(s)
        db.commit()
        return str(s.id)


def test_list_children_shows_linked_children_only(client, png_bytes):
    uid, h = _account()
    assert client.get("/api/v1/children", headers=h).json() == []      # 그림을 올리기 전에는 아이가 없다
    child = _child_of(_upload(client, png_bytes, h))
    res = client.get("/api/v1/children", headers=h).json()
    assert [{k: r[k] for k in ("id", "nickname", "relation")} for r in res] == [{"id": str(child), "nickname": None, "relation": "guardian"}]
    assert res[0]["number"] and res[0]["guardian_status"] is None   # 보호자에게는 아이 번호
    assert client.get("/api/v1/children", headers=_account()[1]).json() == []


def test_child_stories_are_seen_from_another_linked_account(client, png_bytes):
    """학교 태블릿(교사 계정)에서 만든 이야기가 연결된 보호자 계정의 책장 목록에 나온다 — 이번 설계의 목적."""

    _, school = _account()
    character = _upload(client, png_bytes, school)
    done = _story(character, place="숲")
    _story(character, status="running", place="바다")               # 만드는 중인 것은 책장에 아직 없다
    child = _child_of(character)
    home_id, home = _account()
    url = f"/api/v1/children/{child}/stories"
    assert client.get(url, headers=home).status_code == 404            # 연결 전에는 없는 아이처럼
    _link(child, home_id, ChildRelation.guardian)
    res = client.get(url, headers=home)
    assert res.status_code == 200
    assert [s["id"] for s in res.json()] == [done]


def test_delete_story_removes_it_from_the_list(client, png_bytes):
    _, h = _account()
    character = _upload(client, png_bytes, h)
    a, b = _story(character), _story(character)
    child = _child_of(character)
    assert client.delete(f"/api/v1/stories/{a}", headers=_account()[1]).status_code == 404   # 남의 것
    assert client.delete(f"/api/v1/stories/{a}", headers=h).status_code == 204
    ids = [s["id"] for s in client.get(f"/api/v1/children/{child}/stories", headers=h).json()]
    assert ids == [b]
    assert client.get(f"/api/v1/characters/{character}", headers=h).status_code == 200   # 그림은 남는다
