"""Fail-closed outbound network protocol helpers (SSH, POP3, FTP/FTPS, DNS, DB, TCP, UDP).

All functions refuse execution when `allow_network=False` (unless a mock/transport is tested)
and use Python stdlib wherever possible with clear optional-driver errors for DB engines.
"""

from __future__ import annotations

import ftplib
from pathlib import Path
import poplib
import re
import shutil
import socket
import subprocess
from typing import Any

_VALID_HOST_RE = re.compile(r"^[a-zA-Z0-9._:\-\[\]]{1,253}$")
_READ_ONLY_SQL_RE = re.compile(r"^\s*(?:SELECT|WITH|SHOW|DESCRIBE|EXPLAIN|PRAGMA)\b", re.I)


def _check_net(allow_network: bool, protocol: str) -> dict[str, Any] | None:
    if not allow_network:
        return {"ok": False, "error": f"{protocol} blocked (security.allow_network=false)."}
    return None


def _validate_host_port(host: str, port: int) -> tuple[str, int]:
    clean_host = str(host or "").strip()
    if not clean_host or not _VALID_HOST_RE.match(clean_host):
        raise ValueError(f"Invalid host: {host!r}")
    p = int(port)
    if not (1 <= p <= 65535):
        raise ValueError(f"Invalid port: {port!r}")
    return clean_host, p


def ssh_exec(
    host: str,
    username: str,
    command: str,
    *,
    port: int = 22,
    key_path: str = "",
    password: str = "",
    trust_new_host: bool = False,
    timeout: int = 20,
    allow_network: bool = False,
) -> dict[str, Any]:
    """Run a command over outbound SSH (OpenSSH key auth, or optional paramiko for password auth)."""
    if blocked := _check_net(allow_network, "Outbound SSH"):
        return blocked
    clean_host, clean_port = _validate_host_port(host, port)
    clean_user = str(username or "").strip()
    clean_cmd = str(command or "").strip()
    if not clean_user or not clean_cmd or any(c in clean_user for c in ("\r", "\n", " ")):
        raise ValueError("Valid username and command are required for SSH.")

    if password and not key_path:
        try:
            import paramiko  # type: ignore[import-not-found]
        except ImportError:
            return {"ok": False, "error": "Password SSH auth requires `paramiko`. Install with `uv sync --extra ssh`."}
        client = paramiko.SSHClient()
        client.load_system_host_keys()
        if trust_new_host:
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        else:
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
        try:
            client.connect(
                hostname=clean_host,
                port=clean_port,
                username=clean_user,
                password=password,
                timeout=min(max(int(timeout), 3), 60),
                look_for_keys=False,
                allow_agent=False,
            )
            _, stdout, stderr = client.exec_command(clean_cmd, timeout=min(max(int(timeout), 5), 120))
            out_s = stdout.read().decode("utf-8", errors="replace")[:16000]
            err_s = stderr.read().decode("utf-8", errors="replace")[:4000]
            rc = stdout.channel.recv_exit_status()
            return {"ok": rc == 0, "returncode": rc, "stdout": out_s, "stderr": err_s}
        except Exception as exc:
            return {"ok": False, "error": f"SSH password auth failed: {exc}"}
        finally:
            client.close()

    ssh_bin = shutil.which("ssh")
    if not ssh_bin:
        return {"ok": False, "error": "OpenSSH client (`ssh`) not found on PATH."}

    args = [
        ssh_bin,
        "-p", str(clean_port),
        "-o", "BatchMode=yes",
        "-o", f"ConnectTimeout={min(max(int(timeout), 3), 60)}",
    ]
    if key_path:
        kp = Path(key_path).expanduser()
        if not kp.is_file():
            return {"ok": False, "error": f"SSH key not found: {key_path}"}
        args.extend(["-i", str(kp)])
    args.extend([f"{clean_user}@{clean_host}", clean_cmd])

    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=min(max(int(timeout), 5), 120),
            check=False,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout[:16000],
            "stderr": proc.stderr[:4000],
        }
    except Exception as exc:
        return {"ok": False, "error": f"SSH failed: {exc}"}


