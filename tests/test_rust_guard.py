"""Tests for the standalone Rust `arani-guard` bridge and diagnostics."""

from types import SimpleNamespace
import subprocess

from core.gateway import collect_doctor_report
from core.sandbox.rust_guard import (
    extract_text_with_rust_guard,
    find_rust_guard,
    run_in_rust_guard,
    rust_guard_status,
)


def test_rust_guard_reports_missing_binary_and_fails_closed(tmp_path):
    assert find_rust_guard(tmp_path) is None
    status = rust_guard_status(tmp_path)
    assert status == {"binary_available": False, "path": None}

    res = run_in_rust_guard(["python", "-V"], arani_root=tmp_path)
    assert res["available"] is False
    assert res["returncode"] == 127
    assert extract_text_with_rust_guard("<p>hello</p>", arani_root=tmp_path) is None

    report = collect_doctor_report(arani_root=tmp_path, config={"security": {"allow_network": False}})
    assert report["sandbox"]["rust_guard"] == {"binary_available": False, "path": None}


def test_rust_guard_executes_and_extracts_when_binary_present(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / ("arani-guard.exe" if __import__("os").name == "nt" else "arani-guard")
    exe.write_bytes(b"")

    assert find_rust_guard(tmp_path) == exe
    assert rust_guard_status(tmp_path)["binary_available"] is True

    def fake_run(cmd, **kwargs):
        if cmd[1] == "run":
            return SimpleNamespace(
                returncode=0,
                stdout='{"returncode":0,"stdout":"ok\\n","stderr":"","timed_out":false,"job_isolated":true}',
                stderr="",
            )
        return SimpleNamespace(returncode=0, stdout='{"text":"Arani Local AI","char_count":14}', stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    run_res = run_in_rust_guard(["python", "-c", "print('ok')"], timeout=10, arani_root=tmp_path)
    assert run_res["available"] is True
    assert run_res["returncode"] == 0
    assert run_res["job_isolated"] is True
    assert run_res["stdout"] == "ok\n"

    text = extract_text_with_rust_guard("<h1>Arani</h1><p>Local AI</p>", arani_root=tmp_path)
    assert text == "Arani Local AI"
