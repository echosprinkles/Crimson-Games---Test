"""Unit tests for Fake News Crimson and the Crimson scraper.  Run:  python -m pytest -q

No test touches the network: the scraper tests use a fake HTTP session.
"""

import os
import random
import sqlite3
import sys
from contextlib import closing

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import crimson_scraper  # noqa: E402
import fakenews  # noqa: E402
from app import app as flask_app  # noqa: E402
from db import init_db  # noqa: E402

ARTICLE_HTML = """<html><head>
<meta property="og:title" content="Top HKS Fundraiser Will Depart | The Harvard Crimson"/>
<meta property="twitter:title" content="Top HKS Fundraiser Will Depart"/>
<meta property="og:description" content="The Kennedy School&#39;s top fundraiser is leaving."/>
<meta property="og:image" content="https://thumbnails.thecrimson.com/photos/x.jpg"/>
<script type="application/ld+json">{"@type":"NewsArticle","articleSection":"Opinion"}</script>
</head><body>
<a href="/article/2026/11/30/other-story/">Related</a>
<a href="https://www.thecrimson.com/article/2026/11/29/third-story/?utm=x#top">Related</a>
<a href="https://example.com/article/2026/1/1/not-crimson/">Elsewhere</a>
</body></html>"""


# ---------------------------------------------------------------- parsing

@pytest.mark.parametrize("href, expected", [
    ("/article/2026/12/1/hks-departure/", "https://www.thecrimson.com/article/2026/12/1/hks-departure/"),
    ("/article/2026/12/01/hks-departure", "https://www.thecrimson.com/article/2026/12/1/hks-departure/"),
    ("https://www.thecrimson.com/article/2026/12/1/x/?a=1#b", "https://www.thecrimson.com/article/2026/12/1/x/"),
    ("https://thecrimson.com/article/2026/12/1/x/", "https://www.thecrimson.com/article/2026/12/1/x/"),
    ("/section/news/", None),
    ("/writer/123/someone/", None),
    ("https://example.com/article/2026/12/1/x/", None),
    ("", None),
])
def test_canonical_article_url(href, expected):
    assert crimson_scraper.canonical_article_url(href) == expected


def test_parse_article_reads_meta_tags():
    url = "https://www.thecrimson.com/article/2026/12/1/hks-departure/"
    a = crimson_scraper.parse_article(ARTICLE_HTML, url)
    assert a == {"url": url, "title": "Top HKS Fundraiser Will Depart", "section": "Opinion",
                 "image_url": "https://thumbnails.thecrimson.com/photos/x.jpg",
                 "description": "The Kennedy School's top fundraiser is leaving.",
                 "published": "2026-12-01"}


def test_parse_article_falls_back_to_og_title_and_strips_suffix():
    html = '<meta property="og:title" content="Big News &amp; More | The Harvard Crimson">'
    a = crimson_scraper.parse_article(html, "https://www.thecrimson.com/article/2026/1/5/x/")
    assert a["title"] == "Big News & More" and a["image_url"] is None and a["published"] == "2026-01-05"


@pytest.mark.parametrize("value, expected", [
    ("Opinion", "Opinion"), ("Sports", "Sports"), ("FM", "Magazine"), ("Magazine", "Magazine"),
    ("news", "News"), ("Fifteen Minutes", "Magazine"), ("science", "Science"),
])
def test_parse_section(value, expected):
    assert crimson_scraper.parse_section(f'{{"articleSection": "{value}"}}') == expected


def test_parse_section_missing():
    assert crimson_scraper.parse_section("<html></html>") is None


def test_parse_article_without_title_is_skipped():
    assert crimson_scraper.parse_article("<html></html>", "https://www.thecrimson.com/article/2026/1/5/x/") is None


def test_article_links_are_unique_and_crimson_only():
    assert crimson_scraper.article_links(ARTICLE_HTML) == [
        "https://www.thecrimson.com/article/2026/11/30/other-story/",
        "https://www.thecrimson.com/article/2026/11/29/third-story/",
    ]


# ---------------------------------------------------------------- update() with a fake website

class FakeResponse:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


