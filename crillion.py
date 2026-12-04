"""
Crillion: a daily Harvard trivia game about RARE answers (one of the Crimson Games).

Every day, every player gets the same 7 Harvard prompts ("Name a Harvard
dining hall"), one at a time, with 25 seconds each. Any answer on the prompt's
list scores points, and the RARER the answer (the fewer other players gave it),
the more it's worth.

Plug it into the shared app with:
    from crillion import crillion_bp
    app.register_blueprint(crillion_bp)

The big ideas (each has its own section below):
  1. MATCHING:  normalize() cleans up what the player typed, then match_answer()
                looks it up in that prompt's list of names and aliases, allowing
                small typos with difflib.
  2. SCORING:   tier_for() picks one of five rarity tiers. Until a prompt has
                LIVE_MIN_RESPONSES accepted answers, it uses the hand-picked
                "seed_tier" from the JSON (the cold start). After that it uses
                live data: the share of earlier players who gave the same answer.
  3. SCHEDULE:  daily_prompt_ids() picks 3 easy + 3 medium + 1 hard prompts from
                the date alone, so everyone gets the same 7, and no prompt
                repeats until its difficulty's pool has been used up.
  4. FAIRNESS:  the SERVER keeps the clock (served_at in the database). The
                prompt text is only sent when its clock starts, and late answers
                score 0 however the browser behaves.
"""

import json
import os
import random
import re
import sqlite3
import time
import unicodedata
import uuid
from contextlib import closing
from datetime import date
from difflib import get_close_matches

from flask import Blueprint, current_app, g, jsonify, render_template, request, session

from yardle import DEFAULT_DATABASE, today  # shared Eastern-time "today" (resets at midnight ET)

# --------------------------------------------------------------------------
# Settings (tune the game here)
# --------------------------------------------------------------------------

GAME = "crillion"                     # value stored in plays.game
START_DATE = date(2026, 12, 1)        # day 0 of the prompt schedule
DAILY_MIX = [("easy", 3), ("medium", 3), ("hard", 1)]   # in the order they're played
PROMPTS_PER_DAY = sum(k for _, k in DAILY_MIX)          # 7
DIFFICULTIES = ("easy", "medium", "hard")

TIME_LIMIT = 25        # seconds per prompt
GRACE = 2              # extra seconds the server allows for network delay

TYPO_CUTOFF = 0.85     # difflib similarity (0 to 1) needed to accept a misspelling

# --- Rarity tiers. Points and emoji (for the share text) for each tier. ---
TIERS = {
    "tourist":      {"name": "Tourist",          "points": 10,  "emoji": "⬜"},
    "first_year":   {"name": "First-Year",       "points": 30,  "emoji": "🟨"},
    "concentrator": {"name": "Concentrator",     "points": 60,  "emoji": "🟧"},
    "thesis":       {"name": "Thesis Writer",    "points": 85,  "emoji": "🟥"},
    "crillion":     {"name": "One in a Crillion", "points": 100, "emoji": "💎"},
}
MISS_EMOJI = "❌"                                   # wrong answer or out of time: 0 points
MAX_SCORE = PROMPTS_PER_DAY * TIERS["crillion"]["points"]   # 700

# --- Live scoring ---
# With fewer than this many accepted answers for a prompt, there isn't enough
# data to measure rarity, so the hand-picked seed_tier is used instead.
LIVE_MIN_RESPONSES = 20

# share = (earlier players who gave THIS answer) / (all earlier accepted answers).
# Checked top to bottom; the first threshold the share reaches wins.
TIER_THRESHOLDS = [
    (0.20, "tourist"),        # 20% or more gave it: the answer everyone gives
    (0.08, "first_year"),     # 8% to 20%
    (0.03, "concentrator"),   # 3% to 8%
    (0.00, "thesis"),         # under 3%
]
# ("One in a Crillion" is handled separately: nobody has given it before.)

