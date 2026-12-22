"""Tests for AraniLLM role routing, structured chat, and tool-call normalization."""

import json
from types import SimpleNamespace

from core.llm import AraniLLM


def test_arani_llm_role_selection_and_fallback(tmp_path, monkeypatch):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        """
model:
  base_url: "http://127.0.0.1:64733/v1"
  name: "base-local-3b"
  max_tokens: 4096
  roles:
    planner: "reasoning-7b"
    router: "missing-tiny-model"
""".strip(),
        encoding="utf-8",
    )

    llm = AraniLLM.__new__(AraniLLM)
    llm.role = "planner"
    llm.default_model_pattern = "base-local-3b"
    llm.model_pattern = "reasoning-7b"
    llm.list_available_models = lambda: ["base-local-3b:1", "reasoning-7b-instruct:1"]
    assert llm._discover_model() == "reasoning-7b-instruct:1"

    llm2 = AraniLLM.__new__(AraniLLM)
    llm2.role = "router"
    llm2.default_model_pattern = "base-local-3b"
    llm2.model_pattern = "missing-tiny-model"
    llm2.list_available_models = lambda: ["base-local-3b:1", "reasoning-7b-instruct:1"]
    assert llm2._discover_model() == "base-local-3b:1"


def test_arani_llm_chat_normalizes_native_tool_calls():
    llm = AraniLLM.__new__(AraniLLM)
    llm.model_id = "local-model"
    llm.temperature = 0.2
    llm.max_tokens = 4096

    fake_fn = SimpleNamespace(name="search_codebase", arguments='{"query":"AraniRouter"}')
    fake_msg = SimpleNamespace(content=None, tool_calls=[SimpleNamespace(function=fake_fn)])
    fake_resp = SimpleNamespace(choices=[SimpleNamespace(message=fake_msg)])

    class FakeCompletions:
        def create(self, **kwargs):
            return fake_resp

    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

    out = llm.chat(
        messages=[{"role": "user", "content": "Find AraniRouter"}],
        tools=[{"name": "search_codebase", "description": "Search code"}],
    )
    parsed = json.loads(out)
    assert parsed == {"action": "search_codebase", "arguments": {"query": "AraniRouter"}}
