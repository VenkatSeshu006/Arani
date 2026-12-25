import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from core.kanban import KanbanBoard
from integrations.phone_client import initialize, queue, sync
from integrations.phone_sync import create_bridge


def test_phone_offline_retry_and_board_refresh(tmp_path):
    board = KanbanBoard(tmp_path / "board.db")
    board.create_card("Existing", description="Never transmitted")
    token = "a" * 40
    client = TestClient(create_bridge(board, token), base_url="https://testserver",
                        headers={"Authorization": "Bearer " + token})
    db = sqlite3.connect(tmp_path / "phone.db")
    initialize(db)
    queue(db, "Bring documents")
    db.close()
    db = sqlite3.connect(tmp_path / "phone.db")

    def post(batch):
        response = client.post("/sync", json=batch)
        assert response.status_code == 200
        assert "Never transmitted" not in response.text
        return response.json()

    def lost(batch):
        post(batch)
        raise TimeoutError

    with pytest.raises(TimeoutError):
        sync(db, lost)
    first = sync(db, post)
    assert len(first["cards"]) == len(board.list_cards()) == 2
    assert not db.execute("SELECT * FROM outbox").fetchall()
    key = next(c["id"] for c in first["cards"] if c["title"] == "Bring documents")
    board.move_card(key, "done")
    latest = sync(db, post)
    assert next(c["status"] for c in latest["cards"] if c["id"] == key) == "done"
    with pytest.raises(ValueError, match="Stale"):
        sync(db, lambda batch: latest)
    db.close()


def test_phone_rejects_untrusted_batches_and_expired_session(tmp_path, monkeypatch):
    board = KanbanBoard(tmp_path / "board.db")
    token = "b" * 40
    app = create_bridge(board, token)
    client = TestClient(app, base_url="https://testserver")
    task = {"id": str(uuid.uuid4()), "title": "Review notes"}
    body = {"tasks": [task]}
    assert client.post("/sync", json=body).status_code == 403
    client.headers["Authorization"] = "Bearer " + token
    assert client.post("http://testserver/sync", json=body).status_code == 403
    assert client.post("/sync", content=b"x"*65537).status_code == 413
    assert client.post("/sync", json={"tasks": [dict(task, action="execute")]}).status_code == 422
    assert client.post("/sync", json={"tasks": [task, dict(task, title="Changed")]}).status_code == 409
    assert not board.list_cards()
    with monkeypatch.context() as m:
        from types import SimpleNamespace
        m.setattr("integrations.phone_sync.time", SimpleNamespace(monotonic=lambda: float("inf")))
        assert client.post("/sync", json=body).status_code == 403
