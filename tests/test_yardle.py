"""Unit tests for Yardle.  Run from the project root:  python -m pytest -q"""

import os
import sys
from datetime import date, datetime, timedelta, timezone

import pytest
from flask import Flask

# Let the tests import yardle.py from the project root.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import yardle  # noqa: E402
from yardle import (  # noqa: E402
    EASTERN, GRAY, GREEN, START_DATE, YELLOW,
    fallback_answer, game_status, puzzle_number, score, today, validate_guess,
)

G, Y, X = GREEN, YELLOW, GRAY   # short names so the expected rows line up


# ---------------------------------------------------------------- score()

@pytest.mark.parametrize("answer, guess, expected", [
    # Exact match and no overlap at all.
    ("QUADS", "QUADS", [G, G, G, G, G]),
    ("HOUSE", "BLINK", [X, X, X, X, X]),
    # ADAMS has two A's, both in the right place. The other three A's must be gray, not yellow.
    ("ADAMS", "AAAAA", [G, X, G, X, X]),
    # ELIOT has one L and one O: only the FIRST L is yellow, the later L's are gray.
    ("ELIOT", "LOLLY", [Y, Y, X, X, X]),
    # A green uses up its letter even when it comes AFTER a misplaced copy:
    # HASTY has one S, used by the green in spot 3, so the S's in spots 1 and 4 are gray.
    ("HASTY", "SASSY", [X, G, G, X, G]),
    # Two N's in the answer, three guessed: the two in the right spots are green, the third gray.
    ("ANNEX", "NNNNN", [X, G, G, X, X]),
    # Yellows when there's no green for that letter: one N and one A available, extra A gray.
    ("ANNEX", "NAVAL", [Y, Y, X, X, X]),
    # Two copies, both misplaced: both yellow.
    ("ADAMS", "MAMAS", [Y, Y, X, Y, G]),
    # Same letters, all in the wrong places.
    ("YARDS", "DRAYS", [Y, Y, Y, Y, G]),
])
def test_score(answer, guess, expected):
    assert score(guess, answer) == expected


def test_score_is_case_insensitive():
    assert score("adams", "ADAMS") == [G] * 5


# ---------------------------------------------------------------- validate_guess()

WORDS = {"HOUSE", "ELIOT", "ADAMS"}


@pytest.mark.parametrize("raw, word", [
    ("HOUSE", "HOUSE"),
    ("house", "HOUSE"),      # lowercase gets uppercased
    ("  eliot \n", "ELIOT"),  # whitespace is stripped
])
def test_validate_accepts(raw, word):
    assert validate_guess(raw, WORDS) == (word, None)


@pytest.mark.parametrize("raw, message", [
    ("HOUS", "Guess must be 5 letters"),
    ("HOUSES", "Guess must be 5 letters"),
    ("H0USE", "Guess must be 5 letters"),
    ("HO SE", "Guess must be 5 letters"),
    ("", "Guess must be 5 letters"),
    ("ÉLIOT", "Guess must be 5 letters"),  # accented letters aren't A-Z
    ("ZZZZZ", "Not in word list"),
    (None, "Guess must be text"),
    (12345, "Guess must be text"),
])
def test_validate_rejects(raw, message):
    assert validate_guess(raw, WORDS) == (None, message)


def test_todays_answer_always_accepted():
    """A hand-picked answer that's in neither list must still be guessable, or nobody could win."""
    assert validate_guess("sever", WORDS) == (None, "Not in word list")
    assert validate_guess("sever", WORDS, answer="SEVER") == ("SEVER", None)


def test_every_answer_is_a_valid_guess():
    """Answers that aren't English words (ELIOT, PFOHO) must still be guessable."""
    for answer in yardle.ANSWERS:
        assert validate_guess(answer)[0] == answer


def test_answer_file_is_clean():
    assert len(yardle.ANSWERS) >= 150
    assert all(yardle.WORD_PATTERN.match(w) for w in yardle.ANSWERS)
    assert len(set(yardle.ANSWERS)) == len(yardle.ANSWERS)


# ---------------------------------------------------------------- today()

UTC = timezone.utc


def test_today_winter_midnight():
    # December is EST (UTC-5): Eastern midnight is 05:00 UTC.
    assert today(datetime(2026, 12, 2, 4, 59, 59, tzinfo=UTC)) == date(2026, 12, 1)
    assert today(datetime(2026, 12, 2, 5, 0, 0, tzinfo=UTC)) == date(2026, 12, 2)


def test_today_summer_midnight():
    # July is EDT (UTC-4): Eastern midnight is 04:00 UTC.
    assert today(datetime(2027, 7, 4, 3, 59, 59, tzinfo=UTC)) == date(2027, 7, 3)
    assert today(datetime(2027, 7, 4, 4, 0, 0, tzinfo=UTC)) == date(2027, 7, 4)


def test_today_eastern_and_other_zones():
    assert today(datetime(2026, 12, 1, 23, 59, 59, tzinfo=EASTERN)) == date(2026, 12, 1)
    assert today(datetime(2026, 12, 2, 0, 0, 0, tzinfo=EASTERN)) == date(2026, 12, 2)
    # 8:30 am Dec 2 in Tokyo is still 6:30 pm Dec 1 in Cambridge.
    tokyo = timezone(timedelta(hours=9))
    assert today(datetime(2026, 12, 2, 8, 30, tzinfo=tokyo)) == date(2026, 12, 1)


def test_today_naive_means_eastern():
    assert today(datetime(2026, 12, 1, 23, 59)) == date(2026, 12, 1)


def test_today_default_is_a_date():
    assert isinstance(today(), date)


