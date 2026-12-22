"""
Arani Memory Engine Tests
"""

from memory.models import MemoryRecord, ExecutionEvent
from memory.store import MemoryStore
from memory.manager import MemoryManager


def test_memory_store_initializes_database(tmp_path):
    store = MemoryStore(tmp_path / "test_memory.db")
    assert store.db_path.exists()


def test_save_and_retrieve_memory(tmp_path):
    store = MemoryStore(tmp_path / "test_memory.db")

    memory = MemoryRecord(
        content="Arani uses Python and SQLite.",
        category="technical",
        project="Arani",
        importance=5,
        tags=["python", "sqlite"],
    )

    memory_id = store.save_memory(memory)
    result = store.get_memory(memory_id)

    assert result is not None
    assert result["content"] == memory.content
    assert result["category"] == "technical"
    assert result["project"] == "Arani"
    assert result["tags"] == ["python", "sqlite"]


def test_search_memories(tmp_path):
    store = MemoryStore(tmp_path / "test_memory.db")

    store.save_memory(
        MemoryRecord(content="Arani uses local Python inference.")
    )
    store.save_memory(
        MemoryRecord(content="A separate project uses Java.")
    )

    results = store.search_memories("Python inference")

    assert len(results) >= 1
    assert any("Python" in item["content"] for item in results)


def test_delete_memory(tmp_path):
    store = MemoryStore(tmp_path / "test_memory.db")
    memory = MemoryRecord(content="Temporary memory")

    store.save_memory(memory)

    assert store.delete_memory(memory.memory_id) is True
    assert store.get_memory(memory.memory_id) is None


def test_session_lifecycle(tmp_path):
    manager = MemoryManager(tmp_path / "test_memory.db")

    session_id = manager.start_session("Test Arani memory")
    manager.end_session("completed", "Test completed successfully.")

    session = manager.store.get_session(session_id)

    assert session is not None
    assert session["status"] == "completed"
    assert session["summary"] == "Test completed successfully."


def test_task_persistence(tmp_path):
    manager = MemoryManager(tmp_path / "test_memory.db")

    manager.start_session("Test task persistence")
    manager.end_session("completed", "Task persisted.")

    tasks = manager.recent_tasks()

    assert len(tasks) == 1
    assert tasks[0]["description"] == "Test task persistence"
    assert tasks[0]["status"] == "completed"


def test_execution_event_persistence(tmp_path):
    manager = MemoryManager(tmp_path / "test_memory.db")

    session_id = manager.start_session("Event test")

    manager.record_action(
        action="read_file",
        arguments={"path": "README.md"},
        status="success",
        result="File contents",
    )

    events = manager.session_events(session_id)

    assert len(events) == 1
    assert events[0]["action"] == "read_file"
    assert events[0]["status"] == "success"

    manager.end_session("completed", "Event test completed.")


def test_memory_context_builder(tmp_path):
    manager = MemoryManager(tmp_path / "test_memory.db")

    manager.remember(
        content="Arani is a local AI agent built with Python.",
        category="project",
        project="Arani",
        importance=5,
    )

    context = manager.build_context(
        task_description="Explain the Arani Python agent",
        project="Arani",
    )

    assert "RELEVANT LONG-TERM MEMORIES" in context
    assert "local AI agent" in context

# ---------------------------
# Memory relevance tests
# ---------------------------

def test_memory_relevance_ranking(tmp_path):
    store = MemoryStore(tmp_path / "ranking.db")

    store.save_memory(MemoryRecord(
        content="Python is used for Arani agent development.",
        importance=2,
    ))
    store.save_memory(MemoryRecord(
        content="Python scripting and Python automation are core to Arani.",
        importance=2,
    ))
    store.save_memory(MemoryRecord(
        content="Unrelated notes about gardening.",
        importance=5,
    ))

    results = store.search_memories("Python Arani", limit=10)

    assert len(results) == 2
    assert "Python scripting" in results[0]["content"]


def test_project_specific_memory_gets_priority(tmp_path):
    store = MemoryStore(tmp_path / "project_priority.db")

    store.save_memory(MemoryRecord(
        content="Python agent architecture notes.",
        project=None,
        importance=3,
    ))
    store.save_memory(MemoryRecord(
        content="Python agent architecture notes.",
        project="Arani",
        importance=3,
    ))

    results = store.search_memories(
        "Python agent architecture",
        project="Arani",
        limit=10,
    )

    assert len(results) == 2
    assert results[0]["project"] == "Arani"


