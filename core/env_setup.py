"""Fail-closed local `.env` credential loader and writer (Python stdlib only)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

SUPPORTED_SERVICES: dict[str, tuple[str, ...]] = {
    "telegram": ("ARANI_TELEGRAM_BOT_TOKEN",),
    "discord": ("ARANI_DISCORD_BOT_TOKEN",),
    "slack": ("ARANI_SLACK_BOT_TOKEN",),
    "whatsapp": ("ARANI_WHATSAPP_TOKEN", "ARANI_WHATSAPP_PHONE_ID"),
    "gcal": ("ARANI_GCAL_TOKEN",),
    "imap": ("ARANI_IMAP_HOST", "ARANI_IMAP_USER", "ARANI_IMAP_PASSWORD"),
    "smtp": ("ARANI_SMTP_HOST", "ARANI_SMTP_USER", "ARANI_SMTP_PASSWORD"),
    "notion": ("NOTION_API_KEY",),
    "github": ("GITHUB_TOKEN",),
    "linear": ("LINEAR_API_KEY",),
    "shopify": ("ARANI_SHOPIFY_TOKEN", "ARANI_SHOPIFY_STORE"),
    "stripe": ("STRIPE_API_KEY",),
    "meta": ("META_ACCESS_TOKEN",),
    "matrix": ("ARANI_MATRIX_HOMESERVER", "ARANI_MATRIX_TOKEN"),
    "teams": ("ARANI_TEAMS_WEBHOOK_URL",),
    "zapier": ("ARANI_ZAPIER_MCP_TOKEN",),
    "higgsfield": ("ARANI_HIGGSFIELD_KEY", "HF_API_BASE_URL"),
    "cloudflare": ("ARANI_CLOUDFLARE_API_TOKEN",),
    "scout": ("LINKEDIN_COOKIE", "SCOUT_PROXY"),
    "groq": ("GROQ_API_KEY",),
    "huggingface": ("HF_TOKEN",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "gemini": ("GEMINI_API_KEY",),
}

SERVICE_GUIDES: dict[str, str] = {
    "zapier": (
        "1. Open https://mcp.zapier.com/ and sign in to your Zapier account.\n"
        "2. Create or select an MCP Server and enable the Zapier actions you want Arani to use.\n"
        "3. Open the Connect / Server Credentials tab and copy your Bearer / API secret token.\n"
        "4. Paste it below for ARANI_ZAPIER_MCP_TOKEN, then ensure `security.allow_network: true` and `zapier.enabled: true` in config.yaml and restart Arani."
    ),
    "telegram": (
        "1. Open @BotFather in Telegram and send /newbot.\n"
        "2. Choose a bot name and username ending in 'bot'.\n"
        "3. Copy the HTTP API token (format: 123456789:ABCdef...) and paste it below.\n"
        "4. Optionally enter your Telegram chat ID(s) for ARANI_TELEGRAM_ALLOWED_CHAT_IDS, then run `python arani.py --daemon`."
    ),
    "discord": (
        "1. Open https://discord.com/developers/applications -> New Application -> Bot.\n"
        "2. Click 'Reset Token' (enable Message Content Intent if reading channel messages).\n"
        "3. Copy the Bot Token and paste it below."
    ),
    "slack": (
        "1. Open https://api.slack.com/apps -> Create New App -> OAuth & Permissions.\n"
        "2. Add Bot Token Scopes (e.g. chat:write, channels:history) and click Install to Workspace.\n"
        "3. Copy the Bot User OAuth Token (xoxb-...) and paste it below."
    ),
    "whatsapp": (
        "1. Open https://developers.facebook.com/ -> your App -> WhatsApp -> API Setup.\n"
        "2. Copy your Access Token and Phone Number ID and paste them below."
    ),
    "gcal": (
        "1. Open https://console.cloud.google.com/ -> APIs & Services -> Enable Google Calendar API.\n"
        "2. Generate an OAuth 2.0 access token (e.g. via OAuth Client / OAuth Playground with calendar scope).\n"
        "3. Paste the token below."
    ),
    "imap": (
        "1. In Google Account -> Security -> enable 2-Step Verification -> App Passwords -> generate a 16-char password.\n"
        "2. Run `/connect imap` and enter:\n"
        "   - ARANI_IMAP_HOST: imap.gmail.com (or outlook.office365.com)\n"
        "   - ARANI_IMAP_USER: your full email address\n"
        "   - ARANI_IMAP_PASSWORD: your 16-char App Password (not your regular login password)\n"
        "3. To also send mail, run `/connect smtp` (host: smtp.gmail.com, port: 587).\n"
        "4. Alternative (OAuth without App Password): run `/connect zapier` and enable Gmail actions in Zapier MCP."
    ),
    "smtp": (
        "1. For Gmail/Outlook with 2FA, generate an App Password in your account security settings.\n"
        "2. Run `/connect smtp` and enter:\n"
        "   - ARANI_SMTP_HOST: smtp.gmail.com (or smtp.office365.com)\n"
        "   - ARANI_SMTP_USER: your sender email address\n"
        "   - ARANI_SMTP_PASSWORD: your App Password / SMTP password\n"
        "3. Optional `.env` overrides: ARANI_SMTP_PORT (default 587 STARTTLS, or 465 SSL) and ARANI_SMTP_FROM."
    ),
    "notion": (
        "1. Open https://www.notion.so/profile/integrations -> New integration -> choose Internal -> copy the secret (`ntn_...` or `secret_...`).\n"
        "2. In Notion, open each page or database you want Arani to access -> `...` menu -> Connections -> add your integration.\n"
        "3. Run `/connect notion` to save `NOTION_API_KEY` into `.env`.\n"
        "4. To expose Notion tools to Arani via MCP, add `@notionhq/notion-mcp-server` (or `https://mcp.notion.com/mcp`) under `mcp.servers` in `config.yaml`, or use `/connect zapier` for Zapier Notion MCP."
    ),
    "github": (
        "1. Open https://github.com/settings/tokens?type=beta -> Generate new token (Fine-grained or classic with repo scope).\n"
        "2. Run `/connect github` to save `GITHUB_TOKEN` into `.env`."
    ),
    "linear": (
        "1. Open https://linear.app/settings/api -> Personal API keys -> Create key.\n"
        "2. Run `/connect linear` to save `LINEAR_API_KEY` into `.env`."
    ),
    "shopify": (
        "1. In Shopify Admin -> Settings -> Apps and sales channels -> Develop apps -> Create an app -> Admin API access token.\n"
        "2. Run `/connect shopify` to save `ARANI_SHOPIFY_TOKEN` and `ARANI_SHOPIFY_STORE` (e.g. my-store.myshopify.com)."
    ),
    "stripe": (
        "1. Open https://dashboard.stripe.com/apikeys and create a restricted or secret API key.\n"
        "2. Run `/connect stripe` to save `STRIPE_API_KEY` into `.env`."
    ),
    "meta": (
        "1. Open https://developers.facebook.com/tools/explorer/ or Business Manager -> System Users -> Generate Token.\n"
        "2. Run `/connect meta` to save `META_ACCESS_TOKEN` into `.env`."
    ),
    "matrix": (
        "1. Enter your Matrix homeserver URL (e.g. https://matrix.org).\n"
        "2. In Element: Settings -> Help & About -> Advanced -> copy your Access Token."
    ),
    "teams": (
        "1. In Microsoft Teams, open your target channel -> Workflows / Connectors -> Incoming Webhook.\n"
        "2. Create the webhook, copy its HTTPS URL, and paste it below."
    ),
    "higgsfield": (
        "1. Sign in to https://platform.higgsfield.ai/ (or OpenHiggsfield) -> API Keys and create an `id:secret` key.\n"
        "2. Paste `id:secret` for ARANI_HIGGSFIELD_KEY.\n"
        "3. Enter HF_API_BASE_URL (e.g. https://api.higgsfield.ai)."
    ),
    "cloudflare": (
        "1. Open https://dash.cloudflare.com/profile/api-tokens -> Create Token.\n"
        "2. Choose a template (e.g. Edit Cloudflare Workers or Read all resources) and copy the token.\n"
        "3. Paste it below for ARANI_CLOUDFLARE_API_TOKEN, then restart Arani."
    ),
    "scout": (
        "1. LINKEDIN_COOKIE (optional, only for LinkedIn scraping): log in to LinkedIn in Chrome -> DevTools (F12) -> Application -> Cookies -> copy `li_at`.\n"
        "2. SCOUT_PROXY (optional): http://user:pass@host:port, or leave empty for direct connections."
    ),
    "groq": (
        "1. Open https://console.groq.com/keys and create an API key (gsk_...).\n"
        "2. Paste it below for GROQ_API_KEY, then set `model.cloud.enabled: true` and `model.cloud.provider: groq` in config.yaml."
    ),
    "huggingface": (
        "1. Open https://huggingface.co/settings/tokens and create an Inference Providers token (hf_...).\n"
        "2. Paste it below for HF_TOKEN, then set `model.cloud.enabled: true` and `model.cloud.provider: huggingface` in config.yaml."
    ),
    "openrouter": (
        "1. Open https://openrouter.ai/keys and create an API key (sk-or-...).\n"
        "2. Paste it below for OPENROUTER_API_KEY, then set `model.cloud.enabled: true` and `model.cloud.provider: openrouter` in config.yaml."
    ),
    "openai": (
        "1. Open https://platform.openai.com/api-keys and create an API key (sk-...).\n"
        "2. Paste it below for OPENAI_API_KEY, then set `model.cloud.enabled: true` and `model.cloud.provider: openai` in config.yaml."
    ),
    "gemini": (
        "1. Open https://aistudio.google.com/apikey and create a Gemini API key.\n"
        "2. Paste it below for GEMINI_API_KEY, then set `model.cloud.enabled: true` and `model.cloud.provider: gemini` in config.yaml."
    ),
}

_OPTIONAL_ENV_VARS: frozenset[str] = frozenset({
    "ARANI_SMTP_PORT",
    "ARANI_SMTP_FROM",
    "ARANI_TELEGRAM_ALLOWED_CHAT_IDS",
    "GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET",
    "ARANI_GMAIL_ACCESS_TOKEN", "ARANI_GMAIL_REFRESH_TOKEN",
    "ARANI_GCAL_TOKEN", "ARANI_GCAL_REFRESH_TOKEN",
    "GITHUB_OAUTH_CLIENT_ID", "GITHUB_OAUTH_CLIENT_SECRET",
    "NOTION_OAUTH_CLIENT_ID", "NOTION_OAUTH_CLIENT_SECRET",
})

_ALLOWED_ENV_VARS: frozenset[str] = frozenset(
    key for keys in SUPPORTED_SERVICES.values() for key in keys
) | _OPTIONAL_ENV_VARS


def _strip_quotes(value: str) -> str:
    """Strip matching surrounding single or double quotes from a .env value."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _format_env_value(value: str) -> str:
    """Format a value safely for a single-line KEY=VALUE entry."""
    if any(ch in value for ch in (" ", "\t", "#", '"', "'")):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def load_local_env(arani_root: Path) -> int:
    """Load `KEY=VALUE` pairs from `arani_root / '.env'` into `os.environ`.

    Existing environment variables are preserved via `os.environ.setdefault`.
    Returns the number of variables parsed and applied.
    """
    env_path = Path(arani_root) / ".env"
    if not env_path.is_file():
        return 0

    count = 0
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, raw_val = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        val = _strip_quotes(raw_val.strip())
        os.environ.setdefault(key, val)
        count += 1
    return count


