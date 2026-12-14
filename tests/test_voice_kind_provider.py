"""보호자 · 아이 녹음 목소리 업체를 따로 (2026-11-10): 보호자 ElevenLabs, 아이 qwen."""

from app.core.config import get_settings
from app.services import tts


def _set(monkeypatch, guardian: str, child: str) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "guardian_voice_provider", guardian)
    monkeypatch.setattr(s, "child_voice_provider", child)


def test_child_follows_guardian_when_empty(monkeypatch):
    _set(monkeypatch, "qwen", "")
    assert tts.voice_provider("guardian") == "qwen"
    assert tts.voice_provider("child") == "qwen"


def test_split_guardian_elevenlabs_child_qwen(monkeypatch):
    _set(monkeypatch, "elevenlabs", "qwen")
    assert tts.voice_provider("guardian") == "elevenlabs"
    assert tts.voice_provider("child") == "qwen"


def test_child_add_voice_goes_to_qwen(monkeypatch):
    _set(monkeypatch, "elevenlabs", "qwen")
    called = {}
    monkeypatch.setattr(tts, "_qwen_add_voice", lambda *a, **k: called.setdefault("qwen", "qv_test"))
    assert tts.add_voice("child-x", b"RIFF", "v.wav", "audio/wav", kind="child") == "qv_test"


def test_engine_only_when_own_server_runs_gpt_sovits(monkeypatch):
    """동의 화면의 「어떤 기술로 만드나」 (2026-12-14): 자체 서버로 가는 목소리이고 그 서버가 GPT-SoVITS 일 때만."""
    _set(monkeypatch, "elevenlabs", "qwen")
    s = get_settings()
    monkeypatch.setattr(s, "qwen_tts_engine", "")
    assert tts.voice_engine("child") == ""
    monkeypatch.setattr(s, "qwen_tts_engine", "GPT-SoVITS")
    assert tts.voice_engine("child") == "gpt-sovits"
    assert tts.voice_engine("guardian") == ""   # 보호자는 ElevenLabs 로 간다
