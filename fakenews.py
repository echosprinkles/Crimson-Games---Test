"""
Fake News Crimson: real Crimson headline or fake? (one of the Crimson Games)

A game is 5 rounds. Each round shows two headlines side by side: one is a real
article from thecrimson.com (collected by crimson_scraper.py), the other is
made up (data/fakenews_fakes.json). Pick the real one. After each pick the
player sees whether they were right, plus the real article's photo, and if
they were right, a button to go read it.

Plug it into the shared app with:
    import fakenews
    app.register_blueprint(fakenews.fakenews_bp)
    fakenews.load_fakes(app.config["DATABASE"])

Fairness: which side is real is stored only in the database (fakenews_rounds)
and sent to the browser only after that round has been answered. Each round
can be answered once.

Leaderboard: a logged-in player's FIRST finished game each day is saved to the
shared plays table (score = correct answers out of 5). Anyone can keep playing
after that for fun.
"""

import json
import os
import random
import re
import secrets
import sqlite3
from contextlib import closing

from flask import Blueprint, current_app, jsonify, render_template, request, session

import crimson_scraper
from yardle import DEFAULT_DATABASE, today  # shared Eastern-time "today"

GAME = "fakenews"        # value stored in plays.game
ROUNDS = 5
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FAKES_FILE = os.path.join(BASE_DIR, "data", "fakenews_fakes.json")
RECENT_GAMES = 3         # try not to reuse headlines from the player's last few games

fakenews_bp = Blueprint("fakenews", __name__, url_prefix="/fakenews")


# ==========================================================================
# Helpers
# ==========================================================================

def get_db():
    db = sqlite3.connect(current_app.config.get("DATABASE", DEFAULT_DATABASE))
    db.row_factory = sqlite3.Row
    return db


def _key(title):
    """Compare headlines ignoring case and punctuation."""
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def read_fakes(path=FAKES_FILE):
    """[(title, section)] from the JSON file: {"sections": {"Opinion": ["...", ...], ...}}."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return [(t.strip(), section) for section, titles in data["sections"].items() for t in titles if t.strip()]


def load_fakes(database, path=FAKES_FILE):
    """Copy the fake headlines from the JSON file into fakenews_fakes (adds new ones, updates sections)."""
    crimson_scraper.migrate(database)   # older databases: add the section columns
    fakes = read_fakes(path)
    with closing(sqlite3.connect(database)) as db, db:
        db.executemany("INSERT INTO fakenews_fakes (title, section) VALUES (?, ?) "
                       "ON CONFLICT (title) DO UPDATE SET section = excluded.section", fakes)
    return len(fakes)


def recent_ids(db, game_ids):
    """Article and fake ids used in the given games."""
    if not game_ids:
        return set(), set()
    marks = ",".join("?" * len(game_ids))
    rows = db.execute(f"SELECT article_id, fake_id FROM fakenews_rounds WHERE game_id IN ({marks})",
                      game_ids).fetchall()
    return {r["article_id"] for r in rows}, {r["fake_id"] for r in rows}


def pick_rounds(db, avoid_articles=(), avoid_fakes=(), rng=random):
    """ROUNDS (article_id, fake_id, real_side) triples, or None if there aren't enough headlines.

    Only articles that have a photo are used. Each real headline is paired
    with a fake from the SAME section (Opinion with Opinion, Sports with
    Sports...) whenever there is one, so the section labels on the cards
    never give the answer away. A fake is never used if it happens to match a
    real headline. Headlines from the player's recent games are skipped when
    there are enough others to choose from.
    """
    articles = db.execute("SELECT id, title, section FROM fakenews_articles WHERE image_url IS NOT NULL").fetchall()
    real_titles = {_key(a["title"]) for a in articles}
    fakes = [f for f in db.execute("SELECT id, title, section FROM fakenews_fakes").fetchall()
             if _key(f["title"]) not in real_titles]
    if len(articles) < ROUNDS or len(fakes) < ROUNDS:
        return None

    fresh_articles = [a for a in articles if a["id"] not in set(avoid_articles)]
    chosen = rng.sample(fresh_articles if len(fresh_articles) >= ROUNDS else articles, ROUNDS)

    avoid_fakes, used, rounds = set(avoid_fakes), set(), []
    for article in chosen:
        section = section_label(article["section"])
        # Best: same section and not seen recently. Then same section. Then fresh. Then anything.
        for ok in (lambda f: section_label(f["section"]) == section and f["id"] not in avoid_fakes,
                   lambda f: section_label(f["section"]) == section,
                   lambda f: f["id"] not in avoid_fakes,
                   lambda f: True):
            options = [f for f in fakes if f["id"] not in used and ok(f)]
            if options:
                break
        fake = rng.choice(options)
        used.add(fake["id"])
        rounds.append((article["id"], fake["id"], rng.randint(0, 1)))
    return rounds


def section_label(section):
    """The section shown on a card; articles without one count as News."""
    return section or "News"


def round_rows(db, game_id):
    return db.execute(
        "SELECT r.*, a.title AS real_title, a.section AS real_section, a.url, a.image_url, a.description, "
        "a.published, f.title AS fake_title, f.section AS fake_section FROM fakenews_rounds r "
        "JOIN fakenews_articles a ON a.id = r.article_id JOIN fakenews_fakes f ON f.id = r.fake_id "
        "WHERE r.game_id = ? ORDER BY r.round", (game_id,)).fetchall()


def headlines(row):
    """[left, right] for a round: the real title on side real_side."""
    pair = [row["fake_title"], row["fake_title"]]
    pair[row["real_side"]] = row["real_title"]
    return pair


def sections(row):
    """[left, right] section labels, in the same order as headlines()."""
    pair = [section_label(row["fake_section"])] * 2
    pair[row["real_side"]] = section_label(row["real_section"])
    return pair


def reveal(row):
    """What the browser may know about a round once it's been answered."""
    return {
        "round": row["round"],
        "choice": row["choice"],
        "correct": bool(row["correct"]),
        "realSide": row["real_side"],
        "article": {"title": row["real_title"], "section": section_label(row["real_section"]), "url": row["url"], "image": row["image_url"],
                    "description": row["description"], "published": row["published"]},
    }


