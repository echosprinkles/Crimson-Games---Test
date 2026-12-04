"""
Yardle: a Harvard-themed daily word game (one of the Crimson Games).

Everything Yardle needs on the server lives in this file as a Flask Blueprint,
so it can be plugged into the shared app with:

    from yardle import yardle_bp
    app.register_blueprint(yardle_bp)

How it fits together
--------------------
1. today() works out which day it is in Eastern time, so the puzzle changes at
   midnight in Cambridge no matter where the server or player is.
2. get_answer() picks that day's word: a row from the yardle_answers table if
   there is one, otherwise a choice from data/answers.txt that is the same for
   everyone (days since START_DATE, modulo the length of the list).
3. The browser NEVER receives the answer while the game is in progress. It
   POSTs each guess to /yardle/guess, the server checks and scores it, and
   only the colors come back. The answer is sent only once the game is over.
4. The guesses for today are kept in the Flask session, so refreshing the page
   restores the board. Logged-in players also get a row in the plays table.
"""

import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date, datetime
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, jsonify, render_template, request, session

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

GAME = "yardle"                  # value stored in plays.game
WORD_LENGTH = 5
MAX_GUESSES = 6
EASTERN = ZoneInfo("America/New_York")
START_DATE = date(2026, 12, 1)   # puzzle #1. Changing this changes every puzzle number.

# Colors as the server reports them. The front end maps these to CSS classes
# and to the share emoji (green -> 🟩, yellow -> 🟨, gray -> ⬛).
GREEN, YELLOW, GRAY = "green", "yellow", "gray"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DEFAULT_DATABASE = os.path.join(BASE_DIR, "crimson.db")

# Exactly five letters A-Z, nothing else.
WORD_PATTERN = re.compile(r"^[A-Z]{5}$")


# --------------------------------------------------------------------------
# Word lists (loaded once, when the module is imported)
# --------------------------------------------------------------------------

def load_words(path):
    """Read a word list: one word per line, uppercased; blank lines and # comments skipped.

    Returns a list (not a set) so the order is kept: the date fallback picks by
    index, so everyone must see the list in the same order.
    """
    words = []
    if not os.path.exists(path):
        return words
    with open(path, encoding="utf-8") as f:
        for line in f:
            word = line.strip().upper()
            if word and not word.startswith("#"):
                words.append(word)
    return words


# The curated Harvard answer list, kept in file order (dropping bad lines and
# duplicates; seed_yardle.py prints a warning about each one).
ANSWERS = []
for _word in load_words(os.path.join(DATA_DIR, "answers.txt")):
    if WORD_PATTERN.match(_word) and _word not in ANSWERS:
        ANSWERS.append(_word)

# The big list of ordinary English words people may guess.
GUESSES = load_words(os.path.join(DATA_DIR, "guesses.txt"))

# A guess is valid if it is in EITHER list. Answers like ELIOT and PFOHO aren't
# English words, so without this union the answer itself would be rejected.
# A set makes each lookup O(1).
VALID_WORDS = set(ANSWERS) | {w for w in GUESSES if WORD_PATTERN.match(w)}


# --------------------------------------------------------------------------
# Dates and puzzle numbers
# --------------------------------------------------------------------------

def today(now=None):
    """Return today's date in America/New_York (Eastern time).

    `now` exists only for the tests, which pass in exact moments around
    midnight. A timezone-aware datetime is converted to Eastern first. A naive
    one (no tzinfo) is taken to already be in Eastern time.
    """
    if now is None:
        now = datetime.now(EASTERN)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=EASTERN)
    return now.astimezone(EASTERN).date()


def puzzle_number(day):
    """Puzzle #1 is START_DATE, #2 the day after, and so on."""
    return (day - START_DATE).days + 1


def fallback_answer(day, answers=None):
    """The answer for `day` when the database has none.

    Deterministic: everyone computes the same index, (days since START_DATE)
    % len(answers), so everyone gets the same word, and it cycles through
    the whole list before any word repeats.
    """
    answers = ANSWERS if answers is None else answers
    if not answers:
        raise RuntimeError("data/answers.txt has no valid answers")
    return answers[(day - START_DATE).days % len(answers)]


