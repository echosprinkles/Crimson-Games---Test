"""
Crimnections: find four groups of four Harvard things (one of the Crimson Games).

Every day (midnight Eastern) there is a new puzzle: 16 words that split into
four groups of four. Each group has a difficulty level, from 1 (Freshman, the
obvious one) to 4 (Senior, the sneaky one). Pick four words and submit; four
wrong guesses and the game is over.

All the puzzles are in schema_crimnections.sql, which db.init_db() loads at startup.

Plug it into the shared app with:
    from crimnections import crimnections_bp
    app.register_blueprint(crimnections_bp)

Fairness: like Yardle, the browser never gets the groups while the game is on.
It POSTs each guess to /crimnections/guess and gets back only "right" (with
that one group), "one away" or "wrong". Everything is revealed at the end.

Leaderboard: a logged-in player's result is saved once per day, with
score = groups found + mistakes left over (only if they won), so 0-8.
"""

import random
import sqlite3
from contextlib import closing
from datetime import date, datetime, time, timedelta

from flask import Blueprint, current_app, jsonify, render_template, request, session

from yardle import DEFAULT_DATABASE, EASTERN, today  # shared Eastern-time "today"

GAME = "crimnections"          # value stored in plays.game
GROUP_SIZE = 4
MAX_MISTAKES = 4
START_DATE = date(2026, 12, 5)  # puzzle #1. Changing this changes every puzzle number.


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

def get_db():
    db = sqlite3.connect(current_app.config.get("DATABASE", DEFAULT_DATABASE))
    db.row_factory = sqlite3.Row
    return db


def puzzle_number(day):
    """Puzzle #1 is START_DATE, #2 the day after, and so on."""
    return (day - START_DATE).days + 1


def load_levels(db):
    """[{level, name, blurb, emoji}] for levels 1-4."""
    return [dict(r) for r in db.execute("SELECT level, name, blurb, emoji FROM crimnections_levels ORDER BY level")]


def load_puzzle(db, day):
    """The puzzle for `day`: {id, title, groups: [{level, category, words}]}.

    Puzzles are used in id order, one a day, and start over after the last one.
    """
    ids = [r[0] for r in db.execute("SELECT id FROM crimnections_puzzles ORDER BY id")]
    if not ids:
        raise RuntimeError("No Crimnections puzzles: is schema_crimnections.sql loaded?")
    puzzle_id = ids[(day - START_DATE).days % len(ids)]
    title = db.execute("SELECT title FROM crimnections_puzzles WHERE id = ?", (puzzle_id,)).fetchone()[0]
    groups = [
        {"level": r["level"], "category": r["category"],
         "words": [r["word1"], r["word2"], r["word3"], r["word4"]]}
        for r in db.execute("SELECT * FROM crimnections_groups WHERE puzzle_id = ? ORDER BY level", (puzzle_id,))
    ]
    return {"id": puzzle_id, "title": title, "groups": groups}


def save_play(user_id, day, won, num_guesses, points):
    """One row per user per day (UNIQUE(user_id, game, date)), so replays can't add more."""
    try:
        with closing(get_db()) as db, db:
            db.execute(
                "INSERT OR IGNORE INTO plays (user_id, game, date, result, num_guesses, score) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, GAME, day.isoformat(), "win" if won else "loss", num_guesses, points),
            )
    except sqlite3.Error as e:   # saving stats should never break the game
        current_app.logger.warning("Crimnections: could not save play: %s", e)


# --------------------------------------------------------------------------
# Game logic (pure functions; the unit tests cover these)
# --------------------------------------------------------------------------

def level_of(word, groups):
    """Which group (level) a word belongs to."""
    for g in groups:
        if word in g["words"]:
            return g["level"]
    raise ValueError(word)


def check_guess(guess, groups):
    """(level, one_away) for a guess of four words.

    level is the group's level if all four belong together, else None.
    one_away is True when three of the four are from the same group.
    """
    counts = [len(set(guess) & set(g["words"])) for g in groups]
    best = max(counts)
    if best == GROUP_SIZE:
        return groups[counts.index(best)]["level"], False
    return None, best == GROUP_SIZE - 1


def replay(guesses, groups):
    """Work out the whole game from the list of guesses.

    Returns {solved: [levels, in the order found], mistakes, status}.
    The session stores only the guesses, so this is the single source of truth.
    """
    solved, mistakes = [], 0
    for guess in guesses:
        level, _ = check_guess(guess, groups)
        if level is None:
            mistakes += 1
        elif level not in solved:
            solved.append(level)
    if len(solved) == len(groups):
        status = "won"
    elif mistakes >= MAX_MISTAKES:
        status = "lost"
    else:
        status = "playing"
    return {"solved": solved, "mistakes": mistakes, "status": status}


def points(game):
    """Leaderboard points: 1 per group found, plus 1 per mistake left if you won (0-8)."""
    bonus = MAX_MISTAKES - game["mistakes"] if game["status"] == "won" else 0
    return len(game["solved"]) + bonus