def save_env_var(arani_root: Path, key: str, value: str) -> None:
    """Validate and persist a supported Arani credential to `.env` and `os.environ`.

    Fail-closed: rejects any `key` not declared in `SUPPORTED_SERVICES`, and
    rejects multiline values to prevent `.env` line injection.
    """
    clean_key = str(key or "").strip()
    if clean_key not in _ALLOWED_ENV_VARS:
        raise ValueError(f"Unsupported environment variable: {clean_key!r}")
    clean_value = str(value)
    if "\n" in clean_value or "\r" in clean_value:
        raise ValueError("Environment variable value must be single-line.")

    env_path = Path(arani_root) / ".env"
    formatted = f"{clean_key}={_format_env_value(clean_value)}"

    lines: list[str] = []
    replaced = False
    if env_path.is_file():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = raw_line.strip()
            candidate = stripped[7:].lstrip() if stripped.startswith("export ") else stripped
            if candidate and not candidate.startswith("#") and "=" in candidate:
                existing_key = candidate.split("=", 1)[0].strip()
                if existing_key == clean_key:
                    lines.append(formatted)
                    replaced = True
                    continue
            lines.append(raw_line)

    if not replaced:
        lines.append(formatted)

    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[clean_key] = clean_value


def service_status() -> dict[str, bool]:
    """Return `{service: is_configured}` without exposing any secret values."""
    return {
        service: all(bool(os.environ.get(k, "").strip()) for k in keys)
        for service, keys in SUPPORTED_SERVICES.items()
    }


