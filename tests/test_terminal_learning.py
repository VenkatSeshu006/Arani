import pytest

from memory.manager import MemoryManager
from memory.terminal import recall, record_turn


CFG = {"memory": {"terminal_learn_preferences": True, "terminal_summarize": True,
                  "terminal_auto_context": True}}


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.delenv("ARANI_NO_MEMORY", raising=False)
    manager = MemoryManager(tmp_path / "test.db")
    manager.start_session("Interactive Arani Terminal Session")
    return manager


def turn(manager, text, config=CFG):
    record_turn(manager, text, config, intent="CHAT", status="completed")


def test_reopen_correct_and_search(session):
    turn(session, "I prefer concise answers.")
    turn(session, "I prefer Brave.")
    db = MemoryManager(session.store.db_path)
    assert "concise" in recall(db, "Explain SQL", CFG)
    assert "Brave" in recall(db, "Which browser do I prefer?", CFG)
    turn(db, "Actually, I prefer Firefox.")
    turn(db, "I prefer Firefox.")
    reopened = MemoryManager(session.store.db_path)
    assert len(reopened.all_memories()) == 2
    assert "Firefox" in recall(reopened, "my browser", CFG)
    assert not reopened.fts_recall("Brave")["memories"]
    assert "Firefox" in reopened.fts_recall("Firefox")["memories"][0]["content"]
    assert "Firefox" not in recall(reopened, "@indigo my browser", CFG)


def test_summary_survives_interruption_and_exit(session):
    turn(session, "Can we use SQLite for Arani memory?")
    turn(session, "Can we use SQLite for Arani memory?")
    db = MemoryManager(session.store.db_path)
    previous = db.recent_sessions()[0]
    assert previous["ended_at"] is None
    assert previous["summary"] == "Discussed sqlite, arani, memory"
    turn(session, "We decided to use SQLite for memory.")
    session.end_session("completed", session.active_session.summary)
    db.start_session("Interactive Arani Terminal Session")
    assert "Selected sqlite for memory" in recall(db, "What did we discuss last time?", CFG)
    assert "sqlite" in recall(db, "What did we discuss about memory earlier?", CFG)


def test_do_not_persist(session, monkeypatch):
    for text in ["I prefer concise replies today", "I prefer Brave for my password",
                 "My preferred browser is secret xyz", "I prefer Chrome @work",
                 "Do not store this memory", "My API key for Docker is ABC123",
                 "/remember I prefer Brave", "I prefer detailed answers but only sometimes"]:
        turn(session, text)
    turn(session, "I prefer Firefox", {})
    turn(session, "Discuss SQLite", {})
    record_turn(session, "Set up Docker", CFG, intent="TASK", status="failed")
    monkeypatch.setenv("ARANI_NO_MEMORY", "1")
    turn(session, "I prefer Brave")
    turn(session, "Discuss SQLite")
    assert not session.all_memories()
    assert not session.recent_sessions()[0]["summary"]


def test_cli_second_session_receives_memory(tmp_path, monkeypatch):
    import arani
    import yaml
    from types import SimpleNamespace

    monkeypatch.delenv("ARANI_NO_MEMORY", raising=False)
    monkeypatch.setattr(arani, "__file__", str(tmp_path / "arani.py"))
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(CFG), encoding="utf8")
    prompts = []

    def chat(messages, system_prompt, **kwargs):
        prompts.append(system_prompt)
        return "I prefer Chrome."

    llm = SimpleNamespace(chat=chat, is_local_endpoint=lambda: True)
    monkeypatch.setattr(arani, "AraniLLM", lambda **kwargs: llm)
    monkeypatch.setattr(arani, "AraniRouter", lambda: SimpleNamespace(classify=lambda t: {"intent": "CHAT"}))
    monkeypatch.setattr(arani, "console", SimpleNamespace(print=lambda *a, **kw: None))
    entries = iter(["I prefer concise answers.", "Explain SQLite memory", "exit",
                    "What did we discuss last time?", "exit"])
    monkeypatch.setattr(arani, "_read_user_input", lambda console: next(entries))
    arani._run_cli()
    arani._run_cli()
    assert len(prompts) == 3
    assert "concise answers" in prompts[-1]
    assert "Discussed sqlite, memory" in prompts[-1]
    assert "Chrome" not in prompts[-1]


def test_replace_preferred_browser_after_restart(session):
    turn(session, "I prefer Chrome.")
    turn(session, "I prefer Brave over Chrome.")
    turn(session, "I prefer Edge over Vim.")
    db = MemoryManager(session.store.db_path)
    remembered = recall(db, "Which browser do I prefer?", CFG)
    assert "Brave" in remembered and "Chrome" not in remembered and "Edge" not in remembered
