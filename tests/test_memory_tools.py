from memory.manager import MemoryManager
from tools.memory_tools import MemoryTools


def test_memory_tools_remember_recall_list_delete(tmp_path):
    manager = MemoryManager(tmp_path / "arani-memory-tools.db")
    tools = MemoryTools(manager_factory=lambda: manager)

    saved = tools.manage_memory(
        operation="remember",
        content="Arani should keep responses concise.",
        category="preference",
        project="Arani",
        tags=["style"],
    )
    assert saved["saved"] is True

    recalled = tools.manage_memory(
        operation="recall",
        query="responses concise",
        project="Arani",
    )
    assert len(recalled) == 1
    assert recalled[0]["memory_id"] == saved["memory_id"]

    listed = tools.manage_memory(operation="list", limit=100)
    assert len(listed) == 1
    assert listed[0]["content"] == "Arani should keep responses concise."

    deleted = tools.manage_memory(
        operation="delete", memory_id=saved["memory_id"]
    )
    assert deleted == {"deleted": True, "memory_id": saved["memory_id"]}
    assert tools.manage_memory(operation="list") == []


def test_memory_tools_validate_inputs_and_cap_list_size(tmp_path):
    manager = MemoryManager(tmp_path / "arani-memory-validation.db")
    tools = MemoryTools(manager_factory=lambda: manager)

    try:
        tools.manage_memory(operation="remember", content="   ")
    except ValueError as exc:
        assert "content is required" in str(exc)
    else:
        raise AssertionError("empty memory content should be rejected")

    try:
        tools.manage_memory(operation="list", limit=True)
    except TypeError as exc:
        assert "integer" in str(exc)
    else:
        raise AssertionError("bool must not be treated as an integer limit")

    assert MemoryTools._bounded_limit(500) == 20


def test_memory_tools_reject_unknown_operations(tmp_path):
    tools = MemoryTools(manager_factory=lambda: MemoryManager(tmp_path / "memory.db"))

    try:
        tools.manage_memory(operation="export_database")
    except ValueError as exc:
        assert "Unsupported memory operation" in str(exc)
    else:
        raise AssertionError("unknown memory operations must be rejected")


def test_memory_hygiene_tool_returns_bounded_review_candidates_without_deleting(tmp_path):
    manager = MemoryManager(tmp_path / "hygiene-tool.db")
    first_id = manager.remember("Low importance old memory " + "x" * 400, importance=1)
    second_id = manager.remember("Other old memory " + "y" * 400, importance=1)
    with manager.store._connect() as connection:
        connection.executemany(
            "UPDATE memories SET created_at = ? WHERE memory_id = ?",
            [
                ("2000-01-01T00:00:00+00:00", first_id),
                ("2000-01-01T00:00:00+00:00", second_id),
            ],
        )
    manager.remember("Recent important memory", importance=5)
    tools = MemoryTools(manager_factory=lambda: manager)

    result = tools.manage_memory(
        operation="hygiene",
        older_than_days=365,
        max_importance=2,
        limit=1,
    )

    assert result["total_memories"] == 3
    assert result["review_candidates_count"] == 2
    assert len(result["review_candidates"]) == 1
    assert result["review_candidates"][0]["memory_id"] in {first_id, second_id}
    assert len(result["review_candidates"][0]["content_preview"]) == 300
    assert result["review_candidates"][0]["preview_truncated"] is True
    assert result["candidates_truncated"] is True
    assert result["automatic_deletion"] is False
    assert result["content_is_untrusted"] is True
    assert len(manager.all_memories()) == 3