CONNECTOR_CATALOG: list[dict[str, Any]] = [
    # Featured
    {"id": "gmail", "name": "Gmail", "category": "Featured", "description": "Search and read Gmail summaries with browser authorization", "connect_url": "https://mail.google.com/", "service": "imap", "env_keys": ["ARANI_IMAP_HOST", "ARANI_IMAP_USER", "ARANI_IMAP_PASSWORD", "ARANI_SMTP_HOST", "ARANI_SMTP_USER", "ARANI_SMTP_PASSWORD"]},
    {"id": "zomato", "name": "Zomato", "category": "Featured", "description": "Order food delivery and explore restaurants on Zomato", "connect_url": "https://www.zomato.com/", "service": "zapier", "env_keys": []},
    {"id": "swiggy", "name": "Swiggy", "category": "Featured", "description": "Order food, book restaurant tables, buy groceries, and discover events through Swiggy", "connect_url": "https://www.swiggy.com/", "service": "zapier", "env_keys": []},
    # Productivity
    {"id": "gcal", "name": "Google Calendar", "category": "Productivity", "description": "Check your schedule, create events, and find open times", "connect_url": "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com", "service": "gcal", "env_keys": ["ARANI_GCAL_TOKEN"]},
    {"id": "google-drive", "name": "Google Drive", "category": "Productivity", "description": "Search, read, and organize Drive files and folders", "connect_url": "https://mcp.zapier.com/", "service": "zapier", "env_keys": []},
    {"id": "google-sheets", "name": "Google Sheets", "category": "Productivity", "description": "Read and update spreadsheets and trackers", "connect_url": "https://mcp.zapier.com/", "service": "zapier", "env_keys": []},
    {"id": "google-docs", "name": "Google Docs", "category": "Productivity", "description": "Draft, summarize, and edit documents in Google Docs", "connect_url": "https://mcp.zapier.com/", "service": "zapier", "env_keys": []},
    {"id": "outlook", "name": "Outlook Mail", "category": "Productivity", "description": "Read and send Outlook / Microsoft 365 email via IMAP/SMTP", "connect_url": "https://account.live.com/proofs/manage/additional", "service": "imap", "env_keys": ["ARANI_IMAP_HOST", "ARANI_IMAP_USER", "ARANI_IMAP_PASSWORD"]},
    {"id": "notion", "name": "Notion", "category": "Productivity", "description": "Search, read, create, and update Notion pages and databases", "connect_url": "https://www.notion.so/profile/integrations", "service": "notion", "env_keys": ["NOTION_API_KEY"]},
    # Social & Entertainment
    {"id": "instagram", "name": "Instagram", "category": "Social & Entertainment", "description": "Manage Instagram posts, insights, and messages", "connect_url": "https://developers.facebook.com/apps/", "service": "meta", "env_keys": ["META_ACCESS_TOKEN"]},
    {"id": "facebook", "name": "Facebook", "category": "Social & Entertainment", "description": "Manage Facebook Pages and posts", "connect_url": "https://developers.facebook.com/apps/", "service": "meta", "env_keys": ["META_ACCESS_TOKEN"]},
    {"id": "messenger", "name": "Messenger", "category": "Social & Entertainment", "description": "Draft and reply to Messenger conversations", "connect_url": "https://developers.facebook.com/apps/", "service": "meta", "env_keys": ["META_ACCESS_TOKEN"]},
    {"id": "threads", "name": "Threads", "category": "Social & Entertainment", "description": "Draft and publish Threads posts", "connect_url": "https://developers.facebook.com/apps/", "service": "meta", "env_keys": ["META_ACCESS_TOKEN"]},
    {"id": "instagram-messages", "name": "Instagram Messages", "category": "Social & Entertainment", "description": "Triage and draft replies for Instagram DMs", "connect_url": "https://developers.facebook.com/apps/", "service": "meta", "env_keys": ["META_ACCESS_TOKEN"]},
    # Health & Fitness
    {"id": "eight-sleep", "name": "Eight Sleep", "category": "Health & Fitness", "description": "Review sleep stages, temperature, and recovery metrics", "connect_url": "https://www.eightsleep.com/", "service": "zapier", "env_keys": []},
    {"id": "withings", "name": "Withings", "category": "Health & Fitness", "description": "Sync body composition, blood pressure, and sleep trends", "connect_url": "https://developer.withings.com/", "service": "zapier", "env_keys": []},
    # Business
    {"id": "meta", "name": "Meta Business Manager", "category": "Business", "description": "Manage Meta ad accounts, pages, and business assets", "connect_url": "https://business.facebook.com/settings/system-users", "service": "meta", "env_keys": ["META_ACCESS_TOKEN"]},
    {"id": "github", "name": "GitHub", "category": "Business", "description": "Inspect repositories, issues, and pull requests", "connect_url": "https://github.com/settings/tokens?type=beta", "service": "github", "env_keys": ["GITHUB_TOKEN"]},
    {"id": "canva", "name": "Canva", "category": "Business", "description": "Create, resize, and export Canva designs via MCP", "connect_url": "https://www.canva.com/developers/", "service": "zapier", "env_keys": []},
    {"id": "dropbox", "name": "Dropbox", "category": "Business", "description": "Search and share files in Dropbox", "connect_url": "https://www.dropbox.com/developers/apps", "service": "zapier", "env_keys": []},
    {"id": "zoom", "name": "Zoom", "category": "Business", "description": "Create meeting links and summarize Zoom recordings", "connect_url": "https://marketplace.zoom.us/", "service": "zapier", "env_keys": []},
    {"id": "shopify", "name": "Shopify", "category": "Business", "description": "Track orders, inventory, and store analytics", "connect_url": "https://admin.shopify.com/", "service": "shopify", "env_keys": ["ARANI_SHOPIFY_TOKEN", "ARANI_SHOPIFY_STORE"]},
    {"id": "stripe", "name": "Stripe", "category": "Business", "description": "Inspect payments, invoices, and subscriptions", "connect_url": "https://dashboard.stripe.com/apikeys", "service": "stripe", "env_keys": ["STRIPE_API_KEY"]},
    # Travel
    {"id": "radisson", "name": "Radisson Hotel Group", "category": "Travel", "description": "Search stays, rates, and booking details", "connect_url": "https://www.radissonhotels.com/", "service": "zapier", "env_keys": []},
    {"id": "turkish-airlines", "name": "Turkish Airlines", "category": "Travel", "description": "Check flight schedules, status, and fare options", "connect_url": "https://www.turkishairlines.com/", "service": "zapier", "env_keys": []},
    {"id": "car-rental-brain", "name": "Car Rental Brain", "category": "Travel", "description": "Compare car rental rates and pickup terms", "connect_url": "https://mcp.zapier.com/", "service": "zapier", "env_keys": []},
    {"id": "thetravelclub", "name": "TheTravelClub.ai", "category": "Travel", "description": "Plan multi-stop travel itineraries and stays", "connect_url": "https://mcp.zapier.com/", "service": "zapier", "env_keys": []},
    {"id": "staythere", "name": "StayThere", "category": "Travel", "description": "Explore lodging options and availability", "connect_url": "https://mcp.zapier.com/", "service": "zapier", "env_keys": []},
    # Food
    {"id": "opentable", "name": "OpenTable", "category": "Food", "description": "Check restaurant availability and prepare reservations", "connect_url": "https://www.opentable.com/", "service": "zapier", "env_keys": []},
    {"id": "deglaze", "name": "Deglaze", "category": "Food", "description": "Save recipes, plan meals, and build grocery lists", "connect_url": "https://mcp.zapier.com/", "service": "zapier", "env_keys": []},
    # Errands
    {"id": "uber-parcel", "name": "Uber (Parcel)", "category": "Errands", "description": "Track local parcel pickups and deliveries", "connect_url": "https://developer.uber.com/", "service": "zapier", "env_keys": []},
    {"id": "zapier", "name": "Zapier MCP (7,000+ Apps)", "category": "Errands", "description": "Connect any app via Zapier MCP OAuth actions", "connect_url": "https://mcp.zapier.com/", "service": "zapier", "env_keys": ["ARANI_ZAPIER_MCP_TOKEN"]},
]