GUEST_COOKIE = "crillion_guest"
GUEST_COOKIE_AGE = 60 * 60 * 24 * 365 * 2    # 2 years, in seconds

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROMPTS_FILE = os.path.join(BASE_DIR, "data", "crillion_prompts.json")


# ==========================================================================
# 1. MATCHING
# ==========================================================================

_DELETE = re.compile(r"['’.]")          # apostrophes and periods disappear: "J.P." -> "jp"
_TO_SPACE = re.compile(r"[^a-z0-9]+")   # any other punctuation becomes a space
_SPACES = re.compile(r"\s+")


def normalize(text):
    """Make two spellings of the same answer compare equal.

    "  The Annenberg-Hall!! " -> "annenberg hall"
    "Café Pamplona"           -> "cafe pamplona"
    "Pinocchio's"             -> "pinocchios"
    "Kendall/MIT"             -> "kendall mit"
    "Ben & Jerry's"           -> "ben and jerrys"

    Steps: strip accents, lowercase, "&" -> "and", delete apostrophes and
    periods, turn other punctuation into spaces, collapse spaces, trim, and
    drop a leading "the".
    """
    if not isinstance(text, str):
        return ""
    # NFKD splits "é" into "e" plus an accent mark; then the accent marks are dropped.
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("&", " and ")
    text = _DELETE.sub("", text)
    text = _TO_SPACE.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()
    if text.startswith("the "):
        text = text[4:]
    return text


def build_alias_map(prompt):
    """{normalized alias: canonical} for one prompt from the JSON.

    The canonical form of an answer is normalize(name), e.g. "annenberg". The
    name itself counts as an alias, so "Annenberg", "berg" and "annenberg hall"
    all map to "annenberg".
    """
    alias_map = {}
    for answer in prompt["answers"]:
        canonical = normalize(answer["name"])
        for alias in [answer["name"], *answer.get("aliases", [])]:
            alias_map[normalize(alias)] = canonical
    return alias_map


def match_answer(text, alias_map):
    """The canonical answer `text` matches in this prompt's alias_map, or None.

    1. Exact match after normalizing ("The Berg!" -> "berg" -> "annenberg").
    2. Otherwise, a close typo: difflib.get_close_matches compares the input
       with every alias of THIS prompt only, and accepts the best one if it's at
       least TYPO_CUTOFF similar (0.85: "anenberg" passes, "anderson" doesn't).
    Only the canonical answer is stored, so "Berg", "annenburg" and "Annenberg
    Hall" are all counted as the same answer when measuring rarity.
    """
    key = normalize(text)
    if not key:
        return None
    if key in alias_map:
        return alias_map[key]
    close = get_close_matches(key, list(alias_map), n=1, cutoff=TYPO_CUTOFF)
    return alias_map[close[0]] if close else None


# ==========================================================================
# 2. RARITY SCORING
# ==========================================================================

def tier_for(seed_tier, same_count, total_count):
    """Which rarity tier an accepted answer earns.

    same_count:  how many EARLIER players gave this same (canonical) answer
    total_count: how many accepted answers this prompt had before this one

    Cold start: under LIVE_MIN_RESPONSES earlier answers, rarity can't be
    measured yet, so use seed_tier (a hand-picked guess in the JSON).

    Live: if nobody has given this answer before, it's One in a Crillion.
    Otherwise compute share = same_count / total_count and find the first
    threshold in TIER_THRESHOLDS that the share reaches.

    Example: 50 earlier answers and 3 of them were "Pfoho": share = 3/50 = 6%,
    so Concentrator (3% to 8%).
    """
    if total_count < LIVE_MIN_RESPONSES:
        return seed_tier
    if same_count == 0:
        return "crillion"
    share = same_count / total_count
    for threshold, tier in TIER_THRESHOLDS:
        if share >= threshold:
            return tier
    return "thesis"  # not reached, because the last threshold is 0


