import sqlite3

from memory.knowledge import KnowledgeStore
import pytest
from starlette.testclient import TestClient

import ui.server as ui_server


def test_knowledge_index_search_filter_and_delete_are_local(tmp_path):
    workspace = tmp_path / "workspace"
    docs = workspace / "docs"
    docs.mkdir(parents=True)
    (docs / "guide.md").write_text(
        "# Local guide\n\nArani stores this sample document locally.",
        encoding="utf-8",
    )
    (workspace / "other.md").write_text(
        "A separate document about orchestration.",
        encoding="utf-8",
    )
    store = KnowledgeStore(tmp_path / "knowledge.db", workspace)

    indexed = store.index_file("docs/guide.md")
    assert indexed["search_mode"] == "keyword"
    assert indexed["chunk_count"] == 1
    hits = store.search("sample document")
    assert len(hits) == 1
    assert hits[0]["path"] == "docs/guide.md"
    assert hits[0]["content_is_untrusted"] is True
    assert store.search("orchestration", path_prefix="docs") == []
    assert store.list_documents()[0]["document_id"] == indexed["document_id"]

    (docs / "guide.md").write_text("Replacement content for the local guide.", encoding="utf-8")
    updated = store.index_file("docs/guide.md")
    assert updated["document_id"] == indexed["document_id"]
    assert store.search("sample document") == []
    assert store.search("replacement content")[0]["path"] == "docs/guide.md"
    assert store.delete_document(updated["document_id"]) is True
    assert store.delete_document(updated["document_id"]) is False
    assert store.search("replacement content") == []


