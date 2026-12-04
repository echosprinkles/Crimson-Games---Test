-- Tables Fake News Crimson uses. db.init_db() runs this at startup; running it twice is harmless.

-- Real headlines collected from thecrimson.com by crimson_scraper.py.
CREATE TABLE IF NOT EXISTS fakenews_articles (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    url         TEXT NOT NULL UNIQUE,          -- canonical https://www.thecrimson.com/article/... URL
    title       TEXT NOT NULL,
    section     TEXT,                          -- 'News', 'Opinion', 'Arts', 'Sports', 'Magazine', ...
    image_url   TEXT,                          -- the article's cover photo (og:image), NULL if none
    description TEXT,                          -- the article's summary line (og:description)
    published   TEXT,                          -- 'YYYY-MM-DD', taken from the URL
    added_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS fakenews_articles_published ON fakenews_articles (published);

-- Made-up headlines, loaded from data/fakenews_fakes.json at startup.
CREATE TABLE IF NOT EXISTS fakenews_fakes (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    title    TEXT NOT NULL UNIQUE,
    section  TEXT                              -- which section it pretends to be from
);

-- One row per game started. id is random, so nobody can guess someone else's game.
CREATE TABLE IF NOT EXISTS fakenews_games (
    id          TEXT PRIMARY KEY,
    user_id     INTEGER REFERENCES users(id),  -- NULL for guests
    started_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- The 5 rounds of a game. real_side (0 = left, 1 = right) never leaves the server
-- until that round is answered.
CREATE TABLE IF NOT EXISTS fakenews_rounds (
    game_id     TEXT NOT NULL REFERENCES fakenews_games(id),
    round       INTEGER NOT NULL,              -- 0..4
    article_id  INTEGER NOT NULL REFERENCES fakenews_articles(id),
    fake_id     INTEGER NOT NULL REFERENCES fakenews_fakes(id),
    real_side   INTEGER NOT NULL,              -- 0 or 1
    choice      INTEGER,                       -- NULL until answered
    correct     INTEGER,                       -- 1 / 0, NULL until answered
    PRIMARY KEY (game_id, round)
);
