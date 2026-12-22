"""Explicit opt-in smoke test for a real local Linux Docker daemon."""
import os, subprocess, uuid, pytest
from core.sandbox.docker_backend import SessionDockerSandbox, DockerSandboxBackend


@pytest.mark.skipif(os.getenv("ARANI_TEST_DOCKER") != "1", reason="requires local Docker engine")
def test_live_docker(tmp_path):
    # pytest creates tmp_path with 0700 on Linux; --user=65534:65534 needs 0755/0644 to read :ro mounts.
    tmp_path.chmod(0o755)
    marker = tmp_path / "marker"
    marker.write_text("original")
    marker.chmod(0o644)
    box = SessionDockerSandbox(uuid.uuid4().hex)
    probe = """set -eu
test "$(id -u)" != 0
test "$(cat marker)" = original
! touch /workspace/forbidden
! touch /rootfile
grep -Eq '^NoNewPrivs:[[:space:]]+1$' /proc/self/status
grep -Eq '^CapEff:[[:space:]]+0+$' /proc/self/status
python -c "import socket; assert [name for _,name in socket.if_nameindex()]==['lo']"
echo complete >/tmp/result
cat /tmp/result"""
    result = DockerSandboxBackend().run(probe, str(tmp_path))
    assert result["returncode"] == 0 and result["stdout"].strip() == "complete", result
    try:
        result = box.run(probe, str(tmp_path))
        assert result["returncode"] == 0 and result["stdout"].strip() == "complete", result
        assert box.ensure_running(str(tmp_path))["reused"]
        assert not box.ensure_running()["ok"]
        assert box.run("cat /tmp/result", str(tmp_path))["stdout"].strip() == "complete"
        assert marker.read_text() == "original" and not (tmp_path / "forbidden").exists()
        assert box.cleanup()
        assert not box.ensure_running(str(tmp_path))["reused"]
        box.timeout = 2
        assert box.run("sleep 30", str(tmp_path))["returncode"] == 124
        names = subprocess.check_output(["docker", "ps", "-a", "--format", "{{.Names}}"], text=True)
        assert box.container_name not in names.splitlines()
    finally:
        box.cleanup()

