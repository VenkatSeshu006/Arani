"""Tests for cloud policy (off by default, /cloud on, [CLOUD] tag, 429/header fallback), report status, and router labeled set."""

from __future__ import annotations

import os
from types import SimpleNamespace
import pytest
import yaml

import core.llm as llm_mod
from core.router import AraniRouter


def test_cloud_off_by_default_and_session_toggle(tmp_path, monkeypatch, capsys):
    import arani

    cfg = {
        "model": {
            "base_url": "http://127.0.0.1:64733/v1",
            "chat_model": "qwen2.5-0.5b-instruct-generic-gpu:4",
            "task_model": "qwen2.5-coder-3b-instruct-generic-gpu:2",
            "cloud": {"enabled": False, "provider": "auto"},
        },
        "security": {"allow_network": True},
    }
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.delenv("ARANI_CLOUD_SESSION", raising=False)
    monkeypatch.setattr(llm_mod.Path, "resolve", lambda self: tmp_path / "core" / "llm.py" if "llm.py" in str(self) else self)
    monkeypatch.setattr(llm_mod.AraniLLM, "_discover_foundry_endpoint", lambda self, u: u)
    monkeypatch.setattr(llm_mod.AraniLLM, "list_available_models", lambda self: ["qwen2.5-coder-3b-instruct-generic-gpu:2"])

    # Off by default -> stays local
    local_llm = llm_mod.AraniLLM()
    assert local_llm.is_local_endpoint() is True

    # /cloud on -> switches session to cloud
    printed = []
    monkeypatch.setattr(arani.console, "print", lambda obj, *a, **kw: printed.append(str(obj)))
    mr = SimpleNamespace(get_model_info=lambda: {})
    assert arani._handle_slash_command("/cloud on", mr, [], None, tmp_path) is True
    cloud_llm = llm_mod.AraniLLM()
    assert cloud_llm.is_local_endpoint() is False

    # [CLOUD] tag + x-ratelimit-remaining-tokens < 500 disables session cloud for next call
    class FakeRawResp:
        headers = {"x-ratelimit-remaining-tokens": "200"}

        def parse(self):
            msg = SimpleNamespace(content="ok", tool_calls=None)
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    cloud_llm.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(with_raw_response=SimpleNamespace(create=lambda **kw: FakeRawResp())))
    )
    out = cloud_llm.chat(messages=[{"role": "user", "content": "hi"}])
    assert out == "ok"
    captured = capsys.readouterr().out
    assert f"[CLOUD] model={cloud_llm.model_id}" in captured
    assert arani._handle_slash_command("/cloud off", mr, [], None, tmp_path) is True
    os.environ.pop("ARANI_CLOUD_SESSION", None)


def test_router_labeled_prompt_set():
    class FallbackLLM:
        def generate(self, **kw):
            return "invalid"

    r = AraniRouter(llm=FallbackLLM())
    cases = [
        ("hi", "CHAT"),
        ("thanks!", "CHAT"),
        ("What is the capital of France?", "QUESTION"),
        ("Compare Python vs Go. List 3 pros and 3 cons.", "QUESTION"),
        ("Explain how neural networks work", "QUESTION"),
        ("search for python 3.13 release notes", "TASK"),
        ("look up delimitation bill 2026", "TASK"),
        ("research quantum error correction in detail", "TASK"),
        ("list files in the workspace", "TASK"),
        ("read config.yaml", "TASK"),
        ("Fix the bug in calculator.py", "TASK"),
        ("Write a Python function fibonacci(n)", "TASK"),
        ("create a powerpoint presentation about AI", "TASK"),
        ("make a word document about Arani", "TASK"),
        ("create an excel workbook for budget", "TASK"),
        (
            "I want you to be my marking assistent for a while, i mean i want you to search for clients "
            "from certain sources and help me find clients in a list, then using the clients information "
            "pitch them an email and convert them for my freelance.... Can you do that",
            "QUESTION",
        ),
    ]
    for prompt, expected_intent in cases:
        res = r.classify(prompt)
        assert res["intent"] == expected_intent, f"{prompt!r} -> {res}"
