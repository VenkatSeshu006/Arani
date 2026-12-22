"""
Arani Docker Sandbox Backend — runs commands in an isolated container.

Usage:
    backend = DockerSandboxBackend()
    result = backend.run("python script.py", workspace_path="/tmp/work")
"""

import hashlib
import shutil
import subprocess
from pathlib import Path


def docker_daemon_status(timeout: int = 3) -> dict:
    """Check both Docker CLI presence and whether the Docker daemon responds."""
    if shutil.which("docker") is None:
        return {"cli_available": False, "daemon_ready": False, "server_version": "", "error": "Docker CLI not found on PATH."}
    try:
        proc = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        if proc.returncode == 0:
            return {"cli_available": True, "daemon_ready": True, "server_version": proc.stdout.strip(), "error": ""}
        detail = (proc.stderr or proc.stdout or "Docker daemon unreachable.").strip()[:200]
        return {"cli_available": True, "daemon_ready": False, "server_version": "", "error": detail}
    except Exception as exc:
        return {"cli_available": True, "daemon_ready": False, "server_version": "", "error": str(exc)[:200]}


class DockerSandboxBackend:
    """Wraps docker run --rm --network=none for safe sandboxed execution."""

    def __init__(self, image: str = "python:3.11-slim", timeout: int = 30):
        self.image = image
        self.timeout = timeout
        self._available: bool | None = None

    def is_available(self) -> bool:
        if self._available is None:
            self._available = shutil.which("docker") is not None
        return self._available

    def is_daemon_ready(self) -> bool:
        return bool(docker_daemon_status()["daemon_ready"])

    def run(
        self,
        command: str,
        workspace_path: str | None = None,
        env: dict[str, str] | None = None,
    ) -> dict:
        """Run command in isolated container. Returns {stdout, stderr, returncode}."""
        if not self.is_available():
            return {"stdout": "", "stderr": "Docker not available.", "returncode": 127}

        from uuid import uuid4
        name = "arani-job-" + uuid4().hex
        cmd = [
            "docker", "run", "--rm", "--name", name,
            "--network=none",
            "--user=65534:65534",
            "--read-only",
            "--tmpfs=/tmp:rw,nosuid,nodev,size=64m",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--memory=256m",
            "--cpus=1",
            "--pids-limit=64",
        ]

        if workspace_path:
            workspace = Path(workspace_path).resolve()
            cmd += ["-v", f"{workspace}:/workspace:ro", "-w", "/workspace"]

        if env:
            for k, v in env.items():
                cmd += ["-e", f"{k}={v}"]

        cmd += [self.image, "sh", "-c", command]

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
            )
            return {
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "returncode": proc.returncode,
            }
        except subprocess.TimeoutExpired:
            try:
                subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                pass
            return {"stdout": "", "stderr": f"Timed out after {self.timeout}s.", "returncode": 124}
        except Exception as exc:
            return {"stdout": "", "stderr": str(exc), "returncode": 1}