def test_tag_matching_improves_retrieval(tmp_path):
    store = MemoryStore(tmp_path / "tag_match.db")

    store.save_memory(MemoryRecord(
        content="Cloud infrastructure deployment notes.",
        tags=["terraform", "iac"],
        importance=2,
    ))
    store.save_memory(MemoryRecord(
        content="General infrastructure information.",
        importance=3,
    ))

    results = store.search_memories("terraform", limit=10)

    assert len(results) == 1
    assert "terraform" in results[0]["tags"]


def test_irrelevant_memories_are_excluded(tmp_path):
    store = MemoryStore(tmp_path / "irrelevant.db")

    store.save_memory(MemoryRecord(
        content="Arani uses Python and SQLite for local memory.",
    ))
    store.save_memory(MemoryRecord(
        content="Bananas grow well in tropical climates.",
    ))
    store.save_memory(MemoryRecord(
        content="The ocean contains salt water.",
    ))

    results = store.search_memories("Arani SQLite", limit=10)

    assert len(results) == 1
    assert "Arani" in results[0]["content"]


def test_stop_word_query_falls_back_to_listing(tmp_path):
    store = MemoryStore(tmp_path / "stopwords.db")

    store.save_memory(MemoryRecord(
        content="Arani memory record one.",
    ))
    store.save_memory(MemoryRecord(
        content="Arani memory record two.",
    ))

    results = store.search_memories("the and for how", limit=10)

    assert len(results) == 2


# ---------------------------
# Context budgeting tests
# ---------------------------

def test_context_token_estimator_is_deterministic():
    assert MemoryManager._estimate_tokens("abcd") == 1
    assert MemoryManager._estimate_tokens("abcde") == 2
    assert MemoryManager._estimate_tokens("") == 0


def test_context_builder_respects_token_budget(tmp_path):
    manager = MemoryManager(tmp_path / "budget.db")
    manager.remember(
        content="Arani Python memory context.",
        category="project",
        project="Arani",
        importance=5,
    )

    budget = 30
    context = manager.build_context(
        task_description="Arani Python memory",
        project="Arani",
        context_budget_tokens=budget,
    )

    assert MemoryManager._estimate_tokens(context) <= budget


def test_context_builder_skips_oversized_memory(tmp_path):
    manager = MemoryManager(tmp_path / "oversized.db")
    manager.remember(
        content=("Arani Python " * 200),
        category="project",
        project="Arani",
        importance=5,
    )

    context = manager.build_context(
        task_description="Arani Python",
        project="Arani",
        context_budget_tokens=10,
    )

    assert "Arani Python" not in context


def test_context_builder_includes_sessions_when_budget_allows(tmp_path):
    manager = MemoryManager(tmp_path / "session_context.db")
    manager.start_session("Arani context budgeting test")
    manager.end_session("completed", "Context budgeting implementation verified.")

    context = manager.build_context(
        task_description="Arani context budgeting",
        context_budget_tokens=500,
    )

    assert "RECENT SESSION HISTORY" in context
    assert "Context budgeting implementation verified." in context


def test_context_builder_excludes_unrelated_recent_session(tmp_path):
    manager = MemoryManager(tmp_path / "unrelated_session_context.db")
    manager.start_session("Build the calculator project")
    manager.end_session("completed", "Calculator tests passed and review finished.")

    context = manager.build_context(
        task_description="Reply with exactly: pinecone",
        context_budget_tokens=500,
    )

    assert "RECENT SESSION HISTORY" not in context
    assert "calculator" not in context.lower()


def test_context_builder_prioritizes_memories_before_sessions(tmp_path):
    manager = MemoryManager(tmp_path / "priority_context.db")
    manager.remember(
        content="Arani uses deterministic memory ranking.",
        category="technical",
        project="Arani",
        importance=5,
    )
    manager.start_session("Arani context priority test")
    manager.end_session("completed", "Session context priority summary.")

    context = manager.build_context(
        task_description="Arani deterministic memory ranking",
        project="Arani",
        context_budget_tokens=500,
    )

    memory_position = context.find("RELEVANT LONG-TERM MEMORIES")
    session_position = context.find("RECENT SESSION HISTORY")

    assert memory_position >= 0
    assert session_position >= 0
    assert memory_position < session_position

# ---------------------------
# Context hardening tests
# ---------------------------

def test_context_builder_rejects_negative_budget(tmp_path):
    import pytest
    manager = MemoryManager(tmp_path / "negative_budget.db")
    with pytest.raises(ValueError, match="context_budget_tokens"):
        manager.build_context("Arani", context_budget_tokens=-1)


