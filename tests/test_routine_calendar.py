from datetime import datetime, timedelta, timezone

import pytest

from core.scheduler.engine import SchedulerEngine
from core.scheduler.nl_cron import parse_natural_schedule
from core.scheduler.store import SchedulerStore
from tools.scheduler_tools import SchedulerTools

NOW = datetime(2030, 1, 4, 8, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))


@pytest.mark.parametrize("phrase,day,hour,minute", [
    ("weekdays at 9am", 4, 9, 0),
    ("every Monday, Wednesday and Friday at 5 pm", 4, 17, 0),
    ("weekends at 10:30", 5, 10, 30),
    ("every 15 minutes between 09:00 and 17:00 on weekdays", 4, 9, 0),
    ("monthly on the 12th at 12 pm", 12, 12, 0),
])
def test_calendar(phrase, day, hour, minute):
    parsed = parse_natural_schedule(phrase, now=NOW)
    assert datetime.fromisoformat(parsed["run_at"]) == NOW.replace(day=day, hour=hour, minute=minute)


def test_schedule_keeps_local_clock_across_weekend(tmp_path):
    store = SchedulerStore(tmp_path / "db")
    now = NOW
    engine = SchedulerEngine(store, lambda job: "done", clock=lambda: now)
    result = SchedulerTools(engine).manage_scheduled_task(
        "create", task="review the notes", name="notes", action="inspect", expression="weekdays at 9 am")
    job = store.get_job(result["job_id"])
    now = datetime.fromisoformat(job.next_run)
    assert engine.run_pending()[0]["result"] == "done"
    next_due = datetime.fromisoformat(store.get_job(job.job_id).next_run)
    assert next_due == now + timedelta(days=3)


@pytest.mark.parametrize("phrase", ["every Mon and Funday at 5", "weekly on 0", "monthly on 32 at 4",
                                     "every 7 minutes between 12:00 and 09:00"])
def test_refuse_ambiguous_calendar(phrase):
    with pytest.raises(ValueError):
        parse_natural_schedule(phrase, NOW)


@pytest.mark.parametrize("expression,start,expected,following", [
    ("monthly on the 31st at 9 am", "2030-02-01T00:00", "2030-02-28T09:00", "2030-03-31T09:00"),
    ("every 7 minutes between 09:30 and 17:30", "2030-03-01T09:58", "2030-03-01T10:05", "2030-03-01T10:12"),
    ("every 15 minutes between 09:30 and 17:30 on weekdays", "2030-03-01T17:15", "2030-03-01T17:30", "2030-03-04T09:30"),
])
def test_persisted_calendar(tmp_path, expression, start, expected, following):
    def local(value):
        return datetime.fromisoformat(value).astimezone()
    now = local(start)
    store = SchedulerStore(tmp_path / "db")
    engine = SchedulerEngine(store, lambda job: "done", clock=lambda: now)
    result = SchedulerTools(engine).manage_scheduled_task(
        "create", task="review notes", name="notes", action="inspect", expression=expression)
    now = datetime.fromisoformat(store.get_job(result["job_id"]).next_run)
    assert now == local(expected)
    assert engine.run_pending()[0]["result"] == "done"
    assert datetime.fromisoformat(store.get_job(result["job_id"]).next_run) == local(following)
