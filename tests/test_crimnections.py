"""Unit tests for Crimnections.  Run:  python -m pytest -q"""

import os
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime, timedelta

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import crimnections  # noqa: E402
from app import app as flask_app  # noqa: E402
from crimnections import (  # noqa: E402
    EASTERN, START_DATE, check_guess, points, puzzle_number, replay, seconds_until_next,
)
from db import init_db  # noqa: E402

GROUPS = [
    {"level": 1, "category": "A", "words": ["A1", "A2", "A3", "A4"]},
    {"level": 2, "category": "B", "words": ["B1", "B2", "B3", "B4"]},
    {"level": 3, "category": "C", "words": ["C1", "C2", "C3", "C4"]},
    {"level": 4, "category": "D", "words": ["D1", "D2", "D3", "D4"]},
]
WRONG = ["A1", "B1", "C1", "D1"]


# ---------------------------------------------------------------- the puzzles in schema_crimnections.sql

def all_puzzles(tmp_path):
    db_path = str(tmp_path / "p.db")
    flask_app.config.update(DATABASE=db_path)
    init_db(flask_app)
    with closing(sqlite3.connect(db_path)) as db:
        db.row_factory = sqlite3.Row
        ids = [r[0] for r in db.execute("SELECT id FROM crimnections_puzzles ORDER BY id")]
        levels = [r[0] for r in db.execute("SELECT level FROM crimnections_levels ORDER BY level")]
        groups = {i: db.execute("SELECT * FROM crimnections_groups WHERE puzzle_id = ? ORDER BY level",
                                (i,)).fetchall() for i in ids}
    return ids, levels, groups


def test_every_puzzle_is_four_groups_of_four_different_words(tmp_path):
    ids, levels, groups = all_puzzles(tmp_path)
    assert levels == [1, 2, 3, 4]
    assert len(ids) >= 10 and ids == list(range(1, len(ids) + 1))
    for pid, rows in groups.items():
        assert [r["level"] for r in rows] == [1, 2, 3, 4], f"puzzle {pid}"
        words = [r[f"word{i}"] for r in rows for i in range(1, 5)]
        assert len(set(words)) == 16, f"puzzle {pid} repeats a word"
        for w in words:
            assert w == w.upper() and w == w.strip() and w, f"puzzle {pid}: {w!r}"
            assert len(w) <= 16, f"puzzle {pid}: {w} is too long for a tile"


def test_loading_twice_does_not_duplicate(tmp_path):
    all_puzzles(tmp_path)
    ids, _, groups = all_puzzles(tmp_path)
    assert all(len(rows) == 4 for rows in groups.values())


# ---------------------------------------------------------------- game logic

def test_check_guess():
    assert check_guess(["A3", "A1", "A4", "A2"], GROUPS) == (1, False)
    assert check_guess(["D1", "D2", "D3", "A1"], GROUPS) == (None, True)     # one away
    assert check_guess(["D1", "D2", "A1", "A2"], GROUPS) == (None, False)
    assert check_guess(WRONG, GROUPS) == (None, False)


def test_replay_win_and_points():
    guesses = [GROUPS[3]["words"], WRONG, GROUPS[0]["words"], GROUPS[1]["words"], GROUPS[2]["words"]]
    game = replay(guesses, GROUPS)
    assert game == {"solved": [4, 1, 2, 3], "mistakes": 1, "status": "won"}
    assert points(game) == 4 + 3


def test_replay_loss_after_four_mistakes():
    game = replay([GROUPS[0]["words"]] + [WRONG] * 4, GROUPS)
    assert game["status"] == "lost" and game["solved"] == [1] and points(game) == 1


def test_perfect_game_is_eight_points():
    assert points(replay([g["words"] for g in GROUPS], GROUPS)) == 8


def test_puzzle_numbers_and_countdown():
    assert puzzle_number(START_DATE) == 1
    assert puzzle_number(START_DATE + timedelta(days=9)) == 10
    assert seconds_until_next(datetime(2026, 12, 5, 23, 59, 0, tzinfo=EASTERN)) == 60


# ---------------------------------------------------------------- routes

DAY = date(2026, 12, 7)   # puzzle #3


@pytest.fixture
def client(tmp_path, monkeypatch):
    flask_app.config.update(TESTING=True, DATABASE=str(tmp_path / "test.db"))
    init_db(flask_app)
    monkeypatch.setattr(crimnections, "today", lambda: DAY)
    with flask_app.test_client() as c:
        yield c


def answers():
    with flask_app.app_context(), closing(crimnections.get_db()) as db:
        return crimnections.load_puzzle(db, DAY)["groups"]


