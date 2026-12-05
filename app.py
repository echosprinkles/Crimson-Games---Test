import os

from flask import Flask, render_template

import crimson_scraper
import fakenews
from auth import auth_bp
from crillion import crillion_bp
from crimnections import crimnections_bp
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
app.register_blueprint(crimnections_bp)    # /crimnections/  (puzzles: schema_crimnections.sql)
app.register_blueprint(fakenews.fakenews_bp)  # /fakenews/

init_db(app)                               # create any missing tables
fakenews.load_fakes(app.config["DATABASE"])  # made-up headlines from data/fakenews_fakes.json


@app.before_request
def start_crimson_watcher():
    """On the first real request, start the thread that keeps pulling new Crimson headlines.

    Started here rather than at import so the tests (TESTING=True) never touch
    the network, and so Flask's debug reloader doesn't start two copies.
    Set FAKENEWS_POLL_MINUTES=0 to turn it off.
    """
    if not app.testing:
        crimson_scraper.start_watcher(app.config["DATABASE"])

# The 10 crests in static/crests/ (one per colored tile in the hero)
HOUSES = ["pforzheimer", "harvard", "lowell", "crillionlogo", "quincy",
          "yardlelogo", "currier", "mather", "crimnectionslogo", "fakenewslogo"]

GAMES = [
    {"name": "Yardle", "url": "/yardle/", "crest": "yardlelogo.png",
     "desc": "Guess the 5-letter Harvard word with 6 chances."},
    {"name": "Crimnections", "url": "/crimnections/", "crest": "crimnectionslogo.png",
     "desc": "Group Harvard words that share a common thread."},
    {"name": "Fake News Crimson", "url": "/fakenews/", "crest": "fakenewslogo.png",
     "desc": "Tell the real headlines from the fake ones."},
    {"name": "Crillion", "url": "/crillion", "crest": "crillionlogo.png",
     "desc": "Name Harvard things. The rarer your answer, the better."},
]


@app.route("/")
def home():
    return render_template("index.html", games=GAMES, houses=HOUSES)
