"""
Arani - Local-first assistant

Routes chat and supervised task workflows through configured local models.
"""

import json
import os
import re
import time
import uuid
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text
from difflib import unified_diff
import yaml

from core.env_setup import SERVICE_GUIDES, SUPPORTED_SERVICES, load_local_env, save_env_var, service_status
from core.llm import AraniLLM
from core.router import AraniRouter
from core.model_router import ModelRouter, RequestType
from core.agent import AraniAgent
from agents.orchestrator_agent import OrchestratorAgent
from core.workflow_evidence import (
    user_authorized_integration_operations,
    user_authorized_memory_operations,
    user_authorized_plugin_operations,
    user_authorized_scheduler_operations,
    user_authorized_skill_operations,
)
from tools.web_intelligence import WebIntelligence

_SEARCH_PREFIX = WebIntelligence._SEARCH_PREFIX
_FILLER = WebIntelligence._FILLER


def _search_variants(text: str) -> list[str]:
    return WebIntelligence.search_variants(text)


_NL_SLASH_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^\s*(?:show|give\s+me|what(?:'s|\s+is)\s+(?:in\s+)?|run|check)\s+(?:my\s+)?(?:daily\s+)?brief(?:ing)?\s*[?.!]*$", re.I), "/brief"),
    (re.compile(r"^\s*(?:enable|turn\s+on|switch\s+to|use)\s+cloud(?:\s+(?:mode|models?))?\s*[?.!]*$", re.I), "/cloud on"),
    (re.compile(r"^\s*(?:disable|turn\s+off|switch\s+to\s+local|use\s+local(?:\s+models?)?)\s*[?.!]*$", re.I), "/cloud off"),
    (re.compile(r"^\s*(?:what|which|show|list)\s+(?:my\s+)?(?:active\s+|available\s+)?models?(?:\s+(?:are|do\s+we\s+have))?\s*[?.!]*$", re.I), "/models"),
    (re.compile(r"^\s*(?:what|which|show|list)\s+(?:my\s+)?skills?\s*(?:do\s+you\s+have)?\s*[?.!]*$", re.I), "/skills"),
    (re.compile(r"^\s*(?:show|list|what\s+(?:did\s+(?:you|arani)\s+learn|lessons))\b.{0,30}\b(?:learned|harness|lessons?)\s*[?.!]*$", re.I), "/harness"),
    (re.compile(r"^\s*(?:show|check|give\s+me|what(?:'s|\s+is))\s+(?:my\s+)?telemetry\s*[?.!]*$", re.I), "/telemetry"),
)
_SERVICE_NAMES = "|".join(map(re.escape, SUPPORTED_SERVICES))
_NL_STATUS_RE = re.compile(
    r"(?:how is|is|check|status of) (?:the |my )?" + "(" + _SERVICE_NAMES + ")"
    + r"(?: bot| account| integration)?(?: doing| working| running| connected| status)?[?!.]*", re.I,
)
_NL_CONNECT_RE = re.compile(
    r"(?:add|connect|set up|setup|configure|link|integrate|enable) "
    r"(?:me )?(?:to |with )?(?:my |the )?(gmail|" + _SERVICE_NAMES + ")"
    + r"(?: bot| account| integration)?(?: to arani)?(?: now)?[?!.]*", re.I,
)


def _resolve_nl_slash_intent(text: str) -> str | None:
    """Map unambiguous conversational requests to Arani slash commands."""
    raw = str(text or "").strip()
    if not raw or raw.startswith("/"):
        return None
    login = re.fullmatch(
        r"(?:(?:please|can you|could you) )*(?:connect|link|authorize|sign in to|log in to|login to|set up)"
        r" (?:me (?:to|with) |(?:to|with) )?(?:my )?(gmail|google mail|google calendar|gcal|github|notion|google)"
        r"(?: account)?(?: to arani)?[.!?]*", raw, re.I)
    if login:
        key = login[1].lower()
        return "/connect " + {"google mail": "gmail", "google calendar": "gcal"}.get(key, key)
    from integrations.plugins.manager import plugin_command
    command = plugin_command(raw)
    if command:
        return f"/plugins {command[0]} {command[1]}".strip()
    repo = re.fullmatch(
        r"(?:please |can you )?(install|inspect) (?:the )?(?:(?:github|git) )?(?:repo(?:sitory)? )?"
        r"((?:https://github\.com/)?[\w.-]+/[\w.-]+/?)(?: (?:as (?:a )?plugin|into arani))?[?!]?", raw, re.I)
    if not repo:
        repo = re.fullmatch(r"(?:please )?(install|inspect) (?:the )?(?:github|git) (?:repo(?:sitory)? )?([\w.-]+)", raw, re.I)
    if repo:
        return f"/plugins {repo[1].lower()} {repo[2].rstrip('/')}"
    for pat, cmd in _NL_SLASH_RULES:
        if pat.match(raw):
            return cmd
    # Only translate a complete request. A service mentioned in a longer
    # instruction is part of the agent's context.
    request = re.sub(r"^(?:(?:hey|hi|alright|okay|please|can you|could you|would you|"
                     r"let's|i want to)[, ]+)+", "", " ".join(raw.split()), flags=re.I)
    ms = _NL_STATUS_RE.fullmatch(request)
    if ms:
        return f"/status {ms.group(1).lower()}"
    m = _NL_CONNECT_RE.fullmatch(request)
    if m:
        svc = m.group(1).lower()
        return f"/connect {svc}"
    return None


console = Console()


def _response_or_notice(response) -> str:
    text = "" if response is None else str(response)
    return text if text.strip() else "No response content was received from the model."


def _stream_chat_response(
    active_llm,
    messages,
    system_prompt: str,
    temperature: float,
    max_tokens: int,
    title: str,
    border_style: str,
    output_console: Console,
) -> str:
    from rich.live import Live

    tokens: list[str] = []
    with Live(None, console=output_console, refresh_per_second=12) as live:
        def on_token(token):
            tokens.append("" if token is None else str(token))
            content = "".join(tokens)
            if content.strip():
                live.update(Panel(content, title=title, border_style=border_style))

        response = active_llm.chat(
            messages=messages,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            stream_callback=on_token,
        )
        content = "" if response is None else str(response)
        if not content.strip():
            content = "".join(tokens)
        content = _response_or_notice(content)
        live.update(Panel(content, title=title, border_style=border_style))
    return content


def _approve_mcp_tool(server_name, tool_name, arguments):
    """Require explicit user approval before an untrusted MCP tool executes."""
    console.print(
        Panel(
            f"[bold]Server:[/bold] {server_name}\n"
            f"[bold]Tool:[/bold] {tool_name}\n\n"
            f"[bold]Arguments:[/bold]\n"
            f"{__import__('json').dumps(arguments, indent=2, ensure_ascii=False, default=str)}",
            title="[yellow]MCP execution approval required[/yellow]",
            border_style="yellow",
        )
    )
    try:
        return Confirm.ask(
            "Allow this MCP tool execution?",
            default=False,
            console=console,
        )
    except (EOFError, KeyboardInterrupt):
        console.print("[yellow]MCP execution denied.[/yellow]")
        return False


def _approve_arani_upgrade(action, target, arguments):
    """Show the exact source change and require the user to approve it."""
    proposed = arguments.get("content", arguments.get("proposed_content"))
    if action in {"safe_write_file", "safe_write_arani_source"} and isinstance(proposed, str):
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
        detail = "".join(unified_diff(
            current.splitlines(keepends=True),
            proposed.splitlines(keepends=True),
            fromfile=f"a/{target.name}",
            tofile=f"b/{target.name}",
        )) or "No content changes detected."
    else:
        detail = f"Requested action: {action}\nTarget: {target}"
    validation = arguments.get("_candidate_validation")
    if isinstance(validation, dict):
        test_result = validation.get("result", {})
        status = "PASSED" if test_result.get("success") else "FAILED"
        detail += (
            f"\n\nCandidate test validation: {status}\n"
            f"Target: {test_result.get('test_path', 'tests')}\n"
            f"Candidate: {test_result.get('candidate_sha256', '')}"
        )

    console.print(Panel(Text(f"Target: {target}\n\n{detail}"),
                        title="Arani upgrade approval required", border_style="yellow"))
    try:
        return Confirm.ask("Approve this change to Arani?", default=False, console=console)
    except (EOFError, KeyboardInterrupt):
        console.print("[yellow]Arani upgrade denied.[/yellow]")
        return False


def _approve_supervisor_action(kind, details):
    """Require a direct decision before supervised high-impact actions."""
    console.print(Panel(
        json.dumps(details, indent=2, ensure_ascii=False, default=str),
        title=f"{kind.replace('_', ' ').title()} approval required",
        border_style="yellow",
    ))
    try:
        return Confirm.ask(
            "Allow the supervisor to continue?",
            default=False,
            console=console,
        )
    except (EOFError, KeyboardInterrupt):
        console.print("[yellow]Supervisor action denied.[/yellow]")
        return False


def _resume_session_into_history(arani_root: Path, session_arg: str, chat_history: list[dict[str, str]]) -> str | None:
    """Resolve session ID (or 'latest') and load its recorded events into chat_history."""
    from memory.manager import MemoryManager as _MM
    mm = _MM(db_path=arani_root / "memory" / "arani_memory.db")
    sid = session_arg
    if sid == "latest":
        sessions = mm.recent_sessions(limit=1)
        if not sessions:
            return None
        sid = str(sessions[0].get("id") or sessions[0].get("session_id") or "")
    if not sid:
        return None
    events = mm.session_events(sid) or []
    for ev in events[-10:]:
        content = ev.get("summary") or ev.get("result") or ev.get("detail") or ev.get("task") or ev.get("action") or ""
        if content:
            chat_history.append({"role": "assistant", "content": f"[Previous session {sid}] {str(content)[:300]}"})
    return sid


_PROMPT_SESSION = None

_SLASH_COMMANDS = [
    "/help", "/models", "/cloud", "/brief", "/status", "/telemetry", "/codex", "/remember", "/recap", "/recall", "/knowledge", "/skills", "/learn", "/harness", "/plugins", "/cron", "/connect", "/clear",
    "/compress", "/usage", "/undo", "/rollback", "/board", "/dream",
    "/goal", "/steer", "/resume", "/think", "/fast", "/verbose", "/theme", "/studio",
]


def _make_slash_completer():
    """Create a prompt_toolkit Completer that ONLY suggests commands when input starts with '/'."""
    from prompt_toolkit.completion import Completer, Completion

    class _SlashOnlyCompleter(Completer):
        words = _SLASH_COMMANDS

        def get_completions(self, document, complete_event):
            text = document.text_before_cursor
            if not text.startswith("/"):
                return
            for cmd in _SLASH_COMMANDS:
                if cmd.startswith(text):
                    yield Completion(cmd, start_position=-len(text))

    return _SlashOnlyCompleter()


def _get_prompt_session():
    """Lazily create a prompt_toolkit session that ONLY autocompletes when line starts with '/'."""
    global _PROMPT_SESSION
    if _PROMPT_SESSION is not None:
        return _PROMPT_SESSION
    try:
        from prompt_toolkit import PromptSession
        _PROMPT_SESSION = PromptSession(completer=_make_slash_completer())
    except Exception:
        _PROMPT_SESSION = False
    return _PROMPT_SESSION


def _read_user_input(prompt_console: Console) -> str:
    """Read single-line or multiline input (wrap with '''/\"\"\" or end lines with \\)."""
    session = _get_prompt_session()
    if session and prompt_console is console:
        try:
            first = session.prompt("You > ")
        except Exception:
            first = prompt_console.input("[bold cyan]You > [/bold cyan]")
    else:
        first = prompt_console.input("[bold cyan]You > [/bold cyan]")
    stripped = first.strip()
    if stripped in {'"""', "'''"} or (stripped.startswith(('"""', "'''")) and len(stripped) > 3 and not stripped.endswith(stripped[:3])):
        delim = stripped[:3]
        lines = [stripped[3:]] if len(stripped) > 3 else []
        while True:
            nxt = prompt_console.input("[dim]... > [/dim]")
            if nxt.strip().endswith(delim):
                tail = nxt.strip()[:-3]
                if tail:
                    lines.append(tail)
                break
            lines.append(nxt)
        return "\n".join(lines).strip()
    if first.rstrip().endswith("\\"):
        lines = [first.rstrip()[:-1]]
        while True:
            nxt = prompt_console.input("[dim]... > [/dim]")
            if nxt.rstrip().endswith("\\"):
                lines.append(nxt.rstrip()[:-1])
            else:
                lines.append(nxt)
                break
        return "\n".join(lines).strip()
    return stripped


def _create_shadow_checkpoint(arani_root: Path) -> bool:
    """Save a non-destructive git stash commit before mutating tasks so /undo can restore."""
    import subprocess as _sp
    try:
        sha = _sp.run(
            ["git", "stash", "create"],
            cwd=str(arani_root),
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
        if not sha:
            return False
        res = _sp.run(
            ["git", "stash", "store", "-m", "arani-shadow-checkpoint", sha],
            cwd=str(arani_root),
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.returncode == 0
    except Exception:
        return False


def _handle_slash_command(
    raw_input: str,
    model_router: ModelRouter,
    chat_history: list[dict[str, str]],
    llm,
    arani_root: Path,
    session_state: dict[str, bool] | None = None,
) -> bool:
    """Handle instant zero-LLM terminal slash commands. Returns True if handled."""
    parts = raw_input.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in {"/help", "/?"}:
        console.print(
            Panel(
                "/help           Show terminal commands\n"
                "/models         Show active dual-tier ModelRouter & Foundry models\n"
                "/codex          Show local Arani Codex (SOUL.md / USER.md / MEMORY.md)\n"
                "/crawl <url> [5 pages] [daily|weekly]  Index public pages\n"
                "/knowledge <query>  Search indexed content\n"
                "/remember [@project] <fact>  Save a preference or scoped fact\n"
                "/recap <summary> Save a personal session summary\n"
                "/recall [@project] <q>     Search memories & sessions via Hybrid Arani Recall\n"
                "/skills         List playbooks or preview with /skills match <request>\n"
                "/learn [name]   Save skill, or use `/learn drafts` / `/learn restore <name>`\n"
                "/plugins        Manage Arani plugins (list|init|enable|disable|validate)\n"
                "/cron           List scheduled Arani jobs\n"
                "/connect [svc]  Show service status or configure credentials in .env\n"
                "/clear          Clear terminal chat turn history\n"
                "/compress       Compress chat history to recent 4 turns\n"
                "/usage          Show session turns, model tiers & active modes\n"
                "/undo           Restore previous state via git stash pop\n"
                "/rollback [N]   Restore last N per-file shadow checkpoints\n"
                "/board          Show persistent multi-agent Kanban board\n"
                "/dream          Consolidate memories into memory/DREAMS.md\n"
                "/goal <obj>     Run bounded autonomous goal loop (up to 5 steps)\n"
                "/steer <note>   Inject steering guidance into session context\n"
                "/resume [id]    Resume a previous session by ID or latest\n"
                "/think          Toggle think mode (this session)\n"
                "/fast           Toggle fast mode (this session)\n"
                "/verbose        Toggle verbose mode (this session)\n"
                "/theme <name>   Apply a terminal theme (crt, mono, default)",
                title="Arani Terminal Commands",
                border_style="cyan",
            )
        )
        return True

    if cmd == "/clear":
        chat_history.clear()
        console.print("[green]Cleared terminal conversation history.[/green]")
        return True

    if cmd == "/cloud":
        sub = arg.strip().lower()
        if sub == "on":
            os.environ["ARANI_CLOUD_SESSION"] = "1"
            console.print("[green]Cloud mode enabled for this session (off again on exit).[/green]")
        elif sub == "off":
            os.environ["ARANI_CLOUD_SESSION"] = "0"
            console.print("[yellow]Cloud mode disabled for this session (local Foundry active).[/yellow]")
        else:
            state_str = os.environ.get("ARANI_CLOUD_SESSION", "default (off)")
            console.print(f"[cyan]Cloud session override: {state_str}. Usage: /cloud on | /cloud off[/cyan]")
        return True

    if cmd == "/brief":
        from core.heartbeat import ProactiveHeartbeat

        brief = ProactiveHeartbeat(arani_root).build_daily_brief()
        console.print(Panel(brief, title="Arani Daily Brief", border_style="cyan"))
        return True

    if cmd == "/telemetry":
        from core.telemetry import format_telemetry_report

        console.print(Panel(format_telemetry_report(arani_root / "data" / "telemetry"), title="Arani Telemetry", border_style="cyan"))
        return True

    if cmd == "/status":
        load_local_env(arani_root)
        svc = arg.strip().lower()
        statuses = service_status()
        if svc == "telegram":
            tok = os.environ.get("ARANI_TELEGRAM_BOT_TOKEN", "").strip()
            allow = (
                os.environ.get("ARANI_TELEGRAM_ALLOWED_CHAT_IDS", "").strip()
                or os.environ.get("ARANI_TELEGRAM_CHAT_ID", "").strip()
            )
            lines = [
                f"Token configured: {'yes' if tok else 'no (run /connect telegram)'}",
                f"Chat allowlist:   {'set' if allow else 'unset (any chat_id accepted)'}",
            ]
            if tok:
                try:
                    import urllib.request
                    with urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/getMe", timeout=5) as resp:
                        info = json.loads(resp.read())
                    if info.get("ok"):
                        uname = info.get("result", {}).get("username", "unknown")
                        lines.append(f"Bot API check:    online (@{uname})")
                    else:
                        lines.append("Bot API check:    failed")
                except Exception as exc:
                    lines.append(f"Bot API check:    unreachable ({type(exc).__name__})")
            lines.append("Daemon command:   python arani.py --daemon")
            console.print(Panel("\n".join(lines), title="Telegram Bot Status", border_style="cyan"))
            return True
        if svc and svc in statuses:
            console.print(Panel(f"{svc}: {'configured' if statuses[svc] else 'not configured'}", title="Service Status", border_style="cyan"))
            return True
        lines = [f"- {k}: {'configured' if v else 'not configured'}" for k, v in statuses.items()]
        console.print(Panel("\n".join(lines), title="Arani Service Status", border_style="cyan"))
        return True

    if cmd == "/models":
        info = model_router.get_model_info()
        avail = []
        if hasattr(llm, "list_available_models"):
            try:
                avail = llm.list_available_models()[:8]
            except Exception:
                avail = []
        console.print(
            Panel(
                f"Switching Enabled: {info.get('switching_enabled')}\n"
                f"Chat Model:        {info.get('chat_model')}\n"
                f"Task Model:        {info.get('task_model')}\n"
                f"Embedding Model:   {info.get('embedding_model')}\n"
                f"Current Tier:      {info.get('current_model')}\n"
                f"Live Models:       {', '.join(avail) if avail else '(unavailable)'}",
                title="Arani Model Tiers",
                border_style="blue",
            )
        )
        return True

    if cmd == "/codex":
        from memory.arani_profile import AraniProfileStore
        store = AraniProfileStore(arani_root / "memory")
        console.print(Panel(store.context_snippet(max_chars=1800), title="Arani Codex", border_style="magenta"))
        return True

    if cmd in {"/remember", "/recall", "/recap"}:
        from memory.manager import MemoryManager
        from memory.terminal import enabled, recall, split_scope
        from rich.text import Text

        cfg = model_router.full_config
        scope, body = split_scope(arg)
        if not enabled(cfg):
            console.print("Memory is disabled.")
        elif not body or (scope and cmd == "/recap"):
            console.print(f"Usage: {cmd} <text> (use /remember @project for project notes)")
        else:
            manager = MemoryManager(db_path=arani_root / "memory" / "arani_memory.db")
            if cmd == "/recall":
                output = recall(manager, arg, cfg, manual=True)
                console.print(Panel(Text(output or "No relevant records."), title="Arani Recall"))
            elif cmd == "/recap":
                manager.start_session("Terminal recap")
                manager.end_session("completed", body)
                console.print("Saved session summary.")
            else:
                from memory.arani_profile import AraniProfileStore
                category = "preference" if AraniProfileStore.curate_section(body) == "preferences" else "fact"
                manager.remember(body, category=category, project=scope or None,
                                 metadata={"explicit_save": True})
                console.print("Saved project fact." if scope else "Saved personal memory.")
        return True

    if cmd == "/knowledge":
        import yaml
        from memory.knowledge import KnowledgeStore

        if model_router is not None and getattr(model_router, "full_config", None):
            cfg = model_router.full_config
        else:
            cfg_file = arani_root / "config.yaml"
            cfg = (yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}) if cfg_file.is_file() else {}
        workspace_root = Path((cfg.get("workspace") or {}).get("root") or (arani_root / "workspace" / "projects"))
        model_cfg = cfg.get("model") or {}
        store = KnowledgeStore(
            arani_root / "data" / "arani_knowledge.db",
            workspace_root,
            embedding_model=str(model_cfg.get("embedding_model") or "").strip(),
            model_url=str(model_cfg.get("base_url") or "http://127.0.0.1:64733/v1").strip(),
        )
        sub_parts = arg.split(None, 1)
        sub = sub_parts[0].lower() if sub_parts else "status"
        rest = sub_parts[1].strip() if len(sub_parts) > 1 else ""
        if sub == "status":
            docs = store.list_documents(limit=100)
            console.print(f"[cyan]KnowledgeStore:[/cyan] {len(docs)} document(s) | db={store.db_path} | embedding={store.embedding_model or 'keyword-only'}")
        elif sub == "list":
            docs = store.list_documents(limit=50)
            lines = [f"- {d['path']} ({d['chunk_count']} chunks, collection={d.get('collection', 'default')})" for d in docs]
            console.print(Panel("\n".join(lines) or "No indexed documents.", title="Knowledge Documents"))
        elif sub == "index" and rest:
            target = (workspace_root / rest).resolve()
            if target.is_dir():
                count = 0
                for child in target.rglob("*"):
                    if child.is_file() and child.suffix.casefold() in KnowledgeStore.SUPPORTED_EXTENSIONS:
                        store.index_file(child.relative_to(workspace_root).as_posix())
                        count += 1
                console.print(f"[green]Indexed {count} file(s) from {rest}.[/green]")
            else:
                res = store.index_file(rest)
                console.print(f"[green]Indexed {res['path']} ({res['chunk_count']} chunks, {res['search_mode']}).[/green]")
        elif sub == "rebuild":
            docs = store.list_documents(limit=100)
            rebuilt = 0
            for d in docs:
                if not str(d["path"]).startswith(("http://", "https://")) and (workspace_root / d["path"]).is_file():
                    store.index_file(d["path"])
                    rebuilt += 1
            console.print(f"[green]Rebuilt {rebuilt} workspace document(s).[/green]")
        else:
            query = rest if sub == "search" else arg
            if not query:
                console.print("Usage: /knowledge [status|list|index <path>|search <query>|rebuild]")
                return True
            hits = store.search(query, limit=5, mode="hybrid")
            lines = [f"- [source: {h['path']}] {' '.join(h['text'].split())[:200]}" for h in hits]
            console.print(Panel("\n".join(lines) or "No matching knowledge passages.", title=f"Knowledge Search: {query}"))
        return True

    if cmd == "/skills":
        if arg.lower().startswith("match "):
            from core.pi_runtime import PiAgentRuntime
            from skills.selector import task_guidance
            request = arg[6:].strip()
            from tools.external.scout import profile_query
            if target := profile_query(request):
                console.print(f"Plugin candidate: Scout | Public profile lookup ({target[0]})")
                return True
            events = []
            task_guidance(arani_root, request, events.append)
            names = ", ".join(events[0]["skills"]) if events else "no matching guide"
            console.print(f"Skill candidates: {names} | Task lane: {PiAgentRuntime.classify_lane(request)}")
            return True
        from skills.manager import SkillManager
        skills = SkillManager(arani_root / "skills" / "library").list_skills()
        if arg:
            needle = arg.lower()
            skills = [s for s in skills if needle in s["name"].lower() or needle in s["description"].lower()]
        text = "\n".join(f"- {s['name']}: {s['description']}" for s in skills) or "No matching playbooks."
        console.print(Panel(text, title=f"Arani Playbooks ({len(skills)})", border_style="cyan"))
        console.print("[dim]Guide: `/learn <name>` to create a skill | `/learn drafts` to review drafts | `/learn restore <name>` to roll back.[/dim]")
        return True

    if cmd == "/harness":
        from core.harness_learning import ExperienceLibrary, infer_domain, propose_probe_compose

        lib = ExperienceLibrary(arani_root / "data" / "harness_library")
        parts = arg.split()
        if len(parts) >= 3 and parts[0].lower() == "forget":
            removed = lib.forget(parts[1], parts[2])
            console.print("[green]Lesson removed.[/green]" if removed else "[yellow]No matching lesson found.[/yellow]")
            return True
        if len(parts) >= 3 and parts[0].lower() == "promote":
            custom_name = parts[3] if len(parts) >= 4 else None
            try:
                skill_path = lib.promote_to_skill(
                    parts[1], parts[2], arani_root / "skills" / "library", skill_name=custom_name
                )
                console.print(f"[green]Promoted lesson to skill: {skill_path}[/green]")
            except Exception as exc:
                console.print(f"[red]Could not promote lesson: {exc}[/red]")
            return True
        if parts and parts[0].lower() == "report":
            from tools.harness_report import build_harness_report
            domain = parts[1] if len(parts) > 1 else None
            report = build_harness_report(lib, domain=domain)
            console.print(Panel(json.dumps(report, indent=2), title="Harness Outcome Report", border_style="cyan"))
            return True
        if parts and parts[0].lower() == "probe":
            probe_task = arg.split(maxsplit=1)[1].strip() if len(parts) > 1 else ""
            if not probe_task:
                console.print("[yellow]Usage: /harness probe <task> | /harness report [domain][/yellow]")
                return True
            from core.gateway import AraniGatewayHub

            hub = AraniGatewayHub(arani_root=arani_root)
            domain = infer_domain(probe_task)
            console.print(f"[cyan]Probing 2 harness variants for ({domain})...[/cyan]")
            res = propose_probe_compose(
                probe_task,
                lambda t, g: hub.handle_request(f"{t}\n\n[Harness Guidance]\n{g}", mode="agent"),
                library=lib,
                domain=domain,
                k=2,
            )
            probe_lines = [
                f"- {p['label']}: score={p['score']:.1f} ({p['status']}) — {p['evidence']}"
                for p in res["probes"]
            ]
            probe_lines.append(f"\nWinner: {res['best_label']} (score={res['best_score']:.1f})")
            if res.get("adopted_path"):
                probe_lines.append(f"Saved lesson: {res['adopted_path']}")
            console.print(Panel("\n".join(probe_lines), title="Harness Propose-Probe-Compose", border_style="cyan"))
            return True
        domain_filter = parts[0] if parts else None
        entries = lib.list_entries(domain=domain_filter)
        if not entries:
            console.print("[dim]No Harness2 lessons recorded yet.[/dim]")
            return True
        lines = [
            f"- [{e['domain']}] {e['task_id']} ({e['confidence']}): when {e['cue']} -> {e['lesson']}"
            for e in entries
        ]
        console.print(Panel("\n".join(lines), title=f"Harness Experience Library ({len(entries)})", border_style="cyan"))
        return True

    if cmd == "/learn":
        from skills.manager import SkillManager

        sm = SkillManager(arani_root / "skills" / "library")
        sub = arg.split(maxsplit=1)
        action = sub[0].lower() if sub else ""
        rest = sub[1].strip() if len(sub) > 1 else ""

        if action == "drafts":
            draft_parts = rest.split(maxsplit=1)
            draft_action = draft_parts[0].lower() if draft_parts else ""
            draft_target = draft_parts[1].strip() if len(draft_parts) > 1 else ""
            if draft_action == "approve" and draft_target:
                try:
                    res = sm.approve_draft(draft_target)
                    console.print(f"[green]Approved draft '{draft_target}' -> skill '{res['skill']['name']}'[/green]")
                except Exception as exc:
                    console.print(f"[red]Failed to approve draft: {exc}[/red]")
                return True
            if draft_action == "discard" and draft_target:
                res = sm.discard_draft(draft_target)
                if res.get("discarded"):
                    console.print(f"[green]Discarded draft '{draft_target}'.[/green]")
                else:
                    console.print(f"[yellow]Draft '{draft_target}' not found.[/yellow]")
                return True

            drafts = sm.list_drafts()
            lines = [f"- {d['draft_id']} ({d['name']}): {d['description']}" for d in drafts]
            console.print(Panel("\n".join(lines) or "No pending skill drafts.", title="Arani Skill Drafts", border_style="cyan"))
            return True

        if action == "restore":
            if not rest:
                console.print("[yellow]Usage: /learn restore <skill-name> [version-id][/yellow]")
                return True
            restore_parts = rest.split(maxsplit=1)
            target_name = restore_parts[0].strip()
            version_id = restore_parts[1].strip() if len(restore_parts) > 1 else None
            try:
                res = sm.restore_skill_version(target_name, version_id=version_id)
                console.print(f"[green]Restored skill '{res['name']}' from archive version '{res['version_id']}'.[/green]")
            except Exception as exc:
                console.print(f"[red]Failed to restore skill: {exc}[/red]")
            return True

        skill_name = arg.strip()
        if not skill_name:
            console.print(
                Panel(
                    "1. Enter a short kebab-case skill name (e.g. `code-audit`).\n"
                    "2. Arani captures recent steps or lets you enter instructions.\n"
                    "3. Confirm to save to `skills/library/<name>/SKILL.md` (or use `/learn drafts` / `/learn restore <name>`).",
                    title="Skill Authoring Guide",
                    border_style="cyan",
                )
            )
            skill_name = console.input("Skill name: ").strip()
        if not skill_name:
            console.print("[yellow]Usage: /learn <skill-name>[/yellow]")
            return True

        recent = [
            f"- {m.get('role', 'user')}: {str(m.get('content', '')).strip()}"
            for m in chat_history[-6:]
            if str(m.get("content", "")).strip()
        ]
        if recent:
            instructions = "## Learned Workflow\n" + "\n".join(recent)
        else:
            instructions = (
                console.input("Skill instructions: ").strip()
                or f"## Purpose\nExecute {skill_name} workflow."
            )

        description = f"Interactive skill learned for {skill_name}."
        if Confirm.ask(f"Save skill '{skill_name}' to skills/library?", default=True, console=console):
            try:
                res = sm.create_skill(
                    name=skill_name,
                    description=description,
                    instructions=instructions,
                    tags=["learned"],
                )
                saved_name = res.get("skill", {}).get("name", skill_name)
                console.print(f"[green]Saved skill '{saved_name}' to skills/library/{saved_name}/SKILL.md[/green]")
                console.print(f"[dim]Next: run `/skills {saved_name}` to inspect it, or ask Arani a task that uses it.[/dim]")
            except Exception as exc:
                console.print(f"[red]Failed to save skill: {exc}[/red]")
        else:
            console.print("[yellow]Skill creation cancelled.[/yellow]")
        return True

    if cmd == "/plugins":
        from integrations.plugins.manager import PluginManager
        pm = PluginManager(arani_root / "plugins", arani_root / "data" / "arani_plugins.json")
        sub = arg.split(maxsplit=1)
        action = sub[0].lower() if sub else "list"
        target_id = sub[1].strip() if len(sub) > 1 else ""
        if action == "list":
            items = pm.discover()
            slots = pm.get_slots()
            lines = [f"- [{'on' if p.enabled else 'off'}|{p.kind}] {p.plugin_id} ({p.version}): {p.description}" for p in items]
            lines.append(f"\nSlots: memory={slots.get('memory') or 'default'}, context-engine={slots.get('context-engine') or 'default'}")
            lines.append(
                "\nGuide:\n"
                "  - Create local plugin: `/plugins init <id>` -> `/plugins validate <id>` -> `/plugins enable <id>`\n"
                "  - Install local/zip:   `/plugins install <local-dir-or-zip>`\n"
                "  - Connect Zapier MCP:  `/connect zapier` (guided token setup) + `config.yaml` mcp.servers"
            )
            console.print(Panel("\n".join(lines), title="Arani Plugins", border_style="cyan"))
        elif action == "search":
            allow_net = bool(config.get("security", {}).get("allow_network", False)) if "config" in locals() else False
            hits = pm.search_registry(target_id, allow_network=allow_net)
            lines = [f"- {h.get('id')}: {h.get('description', '')} ({h.get('source', '')})" for h in hits]
            console.print(Panel("\n".join(lines) or "No matching plugins in registry.", title="Arani Plugin Registry", border_style="cyan"))
        elif action == "init" and target_id:
            path = pm.init_plugin(target_id)
            console.print(f"[green]Initialized plugin '{target_id}' at {path}[/green]")
            console.print(
                f"[dim]Next: 1) Edit {path}/plugin.py & arani.plugin.json  "
                f"2) `/plugins validate {target_id}`  3) `/plugins enable {target_id}`[/dim]"
            )
        elif action == "doctor":
            import yaml
            from tools.arani_tools import build_registry
            settings = yaml.safe_load((arani_root / "config.yaml").read_text(encoding="utf-8")) or {}
            registry = build_registry(config=settings)
            statuses = getattr(registry, "plugin_status", {})
            console.print_json(data={p.plugin_id: statuses.get(p.plugin_id, {"enabled": p.enabled, "loaded": False})
                                     for p in pm.discover()})
        elif action in ("install", "inspect") and target_id:
            from integrations.capability_onboarding import CapabilityOnboarding
            try:
                import yaml
                settings = yaml.safe_load((arani_root / "config.yaml").read_text(encoding="utf-8")) or {}
                allow_net = settings.get("security", {}).get("allow_network") is True
                service = CapabilityOnboarding(arani_root)
                matches = [row for row in pm.search_registry(target_id) if row["id"] == target_id]
                if matches and matches[0]["installed"]:
                    console.print_json(data=matches[0])
                    return True
                registered = bool(matches)
                if registered or (Path(target_id).is_file() and target_id.endswith(".zip")):
                    if action == "install" and Path(target_id).is_file():
                        if Confirm.ask("Install trusted local plugin archive?", default=False, console=console):
                            console.print_json(data=pm.install(target_id, approved=True))
                        return True
                    inspection = pm.inspect_repository(target_id, allow_network=allow_net)
                else:
                    inspection = service.inspect("auto", target_id, allow_network=allow_net)
                console.print_json(data=inspection)
                if action == "inspect" or not inspection.get("valid"):
                    return True
                if Confirm.ask("Trust and install this source at the displayed revision? Setup and plugins can run local code",
                               default=False, console=console):
                    options = dict(allow_network=allow_net, approved=True, approved_revision=inspection.get("revision"))
                    result = (pm.install(target_id, **options) if registered else
                              service.install("auto", inspection["source"], **options))
                    console.print_json(data=result)
            except Exception as exc:
                console.print(Text(f"Repository {action} failed: {exc}", style="red"))
        elif action == "uninstall" and target_id:
            res = pm.uninstall(target_id)
            console.print(f"[yellow]Uninstalled plugin '{res['plugin_id']}'[/yellow]")
        elif action == "slot" and target_id:
            parts_slot = target_id.split(maxsplit=1)
            slot_name = parts_slot[0]
            pid = parts_slot[1].strip() if len(parts_slot) > 1 else None
            slots = pm.set_slot(slot_name, pid)
            console.print(f"[green]Updated slots: {slots}[/green]")
        elif action in {"enable", "disable"} and target_id:
            try:
                console.print_json(data=pm.set_enabled(target_id, action == "enable"))
            except (ValueError, OSError) as exc:
                console.print(Text(str(exc), style="red"))
        elif action == "validate" and target_id:
            res = pm.validate(target_id)
            console.print(Panel(json.dumps(res, indent=2), title=f"Plugin Validate: {target_id}", border_style="green" if res.get("valid") else "red"))
        else:
            console.print("[yellow]Usage: /plugins [list|doctor|search <q>|init <id>|inspect <spec>|install <spec>|uninstall <id>|slot <memory|context-engine> [id]|enable <id>|disable <id>|validate <id>][/yellow]")
        return True

    if cmd == "/cron":
        from core.scheduler.store import SchedulerStore
        jobs = SchedulerStore(arani_root / "data" / "arani_scheduler.db").list_jobs()
        text = "\n".join(f"- [{j.status}] {j.job_id}: {j.name} ({j.schedule_type})" for j in jobs[:15]) or "No scheduled tasks."
        console.print(Panel(text, title="Arani Scheduled Tasks", border_style="yellow"))
        return True

    if cmd == "/undo":
        import subprocess as _sp
        _r = _sp.run(["git", "stash", "pop"], cwd=str(arani_root), capture_output=True, text=True)
        if _r.returncode == 0:
            console.print("[green]/undo: Restored previous state from shadow checkpoint.[/green]")
        else:
            console.print(f"[yellow]/undo: Nothing to undo or error: {_r.stderr.strip()}[/yellow]")
        return True

    if cmd == "/resume":
        session_id = arg or "latest"
        try:
            sid = _resume_session_into_history(arani_root, session_id, chat_history)
            if sid:
                console.print(f"[green]Resumed session {sid}[/green]")
            else:
                console.print("[yellow]No sessions to resume.[/yellow]")
        except Exception as e:
            console.print(f"[yellow]Resume failed: {e}[/yellow]")
        return True

    if cmd == "/compress":
        before = len(chat_history)
        if before > 4:
            del chat_history[:-4]
        console.print(f"[green]Compressed chat history: {before} -> {len(chat_history)} messages.[/green]")
        return True

    if cmd == "/usage":
        info = model_router.get_model_info()
        state = session_state or {}
        console.print(
            Panel(
                f"History messages: {len(chat_history)}\n"
                f"Active tier:      {info.get('current_model')}\n"
                f"Think mode:       {state.get('think', False)}\n"
                f"Fast mode:        {state.get('fast', False)}\n"
                f"Verbose mode:     {state.get('verbose', False)}",
                title="Arani Session Usage",
                border_style="cyan",
            )
        )
        return True

    if cmd in {"/think", "/fast", "/verbose"}:
        key = cmd[1:]
        arg_lower = arg.lower()
        inline_prompt = ""
        if arg_lower in {"on", "enable", "true"}:
            new_state = True
        elif arg_lower in {"off", "disable", "false"}:
            new_state = False
        elif arg:
            new_state = True
            inline_prompt = arg
        else:
            new_state = not (session_state.get(key, False) if session_state is not None else False)
        if session_state is not None:
            session_state[key] = new_state
            console.print(f"[cyan]{cmd} mode: {'ON' if new_state else 'OFF'}[/cyan]")
        else:
            console.print(f"[cyan]{cmd} mode {'ON' if new_state else 'OFF'} (this session).[/cyan]")
        return inline_prompt or True

    if cmd == "/theme":
        key = (arg or "default").lower()
        if session_state is not None:
            session_state["theme"] = key
        console.print(f"[cyan]Theme '{key}' active.[/cyan]")
        return True

    if cmd == "/studio":
        studio_dir = arani_root / "integrations" / "open-higgsfield"
        if arg == "start":
            import shutil
            import subprocess
            from integrations.plugins.manager import PluginManager
            manager = PluginManager(arani_root / "plugins", arani_root / "data/arani_plugins.json")
            if not any(p.plugin_id == "open-higgsfield" and p.enabled for p in manager.discover()):
                console.print("OpenHiggsfield plugin disabled or missing.")
                return True
            node = shutil.which("node")
            script = studio_dir / "node_modules/next/dist/bin/next"
            if not node or not script.is_file():
                console.print("Install Node.js and run npm ci in integrations/open-higgsfield first.")
                return True
            console.print("Starting Studio at http://127.0.0.1:3000. Press Ctrl+C to stop.")
            try:
                mode = "start" if (studio_dir / ".next/BUILD_ID").is_file() else "dev"
                code = subprocess.call([node, str(script), mode, "--hostname", "127.0.0.1", "--port", "3000"], cwd=studio_dir)
                if code:
                    console.print(f"Studio exited with code {code}.")
            except KeyboardInterrupt:
                console.print("Studio stopped.")
            return True
        if not studio_dir.is_dir():
            console.print("[yellow]OpenHiggsfield studio is not installed in integrations/open-higgsfield.[/yellow]")
            return True
        console.print(
            Panel(
                f"OpenHiggsfield Studio installed at: {studio_dir}\n"
                "Launch: /studio start (http://127.0.0.1:3000)\n"
                "Use Add key in Studio. For Arani API access run `/connect higgsfield` to store ARANI_HIGGSFIELD_KEY & HF_API_BASE_URL for agent tools (`higgsfield_generate`, `higgsfield_status`).",
                title="OpenHiggsfield Studio",
                border_style="cyan",
            )
        )
        return True

    if cmd == "/rollback":
        steps = int(arg) if arg.isdigit() else 1
        target_file = None if arg.isdigit() or not arg else arg
        from core.checkpoints import CheckpointManager
        cm = CheckpointManager(arani_root / "workspace" / "projects" / ".arani_checkpoints")
        try:
            restored = cm.rollback(steps=steps, target_file=target_file)
        except (ValueError, OSError) as exc:
            console.print(f"Rollback stopped: {exc}", markup=False)
            return True
        if restored:
            console.print(f"[green]/rollback: Restored {len(restored)} checkpoint(s).[/green]")
        else:
            console.print("[yellow]/rollback: No matching checkpoints found.[/yellow]")
        return True

    if cmd == "/board":
        from core.kanban import KanbanBoard
        cards = KanbanBoard(arani_root / "data" / "arani_kanban.db").list_cards()
        lines = [f"- [{c['status']}] {c['card_id']}: {c['title']} ({c['assignee'] or 'unassigned'})" for c in cards[:20]]
        console.print(Panel("\n".join(lines) or "Board is empty.", title="Arani Kanban Board", border_style="cyan"))
        return True

    if cmd == "/dream":
        from memory.manager import MemoryManager as _MM
        res = _MM(db_path=arani_root / "memory" / "arani_memory.db").consolidate_dreams()
        console.print(
            f"[green]Consolidated {res['consolidated']} memories ({res.get('promoted', 0)} promoted to MEMORY.md) -> {res['path']}[/green]"
        )
        return True

    if cmd == "/steer":
        if not arg:
            console.print("[yellow]Usage: /steer <guidance>[/yellow]")
            return True
        chat_history.append({"role": "user", "content": f"[STEERING GUIDANCE] {arg}"})
        console.print(f"[green]Steering guidance queued: {arg}[/green]")
        return True

    if cmd == "/goal":
        if not arg:
            console.print("[yellow]Usage: /goal <objective>[/yellow]")
            return True
        console.print(f"[cyan]Starting bounded /goal loop (max 5 iterations): {arg}[/cyan]")
        orch = OrchestratorAgent(
            arani_agent_options={
                "arani_upgrade_approval_callback": _approve_arani_upgrade,
            },
            risk_approval_callback=_approve_supervisor_action,
            max_review_cycles=1,
        )
        for idx in range(1, 6):
            res = orch.run(f"{arg} (iteration {idx}/5)")
            status = res.get("status", "completed") if isinstance(res, dict) else "completed"
            console.print(f"[dim]/goal iteration {idx}: {status}[/dim]")
            if status in {"completed", "unsupported"}:
                break
        return True

    if cmd == "/connect":
        service = arg.strip().lower()
        if not service:
            table = Table(title="Arani Service Connections", border_style="cyan")
            table.add_column("Service", style="bold")
            table.add_column("Status")
            table.add_column("Required Env Vars", style="dim")
            for svc, configured in service_status().items():
                status_text = "[green]configured[/green]" if configured else "[yellow]not set[/yellow]"
                table.add_row(svc, status_text, ", ".join(SUPPORTED_SERVICES[svc]))
            table.add_row("gmail", "authorized" if os.getenv("ARANI_GMAIL_ACCESS_TOKEN") else "not connected", "Browser authorization")
            console.print(table)
            console.print("[dim]Use /connect gmail to authorize inbox reading in your browser.[/dim]")
            return True

        from core.oauth_connect import OAUTH_PROVIDERS, start_browser_oauth
        if service in {"gmail", "google mail"}:
            service = "gmail"
        if service in OAUTH_PROVIDERS:
            console.print(f"[cyan]Connecting {OAUTH_PROVIDERS[service].name}...[/cyan]")
            oauth_res = start_browser_oauth(service, arani_root)
            if oauth_res.get("ok"):
                console.print(f"[green]Connected {oauth_res['provider']} and saved {oauth_res['saved_env']} to .env.[/green]")
                return True
            if oauth_res.get("needs_client_id"):
                import webbrowser
                url = {
                    "gmail": "https://mail.google.com/",
                    "google": "https://myaccount.google.com/",
                    "gcal": "https://calendar.google.com/",
                    "github": "https://github.com/",
                    "notion": "https://www.notion.so/",
                }[service]
                opened = webbrowser.open(url, new=2)
                console.print(f"Opened {url}" if opened else f"Open {url}")
                console.print("Browser access only. Arani has no API authorization yet.")
                if service in {"gmail", "google", "gcal"}:
                    console.print("Install the Google Desktop client JSON at ~/.arani/google-client.json once, "
                                  f"then run /connect {service}.")
                else:
                    console.print(f"Configure {oauth_res['client_id_env']} and {oauth_res['client_secret_env']} "
                                  f"once, then run /connect {service}.")
                return True
            else:
                console.print(f"[red]OAuth failed: {oauth_res.get('error')}[/red]")
                return True

        if service not in SUPPORTED_SERVICES:
            from core.env_setup import integration_setup_guide
            guide_info = integration_setup_guide(service)
            console.print(Panel(guide_info["answer"], title=f"How to add {service} to Arani", border_style="yellow"))
            return True

        guide = SERVICE_GUIDES.get(service)
        if guide:
            console.print(Panel(guide, title=f"How to get your {service} credentials", border_style="cyan"))

        for env_key in SUPPORTED_SERVICES[service]:
            is_secret = any(tok in env_key.lower() for tok in ("token", "pass", "secret", "key"))
            try:
                val = Prompt.ask(f"{env_key}", password=is_secret, console=console).strip()
            except (EOFError, KeyboardInterrupt):
                console.print("[yellow]Credential setup cancelled.[/yellow]")
                return True
            if not val:
                console.print(f"[dim]Skipped {env_key} (empty input).[/dim]")
                continue
            try:
                save_env_var(arani_root, env_key, val)
                console.print(f"[green]Saved {env_key} to .env.[/green]")
            except ValueError as exc:
                console.print(f"[red]Failed to save {env_key}: {exc}[/red]")
        return True

    import difflib
    matches = [c for c in _SLASH_COMMANDS if c.startswith(cmd)] or difflib.get_close_matches(cmd, _SLASH_COMMANDS, n=3, cutoff=0.5)
    hint = f" Did you mean {', '.join(matches)}?" if matches else ""
    console.print(f"[yellow]Unknown command '{cmd}'.{hint} Type /help for options.[/yellow]")
    return True


def _run_cli(mcp_manager=None, resume_session=None):
    arani_root = Path(__file__).resolve().parent
    load_local_env(arani_root)
    console.print(
        Panel(
            "ARANI\nLocal AI Coding Agent — Terminal First\nType /help for slash commands or 'exit' to quit.",
            border_style="cyan",
        )
    )

    router = AraniRouter()

    # Load config for model router
    config_path = arani_root / "config.yaml"
    with config_path.open("r", encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}

    model_router = ModelRouter(config)
    chat_history: list[dict[str, str]] = []
    session_state: dict[str, bool] = {"think": False, "fast": False, "verbose": False}
    mem_manager = None
    session_started = False
    from memory.terminal import enabled, recall, record_turn
    if enabled(config):
        try:
            from memory.manager import MemoryManager
            from memory.arani_profile import AraniProfileStore
            mem_manager = MemoryManager(db_path=arani_root / "memory" / "arani_memory.db")
            AraniProfileStore(arani_root / "memory")
        except Exception:
            mem_manager = None

    if resume_session:
        try:
            sid = _resume_session_into_history(arani_root, resume_session, chat_history)
            if sid:
                console.print(f"[green]Resumed session: {sid}[/green]")
            else:
                console.print("[yellow]No sessions to resume.[/yellow]")
        except Exception as e:
            console.print(f"[yellow]Could not resume session: {e}[/yellow]")


    # Start skill curator background review
    _curator = None
    try:
        from skills.curator import SkillCurator
        _curator = SkillCurator(arani_root / "skills" / "library")
        _curator.run_background_review()
    except Exception:
        _curator = None

    try:
        llm = AraniLLM()
    except ConnectionError as e:
        console.print(
            Panel(
                str(e),
                title="[red]Foundry Local Not Available[/red]",
                border_style="red",
            )
        )
        return
    except Exception as e:
        console.print(
            Panel(
                f"[red]Error initializing Arani:[/red]\n{str(e)}",
                border_style="red",
            )
        )
        return

    def _llm_for_intent(request_type=None, role=None, model_override=None):
        return model_router.get_client(request_type=request_type or RequestType.UNCLEAR,
                                       role=role, model_override=model_override, llm_cls=AraniLLM)

    streamed_response = False

    def _cli_chat_handler(
        *,
        intent: str,
        prompt: str,
        history: list[dict[str, str]],
        constraints: list[str],
        system_prompt: str,
        llm,
        model: str,
    ) -> str:
        nonlocal streamed_response
        del model
        grounded_prompt = (system_prompt + "\nAnswer only the latest user request. Start with the answer. "
                           "Do not repeat instructions, invent project history, or write the user's next turn.")
        if mem_manager is not None and getattr(llm, "is_local_endpoint", lambda: False)():
            try:
                memory_hint = recall(mem_manager, prompt, config, history=chat_history)
            except Exception:
                memory_hint = ""
                console.print("[dim]Local memory recall unavailable.[/dim]")
            if memory_hint:
                grounded_prompt += "\n\n" + memory_hint
        if session_state.get("think"):
            grounded_prompt += "\nThink carefully before answering."
        from core.pi_runtime import is_large_model as _is_large_model
        large_chat = _is_large_model(llm, config)
        if intent == "QUESTION":
            temperature = 0.15 if not session_state.get("think") else 0.25
            max_tokens = 1800 if session_state.get("think") else (1500 if large_chat else 900)
        else:
            temperature = (
                0.2 if session_state.get("fast")
                else 0.4 if session_state.get("think")
                else 0.35
            )
            max_tokens = (
                300 if session_state.get("fast")
                else 2000 if session_state.get("think")
                else (1500 if large_chat else 600)
            )
        if session_state.get("verbose"):
            console.print(
                f"[dim][verbose] intent={intent} temperature={temperature} "
                f"max_tokens={max_tokens} theme={session_state.get('theme', 'default')}[/dim]"
            )
        messages = chat_history[-10:] + [{"role": "user", "content": prompt}]
        if hasattr(llm, "chat"):
            if hasattr(console, "push_render_hook") and not constraints:
                streamed_response = True
                return _stream_chat_response(
                    llm,
                    messages,
                    grounded_prompt,
                    temperature,
                    max_tokens,
                    "Arani" if intent == "CHAT" else "Arani Answer",
                    "green" if intent == "CHAT" else "blue",
                    console,
                )
            response = _response_or_notice(llm.chat(
                messages=messages,
                system_prompt=grounded_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
            ))
        else:
            response = _response_or_notice(llm.generate(
                prompt=prompt,
                system_prompt=grounded_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
            ))
        return str(response)

    def _cli_task_handler(*, text: str, routing: dict, model: str, constraints: list[str]):
        from core.scheduler.runtime import set_interactive_busy
        set_interactive_busy(True)
        try:
            return _cli_task_handler_impl(text=text, routing=routing, model=model, constraints=constraints)
        finally:
            set_interactive_busy(False)

    def _cli_task_handler_impl(*, text: str, routing: dict, model: str, constraints: list[str]):
        del constraints
        if routing.get("feature") == "web_research_deep":
            if not config.get("security", {}).get("allow_network", False):
                return {
                    "status": "unsupported",
                    "answer": (
                        "Web search is blocked because `security.allow_network` is `false` in `config.yaml`. "
                        "Set it to true, with `web_research_enabled: true`, and restart Arani to allow public search."
                    ),
                }
            if config.get("security", {}).get("web_research_enabled", False):
                try:
                    from tools.research_workflow import ResearchWorkflow
                    query = (_search_variants(text) or [text])[0]
                    res = ResearchWorkflow().research_topic_ai(query)
                    if isinstance(res, dict) and res.get("report"):
                        urls = "\n".join(
                            f"[{s['id']}] {s.get('title', '')} - {s.get('url', '')}"
                            for s in res.get("sources", [])
                            if s.get("retrieved")
                        )
                        answer = res["report"] + "\n\nSources:\n" + urls
                        if res.get("quality_warnings"):
                            answer += "\n\nNote: " + " ".join(res["quality_warnings"])
                        return {"status": "completed", "answer": answer}
                except Exception as exc:
                    console.print(f"[yellow][Arani] Deep research fallback to agent loop: {exc}[/yellow]")

        if routing.get("feature") == "web_research":
            if not config.get("security", {}).get("allow_network", False):
                return {
                    "status": "unsupported",
                    "answer": (
                        "Web search is blocked because `security.allow_network` is `false` in `config.yaml`. "
                        "Set it to true, with `web_research_enabled: true`, and restart Arani to allow public search."
                    ),
                }
            if config.get("security", {}).get("web_research_enabled", False):
                try:
                    from tools.web_intelligence import WebIntelligence
                    from core.router import _SEARCH_REQUEST_PATTERN
                    search_query = text
                    if (
                        re.search(r"\b(?:search\s+(?:in\s+)?the\s+internet|search\s+online|look\s+it\s+up)\b", text, re.IGNORECASE)
                        and len(text.split()) <= 12
                    ):
                        prev_user = next(
                            (str(item.get("content", "")) for item in reversed(chat_history) if item.get("role") == "user"),
                            "",
                        )
                        if prev_user.strip():
                            search_query = prev_user.strip()
                    else:
                        stripped = _SEARCH_REQUEST_PATTERN.sub("", search_query, count=1).strip(" ,:?-")
                        if stripped:
                            search_query = stripped
                    console.print(f"[dim][Arani] Searching the web with chat model for: {search_query}[/dim]")
                    web = WebIntelligence()
                    search_res = {}
                    for variant in _search_variants(search_query):
                        search_res = web.web_search(variant, max_results=5)
                        if isinstance(search_res, dict) and search_res.get("results"):
                            search_query = variant
                            break
                    results_list = search_res.get("results", []) if isinstance(search_res, dict) else []
                    if results_list:
                        numbered_sources = [
                            {
                                "index": idx,
                                "title": str(r.get("title") or "").strip(),
                                "url": str(r.get("url") or "").strip(),
                                "snippet": str(r.get("snippet") or "").strip(),
                            }
                            for idx, r in enumerate(results_list[:5], 1)
                            if r.get("url")
                        ]
                        snippets = "\n".join(
                            f"[{s['index']}] {s['title']} ({s['url']}): {s['snippet']}"
                            for s in numbered_sources
                        )
                        fast_llm = _llm_for_intent(RequestType.CHAT)
                        web_sys = (
                            "You are Arani. Answer using ONLY the web search results below. "
                            "Write 3 to 5 short bullet points. End every bullet with the number of the source "
                            "it came from, like [2]. If the results do not contain the answer, say so."
                        )
                        web_prompt = f"Question: {search_query}\n\nWeb Search Results:\n{snippets}"
                        answer = (
                            fast_llm.chat(messages=[{"role": "user", "content": web_prompt}], system_prompt=web_sys, temperature=0.2, max_tokens=700)
                            if hasattr(fast_llm, "chat")
                            else fast_llm.generate(prompt=web_prompt, system_prompt=web_sys, temperature=0.2, max_tokens=700)
                        )
                        if not re.search(r"\[\d+\]", str(answer)):
                            answer = f"{answer}\n\n(Inline citations missing; see sources below.)"
                        return {
                            "status": "completed",
                            "answer": str(answer),
                            "sources": numbered_sources,
                        }
                    else:
                        return {
                            "status": "completed",
                            "answer": (
                                "Web search returned no results"
                                + (
                                    f" ({search_res.get('error')})"
                                    if isinstance(search_res, dict) and search_res.get("error")
                                    else ""
                                )
                                + ". Try rephrasing, or ask me to run a deeper research task."
                            ),
                        }
                except Exception as exc:
                    console.print(f"[yellow][Arani] Fast web search fallback to agent loop: {exc}[/yellow]")

        console.print("[yellow][Arani] Action request detected. Checking available tools...[/yellow]")
        if model_router.switching_enabled:
            console.print(f"[yellow][Arani] Switched to task model: {model_router.current_model}[/yellow]")
        from core.workflow_evidence import user_requested_code_change, user_requested_test_execution, user_requested_workspace_mutation
        if user_requested_workspace_mutation(text):
            _create_shadow_checkpoint(arani_root)

        task_input = text
        if chat_history and re.search(
            r"\b(?:that\s+\w+|above|earlier|previous|from\s+before)\b",
            text,
            re.IGNORECASE,
        ):
            last_assistant = next(
                (str(item.get("content", "")) for item in reversed(chat_history) if item.get("role") == "assistant"),
                "",
            )
            if last_assistant.strip():
                task_input = f"{text}\n\n[Previous Assistant Content]\n{last_assistant[:2000]}"

        use_pi = str((config.get("agent") or {}).get("runtime") or "").strip().lower() == "pi"
        if use_pi and not user_requested_code_change(text) and not user_requested_test_execution(text) and mcp_manager is None and not (
            user_authorized_scheduler_operations(text)
            or user_authorized_memory_operations(text)
            or user_authorized_integration_operations(text)
            or user_authorized_skill_operations(text)
            or user_authorized_plugin_operations(text)
        ):
            from core.pi_runtime import PiAgentRuntime
            return PiAgentRuntime(
                llm=_llm_for_intent(RequestType.TASK, model_override=model),
                approval_callback=_approve_supervisor_action,
                config=config,
                arani_root=arani_root,
            ).run(task_input)

        if (
            mcp_manager is not None
            or user_authorized_scheduler_operations(text)
            or user_authorized_memory_operations(text)
            or user_authorized_integration_operations(text)
            or user_authorized_skill_operations(text)
            or user_authorized_plugin_operations(text)
        ):
            agent = AraniAgent(
                mcp_manager=mcp_manager,
                mcp_approval_callback=_approve_mcp_tool,
                arani_upgrade_approval_callback=_approve_arani_upgrade,
            )
            return agent.run(task_input)

        orchestrator = OrchestratorAgent(
            arani_agent_options={
                "arani_upgrade_approval_callback": _approve_arani_upgrade,
            },
            risk_approval_callback=_approve_supervisor_action,
            max_review_cycles=1,
        )
        return orchestrator.run(task_input)

    from core.gateway import AraniGatewayHub

    interaction_hub = AraniGatewayHub(
        approval_callback=_approve_supervisor_action,
        arani_root=arani_root,
        config=config,
        llm_factory=_llm_for_intent,
    )
    interaction_hub.model_router = model_router
    interaction_hub.intent_router = router
    conversation_id = str(uuid.uuid4())
    for message in chat_history:
        interaction_hub.constraint_ledger.append_message(
            conversation_id,
            message.get("role", ""),
            message.get("content", ""),
        )

    console.print("[green]Arani is ready.[/green]")

    # Show model info
    if model_router.switching_enabled:
        console.print(f"[dim]Chat model: {model_router.chat_model}[/dim]")
        console.print(f"[dim]Task model: {model_router.task_model} (loaded on demand)[/dim]")
    else:
        console.print(f"[dim]Single model mode: {model_router.chat_model}[/dim]")

    console.print("Intent-aware mode enabled. Type '/help' for commands.")
    console.print("Enter a task or type 'exit' to quit.\n")

    while True:
        try:
            try:
                user_input = _read_user_input(console)
            except (EOFError, StopIteration):
                user_input = "exit"

            if user_input.lower() in {"exit", "quit"}:
                if mem_manager is not None and session_started:
                    try:
                        mem_manager.end_session("completed", mem_manager.active_session.summary)
                    except Exception:
                        pass
                console.print("[yellow]Arani shutting down.[/yellow]")
                break

            if not user_input:
                continue

            if mem_manager is not None and not session_started and not user_input.startswith("/"):
                try:
                    mem_manager.start_session("Interactive Arani Terminal Session")
                    session_started = True
                except Exception:
                    pass

            if user_input.lower() in {"cls", "clear"}:
                console.clear()
                continue

            if user_input.startswith("/crawl "):
                user_input = user_input[1:]
            elif user_input.startswith("/"):
                handled = _handle_slash_command(user_input, model_router, chat_history, llm, arani_root, session_state=session_state)
                if not isinstance(handled, str):
                    continue
                user_input = handled

            nl_cmd = _resolve_nl_slash_intent(user_input)
            if nl_cmd is not None:
                _handle_slash_command(
                    nl_cmd,
                    model_router,
                    chat_history,
                    llm,
                    arani_root,
                    session_state=session_state,
                )
                continue

            mode_match = re.match(
                r"^\s*(?:please\s+)?(?:(?:turn|switch)\s+(on|of+)|(enable|disable))\s+(?:the\s+)?(fast|think|verbose)\s+mode[\s!?.]*$",
                user_input,
                re.IGNORECASE,
            )
            if mode_match:
                verb = (mode_match.group(1) or mode_match.group(2) or "").lower()
                mode_name = mode_match.group(3).lower()
                enabled = verb in {"on", "enable"}
                session_state[mode_name] = enabled
                console.print(f"[cyan]/{mode_name} mode: {'ON' if enabled else 'OFF'}[/cyan]")
                continue

            def _cli_event_callback(event: dict) -> None:
                etype = event.get("type")
                if etype == "routed":
                    console.print("[dim][Arani] Understanding intent...[/dim]")
                    console.print(f"[dim][Arani] Intent detected: {event.get('intent', 'CLARIFY')}[/dim]")
                    if model_router.switching_enabled and event.get("intent") == "TASK":
                        console.print("[yellow][Arani] Loading task execution model...[/yellow]")
                elif etype == "model_selected" and model_router.switching_enabled:
                    console.print(f"[yellow][Arani] Switched to task model: {event.get('model')}[/yellow]")
                elif etype == "skills_selected":
                    console.print("[dim]  [skill] " + ", ".join(event["skills"]) + "[/dim]")
                elif etype == "step_started":
                    console.print(f"[dim]  -> Step {event.get('step')}/{event.get('max_steps')}[/dim]")
                elif etype == "tool_executed":
                    console.print(f"[dim]  [tool] {event.get('tool')}: {event.get('status')}[/dim]")
                elif etype == "token_delta":
                    sys.stdout.write(str(event.get("delta", "")))
                    sys.stdout.flush()

            def _render_panel(body: str, *, title: str, border_style: str) -> None:
                renderable = body
                if hasattr(console, "push_render_hook"):
                    from rich.markdown import Markdown
                    renderable = Markdown(body)
                console.print(Panel(renderable, title=title, border_style=border_style))

            def _format_task_report(res: object) -> tuple[str, str]:
                if isinstance(res, str):
                    return res, ""
                if not isinstance(res, dict):
                    return str(res), ""
                if session_state.get("verbose"):
                    return json.dumps(res, indent=2, ensure_ascii=False, default=str), ""
                status = str(res.get("status") or "completed")
                lines: list[str] = []
                answer = res.get("answer") or res.get("result")
                if answer:
                    lines.append(str(answer).strip())
                sources = list(res.get("sources") or [])
                executions = res.get("execution") or []
                tool_ev = []
                for ex in executions:
                    out = ex.get("output")
                    if isinstance(out, dict):
                        tool_ev.extend(out.get("tool_evidence") or [])
                if not sources and tool_ev:
                    seen_urls: set[str] = set()
                    for ev in tool_ev:
                        if ev.get("tool") in {"web_search", "fetch_webpage", "render_webpage", "research_topic", "research_topic_ai"}:
                            for found_url in re.findall(r"https?://[^\s\"'<>)\]]+", str(ev.get("arguments", "")) + " " + str(ev.get("result", ""))):
                                if found_url not in seen_urls:
                                    seen_urls.add(found_url)
                                    sources.append(found_url)
                if sources:
                    formatted_sources = []
                    for i, s in enumerate(sources[:8], 1):
                        if isinstance(s, dict):
                            u = str(s.get("url") or "").strip()
                            t = str(s.get("title") or "").strip()
                            formatted_sources.append(f"[{i}] {t} — {u}" if t and u else f"[{i}] {u or t}")
                        else:
                            formatted_sources.append(f"[{i}] {s}")
                    lines.append("\n**Sources:**\n" + "\n".join(formatted_sources))
                if executions and not answer:
                    for ex in executions:
                        agent_nm = ex.get("agent_name", "Agent")
                        st = ex.get("status", "")
                        out = ex.get("output")
                        detail = out.get("result", "") if isinstance(out, dict) else str(out or "")
                        lines.append(f"- **{agent_nm}** (`{st}`): {str(detail)[:300]}")
                if not lines:
                    lines.append(f"Task status: `{status}`")
                ok_n = sum(1 for t in tool_ev if t.get("status") == "success")
                err_n = sum(1 for t in tool_ev if t.get("status") == "failed")
                meta = f" · {len(tool_ev)} tools ({ok_n} ok, {err_n} err)" if tool_ev else ""
                if sources:
                    meta += f" · {len(sources)} sources"
                return "\n".join(lines), meta

            from core.frontdoor import handle_message as _frontdoor_handle
            streamed_response = False
            turn_start = time.perf_counter()
            response = _frontdoor_handle(
                user_input,
                "cli",
                "local",
                hub=interaction_hub,
                event_callback=_cli_event_callback,
                chat_handler=_cli_chat_handler,
                task_handler=(None if config.get("agent", {}).get("runtime") == "pi" else _cli_task_handler),
            )
            turn_elapsed = time.perf_counter() - turn_start
            intent = response.get("intent", "CLARIFY")
            result = response.get("result")
            if mem_manager is not None and session_started:
                try:
                    record_turn(mem_manager, user_input, config, intent=intent, status=response.get("status"))
                except Exception:
                    console.print("[dim]Could not update local memory.[/dim]")
            active_tier = response.get("source_label") or response.get("model") or model_router.current_model

            if intent in {"CHAT", "QUESTION"}:
                answer = str(response.get("answer", ""))
                if not streamed_response:
                    _render_panel(
                        answer,
                        title="Arani" if intent == "CHAT" else "Arani Answer",
                        border_style="green" if intent == "CHAT" else "blue",
                    )
                console.print(f"[dim]─ {turn_elapsed:.1f}s · {intent} · {active_tier} ─[/dim]")
                chat_history.extend([
                    {"role": "user", "content": user_input},
                    {"role": "assistant", "content": answer},
                ])
                del chat_history[:-16]
                continue

            if intent == "CLARIFY":
                clarify_body = str(response.get("answer", "Could you clarify what you want Arani to do?"))
                _render_panel(
                    clarify_body,
                    title="Clarification Required",
                    border_style="yellow",
                )
                console.print(f"[dim]─ {turn_elapsed:.1f}s · CLARIFY · {active_tier} ─[/dim]")
                chat_history.extend([
                    {"role": "user", "content": user_input},
                    {"role": "assistant", "content": clarify_body},
                ])
                del chat_history[:-16]
                continue

            if intent != "TASK":
                cmd_body = str(response.get("answer") or "").strip()
                if cmd_body:
                    _render_panel(
                        cmd_body,
                        title="Arani" if intent == "COMMAND" else f"Arani ({intent})",
                        border_style="cyan",
                    )
                    console.print(f"[dim]─ {turn_elapsed:.1f}s · {intent} · {active_tier} ─[/dim]")
                    chat_history.extend([
                        {"role": "user", "content": user_input},
                        {"role": "assistant", "content": cmd_body},
                    ])
                    del chat_history[:-16]
                continue

            if intent == "TASK":
                report_body, task_meta = _format_task_report(result)
                task_status = (
                    result.get("status")
                    if isinstance(result, dict) and result.get("status")
                    else None
                ) or response.get("status") or "completed"
                if task_status == "completed" and (
                    "stopped (incomplete)" in report_body.lower()
                    or "encountered a model error" in report_body.lower()
                    or "unexpected agent error" in report_body.lower()
                ):
                    task_status = "incomplete"
                _render_panel(
                    report_body,
                    title=f"Arani Report ({task_status})",
                    border_style="green" if task_status == "completed" else ("yellow" if task_status in {"partial", "needs_review"} else "cyan"),
                )
                runtime_name = (
                    result.get("agent")
                    if isinstance(result, dict) and result.get("agent")
                    else "OrchestratorAgent"
                )
                console.print(f"[dim]─ {turn_elapsed:.1f}s · TASK ({task_status}) · {active_tier} · {runtime_name}{task_meta} ─[/dim]")
                chat_history.extend([
                    {"role": "user", "content": user_input},
                    {"role": "assistant", "content": str(response.get("answer", ""))},
                ])
                del chat_history[:-16]
                if _curator is not None:
                    try:
                        _curator.record_task_completion()
                    except Exception:
                        pass

                if isinstance(result, dict) and result.get("status") in {"unsupported", "failed", "incomplete"}:
                    try:
                        from core.capability_resolver import CapabilityGapResolver
                        resolver = CapabilityGapResolver(arani_root)
                        diag = resolver.diagnose(user_input, result)
                        if diag.get("needs_learning"):
                            console.print(f"[yellow][Arani] Capability gap ({diag['status']}): {diag['proposal']}[/yellow]")
                            if Confirm.ask("Grant permission to save an adaptive plan/playbook for this capability?", default=False, console=console):
                                if diag["suggested_kind"] == "feature_integration":
                                    plan_out = resolver.create_gap_integration_plan(
                                        source_ref="user_request",
                                        goal=user_input,
                                        feature_name=user_input[:60],
                                        approved=True,
                                    )
                                    console.print(f"[green]Integration plan queued: {plan_out['plan']['plan_id']}[/green]")
                                else:
                                    slug = "learned-" + "".join(c if c.isalnum() else "-" for c in user_input.lower()[:28]).strip("-")
                                    note = console.input("[bold cyan]Describe the steps/instructions Arani should learn: [/bold cyan]").strip()
                                    if note:
                                        resolver.apply_user_teaching(name=slug, task=user_input, instructions=note, approved=True)
                                        console.print(f"[green]Learned new Arani playbook '{slug}'.[/green]")
                    except (EOFError, KeyboardInterrupt, Exception):
                        pass
                continue

        except KeyboardInterrupt:
            if mem_manager is not None and mem_manager.active_session:
                try:
                    mem_manager.end_session("interrupted", mem_manager.active_session.summary)
                except Exception:
                    console.print("[dim]Could not finalize local memory.[/dim]")
            console.print("\n[yellow]Interrupted.[/yellow]")
            break

        except Exception as exc:
            console.print(
                f"[red]Arani encountered an error: {exc}[/red]"
            )



def _handle_daemon_channel_message(hub, channel: str, chat_id: str, text: str) -> dict:
    """Route an incoming daemon channel message through the unified front door and reply."""
    from core.frontdoor import handle_message as _frontdoor_handle
    if channel == "telegram_callback":
        return hub.handle_approval_callback(chat_id, text)
    res = _frontdoor_handle(text, channel, chat_id, hub=hub)
    answer = str(res.get("answer") or res.get("status") or "Done.").strip()
    if channel == "telegram" and chat_id:
        from integrations.channels.adapters import TelegramChannelAdapter
        allow_net = bool((hub.config.get("security") or {}).get("allow_network", False))
        tg = TelegramChannelAdapter(allow_network=allow_net)
        for chunk in (res.get("chunks") or [answer[:3500]]):
            tg.send_message(chat_id, chunk)
    return res


def main():
    load_local_env(Path(__file__).resolve().parent)
    import argparse
    parser = argparse.ArgumentParser(description="Arani Local AI Agent")
    parser.add_argument("command", nargs="?", choices=["chat", "doctor", "status", "resume", "ui", "start", "stop"], help="Optional subcommand (chat, doctor, status, resume, ui, start, stop)")
    parser.add_argument("target", nargs="?", help="Task ID for 'arani resume <task_id>'")
    parser.add_argument("--no-browser", "-NoBrowser", action="store_true", help="Start the UI without opening a browser")
    parser.add_argument("--reply", help="Optional user reply when resuming a needs_input task")
    parser.add_argument("--json", action="store_true", help="Output JSON for doctor/status")
    parser.add_argument("--resume", metavar="SESSION", nargs="?", const="latest",
                        help="Resume a previous session by ID or 'latest'")
    parser.add_argument("--daemon", action="store_true", help="Start Arani in daemon mode (API + channels)")
    parser.add_argument("--mcp-serve", action="store_true", help="Serve Arani tools via MCP stdio")
    parser.add_argument("-w", "--worktree", metavar="PATH", help="Run inside an isolated git worktree at PATH")
    args = parser.parse_args()

    if args.command in {"ui", "start", "stop"}:
        import shutil as _shutil
        import subprocess as _sp
        root = Path(__file__).resolve().parent
        script = root / ("Stop-Arani-UI.ps1" if args.command == "stop" else "Start-Arani-UI.ps1")
        if not script.is_file():
            console.print(f"[red]Missing UI launcher script: {script}[/red]")
            return
        shell = "pwsh" if _shutil.which("pwsh") else "powershell.exe"
        cmd = [shell, "-NoProfile", "-File", str(script)]
        if args.command in {"ui", "start"} and args.no_browser:
            cmd.append("-NoBrowser")
        raise SystemExit(_sp.run(cmd, cwd=str(root), check=False).returncode)

    if args.command == "resume":
        if not args.target:
            console.print("[red]Usage: arani resume <task_id> [--reply \"...\"] [/red]")
            return
        from core.gateway import AraniGatewayHub
        from core.pi_runtime import PiAgentRuntime
        from core.model_router import RequestType
        hub = AraniGatewayHub(arani_root=Path(__file__).resolve().parent)
        llm = hub.get_llm(request_type=RequestType.TASK, role="task")
        rt = PiAgentRuntime(llm=llm, config=hub.config, arani_root=hub.arani_root)
        res = rt.resume_run(args.target, reply=args.reply)
        console.print(Panel(str(res.get("answer") or res.get("status")), title=f"Resume {args.target} ({res.get('status')})", border_style="cyan"))
        return

    if args.command in {"doctor", "status"}:
        from core.gateway import collect_doctor_report
        report = collect_doctor_report(arani_root=Path(__file__).resolve().parent)
        if args.json:
            print(json.dumps(report, indent=2))
            return
        m, s, mem = report["models"], report["sandbox"], report["memory"]
        configured_chs = [c["name"] for c in report["channels"] if c.get("configured")]
        docker_desc = (
            f"{s['docker_available']}"
            if s.get("docker_cli_available") == s["docker_available"]
            else f"{s['docker_available']} (cli={s.get('docker_cli_available')})"
        )
        console.print(Panel(
            f"[bold]Models:[/bold] backend={m['backend']} | chat={m['chat_model']} | task={m['task_model']} | cloud={m['cloud_enabled']} (task_only={m['cloud_task_only']})\n"
            f"[bold]Sandbox:[/bold] policy={s['policy_mode']} | docker={docker_desc} | ssh={s['ssh_available']} | serverless={s['serverless_available']} | tailscale={s['tailscale'].get('running', False)}\n"
            f"[bold]Channels:[/bold] configured={', '.join(configured_chs) or 'none'} ({len(report['channels'])} total)\n"
            f"[bold]Memory:[/bold] db={mem['memory_db_exists']} | MEMORY.md={mem['memory_md_exists']}",
            title="Arani Doctor",
            border_style="cyan",
        ))
        return

    if args.worktree:
        import subprocess as _sp
        wt_path = Path(args.worktree).resolve()
        if not wt_path.exists():
            _sp.run(["git", "worktree", "add", "--detach", str(wt_path)], check=False)
        console.print(f"[cyan]Isolated git worktree ready: {wt_path}[/cyan]")

    if args.mcp_serve:
        from integrations.mcp.server import main as mcp_serve_main
        mcp_serve_main()
        return

    if args.daemon:
        console.print("[cyan]Starting Arani in daemon mode (API + channels)...[/cyan]")
        from core.gateway import AraniGatewayHub
        from integrations.channels.daemon import ChannelDaemonManager
        hub = AraniGatewayHub()
        dm = ChannelDaemonManager(handler=lambda ch, cid, txt: _handle_daemon_channel_message(hub, ch, cid, txt))
        started = dm.start_all()
        console.print(f"[green]Channel daemons started: {', '.join(started) or 'none'}[/green]")
        tg_ids = ((getattr(hub, "config", None) or {}).get("channels") or {}).get("telegram", {}).get("allowed_user_ids") or []
        if os.environ.get("ARANI_TELEGRAM_BOT_TOKEN", "").strip() and not tg_ids:
            console.print("[yellow]TelegramDaemon skipped: add your numeric Telegram user ID to channels.telegram.allowed_user_ids in config.yaml.[/yellow]")
        # Start API server
        try:
            import uvicorn
            from api.app import app
            uvicorn.run(app, host="127.0.0.1", port=7860, log_level="warning")
        except ImportError as exc:
            console.print(f"[yellow]API server skipped ({exc}).[/yellow]")
        return

    worker = None
    mcp_manager = None

    try:
        try:
            from core.scheduler.runtime import create_scheduler
            worker = create_scheduler()
            if worker.start():
                console.print("[green]Background scheduler started.[/green]")
            else:
                console.print("[dim]Another Arani session owns the background scheduler.[/dim]")
        except Exception as exc:
            worker = None
            console.print(
                f"[yellow]Scheduler unavailable; continuing without it: {exc}[/yellow]"
            )

        try:
            from integrations.mcp.runtime import create_mcp_manager
            mcp_manager = create_mcp_manager()
            if mcp_manager is not None:
                statuses = mcp_manager.start()
                connected = sum(
                    1 for status in statuses.values() if status["connected"]
                )
                console.print(
                    f"[green]MCP servers connected: "
                    f"{connected}/{len(statuses)}[/green]"
                )
                for name, status in statuses.items():
                    if not status["connected"]:
                        console.print(
                            f"[yellow]MCP server '{name}' unavailable: "
                            f"{status['error']}[/yellow]"
                        )
        except Exception as exc:
            console.print(
                f"[yellow]MCP unavailable; continuing without it: {exc}[/yellow]"
            )
            if mcp_manager is not None:
                try:
                    mcp_manager.stop()
                except Exception:
                    pass
            mcp_manager = None

        _run_cli(mcp_manager=mcp_manager, resume_session=args.resume)

    finally:
        if mcp_manager is not None:
            try:
                mcp_manager.stop()
                console.print("[yellow]MCP connections stopped.[/yellow]")
            except Exception as exc:
                console.print(f"[red]MCP shutdown error: {exc}[/red]")

        if worker is not None:
            stopped = worker.stop(timeout=5)
            if stopped:
                console.print("[yellow]Background scheduler stopped.[/yellow]")
            else:
                console.print(
                    "[red]Scheduler did not stop within 5 seconds.[/red]"
                )


if __name__ == "__main__":
    main()
