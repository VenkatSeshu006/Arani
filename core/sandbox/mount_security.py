"""Container bind-mount allowlist and sensitive-file blocker (adapted from OpenJarvis, Apache-2.0)."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

DEFAULT_BLOCKED_PATTERNS: tuple[str, ...] = (
    ".ssh", ".gnupg", ".env", "credentials", "id_rsa", "id_ed25519",
    ".aws", ".config/gcloud", "*.pem", "*.key", "*.p12", "*.pfx",
    ".git/config", "shadow", "passwd", "token", "secret",
    ".docker/config.json", ".kube/config", ".npmrc", ".pypirc",
)


@dataclass(slots=True)
class AllowedRoot:
    path: str
    read_only: bool = True


@dataclass(slots=True)
class MountAllowlist:
    roots: list[AllowedRoot] = field(default_factory=list)
    blocked_patterns: list[str] = field(default_factory=lambda: list(DEFAULT_BLOCKED_PATTERNS))


def _is_blocked(mount_path: str | Path, patterns: Iterable[str]) -> bool:
    resolved = Path(mount_path).resolve(strict=False)
    name = resolved.name.lower()
    parts = [p.lower() for p in resolved.parts]
    joined = str(resolved).replace("\\", "/").lower()
    for pat in patterns:
        p = pat.lower()
        if "/" in p and p in joined:
            return True
        if fnmatch.fnmatch(name, p) or any(fnmatch.fnmatch(part, p) for part in parts):
            return True
    return False


def validate_mount(
    mount_path: str | Path,
    allowlist: MountAllowlist | None = None,
    *,
    read_only: bool = True,
) -> tuple[bool, str]:
    """Return `(allowed, reason)` for a proposed container bind mount."""
    cfg = allowlist or MountAllowlist()
    if _is_blocked(mount_path, cfg.blocked_patterns):
        return False, f"Mount path '{mount_path}' matches a blocked sensitive pattern."
    if not cfg.roots:
        return True, ""
    resolved = Path(mount_path).resolve(strict=False)
    for root in cfg.roots:
        root_path = Path(root.path).resolve(strict=False)
        try:
            resolved.relative_to(root_path)
        except ValueError:
            continue
        if root.read_only and not read_only:
            return False, f"Root '{root.path}' permits read-only mounts only."
        return True, ""
    return False, f"Mount path '{mount_path}' is outside allowed sandbox roots."
