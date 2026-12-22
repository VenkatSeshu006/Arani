"""Out-of-repo per-file / N-step shadow checkpoint manager for /rollback."""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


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
        except Exception:
            return []

    def _save_index(self, entries: list[dict]) -> None:
        self.store_dir.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    def snapshot(self, file_path: str | Path, reason: str = "edit") -> dict | None:
        """Snapshot current file contents before modification. Returns entry or None if new file."""
        target = Path(file_path).resolve()
        existed = target.is_file()
        blob_hash = None
        if existed:
            raw = target.read_bytes()
            blob_hash = hashlib.sha256(raw).hexdigest()
            self.blobs_dir.mkdir(parents=True, exist_ok=True)
            blob_file = self.blobs_dir / blob_hash
            if not blob_file.exists():
                blob_file.write_bytes(raw)

        entry = {
            "id": len(self._load_index()) + 1,
            "path": str(target),
            "existed": existed,
            "blob": blob_hash,
            "reason": reason,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        entries = self._load_index()
        entries.append(entry)
        # Keep bounded history
        self._save_index(entries[-100:])
        return entry

    def list_checkpoints(self, limit: int = 20) -> list[dict]:
        return self._load_index()[-limit:]

    def rollback(self, steps: int = 1, target_file: str | Path | None = None) -> list[dict]:
        """Restore the last `steps` checkpoints (optionally filtered to `target_file`)."""
        entries = self._load_index()
        if not entries:
            return []

        resolved_filter = str(Path(target_file).resolve()) if target_file else None
        restored: list[dict] = []
        remaining: list[dict] = list(entries)

        for entry in reversed(entries):
            if len(restored) >= max(1, int(steps)):
                break
            if resolved_filter and entry["path"] != resolved_filter:
                continue
            target = Path(entry["path"])
            if entry["existed"] and entry["blob"]:
                blob_file = self.blobs_dir / entry["blob"]
                if blob_file.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(blob_file.read_bytes())
                    restored.append(entry)
            elif not entry["existed"] and target.exists():
                target.unlink()
                restored.append(entry)
            remaining.remove(entry)

        self._save_index(remaining)
        return restored
