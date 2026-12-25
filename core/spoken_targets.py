"""Spoken control disambiguation and stale-choice verification (adapted from Jiwa, MIT)."""

from __future__ import annotations

import re
from typing import Any, Sequence

_SAFE_ALIASES: dict[str, str] = {
    "konnect": "connect",
    "konekt": "connect",
    "conekt": "connect",
    "con nect": "connect",
    "dis connect": "disconnect",
    "setting": "settings",
}


class ControlChoiceError(ValueError):
    def __init__(self, message: str, code: str, choices: list[dict[str, str]] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.choices = choices or []


def _norm_label(text: str | None) -> str:
    return " ".join(str(text or "").strip().lower().split())


def verify_choices(items: Sequence[dict[str, Any]], choices: list[dict[str, str]] | None) -> None:
    """Ensure the offered control set has not changed between turns."""
    if choices is None or not items:
        return
    win = items[0].get("target", {}).get("window")
    ids = {c.get("target", {}).get("control", {}).get("id") for c in items}
    if (
        not win
        or not isinstance(choices, list)
        or len(choices) != len(items)
        or len(ids) != len(items)
        or not all(c.get("target", {}).get("window") == win for c in items)
        or not all(ch.get("window") == win and ch.get("id") in ids for ch in choices)
    ):
        raise ControlChoiceError(
            "The available controls changed. Please name the control again.",
            "STALE_CONTROL_CHOICES",
        )


def _details(label: str, role: str | None = None) -> tuple[str, str, str | None]:
    full = _norm_label(label)
    m = re.fullmatch(r"(.+?)\s+(button|tab|link|field|switch|checkbox|radio|menuitem)", full)
    resolved_role = role or (m.group(2) if m else None)
    name = m.group(1) if m else full
    return name, full, resolved_role


def choose_control(
    items: Sequence[dict[str, Any]],
    position: str | None = None,
    choices: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    verify_choices(items, choices)
    if len(items) <= 1:
        return items[0]
    if position in {"left", "right", "top", "bottom"}:
        horizontal = position in {"left", "right"}
        axis = "x" if horizontal else "y"
        edge = "left" if horizontal else "top"
        span = "w" if horizontal else "h"
        reverse = position in {"right", "bottom"}
        ordered = sorted(items, key=lambda c: c[axis], reverse=reverse)
        first, others = ordered[0], ordered[1:]
        separated = all(
            (o[edge] + o[span] <= first[edge]) if reverse else (first[edge] + first[span] <= o[edge])
            for o in others
        )
        if separated:
            return first
    offered = [
        {"window": c["target"]["window"], "id": c["target"]["control"]["id"]}
        for c in items
        if c.get("target", {}).get("window") and c.get("target", {}).get("control", {}).get("id")
    ]
    raise ControlChoiceError(
        "Multiple controls have that name. Say left, right, top, or bottom.",
        "AMBIGUOUS_CONTROL",
        choices=offered,
    )


def spoken_control(
    items: Sequence[dict[str, Any]],
    label: str,
    *,
    role: str | None = None,
    position: str | None = None,
    choices: list[dict[str, str]] | None = None,
) -> dict[str, Any] | None:
    """Match a named control with exact role/label rules and safe positional disambiguation."""
    name, full, want_role = _details(label, role)
    if not full:
        return None
    exact = [
        c
        for c in items
        if (
            (_norm_label(c.get("name")) == full and (not role or role == c.get("role")))
            or (want_role == c.get("role") and _norm_label(c.get("name")) in {name, f"{name} {want_role}"})
        )
    ]
    if len(exact) > 1 and not want_role and any(c.get("role") != "field" for c in exact):
        exact = [c for c in exact if c.get("role") != "field"]
    if exact:
        return choose_control(exact, position=position, choices=choices)

    canonical = _SAFE_ALIASES.get(name)
    if not canonical:
        return None
    matches = [
        c
        for c in items
        if c.get("role") in {"button", "menuitem", "link"}
        and (not want_role or want_role == c.get("role"))
        and _norm_label(c.get("name")) == canonical
    ]
    return choose_control(matches, position=position, choices=choices) if matches else None