def points_for(tier):
    """Points for a tier; None (a wrong answer or a timeout) scores 0."""
    return TIERS[tier]["points"] if tier else 0


# ==========================================================================
# 3. DAILY SCHEDULE
# ==========================================================================

def daily_prompt_ids(day, ids_by_difficulty):
    """The 7 prompt ids for `day`: 3 easy, 3 medium, 1 hard, in that order.

    Each difficulty is handled separately. Imagine all of its prompts dealt
    out in a shuffled order (a "cycle"). Day n takes the next k prompts: day 0
    takes positions 0..k-1, day 1 takes k..2k-1, and so on. When the cycle runs
    out, the next cycle is a different shuffle of the same prompts.

    Deterministic: the shuffle is seeded with a string like "crillion-easy-0",
    so every server and every player gets the same order. Python seeds
    random.Random from a string the same way every time, regardless of
    PYTHONHASHSEED. No prompt repeats within a cycle.

    In the rare case where a day straddles two cycles and the new cycle starts
    with a prompt already picked that day, that prompt is skipped.
    """
    n = (day - START_DATE).days
    chosen = []
    for difficulty, k in DAILY_MIX:
        pool = sorted(ids_by_difficulty.get(difficulty, []))
        if len(pool) < k:
            raise ValueError(f"need at least {k} {difficulty} prompts, have {len(pool)}")
        position, picked = n * k, 0
        while picked < k:
            cycle, index = divmod(position, len(pool))
            order = pool[:]
            random.Random(f"crillion-{difficulty}-{cycle}").shuffle(order)
            position += 1
            if order[index] not in chosen:
                chosen.append(order[index])
                picked += 1
    return chosen


# ==========================================================================
# Validating the prompt pool (used by seed_crillion.py and the tests)
# ==========================================================================

def validate_pool(data):
    """Check crillion_prompts.json. Returns a list of error messages ([] if it's all OK).

    Rules: unique prompt ids; known difficulty; every answer has a name and a
    valid seed_tier; and within a prompt, no two answers or aliases normalize
    to the same text (that would make matching ambiguous). Different prompts
    may share answers.
    """
    errors = []
    prompts = data.get("prompts") if isinstance(data, dict) else None
    if not isinstance(prompts, list) or not prompts:
        return ['the file needs a non-empty "prompts" list']

    seen_ids = set()
    for i, prompt in enumerate(prompts):
        pid = prompt.get("id")
        where = f"prompt {pid or '#' + str(i)}"
        if not pid:
            errors.append(f"{where}: missing id")
        elif pid in seen_ids:
            errors.append(f"{where}: duplicate id")
        seen_ids.add(pid)
        if not str(prompt.get("text", "")).strip():
            errors.append(f"{where}: missing text")
        if prompt.get("difficulty") not in DIFFICULTIES:
            errors.append(f"{where}: difficulty must be one of {DIFFICULTIES}")
        answers = prompt.get("answers")
        if not isinstance(answers, list) or not answers:
            errors.append(f"{where}: needs at least one answer")
            continue

        owner = {}   # normalized alias -> answer name that claimed it
        for answer in answers:
            name = str(answer.get("name", "")).strip()
            if not name or not normalize(name):
                errors.append(f"{where}: an answer has no name")
                continue
            if answer.get("seed_tier") not in TIERS:
                errors.append(f"{where}: '{name}' has a missing or unknown seed_tier "
                              f"({answer.get('seed_tier')!r})")
            for alias in [name, *answer.get("aliases", [])]:
                key = normalize(alias)
                if not key:
                    errors.append(f"{where}: '{name}' has an empty alias")
                elif key in owner:
                    errors.append(f"{where}: '{alias}' (as '{key}') is a duplicate; "
                                  f"already used by '{owner[key]}'")
                else:
                    owner[key] = name

    for difficulty, k in DAILY_MIX:
        have = sum(1 for p in prompts if p.get("difficulty") == difficulty)
        if have < k:
            errors.append(f"need at least {k} {difficulty} prompts for one day, have {have}")
    return errors


