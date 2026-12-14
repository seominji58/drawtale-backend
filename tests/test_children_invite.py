"""보호자 · 교사 계정 3단계: 연결 코드 · 학교/집 · 권한 표 (2026-11-17, 설계 검토 4 · 5장).

| | 올린 계정 | 보호자 | 교사 |
| 보기 | ✅ | ✅ | 학교 것 · 보호자가 공유를 켠 집 것 |
| 고치기 · 지우기 | ✅ | ✅ | ❌ |
"""

import uuid
from datetime import timedelta

from app.core.auth import issue_token
from app.db.session import SessionLocal
from app.models import Character, ChildInvitation, Story, User
from app.models.mixins import utcnow


def _account() -> tuple[uuid.UUID, dict]:
    with SessionLocal() as db:
        user = User(terms_agreed_at=utcnow())
        db.add(user)
        db.flush()
        token = issue_token(db, user)
        db.commit()
        return user.id, {"Authorization": f"Bearer {token}"}


def _upload(client, png, h, child=None) -> str:
    data = {"child_id": child} if child else {}
    res = client.post("/api/v1/characters", files={"image": ("d.png", png, "image/png")}, data=data, headers=h)
    assert res.status_code == 202, res.text
    return res.json()["character_id"]


def _story(character_id: str) -> str:
    with SessionLocal() as db:
        s = Story(character_id=uuid.UUID(character_id), status="succeeded", place="숲", problem="p", action="a",
                  result="r", text="옛날에")
        db.add(s)
        db.commit()
        return str(s.id)


def _teacher_link(client, home, child) -> dict:
    members = client.get(f"/api/v1/children/{child}/members", headers=home).json()
    return [m for m in members if m["relation"] == "teacher"][0]


def _family(client, png):
    """보호자(집에서 그림 하나) + 연결 코드로 이어진 교사"""
    _, home = _account()
    home_char = _upload(client, png, home)
    child = client.get("/api/v1/children", headers=home).json()[0]["id"]
    code = client.post(f"/api/v1/children/{child}/invitations", headers=home)
    assert code.status_code == 201
    _, school = _account()
    res = client.post(f"/api/v1/invitations/{code.json()['code']}/accept", headers=school)
    assert res.status_code == 200
    assert {k: res.json()[k] for k in ("id", "nickname", "relation")} == {"id": child, "nickname": None, "relation": "teacher"}
    return home, school, child, home_char


def test_teacher_upload_is_school_and_guardian_sees_it(client, png_bytes):
    home, school, child, _ = _family(client, png_bytes)
    char = _upload(client, png_bytes, school, child)
    with SessionLocal() as db:
        c = db.get(Character, uuid.UUID(char))
        assert (str(c.child_profile_id), c.context) == (child, "school")
    story = _story(char)
    assert [s["id"] for s in client.get(f"/api/v1/children/{child}/stories", headers=home).json()] == [story]
    assert client.get(f"/api/v1/stories/{story}", headers=home).status_code == 200


def test_teacher_sees_home_only_when_shared(client, png_bytes):
    home, school, child, home_char = _family(client, png_bytes)
    home_story = _story(home_char)
    url = f"/api/v1/children/{child}/stories"
    assert client.get(url, headers=school).json() == []
    assert client.get(f"/api/v1/stories/{home_story}", headers=school).status_code == 404
    teacher = _teacher_link(client, home, child)
    res = client.patch(f"/api/v1/children/{child}/members/{teacher['id']}", json={"share_home": True}, headers=home)
    assert res.status_code == 200 and res.json()["share_home"] is True
    assert [s["id"] for s in client.get(url, headers=school).json()] == [home_story]


def test_teacher_cannot_change_or_delete_guardians_things(client, png_bytes):
    home, school, child, home_char = _family(client, png_bytes)
    teacher = _teacher_link(client, home, child)
    client.patch(f"/api/v1/children/{child}/members/{teacher['id']}", json={"share_home": True}, headers=home)
    home_story = _story(home_char)
    assert client.get(f"/api/v1/stories/{home_story}", headers=school).status_code == 200      # 볼 수는 있다
    assert client.delete(f"/api/v1/stories/{home_story}", headers=school).status_code == 404   # 지울 수는 없다
    assert client.patch(f"/api/v1/stories/{home_story}", json={"title": "바꿈"}, headers=school).status_code == 404
    # 자기가 학교에서 만든 것은 지운다
    mine = _story(_upload(client, png_bytes, school, child))
    assert client.delete(f"/api/v1/stories/{mine}", headers=school).status_code == 204


