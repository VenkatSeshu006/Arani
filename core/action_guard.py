"""
Arani Action Guard
Tracks tool executions and prevents repeated successful mutations.

Patch A: include all known mutation tools and expose mutation classification.
"""

import json
from typing import Any


class ActionGuard:
    """Track actions and guard against duplicate successful mutations."""

    MUTATING_TOOLS = {
        "edit_video",
        "caption_video",
        "write_file",
        "safe_write_file",
        "patch_file",
        "safe_write_arani_source",
        "safe_write_structured_document_edit",
        "create_directory",
        "synthesize_speech",
        "create_chart_svg",
        "create_html_report",
        "create_docx_document",
        "create_pptx_presentation",
        "create_xlsx_workbook",
        "execute_workspace_python",
        "execute_sandboxed_command",
        "mouse_move",
        "mouse_click",
        "mouse_drag",
        "keyboard_type",
        "keyboard_press",
        "keyboard_hotkey",
        "focus_window",
        "minimize_window",
        "maximize_window",
        "resize_window",
        "launch_application",
        "close_application",
        "desktop_focus_window",
        "desktop_minimize_window",
        "desktop_maximize_window",
        "desktop_resize_window",
        "desktop_launch_application",
        "desktop_close_application",
        "document_save_presentation",
        "document_save_workbook",
        "web_fill_form",
        "web_execute_workflow",
    }

    def __init__(self):
        self.ledger: list[dict[str, Any]] = []

    @classmethod
    def is_mutating(cls, action: str, arguments: dict | None = None) -> bool:
        """Return whether a tool is classified as a workspace mutation."""
        if action in cls.MUTATING_TOOLS:
            return True
        return (
            action == "manage_scheduled_task"
            and (arguments or {}).get("operation") in {"create", "pause", "resume", "cancel", "retry"}
        ) or (
            action == "manage_memory"
            and (arguments or {}).get("operation") in {"remember", "delete", "delete_history"}
        ) or (
            action == "manage_feature_integration"
            and (arguments or {}).get("operation") in {"create_plan", "decide_feature"}
        ) or (
            action == "manage_skills"
            and (arguments or {}).get("operation") in {"create", "patch"}
        ) or (
            action == "manage_plugins"
            and (arguments or {}).get("operation") in {"create", "install", "uninstall", "enable", "disable", "set_slot"}
        ) or (
            action == "manage_workflow_lessons"
            and (arguments or {}).get("operation") in {"record_correction", "promote", "remove"}
        ) or (
            action == "manage_capabilities"
            and (arguments or {}).get("operation") == "install"
        )



    @staticmethod
    def _signature(action: str, arguments: dict) -> str:
        """Create a stable signature for an action and its arguments."""
        return f"{action}:{json.dumps(arguments, sort_keys=True, default=str)}"



    def is_duplicate(self, action: str, arguments: dict) -> bool:
        """Check if this mutation already succeeded with identical arguments."""
        if not self.is_mutating(action, arguments):
            return False

        signature = self._signature(action, arguments)
        return any(
            entry["signature"] == signature and entry["status"] == "success"
            for entry in self.ledger
        )



    def record(
        self,
        action: str,
        arguments: dict,
        status: str,
        result: Any = None,
    ) -> None:
        """Record a tool execution in the action ledger."""
        self.ledger.append(
            {
                "action": action,
                "arguments": arguments.copy(),
                "signature": self._signature(action, arguments),
                "status": status,
                "result": str(result) if result is not None else None,
            }
        )


    def get_history(self) -> list[dict]:
        """Return a copy of the execution history."""
        return [entry.copy() for entry in self.ledger]



    def successful_actions(self) -> list[dict]:
        """Return successfully completed actions."""
        return [
            entry.copy()
            for entry in self.ledger
            if entry["status"] == "success"
        ]



    def failed_actions(self) -> list[dict]:
        """Return failed actions."""
        return [
            entry.copy()
            for entry in self.ledger
            if entry["status"] == "failed"
        ]
