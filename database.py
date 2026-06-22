import sqlite3
import os
from flask import g

DATABASE = os.path.join(os.path.dirname(__file__), 'campus.db')


def get_db():
    """Return a per-request DB connection stored on Flask's g object."""
    from app import app
    if 'db' not in g:
        g.db = sqlite3.connect(DATABASE, detect_types=sqlite3.PARSE_DECLTYPES)
        g.db.row_factory = sqlite3.Row
    return g.db


def init_db():
    """Create tables if they don't exist yet."""
    conn = sqlite3.connect(DATABASE)
    conn.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            name          TEXT    NOT NULL,
            email         TEXT    NOT NULL UNIQUE,
            campus_id     TEXT    NOT NULL,
            password_hash TEXT    NOT NULL,
            role          TEXT    NOT NULL DEFAULT 'student',
            created_at    DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS service_requests (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL,
            category    TEXT    NOT NULL,
            location    TEXT    NOT NULL,
            subject     TEXT    NOT NULL,
            description TEXT    NOT NULL,
            status      TEXT    NOT NULL DEFAULT 'Pending',
            priority    TEXT    NOT NULL DEFAULT 'Medium',
            assigned_to TEXT    DEFAULT NULL,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS notifications (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL,
            request_id  INTEGER NOT NULL,
            title       TEXT    NOT NULL,
            body        TEXT    NOT NULL,
            type        TEXT    NOT NULL DEFAULT 'status',
            is_read     INTEGER NOT NULL DEFAULT 0,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id)    REFERENCES users(id),
            FOREIGN KEY (request_id) REFERENCES service_requests(id)
        )
    ''')
    conn.execute('''
        CREATE TABLE IF NOT EXISTS feedback (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id  INTEGER NOT NULL,
            user_id     INTEGER NOT NULL,
            rating      INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
            comment     TEXT    DEFAULT NULL,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (request_id) REFERENCES service_requests(id),
            FOREIGN KEY (user_id) REFERENCES users(id),
            UNIQUE(request_id, user_id)
        )
    ''')

    # Migrate existing tables if columns missing
    migrations = [
        "ALTER TABLE service_requests ADD COLUMN priority TEXT NOT NULL DEFAULT 'Medium'",
        "ALTER TABLE service_requests ADD COLUMN assigned_to TEXT DEFAULT NULL",
    ]
    for m in migrations:
        try:
            conn.execute(m)
        except Exception:
            pass

    conn.commit()
    conn.close()
    print("✅ Database ready — campus.db")