class SSHSandboxBackend:
    """Runs commands on an explicitly configured remote host via SSH (fail-closed)."""

    def __init__(self, host: str = "", timeout: int = 30):
        self.host = (host or "").strip()
        self.timeout = timeout

    def is_available(self) -> bool:
        return bool(self.host and shutil.which("ssh"))

    def run(self, command: str) -> dict:
        if not self.host:
            return {"stdout": "", "stderr": "SSH host not configured.", "returncode": 127}
        if not shutil.which("ssh"):
            return {"stdout": "", "stderr": "ssh binary not available.", "returncode": 127}
        try:
            proc = subprocess.run(
                ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", self.host, command],
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
            return {"stdout": proc.stdout, "stderr": proc.stderr, "returncode": proc.returncode}
        except subprocess.TimeoutExpired:
            return {"stdout": "", "stderr": f"Timed out after {self.timeout}s.", "returncode": 124}
        except Exception as exc:
            return {"stdout": "", "stderr": str(exc), "returncode": 1}


def build_ssh_tunnel_command(
    remote_host: str,
    local_port: int = 7860,
    remote_port: int = 7860,
    *,
    reverse: bool = False,
) -> list[str]:
    """Build an SSH port-forwarding command (local or reverse) for remote Arani access."""
    host = str(remote_host or "").strip()
    if not host:
        raise ValueError("remote_host must be non-empty.")
    flag = "-R" if reverse else "-L"
    return [
        "ssh",
        "-N",
        "-o", "ExitOnForwardFailure=yes",
        "-o", "ServerAliveInterval=30",
        flag,
        f"127.0.0.1:{int(remote_port)}:127.0.0.1:{int(local_port)}",
        host,
    ]


def tailscale_status() -> dict:
    """Return local Tailscale daemon status via `tailscale status --json`, or available=False."""
    import json
    if not shutil.which("tailscale"):
        return {"available": False, "running": False, "self_ip": None}
    try:
        proc = subprocess.run(
            ["tailscale", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {"available": True, "running": False, "self_ip": None}
        data = json.loads(proc.stdout)
        self_node = data.get("Self") or {}
        ips = self_node.get("TailscaleIPs") or []
        return {
            "available": True,
            "running": data.get("BackendState") == "Running",
            "self_ip": ips[0] if ips else None,
            "dns_name": self_node.get("DNSName"),
        }
    except Exception as exc:
        return {"available": True, "running": False, "self_ip": None, "error": str(exc)}


def build_tailscale_serve_command(local_port: int = 7860, *, funnel: bool = False) -> list[str]:
    """Build a `tailscale serve` (or `tailscale funnel`) command for the local Arani port."""
    subcmd = "funnel" if funnel else "serve"
    return ["tailscale", subcmd, f"http://127.0.0.1:{int(local_port)}"]


def _sandbox_container_name(session_id: str) -> str:
    import hashlib
    import re
    clean = re.sub(r"[^a-zA-Z0-9_.-]+", "-", str(session_id or "default")).strip("-")[:24] or "session"
    digest = hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()[:8]
    return f"arani-sbx-{clean}-{digest}"


def resolve_sandbox_policy(
    *,
    origin_channel: str | None = None,
    conversation_id: str | None = None,
    config: dict | None = None,
) -> dict:
    """Resolve OpenClaw-style per-session sandbox policy (main=host, untrusted DM/group=docker)."""
    cfg = config or {}
    sbx_cfg = (cfg.get("security") or {}).get("sandbox") or cfg.get("sandbox") or {}
    policy_mode = str(sbx_cfg.get("mode") or "non-main").strip().lower()
    ch = str(origin_channel or "").strip().lower()
    conv = str(conversation_id or "").strip()
    if not ch and ":" in conv:
        ch = conv.split(":", 1)[0].strip().lower()

    is_channel = bool(ch and ch not in {"cli", "api", "ui", "local", "main"})
    if policy_mode == "off":
        docker_isolated = False
    elif policy_mode == "all":
        docker_isolated = True
    else:  # "non-main" (default): main=host, DM/group=docker
        docker_isolated = is_channel

    session_key = conv or (f"{ch}:dm" if ch else "main")
    return {
        "policy": policy_mode,
        "mode": "docker" if docker_isolated else "host",
        "docker_isolated": docker_isolated,
        "scope": "session" if docker_isolated else "main",
        "session_key": session_key,
        "container_name": _sandbox_container_name(session_key) if docker_isolated else None,
    }


class SessionDockerSandbox:
    """Per-session hardened Docker container (main=host, DM/group=session container)."""

    def __init__(self, session_id: str, image: str = "python:3.11-slim", timeout: int = 30):
        self.session_id = str(session_id or "default")
        self.container_name = _sandbox_container_name(self.session_id)
        self.image = image
        self.timeout = timeout
        self._available: bool | None = None

    def is_available(self) -> bool:
        if self._available is None:
            self._available = shutil.which("docker") is not None
        return self._available

    def is_daemon_ready(self) -> bool:
        return bool(docker_daemon_status()["daemon_ready"])

    def _owner(self):
        return hashlib.sha256(self.session_id.encode()).hexdigest()

    def ensure_running(self, workspace_path: str | None = None) -> dict:
        if not self.is_available():
            return {"ok": False, "returncode": 127, "stderr": "Docker CLI is not available."}
        try:
            return self._start(workspace_path)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": False, "stderr": f"Docker engine unavailable: {exc}", "returncode": 125}

    def _start(self, workspace_path):
        workspace = str(Path(workspace_path).resolve()) if workspace_path else ""
        policy = hashlib.sha256(f"v2|{self.image}|{workspace}".encode()).hexdigest()
        if not self.is_available():
            return {"ok": False, "stderr": "Docker not available.", "returncode": 127}
        inspect_proc = subprocess.run(
            ["docker", "inspect", "--type=container", "-f",
             '{{.Id}} {{.State.Running}} {{index .Config.Labels "arani.session"}} {{index .Config.Labels "arani.policy"}}',
             self.container_name],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if inspect_proc.returncode == 0:
            fields = inspect_proc.stdout.strip().split()
            if len(fields) != 4 or fields[2:] != [self._owner(), policy]:
                return {"ok": False, "returncode": 125, "stderr": "Container ownership or workspace mismatch"}
            if fields[1] == "true":
                return {"ok": True, "container": self.container_name, "id": fields[0], "reused": True}
            subprocess.run(["docker", "rm", fields[0]], capture_output=True, timeout=10)
        cmd = [
            "docker", "run", "-d",
            "--name", self.container_name,
            "--label", f"arani.session={self._owner()}",
            "--label", f"arani.policy={policy}",
            "--network=none",
            "--user=65534:65534",
            "--read-only",
            "--tmpfs=/tmp:rw,nosuid,nodev,size=64m",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--memory=256m",
            "--cpus=1",
            "--pids-limit=64",
        ]
        if workspace_path:
            workspace = Path(workspace_path).resolve()
            cmd += ["-v", f"{workspace}:/workspace:ro", "-w", "/workspace"]
        cmd += [self.image, "sleep", "infinity"]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=self.timeout)
        return {
            "ok": proc.returncode == 0,
            "container": self.container_name,
            "reused": False,
            "id": proc.stdout.strip(),
            "stderr": proc.stderr,
            "returncode": proc.returncode,
        }

    def run(self, command: str, workspace_path: str | None = None) -> dict:
        started = self.ensure_running(workspace_path=workspace_path)
        if not started.get("ok"):
            return {"stdout": "", "stderr": started.get("stderr", "Failed to start session container."), "returncode": started.get("returncode", 1)}
        try:
            proc = subprocess.run(
                ["docker", "exec", started["id"], "sh", "-c", command],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
            )
            return {"stdout": proc.stdout, "stderr": proc.stderr, "returncode": proc.returncode}
        except subprocess.TimeoutExpired:
            # Ending docker exec alone leaves the guest command running.
            removed = self.cleanup()
            return {"stdout": "", "stderr": f"Timed out after {self.timeout}s. Session removed: {removed}", "returncode": 124}
        except Exception as exc:
            return {"stdout": "", "stderr": str(exc), "returncode": 1}

    def cleanup(self) -> bool:
        if not self.is_available():
            return False
        try:
            inspect = subprocess.run(["docker", "inspect", "--type=container", "-f",
                                      '{{.Id}} {{index .Config.Labels "arani.session"}}', self.container_name],
                                     capture_output=True, text=True, timeout=10)
            fields = inspect.stdout.split()
            if inspect.returncode or len(fields) != 2 or fields[1] != self._owner():
                return False
            return subprocess.run(["docker", "rm", "-f", fields[0]], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False


class ServerlessSandboxBackend:
    """Serverless persistent sandbox backend (Daytona / Modal / HTTP) with auto-hibernate."""

    def __init__(
        self,
        provider: str = "daytona",
        endpoint: str = "",
        token: str = "",
        timeout: int = 60,
        auto_hibernate_seconds: int = 300,
        transport=None,
    ):
        import os
        self.provider = str(provider or os.environ.get("ARANI_SANDBOX_PROVIDER") or "daytona").strip().lower()
        self.endpoint = str(endpoint or os.environ.get("ARANI_SANDBOX_ENDPOINT") or "").strip().rstrip("/")
        self.token = str(token or os.environ.get("ARANI_SANDBOX_TOKEN") or "").strip()
        self.timeout = max(5, int(timeout))
        self.auto_hibernate_seconds = max(30, int(auto_hibernate_seconds))
        self.transport = transport

    def is_available(self) -> bool:
        return bool(self.endpoint and self.token)

    def _post(self, path: str, body: dict) -> dict:
        url = f"{self.endpoint}{path}"
        if self.transport is not None:
            return self.transport("POST", url, body)
        import requests
        resp = requests.post(
            url,
            json=body,
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            return {"stdout": "", "stderr": f"HTTP {resp.status_code}", "returncode": 1}
        return resp.json()

    def run(self, command: str, workspace_id: str = "default") -> dict:
        if not self.is_available():
            return {"stdout": "", "stderr": "Serverless sandbox endpoint/token not configured.", "returncode": 127}
        try:
            data = self._post(
                "/exec",
                {
                    "provider": self.provider,
                    "workspace_id": str(workspace_id or "default"),
                    "command": command,
                    "auto_hibernate_seconds": self.auto_hibernate_seconds,
                },
            )
            return {
                "stdout": str(data.get("stdout", "")),
                "stderr": str(data.get("stderr", "")),
                "returncode": int(data.get("returncode", 0)),
                "sandbox_id": data.get("sandbox_id"),
                "provider": self.provider,
            }
        except Exception as exc:
            return {"stdout": "", "stderr": str(exc), "returncode": 1}

    def hibernate(self, sandbox_id: str) -> dict:
        if not self.is_available():
            return {"ok": False, "error": "Serverless sandbox endpoint/token not configured."}
        try:
            return self._post("/hibernate", {"provider": self.provider, "sandbox_id": str(sandbox_id)})
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
