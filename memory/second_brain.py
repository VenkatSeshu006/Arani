"""Optional Second Brain vault integration for Arani.

Resolves a user-selected notes folder (`root`, `_raw` read-only, `_context`,
`_research`, `projects`, `.agents/skills`), caches `AGENTS.md`/`CLAUDE.md`,
scaffolds starter files without overwriting, and exposes read-only folders
and extra skills cleanly.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

RULES_MAX = 6000
_RULE_FILES = ("AGENTS.md", "CLAUDE.md")

LOCATIONS: tuple[dict[str, Any], ...] = (
    {"key": "root", "label": "Root"},
    {"key": "raw", "label": "Raw evidence", "name": "_raw", "also": (), "role": "raw evidence, unedited: read and cite, never change"},
    {"key": "context", "label": "Context (wiki)", "name": "_context", "also": ("wiki",), "role": "summarised memory and notes; not proof"},
    {"key": "research", "label": "Research", "name": "_research", "also": (), "role": "research write-ups built from context"},
    {"key": "projects", "label": "Projects", "name": "projects", "also": (), "role": "self-contained projects with their own rules"},
    {"key": "agents", "label": "Agents folder", "name": ".agents", "also": (), "role": "agent files; skills/ holds read-only skill guides"},
)
SUB_KEYS = tuple(item["key"] for item in LOCATIONS[1:])
_LOC_BY_KEY = {item["key"]: item for item in LOCATIONS}

_rules_cache: dict[str, tuple[tuple[int, int], str, str]] = {}


def _expand(raw: str | os.PathLike[str] | None, home: str | os.PathLike[str]) -> Path | None:
    s = str(raw or "").strip().strip('"').strip("'")
    if not s:
        return None
    if s == "~" or s.startswith(("~/", "~\\")):
        s = os.path.join(str(home), s[2:] if len(s) > 1 else "")
    p = Path(s)
    return p.resolve(strict=False) if p.is_absolute() else None


def check_location(
    raw: str | os.PathLike[str] | None,
    home: str | os.PathLike[str],
    *,
    must_exist: bool = False,
) -> dict[str, Any]:
    """Validate a vault folder path stays inside `home` (after symlinks) and is not `home` itself."""
    s = str(raw or "").strip()
    if not s:
        return {"ok": False, "why": "empty"}
    target = _expand(s, home)
    if target is None:
        return {"ok": False, "why": "Give a full path inside your home folder."}
    if target.exists() and not target.is_dir():
        return {"ok": False, "why": "That is a file, not a folder."}
    if must_exist and not target.is_dir():
        return {"ok": False, "why": "I cannot find that folder on this computer."}
    real_home = Path(os.path.realpath(home))
    real_target = Path(os.path.realpath(target))
    if real_target == real_home:
        return {"ok": False, "why": "Pick a subfolder, not your whole home folder."}
    try:
        real_target.relative_to(real_home)
    except ValueError:
        return {"ok": False, "why": "The second brain folder must be inside your home folder."}
    return {"ok": True, "dir": str(target)}


def _find_child(parent: Path, names: tuple[str, ...], *, want_dir: bool = True) -> str:
    try:
        entries = {entry.name.lower(): entry for entry in parent.iterdir()}
    except OSError:
        return ""
    for name in names:
        hit = entries.get(name.lower())
        if hit is None:
            continue
        if want_dir and hit.is_dir():
            return str(hit)
        if not want_dir and hit.is_file():
            return str(hit)
    return ""


def detect_locations(root: str | os.PathLike[str]) -> dict[str, str]:
    root_path = Path(root)
    out: dict[str, str] = {}
    for key in SUB_KEYS:
        spec = _LOC_BY_KEY[key]
        names = (spec["name"], *spec.get("also", ()))
        out[key] = _find_child(root_path, names, want_dir=True)
    return out


def resolve_brain(config: str | dict[str, Any] | None, home: str | os.PathLike[str] | None = None) -> dict[str, str] | None:
    """Resolve active second-brain locations from config; returns None when unset or invalid."""
    home_dir = str(home or Path.home())
    if isinstance(config, str):
        cfg = {"root": config}
    elif isinstance(config, dict):
        cfg = config
    else:
        return None
    root_check = check_location(cfg.get("root"), home_dir, must_exist=True)
    if not root_check["ok"]:
        return None
    root = root_check["dir"]
    detected = detect_locations(root)
    resolved: dict[str, str] = {"root": root}
    for key in SUB_KEYS:
        explicit = cfg.get(key)
        if explicit:
            chk = check_location(explicit, home_dir, must_exist=False)
            resolved[key] = chk["dir"] if chk["ok"] else detected[key]
        else:
            resolved[key] = detected[key]
    resolved["skills"] = str(Path(resolved["agents"]) / "skills") if resolved["agents"] else ""
    return resolved


def rules_of(root: str | os.PathLike[str]) -> dict[str, str] | None:
    """Read `AGENTS.md` or `CLAUDE.md` from `root`, cached by `(mtime_ns, size)`."""
    root_path = Path(root)
    for filename in _RULE_FILES:
        fp = root_path / filename
        try:
            st = fp.stat()
            if not fp.is_file():
                continue
        except OSError:
            continue
        stamp = (st.st_mtime_ns, st.st_size)
        cached = _rules_cache.get(str(fp))
        if cached and cached[0] == stamp:
            return {"file": cached[1], "text": cached[2]}
        try:
            text = fp.read_text(encoding="utf-8-sig").strip()
        except OSError:
            continue
        _rules_cache[str(fp)] = (stamp, filename, text)
        return {"file": filename, "text": text}
    return None


def get_read_only_dirs(config: str | dict[str, Any] | None, home: str | os.PathLike[str] | None = None) -> tuple[str, ...]:
    """Return read-only evidence directories (currently `_raw`) for `core.safety`."""
    brain = resolve_brain(config, home=home)
    if not brain or not brain.get("raw"):
        return ()
    return (brain["raw"],)


def discover_brain_skills(config: str | dict[str, Any] | None, home: str | os.PathLike[str] | None = None) -> list[dict[str, str]]:
    """List read-only `SKILL.md` files under `<agents>/skills/`."""
    brain = resolve_brain(config, home=home)
    skills_dir = Path(brain["skills"]) if brain and brain.get("skills") else None
    if not skills_dir or not skills_dir.is_dir():
        return []
    found: list[dict[str, str]] = []
    for child in sorted(skills_dir.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        md = child / "SKILL.md"
        if md.is_file():
            found.append({"slug": child.name, "path": str(md), "readonly": "true"})
    return found


def second_brain_block(
    config: str | dict[str, Any] | None,
    *,
    home: str | os.PathLike[str] | None = None,
    max_chars: int = RULES_MAX,
) -> str:
    """Build a bounded system-prompt block describing the user's second brain."""
    brain = resolve_brain(config, home=home)
    if not brain:
        return ""
    lines: list[str] = []
    for key in SUB_KEYS:
        folder = brain.get(key)
        if folder and Path(folder).is_dir():
            lines.append(f"- {folder}: {_LOC_BY_KEY[key]['role']}")
    header = "\nYour second brain folders:\n"
    while lines and len(header) + len("\n".join(lines)) > max_chars:
        lines.pop()
    layout_text = header + "\n".join(lines) if lines else ""

    rules = rules_of(brain["root"])
    rules_text = ""
    if rules and rules["text"]:
        room = max(0, max_chars - len(layout_text))
        body = rules["text"]
        if len(body) > room:
            body = body[:room].rstrip() + f"\n...(truncated; read {rules['file']} for the rest)"
        rules_text = f"\nRules from {rules['file']}:\n<second-brain-rules>\n{body}\n</second-brain-rules>"

    raw_note = f" Never write, move, or delete anything in {brain['raw']}." if brain.get("raw") else ""
    return (
        f"\nSecond brain: {brain['root']} holds the user's notes and memory.{raw_note}"
        f"{layout_text}{rules_text}"
    )


