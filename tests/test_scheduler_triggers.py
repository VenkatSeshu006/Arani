"""Arani Scheduler Phase 10C Trigger tests."""

from datetime import datetime, timezone

import pytest

from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from core.scheduler.engine import SchedulerEngine
from core.scheduler.triggers import EventTrigger, TriggerStore, TriggerEngine

NOW = datetime(2030, 1, 1, 10, 0, tzinfo=timezone.utc)


def setup_engines(tmp_path):
    scheduler_store = SchedulerStore(tmp_path / "scheduler.db")
    scheduler = SchedulerEngine(scheduler_store, executor=lambda job: "ok", clock=lambda: NOW)
    trigger_store = TriggerStore(tmp_path / "triggers.db")
    triggers = TriggerEngine(trigger_store, scheduler, clock=lambda: NOW)
    return scheduler_store, scheduler, trigger_store, triggers


def template(name="Triggered Job", task="Do event task"):
    return {"name": name, "task": task, "schedule_type": "once"}


def make_trigger(**kwargs):
    defaults = dict(
        name="Test Trigger",
        event_name="build.completed",
        job_template=template(),
    )
    defaults.update(kwargs)
    return EventTrigger(**defaults)


def test_trigger_store_initializes(tmp_path):
    store = TriggerStore(tmp_path / "triggers.db")
    assert store.db_path.exists()


def test_trigger_register_and_retrieve(tmp_path):
    _, _, store, engine = setup_engines(tmp_path)
    trigger = make_trigger()
    engine.register(trigger)
    loaded = store.get_trigger(trigger.trigger_id)
    assert loaded.to_dict() == trigger.to_dict()


def test_trigger_list(tmp_path):
    _, _, _, engine = setup_engines(tmp_path)
    engine.register(make_trigger(name="One"))
    engine.register(make_trigger(name="Two"))
    assert len(engine.trigger_store.list_triggers()) == 2


def test_matching_event_activates_job(tmp_path):
    jobs, _, _, engine = setup_engines(tmp_path)
    engine.register(make_trigger())
    result = engine.publish("build.completed", {"build": 42}, event_id="evt-1")
    assert len(result["activated"]) == 1
    job = jobs.get_job(result["activated"][0]["job_id"])
    assert job is not None
    assert job.status == "pending"
    assert job.run_at == NOW.isoformat()


def test_wrong_event_name_does_not_activate(tmp_path):
    jobs, _, _, engine = setup_engines(tmp_path)
    engine.register(make_trigger())
    result = engine.publish("deployment.failed", {}, event_id="evt-2")
    assert result["activated"] == []
    assert jobs.list_jobs() == []


def test_condition_match_activates(tmp_path):
    jobs, _, _, engine = setup_engines(tmp_path)
    engine.register(make_trigger(conditions={"status": "success"}))
    result = engine.publish("build.completed", {"status": "success"}, event_id="evt-3")
    assert len(result["activated"]) == 1


def test_condition_mismatch_skips(tmp_path):
    jobs, _, _, engine = setup_engines(tmp_path)
    engine.register(make_trigger(conditions={"status": "success"}))
    result = engine.publish("build.completed", {"status": "failed"}, event_id="evt-4")
    assert result["activated"] == []
    assert result["skipped"][0]["reason"] == "conditions_not_matched"
    assert jobs.list_jobs() == []


def test_nested_conditions_match(tmp_path):
    jobs, _, _, engine = setup_engines(tmp_path)
    engine.register(make_trigger(conditions={"pipeline.branch": "main"}))
    result = engine.publish(
        "build.completed", {"pipeline": {"branch": "main"}}, event_id="evt-5"
    )
    assert len(result["activated"]) == 1


def test_nested_conditions_mismatch(tmp_path):
    _, _, _, engine = setup_engines(tmp_path)
    engine.register(make_trigger(conditions={"pipeline.branch": "main"}))
    result = engine.publish(
        "build.completed", {"pipeline": {"branch": "dev"}}, event_id="evt-6"
    )
    assert result["activated"] == []


