"""보호자 · 선생님 계정 다시 설계 (2026-11-18, 설계 「보호자-교사-계정」).

원칙: ① 만들기는 그 자리의 동의로 바로 ② 보호자 쪽으로는 언제나 열림 ③ 선생님 쪽으로는 보호자가 열 때만 ④ 같은 아이는 한 책장
"""

import uuid

from sqlalchemy import select

from app.core.auth import issue_token
from app.db.session import SessionLocal
from app.models import ChildProfile, GuardianConsent, Story, User
from app.models.mixins import utcnow

CHECKS = {"school_selected": True, "written_consent": True}


def _account() -> dict:
    with SessionLocal() as db:
        user = User(terms_agreed_at=utcnow())
        db.add(user)
        db.flush()
        token = issue_token(db, user)
        db.commit()
        return {"Authorization": f"Bearer {token}"}


def _upload(client, png, h, child) -> str:
    res = client.post("/api/v1/characters", files={"image": ("d.png", png, "image/png")}, data={"child_id": child}, headers=h)
    assert res.status_code == 202, res.text
    return res.json()["character_id"]


def _story(character_id: str) -> str:
    with SessionLocal() as db:
        s = Story(character_id=uuid.UUID(character_id), status="succeeded", place="숲", problem="p", action="a",
                  result="r", text="옛날에")
        db.add(s)
        db.commit()
        return str(s.id)


def _kids(client, h) -> list[dict]:
    return client.get("/api/v1/children", headers=h).json()


def test_use_mode_is_saved(client):
    h = _account()
    assert client.get("/api/v1/auth/me", headers=h).json()["use_mode"] is None
    assert client.put("/api/v1/me/use-mode", json={"use_mode": "both"}, headers=h).status_code == 204
    assert client.get("/api/v1/auth/me", headers=h).json()["use_mode"] == "both"
    assert client.put("/api/v1/me/use-mode", json={"use_mode": "x"}, headers=h).status_code == 422


def test_guardian_adds_child_with_number(client):
    h = _account()
    res = client.post("/api/v1/children", json={"nickname": "민지"}, headers=h)
    assert res.status_code == 201
    kid = res.json()
    assert kid["relation"] == "guardian" and kid["nickname"] == "민지"
    assert kid["number"] and len(kid["number"]) == 8 and kid["guardian_status"] is None and kid["icon"]


def test_teacher_must_confirm_school_checks(client):
    """원칙 1: 선생님은 학교 선정 · 서명 동의서를 확인하면 바로 쓴다. 하나라도 아니면 못 만든다"""
    h = _account()
    res = client.post("/api/v1/children", json={"as_relation": "teacher", "nickname": "3번", "school_selected": True}, headers=h)
    assert res.status_code == 422 and res.json()["error"]["code"] == "SCHOOL_CHECK_REQUIRED"
    res = client.post("/api/v1/children", json={"as_relation": "teacher", "nickname": "3번", **CHECKS}, headers=h)
    assert res.status_code == 201
    kid = res.json()
    assert kid["relation"] == "teacher" and kid["number"] is None and kid["guardian_status"] == "none"
    with SessionLocal() as db:
        c = db.scalars(select(GuardianConsent).where(GuardianConsent.child_profile_id == uuid.UUID(kid["id"]))).one()
        assert (c.method, c.school_selected) == ("school_written", True)


def test_teacher_first_then_guardian_link(client, png_bytes):
    """선생님이 먼저 (설계 3-1): 바로 만들고, 보호자는 시간 날 때 링크로 → 학교 기록 전부 보임 (원칙 2)"""
    teacher = _account()
    kid = client.post("/api/v1/children", json={"as_relation": "teacher", "nickname": "민지", **CHECKS}, headers=teacher).json()
    story = _story(_upload(client, png_bytes, teacher, kid["id"]))
    link = client.post(f"/api/v1/children/{kid['id']}/guardian-link", headers=teacher)
    assert link.status_code == 201 and len(link.json()["code"]) == 10
    assert _kids(client, teacher)[0]["guardian_status"] == "invited"

    guardian = _account()
    code = link.json()["code"]
    info = client.get(f"/api/v1/invitations/{code}", headers=guardian).json()
    assert info == {"relation": "guardian", "child_nickname": "민지", "child_icon": kid["icon"]}
    res = client.post(f"/api/v1/invitations/{code}/accept", headers=guardian)
    assert res.status_code == 200 and res.json()["relation"] == "guardian" and res.json()["number"]
    assert [s["id"] for s in client.get(f"/api/v1/children/{kid['id']}/stories", headers=guardian).json()] == [story]
    assert _kids(client, teacher)[0]["guardian_status"] == "linked"
    # 보호자가 붙으면 아이 이름 · 표시는 보호자가 정한다
    assert client.patch(f"/api/v1/children/{kid['id']}", json={"nickname": "바꿈"}, headers=teacher).status_code == 404
    assert client.patch(f"/api/v1/children/{kid['id']}", json={"nickname": "민지야"}, headers=guardian).status_code == 200


def test_new_guardian_link_cancels_the_old_one(client):
    teacher = _account()
    kid = client.post("/api/v1/children", json={"as_relation": "teacher", **CHECKS}, headers=teacher).json()
    old = client.post(f"/api/v1/children/{kid['id']}/guardian-link", headers=teacher).json()["code"]
    new = client.post(f"/api/v1/children/{kid['id']}/guardian-link", headers=teacher).json()["code"]
    g = _account()
    assert client.post(f"/api/v1/invitations/{old}/accept", headers=g).status_code == 404
    assert client.post(f"/api/v1/invitations/{new}/accept", headers=g).status_code == 200
    # 보호자는 링크를 만들 수 없다 (선생님만)
    assert client.post(f"/api/v1/children/{kid['id']}/guardian-link", headers=g).status_code == 404