def test_only_guardian_manages_links(client, png_bytes):
    home, school, child, _ = _family(client, png_bytes)
    assert client.post(f"/api/v1/children/{child}/invitations", headers=school).status_code == 404
    assert client.get(f"/api/v1/children/{child}/members", headers=school).status_code == 404
    members = client.get(f"/api/v1/children/{child}/members", headers=home).json()
    guardian = [m for m in members if m["relation"] == "guardian"][0]
    assert guardian["is_me"] is True
    assert client.delete(f"/api/v1/children/{child}/members/{guardian['id']}", headers=home).status_code == 404
    assert client.delete(f"/api/v1/children/{child}/members/{guardian['id']}", headers=school).status_code == 404


def test_teacher_leaves_and_guardian_removes(client, png_bytes):
    home, school, child, _ = _family(client, png_bytes)
    teacher = _teacher_link(client, home, child)
    assert client.delete(f"/api/v1/children/{child}/members/{teacher['id']}", headers=school).status_code == 204
    assert client.get("/api/v1/children", headers=school).json() == []
    assert client.get(f"/api/v1/children/{child}/stories", headers=school).status_code == 404
    # 다시 코드를 받으면 다시 연결되고, 보호자가 끊을 수도 있다
    code = client.post(f"/api/v1/children/{child}/invitations", headers=home).json()["code"]
    assert client.post(f"/api/v1/invitations/{code}/accept", headers=school).status_code == 200
    teacher = _teacher_link(client, home, child)
    assert client.delete(f"/api/v1/children/{child}/members/{teacher['id']}", headers=home).status_code == 204
    assert client.get("/api/v1/children", headers=school).json() == []


def test_bad_codes(client, png_bytes):
    home, school, child, _ = _family(client, png_bytes)
    _, other = _account()
    assert client.post("/api/v1/invitations/ZZZZZZ/accept", headers=other).status_code == 404
    code = client.post(f"/api/v1/children/{child}/invitations", headers=home).json()["code"]
    assert client.post(f"/api/v1/invitations/{code.lower()}/accept", headers=other).status_code == 200   # 소문자도
    assert client.post(f"/api/v1/invitations/{code}/accept", headers=_account()[1]).status_code == 404  # 한 번 쓰면 끝
    old = client.post(f"/api/v1/children/{child}/invitations", headers=home).json()["code"]
    with SessionLocal() as db:
        inv = db.query(ChildInvitation).filter_by(code=old).one()
        inv.expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert client.post(f"/api/v1/invitations/{old}/accept", headers=_account()[1]).status_code == 404   # 만료
    fresh = client.post(f"/api/v1/children/{child}/invitations", headers=home).json()["code"]
    assert client.post(f"/api/v1/invitations/{fresh}/accept", headers=school).status_code == 409        # 이미 연결


def test_upload_to_unlinked_child_is_refused(client, png_bytes):
    _, home = _account()
    _upload(client, png_bytes, home)
    child = client.get("/api/v1/children", headers=home).json()[0]["id"]
    _, stranger = _account()
    res = client.post("/api/v1/characters", files={"image": ("d.png", png_bytes, "image/png")},
                      data={"child_id": child}, headers=stranger)
    assert res.status_code == 404


def test_teacher_leaving_keeps_school_drawings_for_the_child(client, png_bytes):
    """교사가 탈퇴해도 학교에서 올린 그림 · 이야기는 아이의 것이라 보호자 책장에 남는다."""

    home, school, child, _ = _family(client, png_bytes)
    char = _upload(client, png_bytes, school, child)
    story = _story(char)
    assert client.delete("/api/v1/auth/me", headers=school).status_code in (200, 204)
    assert [s["id"] for s in client.get(f"/api/v1/children/{child}/stories", headers=home).json()] == [story]
    with SessionLocal() as db:
        assert db.get(Character, uuid.UUID(char)).user_id is None
