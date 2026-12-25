from pathlib import Path

from api.app import app
from memory.second_brain import create_brain, index_second_brain, search_second_brain


def test_second_brain_incremental_index_and_search(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    root = home / "Vault"
    create_brain(
        {
            "root": str(root),
            "raw": str(root / "_raw"),
            "context": str(root / "_context"),
            "research": str(root / "_research"),
        },
        home=home,
    )
    (root / "_context" / "architecture.md").write_text(
        "# Architecture\n\nArani uses Foundry Local for private inference.",
        encoding="utf-8",
    )
    (root / "_raw" / "meeting.txt").write_text(
        "Raw transcript mentioning quarterly launch timeline.",
        encoding="utf-8",
    )

    db = tmp_path / "vault.db"
    first = index_second_brain({"root": str(root)}, home=home, db_path=db)
    assert first["ok"] is True
    assert first["indexed"] >= 2

    # Second run skips unchanged files
    second = index_second_brain({"root": str(root)}, home=home, db_path=db)
    assert second["indexed"] == 0
    assert second["skipped"] == first["indexed"]

    # Search returns exact file citations and marks _raw as readonly
    hits_ctx = search_second_brain("Foundry", db_path=db)
    assert hits_ctx and hits_ctx[0]["section"] == "context" and hits_ctx[0]["readonly"] is False

    hits_raw = search_second_brain("quarterly", db_path=db)
    assert hits_raw and hits_raw[0]["section"] == "raw" and hits_raw[0]["readonly"] is True

    # Removing a file cleans stale index entries
    (root / "_raw" / "meeting.txt").unlink()
    third = index_second_brain({"root": str(root)}, home=home, db_path=db)
    assert third["removed"] == 1
    assert search_second_brain("quarterly", db_path=db) == []


def test_second_brain_api_routes_registered():
    paths = {r.path for r in app.routes}
    assert "/api/v1/second-brain/status" in paths
    assert "/api/v1/second-brain/sync" in paths
    assert "/api/v1/second-brain/search" in paths
