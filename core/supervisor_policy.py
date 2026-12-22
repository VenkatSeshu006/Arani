"""Deterministic approval boundaries for supervised task plans."""

import re
from typing import Any

from core.workflow_evidence import user_requested_arani_upgrade


_APPROVAL_RULES = (
    (
        "destructive_or_deletion",
        re.compile(
            r"\b(delete|remove|erase|wipe|destroy|drop|truncate|overwrite|purge)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "external_side_effect_or_deployment",
        re.compile(
            r"\b(deploy|publish|push|send|submit|post|purchase|pay|transfer|"
            r"email|upload|execute remotely)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "installation",
        re.compile(
            r"\b(install|uninstall|upgrade|update)\b.{0,50}"
            r"\b(packages?|plugins?|dependenc(?:y|ies)|software|libraries|library|systems?)\b|"
            r"\b(packages?|plugins?|dependenc(?:y|ies)|software|libraries|library|systems?)\b.{0,50}"
            r"\b(install|uninstall|upgrade)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "credential_or_security_change",
        re.compile(
            r"\b(rotate|revoke|grant|set|change|update|configure|disable|"
            r"enable|reset|expose)\b.{0,60}"
            r"\b(credentials?|secrets?|tokens?|passwords?|api keys?|roles?|"
            r"permissions?|rbac|firewalls?|security policies)\b|"
            r"\b(credentials?|secrets?|tokens?|passwords?|api keys?|roles?|"
            r"permissions?|rbac|firewalls?|security policies)\b.{0,60}"
            r"\b(rotate|revoke|grant|set|change|update|configure|disable|"
            r"enable|reset|expose)\b",
            re.IGNORECASE,
        ),
    ),
)


def classify_plan_risks(task: str, plan: Any) -> list[dict[str, Any]]:
    """Return user-approval requirements found in planned actions and stated risks."""
    plan_data = plan.model_dump() if hasattr(plan, "model_dump") else plan
    if not isinstance(plan_data, dict):
        raise TypeError("Plan must be a mapping or expose model_dump().")

    approval_items: list[dict[str, Any]] = []
    seen: set[tuple[str, int | None]] = set()
    steps = plan_data.get("steps", [])
    for step in steps:
        if not isinstance(step, dict):
            step = step.model_dump() if hasattr(step, "model_dump") else {}
        if not isinstance(step, dict):
            continue
        step_number = step.get("step_number")
        description = str(step.get("description", ""))
        action = str(step.get("action", ""))
        if action.strip().lower() == "unsupported":
            continue
        for category, pattern in _APPROVAL_RULES:
            if pattern.search(description):
                key = (category, step_number if isinstance(step_number, int) else None)
                if key not in seen:
                    approval_items.append({
                        "category": category,
                        "step_number": step_number,
                        "action": action,
                        "description": description,
                    })
                    seen.add(key)

    for risk in plan_data.get("risks", []):
        risk_text = str(risk)
        for category, pattern in _APPROVAL_RULES:
            if pattern.search(risk_text):
                key = (category, None)
                if key not in seen:
                    approval_items.append({
                        "category": category,
                        "step_number": None,
                        "action": "plan_risk",
                        "description": risk_text,
                    })
                    seen.add(key)

    if user_requested_arani_upgrade(task):
        key = ("arani_self_modification", None)
        if key not in seen:
            approval_items.append({
                "category": "arani_self_modification",
                "step_number": None,
                "action": "arani_source_change",
                "description": "The user request explicitly modifies Arani itself.",
            })

    return approval_items