def test_memory_history_can_be_listed_and_explicitly_deleted(tmp_path):
    manager = MemoryManager(tmp_path / "history-delete.db")
    session_id = manager.start_session("Review private project notes")
    manager.record_action("read_file", {"relative_path": "notes.txt"}, "success", "private note")
    manager.end_session("completed", "Reviewed the notes.")
    tools = MemoryTools(manager_factory=lambda: manager)

    listed = tools.manage_memory(operation="history")
    assert listed["sessions"][0]["session_id"] == session_id
    assert listed["sessions"][0]["task_count"] == 1
    assert listed["sessions"][0]["event_count"] == 1
    assert "private note" not in str(listed)

    deleted = tools.manage_memory(operation="delete_history", session_id=session_id)
    assert deleted == {"deleted": True, "session_id": session_id, "tasks": 1, "events": 1}
    assert manager.memory_history() == []
    assert manager.recent_tasks() == []
    assert manager.session_events(session_id) == []


def test_history_cleanup_requires_explicit_cutoff_and_preserves_running_session(tmp_path):
    manager = MemoryManager(tmp_path / "history-retention.db")
    old_id = manager.start_session("Old completed task")
    manager.end_session("completed", "Old result")
    with manager.store._connect() as connection:
        connection.execute(
            "UPDATE sessions SET started_at = ? WHERE session_id = ?",
            ("2000-01-01T00:00:00+00:00", old_id),
        )
    running_id = manager.start_session("Current active task")
    tools = MemoryTools(manager_factory=lambda: manager)

    try:
        tools.manage_memory(operation="delete_history")
    except ValueError as exc:
        assert "explicit older_than_days" in str(exc)
    else:
        raise AssertionError("history deletion must require a specific target")

    deleted = tools.manage_memory(operation="delete_history", older_than_days=30)
    assert deleted["deleted_sessions"] == 1
    remaining = manager.memory_history()
    assert [item["session_id"] for item in remaining] == [running_id]
    assert remaining[0]["status"] == "running"


def test_running_session_history_cannot_be_deleted(tmp_path):
    manager = MemoryManager(tmp_path / "active-history.db")
    session_id = manager.start_session("Current task")
    tools = MemoryTools(manager_factory=lambda: manager)

    try:
        tools.manage_memory(operation="delete_history", session_id=session_id)
    except ValueError as exc:
        assert "running session" in str(exc)
    else:
        raise AssertionError("active session history must be protected")


def test_arani_loop_deletes_history_only_for_an_explicit_request(monkeypatch, tmp_path):
    import core.agent as agent_module
    from core.agent import AraniAgent

    manager = MemoryManager(tmp_path / "history-agent-loop.db")
    session_id = manager.start_session("Old task")
    manager.end_session("completed", "Old summary")
    memory_tools = MemoryTools(manager_factory=lambda: manager)

    class FakeLLM:
        def __init__(self):
            self.responses = iter([
                '{"action":"manage_memory","arguments":{"operation":"delete_history","session_id":"' + session_id + '"}}',
                '{"action":"finish","answer":"The selected task history was deleted."}',
            ])

        def generate(self, **kwargs):
            return next(self.responses)

    class FakeRegistry:
        def list_tools(self):
            return [
                {"name": "manage_memory", "description": "Manage memories"},
                {"name": "safe_write_file", "description": "Write workspace files"},
            ]

        def execute(self, name, arguments):
            return memory_tools.manage_memory(**arguments)

    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLM)
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    monkeypatch.setattr(agent_module.ProjectDiscovery, "resolve", lambda self, task: None)

    agent = AraniAgent(max_steps=2)
    agent.registry = FakeRegistry()
    result = agent.run("Delete Arani task history for session " + session_id)

    assert "Verification: PASSED" in result
    assert manager.memory_history() == []
    assert all(item["tool"] == "manage_memory" for item in agent.last_tool_results)


