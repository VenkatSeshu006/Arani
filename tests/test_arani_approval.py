from pathlib import Path

from core.arani_approval import (
    build_arani_upgrade_approval_details,
    make_arani_upgrade_approval_callback,
)


def test_arani_source_approval_shows_the_proposed_diff(tmp_path):
    source = tmp_path / "module.py"
    source.write_text("value = 1\n", encoding="utf-8")

    details = build_arani_upgrade_approval_details(
        "safe_write_file",
        source,
        {"content": "value = 2\n"},
    )

    assert details["target"] == str(source)
    assert "value = 1" in details["diff"]
    assert "value = 2" in details["diff"]
    assert details["items"][0]["category"] == "arani_self_modification"


def test_arani_source_approval_callback_uses_the_broker():
    requests = []
    callback = make_arani_upgrade_approval_callback(
        lambda kind, details: requests.append((kind, details)) or True
    )

    approved = callback("safe_write_file", Path("module.py"), {"content": "value = 2\n"})

    assert approved is True
    assert requests[0][0] == "arani_source_change"
    assert requests[0][1]["task"].endswith("module.py")