def pop3_list(
    host: str,
    user: str,
    password: str,
    *,
    port: int = 995,
    use_ssl: bool = True,
    limit: int = 10,
    allow_network: bool = False,
) -> dict[str, Any]:
    """List recent message headers from a POP3/POP3S mailbox."""
    if blocked := _check_net(allow_network, "POP3 mailbox access"):
        return blocked
    clean_host, clean_port = _validate_host_port(host, port)
    if not user or not password:
        return {"ok": False, "error": "POP3 user and password are required."}

    safe_limit = min(max(int(limit or 10), 1), 30)
    conn: poplib.POP3 | poplib.POP3_SSL | None = None
    try:
        conn = poplib.POP3_SSL(clean_host, clean_port, timeout=15) if use_ssl else poplib.POP3(clean_host, clean_port, timeout=15)
        conn.user(user)
        conn.pass_(password)
        num_messages = len(conn.list()[1])
        messages: list[dict[str, Any]] = []
        start = max(1, num_messages - safe_limit + 1)
        for idx in range(num_messages, start - 1, -1):
            _, lines, _ = conn.top(idx, 0)
            headers: dict[str, str] = {}
            for raw in lines:
                decoded = raw.decode("utf-8", errors="replace")
                if ":" in decoded:
                    k, v = decoded.split(":", 1)
                    lk = k.strip().lower()
                    if lk in {"from", "to", "subject", "date"}:
                        headers[lk] = v.strip()
            messages.append({"id": idx, **headers})
        return {"ok": True, "total": num_messages, "messages": messages}
    except Exception as exc:
        return {"ok": False, "error": f"POP3 failed: {exc}"}
    finally:
        if conn is not None:
            try:
                conn.quit()
            except Exception:
                pass


def ftp_list(
    host: str,
    *,
    user: str = "anonymous",
    password: str = "",
    path: str = "/",
    port: int = 21,
    use_tls: bool = True,
    allow_network: bool = False,
) -> dict[str, Any]:
    """List directory entries on an FTP/FTPS server (ports 21 / 990)."""
    if blocked := _check_net(allow_network, "FTP file transfer"):
        return blocked
    clean_host, clean_port = _validate_host_port(host, port)
    client: ftplib.FTP | ftplib.FTP_TLS | None = None
    try:
        client = ftplib.FTP_TLS() if (use_tls or clean_port == 990) else ftplib.FTP()
        client.connect(clean_host, clean_port, timeout=15)
        client.login(user, password)
        if isinstance(client, ftplib.FTP_TLS):
            client.prot_p()
        entries = client.nlst(path or "/")
        return {"ok": True, "path": path or "/", "entries": entries[:200]}
    except Exception as exc:
        return {"ok": False, "error": f"FTP list failed: {exc}"}
    finally:
        if client is not None:
            try:
                client.quit()
            except Exception:
                pass


def _resolve_workspace_path(workspace_root: str | Path, relative_path: str) -> Path:
    root = Path(workspace_root).resolve()
    target = (root / relative_path).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise ValueError(f"Path must remain inside workspace: {relative_path!r}") from None
    return target


def ftp_upload(
    host: str,
    remote_path: str,
    local_path: str,
    workspace_root: str | Path,
    *,
    user: str = "anonymous",
    password: str = "",
    port: int = 21,
    use_tls: bool = True,
    allow_network: bool = False,
) -> dict[str, Any]:
    """Upload a workspace file to an FTP/FTPS server (ports 21 / 990)."""
    if blocked := _check_net(allow_network, "FTP upload"):
        return blocked
    clean_host, clean_port = _validate_host_port(host, port)
    src = _resolve_workspace_path(workspace_root, local_path)
    if not src.is_file():
        return {"ok": False, "error": f"Local file not found: {local_path}"}
    client: ftplib.FTP | ftplib.FTP_TLS | None = None
    try:
        client = ftplib.FTP_TLS() if (use_tls or clean_port == 990) else ftplib.FTP()
        client.connect(clean_host, clean_port, timeout=15)
        client.login(user, password)
        if isinstance(client, ftplib.FTP_TLS):
            client.prot_p()
        with src.open("rb") as fh:
            client.storbinary(f"STOR {remote_path}", fh)
        return {"ok": True, "remote_path": remote_path, "local_path": local_path, "bytes": src.stat().st_size}
    except Exception as exc:
        return {"ok": False, "error": f"FTP upload failed: {exc}"}
    finally:
        if client is not None:
            try:
                client.quit()
            except Exception:
                pass


