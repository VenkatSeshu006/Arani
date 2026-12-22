from memory.manager import MemoryManager


def test_memory_hygiene_report_counts_recent_memories(tmp_path):
    manager = MemoryManager(tmp_path / "hygiene.db")
    manager.remember("Recent memory", importance=1)

    report = manager.memory_hygiene_report()

    assert report["total_memories"] == 1
    assert report["review_candidates_count"] == 0
    assert report["memories"][0]["age_days"] >= 0
    assert report["automatic_deletion"] is False


def test_memory_hygiene_report_empty_database(tmp_path):
    manager = MemoryManager(tmp_path / "empty_hygiene.db")

    report = manager.memory_hygiene_report()

    assert report["total_memories"] == 0
    assert report["review_candidates"] == []
    assert report["automatic_deletion"] is False
