import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

OUTCOMES = ("Answered", "Ticket raised", "Refused", "Existing ticket", "Ticket unconfirmed")


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class TicketTimeout(Exception):
    pass


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS turns (
                    request_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    decision TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tickets (
                    number TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL UNIQUE,
                    user_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    issue_key TEXT NOT NULL,
                    is_open INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY,
                    request_id TEXT NOT NULL REFERENCES turns(request_id),
                    reviewer TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    changes TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)
            db.execute(
                "INSERT OR IGNORE INTO tickets VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
                ("INC-1042", "seed-outlook", "rahul.m", "Email > Outlook", "Normal",
                 "Outlook not syncing", "outlook-sync"),
            )

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def get_decision(self, request_id):
        with self.connect() as db:
            row = db.execute(
                "SELECT decision FROM turns WHERE request_id = ?", (request_id,)
            ).fetchone()
        return json.loads(row["decision"]) if row else None

    def save_decision(self, decision):
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO turns VALUES (?, ?, ?, ?)",
                (decision["request_id"], decision["user_id"], timestamp(), json.dumps(decision)),
            )
        return self.get_decision(decision["request_id"])

    def list_decisions(self, user_id=None):
        query = "SELECT created_at, decision FROM turns"
        params = ()
        if user_id is not None:
            query += " WHERE user_id = ?"
            params = (user_id,)
        query += " ORDER BY rowid"
        with self.connect() as db:
            return [
                {"created_at": row["created_at"], **json.loads(row["decision"])}
                for row in db.execute(query, params)
            ]

    def open_ticket(self, user_id, category, issue_key):
        with self.connect() as db:
            row = db.execute(
                """SELECT number FROM tickets
                   WHERE user_id = ? AND category = ? AND issue_key = ? AND is_open = 1
                   ORDER BY rowid DESC LIMIT 1""",
                (user_id, category, issue_key),
            ).fetchone()
        return row["number"] if row else None

    def ticket_for_request(self, request_id):
        with self.connect() as db:
            row = db.execute(
                "SELECT number FROM tickets WHERE request_id = ?", (request_id,)
            ).fetchone()
        return row["number"] if row else None

    def create_ticket(self, user_id, category, priority, summary, *, request_id,
                      issue_key, timeout_after_create=False):
        number = f"INC-{uuid4().hex[:12].upper()}"
        with self.connect() as db:
            result = db.execute(
                """INSERT INTO tickets VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                   ON CONFLICT(request_id) DO NOTHING""",
                (number, request_id, user_id, category, priority, summary, issue_key),
            )
            created = result.rowcount == 1
        if created and timeout_after_create:
            raise TicketTimeout("The mock committed the ticket before timing out.")
        return number if created else self.ticket_for_request(request_id)

    def add_override(self, request_id, reviewer, changes, reason):
        with self.connect() as db:
            db.execute(
                """INSERT INTO audit (request_id, reviewer, reason, changes, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (request_id, reviewer, reason, json.dumps(changes), timestamp()),
            )

    def list_overrides(self, request_id):
        with self.connect() as db:
            return [
                {**dict(row), "changes": json.loads(row["changes"])}
                for row in db.execute(
                    "SELECT * FROM audit WHERE request_id = ? ORDER BY id", (request_id,)
                )
            ]
