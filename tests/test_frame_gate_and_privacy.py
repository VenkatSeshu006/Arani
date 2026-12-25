import io

from PIL import Image, ImageDraw

from tools.frame_gate import ChangeGate, FrameItem, FrameRing
from tools.privacy_guard import FrameGuard


def _jpeg_bytes(color=(0, 0, 0), rect=None, size=(100, 100)) -> bytes:
    img = Image.new("RGB", size, color)
    if rect is not None:
        ImageDraw.Draw(img).rectangle(rect, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_change_gate_and_ring():
    gate = ChangeGate(threshold=1.5, heartbeat_s=2.0)
    img1 = Image.new("RGB", (100, 100), (0, 0, 0))
    keep, changed, _ = gate.check(img1, 0.0)
    assert keep is True and changed is True

    keep2, changed2, _ = gate.check(img1, 0.5)
    assert keep2 is False and changed2 is False

    keep3, changed3, _ = gate.check(img1, 2.5)
    assert keep3 is True and changed3 is False

    ring = FrameRing(size=2)
    ring.push(FrameItem("a", t=1.0, changed=True))
    ring.push(FrameItem("b", t=2.0, changed=False))
    ring.push(FrameItem("c", t=3.0, changed=True))
    assert ring.changes == 2
    assert ring.newest().data == "c"
    assert len(ring.latest(5)) == 2


def test_frame_guard_blocks_outside_pixels_and_unknown_size():
    guard = FrameGuard(rects=[[10, 10, 40, 40]], size=(100, 100))
    clean = _jpeg_bytes(rect=(15, 15, 35, 35))
    assert guard(clean, now=1.0) is True

    # Unknown frame size is held and eventually trips the guard
    other = _jpeg_bytes(size=(80, 80))
    assert guard(other, now=2.0) is False
    assert guard(other, now=5.0) is False
    assert guard.tripped is not None

    # Leak outside target rect trips immediately
    guard2 = FrameGuard(rects=[[10, 10, 20, 20]], size=(100, 100))
    leaked = _jpeg_bytes(rect=(60, 60, 95, 95))
    assert guard2(leaked, now=1.0) is False
    assert guard2.blocked == 1
