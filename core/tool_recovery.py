"""Deterministic normalization for common model-generated tool-call mistakes."""
from pathlib import Path


_TOOL_ALIASES = {
    "create_file": "safe_write_file",
}


def normalize_tool_action(action: str, arguments: dict) -> tuple[str, dict]:
    """Map a small set of common aliases to registered safe tools."""
    args = dict(arguments or {})
    normalized_action = _TOOL_ALIASES.get(action, action)
    if action == "create_file":
        if "relative_path" not in args:
            for key in ("path", "file_path", "filename"):
                if key in args:
                    args["relative_path"] = args.pop(key)
                    break
        if "content" not in args:
            for key in ("text", "data", "file_content"):
                if key in args:
                    args["content"] = args.pop(key)
                    break
    return normalized_action, args


def normalize_workspace_path(value: str, workspace_root: str) -> str:
    """Strip redundant workspace prefixes while preserving workspace-relative paths."""
    if not isinstance(value, str) or not value.strip():
        return value
    raw = value.strip().replace("\\", "/")
    root = str(workspace_root).replace("\\", "/").rstrip("/")
    # Convert an absolute path inside the configured workspace into a relative path.
    if raw.lower().startswith(root.lower() + "/"):
        raw = raw[len(root) + 1 :]
    elif raw.lower() == root.lower():
        return "."
    # Common prefixes mistakenly repeated by the model. Strip only known prefixes.
    for prefix in ("workspace/projects/", "workspace/project/", "projects/"):
        if raw.lower().startswith(prefix):
            raw = raw[len(prefix) :]
            break
    # Normalize duplicate separators and dot segments, but keep '..' for the
    # filesystem containment guard to reject instead of silently rewriting it.
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    return "/".join(parts) if parts else "."


def normalize_tool_arguments(arguments: dict, workspace_root: str) -> dict:
    """Normalize workspace path fields and file-creation argument aliases."""
    args = dict(arguments or {})
    for key in ("relative_path", "project_path", "test_path"):
        if key in args and isinstance(args[key], str):
            args[key] = normalize_workspace_path(args[key], workspace_root)
    if isinstance(args.get("test_files"), list):
        args["test_files"] = [
            normalize_workspace_path(item, workspace_root) if isinstance(item, str) else item
            for item in args["test_files"]
        ]
    return args