# --------------------------------------------------------------------------
# Database helpers (plain sqlite3, so Yardle works with or without the cs50 library)
# --------------------------------------------------------------------------

def get_db():
    """Open a connection to the shared database (app.config['DATABASE'])."""
    path = current_app.config.get("DATABASE", DEFAULT_DATABASE)
    return sqlite3.connect(path)


def get_answer(day):
    """Today's answer: the yardle_answers row for `day` if there is one, else the fallback."""
    try:
        with closing(get_db()) as db:
            row = db.execute(
                "SELECT word FROM yardle_answers WHERE date = ?", (day.isoformat(),)
            ).fetchone()
    except sqlite3.Error:
        # The table doesn't exist yet (seed_yardle.py hasn't been run). Still playable.
        row = None
    if row and WORD_PATTERN.match(row[0].upper()):
        return row[0].upper()
    return fallback_answer(day)


def save_play(user_id, day, result, num_guesses):
    """Record a finished game for a logged-in user.

    INSERT OR IGNORE with UNIQUE(user_id, game, date) means each user gets at
    most one Yardle row per day, even if the request is somehow sent twice.
    """
    try:
        with closing(get_db()) as db:
            with db:  # commits the transaction
                db.execute(
                    "INSERT OR IGNORE INTO plays (user_id, game, date, result, num_guesses) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (user_id, GAME, day.isoformat(), result, num_guesses),
                )
    except sqlite3.Error as e:
        # If saving stats fails, the game should still work: log it and move on.
        current_app.logger.warning("Yardle: could not save play: %s", e)


# --------------------------------------------------------------------------
# Game logic (pure functions, no Flask; these are what the unit tests cover)
# --------------------------------------------------------------------------

def score(guess, answer):
    """Color each letter of `guess` against `answer`, handling repeated letters.

    Uses two passes:
      Pass 1: letters in the right spot are GREEN. Count the answer letters
              that were NOT matched; they are the only ones left for yellows.
      Pass 2: going left to right, a letter is YELLOW if any of that letter is
              still left in the count (then use one up), otherwise GRAY.

    Why two passes: with answer ADAMS and guess AAAAA, a single pass would
    turn the A's yellow even though ADAMS has only two A's. Doing the greens
    first means those two A's are used up, so the other three come out gray.
    """
    guess, answer = guess.upper(), answer.upper()
    colors = [GRAY] * WORD_LENGTH
    remaining = Counter()

    # Pass 1: greens, and count the answer letters left over.
    for i in range(WORD_LENGTH):
        if guess[i] == answer[i]:
            colors[i] = GREEN
        else:
            remaining[answer[i]] += 1

    # Pass 2: yellows, only while that letter's count is above zero.
    for i in range(WORD_LENGTH):
        if colors[i] == GREEN:
            continue
        letter = guess[i]
        if remaining[letter] > 0:
            colors[i] = YELLOW
            remaining[letter] -= 1

    return colors


def validate_guess(raw, valid_words=None, answer=None):
    """Check a guess sent by the browser.

    Returns (word, None) if it's fine, with the word uppercased and stripped,
    or (None, error_message) if not. Never trusts the client: the JavaScript
    checks too, but anyone can send any request.

    `answer` (today's word) is always accepted, even if it's in neither list,
    e.g. a word hand-picked into yardle_answers that isn't in answers.txt.
    Otherwise that day's puzzle would be impossible to win.
    """
    valid_words = VALID_WORDS if valid_words is None else valid_words
    if not isinstance(raw, str):
        return None, "Guess must be text"
    word = raw.strip().upper()
    if not WORD_PATTERN.match(word):
        return None, "Guess must be 5 letters"
    if word not in valid_words and word != answer:
        return None, "Not in word list"
    return word, None


