-- Tables Crillion uses. seed_crillion.py runs this file, and running it twice is harmless.

-- The prompt pool, loaded from data/crillion_prompts.json by seed_crillion.py.
CREATE TABLE IF NOT EXISTS crillion_prompts (
    id           TEXT PRIMARY KEY,           -- e.g. 'e03'
    text         TEXT NOT NULL,              -- 'Name a Harvard dining hall'
    difficulty   TEXT NOT NULL,              -- 'easy' | 'medium' | 'hard'
    needs_review INTEGER NOT NULL DEFAULT 0  -- 1 = answer list still needs a human check
);

-- One row per accepted answer. canonical = normalize(display), e.g. 'annenberg hall'.
CREATE TABLE IF NOT EXISTS crillion_answers (
    prompt_id  TEXT NOT NULL REFERENCES crillion_prompts(id),
    canonical  TEXT NOT NULL,
    display    TEXT NOT NULL,                -- 'Annenberg Hall', for the results screen
    seed_tier  TEXT NOT NULL,                -- cold-start tier, before there is live data
    UNIQUE (prompt_id, canonical)
);

-- Every spelling that counts as an answer (the name itself plus aliases), already normalized.
CREATE TABLE IF NOT EXISTS crillion_aliases (
    prompt_id  TEXT NOT NULL REFERENCES crillion_prompts(id),
    alias      TEXT NOT NULL,                -- 'berg'
    canonical  TEXT NOT NULL,                -- 'annenberg hall'
    UNIQUE (prompt_id, alias)
);

-- Each day's 7 prompts, fixed the first time the day is played (see get_schedule).
CREATE TABLE IF NOT EXISTS crillion_schedule (
    date       TEXT NOT NULL,                -- Eastern date 'YYYY-MM-DD'
    slot       INTEGER NOT NULL,             -- 0..6, the order they're played
    prompt_id  TEXT NOT NULL REFERENCES crillion_prompts(id),
    PRIMARY KEY (date, slot)
);

-- One row per (day, prompt, player). Created when the prompt is SERVED (its clock
-- starts), filled in when it's answered or times out.
CREATE TABLE IF NOT EXISTS crillion_responses (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    date          TEXT NOT NULL,
    prompt_id     TEXT NOT NULL REFERENCES crillion_prompts(id),
    player_id     TEXT NOT NULL,             -- 'u:<user_id>' or 'g:<guest uuid>'
    slot          INTEGER NOT NULL,
    served_at     REAL NOT NULL,             -- Unix time the clock started
    answered_at   REAL,                      -- NULL while the clock is running
    outcome       TEXT,                      -- 'accepted' | 'rejected' | 'timeout'
    canonical     TEXT,                      -- the matched answer (NULL unless accepted)
    tier          TEXT,                      -- rarity tier (NULL unless accepted)
    points        INTEGER,
    rejected_text TEXT,                      -- raw text of a rejected answer, to help grow the lists
    UNIQUE (date, prompt_id, player_id)      -- one answer per prompt per player per day
);
CREATE INDEX IF NOT EXISTS crillion_responses_prompt ON crillion_responses (prompt_id, outcome, canonical);

-- Shared results table for all four games (same as in schema_yardle.sql).
-- seed_crillion.py adds the score column to an existing plays table that lacks it.
CREATE TABLE IF NOT EXISTS plays (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    game        TEXT    NOT NULL,
    date        TEXT    NOT NULL,
    result      TEXT    NOT NULL,
    num_guesses INTEGER NOT NULL,
    score       INTEGER,                     -- Crillion total out of 700; NULL for Yardle
    UNIQUE (user_id, game, date)
);