def ftp_download(
    host: str,
    remote_path: str,
    local_path: str,
    workspace_root: str | Path,
    *,
    user: str = "anonymous",
    password: str = "",
    port: int = 21,
    use_tls: bool = True,
    allow_network: bool = False,
) -> dict[str, Any]:
    """Download a file from an FTP/FTPS server (ports 21 / 990) into the workspace."""
    if blocked := _check_net(allow_network, "FTP download"):
        return blocked
    clean_host, clean_port = _validate_host_port(host, port)
    dst = _resolve_workspace_path(workspace_root, local_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    client: ftplib.FTP | ftplib.FTP_TLS | None = None
    try:
        client = ftplib.FTP_TLS() if (use_tls or clean_port == 990) else ftplib.FTP()
        client.connect(clean_host, clean_port, timeout=15)
        client.login(user, password)
        if isinstance(client, ftplib.FTP_TLS):
            client.prot_p()
        with dst.open("wb") as fh:
            client.retrbinary(f"RETR {remote_path}", fh.write)
        return {"ok": True, "remote_path": remote_path, "local_path": local_path, "bytes": dst.stat().st_size}
    except Exception as exc:
        return {"ok": False, "error": f"FTP download failed: {exc}"}
    finally:
        if client is not None:
            try:
                client.quit()
            except Exception:
                pass


def dns_lookup(
    domain: str,
    record_type: str = "A",
    *,
    resolver: str = "",
    timeout: int = 5,
    allow_network: bool = False,
) -> dict[str, Any]:
    """Resolve DNS records (A, AAAA via socket; TXT, MX, SRV, NS, CNAME via nslookup)."""
    if blocked := _check_net(allow_network, "External DNS lookup"):
        return blocked
    clean_domain = str(domain or "").strip().rstrip(".")
    if not clean_domain or not _VALID_HOST_RE.match(clean_domain):
        raise ValueError(f"Invalid domain: {domain!r}")
    rtype = str(record_type or "A").strip().upper()
    if rtype not in {"A", "AAAA", "TXT", "MX", "SRV", "NS", "CNAME", "SOA"}:
        raise ValueError(f"Unsupported DNS record type: {record_type!r}")

    if rtype in {"A", "AAAA"} and not resolver:
        family = socket.AF_INET if rtype == "A" else socket.AF_INET6
        try:
            infos = socket.getaddrinfo(clean_domain, None, family=family)
            addrs = sorted({info[4][0] for info in infos})
            return {"ok": True, "domain": clean_domain, "type": rtype, "records": addrs}
        except Exception as exc:
            return {"ok": False, "domain": clean_domain, "type": rtype, "error": f"DNS lookup failed: {exc}"}

    nslookup = shutil.which("nslookup")
    if not nslookup:
        return {"ok": False, "domain": clean_domain, "type": rtype, "error": "nslookup not found on PATH."}
    args = [nslookup, f"-type={rtype}", clean_domain]
    if resolver:
        clean_res, _ = _validate_host_port(resolver, 53)
        args.append(clean_res)
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=min(max(int(timeout), 2), 20),
            check=False,
        )
        return {
            "ok": proc.returncode == 0,
            "domain": clean_domain,
            "type": rtype,
            "output": (proc.stdout or proc.stderr)[:4000],
        }
    except Exception as exc:
        return {"ok": False, "domain": clean_domain, "type": rtype, "error": f"DNS lookup failed: {exc}"}


