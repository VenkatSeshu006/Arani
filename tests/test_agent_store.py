"""Tests for per-agent isolated AgentDirectoryStore and BaseAgent.get_agent_store."""

from pathlib import Path
from typing import Any

import pytest

from agents.base_agent import BaseAgent
from core.agent_store import ARANI_ROOT, AgentDirectoryStore


class _DummyAgent(BaseAgent):
    def run(self, task: str, context: dict[str, Any] | None = None) -> Any:
        return {"task": task, "context": context}


def test_default_agent_dir_under_arani_root():
    store = AgentDirectoryStore("test_agent")
    expected = (ARANI_ROOT / "data" / "agents" / "test_agent").resolve()
    assert store.agent_dir == expected


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "   ",
        ".",
        "..",
        ".hidden",
        "../escape",
        "..\\escape",
        "foo/bar",
        "foo\\bar",
        "C:drive",
        "agent\x00id",
    ],
)
def test_rejects_invalid_and_traversal_agent_ids(bad_id: str, tmp_path: Path):
    with pytest.raises(ValueError):
        AgentDirectoryStore(bad_id, base_dir=tmp_path)


def test_ensure_initialized_creates_expected_files_without_overwriting(tmp_path: Path):
    store = AgentDirectoryStore("alpha agent", base_dir=tmp_path)
    assert store.sanitized_agent_id == "alpha_agent"

    agent_dir = store.ensure_initialized()
    assert agent_dir == (tmp_path / "alpha_agent").resolve()
    assert store.soul_path.is_file()
    assert store.agents_path.is_file()
    assert store.models_path.is_file()
    assert store.auth_path.is_file()
    assert store.session_state_path.is_file()

    custom_soul = "# Custom SOUL\nStay concise.\n"
    store.soul_path.write_text(custom_soul, encoding="utf-8")
    store.ensure_initialized()
    assert store.soul_path.read_text(encoding="utf-8") == custom_soul


def test_model_config_and_session_state_roundtrip(tmp_path: Path):
    store = AgentDirectoryStore("dev_agent", base_dir=tmp_path)
    assert store.get_model_config() == {}
    assert store.get_session_state() == {}

    model_cfg = {"default": "gpt-4o", "temperature": 0.2}
    store.set_model_config(model_cfg)
    assert store.get_model_config() == model_cfg

    state = {"turn": 3, "last_task": "build"}
    store.set_session_state(state)
    assert store.get_session_state() == state


def test_auth_profiles_are_strictly_isolated_per_agent(tmp_path: Path):
    store_a = AgentDirectoryStore("agent_a", base_dir=tmp_path)
    store_b = AgentDirectoryStore("agent_b", base_dir=tmp_path)

    store_a.set_auth_profile("openai", {"api_key": "secret-a"})
    assert store_a.get_auth_profile("openai") == {"api_key": "secret-a"}
    assert store_b.get_auth_profile("openai") is None

    store_b.set_auth_profile("openai", {"api_key": "secret-b"})
    assert store_a.get_auth_profile("openai") == {"api_key": "secret-a"}
    assert store_b.get_auth_profile("openai") == {"api_key": "secret-b"}


def test_base_agent_lazy_get_agent_store(tmp_path: Path):
    agent = _DummyAgent(
        name="DummyAgent",
        description="Test agent",
        capabilities=["testing"],
    )
    assert agent._agent_store is None

    store1 = agent.get_agent_store(base_dir=tmp_path)
    assert agent._agent_store is store1
    assert store1.agent_dir == (tmp_path / "DummyAgent").resolve()

    store2 = agent.get_agent_store()
    assert store2 is store1


def test_legacy_profile_upgraded_on_next_write(tmp_path):
    import os
    store = AgentDirectoryStore("local", base_dir=tmp_path)
    store.ensure_initialized()
    store.auth_path.write_text('{"old":{"token":"original"}}')
    store.set_auth_profile("new", {"token": "replacement"})
    assert store.get_auth_profile("old") == {"token": "original"}
    assert store.get_auth_profile("new") == {"token": "replacement"}
    if os.name == "nt":
        raw = store.auth_path.read_text()
        assert "windows-dpapi-v1" in raw and "original" not in raw and "replacement" not in raw
