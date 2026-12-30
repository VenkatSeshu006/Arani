"""Deterministic, workspace-contained file tools for Arani (`tools/file_recipes.py`)."""

from __future__ import annotations

import csv
from pathlib import Path
import re
import shutil
from typing import Any, Callable

from tools.filesystem import AraniFilesystem


def _human_size(num_bytes: int) -> str:
    val = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{int(val)} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{num_bytes} B"


class FileRecipes:
    """Deterministic file operations strictly contained inside AraniFilesystem."""

    def __init__(
        self,
        filesystem: AraniFilesystem,
        approval_callback: Callable[[str, dict[str, Any]], bool] | None = None,
    ):
        self.fs = filesystem
        self.approval_callback = approval_callback
        from core.checkpoints import CheckpointManager
        self.checkpoints = CheckpointManager(self.fs._resolve(".arani_checkpoints"))

    def _move(self, source, target):
        import hashlib
        if source.is_file():
            dest = target / source.name if target.is_dir() else target
            if source.is_symlink() or dest.is_symlink():
                raise ValueError("Cannot move symbolic links.")
            with source.open("rb") as f:
                digest = hashlib.file_digest(f, "sha256").hexdigest()
            self.checkpoints.snapshot(dest, "move", expected_after=digest, moved_from=source)
        shutil.move(str(source), str(target))

    def _require_approval(self, action: str, details: dict[str, Any]) -> None:
        if self.approval_callback is None or not self.approval_callback(action, details):
            raise PermissionError(f"{action} requires explicit approval.")

    def largest_file(self, relative_path: str = ".", recursive: bool = True) -> dict[str, Any]:
        target = self.fs._resolve(relative_path)
        if not target.is_dir():
            raise FileNotFoundError(f"Directory not found: {relative_path}")
        it = target.rglob("*") if recursive else target.iterdir()
        files = [p for p in it if p.is_file()]
        if not files:
            raise FileNotFoundError(f"No files found in: {relative_path}")
        best = max(files, key=lambda p: p.stat().st_size)
        size = best.stat().st_size
        ws = Path(self.fs.workspace_root).resolve()
        return {
            "name": best.name,
            "relative_path": best.relative_to(ws).as_posix(),
            "size_bytes": size,
            "human_size": _human_size(size),
        }

    def csv_summary(
        self,
        relative_path: str,
        value_column: str,
        group_column: str | None = None,
        top_n: int = 3,
    ) -> dict[str, Any] | str:
        target = self.fs._resolve(relative_path)
        if not target.is_file():
            raise FileNotFoundError(f"CSV file not found: {relative_path}")
        values: list[float] = []
        groups: dict[str, float] = {}
        with target.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            headers = list(reader.fieldnames or [])
            if not value_column or value_column not in headers:
                return f"Columns: {', '.join(headers)}. Pass value_column (a numeric column) and group_column."
            rows = list(reader)
            effective_group = group_column
            if not effective_group and rows:
                for col in headers:
                    if col == value_column or col.lower() in {"date", "time", "timestamp", "id"}:
                        continue
                    sample_val = str(rows[0].get(col, "")).strip()
                    try:
                        float(sample_val)
                    except ValueError:
                        if sample_val:
                            effective_group = col
                            break
            for row in rows:
                try:
                    val = float(row[value_column])
                except (TypeError, ValueError):
                    return f"Columns: {', '.join(headers)}. Pass value_column (a numeric column) and group_column."
                values.append(val)
                if effective_group and effective_group in row:
                    gkey = str(row[effective_group])
                    groups[gkey] = groups.get(gkey, 0.0) + val
        total = sum(values)
        mean = (total / len(values)) if values else 0.0
        n = max(1, int(top_n))
        top_groups = [
            {"group": k, "total": f"{v:,.2f}"}
            for k, v in sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))[:n]
        ]
        return {
            "row_count": len(values),
            "sum": f"{total:,.2f}",
            "mean": f"{mean:,.2f}",
            "min": f"{min(values):,.2f}" if values else None,
            "max": f"{max(values):,.2f}" if values else None,
            "top_groups": top_groups,
        }

    def copy_path(self, source: str, destination: str, overwrite: bool = False) -> dict[str, Any]:
        src = self.fs._resolve(source)
        dst = self.fs._resolve(destination)
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {source}")
        copied: list[str] = []
        up_to_date: list[str] = []
        conflicts: list[dict[str, str]] = []

        def _copy_one(src_file: Path, dst_file: Path, label: str) -> None:
            src_bytes = src_file.read_bytes()
            if dst_file.exists():
                if dst_file.read_bytes() == src_bytes:
                    up_to_date.append(label)
                    return
                if not overwrite:
                    conflicts.append({"file": label, "reason": "destination exists with different content"})
                    return
                self._require_approval("overwrite", {"source": label, "destination": destination})
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            import hashlib
            if src_file.is_symlink() or dst_file.is_symlink():
                raise ValueError("Cannot copy symbolic links.")
            self.checkpoints.snapshot(dst_file, "copy", expected_after=hashlib.sha256(src_bytes).hexdigest())
            shutil.copy2(src_file, dst_file)
            if dst_file.read_bytes() != src_bytes:
                raise IOError(f"Byte verification failed copying {label}")
            copied.append(label)

        if src.is_file():
            _copy_one(src, dst, src.name)
        else:
            dst.mkdir(parents=True, exist_ok=True)
            for item in sorted(src.iterdir()):
                if item.is_file():
                    _copy_one(item, dst / item.name, item.name)

        if conflicts:
            return {
                "status": "conflict",
                "copied": copied,
                "already_up_to_date": up_to_date,
                "conflicts": conflicts,
                "count": len(copied),
                "verified": False,
            }
        return {
            "status": "success",
            "copied": copied,
            "already_up_to_date": up_to_date,
            "conflicts": [],
            "count": len(copied),
            "verified": True,
        }

    def move_path(self, source: str, destination: str) -> dict[str, Any]:
        src = self.fs._resolve(source)
        dst = self.fs._resolve(destination)
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {source}")
        if dst.exists():
            self._require_approval("overwrite", {"source": source, "destination": destination})
        dst.parent.mkdir(parents=True, exist_ok=True)
        self._move(src, dst)
        return {"moved": source, "destination": destination}

    _DEFAULT_MAPPING: dict[str, list[str]] = {
        "code": [".py", ".js", ".ts", ".java", ".c", ".cpp", ".go", ".rs"],
        "data": [".csv", ".json", ".xlsx", ".xml"],
        "docs": [".md", ".txt", ".pdf", ".docx"],
    }

    def organize_by_extension(
        self,
        relative_path: str,
        mapping: dict[str, list[str]] | None = None,
    ) -> dict[str, Any]:
        folder = self.fs._resolve(relative_path)
        if not folder.is_dir():
            raise FileNotFoundError(f"Directory not found: {relative_path}")
        active_mapping = self._DEFAULT_MAPPING if mapping is None else mapping
        ext_to_sub: dict[str, str] = {}
        for sub, exts in active_mapping.items():
            key = str(sub).strip()
            if key.startswith(".") and isinstance(exts, str):
                ext_to_sub[key.lower()] = exts.strip()
                continue
            ext_list = re.split(r"[\s,]+", exts.strip()) if isinstance(exts, str) else list(exts)
            for ext in ext_list:
                if not str(ext).strip():
                    continue
                norm = str(ext).strip().lower()
                if not norm.startswith("."):
                    norm = f".{norm}"
                ext_to_sub[norm] = key
        files_in_dir = [p for p in sorted(folder.iterdir()) if p.is_file()]
        details: list[dict[str, str]] = []
        skipped = 0
        for item in files_in_dir:
            sub = ext_to_sub.get(item.suffix.lower())
            if not sub:
                skipped += 1
                continue
            target_dir = self.fs._resolve(str((Path(relative_path) / sub).as_posix()))
            target_dir.mkdir(parents=True, exist_ok=True)
            dest = target_dir / item.name
            if dest.exists():
                skipped += 1
                continue
            self._move(item, dest)
            details.append({"file": item.name, "folder": sub})
        if len(details) == 0 and files_in_dir:
            raise ValueError("no files moved")
        return {"moved": len(details), "skipped": skipped, "details": details}
