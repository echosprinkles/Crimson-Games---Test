"""
Leaderboard: top 10 players for each of the four games, by total points.

Nothing is cached. Every page load (and the page's 15-second auto refresh)
reads straight from the plays table, so a game shows up as soon as it's saved.

Points come from each row in `plays` (result + num_guesses) using the SQL in
SCORING below. Each game's owner can change their game's rule there.
"""

from contextlib import closing

from flask import Blueprint, g, jsonify, render_template

from db import get_db

leaderboard_bp = Blueprint("leaderboard", __name__)

TOP_N = 10

# How many points one finished game is worth, as a SQL expression over a plays row.
SCORING = {
    # Yardle: win in 1 guess = 6 points ... win in 6 guesses = 1 point, loss = 0.
    "yardle": "CASE WHEN result = 'win' THEN 7 - num_guesses ELSE 0 END",
    # Crimnections: 1 point per group found, +1 per mistake left on a win (0-8).
    "crimnections": "COALESCE(score, 0)",
    # Fake News Crimson: 1 point per headline spotted (0-5), first game each day.
    "fakenews": "COALESCE(score, 0)",
    # Placeholder: 1 point per win. Owner, change this!
    "crillion": "CASE WHEN result = 'win' THEN 1 ELSE 0 END",
}

# key = value stored in plays.game
BOARDS = [
    {"key": "yardle", "name": "Yardle", "crest": "yardlelogo.png", "tint": "#e8f1e4",
     "rule": "6 points for a 1-guess win, down to 1 for six guesses"},
    {"key": "crimnections", "name": "Crimnections", "crest": "crimnectionslogo.png", "tint": "#ece8fb",
     "rule": "1 point per group found, plus 1 per mistake left when you solve it"},
    {"key": "fakenews", "name": "Fake News Crimson", "crest": "fakenewslogo.png", "tint": "#fbe9e6",
     "rule": "1 point per real headline spotted (first game each day)"},
    {"key": "crillion", "name": "Crillion", "crest": "crillionlogo.png", "tint": "#fbf2d9",
     "rule": "1 point per win"},
]


def top_players(db, game, limit=TOP_N):
    """Return [{rank, username, score, user_id}] for one game, best first.

    Ties share a rank (1, 2, 2, 4) and are listed alphabetically.
    """
    rows = db.execute(
        f"""
        SELECT u.id AS user_id, u.username, SUM({SCORING[game]}) AS score
        FROM plays p JOIN users u ON u.id = p.user_id
        WHERE p.game = ?
        GROUP BY u.id
        ORDER BY score DESC, u.username COLLATE NOCASE
        LIMIT ?
        """,
        (game, limit),
    ).fetchall()

    ranked, prev_score, rank = [], None, 0
    for i, row in enumerate(rows, start=1):
        if row["score"] != prev_score:
            rank, prev_score = i, row["score"]
        ranked.append({"rank": rank, "username": row["username"],
                       "score": row["score"], "user_id": row["user_id"]})
    return ranked


def all_boards():
    with closing(get_db()) as db:
        return [dict(b, players=top_players(db, b["key"])) for b in BOARDS]


@leaderboard_bp.route("/leaderboard")
def leaderboard():
    return render_template("leaderboard.html", boards=all_boards())


@leaderboard_bp.route("/leaderboard/data")
def leaderboard_data():
    """Same data as JSON, for the page's auto refresh."""
    me = g.user["id"] if g.user else None
    return jsonify({
        b["key"]: [{"rank": p["rank"], "username": p["username"], "score": p["score"],
                    "me": p["user_id"] == me} for p in b["players"]]
        for b in all_boards()
    })