# ==========================================================================
# Database helpers
# ==========================================================================

def get_db():
    """A connection to the shared database. Rows behave like dicts (row["points"])."""
    db = sqlite3.connect(current_app.config.get("DATABASE", DEFAULT_DATABASE))
    db.row_factory = sqlite3.Row
    return db


def now():
    """Current time in seconds. A function so the tests can fake the clock."""
    return time.time()


def date_label(day):
    """'Dec 3': the date as shown in the share text."""
    return f"{day:%b} {day.day}"


def get_schedule(db, day):
    """Today's 7 prompt ids, fixed in crillion_schedule the first time anyone asks.

    Saving them means that editing the JSON mid-day (adding prompts changes
    the shuffle) can never swap prompts out from under someone who has
    already started.
    """
    key = day.isoformat()
    rows = db.execute("SELECT prompt_id FROM crillion_schedule WHERE date = ? ORDER BY slot", (key,)).fetchall()
    if len(rows) == PROMPTS_PER_DAY:
        return [r["prompt_id"] for r in rows]

    ids_by_difficulty = {d: [] for d in DIFFICULTIES}
    for r in db.execute("SELECT id, difficulty FROM crillion_prompts"):
        ids_by_difficulty[r["difficulty"]].append(r["id"])
    if not any(ids_by_difficulty.values()):
        raise RuntimeError("No Crillion prompts in the database. Run: python seed_crillion.py")

    ids = daily_prompt_ids(day, ids_by_difficulty)
    with db:
        db.executemany(
            "INSERT OR IGNORE INTO crillion_schedule (date, slot, prompt_id) VALUES (?, ?, ?)",
            [(key, slot, pid) for slot, pid in enumerate(ids)],
        )
    rows = db.execute("SELECT prompt_id FROM crillion_schedule WHERE date = ? ORDER BY slot", (key,)).fetchall()
    return [r["prompt_id"] for r in rows]


def alias_map_from_db(db, prompt_id):
    """The prompt's {normalized alias: canonical}, from the crillion_aliases table."""
    rows = db.execute("SELECT alias, canonical FROM crillion_aliases WHERE prompt_id = ?", (prompt_id,))
    return {r["alias"]: r["canonical"] for r in rows}


def display_name(db, prompt_id, canonical):
    """'Annenberg Hall' for canonical 'annenberg hall' (falls back to the canonical text)."""
    row = db.execute("SELECT display FROM crillion_answers WHERE prompt_id = ? AND canonical = ?",
                     (prompt_id, canonical)).fetchone()
    return row["display"] if row else canonical


# ==========================================================================
# Players: logged-in users by user_id, guests by a random id in a cookie
# ==========================================================================

_GUEST_ID = re.compile(r"^[0-9a-f]{32}$")


def current_player_id():
    """'u:<user_id>' if logged in, else 'g:<random guest id>'.

    A new guest gets a random uuid4 that after_request (below) saves in a
    long-lived cookie, so the UNIQUE(date, prompt_id, player_id) constraint
    stops them answering the same prompt twice. (A guest who clears their
    cookies becomes a new guest; that's the tradeoff of not requiring login.)
    """
    if session.get("user_id"):
        return f"u:{session['user_id']}"
    guest = request.cookies.get(GUEST_COOKIE, "")
    if not _GUEST_ID.match(guest):
        guest = g.get("new_guest_id") or uuid.uuid4().hex
        g.new_guest_id = guest
    return f"g:{guest}"


# ==========================================================================
# A player's progress for today
# ==========================================================================

