"""Standalone opt-in HTTPS bridge for one phone and the local Kanban board."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import secrets
import time
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
import yaml

from core.kanban import KanbanBoard


class IncomingTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    title: str = Field(min_length=1, max_length=240)

    @field_validator("title")
    @classmethod
    def plain_text(cls, value):
        if not value.strip() or not value.isprintable() or "[" in value:
            raise ValueError("Use a plain, single-line title.")
        return value.strip()


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tasks: list[IncomingTask] = Field(max_length=50)


def exchange(board, batch):
    """Commit the whole batch and return the corresponding ordered snapshot."""
    now = datetime.now(timezone.utc).isoformat()
    with closing(board._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS phone_snapshots (id INTEGER PRIMARY KEY, revision INTEGER NOT NULL)")
        db.execute("INSERT OR IGNORE INTO phone_snapshots VALUES (1, 0)")
        for item in batch.tasks:
            card_id = "phone_" + item.id.hex
            existing = db.execute("SELECT title FROM kanban_cards WHERE card_id=?", (card_id,)).fetchone()
            if existing and existing[0] != item.title:
                raise HTTPException(409, "Task ID already belongs to a different title.")
            if not existing:
                db.execute("INSERT INTO kanban_cards (card_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                           (card_id, item.title, now, now))
        revision = db.execute("UPDATE phone_snapshots SET revision=revision+1 WHERE id=1 RETURNING revision").fetchone()[0]
        rows = db.execute("SELECT card_id,title,status,updated_at FROM kanban_cards "
                          "ORDER BY updated_at DESC, card_id LIMIT 201").fetchall()
        return {"revision": revision, "accepted": [str(t.id) for t in batch.tasks],
                "truncated": len(rows) > 200,
                "cards": [{"id": key, "title": title, "status": status, "updated_at": stamp}
                          for key, title, status, stamp in rows[:200]]}


def build_pairing_url(host: str, port: int, token: str, *, scheme: str = "https") -> str:
    """Build a pairing URL keeping the bearer token in the URL fragment (never in query/logs)."""
    return f"{scheme}://{host}:{int(port)}/#token={token}"


def render_remote_hud_html() -> str:
    """Compact mobile-first Arani Remote HUD served over the HTTPS bridge."""
    return """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Arani Remote HUD</title>
  <style>
    :root { color-scheme: dark; }
    body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: #00060a; color: #d8f8ff; padding: 16px; }
    .card { background: #011018; border: 1px solid #0d3347; border-radius: 12px; padding: 14px; margin-bottom: 12px; }
    h1 { margin: 0 0 4px; font-size: 18px; letter-spacing: .08em; color: #8ffcff; }
    .meta { font-size: 12px; color: #5aa3b3; }
    form { display: flex; gap: 8px; margin-top: 10px; }
    input { flex: 1; background: #001824; border: 1px solid #1a5c7a; border-radius: 8px; color: #e8fcff; padding: 10px; font-size: 14px; }
    button { background: #008eaf; border: 0; border-radius: 8px; color: #001018; font-weight: 700; padding: 10px 14px; cursor: pointer; }
    .item { padding: 8px 0; border-bottom: 1px solid #082330; display: flex; justify-content: space-between; gap: 8px; font-size: 14px; }
    .item:last-child { border-bottom: 0; }
    .badge { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: #063142; color: #8ffcff; white-space: nowrap; }
    .err { color: #ffb547; font-size: 13px; margin-top: 8px; }
  </style>
</head>
<body>
  <div class="card">
    <h1>ARANI REMOTE HUD</h1>
    <div id="status" class="meta">Checking session…</div>
    <form id="add-form">
      <input id="title" maxlength="240" placeholder="Quick-add task to Arani…" required />
      <button type="submit">Add</button>
    </form>
    <div id="err" class="err"></div>
  </div>
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <strong style="font-size:13px;">BOARD</strong>
      <button id="refresh" type="button" style="padding:6px 10px;font-size:12px;">Refresh</button>
    </div>
    <div id="cards" class="meta" style="margin-top:8px;">Loading…</div>
  </div>
  <script>
    const hash = new URLSearchParams(location.hash.slice(1));
    const token = hash.get('token') || sessionStorage.getItem('arani_remote_token') || '';
    if (hash.get('token')) {
      sessionStorage.setItem('arani_remote_token', token);
      history.replaceState(null, '', location.pathname);
    }
    const headers = () => ({ 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token });
    const statusEl = document.getElementById('status');
    const errEl = document.getElementById('err');
    const cardsEl = document.getElementById('cards');
    async function sync(tasks = []) {
      errEl.textContent = '';
      if (!token) { statusEl.textContent = 'Missing pairing token.'; cardsEl.textContent = 'Open using your pairing URL.'; return; }
      const st = await fetch('/status', { headers: headers() });
      if (!st.ok) { statusEl.textContent = 'Session expired or unauthorized.'; cardsEl.textContent = ''; return; }
      const stData = await st.json();
      statusEl.textContent = 'Connected · expires in ' + Math.max(0, Math.round(stData.expires_in_seconds / 60)) + ' min';
      const res = await fetch('/sync', { method: 'POST', headers: headers(), body: JSON.stringify({ tasks }) });
      if (!res.ok) { errEl.textContent = 'Sync failed (HTTP ' + res.status + ').'; return; }
      const data = await res.json();
      cardsEl.innerHTML = '';
      for (const c of (data.cards || [])) {
        const row = document.createElement('div'); row.className = 'item';
        const t = document.createElement('span'); t.textContent = c.title;
        const b = document.createElement('span'); b.className = 'badge'; b.textContent = c.status;
        row.append(t, b); cardsEl.append(row);
      }
      if (!(data.cards || []).length) cardsEl.textContent = 'No tasks yet.';
    }
    document.getElementById('refresh').onclick = () => sync().catch(() => { errEl.textContent = 'Network error.'; });
    document.getElementById('add-form').onsubmit = (e) => {
      e.preventDefault();
      const input = document.getElementById('title');
      const title = input.value.trim();
      if (!title) return;
      input.value = '';
      sync([{ id: crypto.randomUUID(), title }]).catch(() => { errEl.textContent = 'Failed to add task.'; });
    };
    sync().catch(() => { errEl.textContent = 'Unable to reach bridge.'; });
  </script>
</body>
</html>"""


def create_bridge(board, token):
    from fastapi.responses import HTMLResponse

    if not isinstance(token, str) or len(token) < 32 or not token.isascii():
        raise ValueError("A session token is required.")
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    expires = time.monotonic() + 3600

    def _check_auth(request: Request) -> None:
        auth = request.headers.get("authorization", "").encode()
        if (request.url.scheme != "https" or time.monotonic() >= expires
                or not secrets.compare_digest(auth, ("Bearer " + token).encode())):
            raise HTTPException(403, "Pairing unavailable.")

    @app.get("/")
    async def hud():
        return HTMLResponse(render_remote_hud_html(), headers={"Cache-Control": "no-store"})

    @app.get("/status")
    async def status(request: Request):
        _check_auth(request)
        return JSONResponse(
            {"ok": True, "expires_in_seconds": max(0, int(expires - time.monotonic()))},
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/sync")
    async def sync(request: Request):
        from starlette.concurrency import run_in_threadpool

        _check_auth(request)
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > 65536:
                raise HTTPException(413, "Batch too large.")
            payload.extend(chunk)
        try:
            batch = Batch.model_validate_json(payload)
        except ValidationError as exc:
            raise HTTPException(422, "Supply up to 50 plain task titles with UUIDs.") from exc
        data = await run_in_threadpool(exchange, board, batch)
        return JSONResponse(data, headers={"Cache-Control": "no-store"})

    return app


def main():
    import ipaddress
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, type=ipaddress.IPv4Address)
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    args = parser.parse_args()
    if not args.host.is_private or args.host.is_unspecified or args.host.is_reserved or args.host.is_multicast:
        parser.error("Bind to a specific private interface address.")
    root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8"))
    if config.get("security", {}).get("allow_network") is not True:
        parser.error("Arani network access is disabled.")
    board = KanbanBoard(root / "data" / "arani_kanban.db")
    token = secrets.token_urlsafe(32)
    print("One-hour pairing URL (keep private):", build_pairing_url(str(args.host), args.port, token))
    uvicorn.run(create_bridge(board, token), host=str(args.host), port=args.port,
                ssl_certfile=args.cert, ssl_keyfile=args.key, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
