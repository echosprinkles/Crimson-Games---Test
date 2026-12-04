"""Unit tests for Crillion.  Run from the project root:  python -m pytest -q"""

import os
import sqlite3
import sys
from contextlib import closing
from datetime import date, timedelta

import pytest
from flask import Flask

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import crillion  # noqa: E402
import seed_crillion  # noqa: E402
from crillion import (  # noqa: E402
    LIVE_MIN_RESPONSES, START_DATE, TIME_LIMIT, build_alias_map, daily_prompt_ids, load_pool,
    match_answer, normalize, points_for, tier_for, validate_pool,
)

POOL = load_pool()
BY_ID = {p["id"]: p for p in POOL["prompts"]}


# ---------------------------------------------------------------- normalize()

@pytest.mark.parametrize("raw, expected", [
    ("  The Annenberg-Hall!! ", "annenberg hall"),   # trim, lowercase, punctuation, leading "the"
    ("ANNENBERG    hall", "annenberg hall"),         # collapse spaces
    ("Café Pamplona", "cafe pamplona"),               # accents stripped
    ("Pinocchio's", "pinocchios"),                    # apostrophe removed, not turned into a space
    ("J.P. Licks", "jp licks"),                        # periods removed
    ("Kendall/MIT", "kendall mit"),                    # slash becomes a space
    ("Ben & Jerry's", "ben and jerrys"),              # & -> and
    ("Theater", "theater"),                            # only a leading WORD "the" is dropped
    ("the", "the"),
    ("", ""),
    (None, ""),
])
def test_normalize(raw, expected):
    assert normalize(raw) == expected


# ---------------------------------------------------------------- matching

DINING = build_alias_map(BY_ID["e03"])   # "Name a Harvard dining hall"
HOUSES = build_alias_map(BY_ID["e01"])   # "Name an upperclass Harvard House"


@pytest.mark.parametrize("typed", ["Annenberg Hall", "annenberg", "the Berg", "BERG!", "  annenberg   hall "])
def test_aliases_map_to_one_canonical(typed):
    assert match_answer(typed, DINING) == "annenberg hall"


@pytest.mark.parametrize("typed, canonical", [
    ("anenberg hall", "annenberg hall"),       # missing letter
    ("annenburg", "annenberg hall"),            # wrong vowel, matched via the 'annenberg' alias
    ("pforzhiemer", "pforzheimer house"),       # swapped letters
    ("Lowel House", "lowell house"),
])
def test_small_typos_accepted(typed, canonical):
    alias_map = DINING if "berg" in typed or "burg" in typed else HOUSES
    assert match_answer(typed, alias_map) == canonical


@pytest.mark.parametrize("typed", ["anderson", "widener", "yale", "lowl", "", "   ", "!!!"])
def test_wrong_or_far_answers_rejected(typed):
    assert match_answer(typed, DINING) is None


def test_typos_only_match_the_prompts_own_list():
    # "Widener" is a fine answer to the library prompt, but not to dining halls.
    assert match_answer("Widener", build_alias_map(BY_ID["e04"])) == "widener library"
    assert match_answer("Widener", DINING) is None


def test_canonical_is_stored_not_raw_text():
    # Three spellings, one canonical answer, so rarity counts aren't split.
    assert {match_answer(t, HOUSES) for t in ["Pfoho", "pforzheimer", "Pforzheimer House"]} == {"pforzheimer house"}


def test_letter_prompt_words():
    crimson = build_alias_map(BY_ID["h11"])
    assert match_answer("iron", crimson) == "iron"
    assert match_answer("Microns", crimson) == "microns"
    assert match_answer("crimes", crimson) is None   # needs an E


# ---------------------------------------------------------------- rarity scoring

def test_cold_start_uses_seed_tier():
    for total in range(LIVE_MIN_RESPONSES):
        assert tier_for("concentrator", 0, total) == "concentrator"
        assert tier_for("tourist", total, total) == "tourist"