def load_progress(db, day, player):
    """Today's response rows for this player, after timing out any expired prompt.

    A row is created when a prompt is SERVED (its clock starts) and filled in
    when it's answered. If the player closed the tab or the time ran out, the
    unanswered row is finished here as a timeout worth 0.
    """
    key = day.isoformat()
    rows = db.execute("SELECT * FROM crillion_responses WHERE date = ? AND player_id = ? ORDER BY slot",
                      (key, player)).fetchall()
    expired = [r["id"] for r in rows
               if r["answered_at"] is None and now() - r["served_at"] > TIME_LIMIT + GRACE]
    if expired:
        with db:
            for rid in expired:
                db.execute("UPDATE crillion_responses SET answered_at = served_at + ?, outcome = 'timeout', "
                           "points = 0 WHERE id = ? AND answered_at IS NULL", (TIME_LIMIT, rid))
        rows = db.execute("SELECT * FROM crillion_responses WHERE date = ? AND player_id = ? ORDER BY slot",
                          (key, player)).fetchall()
    return rows


def active_row(rows):
    """The served-but-unanswered row (the prompt whose clock is running), if any."""
    return next((r for r in rows if r["answered_at"] is None), None)


def finished_count(rows):
    return sum(1 for r in rows if r["answered_at"] is not None)


def prompt_payload(db, row):
    """What the browser needs to show a running prompt: never the answers, of course."""
    prompt = db.execute("SELECT text, difficulty FROM crillion_prompts WHERE id = ?", (row["prompt_id"],)).fetchone()
    return {
        "slot": row["slot"],
        "text": prompt["text"],
        "difficulty": prompt["difficulty"],
        "secondsLeft": max(0.0, round(TIME_LIMIT - (now() - row["served_at"]), 2)),
        "timeLimit": TIME_LIMIT,
    }


def record_play_if_done(db, day, rows):
    """When a logged-in player finishes all 7, save one row to the shared plays table.

    plays.score holds the total (out of 700). INSERT OR IGNORE plus
    UNIQUE(user_id, game, date) keeps it to one row per day.
    """
    if not session.get("user_id") or finished_count(rows) < PROMPTS_PER_DAY:
        return
    total = sum(r["points"] or 0 for r in rows)
    try:
        with db:
            db.execute("INSERT OR IGNORE INTO plays (user_id, game, date, result, num_guesses, score) "
                       "VALUES (?, ?, ?, 'complete', ?, ?)",
                       (session["user_id"], GAME, day.isoformat(), PROMPTS_PER_DAY, total))
    except sqlite3.Error as e:  # e.g. plays has no score column yet: run seed_crillion.py
        current_app.logger.warning("Crillion: could not save play: %s", e)


def history(rows):
    """Finished prompts, for drawing the progress dots and the boat's position."""
    return [{"slot": r["slot"], "outcome": r["outcome"], "tier": r["tier"], "points": r["points"] or 0}
            for r in rows if r["answered_at"] is not None]


# ==========================================================================
# Routes
# ==========================================================================

crillion_bp = Blueprint("crillion", __name__, url_prefix="/crillion")


@crillion_bp.after_request
def set_guest_cookie(response):
    """Save a newly created guest id in a cookie (HttpOnly, so page scripts can't read it)."""
    guest = g.get("new_guest_id")
    if guest:
        response.set_cookie(GUEST_COOKIE, guest, max_age=GUEST_COOKIE_AGE, httponly=True, samesite="Lax")
    return response


@crillion_bp.route("/")
def index():
    """The game page. It contains no prompts; the JS asks the routes below."""
    tiers = [dict(key=k, **v) for k, v in TIERS.items()]
    return render_template("crillion/index.html", tiers=tiers, time_limit=TIME_LIMIT,
                           prompts_per_day=PROMPTS_PER_DAY, max_score=MAX_SCORE, miss_emoji=MISS_EMOJI)


