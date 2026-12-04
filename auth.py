"""
Accounts: register, log in (with email OR username), log out.

Who's logged in is kept in session["user_id"], the same key yardle.py checks
when it saves a finished game, so every game records plays for the right player.
"""

import re
import sqlite3
from contextlib import closing
from functools import wraps

from flask import (Blueprint, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_db

auth_bp = Blueprint("auth", __name__)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")   # no "@", so it can't look like an email
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8


# --------------------------------------------------------------------------
# Helpers used by the rest of the app
# --------------------------------------------------------------------------

@auth_bp.before_app_request
def load_user():
    """Put the logged-in user (or None) in g.user for every request and template."""
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        with closing(get_db()) as db:
            g.user = db.execute("SELECT id, username, email FROM users WHERE id = ?",
                                (user_id,)).fetchone()
        if g.user is None:          # account no longer exists
            session.pop("user_id", None)


def login_required(view):
    """Decorator: send logged-out visitors to the login page, then back here."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def safe_next(target):
    """Only follow ?next= to a page on this site (blocks redirects to other websites)."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for("home")


def validate_registration(username, email, password, confirm):
    """Return a list of problems with the form (empty list = all good)."""
    errors = []
    if not USERNAME_RE.match(username):
        errors.append("Username must be 3–20 characters: letters, numbers or underscores.")
    if not EMAIL_RE.match(email):
        errors.append("Enter a valid email address.")
    if len(password) < MIN_PASSWORD:
        errors.append(f"Password must be at least {MIN_PASSWORD} characters.")
    if password != confirm:
        errors.append("Passwords don't match.")
    return errors


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("home"))

    form = {"username": "", "email": ""}
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        form = {"username": username, "email": email}

        errors = validate_registration(username, email, password, confirm)
        if not errors:
            try:
                with closing(get_db()) as db:
                    with db:
                        cur = db.execute(
                            "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                            (username, email, generate_password_hash(password)),
                        )
                session.pop("user_id", None)
                session["user_id"] = cur.lastrowid
                flash(f"Welcome to Crimson Games, {username}!")
                return redirect(safe_next(request.args.get("next")))
            except sqlite3.IntegrityError as e:
                # UNIQUE failed: say which one, without guessing from the message text order.
                errors.append("That username is taken." if "username" in str(e)
                              else "An account with that email already exists.")
        for msg in errors:
            flash(msg, "error")
        return render_template("auth/register.html", form=form), 400

    return render_template("auth/register.html", form=form)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("home"))

    identifier = ""
    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")
        with closing(get_db()) as db:
            user = db.execute(
                "SELECT id, username, password_hash FROM users WHERE username = ? OR email = ?",
                (identifier, identifier),
            ).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.pop("user_id", None)
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['username']}!")
            return redirect(safe_next(request.args.get("next")))
        # Same message either way, so nobody can test which usernames exist.
        flash("Incorrect username/email or password.", "error")
        return render_template("auth/login.html", identifier=identifier), 401

    return render_template("auth/login.html", identifier=identifier)


@auth_bp.route("/logout", methods=["POST"])
def logout():
    # Only forget who's logged in; leave today's game boards alone.
    session.pop("user_id", None)
    flash("You've been logged out.")
    return redirect(url_for("home"))
