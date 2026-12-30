"""
Tiered local model router for Arani.

Selects and manages warm local model clients across:
- CHAT / QUESTION / router: fast lightweight local model (`chat_model` / `roles.router`)
- TASK / specialist roles: capable task execution model (`task_model` / `roles.*`)
- Semantic embeddings: `embedding_model`
"""

from __future__ import annotations

from enum import Enum
import os
import re
from typing import Any, Optional


class RequestType(Enum):
    """Types of user requests."""

    CHAT = "chat"
    QUESTION = "question"
    TASK = "task"
    UNCLEAR = "unclear"


class ModelRouter:
    """Routes requests and specialist roles to the best local model tier."""

    def __init__(self, config: dict | None = None):
        cfg = config or {}
        self.full_config = cfg
        self.config = cfg.get("model", {}) if isinstance(cfg, dict) else {}
        switching_cfg = self.config.get("model_switching", {})
        if not isinstance(switching_cfg, dict):
            switching_cfg = {}

        self.switching_enabled = bool(switching_cfg.get("enabled", False))
        self.auto_load_task_model = bool(switching_cfg.get("auto_load_task_model", True))
        self.preload_on_startup = bool(switching_cfg.get("preload_on_startup", False))

        default_name = self.config.get("name", "qwen2.5-coder-3b-instruct-generic-gpu:2")
        self.chat_model = self.config.get("chat_model", default_name) or default_name
        self.task_model = self.config.get("task_model", default_name) or default_name
        self.embedding_model = self.config.get("embedding_model", "")
        self.roles = self.config.get("roles", {}) if isinstance(self.config.get("roles"), dict) else {}
        routing_cfg = self.config.get("routing", {})
        self.adaptive_enabled = bool(routing_cfg.get("adaptive_enabled", False)) if isinstance(routing_cfg, dict) else False
        self.small_task_max_chars = max(80, min(int(routing_cfg.get("small_task_max_chars", 240)), 2000)) if isinstance(routing_cfg, dict) else 240
        self.last_route: dict[str, Any] = {}
        self._small_outcomes = {}

        self.current_model = self.chat_model if self.switching_enabled else default_name
        self.pending_model_switch: Optional[str] = None
        self._client_cache: dict[str, Any] = {}
        self._route_history: list[dict[str, str]] = []
        from core.model_limits import ModelLimits
        self.limits = ModelLimits()

    def record_model_error(self, model: str, error: Any) -> dict[str, Any] | None:
        """Record a cooldown for a model when a quota/rate/auth/missing/down error occurs."""
        from core.model_limits import limit_from

        info = limit_from(error)
        if info and model:
            self.limits.mark(model, info["until"], kind=info["kind"])
        return info

    def is_model_available(self, model: str) -> bool:
        """Return False if a model is currently in cooldown."""
        return not (model and self.limits.is_limited(model))

    def classify_task_complexity(self, task: str) -> dict[str, Any]:
        """Conservative deterministic complexity profile; never routes risky work down-tier."""
        text = str(task or "").strip()
        lower = text.lower()
        signals = {
            "short": len(text) <= self.small_task_max_chars,
            "multi_step": bool(re.search(r"\b(?:then|after that|afterwards|finally|independently|and (?:also )?(?:analy[sz]e|check|verify|calculate|summari[sz]e|translate|rewrite|explain|open|run|save|create|export)|workflow|multiple|several|step\s+\d+)\b|[;\n]", lower)),
            "code": bool(re.search(r"\b(?:code|python|script|debug|fix|refactor|test|pytest|implement|function|class)\b", lower)),
            "external_effect": bool(re.search(r"\b(?:send|email|post|publish|delete|remove|deploy|install|purchase|transfer|move|rename|overwrite|execute|schedule|upload|pay|click|submit|download|launch|share|sign|log in)\b", lower)),
            "research": bool(re.search(r"\b(?:research|compare|latest|current|sources|web|internet)\b", lower)),
            "artifact": bool(re.search(r"\b(?:create|generate|write|save|build)\b.{0,50}\b(?:document|presentation|spreadsheet|report|file|app|project)\b", lower)),
        }
        text_only = re.match(r"^(?:(?:please|can you|could you|would you)\s+)*(summari[sz]e|rephrase|rewrite|translate|proofread|shorten)\b", lower)
        workspace = re.search(r"\b(?:files?|folders?|repository|project|workspace|plan|slides?|presentation|documents?|spreadsheet|report|pdf|pptx?|xlsx|docx|csv)\b|https?://|\w+\.\w{1,6}\b", lower)
        low_risk = bool(text_only and not workspace) and signals["short"] and not any(signals[key] for key in ("multi_step", "code", "external_effect", "research", "artifact"))
        return {"operation": text_only[1].replace("summarise", "summarize") if text_only else None,
                "signals": signals, "low_risk": low_risk, "score": sum(bool(value) for value in signals.values())}

    def record_task_outcome(self, task, model, status):
        """Only count model runs, never denials, tool-only successes or user cancellations."""
        if (not self.adaptive_enabled or model != self.chat_model or model == self.task_model
                or status not in {"completed", "failed", "incomplete"}):
            return
        profile = self.classify_task_complexity(task)
        if not profile["low_risk"]:
            return
        key = profile["operation"]
        recent = self._small_outcomes.setdefault(key, [])
        recent.append(status == "completed")
        del recent[:-5]

    HEAVY_TASK_FEATURES = frozenset({
        "coding",
        "files",
        "document_generation",
        "desktop_automation",
        "advanced_desktop",
        "web_automation",
        "web_research_deep",
        "plugins",
        "skills",
    })

    def select_model(
        self,
        request_type: RequestType,
        task: str | None = None,
        *,
        feature: str | None = None,
        require_heavy_feature: bool = False,
    ) -> str:
        """Select a configured tier, optionally routing simple low-risk tasks down-tier."""
        self.last_route = {"request_type": request_type.value, "adaptive": False, "reason": "configured default"}
        if self.switching_enabled and request_type == RequestType.TASK and self.adaptive_enabled and task:
            profile = self.classify_task_complexity(task)
            if profile["low_risk"]:
                recent = self._small_outcomes.get(profile["operation"], [])
                from core.budget import free_memory_gib
                available = free_memory_gib() if recent.count(False) >= 2 else None
                pressure = available is not None and available < 1 and self.current_model == self.chat_model
                if recent.count(False) >= 2 and not pressure:
                    # Age out one observation per fallback so a tier can recover.
                    recent.pop(0)
                    self.last_route = {"request_type": request_type.value, "adaptive": True,
                                       "reason": "recent small-model failures", **profile}
                    self.pending_model_switch = self.task_model
                    self._record("escalate_after_failures", request_type.value, self.task_model)
                    return self.task_model
                self.last_route = {"request_type": request_type.value, "adaptive": True,
                                   "reason": "low memory, retain warm small model" if pressure else "short, single-step, low-risk task", **profile}
                self.current_model = self.chat_model
                self.pending_model_switch = None
                self._record("adaptive_small_task", request_type.value, self.current_model)
                return self.current_model
            self.last_route = {"request_type": request_type.value, "adaptive": True,
                               "reason": "task requires full task tier", **profile}
        if not self.switching_enabled:
            default_model = self.config.get("name", self.task_model)
            self.current_model = default_model
            return default_model

        if request_type in (RequestType.CHAT, RequestType.QUESTION):
            self.current_model = self.chat_model
            self._record("select", request_type.value, self.chat_model)
            return self.chat_model

        if request_type == RequestType.TASK:
            needs_heavy = self.auto_load_task_model and (
                not require_heavy_feature
                or str(feature or "").lower() in self.HEAVY_TASK_FEATURES
            )
            if not needs_heavy:
                self.current_model = self.chat_model
                self.pending_model_switch = None
                self.last_route = {
                    "request_type": request_type.value,
                    "adaptive": False,
                    "reason": "no heavy task feature detected; retain warm chat model",
                }
                self._record("keep_chat_model", request_type.value, self.chat_model)
                return self.chat_model
            # Keep chat model active until execution confirms switching to heavy task model.
            self.pending_model_switch = self.task_model
            self._record("prepare_task", request_type.value, self.chat_model)
            return self.chat_model

        self.current_model = self.chat_model
        self._record("select", request_type.value, self.chat_model)
        return self.chat_model

    def confirm_task_switch(self) -> Optional[str]:
        """Confirm switching to the task model when execution begins."""
        if self.pending_model_switch:
            self.current_model = self.pending_model_switch
            model = self.pending_model_switch
            self.pending_model_switch = None
            self._record("confirm_task", "task", model)
            return model
        return None

    def resolve_role_model(self, role: str | None = None, request_type: RequestType | None = None) -> str:
        """Resolve explicit role override, else fast chat or heavy task tier."""
        role_key = (role or "").strip().lower()
        if role_key and isinstance(self.roles, dict):
            configured = str(self.roles.get(role_key, "") or "").strip()
            if configured:
                return configured

        if not self.switching_enabled:
            return self.config.get("name", self.task_model)

        if request_type in (RequestType.CHAT, RequestType.QUESTION, RequestType.UNCLEAR):
            return self.chat_model
        if role_key in {"router", "chat", "summarizer"}:
            return self.chat_model
        return self.task_model

    def get_client(
        self,
        *,
        request_type: RequestType | None = None,
        role: str | None = None,
        model_override: str | None = None,
        llm_cls=None,
    ):
        """Return a cached AraniLLM client tuned to the selected model tier."""
        if llm_cls is None:
            from core.llm import AraniLLM
            llm_cls = AraniLLM

        model_pattern = str(model_override or self.resolve_role_model(role=role, request_type=request_type))
        cloud_mode = os.environ.get("ARANI_CLOUD_SESSION", "")
        cache_key = f"{cloud_mode}:{role or ''}:{model_pattern}:{id(llm_cls)}"
        if cache_key in self._client_cache:
            return self._client_cache[cache_key]

        try:
            client = llm_cls(role=role, model_override=model_pattern)
        except TypeError:
            # Support test doubles whose constructor takes no arguments.
            client = llm_cls()
        self._client_cache[cache_key] = client
        return client

    def clear_cache(self) -> None:
        self._client_cache.clear()

    def _record(self, action: str, intent: str, model: str) -> None:
        self._route_history.append({"action": action, "intent": intent, "model": model})
        if len(self._route_history) > 50:
            self._route_history = self._route_history[-50:]

    def get_model_info(self) -> dict:
        """Get current router configuration and switching telemetry."""
        return {
            "current_model": self.current_model,
            "chat_model": self.chat_model,
            "task_model": self.task_model,
            "embedding_model": self.embedding_model,
            "switching_enabled": self.switching_enabled,
            "auto_load_task_model": self.auto_load_task_model,
            "pending_switch": self.pending_model_switch,
            "roles": dict(self.roles),
            "cached_clients": list(self._client_cache.keys()),
            "adaptive_routing_enabled": self.adaptive_enabled,
            "last_route": dict(self.last_route),
            "recent_routes": list(self._route_history[-10:]),
        }
