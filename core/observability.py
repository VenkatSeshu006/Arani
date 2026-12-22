"""LangSmith observability & tracing helpers for Arani (local-first, opt-in)."""

from __future__ import annotations

from functools import wraps
import os
from pathlib import Path
from typing import Any, Callable

import yaml

try:
    from langsmith import traceable as _ls_traceable
    import langsmith
    LANGSMITH_AVAILABLE = True
except Exception:  # pragma: no cover - optional runtime fallback
    _ls_traceable = None
    langsmith = None
    LANGSMITH_AVAILABLE = False


def load_observability_config(arani_root: Path | None = None) -> dict[str, Any]:
    root = arani_root or Path(__file__).resolve().parents[1]
    cfg_path = root / "config.yaml"
    if not cfg_path.is_file():
        return {"enabled": False, "project": "arani", "endpoint": "https://api.smith.langchain.com"}
    try:
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {"enabled": False, "project": "arani", "endpoint": "https://api.smith.langchain.com"}
    obs = data.get("observability") or {}
    langsmith_cfg = obs.get("langsmith") if isinstance(obs, dict) else {}
    if not isinstance(langsmith_cfg, dict):
        langsmith_cfg = {}
    return {
        "enabled": bool(langsmith_cfg.get("enabled", False)),
        "project": str(langsmith_cfg.get("project") or "arani"),
        "endpoint": str(langsmith_cfg.get("endpoint") or "https://api.smith.langchain.com"),
    }


def configure_langsmith(arani_root: Path | None = None) -> dict[str, Any]:
    """Apply config.yaml observability settings to LangSmith env vars without forcing network calls."""
    cfg = load_observability_config(arani_root)
    if cfg["enabled"] and LANGSMITH_AVAILABLE and os.environ.get("LANGSMITH_API_KEY"):
        os.environ.setdefault("LANGSMITH_TRACING", "true")
        os.environ.setdefault("LANGSMITH_PROJECT", cfg["project"])
        os.environ.setdefault("LANGSMITH_ENDPOINT", cfg["endpoint"])
    else:
        os.environ.setdefault("LANGSMITH_TRACING", "false")
    return get_observability_status(arani_root)


def get_observability_status(arani_root: Path | None = None) -> dict[str, Any]:
    cfg = load_observability_config(arani_root)
    has_key = bool(os.environ.get("LANGSMITH_API_KEY"))
    tracing_env = os.environ.get("LANGSMITH_TRACING", "false").lower() == "true"
    return {
        "langsmith_installed": LANGSMITH_AVAILABLE,
        "langsmith_version": getattr(langsmith, "__version__", None) if LANGSMITH_AVAILABLE else None,
        "configured_enabled": cfg["enabled"],
        "tracing_active": bool(LANGSMITH_AVAILABLE and cfg["enabled"] and has_key and tracing_env),
        "project": cfg["project"],
        "api_key_present": has_key,
    }


def trace_run(name: str, run_type: str = "chain") -> Callable:
    """Wrap a function with LangSmith @traceable when enabled, otherwise zero-overhead pass-through."""
    def decorator(fn: Callable) -> Callable:
        if not LANGSMITH_AVAILABLE or _ls_traceable is None:
            return fn
        traced = _ls_traceable(name=name, run_type=run_type)(fn)

        @wraps(fn)
        def wrapper(*args, **kwargs):
            if os.environ.get("LANGSMITH_TRACING", "false").lower() == "true":
                return traced(*args, **kwargs)
            return fn(*args, **kwargs)

        return wrapper

    return decorator