def game_status(guesses, answer):
    """'won' if the answer was guessed, 'lost' after MAX_GUESSES misses, else 'playing'."""
    if answer in guesses:
        return "won"
    if len(guesses) >= MAX_GUESSES:
        return "lost"
    return "playing"


# --------------------------------------------------------------------------
# Session storage
# --------------------------------------------------------------------------
# session["yardle"] = {"date": "2026-12-02", "guesses": ["HOUSE", "ADAMS"]}
#
# Only the WORDS go in the session. Colors are recomputed from the answer on
# the server, and the answer itself is never stored, so even with Flask's
# default cookie sessions (readable by the browser) nothing leaks.

def load_guesses(day):
    """The guesses saved for `day`, or [] if the saved ones are from another day."""
    saved = session.get("yardle")
    if not saved or saved.get("date") != day.isoformat():
        return []
    return list(saved.get("guesses", []))


def store_guesses(day, guesses, status):
    """Save today's guesses and whether the game is finished ("playing", "won" or "lost").

    The status is recorded so the session clearly says "today's game is over".
    The server still works it out again from the guesses on every request
    (game_status), so it can never disagree with the board.
    """
    session["yardle"] = {"date": day.isoformat(), "guesses": guesses, "status": status}


def board_state(day, guesses, answer):
    """The JSON the front end draws the board from. Includes `answer` only once the game is over."""
    status = game_status(guesses, answer)
    return {
        "puzzle": puzzle_number(day),
        "status": status,
        "guesses": [{"word": g, "colors": score(g, answer)} for g in guesses],
        "maxGuesses": MAX_GUESSES,
        "answer": answer if status != "playing" else None,
    }


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

yardle_bp = Blueprint("yardle", __name__, url_prefix="/yardle")


@yardle_bp.route("/")
def index():
    """The game page. It has no game data in it; the JS asks /yardle/state for that."""
    return render_template("yardle/index.html", max_guesses=MAX_GUESSES, word_length=WORD_LENGTH)


@yardle_bp.route("/state")
def state():
    """GET -> the current board: {puzzle, status, guesses: [{word, colors}], maxGuesses, answer}."""
    day = today()
    return jsonify(board_state(day, load_guesses(day), get_answer(day)))


@yardle_bp.route("/guess", methods=["POST"])
def guess():
    """POST {"guess": "adams", "puzzle": 42} -> the scored guess, or {"error": ...}.

    Success (200): {"word", "colors", "status", "puzzle", "answer"}  (answer is null mid-game)
    Errors: 400 bad or unknown word; 409 game already over, or the puzzle changed
            at midnight since the page loaded (then "stale": true).
    """
    day = today()  # read once, so the whole request is about the same day
    data = request.get_json(silent=True)
    if not isinstance(data, dict):   # missing, invalid, or e.g. a JSON list: treat as empty
        data = {}

    # Midnight check: if the page is showing yesterday's puzzle, don't score a
    # guess against today's word; tell the browser to reload.
    client_puzzle = data.get("puzzle")
    if client_puzzle is not None and client_puzzle != puzzle_number(day):
        return jsonify({"error": "A new Yardle is out! Reloading...", "stale": True}), 409

    answer = get_answer(day)
    guesses = load_guesses(day)

    if game_status(guesses, answer) != "playing":
        return jsonify({"error": "Today's game is already over"}), 409

    word, error = validate_guess(data.get("guess"), answer=answer)
    if error:
        return jsonify({"error": error}), 400

    guesses.append(word)
    status = game_status(guesses, answer)   # "won", "lost" (6th miss), or "playing"
    store_guesses(day, guesses, status)     # a finished game is marked as such in the session

    # Logged-in players get the result (win OR loss) saved when the game ends. Guests just play.
    if status != "playing" and session.get("user_id"):
        save_play(session["user_id"], day, "win" if status == "won" else "loss", len(guesses))

    return jsonify({
        "word": word,
        "colors": score(word, answer),
        "status": status,
        "puzzle": puzzle_number(day),
        "answer": answer if status != "playing" else None,  # revealed only at the end
    })
