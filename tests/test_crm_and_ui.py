"""Tests for Arani CRMStore, CRMTools, ProactiveHeartbeat CRM follow-ups, Web UI, and A2UI Canvas."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from core.crm.store import CRMStore
from core.heartbeat import ProactiveHeartbeat


def test_crm_store_crud_fts_and_due_followups(tmp_path):
    store = CRMStore(tmp_path / "crm.db")
    c1 = store.upsert_contact(
        "Alice Vance",
        email="alice@acme.io",
        company="Acme Corp",
        channel="telegram",
        handle="1001",
        notes="Interested in local deployment",
    )
    # Deduplicates by email
    c1_upd = store.upsert_contact("Alice Vance", email="alice@acme.io", role="CTO")
    assert c1_upd["contact_id"] == c1["contact_id"]
    assert c1_upd["role"] == "CTO"

    deal = store.upsert_deal(
        "Acme Enterprise Pilot",
        c1["contact_id"],
        stage="qualified",
        value=12000.0,
        next_follow_up_at="2026-12-01T09:00:00+00:00",
    )
    assert deal["stage"] == "qualified"

    act = store.log_activity(c1["contact_id"], "Sent architecture deck over Telegram", kind="dm", deal_id=deal["deal_id"])
    assert act["kind"] == "dm"

    hits = store.search("architecture deck")
    assert any(h["entity_type"] == "activity" for h in hits)

    summary = store.pipeline_summary(now_iso="2026-12-08T00:00:00+00:00")
    assert summary["total_deals"] == 1
    assert summary["open_value"] == 12000.0
    assert len(summary["due_followups"]) == 1


def test_heartbeat_surfaces_due_crm_followups(tmp_path):
    store = CRMStore(tmp_path / "data" / "arani_crm.db")
    ct = store.upsert_contact("Bob", company="Beta Inc")
    store.upsert_deal("Beta Renewal", ct["contact_id"], next_follow_up_at="2026-12-01T00:00:00+00:00")

    hb = ProactiveHeartbeat(tmp_path)
    brief = hb.tick()
    assert brief is not None
    assert "Due CRM Follow-ups:" in brief
    assert "Beta Renewal" in brief


def test_crm_tools_and_canvas_render_registered_and_api_works(tmp_path, monkeypatch):
    import api.app as app_mod
    from tools.arani_tools import build_registry

    reg = build_registry()
    names = {t["name"] for t in reg.list_tools()}
    assert {
        "crm_upsert_contact",
        "crm_create_or_move_deal",
        "crm_log_activity",
        "crm_search",
        "crm_pipeline_summary",
        "canvas_render",
    }.issubset(names)

    app_mod._canvas_surfaces.clear()
    if not (app_mod.DESKTOP_DIST / "index.html").is_file() or not (app_mod.DESKTOP_DIST / "assets").is_dir():
        dist_dir = tmp_path / "desktop_dist"
        (dist_dir / "assets").mkdir(parents=True)
        (dist_dir / "index.html").write_text("<!doctype html><html><body>Arani</body></html>", encoding="utf-8")
        monkeypatch.setattr(app_mod, "DESKTOP_DIST", dist_dir)

    with TestClient(app_mod.app, base_url="http://127.0.0.1:8765") as client:
        monkeypatch.setattr(app_mod.gateway, "arani_root", tmp_path)
        assert client.get("/").status_code == 200
        assert client.get("/ui").status_code == 200
        manifest = client.get("/manifest.json").json()
        assert manifest["short_name"] == "Arani"
        assert manifest["start_url"] == "/"

        ct = client.post("/api/v1/crm/contacts", json={"name": "Carol", "company": "Gamma"}).json()["contact"]
        dl = client.post("/api/v1/crm/deals", json={"title": "Gamma Pilot", "contact_id": ct["contact_id"], "value": 5000}).json()["deal"]
        assert dl["stage"] == "lead"
        assert client.post("/api/v1/crm/activities", json={"contact_id": ct["contact_id"], "summary": "Intro call"}).status_code == 200
        assert client.get("/api/v1/crm/pipeline").json()["open_value"] == 5000.0
        assert len(client.get("/api/v1/crm/search?q=Intro").json()["results"]) >= 1

        r = client.post("/api/v1/canvas/render", json={"components": [{"type": "card", "title": "KPI", "content": "$5k"}]})
        assert r.status_code == 200
        assert client.get("/api/v1/canvas/state").json()["components"][0]["title"] == "KPI"


def test_skydive_screen_annotate_and_api_endpoints(monkeypatch):
    import base64
    from io import BytesIO
    from fastapi.testclient import TestClient
    from PIL import Image
    import api.app as app_mod
    from tools.arani_tools import build_registry
    from tools.desktop_tools import annotate_screen_target

    buf = BytesIO()
    Image.new("RGB", (120, 80), color="#000000").save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    annotated = annotate_screen_target(40, 30, label="Submit", image_base64=b64)
    assert annotated["success"] is True
    assert annotated["target"] == {"x": 40, "y": 30, "label": "Submit"}

    reg = build_registry()
    assert "skydive_annotate_target" in {t["name"] for t in reg.list_tools()}

    monkeypatch.setattr(
        "tools.desktop_tools.ScreenshotCapture.capture",
        lambda self: {"success": True, "image_base64": b64, "width": 120, "height": 80},
    )
    monkeypatch.setattr(
        "tools.advanced_desktop_tools.WindowManager.get_active_window",
        lambda self: {"title": "Arani Terminal"},
    )
    with TestClient(app_mod.app, base_url="http://127.0.0.1:8765") as client:
        cap = client.get("/api/v1/desktop/capture")
        assert cap.status_code == 200
        assert cap.json()["active_window"] == "Arani Terminal"

        ann = client.post("/api/v1/desktop/annotate", json={"x": 40, "y": 30, "label": "Click"})
        assert ann.status_code == 200
        assert ann.json()["target"]["label"] == "Click"


def test_arani_speech_io_and_api_endpoints(monkeypatch):
    import base64
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import api.app as app_mod
    from tools.arani_tools import build_registry
    import tools.speech as speech_mod

    st = speech_mod.speech_status()
    assert st["stt_available"] is True
    assert st["tts_available"] is True

    reg = build_registry()
    assert {"speech_speak", "speech_listen"}.issubset({t["name"] for t in reg.list_tools()})

    fake_wav = b"RIFF\x24\x00\x00\x00WAVEfmt "

    def fake_run(cmd, env=None, **kwargs):
        if env and "ARANI_TTS_OUT" in env:
            from pathlib import Path
            Path(env["ARANI_TTS_OUT"]).write_bytes(fake_wav)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stdout="hello arani\n", stderr="")

    monkeypatch.setattr(speech_mod.subprocess, "run", fake_run)

    tts = speech_mod.speak_text("Hello Arani", play_local=False)
    assert tts["success"] is True
    wav_bytes = base64.b64decode(tts["audio_base64"])
    assert wav_bytes[:4] == b"RIFF"

    stt = speech_mod.transcribe_wav_bytes(wav_bytes)
    assert stt["success"] is True and stt["text"] == "hello arani"

    with TestClient(app_mod.app, base_url="http://127.0.0.1:8765") as client:
        assert client.get("/api/v1/speech/status").json()["tts_available"] is True
        sp = client.post("/api/v1/speech/speak", json={"text": "Ready"})
        assert sp.status_code == 200 and sp.json()["mime_type"] == "audio/wav"
        tr = client.post("/api/v1/speech/transcribe", json={"audio_base64": sp.json()["audio_base64"]})
        assert tr.status_code == 200 and tr.json()["text"] == "hello arani"


def test_everyday_admin_tracker_heartbeat_tools_and_api(tmp_path, monkeypatch):
    import api.app as app_mod
    from core.admin_tracker import AdminTracker
    from core.heartbeat import ProactiveHeartbeat
    from tools.arani_tools import build_registry

    tracker = AdminTracker(tmp_path / "data" / "arani_admin.db")
    bill = tracker.upsert_item(kind="bill", title="Fiber Internet", due_at="2026-12-25", details="$60 due")
    tracker.upsert_item(kind="watchlist", title="Flight AI-101 status", check_interval="2h", status="watching")
    assert len(tracker.list_items()) == 2

    hb = ProactiveHeartbeat(tmp_path)
    brief = hb.tick()
    assert brief is not None
    assert "Everyday Admin & Goals:" in brief
    assert "Fiber Internet" in brief

    reg = build_registry(str(tmp_path), config={"security": {"allow_network": False}})
    names = {t["name"] for t in reg.list_tools()}
    assert {"email_read", "email_send", "calendar_create_event", "admin_track"}.issubset(names)
    assert reg.execute("email_read", {"query": "UNSEEN"})["ok"] is False

    with TestClient(app_mod.app, base_url="http://127.0.0.1:8765") as client:
        monkeypatch.setattr(app_mod.gateway, "arani_root", tmp_path)
        listed = client.get("/api/v1/admin/items").json()["items"]
        assert len(listed) == 2
        created = client.post("/api/v1/admin/items", json={"kind": "goal", "title": "Run 5k"}).json()["item"]
        assert created["kind"] == "goal"
        done = client.post(f"/api/v1/admin/items/{bill['item_id']}/done").json()["item"]
        assert done["status"] == "done"


def test_prospect_build_pack_generates_csv_playbook_and_syncs_crm(tmp_path):
    import csv
    from core.crm.store import CRMStore
    from tools.arani_tools import build_registry
    from tools.prospect_research import PROSPECT_CSV_HEADERS, build_prospect_pack

    def fake_search(q: str, limit: int = 8):
        return {
            "results": [
                {"title": "Northwind Overseas", "url": "https://northwind.example.org/", "snippet": "New KPHB branch"},
                {"title": "Example Academy", "url": "https://academy.example.org/", "snippet": "Study abroad services"},
            ]
        }

    def fake_fetch(url: str):
        if "northwind" in url:
            return {"success": True, "content": ""}
        return {
            "success": True,
            "content": ("Services, testimonials, about us, study abroad counselling. " * 35) + "info@academy.example.org +1 202 555 0148",
        }

    crm_db = tmp_path / "data" / "arani_crm.db"
    res = build_prospect_pack(
        tmp_path,
        offer_title="websites + AI enquiry assistants",
        portfolio_url="https://portfolio.example.org/",
        sender_name="Alex",
        query="education consultancies Hyderabad",
        search_fn=fake_search,
        fetch_fn=fake_fetch,
        crm_db_path=crm_db,
    )
    assert res["ok"] is True
    assert res["prospect_count"] == 2
    assert res["crm_synced"] == 1  # Priority A synced, Priority C skipped

    with (tmp_path / "prospect-list.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == PROSPECT_CSV_HEADERS
    assert rows[1][0] == "A" and rows[1][1] == "Northwind Overseas"
    assert "blank" in rows[1][5].lower()
    assert rows[2][0] == "C" and "info@academy.example.org" in rows[2][4]

    playbook = (tmp_path / "outreach-playbook.md").read_text(encoding="utf-8")
    assert "https://portfolio.example.org/" in playbook
    assert "Northwind Overseas" in playbook

    assert len(CRMStore(crm_db).list_contacts()) == 1
    reg = build_registry(str(tmp_path), config={"security": {"allow_network": False}})
    assert "prospect_build_pack" in {t["name"] for t in reg.list_tools()}


def test_template_library_lists_reads_and_blocks_traversal(tmp_path):
    import pytest
    from tools.arani_tools import build_registry

    reg = build_registry(str(tmp_path), config={"security": {"allow_network": False}})
    listed = reg.execute("template_library", {"operation": "list"})
    assert listed["ok"] is True
    names = {t["name"] for t in listed["templates"]}
    assert {"executive-brief.md", "landing-page.html", "muse-dashboard.html", "client-proposal.md"}.issubset(names)

    html = reg.execute("template_library", {"operation": "read", "name": "muse-dashboard.html"})
    assert html["ok"] is True
    assert "#f3f2ec" in html["content"]

    with pytest.raises(ValueError, match="templates/"):
        reg.execute("template_library", {"operation": "read", "name": "../.env"})


def test_outbound_network_protocols_fail_closed_and_loopback_tcp_udp(tmp_path):
    import socket
    import threading
    import pytest
    from tools.arani_tools import build_registry
    from tools.network_protocols import db_query, dns_lookup, ftp_list, pop3_list, ssh_exec, tcp_probe, udp_send

    reg = build_registry(str(tmp_path), config={"security": {"allow_network": False}})
    names = {t["name"] for t in reg.list_tools()}
    assert {"ssh_exec", "pop3_list", "ftp_list", "dns_lookup", "db_query", "tcp_probe", "udp_send", "email_send", "email_read"}.issubset(names)

    # All fail closed when allow_network=False
    assert ssh_exec("example.com", "user", "ls", allow_network=False)["ok"] is False
    assert pop3_list("mail.example.com", "u", "p", allow_network=False)["ok"] is False
    assert ftp_list("ftp.example.com", allow_network=False)["ok"] is False
    assert dns_lookup("example.com", allow_network=False)["ok"] is False
    assert db_query("postgres", "postgresql://u:p@h/db", "SELECT 1", allow_network=False)["ok"] is False
    assert tcp_probe("example.com", 443, allow_network=False)["ok"] is False
    assert udp_send("example.com", 53, "hi", allow_network=False)["ok"] is False

    # Validation checks
    with pytest.raises(ValueError, match="port"):
        tcp_probe("127.0.0.1", 99999, allow_network=True)
    with pytest.raises(ValueError, match="Unsupported DB engine"):
        db_query("oracle", "url", "SELECT 1", allow_network=True)
    assert "read-only" in db_query("postgres", "postgresql://u:p@h/db", "DROP TABLE x", allow_network=True)["error"]

    # Loopback TCP echo check
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    tcp_port = srv.getsockname()[1]

    def _serve_tcp():
        conn, _ = srv.accept()
        with conn:
            data = conn.recv(1024)
            conn.sendall(b"ECHO:" + data)
        srv.close()

    t = threading.Thread(target=_serve_tcp, daemon=True)
    t.start()
    tcp_res = tcp_probe("127.0.0.1", tcp_port, payload="ping", timeout=3, allow_network=True)
    t.join(timeout=3)
    assert tcp_res["ok"] is True and tcp_res["response"] == "ECHO:ping"

    # Loopback UDP echo check
    usock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    usock.bind(("127.0.0.1", 0))
    udp_port = usock.getsockname()[1]

    def _serve_udp():
        data, addr = usock.recvfrom(1024)
        usock.sendto(b"UDP:" + data, addr)
        usock.close()

    tu = threading.Thread(target=_serve_udp, daemon=True)
    tu.start()
    udp_res = udp_send("127.0.0.1", udp_port, "hi", expect_reply=True, timeout=3, allow_network=True)
    tu.join(timeout=3)
    assert udp_res["ok"] is True and udp_res["reply"] == "UDP:hi"


def test_ftp_upload_download_ssh_password_and_pyproject_extras(tmp_path):
    from pathlib import Path
    import tomllib
    import pytest
    from tools.arani_tools import build_registry
    from tools.network_protocols import ftp_download, ftp_upload, ssh_exec

    data = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    extras = data["project"]["optional-dependencies"]
    assert any("psycopg[binary]" in d for d in extras["db"])
    assert any("pymysql" in d for d in extras["db"])
    assert any("pymongo" in d for d in extras["db"])
    assert any("redis" in d for d in extras["db"])
    assert any("pyodbc" in d for d in extras["db"])
    assert any("paramiko" in d for d in extras["ssh"])

    reg = build_registry(str(tmp_path), config={"security": {"allow_network": False}})
    assert {"ftp_upload", "ftp_download", "ssh_exec"}.issubset({t["name"] for t in reg.list_tools()})

    assert ftp_upload("ftp.example.com", "/r.txt", "a.txt", tmp_path, allow_network=False)["ok"] is False
    assert ftp_download("ftp.example.com", "/r.txt", "a.txt", tmp_path, allow_network=False)["ok"] is False
    assert ssh_exec("host.example.com", "user", "ls", password="pw", allow_network=False)["ok"] is False

    with pytest.raises(ValueError, match="workspace"):
        ftp_upload("ftp.example.com", "/r.txt", "../secret.txt", tmp_path, allow_network=True)
    with pytest.raises(ValueError, match="workspace"):
        ftp_download("ftp.example.com", "/r.txt", "../escape.txt", tmp_path, allow_network=True)


def test_outreach_loop_routing_reply_tracking_and_pitch_kit(tmp_path, monkeypatch):
    from core.crm.store import CRMStore
    from core.frontdoor import handle_message
    from core.heartbeat import ProactiveHeartbeat
    from tools.arani_tools import build_registry

    # 1. Client-domain request routes to PiAgentRuntime (mode='agent') when network + pi runtime enabled.
    seen = {}

    class _Hub:
        arani_root = tmp_path
        config = {"agent": {"runtime": "pi"}, "security": {"allow_network": True, "web_research_enabled": True}}

        def handle_request(self, text, mode="auto", **kw):
            seen["mode"] = mode
            seen["text"] = text
            return {"intent": "TASK", "status": "completed", "answer": "routed"}

    res = handle_message("Find two potential clients in Hospital domain for me", channel="cli", user="v", hub=_Hub())
    assert seen.get("mode") == "agent"
    assert res["status"] == "completed"

    # 2. Pitch kit tool generates unsent Markdown brief + logs activity into local CRM.
    crm_db = tmp_path / "data" / "arani_crm.db"
    crm_db.parent.mkdir(parents=True, exist_ok=True)
    store = CRMStore(crm_db)
    store.upsert_contact(name="Apex Hospital", company="Apex Hospital", email="ops@apexhospital.example")

    reg = build_registry(workspace_root=str(tmp_path), config={"security": {"allow_network": False}})
    assert "prospect_pitch_kit" in {t["name"] for t in reg.list_tools()}
    kit = reg.execute("prospect_pitch_kit", {
        "lead_name": "Apex Hospital",
        "offer_title": "AI Enquiry Assistant",
        "observed_gap": "No after-hours appointment chat flow",
        "contact_email": "ops@apexhospital.example",
    })
    assert kit["ok"] is True and kit["sent"] is False
    kit_text = (tmp_path / "pitch-kits" / "apex-hospital-pitch-kit.md").read_text(encoding="utf-8")
    assert "3-Slide Discovery Deck Outline" in kit_text
    assert "Draft WhatsApp Message" in kit_text

    # 3. ProactiveHeartbeat correlates unseen IMAP replies against CRM contacts on wake-up.
    monkeypatch.setenv("ARANI_IMAP_HOST", "imap.example.com")
    monkeypatch.setenv("ARANI_IMAP_USER", "me@example.com")
    monkeypatch.setenv("ARANI_IMAP_PASSWORD", "pw")
    import integrations.channels.email_watcher as ew
    monkeypatch.setattr(ew, "search_imap_messages", lambda **kw: {
        "ok": True,
        "messages": [
            {"from": "Apex Ops <ops@apexhospital.example>", "subject": "Re: AI Enquiry Assistant"},
            {"from": "random@newsletter.example", "subject": "Weekly digest"},
        ],
    })
    hb = ProactiveHeartbeat(tmp_path, allow_network=True)
    sig = hb.collect_signals()
    assert len(sig["outreach_replies"]) == 1
    assert "Apex Hospital" in sig["outreach_replies"][0]
    brief = hb.build_daily_brief(sig)
    assert "Outreach Replies Detected:" in brief


def test_workspace_preview_api_and_open_preview_tool(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as app_mod
    from tools.arani_tools import build_registry

    ws = tmp_path / "projects"
    ws.mkdir()
    (ws / "demo.html").write_text("<h1>Hello</h1>", encoding="utf-8")
    (ws / "hello.py").write_text("print('hi')", encoding="utf-8")
    (ws / ".env").write_text("SECRET=1", encoding="utf-8")

    monkeypatch.setattr(app_mod.gateway, "arani_root", tmp_path)
    monkeypatch.setitem(app_mod.gateway.config, "workspace", {"root": str(ws)})

    client = TestClient(app_mod.app, base_url="http://127.0.0.1:8765")
    listed = client.get("/api/v1/workspace/files").json()["files"]
    names = {f["name"] for f in listed}
    assert {"demo.html", "hello.py"}.issubset(names)
    assert ".env" not in names

    html = client.get("/api/v1/workspace/preview/demo.html")
    assert html.status_code == 200
    assert "sandbox" in html.headers.get("content-security-policy", "")
    assert "<h1>Hello</h1>" in html.text

    py = client.get("/api/v1/workspace/preview/hello.py")
    assert py.status_code == 200
    assert py.headers["content-type"].startswith("text/plain")

    assert client.get("/api/v1/workspace/preview/../secret.txt").status_code in {400, 403, 404}
    assert client.get("/api/v1/workspace/preview/.env").status_code in {400, 403, 404}

    opened = client.post("/api/v1/workspace/open", json={"target": "demo.html", "open_browser": False})
    assert opened.status_code == 200 and opened.json()["url"].endswith("/api/v1/workspace/preview/demo.html")
    assert client.post("/api/v1/workspace/open", json={"target": "file:///etc/passwd", "open_browser": False}).status_code == 400

    reg = build_registry(workspace_root=str(ws))
    tool_res = reg.execute("open_preview", {"target": "demo.html", "open_browser": False})
    assert tool_res["ok"] is True and tool_res["preview_url"] == "/api/v1/workspace/preview/demo.html"
    assert reg.execute("open_preview", {"target": "../escape.html", "open_browser": False})["ok"] is False


def test_notion_two_way_crm_sync_and_inr_default(tmp_path, monkeypatch):
    from core.crm.notion_sync import sync_crm_with_notion
    from core.crm.store import CRMStore
    import core.crm.notion_sync as ns

    store = CRMStore(tmp_path / "crm.db")
    local_c = store.upsert_contact(name="Apollo Clinic", company="Apollo Clinic", email="hi@apollo.example")
    local_d = store.upsert_deal(title="Website Redesign", contact_id=local_c["contact_id"], value=45000)
    assert local_d["currency"] == "INR"

    pushed_calls = []

    def fake_req(method, path, token, payload=None):
        if path == "/search":
            return {"results": [{"id": "db-1", "title": [{"plain_text": "ExampleCo Leads"}]}]}
        if path == "/databases/db-1/query":
            return {
                "results": [
                    {
                        "id": "pg-notion-1",
                        "properties": {
                            "Name": {"type": "title", "title": [{"plain_text": "City Hospital"}]},
                            "Email": {"type": "email", "email": "ops@city.example"},
                            "Stage": {"type": "select", "select": {"name": "proposal"}},
                            "Value": {"type": "number", "number": 75000},
                        },
                    }
                ]
            }
        if path == "/databases/db-1" and method == "GET":
            return {
                "properties": {
                    "Name": {"type": "title"},
                    "Email": {"type": "email"},
                    "Stage": {"type": "select"},
                    "Value": {"type": "number"},
                }
            }
        pushed_calls.append((method, path, payload))
        return {"id": "pg-new-1"}

    monkeypatch.setenv("NOTION_API_KEY", "ntn_test")
    monkeypatch.delenv("NOTION_LEADS_DATABASE_ID", raising=False)
    monkeypatch.setattr(ns, "_notion_request", fake_req)

    res = sync_crm_with_notion(store, allow_network=True, direction="both")
    assert res["ok"] is True
    assert res["database_id"] == "db-1"
    assert res["pulled"] == 1
    assert res["pushed"] == 2
    assert res["currency"] == "INR"
    assert any(c["name"] == "City Hospital" for c in store.list_contacts())
    assert any(m == "POST" and p == "/pages" for m, p, _ in pushed_calls)
    assert any(m == "PATCH" and p == "/pages/pg-notion-1" for m, p, _ in pushed_calls)
