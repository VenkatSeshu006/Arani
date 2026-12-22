import json
from unittest.mock import Mock

import pytest

from core.verified_tasks import VerifiedTask
from core.verification import result_problem
from tools.package_release import desktop_files


def test_nested_negative_overrides_completion():
    assert result_problem({"status": "completed", "result": {"result": False}})


def test_slide_table_recovery_requires_order():
    rows = ["| Slide | Title | Subtitle |", "|---|---|---|", "| 1 | Launch | Prepare |",
            "| 2 | Pilot | Check output |", "| 3 | Delivery | Confirm arrival |"]
    assert VerifiedTask.slide_rows(rows) == [
        ["Launch", "Prepare"], ["Pilot", "Check output"], ["Delivery", "Confirm arrival"]]
    assert not VerifiedTask.slide_rows(rows[:3] + rows[4:])


@pytest.mark.parametrize("method", ["finish_job", "finish_execution"])
def test_no_delivery_after_failed_completion_write(tmp_path, monkeypatch, method):
    from tests.test_scheduler_engine import BASE, make_once, SchedulerStore, SchedulerEngine
    store = SchedulerStore(tmp_path / "delivery.db")
    engine = SchedulerEngine(store, executor=lambda job: "done", clock=lambda: BASE)
    job = make_once()
    job.metadata = {"delivery_channel": "test", "delivery_target": "fixture"}
    engine.add_job(job)
    deliver = Mock()
    monkeypatch.setattr("integrations.channels.daemon.deliver_cron_result", deliver)
    monkeypatch.setattr(store, method, Mock(side_effect=OSError("full")))
    outcome, = engine.run_pending()
    deliver.assert_not_called()
    assert "withheld" in outcome["delivery_error"]


def test_package_uses_only_current_assets(tmp_path):
    (tmp_path / ".vite").mkdir()
    (tmp_path / ".vite/manifest.json").write_text(json.dumps({
        "index.html": {"file": "app.js", "dynamicImports": ["panel"]},
        "panel": {"file": "panel.js"}}))
    (tmp_path / "index.html").write_text('<script src="/app.js"></script>')
    for name in ("app.js", "arani-mark.svg", "favicon.svg", "icons.svg", "stale.js"):
        (tmp_path / name).touch()
    with pytest.raises(ValueError, match="panel.js"):
        list(desktop_files(tmp_path))
    (tmp_path / "panel.js").touch()
    files = {path.name for path in desktop_files(tmp_path)}
    assert "panel.js" in files and "stale.js" not in files
