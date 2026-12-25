"""Build Arani's background scheduler runtime."""

from pathlib import Path
import threading

from core.agent_registry import AgentRegistry
from core.scheduler.adapter import ScheduledTaskAdapter
from core.scheduler.engine import SchedulerEngine
from core.scheduler.store import SchedulerStore
from core.scheduler.worker import SchedulerWorker

_interactive_busy = threading.Event()


def set_interactive_busy(busy: bool) -> None:
    """Signal whether an interactive chat/task is using the local GPU."""
    if busy:
        _interactive_busy.set()
    else:
        _interactive_busy.clear()


def is_interactive_busy() -> bool:
    return _interactive_busy.is_set()


def create_scheduler(root: Path | None = None):
    registry = AgentRegistry()

    def run_arani_task(task, context):
        from core.agent import AraniAgent

        agent = AraniAgent()
        answer = agent.run(task, context=context)
        if getattr(agent, "last_task_status", None) != "completed" or not str(answer or "").strip():
            raise ValueError("Scheduled agent did not verify completion.")
        return answer

    registry.register(
        name="AraniCodingAgent",
        description="Executes coding, research, testing, verification, and data-analysis tasks through Arani's verified agent loop.",
        capabilities=["development", "testing", "verification", "research", "data_analysis"],
        handler=run_arani_task,
    )

    # Do not replay an agent with unknown side effects after an exception.
    adapter = ScheduledTaskAdapter(registry, max_retries=0)
    import yaml
    from core.heartbeat import ProactiveHeartbeat

    root = root or Path(__file__).resolve().parents[2]
    config = yaml.safe_load((root / "config.yaml").read_text(encoding="utf8")) or {}
    store = SchedulerStore(root / "data" / "arani_scheduler.db")
    engine = SchedulerEngine(
        store=store, executor=adapter,
        reminder_network=(config.get("security") or {}).get("allow_network") is True,
    )
    settings = config.get("memory") or {}
    maintenance = None
    if settings.get("enabled") and settings.get("background_consolidation"):
        maintenance = ProactiveHeartbeat(root, config={"memory": settings}).consolidate_memory_if_due
    return SchedulerWorker(
        engine,
        poll_interval=5.0,
        batch_limit=10,
        busy_check=is_interactive_busy,
        maintenance=maintenance,
    )