def create_brain(locations: dict[str, str], home: str | os.PathLike[str]) -> dict[str, Any]:
    """Scaffold a new second brain folder structure without overwriting existing files."""
    checked: dict[str, str] = {}
    for item in LOCATIONS:
        key = item["key"]
        raw = str(locations.get(key) or "").strip()
        if not raw:
            if key == "root":
                return {"ok": False, "why": "Choose a root folder for your second brain."}
            checked[key] = ""
            continue
        chk = check_location(raw, home, must_exist=False)
        if not chk["ok"]:
            return {"ok": False, "why": f"{item['label']}: {chk['why']}"}
        checked[key] = chk["dir"]

    made: list[str] = []
    kept: list[str] = []
    try:
        for key in ("root", *SUB_KEYS):
            folder = checked.get(key)
            if not folder:
                continue
            targets = [Path(folder)]
            if key == "agents":
                targets.append(Path(folder) / "skills")
            for target in targets:
                if not target.exists():
                    target.mkdir(parents=True, exist_ok=True)
                    made.append(str(target))

        root = Path(checked["root"])
        starters: list[tuple[Path, str]] = []
        if not _find_child(root, ("CLAUDE.md",), want_dir=False):
            desc_lines = [
                f"- `{Path(checked[k]).name}/`: {_LOC_BY_KEY[k]['role']}"
                for k in SUB_KEYS
                if checked.get(k)
            ]
            starters.append((root / "AGENTS.md", "# AGENTS.md\n\n" + "\n".join(desc_lines) + "\n"))
        if checked.get("context"):
            ctx = Path(checked["context"])
            starters.append((ctx / "index.md", "# Index\n\nOne line per topic with a link to its note.\n"))
            starters.append((ctx / "source-map.md", "# Source map\n\nTopic -> raw evidence source path.\n"))
        if checked.get("projects"):
            starters.append((Path(checked["projects"]) / "index.md", "# Projects\n\nOne line per project.\n"))

        for fp, content in starters:
            try:
                with fp.open("x", encoding="utf-8") as fh:
                    fh.write(content)
                made.append(str(fp))
            except FileExistsError:
                kept.append(str(fp))
    except OSError as exc:
        return {"ok": False, "why": f"Could not create second brain: {exc}", "made": made}
    return {"ok": True, "locations": checked, "made": made, "kept": kept}


