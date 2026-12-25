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


def create_bridge(board, token):
    if not isinstance(token, str) or len(token) < 32 or not token.isascii():
        raise ValueError("A session token is required.")
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    expires = time.monotonic() + 3600

    @app.post("/sync")
    async def sync(request: Request):
        from starlette.concurrency import run_in_threadpool

        auth = request.headers.get("authorization", "").encode()
        if (request.url.scheme != "https" or time.monotonic() >= expires
                or not secrets.compare_digest(auth, ("Bearer " + token).encode())):
            raise HTTPException(403, "Pairing unavailable.")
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
    print("One-hour pairing token (keep private):", token)
    uvicorn.run(create_bridge(board, token), host=str(args.host), port=args.port,
                ssl_certfile=args.cert, ssl_keyfile=args.key, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
