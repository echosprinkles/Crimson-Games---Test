# Crimson-Games---Test

## Yardle (daily Harvard word game)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python seed_yardle.py            # check data/answers.txt and create tables (add --schedule to assign dates)
python -m pytest -q              # unit tests
flask run                        # then open http://127.0.0.1:5000/yardle/
```

- `yardle.py`: Blueprint (`yardle_bp`) with today(), scoring and routes (`/yardle/`, `/yardle/state`, `/yardle/guess`)
- `data/answers.txt`: **draft** Harvard answer list (review it!); `data/guesses.txt`: valid guesses from [dwyl/english-words](https://github.com/dwyl/english-words) (Unlicense)
- `templates/yardle/`, `static/yardle/`: page, styles, front-end JS
- `app.py` and `templates/layout.html` are **placeholders** until the shared versions exist

## Crillion (daily Harvard rare-answer game)

```bash
python seed_crillion.py          # validate data/crillion_prompts.json and load it into crimson.db
python -m pytest -q              # unit tests
flask run                        # then open http://127.0.0.1:5000/crillion/
```

- `crillion.py`: Blueprint (`crillion_bp`) with answer matching, rarity scoring, daily schedule and routes
  (`/crillion/state`, `/crillion/next`, `/crillion/answer`, `/crillion/results`)
- `data/crillion_prompts.json`: 76 prompts; lists marked `"needs_review": true` still need a human check
- `templates/crillion/`, `static/crillion/`: page, styles, front-end JS
- Re-run `python seed_crillion.py` after editing the JSON (players' responses are kept)

## Fake News Crimson (real headline or fake?)

```bash
pip install -r requirements.txt   # adds `requests`
python crimson_scraper.py --backfill   # optional first fill (~150 headlines); the app also does this by itself
flask run                              # then open http://127.0.0.1:5020/fakenews/
```

- 5 rounds. Each shows a real headline from thecrimson.com next to a fake one; pick the real one.
  After each pick you see if you were right, plus the real article's photo; if you were right, a button links to the article.
- `crimson_scraper.py`: reads the homepage and section pages, then each new article's `<meta>` tags (title, photo, summary)
  into `fakenews_articles`. While the app runs, a background thread checks the site every `FAKENEWS_POLL_MINUTES`
  (default 10; `0` turns it off) and adds new articles whenever the site changes. `python crimson_scraper.py --watch` does the same on its own.
- Each card shows its section (News, Opinion, Arts, Sports, Magazine), read from the article's `articleSection` data.
  Real headlines are paired with a fake from the same section, so the label never gives the answer away.
  `python crimson_scraper.py --sections` fills in sections for older saved articles (the watcher also does this gradually).
- `data/fakenews_fakes.json`: the made-up headlines, grouped by section (no real people named). Add more any time; they load at startup.
- `fakenews.py`: Blueprint (`/fakenews/`, `/fakenews/state`, `/fakenews/new`, `/fakenews/answer`). Which side is real stays
  on the server until the round is answered. A logged-in player's first game each day goes on the leaderboard (score 0-5).

## Crimnections (four groups of four)

```bash
flask run                              # then open http://127.0.0.1:5020/crimnections/
```

- A new puzzle every midnight (Eastern): 16 Harvard words that split into four groups of four. Four mistakes allowed;
  three right out of four gets a "One away…" hint. A repeated guess doesn't cost a mistake.
- Each group has a difficulty level: Freshman (most obvious), Sophomore, Junior, Senior (sneakiest), each with its own color.
- `schema_crimnections.sql`: the tables **and every puzzle**. It runs at startup, so edits take effect on restart.
  To add a puzzle, copy a block, give it the next id, and keep all 16 words different (the tests check this).
  Puzzles are used in id order from `START_DATE` in `crimnections.py`, then start over.
- `crimnections.py`: Blueprint (`/crimnections/`, `/crimnections/state`, `/crimnections/guess`). The groups stay on the
  server until found; everything is revealed when the game ends.
- Sharing: the results pop-up builds an emoji grid (🟨🟩🟦🟥, one row per guess). On phones it opens the share sheet;
  elsewhere it copies to the clipboard.
- Leaderboard: 1 point per group found, plus 1 per mistake left when you solve it (max 8). Logged-in players only, once a day.