def guess(client, words, puzzle=3):
    return client.post("/crimnections/guess", json={"words": words, "puzzle": puzzle})


def wrong_guess(groups, n=0):
    """Four words from four different groups (a different mix for each n)."""
    return [groups[i]["words"][(i + n) % 4] for i in range(4)]


def register(client, name="crimfan"):
    client.post("/register", data={"username": name, "email": f"{name}@example.com",
                                    "password": "longpassword", "confirm": "longpassword"})


def test_page_loads(client):
    r = client.get("/crimnections/")
    assert r.status_code == 200 and b"Crimnections" in r.data and b"Freshman" in r.data
    assert client.get("/").data.count(b'href="/crimnections/"') >= 1


def test_state_hides_the_groups(client):
    data = client.get("/crimnections/state").get_json()
    assert data["puzzle"] == 3 and data["status"] == "playing"
    assert sorted(data["remaining"]) == sorted(w for g in answers() for w in g["words"])
    assert data["solved"] == [] and data["missed"] == [] and data["history"] == []
    assert [lvl["name"] for lvl in data["levels"]] == ["Freshman", "Sophomore", "Junior", "Senior"]
    # Same order on every load, so a refresh doesn't jumble the board.
    assert client.get("/crimnections/state").get_json()["remaining"] == data["remaining"]


def test_right_one_away_and_wrong(client):
    groups = answers()
    r = guess(client, [w.lower() for w in groups[2]["words"]]).get_json()
    assert r["result"] == {"correct": True, "level": 3, "oneAway": False}
    assert r["state"]["solved"][0]["category"] == groups[2]["category"]
    assert not set(groups[2]["words"]) & set(r["state"]["remaining"])

    r = guess(client, groups[0]["words"][:3] + groups[1]["words"][:1]).get_json()
    assert r["result"] == {"correct": False, "level": None, "oneAway": True}
    assert r["state"]["mistakes"] == 1

    two_two = groups[0]["words"][2:] + groups[3]["words"][:2]   # group 3 is solved, so not from there
    r = guess(client, two_two).get_json()
    assert r["result"]["oneAway"] is False and r["state"]["mistakes"] == 2
    assert r["state"]["missed"] == []   # still nothing given away


def test_repeat_guess_is_free(client):
    groups = answers()
    bad = wrong_guess(groups)
    guess(client, bad)
    r = guess(client, list(reversed(bad)))
    assert r.status_code == 409 and r.get_json()["repeat"]
    assert client.get("/crimnections/state").get_json()["mistakes"] == 1


@pytest.mark.parametrize("words", [
    None, "WIDENER", ["A", "B", "C"], ["HBS", "HBS", "HLS", "HKS"], ["HBS", "HLS", "HKS", "NOPE"], [1, 2, 3, 4],
])
def test_bad_guesses_rejected(client, words):
    assert guess(client, words).status_code == 400


def test_solved_words_cannot_be_reused(client):
    groups = answers()
    guess(client, groups[0]["words"])
    assert guess(client, groups[0]["words"]).status_code == 400


def test_stale_puzzle(client):
    r = guess(client, answers()[0]["words"], puzzle=2)
    assert r.status_code == 409 and r.get_json()["stale"]


def test_loss_reveals_everything(client):
    groups = answers()
    guess(client, groups[0]["words"])
    for n in range(4):
        guess(client, [groups[i]["words"][(i + n) % 4] for i in range(1, 4)] + [groups[1]["words"][(n + 2) % 4]])
    data = client.get("/crimnections/state").get_json()
    assert data["status"] == "lost", data
    assert [g["level"] for g in data["missed"]] == [2, 3, 4]
    assert data["history"][0] == [1, 1, 1, 1] and data["points"] == 1
    assert guess(client, groups[1]["words"]).status_code == 409


def test_win_goes_on_the_leaderboard_once(client):
    register(client)
    groups = answers()
    guess(client, wrong_guess(groups))
    for g in groups:
        guess(client, g["words"])
    data = client.get("/crimnections/state").get_json()
    assert data["status"] == "won" and data["points"] == 7 and len(data["history"]) == 5
    with closing(sqlite3.connect(flask_app.config["DATABASE"])) as db:
        assert db.execute("SELECT game, result, num_guesses, score FROM plays").fetchall() == \
            [("crimnections", "win", 5, 7)]
    board = client.get("/leaderboard/data").get_json()["crimnections"]
    assert board[0]["username"] == "crimfan" and board[0]["score"] == 7


def test_guests_are_not_recorded(client):
    for g in answers():
        guess(client, g["words"])
    with closing(sqlite3.connect(flask_app.config["DATABASE"])) as db:
        assert db.execute("SELECT COUNT(*) FROM plays").fetchone()[0] == 0