def db_query(
    engine: str,
    connection_url: str,
    query: str,
    *,
    allow_network: bool = False,
    read_only: bool = True,
) -> dict[str, Any]:
    """Query PostgreSQL, MySQL, MongoDB, Redis, or SQL Server via installed drivers."""
    clean_eng = str(engine or "").strip().lower()
    if clean_eng not in {"postgres", "postgresql", "mysql", "mongodb", "redis", "mssql", "sqlserver"}:
        raise ValueError(f"Unsupported DB engine: {engine!r}")
    if blocked := _check_net(allow_network, f"Database connection ({clean_eng})"):
        return blocked
    clean_q = str(query or "").strip()
    if not connection_url or not clean_q:
        raise ValueError("connection_url and query are required.")
    if read_only and clean_eng in {"postgres", "postgresql", "mysql", "mssql", "sqlserver"}:
        if not _READ_ONLY_SQL_RE.match(clean_q):
            return {"ok": False, "error": "Only read-only SQL queries (SELECT/WITH/SHOW/DESCRIBE/EXPLAIN) are allowed when read_only=True."}

    if clean_eng in {"postgres", "postgresql"}:
        try:
            import psycopg  # type: ignore[import-not-found]
        except ImportError:
            return {"ok": False, "error": "Driver missing for PostgreSQL. Install `psycopg[binary]`."}
        with psycopg.connect(connection_url, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute(clean_q)
                rows = cur.fetchmany(100) if cur.description else []
                return {"ok": True, "engine": "postgres", "rows": [list(r) for r in rows]}

    if clean_eng == "mysql":
        try:
            import pymysql  # type: ignore[import-not-found]
        except ImportError:
            return {"ok": False, "error": "Driver missing for MySQL. Install `pymysql`."}
        from urllib.parse import urlparse
        parsed = urlparse(connection_url)
        conn = pymysql.connect(
            host=parsed.hostname or "localhost",
            port=parsed.port or 3306,
            user=parsed.username or "",
            password=parsed.password or "",
            database=(parsed.path or "").lstrip("/"),
            connect_timeout=10,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(clean_q)
                return {"ok": True, "engine": "mysql", "rows": [list(r) for r in cur.fetchmany(100)]}
        finally:
            conn.close()

    if clean_eng == "redis":
        try:
            import redis as redis_lib  # type: ignore[import-not-found]
        except ImportError:
            return {"ok": False, "error": "Driver missing for Redis. Install `redis`."}
        r = redis_lib.from_url(connection_url, socket_timeout=10)
        parts = clean_q.split()
        if read_only and parts[0].upper() not in {"GET", "MGET", "HGETALL", "KEYS", "SCAN", "INFO", "PING", "TTL"}:
            return {"ok": False, "error": "Only read-only Redis commands are allowed when read_only=True."}
        return {"ok": True, "engine": "redis", "result": r.execute_command(*parts)}

    if clean_eng == "mongodb":
        try:
            import pymongo  # type: ignore[import-not-found]
        except ImportError:
            return {"ok": False, "error": "Driver missing for MongoDB. Install `pymongo`."}
        client = pymongo.MongoClient(connection_url, serverSelectionTimeoutMS=10000)
        try:
            return {"ok": True, "engine": "mongodb", "databases": client.list_database_names()[:50]}
        finally:
            client.close()

    # mssql / sqlserver
    try:
        import pyodbc  # type: ignore[import-not-found]
    except ImportError:
        return {"ok": False, "error": "Driver missing for SQL Server. Install `pyodbc`."}
    with pyodbc.connect(connection_url, timeout=10) as conn:
        cur = conn.cursor()
        cur.execute(clean_q)
        return {"ok": True, "engine": "sqlserver", "rows": [list(r) for r in cur.fetchmany(100)]}


def tcp_probe(
    host: str,
    port: int,
    *,
    payload: str = "",
    timeout: int = 5,
    allow_network: bool = False,
) -> dict[str, Any]:
    """Open a direct TCP connection, optionally send a bounded payload, and read up to 4 KB."""
    if blocked := _check_net(allow_network, "Direct TCP connection"):
        return blocked
    clean_host, clean_port = _validate_host_port(host, port)
    try:
        with socket.create_connection((clean_host, clean_port), timeout=min(max(int(timeout), 1), 30)) as sock:
            sock.settimeout(min(max(int(timeout), 1), 30))
            if payload:
                sock.sendall(payload.encode("utf-8")[:4096])
            try:
                data = sock.recv(4096)
            except socket.timeout:
                data = b""
            return {
                "ok": True,
                "host": clean_host,
                "port": clean_port,
                "response": data.decode("utf-8", errors="replace"),
            }
    except Exception as exc:
        return {"ok": False, "host": clean_host, "port": clean_port, "error": f"TCP failed: {exc}"}


def udp_send(
    host: str,
    port: int,
    payload: str,
    *,
    expect_reply: bool = False,
    timeout: int = 5,
    allow_network: bool = False,
) -> dict[str, Any]:
    """Send a bounded UDP datagram and optionally wait for one reply (up to 4 KB)."""
    if blocked := _check_net(allow_network, "Direct UDP traffic"):
        return blocked
    clean_host, clean_port = _validate_host_port(host, port)
    raw = str(payload or "").encode("utf-8")[:1400]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(min(max(int(timeout), 1), 30))
            sent = sock.sendto(raw, (clean_host, clean_port))
            reply = ""
            if expect_reply:
                data, _ = sock.recvfrom(4096)
                reply = data.decode("utf-8", errors="replace")
            return {"ok": True, "host": clean_host, "port": clean_port, "bytes_sent": sent, "reply": reply}
    except Exception as exc:
        return {"ok": False, "host": clean_host, "port": clean_port, "error": f"UDP failed: {exc}"}
