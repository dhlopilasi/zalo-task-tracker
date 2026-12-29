import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS groups (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 group_name TEXT NOT NULL,
 description TEXT DEFAULT '',
 created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_groups_name ON groups(group_name);
CREATE TABLE IF NOT EXISTS messages (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 group_id INTEGER,
 group_name TEXT NOT NULL,
 sender_id TEXT,
 sender_name TEXT,
 message_content TEXT NOT NULL,
 message_type TEXT DEFAULT 'text',
 timestamp TEXT NOT NULL,
 source_file TEXT,
 content_hash TEXT NOT NULL,
 created_at TEXT NOT NULL,
 FOREIGN KEY(group_id) REFERENCES groups(id)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_hash ON messages(content_hash);
CREATE TABLE IF NOT EXISTS keywords (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 keyword TEXT NOT NULL,
 category TEXT NOT NULL,
 enabled INTEGER NOT NULL DEFAULT 1,
 match_mode TEXT NOT NULL DEFAULT 'any',
 priority INTEGER NOT NULL DEFAULT 0,
 exclude INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS keyword_matches (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 message_id INTEGER NOT NULL,
 keyword_id INTEGER NOT NULL,
 matched_text TEXT NOT NULL,
 match_type TEXT NOT NULL,
 FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE,
 FOREIGN KEY(keyword_id) REFERENCES keywords(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_matches_message ON keyword_matches(message_id);
CREATE TABLE IF NOT EXISTS import_history (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 source_name TEXT,
 format TEXT,
 imported_count INTEGER,
 duplicate_count INTEGER,
 error_count INTEGER,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
 key TEXT PRIMARY KEY,
 value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 message_id INTEGER NOT NULL UNIQUE,
 group_name TEXT,
 title TEXT NOT NULL,
 assigner TEXT,
 assignees TEXT NOT NULL,
 kind TEXT NOT NULL,
 involves_me INTEGER NOT NULL DEFAULT 0,
 needs_confirm INTEGER NOT NULL DEFAULT 0,
 deadline TEXT,
 deadline_text TEXT,
 deadline_inferred INTEGER NOT NULL DEFAULT 0,
 urgent INTEGER NOT NULL DEFAULT 0,
 status TEXT NOT NULL DEFAULT 'open',
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL,
 FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_tasks_deadline ON tasks(status, deadline);
CREATE TABLE IF NOT EXISTS task_reminders (
 task_id INTEGER NOT NULL,
 stage TEXT NOT NULL,
 sent_at TEXT NOT NULL,
 PRIMARY KEY(task_id, stage),
 FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS resources (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 key TEXT NOT NULL UNIQUE,
 url TEXT,
 title TEXT NOT NULL,
 kind TEXT NOT NULL,
 domain TEXT,
 category TEXT,
 title_locked INTEGER NOT NULL DEFAULT 0,
 first_seen TEXT NOT NULL,
 last_seen TEXT NOT NULL,
 first_sender TEXT,
 first_group TEXT,
 mention_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ai_reviews (
 message_id INTEGER PRIMARY KEY,
 reviewed_at TEXT NOT NULL,
 model TEXT,
 is_task INTEGER NOT NULL,
 verdict TEXT NOT NULL,
 user_override TEXT,
 FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS resource_sightings (
 resource_id INTEGER NOT NULL,
 message_id INTEGER NOT NULL,
 group_name TEXT,
 PRIMARY KEY(resource_id, message_id),
 FOREIGN KEY(resource_id) REFERENCES resources(id) ON DELETE CASCADE,
 FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE
);
"""

MESSAGE_COLUMNS = {
    "zalo_msg_id": "TEXT",
    "thread_id": "TEXT",
    "is_self": "INTEGER NOT NULL DEFAULT 0",
    "mentions": "TEXT",
    "links": "TEXT",
    "attachments": "TEXT",
    "link_title": "TEXT",
}

TASK_COLUMNS = {
    "source": "TEXT NOT NULL DEFAULT 'rule'",   # rule | ai | user
    "ai_note": "TEXT",
}


def _migrate(conn):
    for table, columns in (("messages", MESSAGE_COLUMNS), ("tasks", TASK_COLUMNS)):
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for column, ddl in columns.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_zalo_id
                    ON messages(thread_id, zalo_msg_id) WHERE zalo_msg_id IS NOT NULL""")


def connect(db_path: Path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()
    return conn