# ---------------------------------------------------------------- puzzle number, fallback, status

def test_puzzle_number():
    assert puzzle_number(START_DATE) == 1
    assert puzzle_number(START_DATE + timedelta(days=41)) == 42


def test_fallback_is_deterministic_and_cycles():
    words = ["AAAAA", "BBBBB", "CCCCC"]
    assert fallback_answer(START_DATE, words) == "AAAAA"
    assert fallback_answer(START_DATE + timedelta(days=1), words) == "BBBBB"
    assert fallback_answer(START_DATE + timedelta(days=3), words) == "AAAAA"   # wraps around
    assert fallback_answer(START_DATE, words) == fallback_answer(START_DATE, words)


def test_game_status():
    assert game_status([], "ADAMS") == "playing"
    assert game_status(["HOUSE", "ADAMS"], "ADAMS") == "won"
    assert game_status(["HOUSE"] * 5, "ADAMS") == "playing"
    assert game_status(["HOUSE"] * 6, "ADAMS") == "lost"
    assert game_status(["HOUSE"] * 5 + ["ADAMS"], "ADAMS") == "won"   # winning on the 6th try


# ---------------------------------------------------------------- routes (Flask test client)

@pytest.fixture
def client(tmp_path, monkeypatch):
    """A throwaway app with the Yardle blueprint, a temp database, and ADAMS as the answer."""
    app = Flask(__name__, template_folder=os.path.join(ROOT, "templates"))
    app.secret_key = "test"
    app.config["DATABASE"] = str(tmp_path / "test.db")
    app.register_blueprint(yardle.yardle_bp)

    import sqlite3
    with sqlite3.connect(app.config["DATABASE"]) as db, open(os.path.join(ROOT, "schema_yardle.sql")) as f:
        db.executescript(f.read())

    monkeypatch.setattr(yardle, "get_answer", lambda day: "ADAMS")
    return app.test_client()


def post(client, word, **extra):
    return client.post("/yardle/guess", json={"guess": word, **extra})


def test_page_loads_without_answer(client):
    res = client.get("/yardle/")
    assert res.status_code == 200
    assert b"ADAMS" not in res.data


def test_answer_hidden_until_game_over(client):
    res = post(client, "house")
    assert res.status_code == 200
    body = res.get_json()
    assert body["word"] == "HOUSE" and body["status"] == "playing" and body["answer"] is None
    assert b"ADAMS" not in client.get("/yardle/state").data


def test_win_reveals_answer_and_blocks_more_guesses(client):
    body = post(client, "ADAMS").get_json()
    assert body["status"] == "won" and body["answer"] == "ADAMS" and body["colors"] == [G] * 5
    res = post(client, "HOUSE")
    assert res.status_code == 409


def test_loss_after_six(client):
    # Guesses 1-5: the answer must not appear anywhere in the responses.
    for _ in range(5):
        res = post(client, "HOUSE")
        assert res.get_json()["status"] == "playing"
        assert res.get_json()["answer"] is None and b"ADAMS" not in res.data
        assert b"ADAMS" not in client.get("/yardle/state").data
    # 6th wrong guess: game over, answer revealed, session marks it finished.
    body = post(client, "HOUSE").get_json()
    assert body["status"] == "lost" and body["answer"] == "ADAMS"
    with client.session_transaction() as s:
        assert s["yardle"]["status"] == "lost"
    # A refresh brings back all 6 rows plus the answer, and more guesses are refused.
    state = client.get("/yardle/state").get_json()
    assert state["status"] == "lost" and state["answer"] == "ADAMS" and len(state["guesses"]) == 6
    assert post(client, "ADAMS").status_code == 409


def test_logged_in_loss_saved(client):
    import sqlite3
    with client.session_transaction() as s:
        s["user_id"] = 3
    for _ in range(6):
        post(client, "HOUSE")
    with sqlite3.connect(client.application.config["DATABASE"]) as db:
        rows = db.execute("SELECT user_id, game, result, num_guesses FROM plays").fetchall()
    assert rows == [(3, "yardle", "loss", 6)]


def test_invalid_guess_is_rejected_and_not_counted(client):
    res = post(client, "QZXJK")
    assert res.status_code == 400 and res.get_json()["error"] == "Not in word list"
    assert client.get("/yardle/state").get_json()["guesses"] == []


def test_state_restores_board(client):
    post(client, "HOUSE")
    state = client.get("/yardle/state").get_json()
    assert state["guesses"] == [{"word": "HOUSE", "colors": score("HOUSE", "ADAMS")}]


def test_hand_picked_answer_outside_lists_is_winnable(client, monkeypatch):
    monkeypatch.setattr(yardle, "get_answer", lambda day: "QZXJK")
    body = post(client, "qzxjk").get_json()
    assert body["status"] == "won"


@pytest.mark.parametrize("payload", [["HOUSE"], "HOUSE", 5, None])
def test_bad_json_body_is_a_400_not_a_crash(client, payload):
    res = client.post("/yardle/guess", json=payload)
    assert res.status_code == 400


def test_stale_puzzle_is_refused(client):
    res = post(client, "HOUSE", puzzle=-5)
    assert res.status_code == 409 and res.get_json()["stale"] is True


def test_logged_in_play_saved_once(client):
    import sqlite3
    with client.session_transaction() as s:
        s["user_id"] = 7
    post(client, "HOUSE")
    post(client, "ADAMS")
    db_path = client.application.config["DATABASE"]
    with sqlite3.connect(db_path) as db:
        rows = db.execute("SELECT user_id, game, result, num_guesses FROM plays").fetchall()
    assert rows == [(7, "yardle", "win", 2)]
