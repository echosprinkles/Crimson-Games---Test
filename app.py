import os

from flask import Flask, render_template

from auth import auth_bp
from crillion import crillion_bp
from db import init_db
from leaderboard import leaderboard_bp
from yardle import yardle_bp

app = Flask(__name__)
# Signs the session cookie. Set SECRET_KEY in the environment for anything real.
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")
app.config["DATABASE"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crimson.db")
# Browsers won't send the login cookie on form posts from other websites.
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

app.register_blueprint(auth_bp)            # /login, /register, /logout
app.register_blueprint(leaderboard_bp)     # /leaderboard
app.register_blueprint(yardle_bp)          # /yardle/
app.register_blueprint(crillion_bp)        # /crillion/  (run `python seed_crillion.py` once first)

init_db(app)                               # create any missing tables

# The 10 crests in static/crests/ (one per colored tile in the hero)
HOUSES = ["pforzheimer", "harvard", "lowell", "crillionlogo", "quincy",
          "yardlelogo", "currier", "mather", "crimnectionslogo", "fakenewslogo"]

GAMES = [
    {"name": "Yardle", "url": "/yardle/", "crest": "yardlelogo.png",
     "desc": "Guess the 5-letter Harvard word with 6 chances."},
    {"name": "Crimnections", "url": "/crimnections", "crest": "crimnectionslogo.png",
     "desc": "Group Harvard words that share a common thread."},
    {"name": "Fake News Crimson", "url": "/fakenews", "crest": "fakenewslogo.png",
     "desc": "Tell the real headlines from the fake ones."},
    {"name": "Crillion", "url": "/crillion", "crest": "crillionlogo.png",
     "desc": "Name Harvard things. The rarer your answer, the better."},
]


@app.route("/")
def home():
    return render_template("index.html", games=GAMES, houses=HOUSES)