def validate_guess(raw, guesses, groups, solved):
    """Check what the browser sent. Returns (list_of_4_words, None) or (None, error, http_status)."""
    if not isinstance(raw, list) or len(raw) != GROUP_SIZE or not all(isinstance(w, str) for w in raw):
        return None, f"Pick exactly {GROUP_SIZE} words.", 400
    words = [w.strip().upper() for w in raw]
    if len(set(words)) != GROUP_SIZE:
        return None, f"Pick {GROUP_SIZE} different words.", 400
    open_words = {w for g in groups if g["level"] not in solved for w in g["words"]}
    if not set(words) <= open_words:
        return None, "Those words aren't on the board.", 400
    if any(set(words) == set(g) for g in guesses):
        return None, "You already tried that one.", 409
    return words, None, None


def board_order(day, groups):
    """All 16 words in a shuffled order that's the same every time for that day
    (so a refresh doesn't jumble the board)."""
    words = [w for g in groups for w in g["words"]]
    random.Random(f"{GAME}-{day.isoformat()}").shuffle(words)
    return words


def seconds_until_next(now=None):
    """Seconds until the next puzzle (midnight Eastern)."""
    now = now or datetime.now(EASTERN)
    midnight = datetime.combine(now.astimezone(EASTERN).date() + timedelta(days=1), time(0), EASTERN)
    return max(0, int((midnight - now).total_seconds()))


# --------------------------------------------------------------------------
# Session: session["crimnections"] = {"date": "2026-12-05", "guesses": [[4 words], ...]}
# --------------------------------------------------------------------------

def load_guesses(day):
    saved = session.get(GAME)
    if not saved or saved.get("date") != day.isoformat():
        return []
    return [list(g) for g in saved.get("guesses", [])]


def store_guesses(day, guesses):
    session[GAME] = {"date": day.isoformat(), "guesses": guesses}


def public_state(day, puzzle, guesses, levels):
    """The JSON the page draws itself from. The groups are only included once found
    (or all of them once the game is over)."""
    groups = puzzle["groups"]
    game = replay(guesses, groups)
    over = game["status"] != "playing"
    by_level = {g["level"]: g for g in groups}
    found = set(game["solved"])
    return {
        "puzzle": puzzle_number(day),
        "title": puzzle["title"],
        "status": game["status"],
        "mistakes": game["mistakes"],
        "maxMistakes": MAX_MISTAKES,
        "levels": levels,
        "solved": [by_level[lvl] for lvl in game["solved"]],
        "remaining": [w for w in board_order(day, groups) if level_of(w, groups) not in found],
        # Only at the end: the groups you missed, the colors of every guess (for sharing), and points.
        "missed": [g for g in groups if g["level"] not in found] if over else [],
        "history": [[level_of(w, groups) for w in g] for g in guesses] if over else [],
        "points": points(game) if over else None,
        "maxPoints": len(groups) + MAX_MISTAKES,
        "nextIn": seconds_until_next(),
    }


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

crimnections_bp = Blueprint("crimnections", __name__, url_prefix="/crimnections")


@crimnections_bp.route("/")
def index():
    """The game page. No puzzle data in it: crimnections.js asks /crimnections/state."""
    with closing(get_db()) as db:
        levels = load_levels(db)
    return render_template("crimnections/index.html", levels=levels, max_mistakes=MAX_MISTAKES)


@crimnections_bp.route("/state")
def state():
    day = today()
    with closing(get_db()) as db:
        puzzle, levels = load_puzzle(db, day), load_levels(db)
    return jsonify(public_state(day, puzzle, load_guesses(day), levels))


@crimnections_bp.route("/guess", methods=["POST"])
def guess():
    """POST {"words": [4 words], "puzzle": 3} ->
    {"result": {"correct", "level", "oneAway"}, "state": {...}}  or  {"error": ...}.

    Errors: 400 not 4 words on the board; 409 already tried / game over /
    the puzzle changed at midnight since the page loaded ("stale": true).
    """
    day = today()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}

    client_puzzle = data.get("puzzle")
    if client_puzzle is not None and client_puzzle != puzzle_number(day):
        return jsonify({"error": "A new Crimnections is out! Reloading...", "stale": True}), 409

    with closing(get_db()) as db:
        puzzle, levels = load_puzzle(db, day), load_levels(db)
    groups = puzzle["groups"]
    guesses = load_guesses(day)
    before = replay(guesses, groups)
    if before["status"] != "playing":
        return jsonify({"error": "Today's puzzle is already finished."}), 409

    words, error, code = validate_guess(data.get("words"), guesses, groups, before["solved"])
    if error:
        return jsonify({"error": error, "repeat": code == 409}), code

    guesses.append(words)
    store_guesses(day, guesses)
    level, one_away = check_guess(words, groups)
    after = replay(guesses, groups)

    if after["status"] != "playing" and session.get("user_id"):
        save_play(session["user_id"], day, after["status"] == "won", len(guesses), points(after))

    return jsonify({
        "result": {"correct": level is not None, "level": level, "oneAway": one_away},
        "state": public_state(day, puzzle, guesses, levels),
    })
