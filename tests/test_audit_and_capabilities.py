import sqlite3
from pathlib import Path

from security.audit_log import AuditLog
from security.capabilities import Capability, CapabilityPolicy


def test_merkle_audit_log_tamper_detection(tmp_path: Path):
    db = tmp_path / "audit.db"
    log = AuditLog(db)
    log.log("scan", {"file": "a.py"}, action_taken="allow", timestamp=1.0)
    log.log("block", {"file": "b.py"}, action_taken="block", timestamp=2.0)
    assert log.verify_chain() == (True, None)
    log.close()

    conn = sqlite3.connect(str(db))
    conn.execute("UPDATE security_events SET action_taken = 'allow' WHERE id = 2")
    conn.commit()
    conn.close()

    log2 = AuditLog(db)
    assert log2.verify_chain() == (False, 2)
    log2.close()


def test_capability_policy_rbac():
    pol = CapabilityPolicy(default_deny=True)
    pol.grant("researcher", Capability.FILE_READ.value, "docs/*")
    pol.grant("researcher", "network:*", "*")
    pol.deny("researcher", Capability.FILE_WRITE.value)

    assert pol.check("researcher", "file:read", "docs/a.md") is True
    assert pol.check("researcher", "file:read", "secrets/a.md") is False
    assert pol.check("researcher", "network:fetch", "https://example.com") is True
    assert pol.check("researcher", "file:write", "docs/a.md") is False
    assert pol.check("unknown", "file:read", "docs/a.md") is False
