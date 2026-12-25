"""Lockfile reader (`uv.lock`) and strict advisory-exception policy validator.

Uses Python stdlib `tomllib` (zero external deps). Adapted from OpenJarvis (Apache-2.0).
"""

from __future__ import annotations

import datetime as dt
import json
import re
import tomllib
from pathlib import Path
from typing import Any

LOCKFILES = frozenset({"uv.lock"})
MAX_EXCEPTION_DAYS = 90


class AuditError(ValueError):
    """Raised when a lockfile or advisory exception policy is invalid."""


def read_policy(path: str | Path, *, today: dt.date | None = None) -> list[dict[str, Any]]:
    now_date = today or dt.datetime.now(dt.timezone.utc).date()
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise AuditError("Invalid exception policy schema (expected schema: 1).")
    entries = data.get("exceptions")
    if not isinstance(entries, list):
        raise AuditError("Policy must contain an 'exceptions' list.")
    seen: set[tuple[str, str, str, str]] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise AuditError("Each exception must be an object.")
        scope = entry.get("lockfile")
        name = entry.get("package")
        version = entry.get("version")
        advisories = entry.get("advisories")
        reason = entry.get("reason")
        upstream = entry.get("upstream")
        if scope not in LOCKFILES or not isinstance(name, str) or not name.strip():
            raise AuditError("Exception must name a supported lockfile and package.")
        if not isinstance(version, str) or not re.fullmatch(r"[0-9][A-Za-z0-9.+_-]*", version):
            raise AuditError("Exception version must be exact.")
        if (
            not isinstance(advisories, list)
            or not advisories
            or not all(isinstance(i, str) and re.fullmatch(r"(?:GHSA|CVE|PYSEC)-[A-Za-z0-9-]+", i) for i in advisories)
        ):
            raise AuditError("Exception must list exact advisory IDs.")
        if not isinstance(reason, str) or len(reason.strip()) < 30:
            raise AuditError("Exception requires a substantive reason (>= 30 chars).")
        if not isinstance(upstream, str) or not upstream.startswith("https://"):
            raise AuditError("Exception requires an HTTPS upstream reference.")
        try:
            expires = dt.date.fromisoformat(str(entry.get("expires") or ""))
        except ValueError as exc:
            raise AuditError("Exception requires an ISO expiry date.") from exc
        if expires <= now_date or expires > now_date + dt.timedelta(days=MAX_EXCEPTION_DAYS):
            raise AuditError(f"Exception expired or exceeds {MAX_EXCEPTION_DAYS} days: {name} {version}")
        for adv in advisories:
            key = (scope, name, version, adv)
            if key in seen:
                raise AuditError(f"Duplicate advisory exception: {key}")
            seen.add(key)
    return entries


def read_uv_lock_packages(path: str | Path) -> list[dict[str, str]]:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    pkgs = data.get("package")
    if not isinstance(pkgs, list) or not pkgs:
        raise AuditError("Lockfile contains no packages.")
    out: dict[tuple[str, str], dict[str, str]] = {}
    for item in pkgs:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        version = str(item.get("version") or "").strip()
        if name and version:
            out[(name, version)] = {"name": name, "version": version}
    return sorted(out.values(), key=lambda p: (p["name"].lower(), p["version"]))