def test_context_builder_rejects_negative_memory_limit(tmp_path):
    import pytest
    manager = MemoryManager(tmp_path / "negative_memory_limit.db")
    with pytest.raises(ValueError, match="memory_limit"):
        manager.build_context("Arani", memory_limit=-1)


def test_context_builder_rejects_negative_session_limit(tmp_path):
    import pytest
    manager = MemoryManager(tmp_path / "negative_session_limit.db")
    with pytest.raises(ValueError, match="session_limit"):
        manager.build_context("Arani", session_limit=-1)


def test_context_builder_zero_budget_returns_fallback(tmp_path):
    manager = MemoryManager(tmp_path / "zero_budget.db")
    context = manager.build_context("Arani", context_budget_tokens=0)
    assert context == "No relevant prior memory or session history found."


def test_context_builder_tiny_budget_stays_within_budget_or_fallback(tmp_path):
    manager = MemoryManager(tmp_path / "tiny_budget.db")
    manager.remember(
        content="Arani context budget edge case.",
        category="technical",
        project="Arani",
        importance=5,
    )
    context = manager.build_context(
        "Arani context budget",
        project="Arani",
        context_budget_tokens=1,
    )
    assert (
        context == "No relevant prior memory or session history found."
        or MemoryManager._estimate_tokens(context) <= 1
    )


def test_context_builder_large_budget_accepts_context(tmp_path):
    manager = MemoryManager(tmp_path / "large_budget.db")
    manager.remember(
        content="Arani supports context diagnostics.",
        category="technical",
        project="Arani",
        importance=5,
    )
    context = manager.build_context(
        "Arani context diagnostics",
        project="Arani",
        context_budget_tokens=100000,
    )
    assert "Arani supports context diagnostics." in context
    assert MemoryManager._estimate_tokens(context) <= 100000


def test_context_diagnostics_reports_counts_and_utilization():
    context = (
        "RELEVANT LONG-TERM MEMORIES:\n"
        "- [technical] Arani uses deterministic retrieval.\n"
        "RECENT SESSION HISTORY:\n"
        "- Task: Arani diagnostics\n"
        "  Status: completed\n"
        "  Summary: Context diagnostics tested."
    )
    diagnostics = MemoryManager.context_diagnostics(context, 100)
    assert diagnostics["estimated_tokens"] == MemoryManager._estimate_tokens(context)
    assert diagnostics["budget_tokens"] == 100
    assert diagnostics["memory_count"] == 1
    assert diagnostics["session_count"] == 1
    assert diagnostics["within_budget"] is True
    assert diagnostics["is_empty"] is False
    assert diagnostics["utilization"] == round(
        diagnostics["estimated_tokens"] / 100, 4
    )


def test_context_diagnostics_zero_budget():
    diagnostics = MemoryManager.context_diagnostics("", 0)
    assert diagnostics["estimated_tokens"] == 0
    assert diagnostics["budget_tokens"] == 0
    assert diagnostics["utilization"] == 0.0
    assert diagnostics["memory_count"] == 0
    assert diagnostics["session_count"] == 0
    assert diagnostics["within_budget"] is True
    assert diagnostics["is_empty"] is True


def test_context_diagnostics_rejects_negative_budget():
    import pytest
    with pytest.raises(ValueError, match="budget_tokens"):
        MemoryManager.context_diagnostics("", -1)

# ---------------------------
# Retrieval explainability tests
# ---------------------------

def test_explain_memory_search_score_breakdown(tmp_path):
    store = MemoryStore(tmp_path / "explain_score.db")
    store.save_memory(MemoryRecord(
        content="Arani Python automation",
        category="technical",
        project="Arani",
        importance=2,
        tags=["automation"],
    ))

    results = store.explain_memory_search(
        "Arani Python automation technical",
        project="Arani",
        limit=5,
    )

    assert len(results) == 1
    result = results[0]
    assert result["rank"] == 1
    assert result["score_breakdown"] == {
        "content": 9,
        "tags": 4,
        "category": 1,
        "importance": 2,
        "project_boost": 2,
    }
    assert result["score"] == 18
    assert result["matched_terms"]["content"] == ["arani", "automation", "python"]
    assert result["matched_terms"]["tags"] == ["automation"]
    assert result["matched_terms"]["category"] == ["technical"]
    assert any("Exact project match" in reason for reason in result["reasons"])


