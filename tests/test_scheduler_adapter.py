from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from core.agent_registry import AgentRegistry
from core.scheduler.adapter import ScheduledTaskAdapter
from core.scheduler.engine import SchedulerEngine
from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore


def make_registry():
    registry = AgentRegistry()
    registry.register(
        name="Developer",
        description="Development agent",
        capabilities=["development"],
        handler=lambda task, context: f"executed: {task}",
    )
    registry.register(
        name="Researcher",
        description="Research agent",
        capabilities=["research"],
        handler=lambda task, context: f"researched: {task}",
    )
    registry.register(
        name="DataAgent",
        description="CSV analysis agent",
        capabilities=["data_analysis"],
        handler=lambda task, context: f"analyzed: {task}",
    )
    return registry


def make_job(task="Build a test application", metadata=None):
    return SimpleNamespace(
        job_id="scheduled-job-001",
        name="Scheduled development",
        task=task,
        metadata=metadata or {},
    )


def test_adapter_executes_scheduled_task():
    adapter = ScheduledTaskAdapter(make_registry())

    result = adapter(make_job(metadata={"action": "implementation"}))

    assert result == "executed: Build a test application"


def test_scheduled_research_action_dispatches_to_research_capability():
    adapter = ScheduledTaskAdapter(make_registry())

    result = adapter(make_job(
        task="Research the daily AI news",
        metadata={"action": "research"},
    ))

    assert result == "researched: Research the daily AI news"


def test_scheduled_data_analysis_action_dispatches_to_data_capability():
    adapter = ScheduledTaskAdapter(make_registry())

    result = adapter(make_job(
        task="Summarize the sales CSV",
        metadata={"action": "analyze_data"},
    ))

    assert result == "analyzed: Summarize the sales CSV"


def test_adapter_rejects_missing_action():
    adapter = ScheduledTaskAdapter(make_registry())

    with pytest.raises(ValueError, match="action"):
        adapter(make_job())


def test_adapter_rejects_unsupported_action():
    adapter = ScheduledTaskAdapter(make_registry())

    with pytest.raises(ValueError, match="Unsupported action"):
        adapter(make_job(metadata={"action": "unknown"}))


def test_adapter_respects_preferred_agent():
    adapter = ScheduledTaskAdapter(make_registry())

    result = adapter(make_job(metadata={
        "action": "research",
        "agent_name": "Researcher",
    }))

    assert result == "researched: Build a test application"


def test_adapter_rejects_agent_without_required_capability():
    adapter = ScheduledTaskAdapter(make_registry())

    with pytest.raises(PermissionError):
        adapter(make_job(metadata={
            "action": "research",
            "agent_name": "Developer",
        }))


def test_adapter_rejects_non_dictionary_metadata():
    adapter = ScheduledTaskAdapter(make_registry())
    job = make_job()
    job.metadata = "invalid"

    with pytest.raises(ValueError, match="metadata"):
        adapter(job)


def test_persisted_due_job_completes_through_scheduler_adapter(tmp_path):
    now = datetime.now(timezone.utc)
    database = tmp_path / "scheduler.db"
    initial_store = SchedulerStore(database)
    job = ScheduledJob(
        name="Scheduled research",
        task="Research local scheduler behavior",
        run_at=now.isoformat(),
        metadata={"action": "research"},
    )
    initial_engine = SchedulerEngine(
        initial_store,
        executor=ScheduledTaskAdapter(make_registry()),
        clock=lambda: now,
    )
    initial_engine.add_job(job)

    restarted_store = SchedulerStore(database)
    restarted_engine = SchedulerEngine(
        restarted_store,
        executor=ScheduledTaskAdapter(make_registry()),
        clock=lambda: now,
    )
    outcomes = restarted_engine.run_pending()

    assert outcomes == [{
        "job_id": job.job_id,
        "status": "completed",
        "result": "researched: Research local scheduler behavior",
    }]
    persisted = restarted_store.get_job(job.job_id)
    assert persisted.status == "completed"
    assert persisted.last_result == "researched: Research local scheduler behavior"
    history = restarted_store.list_execution_history(job_id=job.job_id)
    assert len(history) == 1
    assert history[0]["status"] == "completed"
    assert history[0]["result"] == "researched: Research local scheduler behavior"
