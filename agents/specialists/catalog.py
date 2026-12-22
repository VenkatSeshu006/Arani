"""Catalog of 45 domain-specialist agents organized under Arani's 3 Deep Agents.

Each specialist carries a unique role, supervisor deep agent, capabilities, and
least-privilege tool scope. `DecepticonAgent` is registered here as an authorized
defensive security, red-team review, and prompt-injection hardening specialist.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.base_agent import BaseAgent


@dataclass(frozen=True)
class SpecialistSpec:
    name: str
    supervisor: str
    domain: str
    description: str
    capabilities: tuple[str, ...]
    allowed_tools: tuple[str, ...]


SPECIALIST_SPECS: tuple[SpecialistSpec, ...] = (
    # ---- DeepEngineeringAgent (15 specialists) ----
    SpecialistSpec("ArchitectAgent", "DeepEngineeringAgent", "architecture", "Designs modular system architectures, interfaces, and migration plans.", ("architecture", "system_design", "tradeoffs"), ("list_files", "read_file", "search_codebase", "analyze_codebase")),
    SpecialistSpec("FrontendAgent", "DeepEngineeringAgent", "frontend", "Builds responsive UI components, CSS design tokens, and accessible interactions.", ("frontend", "css", "accessibility"), ("list_files", "read_file", "safe_write_file", "patch_file", "open_preview")),
    SpecialistSpec("BackendAgent", "DeepEngineeringAgent", "backend", "Implements FastAPI routes, services, validation, and async workflows.", ("backend", "fastapi", "services"), ("list_files", "read_file", "safe_write_file", "patch_file", "run_pytest")),
    SpecialistSpec("DatabaseAgent", "DeepEngineeringAgent", "database", "Designs SQLite/Postgres schemas, indexes, FTS5 search, and safe queries.", ("database", "sql", "migrations"), ("list_files", "read_file", "analyze_codebase", "db_query")),
    SpecialistSpec("DevOpsAgent", "DeepEngineeringAgent", "devops", "Maintains CI/CD pipelines, packaging, Docker configs, and build scripts.", ("devops", "ci_cd", "packaging"), ("list_files", "read_file", "safe_write_file", "patch_file")),
    SpecialistSpec("CloudInfraAgent", "DeepEngineeringAgent", "cloud", "Plans cloud deployments, tunnels, networking, and runtime config.", ("cloud", "deployment", "networking"), ("list_files", "read_file", "dns_lookup", "tcp_probe")),
    SpecialistSpec("SecurityAuditAgent", "DeepEngineeringAgent", "security", "Reviews code and configs for auth flaws, leaks, and unsafe patterns.", ("security", "audit", "hardening"), ("list_files", "read_file", "search_codebase", "analyze_codebase")),
    SpecialistSpec("DecepticonAgent", "DeepEngineeringAgent", "red_team_defense", "Authorized defensive red-team specialist for prompt-injection checks, exploit-surface review, and hardening verification.", ("red_team_defense", "prompt_injection", "security_review", "hardening"), ("list_files", "read_file", "search_codebase", "analyze_codebase", "inspect_url_safety", "run_pytest")),
    SpecialistSpec("PerformanceAgent", "DeepEngineeringAgent", "performance", "Identifies latency bottlenecks, slow queries, and oversized payloads.", ("performance", "profiling", "optimization"), ("list_files", "read_file", "search_codebase", "describe_numbers")),
    SpecialistSpec("RefactoringAgent", "DeepEngineeringAgent", "refactoring", "Simplifies duplicated logic while preserving contracts and tests.", ("refactoring", "cleanup", "maintainability"), ("list_files", "read_file", "patch_file", "run_pytest")),
    SpecialistSpec("APIDesignAgent", "DeepEngineeringAgent", "api", "Defines OpenAPI contracts, error envelopes, and client integrations.", ("api_design", "openapi", "contracts"), ("list_files", "read_file", "search_codebase", "safe_write_file")),
    SpecialistSpec("MobileAgent", "DeepEngineeringAgent", "mobile", "Designs responsive mobile layouts, PWAs, and touch-friendly workflows.", ("mobile", "pwa", "responsive_ui"), ("list_files", "read_file", "safe_write_file", "patch_file")),
    SpecialistSpec("AutomationScriptAgent", "DeepEngineeringAgent", "automation", "Writes reliable Python/PowerShell automation scripts and task pipelines.", ("automation", "scripting", "pipelines"), ("list_files", "read_file", "safe_write_file", "execute_workspace_python")),
    SpecialistSpec("MigrationAgent", "DeepEngineeringAgent", "migration", "Plans backward-compatible dependency, schema, and runtime upgrades.", ("migration", "upgrades", "compatibility"), ("list_files", "read_file", "search_codebase", "run_pytest")),
    SpecialistSpec("ReleaseOpsAgent", "DeepEngineeringAgent", "release", "Checks test gates, changelogs, wheel builds, and release readiness.", ("release", "verification", "changelog"), ("list_files", "read_file", "run_pytest")),

    # ---- DeepResearchAgent (15 specialists) ----
    SpecialistSpec("MarketIntelAgent", "DeepResearchAgent", "market", "Analyzes market size, demand signals, and positioning opportunities.", ("market_research", "sizing", "positioning"), ("web_search", "fetch_webpage", "research_topic")),
    SpecialistSpec("CompetitorAnalystAgent", "DeepResearchAgent", "competitors", "Compares competitor features, pricing, and messaging side-by-side.", ("competitor_analysis", "benchmarking"), ("web_search", "fetch_webpage", "render_webpage")),
    SpecialistSpec("ProspectScoutAgent", "DeepResearchAgent", "prospects", "Finds real local/domain businesses with observable digital gaps.", ("lead_generation", "prospecting", "ranking"), ("web_search", "fetch_webpage", "prospect_build_pack")),
    SpecialistSpec("SEOAuditAgent", "DeepResearchAgent", "seo", "Inspects page titles, copy clarity, indexing cues, and conversion gaps.", ("seo", "copy_audit", "conversion"), ("fetch_webpage", "render_webpage", "inspect_url_safety")),
    SpecialistSpec("PriceCompareAgent", "DeepResearchAgent", "pricing", "Compares product, service, and SaaS pricing across verified sources.", ("pricing", "comparison", "shopping"), ("web_search", "fetch_webpage", "calculate")),
    SpecialistSpec("NewsBriefAgent", "DeepResearchAgent", "news", "Gathers dated current news and synthesizes sourced executive briefs.", ("news", "current_events", "briefing"), ("search_news", "web_search", "fetch_webpage")),
    SpecialistSpec("AcademicSearchAgent", "DeepResearchAgent", "academic", "Researches papers, benchmarks, and technical primary literature.", ("academic", "papers", "citations"), ("web_search", "fetch_webpage", "research_topic_ai")),
    SpecialistSpec("PatentTechAgent", "DeepResearchAgent", "tech_radar", "Tracks emerging frameworks, open-source repos, and tooling shifts.", ("tech_radar", "oss_review", "evaluation"), ("web_search", "fetch_webpage", "inspect_url_safety")),
    SpecialistSpec("TravelPlannerAgent", "DeepResearchAgent", "travel", "Builds itineraries comparing routes, stays, timing, and cancellation terms.", ("travel", "itineraries", "planning"), ("web_search", "fetch_webpage", "admin_track")),
    SpecialistSpec("LocalDiscoveryAgent", "DeepResearchAgent", "local", "Finds nearby restaurants, clinics, venues, and businesses with hours.", ("local_discovery", "venues", "hours"), ("web_search", "fetch_webpage", "render_webpage")),
    SpecialistSpec("VendorEvalAgent", "DeepResearchAgent", "vendor_eval", "Scores vendors, agencies, and tools against explicit buyer criteria.", ("vendor_evaluation", "scoring", "rfp"), ("web_search", "fetch_webpage", "calculate")),
    SpecialistSpec("FactCheckAgent", "DeepResearchAgent", "fact_check", "Cross-checks claims against primary sources and flags uncertainty.", ("fact_checking", "verification", "sources"), ("web_search", "fetch_webpage", "evidence_ledger")),
    SpecialistSpec("TrendForecastAgent", "DeepResearchAgent", "forecasting", "Evaluates time-series trends and directional scenarios from data.", ("forecasting", "trends", "statistics"), ("describe_numbers", "linear_trend", "analyze_csv")),
    SpecialistSpec("DomainCrawlAgent", "DeepResearchAgent", "crawling", "Inspects multi-page sites safely for structured evidence extraction.", ("crawling", "scraping", "validation"), ("fetch_webpage", "render_webpage", "extract_web_content")),
    SpecialistSpec("ResumePortfolioAgent", "DeepResearchAgent", "career", "Maps portfolio/resume strengths into sharp freelance positioning.", ("portfolio", "positioning", "career"), ("read_file", "fetch_webpage", "extract_pdf_text")),

    # ---- GovernanceDeepAgent (15 specialists) ----
    SpecialistSpec("ComplianceAgent", "GovernanceDeepAgent", "compliance", "Checks workflows against policy rules, retention limits, and approvals.", ("compliance", "policy", "controls"), ("read_file", "evidence_ledger", "list_files")),
    SpecialistSpec("RiskReviewAgent", "GovernanceDeepAgent", "risk", "Flags operational, security, and external-action risks before execution.", ("risk_review", "safety", "mitigation"), ("read_file", "search_codebase", "evidence_ledger")),
    SpecialistSpec("BudgetGuardAgent", "GovernanceDeepAgent", "finance", "Tracks token/cost budgets, affordability, and expense breakdowns.", ("budgeting", "cost_control", "finance"), ("calculate", "describe_numbers", "analyze_csv")),
    SpecialistSpec("PrivacyAuditAgent", "GovernanceDeepAgent", "privacy", "Prevents secret leakage and quarantines confidential documents.", ("privacy", "confidentiality", "dlp"), ("read_file", "search_codebase", "evidence_ledger")),
    SpecialistSpec("CRMOpsAgent", "GovernanceDeepAgent", "crm", "Maintains contacts, deal stages, activities, and follow-up hygiene.", ("crm", "pipeline", "followups"), ("crm_upsert_contact", "crm_create_or_move_deal", "crm_log_activity", "crm_search", "crm_pipeline_summary")),
    SpecialistSpec("PitchKitAgent", "GovernanceDeepAgent", "outreach", "Generates per-lead discovery briefs, deck outlines, and unsent drafts.", ("pitch_kits", "outreach_drafts", "sales"), ("prospect_pitch_kit", "prospect_build_pack", "open_preview")),
    SpecialistSpec("EmailTriageAgent", "GovernanceDeepAgent", "email", "Searches inboxes, summarizes threads, and drafts approval-gated replies.", ("email_triage", "imap", "drafting"), ("email_read", "email_send")),
    SpecialistSpec("CalendarOpsAgent", "GovernanceDeepAgent", "calendar", "Coordinates schedules, invites, timezones, and meeting prep.", ("calendar", "scheduling", "ics"), ("calendar_create_event", "manage_scheduled_task")),
    SpecialistSpec("AdminTrackerAgent", "GovernanceDeepAgent", "admin", "Tracks bills, renewals, deliveries, goals, deadlines, and watchlists.", ("everyday_admin", "reminders", "watchlists"), ("admin_track", "manage_scheduled_task")),
    SpecialistSpec("MemoryCuratorAgent", "GovernanceDeepAgent", "memory", "Organizes durable facts, user preferences, and session recall hygiene.", ("memory", "codex", "curation"), ("manage_memory", "pattern_store")),
    SpecialistSpec("KnowledgeRAGAgent", "GovernanceDeepAgent", "knowledge", "Retrieves and indexes curated docs and reusable RAG patterns.", ("rag", "knowledge_search", "patterns"), ("knowledge_search", "knowledge_list", "pattern_store")),
    SpecialistSpec("TemplateDesignAgent", "GovernanceDeepAgent", "templates", "Selects and customizes reusable briefs, proposals, and HTML templates.", ("templates", "formatting", "design"), ("template_library", "safe_write_file", "open_preview")),
    SpecialistSpec("DeckBuilderAgent", "GovernanceDeepAgent", "presentations", "Builds structured PPTX/HTML decks with clear layout checks.", ("presentations", "pptx", "html_reports"), ("create_pptx_presentation", "create_html_report", "inspect_pptx_layout", "open_preview")),
    SpecialistSpec("EvidenceAuditAgent", "GovernanceDeepAgent", "evidence", "Enforces verbatim quote checks and confidential quarantine in reports.", ("evidence_ledger", "citations", "audit"), ("evidence_ledger", "extract_pdf_text", "extract_docx_text")),
    SpecialistSpec("SignoffGateAgent", "GovernanceDeepAgent", "signoff", "Prepares final deliverables and enforces human sign-off before delivery.", ("signoff", "verification", "quality_gate"), ("evidence_ledger", "read_file", "open_preview")),
)


class SpecialistAgent(BaseAgent):
    """Lightweight BaseAgent wrapper backed by a SpecialistSpec."""

    def __init__(self, spec: SpecialistSpec, agent_factory=None):
        super().__init__(
            name=spec.name,
            description=spec.description,
            capabilities=list(spec.capabilities),
        )
        self.spec = spec
        self.supervisor = spec.supervisor
        self.domain = spec.domain
        self.ALLOWED_TOOLS = set(spec.allowed_tools)
        self.agent_factory = agent_factory

    def run(self, task: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.agent_factory is None:
            from core.agent import AraniAgent
            runner = AraniAgent(allowed_tools=self.ALLOWED_TOOLS)
        else:
            runner = self.agent_factory()
        result = runner.run(task, context=context)
        verified = getattr(runner, "last_task_status", None) == "completed"
        return {
            "agent": self.name,
            "supervisor": self.supervisor,
            "domain": self.domain,
            "task": task,
            "status": getattr(runner, "last_task_status", None) or "needs_review",
            "verified": verified,
            "result": result,
            "tool_evidence": self.collect_tool_evidence(runner),
            "context": context or {},
        }


def create_specialist_agents(agent_factory=None) -> list[SpecialistAgent]:
    return [SpecialistAgent(spec, agent_factory=agent_factory) for spec in SPECIALIST_SPECS]


def list_team(supervisor_name: str) -> list[SpecialistSpec]:
    """Return all specialists supervised by one of the 3 Deep Agents."""
    target = str(supervisor_name or "").strip()
    return [spec for spec in SPECIALIST_SPECS if spec.supervisor == target]


def select_specialists(supervisor_name: str, task: str, limit: int = 4) -> list[SpecialistSpec]:
    """Select the best-matching group of specialists for a task under a Deep Agent."""
    import re

    team = list_team(supervisor_name)
    tokens = {t for t in re.findall(r"[a-z0-9]{3,}", str(task or "").lower())}
    if not tokens:
        return team[:limit]
    scored: list[tuple[int, int, SpecialistSpec]] = []
    for idx, spec in enumerate(team):
        hay = " ".join([spec.name, spec.domain, spec.description, *spec.capabilities]).lower()
        hits = sum(1 for tok in tokens if tok in hay)
        if hits > 0:
            scored.append((hits, -idx, spec))
    if not scored:
        return team[:limit]
    scored.sort(reverse=True)
    return [spec for _, _, spec in scored[: max(1, limit)]]