def test_merge_when_guardian_already_has_the_child(client, png_bytes):
    """원칙 4: 집에서 쓰던 아이가 있는데 선생님이 또 만들었으면, 보호자가 링크를 받을 때 합친다"""
    guardian = _account()
    home_kid = client.post("/api/v1/children", json={"nickname": "민지"}, headers=guardian).json()
    home_story = _story(_upload(client, png_bytes, guardian, home_kid["id"]))
    teacher = _account()
    school_kid = client.post("/api/v1/children", json={"as_relation": "teacher", "nickname": "3번", **CHECKS}, headers=teacher).json()
    school_story = _story(_upload(client, png_bytes, teacher, school_kid["id"]))
    code = client.post(f"/api/v1/children/{school_kid['id']}/guardian-link", headers=teacher).json()["code"]

    res = client.post(f"/api/v1/invitations/{code}/accept", json={"merge_into": home_kid["id"]}, headers=guardian)
    assert res.status_code == 200 and res.json()["id"] == home_kid["id"]
    assert [k["id"] for k in _kids(client, guardian)] == [home_kid["id"]]                 # 아이 하나
    ids = {s["id"] for s in client.get(f"/api/v1/children/{home_kid['id']}/stories", headers=guardian).json()}
    assert ids == {home_story, school_story}                                                 # 한 책장
    t = _kids(client, teacher)
    assert [k["id"] for k in t] == [home_kid["id"]] and t[0]["relation"] == "teacher"       # 선생님도 옮겨짐
    seen = [s["id"] for s in client.get(f"/api/v1/children/{home_kid['id']}/stories", headers=teacher).json()]
    assert seen == [school_story]                                                            # 원칙 3: 집 것은 안 보임
    with SessionLocal() as db:
        assert db.get(ChildProfile, uuid.UUID(school_kid["id"])) is None


def test_merge_needs_to_be_my_child(client):
    guardian = _account()
    teacher = _account()
    school_kid = client.post("/api/v1/children", json={"as_relation": "teacher", **CHECKS}, headers=teacher).json()
    code = client.post(f"/api/v1/children/{school_kid['id']}/guardian-link", headers=teacher).json()["code"]
    stranger_kid = client.post("/api/v1/children", json={}, headers=_account()).json()
    res = client.post(f"/api/v1/invitations/{code}/accept", json={"merge_into": stranger_kid["id"]}, headers=guardian)
    assert res.status_code == 404


def test_guardian_first_teacher_attaches_by_number(client, png_bytes):
    """보호자가 먼저 (설계 3-2): 번호로 선생님이 붙는다, 승인 없음. 선생님은 학교 기록만 (원칙 3), 보호자는 다 (원칙 2)"""
    guardian = _account()
    kid = client.post("/api/v1/children", json={"nickname": "민지"}, headers=guardian).json()
    home_story = _story(_upload(client, png_bytes, guardian, kid["id"]))
    teacher = _account()
    pretty = f"#{kid['number'][:4]}-{kid['number'][4:]}".lower()                             # 화면 모양 · 소문자로 넣어도
    assert client.post("/api/v1/children/attach", json={"number": pretty}, headers=teacher).status_code == 422
    assert client.post("/api/v1/children/attach", json={"number": "ZZZZZZZZ", **CHECKS}, headers=teacher).status_code == 404
    res = client.post("/api/v1/children/attach", json={"number": pretty, **CHECKS}, headers=teacher)
    assert res.status_code == 200 and res.json()["relation"] == "teacher" and res.json()["number"] is None
    assert res.json()["guardian_status"] == "linked"
    assert client.post("/api/v1/children/attach", json={"number": pretty, **CHECKS}, headers=teacher).status_code == 409
    school_story = _story(_upload(client, png_bytes, teacher, kid["id"]))
    assert [s["id"] for s in client.get(f"/api/v1/children/{kid['id']}/stories", headers=teacher).json()] == [school_story]
    g = {s["id"] for s in client.get(f"/api/v1/children/{kid['id']}/stories", headers=guardian).json()}
    assert g == {home_story, school_story}
    mine = _kids(client, guardian)[0]
    assert (mine["school_stories"], mine["home_stories"]) == (1, 1)


def test_renewed_number_replaces_the_old(client):
    guardian = _account()
    kid = client.post("/api/v1/children", json={}, headers=guardian).json()
    res = client.post(f"/api/v1/children/{kid['id']}/number", headers=guardian)
    assert res.status_code == 200 and res.json()["number"] != kid["number"]
    teacher = _account()
    assert client.post("/api/v1/children/attach", json={"number": kid["number"], **CHECKS}, headers=teacher).status_code == 404
    assert client.post(f"/api/v1/children/{kid['id']}/number", headers=teacher).status_code == 404


def test_story_carries_school_or_home(client, png_bytes):
    teacher = _account()
    kid = client.post("/api/v1/children", json={"as_relation": "teacher", **CHECKS}, headers=teacher).json()
    story = _story(_upload(client, png_bytes, teacher, kid["id"]))
    assert client.get(f"/api/v1/stories/{story}", headers=teacher).json()["context"] == "school"