def public_state(rows):
    """The whole game as the browser sees it: answers only for rounds already played."""
    answered = [r for r in rows if r["choice"] is not None]
    return {
        "rounds": len(rows),
        "headlines": [headlines(r) for r in rows],
        "sections": [sections(r) for r in rows],
        "answered": [reveal(r) for r in answered],
        "current": len(answered),
        "score": sum(1 for r in answered if r["correct"]),
        "done": len(answered) == len(rows),
    }


def record_play_if_first_today(db, rows):
    """Save a logged-in player's first finished game of the day for the leaderboard."""
    user_id = session.get("user_id")
    if not user_id or any(r["choice"] is None for r in rows):
        return
    score = sum(1 for r in rows if r["correct"])
    try:
        with db:
            db.execute("INSERT OR IGNORE INTO plays (user_id, game, date, result, num_guesses, score) "
                       "VALUES (?, ?, ?, ?, ?, ?)",
                       (user_id, GAME, today().isoformat(), "win" if score >= 3 else "loss", ROUNDS, score))
    except sqlite3.Error as e:   # e.g. an old plays table without the score column
        current_app.logger.warning("Fake News Crimson: could not save play: %s", e)


def current_game(db):
    game_id = session.get("fakenews_game")
    if not game_id:
        return None, []
    rows = round_rows(db, game_id)
    return (game_id, rows) if rows else (None, [])


# ==========================================================================
# Routes
# ==========================================================================

@fakenews_bp.route("/")
def index():
    """The front page. The numbers feed the masthead and the breaking-news ticker."""
    with closing(get_db()) as db:
        articles = db.execute("SELECT COUNT(*) FROM fakenews_articles WHERE image_url IS NOT NULL").fetchone()[0]
        fakes = db.execute("SELECT COUNT(*) FROM fakenews_fakes").fetchone()[0]
    day = today()
    return render_template("fakenews/index.html", rounds=ROUNDS, article_count=articles, fake_count=fakes,
                           date_line=f"{day:%A, %B} {day.day}, {day.year}", volume=day.year - 1872)


@fakenews_bp.route("/state")
def state():
    """GET -> the game in progress, or {"game": null} if there isn't one."""
    with closing(get_db()) as db:
        game_id, rows = current_game(db)
        if not game_id:
            return jsonify({"game": None})
        return jsonify({"game": public_state(rows)})


@fakenews_bp.route("/new", methods=["POST"])
def new_game():
    """POST -> start a fresh 5-round game and return it (headlines only, no answers)."""
    with closing(get_db()) as db:
        recent = [g for g in session.get("fakenews_recent", []) if isinstance(g, str)][:RECENT_GAMES]
        rounds = pick_rounds(db, *recent_ids(db, recent))
        if rounds is None:
            return jsonify({"error": "Still collecting headlines from The Crimson. Try again in a minute!"}), 503
        game_id = secrets.token_hex(16)
        with db:
            db.execute("INSERT INTO fakenews_games (id, user_id) VALUES (?, ?)", (game_id, session.get("user_id")))
            db.executemany("INSERT INTO fakenews_rounds (game_id, round, article_id, fake_id, real_side) "
                           "VALUES (?, ?, ?, ?, ?)", [(game_id, i, a, f, s) for i, (a, f, s) in enumerate(rounds)])
        session["fakenews_game"] = game_id
        session["fakenews_recent"] = ([game_id] + session.get("fakenews_recent", []))[:RECENT_GAMES]
        return jsonify({"game": public_state(round_rows(db, game_id))})


@fakenews_bp.route("/answer", methods=["POST"])
def answer():
    """POST {"round": 2, "choice": 0 or 1} -> {"result": reveal, "score", "done"}.

    Rounds must be answered in order, once each. 409 otherwise.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    rnd, choice = data.get("round"), data.get("choice")
    if choice not in (0, 1) or isinstance(choice, bool) or not isinstance(rnd, int) or isinstance(rnd, bool):
        return jsonify({"error": "Send a round number and a choice of 0 or 1"}), 400

    with closing(get_db()) as db:
        game_id, rows = current_game(db)
        if not game_id:
            return jsonify({"error": "No game in progress"}), 409
        current = next((r for r in rows if r["choice"] is None), None)
        if current is None or current["round"] != rnd:
            return jsonify({"error": "That round isn't the one being played"}), 409
        with db:
            cur = db.execute("UPDATE fakenews_rounds SET choice = ?, correct = ? "
                             "WHERE game_id = ? AND round = ? AND choice IS NULL",
                             (choice, int(choice == current["real_side"]), game_id, rnd))
        if cur.rowcount == 0:
            return jsonify({"error": "That round was already answered"}), 409
        rows = round_rows(db, game_id)
        record_play_if_first_today(db, rows)
        st = public_state(rows)
        return jsonify({"result": reveal(rows[rnd]), "score": st["score"], "done": st["done"]})