class FakeSite:
    """Pretends to be thecrimson.com: listing pages link to articles; articles have meta tags."""

    def __init__(self, slugs):
        self.slugs = list(slugs)
        self.fetched = []

    def page(self, slug):
        return (f'<meta property="twitter:title" content="Headline {slug}">'
                f'<meta property="og:image" content="https://thumbnails.thecrimson.com/{slug}.jpg">')

    def get(self, url, timeout=None):
        self.fetched.append(url)
        path = url.replace(crimson_scraper.SITE, "")
        if path in crimson_scraper.LISTING_PAGES:
            return FakeResponse("".join(f'<a href="/article/2026/12/1/{s}/">x</a>' for s in self.slugs))
        return FakeResponse(self.page(path.split("/")[-2]))


@pytest.fixture
def scraper_db(tmp_path, monkeypatch):
    monkeypatch.setattr(crimson_scraper, "PAUSE", 0)
    path = str(tmp_path / "scrape.db")
    with sqlite3.connect(path) as db, open(os.path.join(ROOT, "schema_fakenews.sql")) as f:
        db.executescript(f.read())
    return path


def titles(path):
    with closing(sqlite3.connect(path)) as db:
        return sorted(r[0] for r in db.execute("SELECT title FROM fakenews_articles"))


def test_update_adds_new_articles_once(scraper_db):
    site = FakeSite(["a", "b"])
    assert crimson_scraper.update(scraper_db, session=site) == 2
    assert titles(scraper_db) == ["Headline a", "Headline b"]

    # The site is updated with one new story: only that one is fetched and added.
    site.slugs.insert(0, "c")
    site.fetched.clear()
    assert crimson_scraper.update(scraper_db, session=site) == 1
    assert titles(scraper_db) == ["Headline a", "Headline b", "Headline c"]
    article_fetches = [u for u in site.fetched if "/article/" in u]
    assert article_fetches == ["https://www.thecrimson.com/article/2026/12/1/c/"]


def test_update_survives_a_broken_page(scraper_db):
    site = FakeSite(["ok", "broken"])
    real_get = site.get

    def flaky(url, timeout=None):
        if "broken" in url:
            raise crimson_scraper.requests.ConnectionError("down")
        return real_get(url, timeout)

    site.get = flaky
    assert crimson_scraper.update(scraper_db, session=site) == 1
    assert titles(scraper_db) == ["Headline ok"]


def test_watch_adds_articles_when_the_site_changes(scraper_db, monkeypatch):
    monkeypatch.setattr(crimson_scraper, "MIN_ARTICLES", 0)
    site = FakeSite(["a"])
    monkeypatch.setattr(crimson_scraper, "_new_session", lambda: site)

    class StopAfter:
        """A stop event that lets the loop run `n` times."""
        def __init__(self, n, between=None):
            self.n, self.between = n, between

        def is_set(self):
            return self.n <= 0

        def wait(self, seconds):
            self.n -= 1
            if self.between:
                self.between()

    crimson_scraper.watch(scraper_db, minutes=1, stop=StopAfter(2, between=lambda: site.slugs.append("b")))
    assert titles(scraper_db) == ["Headline a", "Headline b"]


# ---------------------------------------------------------------- the game

@pytest.fixture
def client(tmp_path):
    flask_app.config.update(TESTING=True, DATABASE=str(tmp_path / "test.db"))
    init_db(flask_app)
    fakenews.load_fakes(flask_app.config["DATABASE"])
    with closing(sqlite3.connect(flask_app.config["DATABASE"])) as db, db:
        for i in range(12):
            db.execute("INSERT INTO fakenews_articles (url, title, section, image_url, published) "
                       "VALUES (?, ?, ?, ?, ?)",
                       (f"https://www.thecrimson.com/article/2026/12/1/s{i}/", f"Real Headline {i}",
                        ["Opinion", "Sports", "Arts"][i % 3], f"https://thumbnails.thecrimson.com/{i}.jpg",
                        "2026-12-01"))
        # An article with no photo is never used.
        db.execute("INSERT INTO fakenews_articles (url, title) VALUES ('https://www.thecrimson.com/article/2026/1/1/n/', "
                   "'No Photo Headline')")
    with flask_app.test_client() as c:
        yield c


