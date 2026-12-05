"""Shared SQLite helpers for every part of Crimson Games."""

import os
import sqlite3

from flask import current_app

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SCHEMA_FILES = ["schema_users.sql", "schema_yardle.sql", "schema_fakenews.sql",
                "schema_crimnections.sql"]


def get_db():
    """Open a connection to the shared database (app.config['DATABASE']).

    Rows come back as sqlite3.Row, so columns can be read by name: row["username"].
    Use it as:  with closing(get_db()) as db: ...
    """
    db = sqlite3.connect(current_app.config["DATABASE"])
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db(app):
    """Create any missing tables. Safe to run every time the app starts."""
    with sqlite3.connect(app.config["DATABASE"]) as db:
        for name in SCHEMA_FILES:
            with open(os.path.join(BASE_DIR, name), encoding="utf-8") as f:
                db.executescript(f.read())
        # Databases made before plays.score existed: add it (Crillion and Fake News Crimson use it).
        if "score" not in {row[1] for row in db.execute("PRAGMA table_info(plays)")}:
            db.execute("ALTER TABLE plays ADD COLUMN score INTEGER")
