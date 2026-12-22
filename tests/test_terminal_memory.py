from memory.manager import MemoryManager
from memory.terminal import recall

CFG = {"memory": {"terminal_auto_context": True}}


def test_reopened_terminal(tmp_path, monkeypatch):
    from arani import _handle_slash_command
    from core.model_router import ModelRouter

    monkeypatch.delenv("ARANI_NO_MEMORY", raising=False)
    for command in ["/remember I prefer terminal shortcuts", "/remember @alpha shortcuts use F8",
                    "/remember @beta shortcuts use F7", "/recap Agreed to ship Indigo in April"]:
        assert _handle_slash_command(command, ModelRouter(CFG), [], None, tmp_path)
    db = MemoryManager(tmp_path / "memory" / "arani_memory.db")
    assert "terminal shortcuts" in recall(db, "Which shortcuts do I prefer?", CFG)
    assert "F8" not in recall(db, "shortcuts", CFG)
    answer = recall(db, "Which shortcuts @alpha", CFG)
    assert "F8" in answer and "F7" not in answer and "terminal" not in answer
    assert "April" in recall(db, "What did we discuss about Indigo yesterday?", CFG)
    assert not recall(db, "unrelated balloon", CFG)
    assert not recall(db, "shortcuts", {"memory": {"terminal_auto_context": False}})
    monkeypatch.setenv("ARANI_NO_MEMORY", "1")
    assert not recall(db, "shortcuts", CFG, manual=True)


def test_budget_and_cache(tmp_path, monkeypatch):
    monkeypatch.delenv("ARANI_NO_MEMORY", raising=False)
    db = MemoryManager(tmp_path / "notes.db")
    mid = db.remember("Indigo release Friday")
    db.remember("Indigo release Friday", category="personal")
    assert recall(db, "Indigo", CFG).count("Friday") == 1
    assert not recall(db, "Indigo", {"memory": {"context_budget_tokens": 3}}, manual=True)
    db.store.update_memory_embedding(mid, [1, 0], "old")
    db.update_memory(mid, {"content": "Indigo release Monday"})
    assert not db.store.get_memory(mid)["embedding_json"]
    assert "Monday" in recall(MemoryManager(tmp_path / "notes.db"), "Indigo", CFG)
