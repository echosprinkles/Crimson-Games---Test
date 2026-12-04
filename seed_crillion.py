"""
Validate data/crillion_prompts.json and load it into the database.

    python seed_crillion.py              # validate, then (re)load prompts into crimson.db
    python seed_crillion.py --check      # validate only, don't touch the database
    python seed_crillion.py --db other.db

Validation (crillion.validate_pool): unique prompt ids, a known difficulty,
every answer has a seed_tier, and no duplicate answers or aliases within a
prompt after normalizing. If anything fails, nothing is written.

Reloading replaces crillion_prompts, crillion_answers and crillion_aliases,
but keeps players' responses and saved schedules, so it's safe to re-run
after editing the JSON. It also adds the score column to an older plays table.
"""

import argparse
import os
import sqlite3
import sys
from collections import Counter
from contextlib import closing

from crillion import DAILY_MIX, PROMPTS_FILE, load_pool, normalize, validate_pool
from yardle import DEFAULT_DATABASE

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def ensure_score_column(db):
    """plays was first created by Yardle without `score`; add it if missing (a NULL for old rows)."""
    columns = [row[1] for row in db.execute("PRAGMA table_info(plays)")]
    if "score" not in columns:
        db.execute("ALTER TABLE plays ADD COLUMN score INTEGER")
        print("Added plays.score column.")


def load_into_db(db, prompts):
    """Create the tables and (re)load the prompt pool in one transaction (used by main() and the tests)."""
    with open(os.path.join(BASE_DIR, "schema_crillion.sql"), encoding="utf-8") as f:
        db.executescript(f.read())
    ensure_score_column(db)
    with db:  # one transaction: all or nothing
        db.execute("DELETE FROM crillion_aliases")
        db.execute("DELETE FROM crillion_answers")
        db.execute("DELETE FROM crillion_prompts")
        for p in prompts:
            db.execute("INSERT INTO crillion_prompts (id, text, difficulty, needs_review) VALUES (?, ?, ?, ?)",
                       (p["id"], p["text"], p["difficulty"], int(bool(p.get("needs_review")))))
            for a in p["answers"]:
                canonical = normalize(a["name"])
                db.execute("INSERT INTO crillion_answers (prompt_id, canonical, display, seed_tier) "
                           "VALUES (?, ?, ?, ?)", (p["id"], canonical, a["name"], a["seed_tier"]))
                for alias in [a["name"], *a.get("aliases", [])]:
                    db.execute("INSERT INTO crillion_aliases (prompt_id, alias, canonical) VALUES (?, ?, ?)",
                               (p["id"], normalize(alias), canonical))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", default=DEFAULT_DATABASE, help="SQLite file (default: crimson.db)")
    parser.add_argument("--check", action="store_true", help="validate only")
    args = parser.parse_args()

    data = load_pool(PROMPTS_FILE)
    errors = validate_pool(data)
    for e in errors:
        print("ERROR:", e)
    if errors:
        sys.exit(f"{len(errors)} error(s); nothing loaded.")

    prompts = data["prompts"]
    counts = Counter(p["difficulty"] for p in prompts)
    print(f"OK: {len(prompts)} prompts {dict(counts)}, {sum(len(p['answers']) for p in prompts)} answers.")
    # How long until prompts start coming back (each difficulty cycles on its own).
    for difficulty, per_day in DAILY_MIX:
        print(f"  {difficulty}: {counts[difficulty]} prompts at {per_day}/day -> "
              f"repeats begin after ~{counts[difficulty] // per_day} days")
    review = [p["id"] for p in prompts if p.get("needs_review")]
    print(f"  {len(review)} prompts marked needs_review: {', '.join(review)}")
    if args.check:
        return

    with closing(sqlite3.connect(args.db)) as db:
        load_into_db(db, prompts)
    print(f"Loaded into {args.db}.")


if __name__ == "__main__":
    main()