def test_knowledge_index_enforces_workspace_and_text_bounds(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    large_text = ("bounded content " * 8_000)
    (workspace / "large.txt").write_text(large_text, encoding="utf-8")
    (workspace / "unsupported.bin").write_bytes(b"binary")
    store = KnowledgeStore(tmp_path / "knowledge.db", workspace)

    indexed = store.index_file("large.txt")
    assert indexed["truncated"] is True
    assert indexed["character_count"] == store.MAX_DOCUMENT_CHARS
    assert indexed["chunk_count"] <= 100

    for path in ("../outside.txt", str(tmp_path / "outside.txt")):
        with pytest.raises(ValueError, match="workspace"):
            store.index_file(path)

    with pytest.raises(ValueError, match="Unsupported"):
        store.index_file("unsupported.bin")


def test_knowledge_search_rejects_empty_queries_and_bounds_results(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "notes.md").write_text(
        "\n".join(f"local token{index} architecture note" for index in range(40)),
        encoding="utf-8",
    )
    store = KnowledgeStore(tmp_path / "knowledge.db", workspace)
    store.index_file("notes.md")

    with pytest.raises(ValueError, match="query"):
        store.search("  ")
    assert len(store.search("local architecture", limit=1_000)) <= store.MAX_SEARCH_RESULTS


def test_knowledge_store_releases_database_handles_after_operations(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "notes.md").write_text("Local database handle cleanup.", encoding="utf-8")
    database = tmp_path / "knowledge.db"
    store = KnowledgeStore(database, workspace)

    indexed = store.index_file("notes.md")
    store.search("database handle")
    store.list_documents()
    store.delete_document(indexed["document_id"])

    database.unlink()
    assert not database.exists()


def test_knowledge_store_migrates_existing_chunk_schema(tmp_path):
    database = tmp_path / "legacy.db"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TABLE knowledge_chunks (
                chunk_id INTEGER PRIMARY KEY,
                document_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                text TEXT NOT NULL
            )
            """
        )

    KnowledgeStore(database, tmp_path)

    with sqlite3.connect(database) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(knowledge_chunks)")
        }
    assert {"embedding_json", "embedding_model"} <= columns


class FakeEmbeddingClient:
    def embed(self, texts):
        return [
            [1.0, 0.0] if "automobile" in text.lower() or "car" in text.lower()
            else [0.0, 1.0]
            for text in texts
        ]


def test_local_semantic_and_hybrid_search_require_complete_vectors(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "vehicle.md").write_text(
        "An automobile uses roads and carries passengers.",
        encoding="utf-8",
    )
    (workspace / "garden.md").write_text(
        "A garden contains plants and soil.",
        encoding="utf-8",
    )
    store = KnowledgeStore(
        tmp_path / "knowledge.db",
        workspace,
        embedding_model="local-test-embedding",
        embedding_client=FakeEmbeddingClient(),
    )
    store.index_file("vehicle.md")
    store.index_file("garden.md")

    semantic = store.search("car", mode="semantic")
    assert semantic[0]["path"] == "vehicle.md"
    assert semantic[0]["content_is_untrusted"] is True
    hybrid = store.search("car", mode="hybrid")
    assert hybrid[0]["path"] == "vehicle.md"
    store.embedding_model = "different-model"
    with pytest.raises(RuntimeError, match="lack embeddings"):
        store.search("car", mode="semantic")

    keyword_store = KnowledgeStore(tmp_path / "keyword.db", workspace)
    with pytest.raises(RuntimeError, match="No local embedding model"):
        keyword_store.search("car", mode="semantic")

    incomplete = KnowledgeStore(
        tmp_path / "incomplete.db",
        workspace,
        embedding_model="local-test-embedding",
        embedding_client=FakeEmbeddingClient(),
    )
    incomplete.index_file("vehicle.md")
    incomplete.embedding_model = ""
    incomplete.index_file("garden.md")
    incomplete.embedding_model = "local-test-embedding"
    with pytest.raises(RuntimeError, match="lack embeddings"):
        incomplete.search("car", mode="semantic")


def test_knowledge_api_indexes_searches_lists_and_deletes(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    docs = workspace / "docs"
    docs.mkdir(parents=True)
    (docs / "architecture.md").write_text(
        "Arani architecture uses local task persistence.",
        encoding="utf-8",
    )
    monkeypatch.setattr(ui_server, "ROOT", tmp_path)
    monkeypatch.setattr(ui_server, "WORKSPACE_ROOT", workspace)
    headers = {"Origin": "http://127.0.0.1:8765"}

    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        indexed = client.post(
            "/api/knowledge/index",
            json={"path": "docs/architecture.md"},
            headers=headers,
        )
        assert indexed.status_code == 201
        document_id = indexed.json()["document"]["document_id"]

        results = client.get("/api/knowledge/search?q=task%20persistence")
        assert results.status_code == 200
        assert results.json()["mode"] == "keyword"
        assert results.json()["semantic_search_configured"] is False
        assert results.json()["results"][0]["path"] == "docs/architecture.md"
        assert results.json()["results"][0]["content_is_untrusted"] is True
        semantic_unconfigured = client.get(
            "/api/knowledge/search?q=task%20persistence&mode=semantic"
        )
        assert semantic_unconfigured.status_code == 409
        assert "embedding model" in semantic_unconfigured.json()["error"]
        semantic_recall_unconfigured = client.get(
            "/api/recall?q=task%20persistence&knowledge_mode=semantic"
        )
        assert semantic_recall_unconfigured.status_code == 409
        status = client.get("/api/knowledge/status")
        assert status.status_code == 200
        assert status.json()["keyword_search"] is True
        assert status.json()["semantic_search_configured"] is False

        recall = client.get("/api/recall?q=task%20persistence")
        assert recall.status_code == 200
        assert recall.json()["knowledge"][0]["path"] == "docs/architecture.md"

        documents = client.get("/api/knowledge/documents?limit=10")
        assert documents.status_code == 200
        assert [doc["document_id"] for doc in documents.json()["documents"]] == [document_id]

        invalid_search = client.get("/api/knowledge/search?q=a")
        assert invalid_search.status_code == 400
        missing = client.post(
            "/api/knowledge/index",
            json={"path": "../outside.md"},
            headers=headers,
        )
        assert missing.status_code == 400

        deleted = client.delete(
            f"/api/knowledge/documents/{document_id}",
            headers=headers,
        )
        assert deleted.status_code == 200
        assert client.get("/api/knowledge/search?q=task%20persistence").json()["results"] == []


def test_knowledge_api_exposes_semantic_search_only_when_local_model_configured(
    monkeypatch,
    tmp_path,
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "mobility.md").write_text(
        "Automobile transportation on public roads.",
        encoding="utf-8",
    )
    store = KnowledgeStore(
        tmp_path / "knowledge.db",
        workspace,
        embedding_model="configured-local-model",
        embedding_client=FakeEmbeddingClient(),
    )
    store.index_file("mobility.md")
    monkeypatch.setattr(ui_server, "_knowledge_store", lambda: store)

    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        status = client.get("/api/knowledge/status")
        results = client.get("/api/knowledge/search?q=car&mode=semantic")

    assert status.json()["semantic_search_configured"] is True
    assert results.status_code == 200
    assert results.json()["mode"] == "semantic"
    assert results.json()["results"][0]["path"] == "mobility.md"


def test_knowledge_store_reads_optional_embedding_model_config(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (tmp_path / "config.yaml").write_text(
        "model:\n"
        "  base_url: http://127.0.0.1:64733/v1\n"
        "  embedding_model: local-embedding\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(ui_server, "ROOT", tmp_path)
    monkeypatch.setattr(ui_server, "WORKSPACE_ROOT", workspace)

    store = ui_server._knowledge_store()

    assert store.embedding_model == "local-embedding"
    assert store.model_url == "http://127.0.0.1:64733/v1"


def test_knowledge_file_watcher_indexes_updates_and_deletes(tmp_path):
    from memory.knowledge import KnowledgeFileWatcher

    workspace = tmp_path / "workspace"
    mem_dir = workspace / "memory"
    mem_dir.mkdir(parents=True)
    notes = mem_dir / "MEMORY.md"
    notes.write_text("# Memory\n\nInitial alpha fact.", encoding="utf-8")

    store = KnowledgeStore(tmp_path / "knowledge.db", workspace)
    watcher = KnowledgeFileWatcher(store, watch_dirs=["memory"], poll_interval=0.2)

    first = watcher.scan_once()
    assert first == {"indexed": 1, "deleted": 0, "errors": 0}
    assert store.search("alpha")[0]["path"] == "memory/MEMORY.md"

    # Unchanged file is not re-indexed
    assert watcher.scan_once() == {"indexed": 0, "deleted": 0, "errors": 0}

    # Modified file is re-indexed
    notes.write_text("# Memory\n\nUpdated beta fact with extra detail.", encoding="utf-8")
    assert watcher.scan_once()["indexed"] == 1
    assert store.search("beta")[0]["path"] == "memory/MEMORY.md"

    # Deleted file is removed from index
    notes.unlink()
    assert watcher.scan_once() == {"indexed": 0, "deleted": 1, "errors": 0}
    assert store.search("beta") == []


def test_hybrid_search_falls_back_to_keyword_and_terminal_context_cites_sources(tmp_path):
    from memory.knowledge import retrieve_knowledge_context

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "release.md").write_text("Arani release gate requires local verification.", encoding="utf-8")

    class _FailingEmbedClient:
        def embed(self, texts):
            raise RuntimeError("embedding service offline")

    db_path = tmp_path / "data" / "arani_knowledge.db"
    store = KnowledgeStore(db_path, workspace)
    store.index_file("release.md")

    # Hybrid mode falls back to keyword hits even when embedding_model is missing or fails
    store.embedding_model = "local-test-embedding"
    store._embedding_client = _FailingEmbedClient()
    hits = store.search("release gate", mode="hybrid")
    assert hits and hits[0]["path"] == "release.md"

    ctx = retrieve_knowledge_context(tmp_path, {"workspace": {"root": str(workspace)}}, "release gate")
    assert "[source: release.md]" in ctx
    assert "local verification" in ctx


def test_knowledge_collections_and_relationship_graph(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "alpha.md").write_text("Alpha project architecture notes.", encoding="utf-8")
    (workspace / "beta.md").write_text("Beta project architecture notes.", encoding="utf-8")

    store = KnowledgeStore(tmp_path / "knowledge.db", workspace)
    a = store.index_file("alpha.md", collection="alpha")
    b = store.index_file("beta.md", collection="beta")

    assert [d["path"] for d in store.list_documents(collection="alpha")] == ["alpha.md"]
    assert [h["path"] for h in store.search("architecture", collection="beta")] == ["beta.md"]

    assert store.link_documents(a["document_id"], b["document_id"], relation="depends_on") is True
    related = store.related_documents(a["document_id"])
    assert len(related) == 1
    assert related[0]["path"] == "beta.md"
    assert related[0]["relation"] == "depends_on"
    assert related[0]["direction"] == "outbound"


def test_crawler_change_monitor_and_optional_scrapy_guard(tmp_path):
    from tools.crawler import crawl, scrapy_available

    class _FakeWeb:
        def __init__(self):
            self.version = 1

        def fetch_webpage(self, url, full_text=True, crawl=True):
            return {
                "success": True,
                "url": url,
                "title": "Docs",
                "content": f"Documentation body version {self.version}",
                "links": [],
                "metadata": {},
            }

    cfg = {"security": {"allow_network": True, "web_research_enabled": True}, "workspace": {"root": str(tmp_path)}}
    web = _FakeWeb()
    first = crawl(tmp_path, cfg, "https://docs.example.com", web=web)
    assert first["indexed"] == 1
    assert first["changed_urls"] == []

    web.version = 2
    refreshed = crawl(tmp_path, cfg, "https://docs.example.com", refresh=True, web=web)
    assert refreshed["indexed"] == 1
    assert refreshed["changed_urls"] == ["https://docs.example.com/"]

    if not scrapy_available():
        with pytest.raises(RuntimeError, match="Scrapy is not installed"):
            crawl(tmp_path, cfg, "https://docs.example.com", web=web, engine="scrapy")


def test_terminal_knowledge_commands_and_harness_lesson_evaluation(tmp_path, monkeypatch):
    import arani
    from core.harness_learning import ExperienceLibrary

    workspace = tmp_path / "workspace" / "projects"
    workspace.mkdir(parents=True)
    (workspace / "guide.md").write_text("Deployment checklist for Arani.", encoding="utf-8")
    (tmp_path / "config.yaml").write_text(f"workspace:\n  root: {str(workspace)!r}\n", encoding="utf-8")

    printed = []
    monkeypatch.setattr(arani.console, "print", lambda *a, **kw: printed.append(a[0] if a else ""))
    assert arani._handle_slash_command("/knowledge index guide.md", None, [], None, tmp_path) is True
    assert arani._handle_slash_command("/knowledge status", None, [], None, tmp_path) is True
    assert arani._handle_slash_command("/knowledge list", None, [], None, tmp_path) is True
    assert arani._handle_slash_command("/knowledge search checklist", None, [], None, tmp_path) is True
    assert arani._handle_slash_command("/knowledge rebuild", None, [], None, tmp_path) is True
    assert any("guide.md" in str(item) for item in printed)

    lib = ExperienceLibrary(tmp_path / "harness")
    lib.record_experience("coding", "t-win", cue="pytest", lesson="Check imports", evidence="Passed")
    assert lib.evaluate_lesson("coding", "t-win", True)["status"] == "active"
    assert lib.evaluate_lesson("coding", "t-win", True)["status"] == "promoted"

    lib.record_experience("coding", "t-bad", cue="pytest", lesson="Bad rule", evidence="Failed")
    assert lib.evaluate_lesson("coding", "t-bad", False)["status"] == "active"
    assert lib.evaluate_lesson("coding", "t-bad", False)["status"] == "retired"
    assert not lib.entry_path("coding", "t-bad").exists()


def test_unified_api_knowledge_endpoints(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as app_mod

    workspace = tmp_path / "workspace" / "projects"
    workspace.mkdir(parents=True)
    (workspace / "arch.md").write_text("Arani unified architecture specification.", encoding="utf-8")

    with TestClient(app_mod.app, base_url="http://127.0.0.1:8765") as client:
        monkeypatch.setattr(app_mod.gateway, "arani_root", tmp_path)
        monkeypatch.setattr(app_mod.gateway, "config", {"workspace": {"root": str(workspace)}})
        idx = client.post("/api/v1/knowledge/index", json={"path": "arch.md", "collection": "core"})
        assert idx.status_code == 200
        doc_id = idx.json()["document"]["document_id"]

        st = client.get("/api/v1/knowledge/status")
        assert st.status_code == 200 and st.json()["document_count"] == 1

        docs = client.get("/api/v1/knowledge/documents?collection=core")
        assert docs.status_code == 200 and len(docs.json()["documents"]) == 1

        sr = client.get("/api/v1/knowledge/search?q=architecture&collection=core")
        assert sr.status_code == 200 and sr.json()["results"][0]["path"] == "arch.md"

        dl = client.delete(f"/api/v1/knowledge/documents/{doc_id}")
        assert dl.status_code == 200 and dl.json()["deleted"] is True


def test_xlsx_indexing_offline_embedding_fallback_robots_and_tool_registry(tmp_path):
    from tools.arani_tools import build_registry
    from tools.asset_builders import WorkspaceAssetBuilders
    from tools.crawler import crawl
    from tools.filesystem import AraniFilesystem

    workspace = tmp_path / "workspace" / "projects"
    workspace.mkdir(parents=True)
    WorkspaceAssetBuilders(AraniFilesystem(workspace)).create_xlsx_workbook(
        "budget.xlsx", sheets=[{"name": "Q1", "rows": [["Item", "Cost"], ["Hosting", 420]]}]
    )

    class _DownEmbed:
        def embed(self, texts):
            raise RuntimeError("Foundry offline")

    store = KnowledgeStore(
        tmp_path / "data" / "arani_knowledge.db",
        workspace,
        embedding_model="qwen3-embedding-0.6b-generic-cpu:1",
        embedding_client=_DownEmbed(),
    )
    res = store.index_file("budget.xlsx")
    assert res["search_mode"] == "keyword"
    assert res["embedding_fallback"] is True
    assert store.search("Hosting")[0]["path"] == "budget.xlsx"

    reg = build_registry(config={"workspace": {"root": str(workspace)}})
    names = {t["name"] for t in reg.list_tools()}
    assert {"knowledge_index", "knowledge_search", "knowledge_list", "knowledge_delete", "knowledge_status",
            "knowledge_reindex", "knowledge_ingest_url", "knowledge_ingest_folder"}.issubset(names)
    col = tmp_path.name
    folder_res = reg.execute("knowledge_ingest_folder", {"relative_folder": ".", "collection": col})
    assert folder_res["indexed"] >= 1
    assert reg.execute("knowledge_ingest_folder", {"relative_folder": ".", "collection": col})["skipped_unchanged"] >= 1
    assert reg.execute("knowledge_reindex", {"collection": col})["reindexed"] >= 1
    for doc in reg.execute("knowledge_list", {"collection": col}):
        reg.execute("knowledge_delete", {"document_id": doc["document_id"]})


def test_onboard_url_capability_crawls_stores_memory_and_drafts_skill(tmp_path):
    from core.frontdoor import handle_message
    from integrations.capability_onboarding import onboard_url_capability
    from memory.manager import MemoryManager
    from skills.manager import SkillManager
    from tools.arani_tools import build_registry

    class _FakeWeb:
        def inspect_url_safety(self, url):
            return {"safe": True, "reason": "ok"}

        def fetch_webpage(self, url, full_text=True, crawl=True):
            return {
                "success": True,
                "url": url,
                "title": "Acme SDK Docs",
                "content": "Acme SDK provides fast streaming webhooks and token verification.",
                "links": [],
                "metadata": {},
            }

    ws = tmp_path / "workspace" / "projects"
    ws.mkdir(parents=True)
    cfg = {"security": {"allow_network": True, "web_research_enabled": True}, "workspace": {"root": str(ws)}}
    out = onboard_url_capability(
        tmp_path, cfg, "https://docs.acme.example/sdk", goal="Add Acme webhook verification", web=_FakeWeb()
    )
    assert out["status"] == "completed"
    assert out["crawl"]["indexed"] == 1
    assert out["memory_recorded"] is True
    assert out["passages"] and "webhooks" in out["passages"][0]["text"]
    assert SkillManager(tmp_path / "skills" / "library").list_drafts()
    assert MemoryManager(db_path=tmp_path / "memory" / "arani_memory.db").all_memories()

    reg = build_registry(config=cfg)
    assert "onboard_project_url" in {t["name"] for t in reg.list_tools()}

    calls = []

    class _AgentHub:
        arani_root = tmp_path
        config = cfg

        def handle_request(self, text, **kwargs):
            calls.append((text, kwargs.get("mode")))
            return {"intent": "TASK", "status": "completed", "answer": "Onboarded."}

    res = handle_message("add https://docs.acme.example/sdk into Arani features and memory", "cli", "local", hub=_AgentHub())
    assert res["status"] == "completed"
    assert calls and calls[0][1] == "agent"

    from tools.crawler import crawl

    class _RobotsWeb:
        def fetch_webpage(self, url, full_text=True, crawl=True):
            if url.endswith("/robots.txt"):
                return {"success": True, "url": url, "content": "User-agent: *\nDisallow: /private", "links": []}
            return {"success": True, "url": url, "title": "Private", "content": "Secret", "links": [], "metadata": {}}

    cfg = {"security": {"allow_network": True, "web_research_enabled": True}, "workspace": {"root": str(ws)}}
    out = crawl(tmp_path, cfg, "https://site.example/private/doc", web=_RobotsWeb())
    assert out["indexed"] == 0


def test_rag_pattern_store_seeds_retrieves_and_persists_custom_patterns(tmp_path):
    from memory.patterns import open_pattern_store, retrieve_patterns, save_pattern, seed_default_patterns
    from tools.arani_tools import build_registry

    store = open_pattern_store(tmp_path, {})
    first_added = seed_default_patterns(store)
    assert first_added >= 8
    assert seed_default_patterns(store) == 0  # idempotent

    ctx = retrieve_patterns(tmp_path, {}, "find freelance clients and build outreach playbook", limit=2)
    assert "Retrieved RAG patterns" in ctx
    assert "prospect-outreach-playbook" in ctx or "clients-scoping" in ctx

    save_pattern(store, "custom-saas", "SaaS Trial Follow-up", "Follow up on day 3 with one product tip.")
    direct = store.search("SaaS trial follow up", limit=3, collection="patterns", mode="keyword")
    assert any("custom-saas" in hit.get("path", "") for hit in direct)

    reg = build_registry(str(tmp_path), config={"security": {"allow_network": False}})
    assert "pattern_store" in {t["name"] for t in reg.list_tools()}
    up = reg.execute("pattern_store", {"operation": "upsert", "key": "test-tmp-pattern", "title": "Temp Pattern", "body": "Verify tool roundtrip for unique-token-9482."})
    assert up["ok"] is True
    try:
        found = reg.execute("pattern_store", {"operation": "search", "query": "unique-token-9482"})
        assert found["ok"] is True
        assert any("test-tmp-pattern" in hit.get("path", "") for hit in found["results"])
    finally:
        deleted = reg.execute("pattern_store", {"operation": "delete", "key": "test-tmp-pattern"})
        assert deleted["ok"] is True


def test_chat_export_indexes_selected_visible_branch_only(tmp_path):
    import json
    import pytest

    def node(parent, role, text):
        return {"parent": parent, "message": {"author": {"role": role},
                "content": {"content_type": "text", "parts": [text]}}}

    store = KnowledgeStore(tmp_path / "index.db", tmp_path)
    path = tmp_path / "sample.chat.json"
    nodes = {"root": node(None, "system", "privateprompt"),
             "a": node("root", "user", "question"),
             "b": node("a", "assistant", "oldbranch"),
             "c": node("a", "assistant", "selectedanswer")}
    path.write_text(json.dumps([{"mapping": nodes, "current_node": "c"}]))
    store.index_file(path.name)
    hit, = store.search("selectedanswer")
    assert hit["content_is_untrusted"] and "question" in hit["text"]
    assert not store.search("oldbranch") and not store.search("privateprompt")
    nodes["root"]["parent"] = "c"
    path.write_text(json.dumps({"mapping": nodes, "current_node": "c"}))
    with pytest.raises(ValueError, match="circular"):
        store.index_file(path.name)