def connector_catalog_status() -> list[dict[str, Any]]:
    """Return Muse-style categorized connectors with live configured booleans (no secrets)."""
    statuses = service_status()
    out: list[dict[str, Any]] = []
    for item in CONNECTOR_CATALOG:
        svc = str(item.get("service") or "")
        keys = list(item.get("env_keys") or [])
        configured = all(bool(os.environ.get(k, "").strip()) for k in keys) if keys else bool(statuses.get(svc))
        if item["id"] == "gmail":
            configured = configured or bool(os.getenv("ARANI_GMAIL_ACCESS_TOKEN"))
        out.append({
            **item,
            "configured": configured,
            "guide": SERVICE_GUIDES.get(svc, f"Open {item['connect_url']} to authorize {item['name']}, or connect via Zapier MCP (`/connect zapier`)."),
        })
    return out


_SERVICE_ALIASES: dict[str, str] = {
    "gmail": "imap",
    "email": "imap",
    "mail": "imap",
    "inbox": "imap",
    "outlook": "imap",
    "google mail": "imap",
    "send email": "smtp",
    "outbound email": "smtp",
    "google calendar": "gcal",
    "calendar": "gcal",
    "gh": "github",
}


def resolve_service_name(raw_name: str) -> str:
    """Normalize a user-supplied service name or alias to a canonical key."""
    cleaned = " ".join(str(raw_name or "").strip().lower().split())
    return _SERVICE_ALIASES.get(cleaned, cleaned)


