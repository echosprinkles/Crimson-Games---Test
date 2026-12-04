-- Tables Yardle uses. seed_yardle.py runs this file, and running it twice is harmless.

-- Optional hand-picked answers, one per Eastern-time date ('YYYY-MM-DD').
-- On a date with no row, yardle.py falls back to (days since START_DATE) % len(answers).
CREATE TABLE IF NOT EXISTS yardle_answers (
    date TEXT PRIMARY KEY,
    word TEXT NOT NULL
);

-- One row per finished game per logged-in user, shared by all four Crimson Games.
-- UNIQUE(user_id, game, date) stops anyone getting two results for the same daily puzzle.
CREATE TABLE IF NOT EXISTS plays (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    game        TEXT    NOT NULL,             -- 'yardle', ...
    date        TEXT    NOT NULL,             -- Eastern date, 'YYYY-MM-DD'
    result      TEXT    NOT NULL,             -- 'win' or 'loss'
    num_guesses INTEGER NOT NULL,
    score       INTEGER,                  -- used by Crillion (total out of 700); NULL for Yardle
    UNIQUE (user_id, game, date)
);
