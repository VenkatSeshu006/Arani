import datetime as dt
import json
from pathlib import Path

from memory.chunker import SemanticChunker
from tools.apply_patch import apply_unified_patch
from tools.audit_dependencies import AuditError, read_policy, read_uv_lock_packages
from tools.browser_axtree import count_axtree_nodes, format_axtree


def test_semantic_chunker_types():
    chunker = SemanticChunker(max_tokens=20, max_chars=80)
    ev = chunker.chunk("Long event description " * 10, doc_type="event")
    assert len(ev) == 1

    email = "Top reply message.\n\nOn Mon, Jan 1 Bob wrote:\nOlder quoted message."
    em_chunks = chunker.chunk(email, doc_type="email")
    assert len(em_chunks) >= 1 and "Top reply" in em_chunks[0].content

    doc = "## Section One\n" + ("word " * 40) + "\n\n## Section Two\nShort text."
    doc_chunks = chunker.chunk(doc, doc_type="document")
    assert len(doc_chunks) >= 2


def test_browser_axtree_and_unified_patch():
    snap = {
        "role": "WebArea",
        "name": "Home",
        "children": [
            {"role": "button", "name": "Submit"},
            {"role": "textbox", "name": "Email", "value": "a@b.com"},
        ],
    }
    assert count_axtree_nodes(snap) == 3
    text = format_axtree(snap, max_depth=2)
    assert '[button] "Submit"' in text
    assert 'value=a@b.com' in text

    orig = "line1\nline2\nline3\n"
    diff = "--- a/f.txt\n+++ b/f.txt\n@@ -1,3 +1,3 @@\n line1\n-line2\n+LINE_TWO\n line3\n"
    assert apply_unified_patch(orig, diff) == "line1\nLINE_TWO\nline3\n"

    try:
        apply_unified_patch("wrong\n", diff)
        assert False, "Expected ValueError on context mismatch"
    except ValueError:
        pass


def test_audit_dependencies_policy_and_lock(tmp_path: Path):
    policy = tmp_path / "policy.json"
    today = dt.date(2026, 12, 25)
    policy.write_text(
        json.dumps(
            {
                "schema": 1,
                "exceptions": [
                    {
                        "lockfile": "uv.lock",
                        "package": "demo",
                        "version": "1.0.0",
                        "advisories": ["GHSA-1234-5678"],
                        "reason": "Mitigated by loopback-only deployment and validated inputs.",
                        "upstream": "https://example.com/issue/1",
                        "expires": "2027-01-15",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    assert len(read_policy(policy, today=today)) == 1

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"schema": 2, "exceptions": []}), encoding="utf-8")
    try:
        read_policy(bad, today=today)
        assert False, "Expected AuditError"
    except AuditError:
        pass

    lock = tmp_path / "uv.lock"
    lock.write_text('[[package]]\nname = "alpha"\nversion = "1.2.3"\n', encoding="utf-8")
    assert read_uv_lock_packages(lock) == [{"name": "alpha", "version": "1.2.3"}]