_INDEXABLE_EXTS = frozenset({".md", ".markdown", ".txt", ".csv", ".json"})
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config.yaml"
_DEFAULT_INDEX_DB = REPO_ROOT / "data" / "second_brain_index.db"


def _init_vault_db(conn: Any) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS vault_files (
            path TEXT PRIMARY KEY,
            section TEXT NOT NULL,
            mtime_ns INTEGER NOT NULL,
            size INTEGER NOT NULL,
            readonly INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS vault_chunks USING fts5(
            path,
            section,
            readonly,
            content
        )
        """
    )
    conn.commit()


def index_second_brain(
    config: str | dict[str, Any] | None,
    *,
    home: str | os.PathLike[str] | None = None,
    db_path: str | Path | None = None,
    max_files: int = 200,
) -> dict[str, Any]:
    """Incrementally index `_context`, `_research`, and `_raw` into SQLite FTS5."""
    import sqlite3
    from memory.chunker import SemanticChunker

    brain = resolve_brain(config, home=home)
    if not brain:
        return {"ok": False, "error": "Second brain is not configured or root does not exist.", "indexed": 0, "skipped": 0}

    target_db = Path(db_path or _DEFAULT_INDEX_DB)
    target_db.parent.mkdir(parents=True, exist_ok=True)
    chunker = SemanticChunker(max_tokens=250, max_chars=1500)
    conn = sqlite3.connect(str(target_db))
    indexed = 0
    skipped = 0
    removed = 0
    seen_paths: set[str] = set()
    try:
        _init_vault_db(conn)
        existing = {
            row[0]: (int(row[1]), int(row[2]))
            for row in conn.execute("SELECT path, mtime_ns, size FROM vault_files").fetchall()
        }
        sections = [
            ("context", brain.get("context", ""), 0),
            ("research", brain.get("research", ""), 0),
            ("raw", brain.get("raw", ""), 1),
        ]
        count = 0
        truncated = False
        for section, folder, readonly in sections:
            if not folder or not Path(folder).is_dir():
                continue
            for fp in sorted(Path(folder).rglob("*")):
                if count >= max_files:
                    truncated = True
                    break
                if not fp.is_file() or fp.suffix.lower() not in _INDEXABLE_EXTS or fp.name.startswith("."):
                    continue
                count += 1
                key = str(fp.resolve())
                seen_paths.add(key)
                st = fp.stat()
                stamp = (st.st_mtime_ns, st.st_size)
                if existing.get(key) == stamp:
                    skipped += 1
                    continue
                try:
                    text = fp.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    skipped += 1
                    continue
                conn.execute("DELETE FROM vault_chunks WHERE path = ?", (key,))
                for chunk in chunker.chunk(text, doc_type="document"):
                    conn.execute(
                        "INSERT INTO vault_chunks (path, section, readonly, content) VALUES (?, ?, ?, ?)",
                        (key, section, str(readonly), chunk.content),
                    )
                conn.execute(
                    """
                    INSERT INTO vault_files (path, section, mtime_ns, size, readonly)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(path) DO UPDATE SET
                        section=excluded.section, mtime_ns=excluded.mtime_ns,
                        size=excluded.size, readonly=excluded.readonly
                    """,
                    (key, section, stamp[0], stamp[1], readonly),
                )
                indexed += 1
        if not truncated:
            for stale in set(existing) - seen_paths:
                conn.execute("DELETE FROM vault_chunks WHERE path = ?", (stale,))
                conn.execute("DELETE FROM vault_files WHERE path = ?", (stale,))
                removed += 1
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "indexed": indexed, "skipped": skipped, "removed": removed, "db_path": str(target_db)}


def search_second_brain(
    query: str,
    *,
    db_path: str | Path | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Search indexed Second Brain chunks via SQLite FTS5 BM25."""
    import sqlite3

    clean = " ".join(str(query or "").split())
    target_db = Path(db_path or _DEFAULT_INDEX_DB)
    if not clean or not target_db.is_file():
        return []
    conn = sqlite3.connect(str(target_db))
    try:
        rows = conn.execute(
            """
            SELECT path, section, readonly, snippet(vault_chunks, 3, '[', ']', '...', 24)
            FROM vault_chunks
            WHERE vault_chunks MATCH ?
            ORDER BY bm25(vault_chunks)
            LIMIT ?
            """,
            (clean, max(1, min(int(limit), 50))),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    return [
        {"path": r[0], "section": r[1], "readonly": r[2] == "1", "snippet": r[3]}
        for r in rows
    ]