@crillion_bp.route("/state")
def state():
    """GET -> where this player is today.

    {"dateLabel": "Dec 3", "total": 130, "maxScore": 700, "count": 7,
     "slot": 3,            # next prompt to play (0-6); 7 once done
     "done": false,
     "current": {slot, text, difficulty, secondsLeft, timeLimit} or null,
     "history": [{slot, outcome, tier, points}, ...]}
    """
    day, player = today(), current_player_id()
    with closing(get_db()) as db:
        get_schedule(db, day)
        rows = load_progress(db, day, player)
        record_play_if_done(db, day, rows)
        active = active_row(rows)
        return jsonify({
            "dateLabel": date_label(day),
            "total": sum(r["points"] or 0 for r in rows),
            "maxScore": MAX_SCORE,
            "count": PROMPTS_PER_DAY,
            "slot": active["slot"] if active else len(rows),
            "done": finished_count(rows) >= PROMPTS_PER_DAY,
            "current": prompt_payload(db, active) if active else None,
            "history": history(rows),
        })


@crillion_bp.route("/next", methods=["POST"])
def next_prompt():
    """POST -> start the next prompt's 25-second clock and return it.

    If a prompt is already running (e.g. after a refresh), the SAME prompt
    comes back with its remaining time, so refreshing never buys extra time.
    409 once all 7 are done.
    """
    day, player = today(), current_player_id()
    with closing(get_db()) as db:
        ids = get_schedule(db, day)
        rows = load_progress(db, day, player)
        active = active_row(rows)
        if active:
            return jsonify(prompt_payload(db, active))
        slot = len(rows)
        if slot >= PROMPTS_PER_DAY:
            return jsonify({"error": "You've finished today's Crillion"}), 409
        with db:
            # UNIQUE(date, prompt_id, player_id) + OR IGNORE: a double-click can't create two rows.
            db.execute("INSERT OR IGNORE INTO crillion_responses (date, prompt_id, player_id, slot, served_at) "
                       "VALUES (?, ?, ?, ?, ?)", (day.isoformat(), ids[slot], player, slot, now()))
        row = active_row(load_progress(db, day, player))
        return jsonify(prompt_payload(db, row))


@crillion_bp.route("/answer", methods=["POST"])
def answer():
    """POST {"slot": 2, "answer": "the berg"} -> how the answer scored.

    {"slot", "outcome": "accepted" | "rejected" | "timeout", "display": "Annenberg Hall" or null,
     "tier": "first_year" or null, "tierName", "emoji", "points", "message", "total", "done"}
    An empty answer means the player's time ran out. 409 if no prompt is waiting.
    """
    day, player = today(), current_player_id()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    text = data.get("answer") if isinstance(data.get("answer"), str) else ""

    with closing(get_db()) as db:
        rows = load_progress(db, day, player)   # also times out a prompt that's past its time
        row = active_row(rows)
        if row is None or row["slot"] != data.get("slot"):
            # Either no prompt is running, or this answer arrived after the time ran out.
            expired = next((r for r in rows if r["slot"] == data.get("slot") and r["outcome"] == "timeout"), None)
            if expired is None:
                return jsonify({"error": "No prompt is waiting for an answer"}), 409
            row, late = expired, True
        else:
            late = now() - row["served_at"] > TIME_LIMIT + GRACE

        canonical = tier = rejected = None
        if late or not normalize(text):
            outcome, message = "timeout", ("Too late: time ran out." if normalize(text) else "Time's up!")
        else:
            canonical = match_answer(text, alias_map_from_db(db, row["prompt_id"]))
            if canonical is None:
                outcome, message, rejected = "rejected", "Not on our list.", text.strip()[:100]
            else:
                outcome = "accepted"
                # Count EARLIER accepted answers to this prompt (all days), then pick the tier.
                total = db.execute("SELECT COUNT(*) FROM crillion_responses WHERE prompt_id = ? "
                                   "AND outcome = 'accepted'", (row["prompt_id"],)).fetchone()[0]
                same = db.execute("SELECT COUNT(*) FROM crillion_responses WHERE prompt_id = ? "
                                  "AND outcome = 'accepted' AND canonical = ?",
                                  (row["prompt_id"], canonical)).fetchone()[0]
                seed = db.execute("SELECT seed_tier FROM crillion_answers WHERE prompt_id = ? AND canonical = ?",
                                  (row["prompt_id"], canonical)).fetchone()
                tier = tier_for(seed["seed_tier"] if seed else "concentrator", same, total)
                message = TIERS[tier]["name"] + "!"

        if row["answered_at"] is None:
            with db:
                # "AND answered_at IS NULL": if two answers race, only the first one counts.
                cur = db.execute("UPDATE crillion_responses SET answered_at = ?, outcome = ?, canonical = ?, "
                                 "tier = ?, points = ?, rejected_text = ? WHERE id = ? AND answered_at IS NULL",
                                 (now(), outcome, canonical, tier, points_for(tier), rejected, row["id"]))
            if cur.rowcount == 0:
                return jsonify({"error": "That prompt was already answered"}), 409

        rows = load_progress(db, day, player)
        record_play_if_done(db, day, rows)
        return jsonify({
            "slot": row["slot"],
            "outcome": outcome,
            "display": display_name(db, row["prompt_id"], canonical) if canonical else None,
            "tier": tier,
            "tierName": TIERS[tier]["name"] if tier else None,
            "emoji": TIERS[tier]["emoji"] if tier else MISS_EMOJI,
            "points": points_for(tier),
            "message": message,
            "total": sum(r["points"] or 0 for r in rows),
            "done": finished_count(rows) >= PROMPTS_PER_DAY,
        })


