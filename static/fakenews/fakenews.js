/*
 * Fake News Crimson front end.
 * The server (fakenews.py) holds the answers; this script only shows headlines,
 * sends the player's pick to /fakenews/answer and shows what comes back.
 */
(function () {
  "use strict";

  const root = document.getElementById("fakenews");
  const ROUNDS = Number(root.dataset.rounds);
  const $ = (id) => document.getElementById(id);
  const screens = { start: $("fn-start"), play: $("fn-play"), results: $("fn-results") };
  const choices = Array.from(root.querySelectorAll(".fn-choice"));
  const dots = Array.from(root.querySelectorAll(".fn-dot"));
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  let game = null;     // {rounds, headlines: [[a, b], ...], answered: [...], current, score, done}
  let busy = false;

  const CHEERS = ["Scoop! You spotted the real story.", "Front-page instincts.", "Fact-checked and verified.",
                  "Stop the presses: you got it.", "A true newshound."];
  const JEERS = ["You fell for the fake.", "That one never ran.", "The rumor mill got you.",
                 "Sources could not confirm your pick.", "Fooled by the fakes."];
  const RANKS = [
    ["Reader of Tabloids", "Time to subscribe to The Crimson."],
    ["Reader of Tabloids", "Skim less, read more."],
    ["Comp", "Every editor started somewhere."],
    ["Staff Writer", "Solid news sense."],
    ["Managing Editor", "One correction away from the top."],
    ["Editor-in-Chief", "A perfect edition. Not a single fake got past you."],
  ];
  const pick = (list) => list[Math.floor(Math.random() * list.length)];

  function show(name) {
    Object.entries(screens).forEach(([key, el]) => { el.hidden = key !== name; });
  }

  function showError(msg) {
    const el = $("fn-error");
    el.textContent = msg || "";
    el.hidden = !msg;
  }

  async function api(path, body) {
    const opts = body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    };
    const resp = await fetch("/fakenews/" + path, opts);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || "Something went wrong. Please try again.");
    return data;
  }

  function formatDate(iso) {
    if (!iso) return "";
    const [y, m, d] = iso.split("-").map(Number);
    return "Published " + new Date(y, m - 1, d).toLocaleDateString(undefined,
      { year: "numeric", month: "long", day: "numeric" });
  }

  function updateProgress() {
    const score = $("fn-score");
    const newScore = String(game ? game.score : 0);
    if (score.textContent !== newScore) {
      score.textContent = newScore;
      score.classList.remove("bump");
      void score.offsetWidth;          // restart the animation
      score.classList.add("bump");
    }
    dots.forEach((dot, i) => {
      const result = game && game.answered[i];
      dot.className = "fn-dot" + (result ? (result.correct ? " right" : " wrong") : "")
        + (game && i === game.current && !game.done ? " now" : "");
    });
  }

  // ---------- Effects ----------

  function confetti(count) {
    if (reduceMotion) return;
    const box = $("fn-confetti");
    const colors = ["#a51c30", "#161412", "#c9a24a", "#fbf8f1", "#1f7a45"];
    for (let i = 0; i < count; i++) {
      const bit = document.createElement("i");
      bit.style.left = Math.random() * 100 + "vw";
      bit.style.background = pick(colors);
      bit.style.setProperty("--dx", (Math.random() * 160 - 80) + "px");
      bit.style.setProperty("--r", (Math.random() * 900 - 450) + "deg");
      bit.style.animationDuration = 1.6 + Math.random() * 1.6 + "s";
      bit.style.animationDelay = Math.random() * 0.4 + "s";
      box.append(bit);
      bit.addEventListener("animationend", () => bit.remove());
    }
  }

  function shake() {
    root.classList.remove("shake");
    void root.offsetWidth;
    root.classList.add("shake");
  }

  // ---------- Rounds ----------

  function showRound(i) {
    const [a, b] = game.headlines[i];
    $("fn-round").textContent = `Round ${i + 1} of ${ROUNDS}`;
    $("fn-h0").textContent = a;
    $("fn-h1").textContent = b;
    (game.sections ? game.sections[i] : ["News", "News"]).forEach((name, side) => {
      const tag = $("fn-s" + side);
      tag.textContent = name;
      tag.dataset.section = name.toLowerCase();
    });
    choices.forEach((btn) => { btn.disabled = false; btn.className = "fn-choice"; });
    root.classList.remove("shake");
    $("fn-reveal").hidden = true;
    show("play");
    updateProgress();
  }

  function showReveal(result) {
    choices.forEach((btn, side) => {
      btn.disabled = true;
      btn.classList.add(side === result.realSide ? "is-real" : "is-fake");
      if (side === result.choice) btn.classList.add("picked");
    });

    const verdict = $("fn-verdict");
    verdict.className = "fn-verdict " + (result.correct ? "right" : "wrong");
    $("fn-verdict-tag").textContent = result.correct ? "Verified" : "Correction";
    $("fn-verdict-text").textContent = result.correct ? pick(CHEERS) : pick(JEERS);
    if (result.correct) confetti(60); else shake();

    const art = result.article;
    const img = $("fn-image");
    img.parentElement.hidden = !art.image;
    if (art.image) { img.src = art.image; img.alt = "Photo from the article: " + art.title; }
    $("fn-real-title").textContent = art.title;
    $("fn-real-section").textContent = art.section || "News";
    $("fn-desc").textContent = art.description || "";
    $("fn-date").textContent = formatDate(art.published);

    // Right or wrong, the player can go read the real article.
    $("fn-read").href = art.url;

    $("fn-next").innerHTML = result.round + 1 >= ROUNDS
      ? 'See your edition <span aria-hidden="true">→</span>'
      : 'Next round <span aria-hidden="true">→</span>';
    $("fn-reveal").hidden = false;
    $("fn-next").focus({ preventScroll: true });
    setTimeout(() => $("fn-reveal").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "nearest" }), 350);
  }

  async function choose(side) {
    if (busy || !game || game.done || screens.play.hidden || choices[side].disabled) return;
    busy = true;
    showError("");
    choices.forEach((btn) => { btn.disabled = true; });
    try {
      const data = await api("answer", { round: game.current, choice: side });
      game.answered.push(data.result);
      game.current += 1;
      game.score = data.score;
      game.done = data.done;
      updateProgress();
      showReveal(data.result);
    } catch (err) {
      showError(err.message);
      choices.forEach((btn) => { btn.disabled = false; });
    } finally {
      busy = false;
    }
  }

  // ---------- Results ----------

  function showResults() {
    const [rank, line] = RANKS[game.score] || RANKS[0];
    $("fn-final-score").textContent = game.score;
    $("fn-final-rank").textContent = rank;
    $("fn-final-line").textContent = line;

    const list = $("fn-summary");
    list.replaceChildren();
    game.answered.forEach((r, i) => {
      const li = document.createElement("li");
      li.className = r.correct ? "right" : "wrong";
      li.style.animationDelay = i * 0.08 + "s";
      const link = document.createElement("a");
      link.href = r.article.url;
      link.target = "_blank";
      link.rel = "noopener";
      if (r.article.image) {
        const img = document.createElement("img");
        img.src = r.article.image;
        img.alt = "";
        img.loading = "lazy";
        img.referrerPolicy = "no-referrer";
        img.addEventListener("error", () => img.remove());
        link.append(img);
      }
      const mark = document.createElement("span");
      mark.className = "fn-mark";
      mark.textContent = `${r.article.section || "News"} · ${r.correct ? "✓ Spotted" : "✗ Missed"}`;
      const title = document.createElement("strong");
      title.textContent = r.article.title;
      link.append(mark, title);
      li.append(link);
      list.append(li);
    });
    show("results");
    updateProgress();
    if (game.score >= 4) confetti(game.score === ROUNDS ? 160 : 80);
    window.scrollTo({ top: root.offsetTop - 20, behavior: reduceMotion ? "auto" : "smooth" });
  }

  function resume() {
    if (game.done) showResults();
    else showRound(game.current);
  }

  async function newGame() {
    if (busy) return;
    busy = true;
    showError("");
    try {
      game = (await api("new", {})).game;
      resume();
    } catch (err) {
      showError(err.message);
    } finally {
      busy = false;
    }
  }

  function next() {
    if (!game) return;
    if (game.done) showResults();
    else showRound(game.current);
    window.scrollTo({ top: root.offsetTop - 20, behavior: reduceMotion ? "auto" : "smooth" });
  }

  // ---------- Wiring ----------

  choices.forEach((btn) => btn.addEventListener("click", () => choose(Number(btn.dataset.choice))));
  $("fn-start-btn").addEventListener("click", newGame);
  $("fn-again").addEventListener("click", newGame);
  $("fn-next").addEventListener("click", next);
  $("fn-image").addEventListener("error", (e) => { e.target.parentElement.hidden = true; });

  // Keyboard: A / B (or 1 / 2) to pick, Enter for the next round.
  document.addEventListener("keydown", (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey || /input|textarea/i.test(e.target.tagName)) return;
    const key = e.key.toLowerCase();
    if (!screens.play.hidden && $("fn-reveal").hidden) {
      if (key === "a" || key === "1") choose(0);
      if (key === "b" || key === "2") choose(1);
    } else if (!screens.play.hidden && key === "enter" && e.target.tagName !== "BUTTON" && e.target.tagName !== "A") {
      next();
    }
  });

  // Pick up a game in progress after a refresh; otherwise show the front page.
  api("state").then((data) => {
    game = data.game;
    if (game && !game.done) resume();
    else { game = null; show("start"); updateProgress(); }
  }).catch(() => show("start"));
})();