def real_sides(client):
    """Peek at the database for the current game's answers (the browser can't)."""
    with client.session_transaction() as s:
        game_id = s["fakenews_game"]
    with closing(sqlite3.connect(flask_app.config["DATABASE"])) as db:
        return [r[0] for r in db.execute("SELECT real_side FROM fakenews_rounds WHERE game_id = ? ORDER BY round",
                                         (game_id,))]


def test_page_loads(client):
    r = client.get("/fakenews/")
    assert r.status_code == 200 and b"Fake News Crimson" in r.data


def test_no_game_until_started(client):
    assert client.get("/fakenews/state").get_json() == {"game": None}


def test_new_game_has_five_pairs_and_hides_answers(client):
    game = client.post("/fakenews/new").get_json()["game"]
    assert game["rounds"] == 5 and len(game["headlines"]) == 5
    assert game["answered"] == [] and game["current"] == 0 and game["score"] == 0
    for pair in game["headlines"]:
        assert sum(h.startswith("Real Headline") for h in pair) == 1   # exactly one real
        assert "No Photo Headline" not in pair
    # Every card has a section label, and both cards in a round share it (real and fake are paired by section).
    for pair in game["sections"]:
        assert pair[0] == pair[1] and pair[0] in {"Opinion", "Sports", "Arts"}
    body = client.get("/fakenews/state").get_data(as_text=True)
    assert "realSide" not in body and "thumbnails" not in body and "/article/" not in body


def test_correct_and_wrong_answers(client):
    client.post("/fakenews/new")
    sides = real_sides(client)

    right = client.post("/fakenews/answer", json={"round": 0, "choice": sides[0]}).get_json()
    assert right["result"]["correct"] is True and right["score"] == 1
    assert right["result"]["article"]["url"].startswith("https://www.thecrimson.com/article/")
    assert right["result"]["article"]["image"].startswith("https://thumbnails.thecrimson.com/")
    assert right["result"]["article"]["section"] in {"Opinion", "Sports", "Arts"}

    wrong = client.post("/fakenews/answer", json={"round": 1, "choice": 1 - sides[1]}).get_json()
    assert wrong["result"]["correct"] is False and wrong["score"] == 1
    assert wrong["result"]["realSide"] == sides[1]


def test_rounds_must_be_answered_in_order_and_once(client):
    client.post("/fakenews/new")
    assert client.post("/fakenews/answer", json={"round": 1, "choice": 0}).status_code == 409
    assert client.post("/fakenews/answer", json={"round": 0, "choice": 0}).status_code == 200
    assert client.post("/fakenews/answer", json={"round": 0, "choice": 1}).status_code == 409


@pytest.mark.parametrize("body", [{}, {"round": 0}, {"round": 0, "choice": 2}, {"round": "0", "choice": 0},
                                  {"round": 0, "choice": True}, None])
def test_bad_answers_rejected(client, body):
    client.post("/fakenews/new")
    r = client.post("/fakenews/answer", json=body) if body is not None else \
        client.post("/fakenews/answer", data="nope")
    assert r.status_code == 400


def test_answer_without_game(client):
    assert client.post("/fakenews/answer", json={"round": 0, "choice": 0}).status_code == 409


def test_full_game_and_refresh(client):
    client.post("/fakenews/new")
    sides = real_sides(client)
    for i in range(3):
        client.post("/fakenews/answer", json={"round": i, "choice": sides[i]})
    st = client.get("/fakenews/state").get_json()["game"]   # a refresh mid-game
    assert st["current"] == 3 and st["score"] == 3 and len(st["answered"]) == 3 and not st["done"]
    for i in range(3, 5):
        last = client.post("/fakenews/answer", json={"round": i, "choice": 1 - sides[i]}).get_json()
    assert last["done"] is True and last["score"] == 3


def register(client, name="newsie"):
    client.post("/register", data={"username": name, "email": f"{name}@example.com",
                                    "password": "longpassword", "confirm": "longpassword"})


def play_game(client, correct):
    client.post("/fakenews/new")
    sides = real_sides(client)
    for i in range(5):
        client.post("/fakenews/answer", json={"round": i, "choice": sides[i] if i < correct else 1 - sides[i]})


