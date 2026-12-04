from flask import Flask, render_template

app = Flask(__name__)

# The 10 crests in static/crests/ (one per colored tile in the hero)
HOUSES = ["pforzheimer", "harvard", "lowell", "crillionlogo", "quincy",
          "yardlelogo", "currier", "mather", "crimnectionslogo", "fakenewslogo"]

GAMES = [
    {"name": "Yardle", "url": "/yardle", "crest": "yardlelogo.png",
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