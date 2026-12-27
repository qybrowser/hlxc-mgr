"""Durable device-local delivery queue. One namespace per server and device."""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path


class Outbox:
    def __init__(self, path: Path, server: str, device_id: int):
        self.path = path
        self.scope = sha256(f"{server.rstrip('/')}\0{device_id}".encode()).hexdigest()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as conn, conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("""CREATE TABLE IF NOT EXISTS delivery (
                scope TEXT NOT NULL,
                run_id INTEGER NOT NULL,
                result TEXT NOT NULL,
                created INTEGER NOT NULL DEFAULT (strftime('%s','now')),
                rejected INTEGER,
                PRIMARY KEY(scope, run_id)
            )""")

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def put(self, run_id: int, result: dict):
        body = json.dumps(result, ensure_ascii=False, allow_nan=False)
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO delivery(scope,run_id,result) VALUES (?,?,?)", (self.scope, run_id, body)
            )

    def pending(self):
        with closing(self.connect()) as conn:
            row = conn.execute(
                """SELECT run_id,result FROM delivery
                WHERE scope=? AND rejected IS NULL ORDER BY created,run_id LIMIT 1""",
                (self.scope,),
            ).fetchone()
            if row:
                return row[0], json.loads(row[1])
            return None

    def finish(self, run_id: int, rejected: int | None = None):
        with closing(self.connect()) as conn, conn:
            if rejected is None:
                conn.execute("DELETE FROM delivery WHERE scope=? AND run_id=?", (self.scope, run_id))
            else:
                conn.execute(
                    "UPDATE delivery SET rejected=? WHERE scope=? AND run_id=?",
                    (rejected, self.scope, run_id),
                )
