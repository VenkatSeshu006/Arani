"""
Advanced Features Tool Registry

Registers all advanced automation tools:
- Advanced Desktop Automation (11 functions)
- Document Generation (11 functions)
- Web Automation (14 functions)

Total: 36 functions across 3 modules
"""

import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)


def register_advanced_desktop_tools(registry):
    """Register advanced desktop automation tools."""
    try:
        from tools.advanced_desktop_tools import get_advanced_desktop_tools
        tools = get_advanced_desktop_tools()
        
        for tool_name, tool_def in tools.items():
            registry.register(
                name=f"desktop_{tool_name}",
                description=tool_def.get("description", f"Desktop tool: {tool_name}"),
                function=tool_def.get("function")
            )
        
        logger.info(f"Registered {len(tools)} advanced desktop tools")
        return len(tools)
    except Exception as e:
        logger.error(f"Failed to register advanced desktop tools: {e}")
        return 0


def register_document_generation_tools(registry, filesystem=None):
    """Register document generation tools."""
    try:
        from tools.document_generation_tools import get_document_generation_tools
        tools = get_document_generation_tools(filesystem=filesystem)
        
        for tool_name, tool_def in tools.items():
            registry.register(
                name=f"document_{tool_name}",
                description=tool_def.get("description", f"Document tool: {tool_name}"),
                function=tool_def.get("function")
            )
        
        logger.info(f"Registered {len(tools)} document generation tools")
        return len(tools)
    except Exception as e:
        logger.error(f"Failed to register document generation tools: {e}")
        return 0


def register_web_automation_tools(registry, allow_network: bool = False):
    """Register web automation tools."""
    try:
        from tools.web_automation_tools import get_web_automation_tools
        tools = get_web_automation_tools(allow_network=allow_network)
        
        for tool_name, tool_def in tools.items():
            registry.register(
                name=f"web_{tool_name}",
                description=tool_def.get("description", f"Web tool: {tool_name}"),
                function=tool_def.get("function")
            )
        
        logger.info(f"Registered {len(tools)} web automation tools")
        return len(tools)
    except Exception as e:
        logger.error(f"Failed to register web automation tools: {e}")
        return 0


def register_all_advanced_tools(registry, filesystem=None, allow_network: bool = False) -> Dict[str, Any]:
    """
    Register all advanced feature tools.
    
    Args:
        registry: Arani ToolRegistry instance
        
    Returns:
        {
            "success": bool,
            "total": int,
            "advanced_desktop": int,
            "document_generation": int,
            "web_automation": int
        }
    """
    try:
        desktop_count = register_advanced_desktop_tools(registry)
        document_count = register_document_generation_tools(registry, filesystem=filesystem)
        web_count = register_web_automation_tools(registry, allow_network=allow_network)
        
        total = desktop_count + document_count + web_count
        
        logger.info(
            f"Advanced features registration complete: "
            f"{desktop_count} desktop + {document_count} document + {web_count} web = {total} total"
        )
        
        return {
            "success": True,
            "total": total,
            "advanced_desktop": desktop_count,
            "document_generation": document_count,
            "web_automation": web_count
        }
    except Exception as e:
        logger.error(f"Advanced tools registration failed: {e}")
        return {
            "success": False,
            "error": str(e)
        }


# Tool detection patterns for router
ADVANCED_FEATURES_PATTERNS = {
    "advanced_desktop": {
        "keywords": [
            "window", "focus", "minimize", "maximize", "resize",
            "launch", "application", "process", "app",
            "active window", "screenshot", "ui element",
            "visual element", "recognize"
        ],
        "patterns": [
            r"(?:focus|minimize|maximize|resize)\s+(?:the\s+)?window",
            r"launch\s+(?:app|application|program)",
            r"close\s+(?:app|application|program)",
            r"get\s+(?:running\s+)?processes",
            r"capture\s+(?:active\s+)?window",
            r"find\s+(?:ui|visual|screen)\s+element",
            r"recognize\s+(?:ui|visual|screen)\s+element"
        ]
    },
    "document_generation": {
        "keywords": [
            "create", "presentation", "pptx", "powerpoint",
            "slide", "chart", "spreadsheet", "xlsx", "excel",
            "workbook", "sheet", "formula", "document",
            "generate", "build", "make"
        ],
        "patterns": [
            r"create\s+(?:a\s+)?presentation",
            r"(?:add|insert)\s+(?:slide|chart|data)",
            r"(?:create|make|build)\s+(?:a\s+)?(?:spreadsheet|workbook|xlsx)",
            r"(?:add|insert)\s+formula",
            r"format\s+(?:cell|cells|spreadsheet)",
            r"generate\s+(?:presentation|spreadsheet|document)"
        ]
    },
    "web_automation": {
        "keywords": [
            "session", "cookie", "form", "fill", "submit",
            "workflow", "navigate", "web", "automation",
            "screenshot", "verify", "retry", "timeout",
            "network", "error", "recovery"
        ],
        "patterns": [
            r"(?:create|manage|save|load)\s+session",
            r"(?:fill|submit)\s+(?:form|page)",
            r"(?:extract|get)\s+form\s+fields",
            r"(?:create|execute)\s+(?:workflow|automation)",
            r"(?:capture|compare|verify)\s+screenshots",
            r"(?:retry|timeout|handle)\s+(?:error|network)",
            r"(?:navigate|go)\s+to\s+(?:url|page)"
        ]
    }
}
