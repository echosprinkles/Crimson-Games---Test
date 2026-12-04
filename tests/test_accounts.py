"""Tests for accounts and the leaderboard.  Run from the project root:  python -m pytest -q"""

import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import app as flask_app  # noqa: E402
from db import init_db  # noqa: E402


@pytest.fixture
def client(tmp_path):
    flask_app.config.update(TESTING=True, DATABASE=str(tmp_path / "test.db"))
    init_db(flask_app)
    with flask_app.test_client() as c:
        yield c


def register(client, username="echo", email="echo@college.edu", pw="password123", confirm=None):
    return client.post("/register", data={"username": username, "email": email,
                                          "password": pw, "confirm": confirm or pw})


def login(client, identifier, pw="password123"):
    return client.post("/login", data={"identifier": identifier, "password": pw})


def logout(client):
    return client.post("/logout")


def add_play(client, user_id, game, day, result, guesses):
    with sqlite3.connect(flask_app.config["DATABASE"]) as db:
        db.execute("INSERT INTO plays (user_id, game, date, result, num_guesses) VALUES (?,?,?,?,?)",
                   (user_id, game, day, result, guesses))


# ---------------------------------------------------------------- register

def test_register_logs_you_in_and_hashes_password(client):
    res = register(client)
    assert res.status_code == 302
    with client.session_transaction() as s:
        assert s["user_id"] == 1
    with sqlite3.connect(flask_app.config["DATABASE"]) as db:
        stored = db.execute("SELECT password_hash FROM users").fetchone()[0]
    assert "password123" not in stored


@pytest.mark.parametrize("kwargs, message", [
    ({"confirm": "different123"}, b"Passwords don&#39;t match"),
    ({"pw": "short", "confirm": "short"}, b"at least 8 characters"),
    ({"username": "ab"}, b"Username must be"),
    ({"username": "has@sign"}, b"Username must be"),
    ({"email": "not-an-email"}, b"valid email"),
])
def test_register_rejects_bad_input(client, kwargs, message):
    res = register(client, **kwargs)
    assert res.status_code == 400 and message in res.data
    with client.session_transaction() as s:
        assert "user_id" not in s


def test_duplicate_username_and_email_ignore_case(client):
    register(client)
    logout(client)
    assert b"username is taken" in register(client, username="ECHO", email="new@x.edu").data
    assert b"email already exists" in register(client, username="other", email="Echo@College.edu").data


# ---------------------------------------------------------------- log in / out

@pytest.mark.parametrize("identifier", ["echo", "ECHO", "echo@college.edu", "Echo@College.EDU"])
def test_login_with_username_or_email(client, identifier):
    register(client)
    logout(client)
    assert login(client, identifier).status_code == 302
    with client.session_transaction() as s:
        assert s["user_id"] == 1


def test_wrong_password_or_unknown_user(client):
    register(client)
    logout(client)
    for ident, pw in [("echo", "wrongpass1"), ("nobody", "password123")]:
        res = login(client, ident, pw)
        assert res.status_code == 401 and b"Incorrect username/email or password" in res.data


def test_logout_keeps_game_board(client):
    register(client)
    with client.session_transaction() as s:
        s["yardle"] = {"date": "2026-12-03", "guesses": ["HOUSE"], "status": "playing"}
    logout(client)
    with client.session_transaction() as s:
        assert "user_id" not in s and s["yardle"]["guesses"] == ["HOUSE"]


def test_next_only_redirects_within_site(client):
    register(client)
    logout(client)
    res = client.post("/login?next=//evil.com", data={"identifier": "echo", "password": "password123"})
    assert res.headers["Location"] == "/"
    logout(client)
    res = client.post("/login?next=/leaderboard", data={"identifier": "echo", "password": "password123"})
    assert res.headers["Location"] == "/leaderboard"


def test_header_shows_username_when_logged_in(client):
    assert b"Log In" in client.get("/").data
    register(client)
    page = client.get("/").data
    assert b"Hi, echo" in page and b"Log Out" in page and b"About" not in page


# ---------------------------------------------------------------- leaderboard

def test_leaderboard_scores_and_order(client):
    for name in ["alice", "bob", "cara"]:
        register(client, username=name, email=f"{name}@x.edu")
        logout(client)
    add_play(client, 1, "yardle", "2026-12-01", "win", 2)   # alice 5
    add_play(client, 1, "yardle", "2026-12-02", "loss", 6)  # alice +0
    add_play(client, 2, "yardle", "2026-12-01", "win", 1)   # bob 6
    add_play(client, 3, "yardle", "2026-12-01", "win", 2)   # cara 5 (ties alice)
    add_play(client, 3, "crillion", "2026-12-01", "win", 3) # cara 1 on another game

    data = client.get("/leaderboard/data").get_json()
    assert [(p["rank"], p["username"], p["score"]) for p in data["yardle"]] == [
        (1, "bob", 6), (2, "alice", 5), (2, "cara", 5)]
    assert [(p["username"], p["score"]) for p in data["crillion"]] == [("cara", 1)]
    assert data["crimnections"] == [] and data["fakenews"] == []

    page = client.get("/leaderboard").data
    assert b"bob" in page and b"No scores yet" in page


def test_leaderboard_is_top_10(client):
    for i in range(12):
        register(client, username=f"user{i:02d}", email=f"u{i}@x.edu")
        logout(client)
        add_play(client, i + 1, "yardle", "2026-12-01", "win", 1 + i % 6)
    assert len(client.get("/leaderboard/data").get_json()["yardle"]) == 10


def test_finishing_yardle_shows_up_on_leaderboard(client, monkeypatch):
    import yardle
    monkeypatch.setattr(yardle, "get_answer", lambda day: "ADAMS")
    register(client)
    state = client.get("/yardle/state").get_json()
    client.post("/yardle/guess", json={"guess": "HOUSE", "puzzle": state["puzzle"]})
    client.post("/yardle/guess", json={"guess": "ADAMS", "puzzle": state["puzzle"]})
    board = client.get("/leaderboard/data").get_json()["yardle"]
    assert board == [{"rank": 1, "username": "echo", "score": 5, "me": True}]
