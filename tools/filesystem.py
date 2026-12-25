
"""
Arani Filesystem Tools
Restricted to Arani's designated project workspace.
"""

from itertools import islice
import re
from difflib import SequenceMatcher
from pathlib import Path
from io import BytesIO, TextIOWrapper


class WorkspaceViolationError(Exception):
    """Raised when an operation attempts to escape the workspace."""


class AraniFilesystem:
    MAX_TEXT_BYTES = 1_000_000
    MAX_BINARY_BYTES = 10_000_000

    def __init__(
        self,
        workspace_root: str = str(Path(__file__).resolve().parents[1] / "workspace/projects"),
    ):
        self.workspace_root = Path(workspace_root).resolve()
        self.workspace_root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, relative_path: str = "") -> Path:
        """Resolve a path and enforce workspace containment."""

        rel = str(relative_path or "").replace("\\", "/").strip()
        if rel == "workspace/projects":
            rel = ""
        elif rel.startswith("workspace/projects/"):
            rel = rel[len("workspace/projects/"):]

        target = (self.workspace_root / rel).resolve()

        try:
            target.relative_to(self.workspace_root)
        except ValueError:
            raise WorkspaceViolationError(
                "Access denied: path is outside Arani's workspace."
            )

        return target

    def find_workspace_files(self, query: str, relative_path: str = ".") -> dict:
        """Rank visible filenames without reading their contents or following links."""
        root = self._resolve(relative_path)
        if not root.is_dir():
            raise NotADirectoryError(relative_path)
        aliases = {"spreadsheet": {"xlsx", "xls", "csv", "ods"}, "document": {"docx", "pdf", "odt"},
                   "presentation": {"pptx", "odp"}, "image": {"jpg", "jpeg", "png", "webp"}}
        terms = set(re.findall(r"\w+", query.casefold().replace("_", " "))) - {
            "the", "a", "my", "file", "called", "named", "in", "folder", "from"}
        types = set().union(*(aliases[word] for word in terms & aliases.keys()))
        terms -= aliases.keys()
        if not types and not terms:
            raise ValueError("Include a filename, keyword or file type.")
        ranked = []
        seen = 0
        for directory, dirs, names in root.walk():
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in {"node_modules", "__pycache__"}
                             and not (directory/d).is_junction() and not (directory/d).is_symlink())
            for name in sorted(names):
                seen += 1
                if seen > 5000:
                    break
                path = directory / name
                if (name.startswith(".") or path.is_symlink() or not path.is_file()
                        or not path.resolve().is_relative_to(root)
                        or (types and path.suffix.lower()[1:] not in types)):
                    continue
                relative = path.relative_to(self.workspace_root).as_posix()
                words = re.findall(r"\w+", relative.casefold().replace("_", " "))
                scores = [max((1 if term == word else SequenceMatcher(None, term, word).ratio()
                               if len(term) >= 4 else 0 for word in words), default=0) for term in terms]
                if min(scores, default=1) >= .75:
                    ranked.append((sum(scores), relative))
            if seen > 5000:
                break
        ranked.sort(key=lambda pair: (-pair[0], pair[1]))
        return {"matches": [path for _, path in ranked[:10]], "truncated": seen > 5000 or len(ranked) > 10,
                "ambiguous": seen > 5000 or (len(ranked) > 1 and ranked[0][0] == ranked[1][0])}

    def not_found(self, relative_path: str) -> FileNotFoundError:
        """Return a FileNotFoundError with up to 5 filename matches or 15 top-level entries."""
        name = Path(str(relative_path or "").replace("\\", "/")).name
        matches = (
            [
                p.relative_to(self.workspace_root).as_posix()
                for p in islice(self.workspace_root.rglob(name), 5)
            ]
            if name
            else []
        )
        if matches:
            return FileNotFoundError(f"{relative_path} not found. Did you mean: {', '.join(matches)}")
        top = [p.name for p in islice(sorted(self.workspace_root.iterdir(), key=lambda p: p.name), 15)]
        return FileNotFoundError(f"{relative_path} not found. Workspace top level: {', '.join(top)}")

    def list_files(self, relative_path: str = ".") -> list[str]:
        """List files and directories in a workspace location."""

        target = self._resolve(relative_path)

        if not target.exists():
            raise self.not_found(relative_path)

        if not target.is_dir():
            raise NotADirectoryError(relative_path)

        results = []

        for item in sorted(target.iterdir()):
            entry_type = "DIR" if item.is_dir() else "FILE"
            results.append(f"[{entry_type}] {item.name}")

        return results

    def read_file(self, relative_path: str) -> str:
        """Read a text file inside the workspace."""

        raw = self.read_bytes(relative_path, max_bytes=self.MAX_TEXT_BYTES)
        try:
            with TextIOWrapper(BytesIO(raw), encoding="utf-8") as text_file:
                return text_file.read()
        except UnicodeDecodeError:
            ext = Path(relative_path).suffix or "binary"
            return f"[Binary file ({ext}, {len(raw)} bytes). Use format-specific tools like extract_pptx_text/extract_docx_text/analyze_xlsx to inspect.]"

    def read_bytes(self, relative_path: str, max_bytes: int | None = None) -> bytes:
        """Read bounded bytes from a workspace file for format-specific parsers."""

        target = self._resolve(relative_path)

        if target.is_dir():
            raise IsADirectoryError(f"{relative_path} is a directory; use list_files")

        if not target.exists():
            raise self.not_found(relative_path)

        if not target.is_file():
            raise IsADirectoryError(relative_path)

        limit = self.MAX_BINARY_BYTES if max_bytes is None else max_bytes
        if not isinstance(limit, int) or limit <= 0 or limit > self.MAX_BINARY_BYTES:
            raise ValueError("Binary read limit must be between 1 byte and 10 MB.")

        if target.stat().st_size > limit:
            message = (
                "File exceeds the 1 MB read limit."
                if limit == self.MAX_TEXT_BYTES
                else f"File exceeds the {limit} byte read limit."
            )
            raise ValueError(message)

        return target.read_bytes()

    def _guard_read_only_brain(self, target: Path) -> None:
        try:
            import yaml
            from core.safety import READ_ONLY_REASON, in_read_only
            from memory.second_brain import DEFAULT_CONFIG_PATH, get_read_only_dirs

            cfg_path = DEFAULT_CONFIG_PATH
            if not cfg_path.is_file():
                return
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            sb = cfg.get("second_brain") if isinstance(cfg, dict) else None
            if not isinstance(sb, dict) or not sb.get("enabled"):
                return
            ro_dirs = get_read_only_dirs(sb)
            if ro_dirs and in_read_only(target, Path.home(), ro_dirs):
                raise PermissionError(READ_ONLY_REASON)
        except PermissionError:
            raise
        except Exception:
            return

    def write_file(
        self,
        relative_path: str,
        content: str,
    ) -> str:
        """Create or overwrite a text file inside the workspace."""

        target = self._resolve(relative_path)
        self._guard_read_only_brain(target)

        from tools.artifact_checks import check_text
        check_text(target, content)
        if target.exists() and target.is_dir():
            raise IsADirectoryError(relative_path)

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

        return f"File written successfully: {relative_path}"

    def create_directory(self, relative_path: str) -> str:
        """Create a directory inside the workspace."""

        target = self._resolve(relative_path)
        self._guard_read_only_brain(target)
        target.mkdir(parents=True, exist_ok=True)

        return f"Directory created successfully: {relative_path}"