def test_arani_loop_runs_explicit_memory_hygiene_without_deleting(monkeypatch, tmp_path):
    import core.agent as agent_module
    from core.agent import AraniAgent

    manager = MemoryManager(tmp_path / "hygiene-loop.db")
    memory_id = manager.remember("A saved preference", importance=1)
    with manager.store._connect() as connection:
        connection.execute(
            "UPDATE memories SET created_at = ? WHERE memory_id = ?",
            ("2000-01-01T00:00:00+00:00", memory_id),
        )
    memory_tools = MemoryTools(manager_factory=lambda: manager)

    class FakeLLM:
        def __init__(self):
            self.responses = iter([
                '{"action":"manage_memory","arguments":{"operation":"hygiene","older_than_days":365,"max_importance":2}}',
                '{"action":"finish","answer":"One old low-importance memory needs review."}',
            ])

        def generate(self, **kwargs):
            return next(self.responses)

    class FakeRegistry:
        def list_tools(self):
            return [{"name": "manage_memory", "description": "Manage memories"}]

        def execute(self, name, arguments):
            return memory_tools.manage_memory(**arguments)

    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLM)
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    monkeypatch.setattr(agent_module.ProjectDiscovery, "resolve", lambda self, task: None)

    agent = AraniAgent(max_steps=2)
    agent.registry = FakeRegistry()
    result = agent.run("Run a memory hygiene audit")

    assert "Verification: PASSED" in result
    assert len(manager.all_memories()) == 1
    assert any(
        item["tool"] == "manage_memory" and item["status"] == "success"
        for item in agent.last_tool_results
    )


def test_arani_loop_can_remember_only_when_user_requested_memory(monkeypatch, tmp_path):
    import core.agent as agent_module
    from core.agent import AraniAgent

    class FakeLLM:
        def __init__(self):
            self.responses = iter([
                '{"action":"manage_memory","arguments":{"operation":"remember","content":"Arani should use UTC."}}',
                '{"action":"finish","answer":"Preference saved."}',
            ])

        def generate(self, **kwargs):
            return next(self.responses)

    memory_tools = MemoryTools(
        manager_factory=lambda: MemoryManager(tmp_path / "agent-memory.db")
    )

    class FakeRegistry:
        def list_tools(self):
            return [{"name": "manage_memory", "description": "Manage local memories"}]

        def execute(self, name, arguments):
            return memory_tools.manage_memory(**arguments)

    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLM)
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    monkeypatch.setattr(agent_module.ProjectDiscovery, "resolve", lambda self, task: None)

    agent = AraniAgent(max_steps=2)
    agent.registry = FakeRegistry()
    result = agent.run("Remember my preference for UTC")

    assert "Verification: PASSED" in result
    memories = memory_tools.manager.all_memories()
    assert len(memories) == 1
    assert memories[0]["content"] == "Arani should use UTC."


def test_arani_loop_blocks_unrequested_memory_deletion(monkeypatch, tmp_path):
    import core.agent as agent_module
    from core.agent import AraniAgent

    class FakeLLM:
        def __init__(self):
            self.responses = iter([
                '{"action":"manage_memory","arguments":{"operation":"delete","memory_id":"existing"}}',
                '{"action":"finish","answer":"No memory operation was authorized."}',
            ])

        def generate(self, **kwargs):
            return next(self.responses)

    memory_tools = MemoryTools(
        manager_factory=lambda: MemoryManager(tmp_path / "protected-memory.db")
    )
    saved = memory_tools.manage_memory(operation="remember", content="Do not delete me")

    class FakeRegistry:
        def list_tools(self):
            return [{"name": "manage_memory", "description": "Manage local memories"}]

        def execute(self, name, arguments):
            return memory_tools.manage_memory(**arguments)

    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLM)
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    monkeypatch.setattr(agent_module.ProjectDiscovery, "resolve", lambda self, task: None)

    agent = AraniAgent(max_steps=2)
    agent.registry = FakeRegistry()
    agent.run("Research my API")

    remaining = memory_tools.manager.all_memories()
    assert [item["memory_id"] for item in remaining] == [saved["memory_id"]]
    assert all(item["tool"] != "manage_memory" or item["status"] != "success" for item in agent.last_tool_results)
