"""계정 탈퇴 — 그 계정의 것을 남김없이 지운다 (2026-11-03, 사용자 「계정 탈퇴 기능도 로그아웃 밑에」).

pt_docs 02 6장 · 09 5장 「계정을 지우면 아무것도 남지 않는다」. DB 는 모든 연결에 ON DELETE CASCADE 가
걸려 있지만, 파일(Blob) · ElevenLabs 목소리 · AI 세션은 DB 밖이라 여기서 먼저 지운다.
SQLite(테스트)는 외래 키 CASCADE 가 꺼져 있을 수 있어 표도 아래에서부터 직접 지운다.
"""

import logging

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import AuthToken, ChildMember, ChildProfile, SocialAccount, User
from app.models.character import Character, JointCorrection
from app.models.guardian_voice import GuardianVoice
from app.models.job import Job
from app.models.story import Story, StoryActivity
from app.services.ai_client import get_ai_client
from app.services.jobs import sprite_meta_path, sprite_path_for
from app.services.storage import get_storage

log = logging.getLogger(__name__)


def _clip_files(path: str | None) -> list[str]:
    """동작 영상과 옆에 둔 투명 프레임 묶음 · 그 정보"""
    if not path:
        return []
    return [path, sprite_path_for(path), sprite_meta_path(path)] if path.endswith(".mp4") else [path]


def story_files(s: Story) -> list[str]:
    """이야기 하나의 파일 (음성 · 영상 · 정지 그림, 쪽마다 포함)"""
    files = [s.audio_blob_path, s.still_blob_path] + _clip_files(s.animation_blob_path)
    for page in (s.book or {}).get("pages", []):
        files += [page.get("audio_blob_path"), page.get("still_blob_path")]
        files += _clip_files(page.get("animation_blob_path"))
    return [p for p in files if p]


def delete_story(db: Session, story: Story) -> None:
    """이야기 하나를 지운다 (파일 · 활동 기록 · 작업까지). 그림(캐릭터)은 남긴다. 커밋까지 한다 (2026-11-17,
    책장이 서버 목록이 되면서 — 전에는 책장에서 지워도 그 기기 목록에서만 사라졌다).
    다른 이야기와 함께 쓰는 카드 이야기 음성(card_audio/)은 지우지 않는다"""
    storage = get_storage()
    for path in story_files(story):
        if path.startswith("card_audio/"):
            continue
        try:
            storage.delete(path)
        except Exception:  # noqa: BLE001
            log.exception("이야기 지우기: 파일 %s 를 지우지 못했습니다", path)
    db.execute(delete(StoryActivity).where(StoryActivity.story_id == story.id))
    db.execute(delete(Job).where(Job.story_id == story.id))
    db.execute(delete(Story).where(Story.id == story.id))
    db.commit()


def _kept_for_child(db: Session, user: User, c: Character) -> bool:
    """탈퇴해도 남길 그림: 다른 어른(보호자)이 아직 연결된 아이의 그림 (3단계, 2026-11-17).
    교사가 학교에서 올린 그림은 아이의 것이라, 교사 탈퇴로 지우면 보호자 책장에서 사라진다"""
    if c.child_profile_id is None:
        return False
    return db.scalars(select(ChildMember.id).where(
        ChildMember.child_profile_id == c.child_profile_id, ChildMember.user_id != user.id,
        ChildMember.relation == "guardian", ChildMember.status == "active")).first() is not None


def _owned_characters(db: Session, user: User) -> list[Character]:
    """탈퇴로 지울 그림 (이 계정이 올렸고, 남길 아이 그림이 아닌 것)"""
    return [c for c in db.scalars(select(Character).where(Character.user_id == user.id)) if not _kept_for_child(db, user, c)]


