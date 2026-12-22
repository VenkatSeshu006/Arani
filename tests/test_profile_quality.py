from memory.arani_profile import AraniProfileStore
from memory.manager import MemoryManager
from memory.terminal import record_turn, recall


CONFIG = {"memory": {"terminal_auto_context": True, "terminal_learn_preferences": True,
                     "terminal_summarize": True}}


def test_curation_survives_compaction_and_consolidation(tmp_path, monkeypatch):
    monkeypatch.delenv("ARANI_NO_MEMORY", raising=False)
    manager = MemoryManager(tmp_path / "test.db")
    profile = AraniProfileStore(tmp_path)
    initial = profile.read_all()["memory"]
    manager.start_session("Interactive Arani Terminal Session")
    manager.flush_compacted_messages([
        {"role": "user", "content": "Open a browser and play a song"},
        {"role": "assistant", "content": "My name is Incorrect."},
        {"role": "user", "content": "Tool `read` (success) I prefer Firefox."},
    ])
    for text in ["Hello", "How do I set up SQLite?", "I prefer Brave today",
                 "I prefer Chrome @project", "My name is private", "My name is not for storage",
                 "Call me tomorrow", "My company is a secret", "My password is abcde"]:
        record_turn(manager, text, CONFIG, intent="CHAT", status="completed")
    for text in ["I just finished generating a long report about project quality.",
                 "The browser opened successfully and showed the current news.",
                 "Can you check the release report for me again tomorrow?"]:
        manager.remember(text, category="fact", importance=5)
    manager.consolidate_dreams(min_score=0)
    assert profile.read_all()["memory"] == initial


def test_corrected_profile_fields_and_scoping(tmp_path, monkeypatch):
    monkeypatch.delenv("ARANI_NO_MEMORY", raising=False)
    manager = MemoryManager(tmp_path / "test.db")
    profile = AraniProfileStore(tmp_path)
    profile.write("memory", "# Profile\n\n## Manual\n- Preserve this note.\n")
    for text in ["My name is Mira.", "I prefer Brave.", "I live in Pune.",
                 "Actually, I prefer Firefox.", "I live in Delhi.", "I live in Delhi."]:
        record_turn(manager, text, CONFIG, intent="CHAT", status="completed")
    manager.consolidate_dreams(min_score=0)
    saved = profile.read_all()["memory"]
    assert saved.count("Delhi") == 1 and "Pune" not in saved
    assert "Brave" not in saved and saved.count("Firefox") == 1
    assert "Preserve this note" in saved and "Mira" in saved
    reopened = MemoryManager(tmp_path / "test.db")
    assert "Mira" in recall(reopened, "What is my name?", CONFIG)
    assert "Delhi" in recall(reopened, "Where do I live?", CONFIG)
    assert "Mira" in recall(reopened, "Who am I?", CONFIG)
    assert "Mira" not in recall(reopened, "@work my name", CONFIG)
    assert "Firefox" in recall(reopened, "my browser", CONFIG)
