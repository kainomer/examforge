"""SQLite database access.

All queries use ? placeholders so user input is never joined into SQL text
(prevents SQL injection). get_db() returns one connection per Flask request;
connect() opens a standalone connection for scripts and the pipeline CLI.
"""
import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    full_name     TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    role          TEXT NOT NULL CHECK (role IN ('instructor', 'chair')),
    department    TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS topics (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    subject     TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    parent_id   INTEGER REFERENCES topics(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id     INTEGER NOT NULL REFERENCES topics(id),
    author_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    item_type    TEXT NOT NULL CHECK (item_type IN ('mcq', 'tf', 'identification')),
    stem         TEXT NOT NULL,
    stem_key     TEXT NOT NULL UNIQUE,
    choices_json TEXT NOT NULL DEFAULT '[]',
    answer       TEXT NOT NULL,
    difficulty   TEXT NOT NULL CHECK (difficulty IN ('easy', 'average', 'difficult')),
    bloom        TEXT NOT NULL DEFAULT 'remember',
    points       INTEGER NOT NULL DEFAULT 1,
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'approved', 'rejected', 'retired')),
    source       TEXT NOT NULL DEFAULT 'manual',
    review_note  TEXT NOT NULL DEFAULT '',
    reviewed_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    times_used   INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_items_pool ON items(status, topic_id, difficulty);

CREATE TABLE IF NOT EXISTS tos (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    title                TEXT NOT NULL,
    subject              TEXT NOT NULL DEFAULT '',
    owner_id             INTEGER REFERENCES users(id) ON DELETE SET NULL,
    total_items          INTEGER NOT NULL,
    topic_weights_json   TEXT NOT NULL,
    difficulty_json      TEXT NOT NULL,
    is_template          INTEGER NOT NULL DEFAULT 0,
    created_at           TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tests (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT NOT NULL,
    tos_id       INTEGER REFERENCES tos(id) ON DELETE SET NULL,
    created_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    mode         TEXT NOT NULL DEFAULT 'shuffle',
    num_sets     INTEGER NOT NULL DEFAULT 1,
    seed         INTEGER NOT NULL,
    exclude_days INTEGER NOT NULL DEFAULT 30,
    total_points INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS test_sets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    test_id     INTEGER NOT NULL REFERENCES tests(id) ON DELETE CASCADE,
    label       TEXT NOT NULL,
    items_json  TEXT NOT NULL,
    key_json    TEXT NOT NULL,
    UNIQUE (test_id, label)
);

CREATE TABLE IF NOT EXISTS item_usage (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id   INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    test_id   INTEGER REFERENCES tests(id) ON DELETE SET NULL,
    set_label TEXT NOT NULL DEFAULT 'A',
    used_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    used_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_usage_item ON item_usage(item_id, used_at);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source       TEXT NOT NULL,
    status       TEXT NOT NULL,
    records_in   INTEGER NOT NULL DEFAULT 0,
    records_out  INTEGER NOT NULL DEFAULT 0,
    rejected     INTEGER NOT NULL DEFAULT 0,
    stages_json  TEXT NOT NULL DEFAULT '[]',
    triggered_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    duration_ms  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pipeline_errors (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     INTEGER NOT NULL REFERENCES pipeline_runs(id) ON DELETE CASCADE,
    stage      TEXT NOT NULL,
    row_number INTEGER,
    reason     TEXT NOT NULL,
    raw_json   TEXT NOT NULL DEFAULT '{}'
);
"""

MAIN_TABLES = ("users", "topics", "items", "tos", "tests", "test_sets",
               "item_usage", "pipeline_runs")


def connect(path: str) -> sqlite3.Connection:
    """Open a connection with row access by column name and FK checks on."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    add_missing_columns(conn)
    refresh_stem_keys(conn)
    conn.commit()


def add_missing_columns(conn: sqlite3.Connection) -> None:
    """Columns added after the first release, so older databases keep working."""
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(items)")}
    if "reviewed_at" not in columns:  # when the program chair approved or rejected it
        conn.execute("ALTER TABLE items ADD COLUMN reviewed_at TEXT")


def refresh_stem_keys(conn: sqlite3.Connection) -> int:
    """Recompute stored duplicate keys so older databases use the current rule.

    Returns how many rows changed. Rows whose new key would clash with
    another row keep their old key.
    """
    from models.item import normalize_stem
    rows = conn.execute("SELECT id, stem, stem_key FROM items").fetchall()
    taken = {r["stem_key"] for r in rows}
    changed = 0
    for r in rows:
        key = normalize_stem(r["stem"])
        if key == r["stem_key"] or key in taken:
            continue
        conn.execute("UPDATE items SET stem_key = ? WHERE id = ?", (key, r["id"]))
        taken.discard(r["stem_key"])
        taken.add(key)
        changed += 1
    return changed


def get_db() -> sqlite3.Connection:
    """Connection for the current Flask request (stored on flask.g)."""
    from flask import current_app, g
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(_exc=None) -> None:
    from flask import g
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def table_counts(conn: sqlite3.Connection) -> dict:
    counts = {}
    for table in MAIN_TABLES:  # table names come from our own constant, not user input
        counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return counts


def rows_to_dicts(rows) -> list:
    return [dict(r) for r in rows]
