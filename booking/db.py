import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import current_app, g

LONDON = ZoneInfo("Europe/London")


def now():
    return current_app.config["CLOCK"]().astimezone(LONDON)


def stamp():
    return now().astimezone(timezone.utc).isoformat(timespec="seconds")


def db():
    if "connection" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"], timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        g.connection = conn
    return g.connection


def close(_error=None):
    if conn := g.pop("connection", None):
        conn.close()


def init():
    db().executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
    with write() as conn:
        user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
        if "campus_id" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN campus_id TEXT")
        if "email" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN email TEXT")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS user_campus_id ON users(campus_id COLLATE NOCASE) WHERE campus_id <> ''")
        if "version" not in {r["name"] for r in conn.execute("PRAGMA table_info(resource_slots)")}:
            conn.execute("ALTER TABLE resource_slots ADD COLUMN version INTEGER NOT NULL DEFAULT 1")


@contextmanager
def write():
    conn = db()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def one(sql, args=()):
    return db().execute(sql, args).fetchone()


def rows(sql, args=()):
    return db().execute(sql, args).fetchall()


def audit(actor, action, kind, target):
    db().execute("INSERT INTO audit_events(actor_user_id,action,target_type,target_id,occurred_at_utc) VALUES(?,?,?,?,?)",
                 (actor["id"], action, kind, target, stamp()))