def test_duplicate_event_deduplicated(tmp_path):
    jobs, _, _, engine = setup_engines(tmp_path)
    engine.register(make_trigger())
    first = engine.publish("build.completed", {}, event_id="same-event")
    second = engine.publish("build.completed", {}, event_id="same-event")
    assert len(first["activated"]) == 1
    assert second["activated"] == []
    assert second["skipped"][0]["reason"] == "duplicate_event"
    assert len(jobs.list_jobs()) == 1


def test_same_event_can_activate_different_triggers(tmp_path):
    jobs, _, _, engine = setup_engines(tmp_path)
    engine.register(make_trigger(name="A"))
    engine.register(make_trigger(name="B"))
    result = engine.publish("build.completed", {}, event_id="shared-event")
    assert len(result["activated"]) == 2
    assert len(jobs.list_jobs()) == 2


def test_disabled_trigger_skipped(tmp_path):
    jobs, _, store, engine = setup_engines(tmp_path)
    trigger = make_trigger(enabled=False)
    engine.register(trigger)
    result = engine.publish("build.completed", {}, event_id="evt-7")
    assert result["activated"] == []
    assert jobs.list_jobs() == []


def test_disable_enable_trigger(tmp_path):
    _, _, store, engine = setup_engines(tmp_path)
    trigger = make_trigger()
    engine.register(trigger)
    assert engine.disable_trigger(trigger.trigger_id)
    assert store.get_trigger(trigger.trigger_id).enabled is False
    assert engine.enable_trigger(trigger.trigger_id)
    assert store.get_trigger(trigger.trigger_id).enabled is True


def test_remove_trigger(tmp_path):
    _, _, store, engine = setup_engines(tmp_path)
    trigger = make_trigger()
    engine.register(trigger)
    assert engine.remove_trigger(trigger.trigger_id)
    assert store.get_trigger(trigger.trigger_id) is None


def test_missing_trigger_controls(tmp_path):
    _, _, _, engine = setup_engines(tmp_path)
    assert engine.enable_trigger("missing") is False
    assert engine.disable_trigger("missing") is False
    assert engine.remove_trigger("missing") is False


def test_invalid_trigger_rejected():
    with pytest.raises(ValueError):
        EventTrigger(name="", event_name="evt", job_template=template())
    with pytest.raises(ValueError):
        EventTrigger(name="T", event_name="", job_template=template())
    with pytest.raises(ValueError):
        EventTrigger(name="T", event_name="evt", job_template="invalid")


def test_invalid_template_rejected():
    with pytest.raises(ValueError, match="requires"):
        EventTrigger(name="T", event_name="evt", job_template={"name": "Only name"})


def test_payload_must_be_dict(tmp_path):
    _, _, _, engine = setup_engines(tmp_path)
    with pytest.raises(ValueError, match="payload"):
        engine.publish("build.completed", "not-a-dict")


def test_event_name_must_be_nonempty(tmp_path):
    _, _, _, engine = setup_engines(tmp_path)
    with pytest.raises(ValueError, match="event_name"):
        engine.publish("", {})


def test_trigger_persistence_across_store_instances(tmp_path):
    path = tmp_path / "triggers.db"
    first = TriggerStore(path)
    trigger = make_trigger()
    first.save_trigger(trigger)
    second = TriggerStore(path)
    assert second.get_trigger(trigger.trigger_id).name == trigger.name


def test_processed_event_persistence(tmp_path):
    path = tmp_path / "triggers.db"
    first = TriggerStore(path)
    assert first.claim_event("trigger-1", "event-1")
    second = TriggerStore(path)
    assert second.event_was_processed("trigger-1", "event-1")
    assert second.claim_event("trigger-1", "event-1") is False


def test_event_claim_can_be_released(tmp_path):
    store = TriggerStore(tmp_path / "triggers.db")
    assert store.claim_event("trigger-1", "event-1")
    store.unclaim_event("trigger-1", "event-1")
    assert store.claim_event("trigger-1", "event-1")


def test_triggered_job_runs_through_scheduler(tmp_path):
    jobs, scheduler, _, trigger_engine = setup_engines(tmp_path)
    trigger_engine.register(make_trigger())
    activated = trigger_engine.publish(
        "build.completed", {}, event_id="run-event"
    )["activated"][0]

    outcomes = scheduler.run_pending()
    assert len(outcomes) == 1
    assert outcomes[0]["status"] == "completed"
    assert jobs.get_job(activated["job_id"]).status == "completed"