def test_first_game_each_day_goes_on_the_leaderboard(client):
    register(client)
    play_game(client, correct=4)
    play_game(client, correct=5)   # a replay the same day doesn't replace it
    with closing(sqlite3.connect(flask_app.config["DATABASE"])) as db:
        rows = db.execute("SELECT game, result, score FROM plays").fetchall()
    assert rows == [("fakenews", "win", 4)]
    board = client.get("/leaderboard/data").get_json()["fakenews"]
    assert board[0]["username"] == "newsie" and board[0]["score"] == 4


def test_guests_are_not_recorded(client):
    play_game(client, correct=5)
    with closing(sqlite3.connect(flask_app.config["DATABASE"])) as db:
        assert db.execute("SELECT COUNT(*) FROM plays").fetchone()[0] == 0


def test_not_enough_headlines(tmp_path):
    flask_app.config.update(TESTING=True, DATABASE=str(tmp_path / "empty.db"))
    init_db(flask_app)
    with flask_app.test_client() as c:
        assert c.post("/fakenews/new").status_code == 503


def test_pick_rounds_avoids_recent_headlines_and_matching_fakes(tmp_path):
    path = str(tmp_path / "p.db")
    crimson_scraper.migrate(path)
    with sqlite3.connect(path) as db:
        for i in range(10):
            db.execute("INSERT INTO fakenews_articles (url, title, image_url) VALUES (?, ?, 'https://x/y.jpg')",
                       (f"u{i}", f"Real {i}"))
            db.execute("INSERT INTO fakenews_fakes (title) VALUES (?)", (f"Fake {i}",))
        db.execute("INSERT INTO fakenews_fakes (title) VALUES ('real 0!')")   # same as a real headline
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        for seed in range(30):
            rounds = fakenews.pick_rounds(db, avoid_articles={1, 2, 3, 4, 5}, rng=random.Random(seed))
            assert {a for a, _, _ in rounds} == {6, 7, 8, 9, 10}
            assert 11 not in {f for _, f, _ in rounds}
            assert {s for _, _, s in rounds} <= {0, 1}


def test_pick_rounds_pairs_fakes_from_the_same_section(tmp_path):
    path = str(tmp_path / "s.db")
    crimson_scraper.migrate(path)
    with sqlite3.connect(path) as db:
        for i, section in enumerate(["Opinion", "Sports", "Arts", None, "Opinion"]):
            db.execute("INSERT INTO fakenews_articles (url, title, section, image_url) VALUES (?, ?, ?, 'https://x/y.jpg')",
                       (f"u{i}", f"Real {i}", section))
        for section in ["Opinion", "Opinion", "Sports", "Arts", "News", "Magazine", "Magazine"]:
            db.execute("INSERT INTO fakenews_fakes (title, section) VALUES (?, ?)", (f"Fake {section} {random.random()}", section))
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        sec = lambda table, i: db.execute(f"SELECT section FROM {table} WHERE id = ?", (i,)).fetchone()[0] or "News"
        for seed in range(20):
            rounds = fakenews.pick_rounds(db, rng=random.Random(seed))
            assert len({f for _, f, _ in rounds}) == 5                     # no fake twice in a game
            for a, f, _ in rounds:
                assert sec("fakenews_articles", a) == sec("fakenews_fakes", f)


def test_old_database_gets_section_columns(tmp_path):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE fakenews_articles (id INTEGER PRIMARY KEY, url TEXT UNIQUE, title TEXT, "
                   "image_url TEXT, description TEXT, published TEXT, added_at TEXT)")
        db.execute("CREATE TABLE fakenews_fakes (id INTEGER PRIMARY KEY, title TEXT UNIQUE)")
        db.execute("INSERT INTO fakenews_fakes (title) VALUES ('Old Fake')")
    fakenews.load_fakes(path)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM fakenews_fakes WHERE section IS NOT NULL").fetchone()[0] >= 100
        assert db.execute("SELECT section FROM fakenews_fakes WHERE title = 'Old Fake'").fetchone()[0] is None


def test_fake_headlines_file_is_clean():
    fakes = fakenews.read_fakes()
    assert len(fakes) >= 100
    assert len({fakenews._key(t) for t, _ in fakes}) == len(fakes)   # no duplicates
    sections = {s for _, s in fakes}
    assert {"News", "Opinion", "Arts", "Sports", "Magazine"} <= sections
