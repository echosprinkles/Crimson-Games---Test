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
