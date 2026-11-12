"""옆모습 형태 머리 꼭대기 (11/12): 꼬리가 머리보다 높은 물고기 — 별을 그림 맨 윗선(꼬리 끝)이 아니라 머리 위에 건다"""
import io

from PIL import Image, ImageDraw

from app.services.jobs import still_head


def _fish() -> bytes:
    im = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((90, 80, 280, 180), fill=(120, 200, 60, 255))           # 몸 (머리는 오른쪽)
    d.polygon([(100, 120), (20, 10), (60, 130)], fill=(120, 200, 60, 255))   # 위로 솟은 꼬리
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_fish_head_top_is_above_head_not_tail():
    joints = [{"name": "head", "x": 250, "y": 130}, {"name": "b1", "x": 180, "y": 130}, {"name": "tail", "x": 30, "y": 20}]
    body = still_head(_fish(), joints, (0, 0, 300, 200))
    assert body is not None
    hx, hy = body["head"]
    assert abs(hx - 250 / 300) < 0.01
    # 머리 쪽 몸 윗선(약 y 85) — 꼬리 끝(y 10)이 아니다
    assert 0.35 < hy < 0.5
    assert body["mouth"][0] > 0.9          # 입은 머리 쪽 끝


def test_no_head_joint_is_none():
    assert still_head(_fish(), [{"name": "hip", "x": 1, "y": 1}], (0, 0, 300, 200)) is None
