"""Out-of-repo per-file / N-step shadow checkpoint manager for /rollback."""

import hashlib
import json
import tempfile
from threading import RLock
from functools import wraps
from datetime import datetime, timezone
from pathlib import Path


_lock = RLock()


def _serialized(method):
    @wraps(method)
    def call(*args, **kwargs):
        with _lock:
            return method(*args, **kwargs)
    return call


def _replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(data)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class CheckpointManager:
    """Stores per-file snapshots in .arani_checkpoints/ without touching .git."""

    def __init__(self, store_dir: str | Path):
        self.store_dir = Path(store_dir)
        self.blobs_dir = self.store_dir / "blobs"
        self.index_path = self.store_dir / "index.json"

    def _load_index(self) -> list[dict]:
        if not self.index_path.exists():
            return []
        try:
            return json.loads(self.index_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError("Checkpoint index is damaged. No changes made.") from exc

    def _save_index(self, entries: list[dict]) -> None:
        self.store_dir.mkdir(parents=True, exist_ok=True)
        _replace(self.index_path, json.dumps(entries, indent=2).encode())

    @_serialized
    def snapshot(self, file_path: str | Path, reason: str = "edit", *, expected_after=None, moved_from=None) -> dict | None:
        """Snapshot current file contents before modification. Returns entry or None if new file."""
        target = Path(file_path).resolve()
        if not target.is_relative_to(self.store_dir.resolve().parent) or target.is_relative_to(self.store_dir.resolve()):
            raise ValueError("Checkpoint target must be a workspace file.")
        if moved_from is not None:
            source = Path(moved_from).resolve()
            if (source == target or not source.is_relative_to(self.store_dir.resolve().parent)
                    or source.is_relative_to(self.store_dir.resolve())):
                raise ValueError("Invalid move source.")
        existed = target.is_file()
        blob_hash = None
        if existed:
            raw = target.read_bytes()
            blob_hash = hashlib.sha256(raw).hexdigest()
            self.blobs_dir.mkdir(parents=True, exist_ok=True)
            blob_file = self.blobs_dir / blob_hash
            if not blob_file.exists():
                _replace(blob_file, raw)

        entries = self._load_index()
        entry = {
            "id": (entries[-1]["id"] if entries else 0) + 1,
            "expected_after": expected_after,
            "moved_from": str(source) if moved_from is not None else None,
            "path": str(target),
            "existed": existed,
            "blob": blob_hash,
            "reason": reason,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        entries.append(entry)
        # Keep bounded history
        self._save_index(entries[-100:])
        return entry

    def list_checkpoints(self, limit: int = 20) -> list[dict]:
        return self._load_index()[-limit:]

    @_serialized
    def rollback(self, steps: int = 1, target_file: str | Path | None = None) -> list[dict]:
        """Restore the last `steps` checkpoints (optionally filtered to `target_file`)."""
        entries = self._load_index()
        if not entries:
            return []

        root = self.store_dir.resolve().parent
        resolved_filter = (root / target_file).resolve() if target_file else None
        restored: list[dict] = []
        remaining: list[dict] = list(entries)

        for entry in reversed(entries):
            if len(restored) >= max(1, int(steps)):
                break
            if resolved_filter and Path(entry["path"]) != resolved_filter:
                continue
            target = Path(entry["path"])
            if target.resolve() != target or not target.is_relative_to(root) or target.is_relative_to(self.store_dir.resolve()):
                raise ValueError("Checkpoint path has changed or left the workspace.")
            expected = entry.get("expected_after")
            if expected and (not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != expected):
                raise ValueError(f"Rollback stopped because {target.name} changed after the edit.")
            origin = Path(entry["moved_from"]) if entry.get("moved_from") else None
            if origin and (not expected or origin.exists() or origin.is_symlink() or origin.resolve() != origin
                           or not origin.is_relative_to(root) or origin.is_relative_to(self.store_dir.resolve())):
                raise ValueError("Original location is occupied or unsafe.")
            if entry["existed"]:
                blob_file = self.blobs_dir / entry["blob"]
                if not blob_file.is_file() or not blob_file.resolve().is_relative_to(self.blobs_dir.resolve()):
                    raise ValueError("Checkpoint content is missing.")
                raw = blob_file.read_bytes()
                if hashlib.sha256(raw).hexdigest() != entry["blob"]:
                    raise ValueError("Checkpoint content is damaged.")
            if origin:
                origin.parent.mkdir(parents=True, exist_ok=True)
                with origin.open("xb") as f:
                    f.write(target.read_bytes())
            if entry["existed"]:
                target.parent.mkdir(parents=True, exist_ok=True)
                _replace(target, raw)
            elif target.exists():
                if not expected:
                    raise ValueError("Cannot verify this legacy creation checkpoint. File kept.")
                target.unlink()
            restored.append(entry)
            remaining.remove(entry)
            self._save_index(remaining)
        return restored
