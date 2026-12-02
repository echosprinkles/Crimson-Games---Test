"""
Check Yardle's answer list and (optionally) load it into the database.

    python seed_yardle.py              # check data/answers.txt, create the tables
    python seed_yardle.py --schedule   # ...and give each answer a date in yardle_answers
    python seed_yardle.py --db other.db

Warnings are printed for any answer that isn't exactly 5 letters A-Z, and for
duplicates. Those lines are skipped (yardle.py skips them too).

--schedule assigns the answers to dates starting at START_DATE, in file order.
Dates that already have a row are left alone (INSERT OR IGNORE), so you can
hand-pick a word for a special day, e.g. the day of The Game (example date):
    sqlite3 crimson.db "INSERT INTO yardle_answers VALUES ('2027-11-20', 'YALIE')"
"""

import argparse
import os
import sqlite3
import sys
from contextlib import closing
from datetime import timedelta

from yardle import DATA_DIR, DEFAULT_DATABASE, START_DATE, VALID_WORDS, WORD_PATTERN, GUESSES

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def check_answers(path):
    """Return (good_answers, warning_count) for the answer file, printing a warning for each problem."""
    good, seen, warnings = [], {}, 0
    with open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            word = line.strip().upper()
            if not word or word.startswith("#"):
                continue
            if not WORD_PATTERN.match(word):
                print(f"WARNING line {lineno}: {line.strip()!r} is not exactly 5 letters A-Z; skipped")
                warnings += 1
            elif word in seen:
                print(f"WARNING line {lineno}: {word} is a duplicate of line {seen[word]}; skipped")
                warnings += 1
            else:
                seen[word] = lineno
                good.append(word)
    return good, warnings


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", default=DEFAULT_DATABASE, help="SQLite file (default: crimson.db)")
    parser.add_argument("--schedule", action="store_true", help="assign answers to dates in yardle_answers")
    args = parser.parse_args()

    answers, warnings = check_answers(os.path.join(DATA_DIR, "answers.txt"))
    print(f"{len(answers)} valid answers, {warnings} warning(s).")
    if not GUESSES:
        print("WARNING: data/guesses.txt is missing or empty; only answers will be accepted as guesses.")
    if not answers:
        sys.exit("No valid answers; nothing to do.")

    with closing(sqlite3.connect(args.db)) as db:
        with open(os.path.join(BASE_DIR, "schema_yardle.sql"), encoding="utf-8") as f:
            db.executescript(f.read())
        if args.schedule:
            with db:
                for i, word in enumerate(answers):
                    db.execute(
                        "INSERT OR IGNORE INTO yardle_answers (date, word) VALUES (?, ?)",
                        ((START_DATE + timedelta(days=i)).isoformat(), word),
                    )
            last = START_DATE + timedelta(days=len(answers) - 1)
            print(f"Scheduled answers for {START_DATE} through {last} (existing dates kept).")
        db.commit()
    print(f"Tables ready in {args.db}. {len(VALID_WORDS)} valid guesses loaded.")


if __name__ == "__main__":
    main()
