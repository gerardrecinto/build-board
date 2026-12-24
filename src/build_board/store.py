"""SQLite history of board snapshots, and a read-only REST API over it."""

from __future__ import annotations

import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .manifest import Board
from .train import Report

SCHEMA = """
create table if not exists snapshots (
  id integer primary key autoincrement,
  taken_at text not null default (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  sdk_tag text not null,
  problems integer not null
);
create table if not exists module_runs (
  snapshot_id integer not null references snapshots(id),
  module text not null,
  status text not null,
  tag text not null,
  commit_sha text not null,
  duration_s integer,
  coverage real,
  static_errors integer,
  primary key (snapshot_id, module)
);
create index if not exists module_runs_module on module_runs(module, snapshot_id);
create table if not exists problems (
  snapshot_id integer not null references snapshots(id),
  message text not null
);
create table if not exists trains (
  id integer primary key autoincrement,
  taken_at text not null default (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  baseline text not null,
  version text not null,
  jobs_run integer not null,
  jobs_asked integer not null,
  seconds real not null
);
create table if not exists train_patches (
  train_id integer not null references trains(id),
  position integer not null,
  patch text not null,
  repo text not null,
  status text not null,
  stage text not null,
  detail text not null,
  conflicts_with text not null,
  primary key (train_id, position)
);
create index if not exists train_patches_repo on train_patches(repo, train_id);
"""


def connect(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def record(db: sqlite3.Connection, board: Board) -> int:
    with db:
        sid = db.execute("insert into snapshots(sdk_tag, problems) values (?, ?)", (board.sdk_tag, len(board.problems))).lastrowid
        db.executemany(
            "insert into module_runs values (?,?,?,?,?,?,?,?)",
            [(sid, r.name, r.status, r.tag, r.commit, r.duration_s, r.cov, r.static_errors) for r in board.rows],
        )
        db.executemany("insert into problems values (?,?)", [(sid, p) for p in board.problems])
    return sid


def latest(db: sqlite3.Connection) -> dict | None:
    s = db.execute("select * from snapshots order by id desc limit 1").fetchone()
    if s is None:
        return None
    mods = [dict(r) for r in db.execute("select * from module_runs where snapshot_id=? order by module", (s["id"],))]
    probs = [r["message"] for r in db.execute("select message from problems where snapshot_id=?", (s["id"],))]
    return {**dict(s), "modules": mods, "problem_list": probs}


def history(db: sqlite3.Connection, module: str, limit: int = 50) -> list[dict]:
    q = (
        "select s.id, s.taken_at, m.status, m.tag, m.commit_sha, m.duration_s, m.coverage "
        "from module_runs m join snapshots s on s.id = m.snapshot_id where m.module = ? order by s.id desc limit ?"
    )
    return [dict(r) for r in db.execute(q, (module, limit))]


def record_train(db: sqlite3.Connection, r: Report) -> int:
    with db:
        tid = db.execute(
            "insert into trains(baseline, version, jobs_run, jobs_asked, seconds) values (?,?,?,?,?)",
            (r.baseline, r.version, r.jobs_run, r.jobs_asked, round(r.seconds, 2)),
        ).lastrowid
        db.executemany(
            "insert into train_patches values (?,?,?,?,?,?,?,?)",
            [(tid, i, o.patch.id, o.patch.repo, o.status, o.stage, o.detail, json.dumps(o.conflicts_with)) for i, o in enumerate(r.outcomes)],
        )
    return tid


def trains(db: sqlite3.Connection, limit: int = 50) -> list[dict]:
    q = (
        "select t.*, coalesce(sum(p.status = 'shipped'), 0) as shipped, coalesce(sum(p.status = 'held'), 0) as held, "
        "coalesce(sum(p.status = 'rejected'), 0) as rejected "
        "from trains t left join train_patches p on p.train_id = t.id group by t.id order by t.id desc limit ?"
    )
    return [dict(r) for r in db.execute(q, (limit,))]


def latest_train(db: sqlite3.Connection) -> dict | None:
    got = trains(db, 1)
    if not got:
        return None
    q = "select patch, repo, status, stage, detail, conflicts_with from train_patches where train_id=? order by position"
    rows = [{**dict(r), "conflicts_with": json.loads(r["conflicts_with"])} for r in db.execute(q, (got[0]["id"],))]
    return {**got[0], "patches": rows}


def make_handler(db_path: str):
    class H(BaseHTTPRequestHandler):
        def _send(self, code: int, body: object) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            u = urlparse(self.path)
            db = connect(db_path)
            try:
                if u.path == "/api/latest":
                    snap = latest(db)
                    return self._send(200 if snap else 404, snap or {"error": "no snapshots recorded yet"})
                if u.path == "/api/history":
                    mod = parse_qs(u.query).get("module", [""])[0]
                    if not mod:
                        return self._send(400, {"error": "pass ?module=NAME"})
                    return self._send(200, history(db, mod))
                if u.path == "/api/trains":
                    return self._send(200, trains(db))
                if u.path == "/api/trains/latest":
                    got = latest_train(db)
                    return self._send(200 if got else 404, got or {"error": "no trains recorded yet"})
                if u.path == "/api/health":
                    return self._send(200, {"ok": True})
                self._send(404, {"error": "try /api/latest, /api/history?module=NAME, /api/trains, /api/trains/latest or /api/health"})
            finally:
                db.close()

        def log_message(self, *a) -> None:
            pass

    return H


def serve(db_path: str, host: str, port: int) -> None:
    connect(db_path).close()
    srv = ThreadingHTTPServer((host, port), make_handler(db_path))
    print(f"serving http://{host}:{srv.server_address[1]}/api/latest")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()
