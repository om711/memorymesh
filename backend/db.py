"""SQLite connection, schema and seed data.

Design notes
- Every fact keeps two kinds of time:
    valid_from / valid_to  -> when the fact was true in the real world
    recorded_at            -> when MemoryMesh learned it
  valid_until is an optional *declared* expiry ("access until 15 Jun").
- Nothing is ever deleted by the engine. Old facts change status
  (historical / retracted) so history and provenance survive.
"""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE,
    kind    TEXT NOT NULL,
    trust   REAL NOT NULL CHECK (trust >= 0 AND trust <= 1)
);

CREATE TABLE IF NOT EXISTS facts (
    id             INTEGER PRIMARY KEY,
    subject        TEXT NOT NULL,
    attribute      TEXT NOT NULL,
    value          TEXT NOT NULL,
    context        TEXT,
    status         TEXT NOT NULL CHECK (status IN
                     ('active', 'historical', 'disputed', 'needs_review',
                      'retracted', 'rejected')),
    valid_from     TEXT NOT NULL,
    valid_to       TEXT,
    valid_until    TEXT,
    recorded_at    TEXT NOT NULL,
    source_id      INTEGER NOT NULL REFERENCES sources(id),
    confidence     REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    superseded_by  INTEGER REFERENCES facts(id),
    raw_text       TEXT
);
CREATE INDEX IF NOT EXISTS idx_facts_key ON facts(subject, attribute, context);

-- Every source that ever reported a fact (provenance; duplicates add rows here)
CREATE TABLE IF NOT EXISTS evidence (
    id           INTEGER PRIMARY KEY,
    fact_id      INTEGER NOT NULL REFERENCES facts(id),
    source_id    INTEGER NOT NULL REFERENCES sources(id),
    observed_at  TEXT NOT NULL,
    raw_text     TEXT
);

-- fact_id depends on depends_on_fact_id (e.g. a library pin depends on a Python version)
CREATE TABLE IF NOT EXISTS dependencies (
    fact_id             INTEGER NOT NULL REFERENCES facts(id),
    depends_on_fact_id  INTEGER NOT NULL REFERENCES facts(id),
    PRIMARY KEY (fact_id, depends_on_fact_id)
);

-- Explainable log of every memory decision
CREATE TABLE IF NOT EXISTS decisions (
    id              INTEGER PRIMARY KEY,
    fact_id         INTEGER REFERENCES facts(id),
    target_fact_id  INTEGER REFERENCES facts(id),
    action          TEXT NOT NULL,
    reason          TEXT NOT NULL,
    method          TEXT NOT NULL DEFAULT 'rule',
    source_id       INTEGER REFERENCES sources(id),
    raw_text        TEXT,
    created_at      TEXT NOT NULL
);
"""

# Fictional demo sources. Trust is a 0-1 reliability score.
DEFAULT_SOURCES = [
    ("CMDB", "cmdb", 0.9),
    ("Monitoring", "monitoring", 0.8),
    ("Ticket", "ticket", 0.8),
    ("Slack", "chat", 0.5),
    ("Intern note", "note", 0.3),
]


def connect(path: str = "memorymesh.db") -> sqlite3.Connection:
    """Open a connection. Use ':memory:' for tests."""
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection, seed: bool = True) -> None:
    conn.executescript(SCHEMA)
    if seed:
        seed_sources(conn)


def seed_sources(conn: sqlite3.Connection) -> None:
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO sources (name, kind, trust) VALUES (?, ?, ?)",
            DEFAULT_SOURCES,
        )


def reset_db(conn: sqlite3.Connection) -> None:
    """Remove all memory (keeps sources). Used by the demo reset button."""
    with conn:
        conn.execute("DELETE FROM decisions")
        conn.execute("DELETE FROM dependencies")
        conn.execute("DELETE FROM evidence")
        conn.execute("UPDATE facts SET superseded_by = NULL")
        conn.execute("DELETE FROM facts")


def source_by_name(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM sources WHERE lower(name) = lower(?)", (name,)
    ).fetchone()


def source_by_id(conn: sqlite3.Connection, source_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
