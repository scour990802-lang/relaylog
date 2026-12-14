"""RelayLog: local, append-only task event journal."""
import argparse
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

TRANSITIONS = {
    None: {"created": "queued"},
    "queued": {"started": "running", "handed_off": "queued", "blocked": "blocked"},
    "running": {"blocked": "blocked", "completed": "done", "failed": "failed", "handed_off": "queued"},
    "blocked": {"started": "running", "handed_off": "queued"},
    "failed": {"handed_off": "queued"},
    "done": {},
}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}\Z")
FIELDS = {"v", "event_id", "task_id", "type", "actor", "title", "assignee", "note"}
HTML = Path(__file__).with_name("dashboard.html")

def _validate(event):
    if not isinstance(event, dict) or set(event) - FIELDS:
        raise ValueError("Expected a v1 event with documented fields only")
    if type(event.get("v")) is not int or event["v"] != 1:
        raise ValueError("v must be 1")
    for name in ("event_id", "task_id"):
        if not isinstance(event.get(name), str) or not ID.fullmatch(event[name]):
            raise ValueError(f"Invalid {name}")
    kind = event.get("type")
    if not isinstance(kind, str) or kind not in {k for x in TRANSITIONS.values() for k in x}:
        raise ValueError("Unknown event type")
    required = {"actor"} | ({"title", "assignee"} if kind == "created" else {"assignee"} if kind == "handed_off" else set())
    allowed = required | {"note"}
    if (set(event) & {"title", "assignee", "note", "actor"}) - allowed:
        raise ValueError("Fields do not apply to this event type")
    for name, limit in {"actor": 80, "assignee": 80, "title": 240, "note": 3000}.items():
        if name in required or name in event:
            val = event.get(name)
            if not isinstance(val, str) or not val.strip() or len(val) > limit:
                raise ValueError(f"{name} must contain 1–{limit} characters")

def _db(path):
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY,
                event_id TEXT NOT NULL UNIQUE, task_id TEXT NOT NULL,
                received_at TEXT NOT NULL, payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS events_by_task ON events(task_id, seq);
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY, title TEXT NOT NULL,
                state TEXT NOT NULL, assignee TEXT NOT NULL, updated_seq INTEGER NOT NULL
            );
        """)
    except BaseException:
        conn.close()
        raise
    return conn

def _apply(conn, event):
    _validate(event)
    payload = json.dumps(event, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    found = conn.execute("SELECT payload FROM events WHERE event_id=?", (event["event_id"],)).fetchone()
    if found:
        if found["payload"] != payload:
            raise ValueError("event_id already exists with different content")
        return False
    task = conn.execute("SELECT * FROM tasks WHERE task_id=?", (event["task_id"],)).fetchone()
    state = task["state"] if task else None
    target = TRANSITIONS[state].get(event["type"])
    if not target:
        raise ValueError(f"Cannot apply {event['type']} to {event['task_id']} in state {state or 'absent'}")
    title = task["title"] if task else event["title"]
    assignee = event["assignee"] if "assignee" in event else task["assignee"]
    stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    cur = conn.execute("INSERT INTO events(event_id, task_id, received_at, payload) VALUES (?, ?, ?, ?)",
                       (event["event_id"], event["task_id"], stamp, payload))
    conn.execute("""INSERT INTO tasks VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(task_id) DO UPDATE SET state=excluded.state,
                    assignee=excluded.assignee, updated_seq=excluded.updated_seq""",
                 (event["task_id"], title, target, assignee, cur.lastrowid))
    return True

def append_many(path, events):
    """Apply one or more events atomically; exact retries are ignored."""
    with closing(_db(path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        return sum(_apply(conn, e) for e in events)

def snapshot(path):
    """Read a consistent board snapshot with newest task updates first."""
    with closing(_db(path)) as conn, conn:
        conn.execute("BEGIN")
        tasks = [dict(row) for row in conn.execute("SELECT task_id, title, state, assignee FROM tasks ORDER BY updated_seq DESC")]
        events = {t["task_id"]: [] for t in tasks}
        for row in conn.execute("SELECT received_at, payload FROM events ORDER BY seq"):
            event = json.loads(row["payload"])
            event["received_at"] = row["received_at"]
            events[event["task_id"]].append(event)
        for task in tasks:
            task["events"] = events[task["task_id"]]
        return tasks

def _serve(path, port, ready=print):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            allowed = {"127.0.0.1", f"127.0.0.1:{self.server.server_port}"}
            if self.headers.get("Host") not in allowed:
                self.send_error(403)
                return
            if self.path == "/":
                data, mime = HTML.read_bytes(), "text/html; charset=utf-8"
            elif self.path == "/api/tasks":
                data = json.dumps(snapshot(path), ensure_ascii=False).encode()
                mime = "application/json; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        ready(f"http://127.0.0.1:{server.server_port}")
        server.serve_forever()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default="relaylog.sqlite")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("append", help="Read one event from stdin")
    ingest = sub.add_parser("import", help="Import newline-delimited JSON atomically")
    ingest.add_argument("file")
    sub.add_parser("list", help="Print current board and history as JSON")
    serve = sub.add_parser("serve", help="Open a read-only board on loopback")
    serve.add_argument("--port", type=int, default=8765)
    args = p.parse_args()
    try:
        if args.command == "append":
            print(json.dumps({"added": append_many(args.db, [json.load(sys.stdin)])}))
        elif args.command == "import":
            with open(args.file, encoding="utf-8") as f:
                print(json.dumps({"added": append_many(args.db, (json.loads(line) for line in f if line.strip()))}))
        elif args.command == "list":
            print(json.dumps(snapshot(args.db), indent=2, ensure_ascii=False))
        else:
            snapshot(args.db)
            _serve(args.db, args.port, lambda url: print(url, flush=True))
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, sqlite3.Error) as e:
        print(f"relaylog: {e}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