@pytest.mark.parametrize("same, total, tier", [
    (0, 20, "crillion"),        # live, and nobody has given it before
    (0, 500, "crillion"),
    (4, 20, "tourist"),         # 20%
    (50, 100, "tourist"),
    (19, 100, "first_year"),    # 19%
    (8, 100, "first_year"),     # exactly 8%
    (7, 100, "concentrator"),   # 7%
    (3, 100, "concentrator"),   # exactly 3%
    (2, 100, "thesis"),         # 2%
    (1, 1000, "thesis"),
])
def test_live_tiers(same, total, tier):
    assert tier_for("tourist", same, total) == tier   # the seed tier is ignored once live


def test_points():
    assert [points_for(t) for t in ["tourist", "first_year", "concentrator", "thesis", "crillion"]] == [10, 30, 60, 85, 100]
    assert points_for(None) == 0


# ---------------------------------------------------------------- schedule

IDS = {d: [p["id"] for p in POOL["prompts"] if p["difficulty"] == d] for d in ("easy", "medium", "hard")}


def test_schedule_is_deterministic_and_mixed():
    day = date(2027, 3, 14)
    ids = daily_prompt_ids(day, IDS)
    assert ids == daily_prompt_ids(day, IDS)
    assert len(ids) == 7 and len(set(ids)) == 7
    assert [BY_ID[i]["difficulty"] for i in ids] == ["easy"] * 3 + ["medium"] * 3 + ["hard"]


def test_no_repeats_until_pool_runs_out():
    easy_days = len(IDS["easy"]) // 3
    seen = [pid for n in range(easy_days)
            for pid in daily_prompt_ids(START_DATE + timedelta(days=n), IDS) if pid.startswith("e")]
    assert len(seen) == len(set(seen))
    hard = [daily_prompt_ids(START_DATE + timedelta(days=n), IDS)[-1] for n in range(len(IDS["hard"]))]
    assert sorted(hard) == sorted(IDS["hard"])   # every hard prompt exactly once per cycle


def test_no_duplicates_within_a_day_for_a_year():
    for n in range(365):
        ids = daily_prompt_ids(START_DATE + timedelta(days=n), IDS)
        assert len(set(ids)) == 7


# ---------------------------------------------------------------- pool validation

def test_real_pool_is_valid():
    assert validate_pool(POOL) == []


def make_pool(**overrides):
    prompts = [{"id": f"{d[0]}{i}", "text": "Name a thing", "difficulty": d,
                "answers": [{"name": "Alpha", "aliases": ["alpha one"], "seed_tier": "tourist"},
                            {"name": "Beta", "seed_tier": "thesis"}]}
               for d, k in (("easy", 3), ("medium", 3), ("hard", 1)) for i in range(k)]
    prompts[0].update(overrides)
    return {"prompts": prompts}


def test_validation_catches_problems():
    assert validate_pool(make_pool()) == []
    assert any("duplicate id" in e for e in validate_pool(make_pool(id="e1")))
    dup_alias = make_pool(answers=[{"name": "Alpha", "seed_tier": "tourist"},
                                   {"name": "Beta", "aliases": ["ALPHA!"], "seed_tier": "tourist"}])
    assert any("duplicate" in e for e in validate_pool(dup_alias))
    dup_answer = make_pool(answers=[{"name": "Alpha", "seed_tier": "tourist"},
                                    {"name": "the alpha", "seed_tier": "tourist"}])
    assert any("duplicate" in e for e in validate_pool(dup_answer))
    no_tier = make_pool(answers=[{"name": "Alpha"}])
    assert any("seed_tier" in e for e in validate_pool(no_tier))
    assert any("difficulty" in e for e in validate_pool(make_pool(difficulty="impossible")))
    assert validate_pool({}) != []


# ---------------------------------------------------------------- routes

TODAY = date(2026, 12, 3)


class Clock:
    """A fake clock so the tests control the 25-second timer."""
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """An app with only the Crillion blueprint, a temp database seeded with a tiny pool, and a fake clock."""
    app = Flask(__name__, template_folder=os.path.join(ROOT, "templates"))
    app.secret_key = "test"
    app.config["DATABASE"] = str(tmp_path / "test.db")
    app.register_blueprint(crillion.crillion_bp)
    with closing(sqlite3.connect(app.config["DATABASE"])) as db:
        seed_crillion.load_into_db(db, make_pool()["prompts"])
    clock = Clock()
    monkeypatch.setattr(crillion, "now", clock)
    monkeypatch.setattr(crillion, "today", lambda: TODAY)
    return app, clock


