import pytest

from tools.work_capacity import preview_work_capacity


def test_meeting_dependency_and_delay():
    def at(hour):
        return f"2030-01-01T{hour:02d}:00+05:30"

    tasks = [{"id": "review", "depends_on": ["draft"], "minutes": 30, "deadline": at(12)},
             {"id": "draft", "minutes": 90}]
    result = preview_work_capacity(tasks, [[at(9), at(13)], [at(9), at(10)]],
                                   [[at(10), at(11)]], delay_minutes=15)
    assert result["available_minutes"] == 180
    assert result["newly_at_risk"] == ["review"]
    assert [b["id"] for b in result["baseline"]["blocks"]] == ["draft", "draft", "review"]
    assert "deadline" not in tasks[1]
    assert preview_work_capacity(tasks, [])["forecast"]["unfinished"] == ["draft", "review"]
    tasks[1]["depends_on"] = ["review"]
    with pytest.raises(ValueError, match="cycle"):
        preview_work_capacity(tasks, [])
