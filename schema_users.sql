-- Player accounts. db.init_db() runs this at startup; running it twice is harmless.
-- COLLATE NOCASE makes "Echo" and "echo" count as the same username/email,
-- both for UNIQUE and for logging in.
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,                     -- never the password itself
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
