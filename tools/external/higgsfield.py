"""OpenHiggsfield image/video generation tools for Arani (fail-closed)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import re
import urllib.parse
import urllib.request
from typing import Any

_MODEL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]*$", re.IGNORECASE)


def _higgsfield_config() -> tuple[str, str]:
    api_key = os.environ.get("ARANI_HIGGSFIELD_KEY", "").strip()
    base_url = os.environ.get("HF_API_BASE_URL", "").strip().rstrip("/")
    if not api_key.partition(":")[0] or not api_key.partition(":")[2]:
        raise RuntimeError(
            "ARANI_HIGGSFIELD_KEY (id:secret) is not configured. Run `/connect higgsfield` to set it."
        )
    if not base_url.startswith(("http://", "https://")):
        raise RuntimeError(
            "HF_API_BASE_URL is not configured. Run `/connect higgsfield` to set it."
        )
    return api_key, base_url


def _request_json(method: str, url: str, api_key: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    headers = {"Authorization": f"Key {api_key}"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8", errors="replace").strip()
    return json.loads(raw) if raw else {}


def higgsfield_generate(
    model: str,
    prompt: str,
    aspect_ratio: str = "16:9",
    duration: int | None = None,
) -> dict[str, Any]:
    """Submit an image or video generation job to the configured OpenHiggsfield platform API."""
    clean_model = str(model or "").strip().lstrip("/")
    if not clean_model or not _MODEL_ID_RE.match(clean_model) or ".." in clean_model:
        raise ValueError(f"Invalid Higgsfield model id: {model!r}")
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        raise ValueError("prompt must be non-empty.")

    api_key, base_url = _higgsfield_config()
    body: dict[str, Any] = {"prompt": clean_prompt, "aspect_ratio": aspect_ratio}
    if duration is not None:
        body["duration"] = int(duration)
    return _request_json("POST", f"{base_url}/{clean_model}", api_key, body)


def higgsfield_status(request_id: str) -> dict[str, Any]:
    """Poll the status of a submitted OpenHiggsfield generation request."""
    clean_id = str(request_id or "").strip()
    if not clean_id or "/" in clean_id or ".." in clean_id:
        raise ValueError(f"Invalid request_id: {request_id!r}")
    api_key, base_url = _higgsfield_config()
    encoded = urllib.parse.quote(clean_id, safe="")
    return _request_json("GET", f"{base_url}/requests/{encoded}/status", api_key)


def configured() -> bool:
    try:
        _higgsfield_config()
        return True
    except RuntimeError:
        return False


def studio_status() -> dict:
    root = Path(__file__).resolve().parents[2] / "integrations" / "open-higgsfield"
    return {"installed": (root / "package.json").is_file(),
            "production_build": (root / ".next/BUILD_ID").is_file(),
            "url": "http://127.0.0.1:3000",
            "dependencies": (root / "node_modules/next/dist/bin/next").is_file(),
            "node": bool(shutil.which("node")), "api_configured": configured(),
            "launch": "/studio start", "configure": "/connect higgsfield"}


def studio_catalog(model: str = "", prompt: str = "", settings: dict | None = None,
                   media: dict | None = None) -> dict:
    """Offline Studio catalog, model detail or dry run of the installed platform mapper."""
    root = Path(__file__).resolve().parents[2]
    studio = root / "integrations/open-higgsfield"
    node = shutil.which("node")
    if not node or not (studio / "node_modules/typescript").is_dir():
        raise RuntimeError("OpenHiggsfield needs Node.js and npm. Run uv run --locked python tools/setup_integrations.py open-higgsfield")
    if prompt and not model:
        raise ValueError("Specify a Studio model ID for preview")
    data = {"model": model, "settings": settings or {}, "media": media or {},
            "prompt": {"text": prompt} if prompt else None}
    proc = subprocess.run([node, str(root / "plugins/open-higgsfield/catalog.cjs")],
                          cwd=studio, input=json.dumps(data), encoding="utf-8",
                          capture_output=True, timeout=20,
                          env={k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "PATH", "TEMP", "TMP"}})
    if proc.returncode:
        raise ValueError("Studio mapping failed: " + proc.stderr[:600])
    result = json.loads(proc.stdout)
    return result if model else {"models": result}


def studio_submit(model: str, prompt: str, settings: dict | None = None, media: dict | None = None) -> dict:
    """Submit a Studio-formatted job only when a generation was requested."""
    if not prompt.strip():
        raise ValueError("Supply a generation prompt")
    key, base = _higgsfield_config()
    request = studio_catalog(model, prompt, settings, media)
    path = request["path"]
    if not _MODEL_ID_RE.fullmatch(path) or ".." in path:
        raise ValueError("Invalid Studio model path")
    return _request_json("POST", f"{base}/{path}", key, request["body"])
