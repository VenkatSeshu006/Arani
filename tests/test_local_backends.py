"""Unit tests for multi-backend local OpenAI-compatible auto-discovery."""

from __future__ import annotations

import subprocess

import core.llm as llm_mod
from core.llm import AraniLLM


def _reset_cache() -> None:
    AraniLLM._endpoint_cache = None


def test_discover_local_backends_reports_all_well_known(monkeypatch):
    monkeypatch.setattr(
        AraniLLM,
        "_probe_openai_endpoint",
        classmethod(lambda cls, url, timeout=0.5: url == "http://127.0.0.1:11434/v1"),
    )
    rows = AraniLLM.discover_local_backends()
    by_name = {r["backend"]: r for r in rows}
    assert set(by_name) == {"foundry", "lmstudio", "ollama", "llamacpp", "vllm"}
    assert by_name["ollama"]["online"] is True
    assert by_name["lmstudio"]["online"] is False
    assert by_name["llamacpp"]["online"] is False
    assert by_name["vllm"]["online"] is False


def test_discover_endpoint_falls_back_to_ollama_when_foundry_down(monkeypatch):
    _reset_cache()
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: (_ for _ in ()).throw(FileNotFoundError("foundry")),
    )
    monkeypatch.setattr(
        AraniLLM,
        "_probe_openai_endpoint",
        classmethod(lambda cls, url, timeout=0.5: url == "http://127.0.0.1:11434/v1"),
    )
    endpoint = AraniLLM._discover_foundry_endpoint("http://127.0.0.1:1234/v1")
    assert endpoint == "http://127.0.0.1:11434/v1"


def test_discover_endpoint_prefers_live_configured_vllm(monkeypatch):
    _reset_cache()
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: (_ for _ in ()).throw(FileNotFoundError("foundry")),
    )
    monkeypatch.setattr(
        AraniLLM,
        "_probe_openai_endpoint",
        classmethod(lambda cls, url, timeout=0.5: url in {"http://127.0.0.1:8000/v1", "http://127.0.0.1:11434/v1"}),
    )
    endpoint = AraniLLM._discover_foundry_endpoint("http://127.0.0.1:8000/v1")
    assert endpoint == "http://127.0.0.1:8000/v1"


def test_discover_endpoint_returns_configured_fallback_when_none_online(monkeypatch):
    _reset_cache()
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: (_ for _ in ()).throw(FileNotFoundError("foundry")),
    )
    monkeypatch.setattr(
        AraniLLM,
        "_probe_openai_endpoint",
        classmethod(lambda cls, url, timeout=0.5: False),
    )
    endpoint = AraniLLM._discover_foundry_endpoint("http://127.0.0.1:8080/v1")
    assert endpoint == "http://127.0.0.1:8080/v1"