def integration_setup_guide(service_query: str, *, web_search_fn=None) -> dict[str, Any]:
    """Return step-by-step Arani integration instructions, using web search for unknown or extra docs."""
    raw_name = " ".join(str(service_query or "").strip().split())
    canonical = resolve_service_name(raw_name)
    statuses = service_status()

    # Check categorized Connector Catalog first for rich Muse-style portal URLs & guides
    low_q = raw_name.lower()
    catalog_match = next(
        (
            item for item in CONNECTOR_CATALOG
            if item["id"] == low_q
            or item["name"].lower() == low_q
            or low_q in item["name"].lower()
        ),
        None,
    )
    if catalog_match and canonical not in SUPPORTED_SERVICES:
        svc = str(catalog_match.get("service") or "zapier")
        return {
            "service": catalog_match["id"],
            "known": True,
            "configured": bool(statuses.get(svc)),
            "env_keys": list(catalog_match.get("env_keys") or SUPPORTED_SERVICES.get(svc, ())),
            "connect_url": catalog_match["connect_url"],
            "web_sources": [{"title": f"{catalog_match['name']} Connect Portal", "url": catalog_match["connect_url"], "snippet": catalog_match["description"]}],
            "answer": (
                f"**How to connect {catalog_match['name']} to Arani ({catalog_match['category']})**\n"
                f"{catalog_match['description']}\n\n"
                f"1. **Open the official connection page:** {catalog_match['connect_url']}\n"
                f"2. **Connect inside Arani:** Run `/connect {svc}` (or open **Plugins → Connectors** in the Arani UI and click **Connect** on **{catalog_match['name']}**).\n"
                + (f"\n**Setup steps:**\n{SERVICE_GUIDES[svc]}" if svc in SERVICE_GUIDES else "")
            ),
        }

    if canonical in SUPPORTED_SERVICES:
        is_mail_alias = raw_name.lower() in {"gmail", "email", "mail", "inbox", "outlook", "google mail"}
        parts = [f"**How to add {raw_name or canonical} to Arani**\n"]
        parts.append(f"**1. Guided `.env` setup (`/connect {canonical}`):**\n{SERVICE_GUIDES.get(canonical, '')}")
        if is_mail_alias or canonical == "imap":
            parts.append(
                f"\n**2. Outbound email via SMTP (`/connect smtp`):**\n{SERVICE_GUIDES['smtp']}"
            )
            parts.append(
                "\n**3. Optional OAuth / Gmail MCP (`/connect zapier`):**\n"
                "Run `/connect zapier` if you prefer OAuth-backed Gmail actions without an App Password."
            )
        else:
            parts.append(
                f"\n**Current status:** `{'configured' if statuses.get(canonical) else 'not set'}` "
                f"(env: `{', '.join(SUPPORTED_SERVICES[canonical])}`)."
            )
        web_sources: list[dict[str, str]] = []
        if web_search_fn is not None and canonical in {"notion", "gmail", "imap", "smtp", "gcal"}:
            try:
                hits = web_search_fn(f"{raw_name or canonical} API token MCP server setup official docs")
                web_sources = _normalize_web_hits(hits)
            except Exception:
                web_sources = []
        if web_sources:
            parts.append("\n**Official references found online:**")
            for hit in web_sources[:3]:
                title = hit.get("title") or hit.get("url") or "Reference"
                url = hit.get("url") or ""
                parts.append(f"- [{title}]({url})" if url else f"- {title}")
        return {
            "service": canonical,
            "known": True,
            "configured": bool(statuses.get(canonical)),
            "env_keys": list(SUPPORTED_SERVICES[canonical]),
            "web_sources": web_sources,
            "answer": "\n".join(parts),
        }

    # Unknown / arbitrary service: search the web for official API / MCP setup if available
    web_sources = []
    if web_search_fn is not None and raw_name:
        try:
            hits = web_search_fn(f"{raw_name} official API key or MCP server setup guide")
            web_sources = _normalize_web_hits(hits)
        except Exception:
            web_sources = []

    lines = [f"**How to add {raw_name or 'this service'} to Arani**\n"]
    if web_sources:
        lines.append("**What I found online:**")
        for hit in web_sources[:4]:
            title = hit.get("title") or hit.get("url") or "Doc"
            url = hit.get("url") or ""
            snippet = (hit.get("snippet") or "").strip()[:180]
            bullet = f"- **{title}**" + (f" ({url})" if url else "")
            if snippet:
                bullet += f": {snippet}"
            lines.append(bullet)
        lines.append("")
    else:
        lines.append(
            f"`{raw_name}` is not a built-in `/connect` preset yet"
            + (" (live web lookup is disabled or returned no results)." if web_search_fn is None else ".")
        )

    lines.extend([
        "**Ways to wire it into Arani right now:**",
        f"1. **Via MCP Server (`config.yaml` -> `mcp.servers`):** If {raw_name} has an MCP server (stdio or HTTP), add its entry in `config.yaml` and restart Arani.",
        f"2. **From a GitHub repo URL:** Paste the {raw_name} MCP/integration repo URL in chat and ask me to onboard it (uses `onboard_project_url` + `/plugins inspect`).",
        "3. **Via Zapier MCP (`/connect zapier`):** Run `/connect zapier` and enable the app's actions at https://mcp.zapier.com/.",
    ])
    return {
        "service": canonical or raw_name.lower(),
        "known": False,
        "configured": False,
        "env_keys": [],
        "web_sources": web_sources,
        "answer": "\n".join(lines),
    }


def _normalize_web_hits(raw: object) -> list[dict[str, str]]:
    """Normalize web_search_fn outputs into a list of {title, url, snippet} dicts."""
    items = raw.get("results", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    out: list[dict[str, str]] = []
    for item in items:
        if isinstance(item, dict):
            out.append({
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or item.get("link") or "").strip(),
                "snippet": str(item.get("snippet") or item.get("body") or item.get("content") or "").strip(),
            })
    return out
