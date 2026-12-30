"""Unit tests for privacy-first webcam status and single-frame capture endpoints."""

from __future__ import annotations

import sys
import types

import numpy as np
from fastapi.testclient import TestClient

import api.app as api_app


def test_webcam_status_and_capture_fail_closed_by_default(monkeypatch):
    monkeypatch.setattr(api_app.gateway, "config", {"security": {"allow_webcam": False}}, raising=False)
    client = TestClient(api_app.app)

    st = client.get("/api/v1/webcam/status")
    assert st.status_code == 200
    assert st.json()["allowed"] is False
    assert st.json()["enabled"] is False

    denied = client.post("/api/v1/webcam/capture", json={})
    assert denied.status_code == 403


def test_webcam_capture_encodes_png_and_releases_camera(monkeypatch):
    released = {"done": False}

    class FakeCap:
        def __init__(self, _idx):
            pass

        def isOpened(self):
            return True

        def read(self):
            return True, np.zeros((4, 6, 3), dtype=np.uint8)

        def release(self):
            released["done"] = True

    class FakeBuf:
        def tobytes(self):
            return b"\x89PNG\r\n\x1a\nFAKE"

    fake_cv2 = types.SimpleNamespace(
        VideoCapture=FakeCap,
        imencode=lambda _ext, _frame: (True, FakeBuf()),
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    monkeypatch.setattr(api_app.gateway, "config", {"security": {"allow_webcam": False}}, raising=False)

    client = TestClient(api_app.app)
    resp = client.post("/api/v1/webcam/capture", json={"consent": True})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["mime_type"] == "image/png"
    assert body["width"] == 6
    assert body["height"] == 4
    assert body["image_base64"]
    assert released["done"] is True