@crillion_bp.route("/results")
def results():
    """GET -> the results screen, only once all 7 prompts are finished.

    {"dateLabel", "total", "maxScore", "items": [{slot, text, outcome, display,
      yourText, tier, tierName, emoji, points, top3: [{display, pct}]}]}
    top3 is the three most common accepted answers to that prompt so far
    (every player, every day). Only canonical names from the list are shown,
    never other players' raw text.
    """
    day, player = today(), current_player_id()
    with closing(get_db()) as db:
        rows = load_progress(db, day, player)
        if finished_count(rows) < PROMPTS_PER_DAY:
            return jsonify({"error": "Finish all 7 prompts first"}), 409
        items = []
        for r in rows:
            prompt = db.execute("SELECT text FROM crillion_prompts WHERE id = ?", (r["prompt_id"],)).fetchone()
            total = db.execute("SELECT COUNT(*) FROM crillion_responses WHERE prompt_id = ? AND outcome = 'accepted'",
                               (r["prompt_id"],)).fetchone()[0]
            top = db.execute("SELECT canonical, COUNT(*) AS n FROM crillion_responses WHERE prompt_id = ? "
                             "AND outcome = 'accepted' GROUP BY canonical ORDER BY n DESC, canonical LIMIT 3",
                             (r["prompt_id"],)).fetchall()
            items.append({
                "slot": r["slot"],
                "text": prompt["text"] if prompt else r["prompt_id"],
                "outcome": r["outcome"],
                "display": display_name(db, r["prompt_id"], r["canonical"]) if r["canonical"] else None,
                "yourText": r["rejected_text"],   # the player's own rejected text, shown only to them
                "tier": r["tier"],
                "tierName": TIERS[r["tier"]]["name"] if r["tier"] else None,
                "emoji": TIERS[r["tier"]]["emoji"] if r["tier"] else MISS_EMOJI,
                "points": r["points"] or 0,
                "top3": [{"display": display_name(db, r["prompt_id"], t["canonical"]),
                          "pct": round(100 * t["n"] / total) if total else 0} for t in top],
            })
        return jsonify({"dateLabel": date_label(day), "total": sum(i["points"] for i in items),
                        "maxScore": MAX_SCORE, "items": items})


def load_pool(path=PROMPTS_FILE):
    """Read crillion_prompts.json (used by seed_crillion.py and the tests)."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)