def db_rows(app, sql, *args):
    with closing(sqlite3.connect(app.config["DATABASE"])) as db:
        return db.execute(sql, args).fetchall()


def play(client, text, clock=None, wait=5):
    """Start the next prompt, wait `wait` seconds, answer it. Returns the answer JSON."""
    slot = client.post("/crillion/next").get_json()["slot"]
    if clock:
        clock.t += wait
    return client.post("/crillion/answer", json={"slot": slot, "answer": text}).get_json()


def test_page_and_first_state(setup):
    app, _ = setup
    client = app.test_client()
    assert client.get("/crillion/").status_code == 200
    res = client.get("/crillion/state")
    body = res.get_json()
    assert body["slot"] == 0 and body["current"] is None and not body["done"] and body["total"] == 0
    assert "crillion_guest" in res.headers.get("Set-Cookie", "")


def test_prompt_never_leaks_answers(setup):
    app, _ = setup
    client = app.test_client()
    res = client.post("/crillion/next")
    assert res.get_json()["secondsLeft"] == TIME_LIMIT
    assert b"Alpha" not in res.data and b"alpha" not in res.data


def test_refresh_keeps_the_same_clock(setup):
    app, clock = setup
    client = app.test_client()
    first = client.post("/crillion/next").get_json()
    clock.t += 10
    again = client.post("/crillion/next").get_json()          # e.g. a refresh, or a double-click
    assert again["slot"] == first["slot"] and again["secondsLeft"] == TIME_LIMIT - 10
    assert client.get("/crillion/state").get_json()["current"]["secondsLeft"] == TIME_LIMIT - 10
    assert len(db_rows(app, "SELECT * FROM crillion_responses")) == 1


def test_accepted_alias_and_typo(setup):
    app, clock = setup
    client = app.test_client()
    body = play(client, "the alpha one", clock)
    assert body["outcome"] == "accepted" and body["display"] == "Alpha" and body["points"] == 10
    body = play(client, "Betta", clock)                         # typo of Beta, seed tier thesis
    assert body["outcome"] == "accepted" and body["tier"] == "thesis" and body["points"] == 85
    assert body["total"] == 95
    assert db_rows(app, "SELECT canonical FROM crillion_responses ORDER BY slot") == [("alpha",), ("beta",)]


def test_rejected_answer_scores_zero(setup):
    app, clock = setup
    client = app.test_client()
    body = play(client, "Gamma", clock)
    assert body["outcome"] == "rejected" and body["points"] == 0 and body["message"] == "Not on our list."
    assert body["emoji"] == "❌"


def test_empty_answer_is_a_timeout(setup):
    app, clock = setup
    body = play(app.test_client(), "", clock, wait=TIME_LIMIT)
    assert body["outcome"] == "timeout" and body["points"] == 0


def test_late_answer_scores_zero(setup):
    app, clock = setup
    body = play(app.test_client(), "Alpha", clock, wait=TIME_LIMIT + 5)
    assert body["outcome"] == "timeout" and body["points"] == 0 and "late" in body["message"].lower()


def test_answer_within_grace_still_counts(setup):
    app, clock = setup
    body = play(app.test_client(), "Alpha", clock, wait=TIME_LIMIT + 1)
    assert body["outcome"] == "accepted"


def test_closing_the_tab_times_out_and_moves_on(setup):
    app, clock = setup
    client = app.test_client()
    client.post("/crillion/next")
    clock.t += 3600                                             # came back an hour later
    state = client.get("/crillion/state").get_json()
    assert state["slot"] == 1 and state["current"] is None
    assert state["history"] == [{"slot": 0, "outcome": "timeout", "tier": None, "points": 0}]


def test_cannot_answer_twice(setup):
    app, clock = setup
    client = app.test_client()
    play(client, "Alpha", clock)
    res = client.post("/crillion/answer", json={"slot": 0, "answer": "Beta"})
    assert res.status_code == 409


