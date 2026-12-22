"""Tests for optional Google ADK backend support in core/llm.py."""

from __future__ import annotations

import sys
import types

from core.llm import AraniLLM


def test_adk_backend_uses_litellm_for_local_foundry_and_native_for_gemini(monkeypatch):
    recorded: dict = {}

    class _FakeLlmAgent:
        def __init__(self, *, name, model, instruction):
            recorded["agent"] = {"name": name, "model": model, "instruction": instruction}

    class _FakeLiteLlm:
        def __init__(self, *, model, api_base, api_key):
            self.model = model
            self.api_base = api_base
            self.api_key = api_key

    class _FakeSessionService:
        async def create_session(self, **kw):
            recorded["session"] = kw

    class _FakeEvent:
        def __init__(self, text):
            self.content = types.SimpleNamespace(parts=[types.SimpleNamespace(text=text)])

        def is_final_response(self):
            return True

    class _FakeRunner:
        def __init__(self, *, agent, app_name):
            self.agent = agent
            self.app_name = app_name
            self.session_service = _FakeSessionService()

        async def run_async(self, *, user_id, session_id, new_message):
            recorded["new_message"] = new_message
            yield _FakeEvent("ADK reply ok")

    fake_google = types.ModuleType("google")
    fake_adk = types.ModuleType("google.adk")
    fake_agents = types.ModuleType("google.adk.agents")
    fake_agents.LlmAgent = _FakeLlmAgent
    fake_runners = types.ModuleType("google.adk.runners")
    fake_runners.InMemoryRunner = _FakeRunner
    fake_models = types.ModuleType("google.adk.models")
    fake_lite = types.ModuleType("google.adk.models.lite_llm")
    fake_lite.LiteLlm = _FakeLiteLlm
    fake_genai = types.ModuleType("google.genai")
    fake_types = types.ModuleType("google.genai.types")
    fake_types.Part = lambda text="": types.SimpleNamespace(text=text)
    fake_types.Content = lambda role="user", parts=None: types.SimpleNamespace(role=role, parts=parts or [])

    for name, mod in {
        "google": fake_google,
        "google.adk": fake_adk,
        "google.adk.agents": fake_agents,
        "google.adk.runners": fake_runners,
        "google.adk.models": fake_models,
        "google.adk.models.lite_llm": fake_lite,
        "google.genai": fake_genai,
        "google.genai.types": fake_types,
    }.items():
        monkeypatch.setitem(sys.modules, name, mod)

    # 1. Local Foundry -> LiteLlm(openai/<model>, api_base=...)
    llm_local = object.__new__(AraniLLM)
    llm_local.backend = "adk"
    llm_local.base_url = "http://127.0.0.1:64733/v1"
    llm_local.model_id = "qwen2.5-0.5b-instruct-generic-gpu:4"
    llm_local._api_key = "arani-local"

    out_local = llm_local._chat_impl(
        messages=[{"role": "user", "content": "hi"}],
        system_prompt="Be brief.",
    )
    assert out_local == "ADK reply ok"
    assert isinstance(recorded["agent"]["model"], _FakeLiteLlm)
    assert recorded["agent"]["model"].model == "openai/qwen2.5-0.5b-instruct-generic-gpu:4"
    assert recorded["agent"]["model"].api_base == "http://127.0.0.1:64733/v1"

    # 2. Gemini endpoint -> native Gemini model string
    llm_gem = object.__new__(AraniLLM)
    llm_gem.backend = "adk"
    llm_gem.base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_gem.model_id = "gemini-2.5-flash"
    llm_gem._api_key = "gem-key"

    out_gem = llm_gem._chat_impl(
        messages=[{"role": "user", "content": "hi"}],
        system_prompt="Be brief.",
    )
    assert out_gem == "ADK reply ok"
    assert recorded["agent"]["model"] == "gemini-2.5-flash"
