"""
PLACEHOLDER app.py: replace with the shared Crimson Games app.

All it does is run Yardle by itself. To add Yardle to the real app, just:
    from yardle import yardle_bp
    app.register_blueprint(yardle_bp)
and make sure app.config["DATABASE"] points at the shared SQLite file
(yardle.py defaults to crimson.db next to itself).

Run:  flask run   then open http://127.0.0.1:5000/yardle/
"""

import os

from flask import Flask, redirect, url_for

from yardle import yardle_bp

app = Flask(__name__)
# Signs the session cookie. Set SECRET_KEY in the environment for anything real.
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")
app.config["DATABASE"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crimson.db")
app.register_blueprint(yardle_bp)


@app.route("/")
def index():
    return redirect(url_for("yardle.index"))