def test_live_scoring_with_other_players(setup):
    app, clock = setup
    client = app.test_client()
    slot0 = client.post("/crillion/next").get_json()
    pid = db_rows(app, "SELECT prompt_id FROM crillion_responses")[0][0]
    # 25 earlier players on other days: 24 said Alpha, 1 said Beta.
    with closing(sqlite3.connect(app.config["DATABASE"])) as db, db:
        for i in range(25):
            db.execute("INSERT INTO crillion_responses (date, prompt_id, player_id, slot, served_at, answered_at, "
                       "outcome, canonical, tier, points) VALUES ('2026-11-01', ?, ?, 0, 0, 1, 'accepted', ?, 't', 10)",
                       (pid, f"g:{i}", "beta" if i == 0 else "alpha"))
    body = client.post("/crillion/answer", json={"slot": slot0["slot"], "answer": "beta"}).get_json()
    assert body["tier"] == "concentrator"                       # 1/25 = 4%, even though Beta's seed tier is thesis


def test_first_ever_answer_once_live_is_one_in_a_crillion(setup):
    app, _ = setup
    client = app.test_client()
    client.post("/crillion/next")
    pid = db_rows(app, "SELECT prompt_id FROM crillion_responses")[0][0]
    with closing(sqlite3.connect(app.config["DATABASE"])) as db, db:
        for i in range(LIVE_MIN_RESPONSES):
            db.execute("INSERT INTO crillion_responses (date, prompt_id, player_id, slot, served_at, answered_at, "
                       "outcome, canonical, points) VALUES ('2026-11-01', ?, ?, 0, 0, 1, 'accepted', 'alpha', 10)",
                       (pid, f"g:{i}"))
    body = client.post("/crillion/answer", json={"slot": 0, "answer": "Beta"}).get_json()
    assert body["tier"] == "crillion" and body["points"] == 100


def test_results_only_after_all_seven(setup):
    app, clock = setup
    client = app.test_client()
    assert client.get("/crillion/results").status_code == 409
    answers = ["Alpha", "Beta", "nope", "", "alpha", "beta", "Alpha"]
    for i, text in enumerate(answers):
        body = play(client, text, clock)
    assert body["done"] is True
    assert client.post("/crillion/next").status_code == 409     # one play per day
    res = client.get("/crillion/results").get_json()
    assert len(res["items"]) == 7 and res["maxScore"] == 700
    assert res["total"] == sum(i["points"] for i in res["items"]) == 10 + 85 + 0 + 0 + 10 + 85 + 10
    rejected = next(i for i in res["items"] if i["outcome"] == "rejected")
    assert rejected["yourText"] == "nope"
    first = res["items"][0]
    assert first["top3"][0] == {"display": "Alpha", "pct": 100}


def test_separate_guests_have_separate_games(setup):
    app, clock = setup
    a, b = app.test_client(), app.test_client()
    play(a, "Alpha", clock)
    assert a.get("/crillion/state").get_json()["slot"] == 1
    assert b.get("/crillion/state").get_json()["slot"] == 0


def test_logged_in_finish_saved_to_plays(setup):
    app, clock = setup
    client = app.test_client()
    with client.session_transaction() as s:
        s["user_id"] = 42
    for _ in range(7):
        play(client, "Alpha", clock)
    client.get("/crillion/state")                               # a second check must not add a second row
    assert db_rows(app, "SELECT user_id, game, date, result, num_guesses, score FROM plays") == [
        (42, "crillion", "2026-12-03", "complete", 7, 70)]
    assert db_rows(app, "SELECT DISTINCT player_id FROM crillion_responses") == [("u:42",)]


def test_unique_constraint_on_responses(setup):
    app, _ = setup
    with closing(sqlite3.connect(app.config["DATABASE"])) as db:
        db.execute("INSERT INTO crillion_responses (date, prompt_id, player_id, slot, served_at) "
                   "VALUES ('2026-12-03', 'e0', 'g:x', 0, 0)")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO crillion_responses (date, prompt_id, player_id, slot, served_at) "
                       "VALUES ('2026-12-03', 'e0', 'g:x', 1, 0)")


def test_bad_json_is_handled(setup):
    app, _ = setup
    client = app.test_client()
    client.post("/crillion/next")
    assert client.post("/crillion/answer", json=["Alpha"]).status_code == 409
    assert client.post("/crillion/answer", data="not json").status_code == 409