def account_files(db: Session, user: User) -> list[str]:
    """이 계정이 가진 파일 경로 전부 (그림 · 잘라 낸 그림 · 미리보기 · 동작 · 이야기 음성 · 영상 · 정지 그림).
    여러 이야기가 함께 쓰는 카드 이야기 음성(card_audio/)은 빼 둔다 — 지우면 다른 계정 이야기 음성까지 사라졌다"""
    files: list[str] = []
    characters = _owned_characters(db, user)
    for c in characters:
        files += [c.upload_blob_path, c.mask_blob_path, c.cutout_blob_path]
        files += _clip_files(c.preview_blob_path)
        for path in (c.motion_clips or {}).values():
            files += _clip_files(path)
        for s in db.scalars(select(Story).where(Story.character_id == c.id)):
            files += story_files(s)
    return list(dict.fromkeys(p for p in files if p and not p.startswith("card_audio/")))


def delete_account(db: Session, user: User) -> None:
    """계정과 그 아래 전부를 지운다. 바깥(파일 · 목소리 · AI 세션)은 실패해도 계속 지우고 로그로 남긴다. 커밋까지 한다."""
    from app.api.v1.voice import _forget   # 보호자 목소리 지우기와 같은 길 (그 목소리로 만든 음성까지)

    # 보호자 · 아이 목소리 모두 (2026-11-09 아이 목소리)
    for voice in db.scalars(select(GuardianVoice).where(GuardianVoice.user_id == user.id)):
        if voice.elevenlabs_voice_id:
            _forget(db, voice.elevenlabs_voice_id)

    storage = get_storage()
    for path in account_files(db, user):
        try:
            storage.delete(path)
        except Exception:  # noqa: BLE001
            log.exception("탈퇴: 파일 %s 를 지우지 못했습니다", path)

    # 남길 아이 그림은 올린 사람 칸만 비운다 (계정 표가 지워지면 CASCADE 로 그림까지 지워지므로) — 이제 그 아이의 어른만 본다
    for c in db.scalars(select(Character).where(Character.user_id == user.id)):
        if _kept_for_child(db, user, c):
            c.user_id = None
    db.flush()
    characters = _owned_characters(db, user)
    for c in characters:
        if c.ai_request_id:
            try:
                get_ai_client().delete_session(c.ai_request_id)
            except Exception:  # noqa: BLE001
                log.exception("탈퇴: AI 세션 %s 를 지우지 못했습니다", c.ai_request_id)

    ids = [c.id for c in characters]
    story_ids = list(db.scalars(select(Story.id).where(Story.character_id.in_(ids)))) if ids else []
    if story_ids:
        db.execute(delete(StoryActivity).where(StoryActivity.story_id.in_(story_ids)))
        db.execute(delete(Job).where(Job.story_id.in_(story_ids)))
        db.execute(delete(Story).where(Story.id.in_(story_ids)))
    if ids:
        db.execute(delete(Job).where(Job.character_id.in_(ids)))
        db.execute(delete(JointCorrection).where(JointCorrection.character_id.in_(ids)))
        db.execute(delete(Character).where(Character.id.in_(ids)))
    # 아이 프로필 연결 (보호자 · 교사 계정 1단계, 2026-11-17): 이 계정의 연결을 지우고, 남은 어른이 없는 아이는
    # 아이째 지운다. 1단계에서는 아이마다 보호자가 이 계정 하나라 아이도 함께 지워진다.
    # 교사 연결이 생기면(다음 단계) 교사가 학교에서 올린 그림은 아이의 것이라 교사 탈퇴로 지우면 안 된다 — 그때 여기를 고친다
    child_ids = list(db.scalars(select(ChildMember.child_profile_id).where(ChildMember.user_id == user.id)))
    db.execute(delete(ChildMember).where(ChildMember.user_id == user.id))
    for cid in child_ids:
        if db.scalars(select(ChildMember.id).where(ChildMember.child_profile_id == cid)).first() is None:
            db.execute(delete(ChildProfile).where(ChildProfile.id == cid))
    db.execute(delete(GuardianVoice).where(GuardianVoice.user_id == user.id))
    db.execute(delete(AuthToken).where(AuthToken.user_id == user.id))
    db.execute(delete(SocialAccount).where(SocialAccount.user_id == user.id))
    db.execute(delete(User).where(User.id == user.id))
    db.commit()
    log.info("탈퇴: 계정 %s 와 캐릭터 %d · 이야기 %d 를 지웠습니다", user.id, len(ids), len(story_ids))