def test_explain_memory_search_ranking_and_filtering(tmp_path):
    store = MemoryStore(tmp_path / "explain_ranking.db")
    store.save_memory(MemoryRecord(
        content="Python notes",
        category="general",
        project=None,
        importance=1,
    ))
    store.save_memory(MemoryRecord(
        content="Python Python Python notes",
        category="general",
        project="Arani",
        importance=1,
    ))
    store.save_memory(MemoryRecord(
        content="Unrelated banana information",
        category="general",
        importance=5,
    ))

    results = store.explain_memory_search(
        "Python",
        project="Arani",
        limit=10,
    )

    assert len(results) == 2
    assert results[0]["rank"] == 1
    assert results[0]["project"] == "Arani"
    assert results[0]["score"] > results[1]["score"]
    assert all("banana" not in result["content"] for result in results)


def test_explain_memory_search_stopword_fallback(tmp_path):
    store = MemoryStore(tmp_path / "explain_fallback.db")
    store.save_memory(MemoryRecord(
        content="Arani fallback record",
        category="technical",
        importance=3,
    ))

    results = store.explain_memory_search("the and for", limit=5)

    assert len(results) == 1
    assert results[0]["score"] == 0
    assert results[0]["rank"] == 1
    assert results[0]["matched_terms"] == {
        "content": [],
        "tags": [],
        "category": [],
    }
    assert "fallback listing" in results[0]["reasons"][0]

def test_remember_deduplicates_normalized_content(tmp_path):
    manager = MemoryManager(tmp_path / "deduplicate.db")

    first_id = manager.remember(
        content="Arani uses Python for automation",
        category="technical",
        project="Arani",
        importance=5,
        tags=["python"],
    )

    duplicate_id = manager.remember(
        content="  arani   uses python FOR automation  ",
        category="technical",
        project="Arani",
        importance=2,
        tags=["automation"],
    )

    assert duplicate_id == first_id
    memories = manager.all_memories(limit=50)
    assert len(memories) == 1
    assert memories[0]["importance"] == 5
    assert memories[0]["tags"] == ["python"]


def test_remember_keeps_distinct_project_and_category_memories(tmp_path):
    manager = MemoryManager(tmp_path / "deduplicate_scope.db")

    arani_id = manager.remember(
        content="Python automation notes",
        category="technical",
        project="Arani",
    )

    other_project_id = manager.remember(
        content="Python automation notes",
        category="technical",
        project="OtherProject",
    )

    other_category_id = manager.remember(
        content="Python automation notes",
        category="general",
        project="Arani",
    )

    assert arani_id != other_project_id
    assert arani_id != other_category_id
    assert len(manager.all_memories(limit=50)) == 3

def test_manager_update_memory_preserves_identity_and_timestamp(tmp_path):
    manager = MemoryManager(tmp_path / "update_memory.db")

    memory_id = manager.remember(
        content="Initial Arani memory",
        category="technical",
        project="Arani",
        importance=2,
        tags=["initial"],
        metadata={"source": "test"},
    )

    original = manager.store.get_memory(memory_id)

    updated = manager.update_memory(
        memory_id,
        {
            "content": "Updated Arani memory",
            "importance": 5,
            "tags": ["updated", "arani"],
            "metadata": {"source": "updated_test"},
        },
    )

    result = manager.store.get_memory(memory_id)

    assert updated is True
    assert result["memory_id"] == original["memory_id"]
    assert result["created_at"] == original["created_at"]
    assert result["content"] == "Updated Arani memory"
    assert result["importance"] == 5
    assert result["tags"] == ["updated", "arani"]
    assert result["metadata"] == {"source": "updated_test"}
    assert result["category"] == "technical"
    assert result["project"] == "Arani"


def test_manager_update_memory_missing_id_returns_false(tmp_path):
    manager = MemoryManager(tmp_path / "update_missing.db")

    assert manager.update_memory(
        "nonexistent-memory-id",
        {"content": "Updated content"},
    ) is False


def test_manager_update_memory_importance_is_clamped(tmp_path):
    manager = MemoryManager(tmp_path / "update_importance.db")

    memory_id = manager.remember(
        content="Importance clamp test",
        importance=3,
    )

    manager.update_memory(memory_id, {"importance": 99})
    result = manager.store.get_memory(memory_id)
    assert result["importance"] == 5

    manager.update_memory(memory_id, {"importance": -10})
    result = manager.store.get_memory(memory_id)
    assert result["importance"] == 1


def test_store_update_memory_rejects_invalid_fields(tmp_path):
    manager = MemoryManager(tmp_path / "update_invalid.db")

    memory_id = manager.remember(content="Validation test")

    try:
        manager.update_memory(memory_id, {"created_at": "changed"})
    except ValueError as exc:
        assert "Unsupported memory fields" in str(exc)
    else:
        raise AssertionError("Expected ValueError for unsupported field")

