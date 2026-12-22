from core import agent as agent_module


class FakeLLM:
    pass


class FakeRegistry:
    def list_tools(self):
        return []


class FakeMemory:
    def __init__(self):
        self.started_task = None
        self.context_args = None
        self.ended = None
        self.actions = []

    def start_session(self, task):
        self.started_task = task
        return "mock-session-001"

    def build_context(self, **kwargs):
        self.context_args = kwargs
        return "Remembered context: use Python and pytest."

    def end_session(self, status, summary):
        self.ended = {"status": status, "summary": summary}

    def record_action(self, action, arguments, status, result):
        self.actions.append({
            "action": action,
            "arguments": arguments,
            "status": status,
            "result": result,
        })


def make_agent(monkeypatch, fake_memory):
    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLM)
    monkeypatch.setattr(agent_module, "build_registry", lambda: FakeRegistry())
    monkeypatch.setattr(agent_module, "MemoryManager", lambda: fake_memory)
    monkeypatch.setattr(
        agent_module.AraniAgent,
        "_load_config",
        staticmethod(lambda: {
            "agent": {"max_steps": 5, "max_repair_attempts": 2},
            "reliability": {},
            "memory": {
                "enabled": True,
                "context_memory_limit": 5,
                "context_session_limit": 3,
                "context_budget_tokens": 640,
                "auto_context": True,
                "auto_record_tasks": True,
                "auto_record_actions": True,
            },
        }),
    )
    return agent_module.AraniAgent()


def test_agent_starts_memory_session_and_injects_context(monkeypatch):
    memory = FakeMemory()
    agent = make_agent(monkeypatch, memory)
    loop_calls = {}

    def fake_loop(task, memory_context="", skill_context=""):
        loop_calls["task"] = task
        loop_calls["context"] = memory_context
        return "Task completed successfully.", "completed"

    monkeypatch.setattr(agent, "_run_loop", fake_loop)

    result = agent.run("Create a Python calculator")

    assert result == "Task completed successfully."
    assert memory.started_task == "Create a Python calculator"
    assert loop_calls["task"] == "Create a Python calculator"
    assert "Remembered context" in loop_calls["context"]
    assert memory.context_args["task_description"] == "Create a Python calculator"
    assert memory.context_args["context_budget_tokens"] == 640
    assert memory.ended["status"] == "completed"
    assert memory.ended["summary"] == "Task completed successfully."


def test_agent_closes_session_when_task_is_incomplete(monkeypatch):
    memory = FakeMemory()
    agent = make_agent(monkeypatch, memory)

    monkeypatch.setattr(
        agent,
        "_run_loop",
        lambda task, memory_context="", skill_context="": ("Task unfinished.", "incomplete"),
    )

    result = agent.run("Build a project")

    assert result == "Task unfinished."
    assert memory.ended["status"] == "incomplete"
    assert memory.ended["summary"] == "Task unfinished."
    assert agent.memory_session_id is None


def test_agent_continues_when_memory_context_retrieval_fails(monkeypatch):
    memory = FakeMemory()

    def failing_context(**kwargs):
        raise RuntimeError("Simulated memory retrieval failure")

    memory.build_context = failing_context
    agent = make_agent(monkeypatch, memory)
    loop_calls = {}

    def fake_loop(task, memory_context="", skill_context=""):
        loop_calls["context"] = memory_context
        return "Completed without memory.", "completed"

    monkeypatch.setattr(agent, "_run_loop", fake_loop)

    result = agent.run("Test graceful memory fallback")

    assert result == "Completed without memory."
    assert loop_calls["context"] == ""
    assert memory.ended["status"] == "completed"


def test_agent_does_not_read_or_write_memory_by_default(monkeypatch):
    memory = FakeMemory()
    agent = make_agent(monkeypatch, memory)
    agent.memory_config.update({
        "auto_context": False,
        "auto_record_tasks": False,
        "auto_record_actions": False,
    })
    monkeypatch.setattr(
        agent,
        "_run_loop",
        lambda task, memory_context="", skill_context="": ("Done.", "completed"),
    )

    assert agent.run("Implement a small verified change") == "Done."
    assert memory.started_task is None
    assert memory.context_args is None


def test_memory_automation_defaults_are_opt_in(monkeypatch):
    monkeypatch.setattr(agent_module, "AraniLLM", lambda *a, **kw: None)
    monkeypatch.setattr(
        agent_module.AraniAgent,
        "_load_config",
        staticmethod(lambda: {"memory": {"enabled": False}}),
    )
    agent = agent_module.AraniAgent()

    assert agent.memory_config["auto_context"] is False
    assert agent.memory_config["auto_record_tasks"] is False
    assert agent.memory_config["auto_record_actions"] is False


def test_memory_action_logging(monkeypatch):
    memory = FakeMemory()
    agent = make_agent(monkeypatch, memory)
    agent.memory_session_id = "mock-session-001"

    agent._record_memory_action(
        "write_file",
        {"path": "hello.txt"},
        "success",
        "File created",
    )

    assert len(memory.actions) == 1
    assert memory.actions[0]["action"] == "write_file"
    assert memory.actions[0]["status"] == "success"
    assert memory.actions[0]["result"] == "File created"


def test_memory_action_logging_is_skipped_without_session(monkeypatch):
    memory = FakeMemory()
    agent = make_agent(monkeypatch, memory)
    agent.memory_session_id = None

    agent._record_memory_action(
        "write_file",
        {"path": "hello.txt"},
        "success",
        "File created",
    )

    assert memory.actions == []
