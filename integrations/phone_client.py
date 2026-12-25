"""Offline task queue for a phone Python environment. Requires only the standard library."""

import argparse
from contextlib import closing
import getpass
import http.client
import json
from pathlib import Path
import sqlite3
import ssl
from urllib.parse import urlsplit
import uuid


def initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY, title TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS snapshot (id INTEGER PRIMARY KEY, revision INTEGER, body TEXT)")


def queue(db, title):
    if not title.strip() or len(title) > 240 or not title.isprintable() or "[" in title:
        raise ValueError("Use 1-240 printable characters without opening brackets.")
    with db:
        db.execute("INSERT INTO outbox VALUES (?, ?)", (str(uuid.uuid4()), title.strip()))


def sync(db, post):
    tasks = [{"id": key, "title": title} for key, title in db.execute(
        "SELECT id,title FROM outbox ORDER BY rowid LIMIT 50")]
    reply = post({"tasks": tasks})
    if reply.get("accepted") != [item["id"] for item in tasks]:
        raise ValueError("Incomplete acknowledgement. Queue retained.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT revision FROM snapshot WHERE id=1").fetchone()
        if previous and reply["revision"] <= previous[0]:
            raise ValueError("Stale snapshot. Queue retained.")
        db.execute("INSERT OR REPLACE INTO snapshot VALUES (1, ?, ?)",
                   (reply["revision"], json.dumps(reply)))
        db.executemany("DELETE FROM outbox WHERE id=?", [(item["id"],) for item in tasks])
    return reply


def send(url, token, batch, ca=None):
    endpoint = urlsplit(url)
    if endpoint.scheme != "https" or not endpoint.hostname or endpoint.username or endpoint.path not in ("", "/"):
        raise ValueError("Use an HTTPS server origin.")
    context = ssl.create_default_context(cafile=ca)
    with closing(http.client.HTTPSConnection(endpoint.hostname, endpoint.port, context=context, timeout=20)) as conn:
        conn.request("POST", "/sync", json.dumps(batch, ensure_ascii=False).encode(),
                     {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Sync failed ({response.status}). Queue retained.")
        return json.loads(response.read(2_000_000))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["add", "sync", "show", "forget"])
    parser.add_argument("value", nargs="?")
    parser.add_argument("--ca")
    args = parser.parse_args()
    with closing(sqlite3.connect(Path.home() / ".arani-phone.db")) as db:
        initialize(db)
        if args.command == "add":
            queue(db, args.value or "")
        elif args.command == "sync":
            token = getpass.getpass("Pairing token: ")
            sync(db, lambda batch: send(args.value or "", token, batch, args.ca))
        elif args.command == "forget":
            with db:
                db.execute("DELETE FROM snapshot")
                db.execute("DELETE FROM outbox")
            return
        cached = db.execute("SELECT body FROM snapshot WHERE id=1").fetchone()
        if cached:
            result = json.loads(cached[0])
            for card in result["cards"]:
                print(card["status"], " ".join(str(card["title"]).split()))
            if result["truncated"]:
                print("Showing 200 most recently updated cards.")
        print("Queued:", db.execute("SELECT count(*) FROM outbox").fetchone()[0])


if __name__ == "__main__":
    main()
