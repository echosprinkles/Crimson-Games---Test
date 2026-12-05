/*
 * Crimnections front end.
 * The server (crimnections.py) holds the groups. This script draws the board,
 * sends each guess of four words to /crimnections/guess and animates what
 * comes back. Groups only arrive once they're found, or when the game ends.
 */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const grid = $("cx-grid");
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const wait = (ms) => new Promise((r) => setTimeout(r, reduceMotion ? 0 : ms));

  let state = null;            // the latest JSON from the server
  let order = [];              // remaining words, in the order shown (Shuffle changes it)
  const selected = new Set();  // words currently picked (max 4)
  let busy = false;
  let countdownTimer = null;

  const WRONG = ["Not quite.", "No connection there.", "Back to the stacks.", "Close the book on that one."];
  const RESULTS = {
    0: ["Summa Cum Laude", "A perfect run: not a single mistake."],
    1: ["Magna Cum Laude", "Just one slip. Very nicely done."],
    2: ["Cum Laude", "You found every group."],
    3: ["You Graduated!", "That was close, but every group is found."],
  };
  const pick = (list) => list[Math.floor(Math.random() * list.length)];

  // ---------- Talking to the server ----------

  async function api(path, body) {
    const opts = body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    };
    const resp = await fetch("/crimnections/" + path, opts);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data.error || "Something went wrong. Please try again.");
      err.data = data;
      throw err;
    }
    return data;
  }

  // ---------- Small UI pieces ----------

  let toastTimer = null;
  function toast(msg, ms = 1800) {
    const el = $("cx-toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), ms);
  }

  function levelName(level) {
    const l = state.levels.find((x) => x.level === level);
    return l ? l.name : "";
  }

  /** Let long words wrap after a hyphen and shrink to fit. */
  function sizeClass(word) {
    const longest = Math.max(...word.split(/[\s-]/).map((p) => p.length));
    if (longest >= 12) return " xs";
    if (longest >= 9 || word.length >= 13) return " sm";
    return "";
  }

  function groupBanner(group, extraClass) {
    const div = document.createElement("div");
    div.className = `cx-group lvl-${group.level}${extraClass ? " " + extraClass : ""}`;
    const tag = document.createElement("span");
    tag.className = "cx-group-level";
    tag.textContent = levelName(group.level);
    const cat = document.createElement("strong");
    cat.className = "cx-group-cat";
    cat.textContent = group.category;
    const words = document.createElement("span");
    words.className = "cx-group-words";
    words.textContent = group.words.join(" · ");
    div.append(tag, cat, words);
    div.setAttribute("aria-label", `${levelName(group.level)} group: ${group.category}: ${group.words.join(", ")}`);
    return div;
  }

  // ---------- Drawing ----------

  /** Rebuild the tiles. Tiles that stay on the board glide to their new spot (FLIP). */
  function renderGrid() {
    const before = new Map();
    grid.querySelectorAll(".cx-tile").forEach((t) => before.set(t.dataset.word, t.getBoundingClientRect()));

    grid.replaceChildren();
    order.forEach((word) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cx-tile" + sizeClass(word) + (selected.has(word) ? " picked" : "");
      btn.dataset.word = word;
      btn.setAttribute("aria-pressed", selected.has(word));
      btn.textContent = word.replace(/-/g, "-​");   // allow a line break after a hyphen
      btn.disabled = state.status !== "playing";
      btn.addEventListener("click", () => toggle(word));
      grid.append(btn);
    });

    if (reduceMotion) return;
    grid.querySelectorAll(".cx-tile").forEach((t) => {
      const old = before.get(t.dataset.word);
      if (!old) return;
      const now = t.getBoundingClientRect();
      const dx = old.left - now.left, dy = old.top - now.top;
      if (!dx && !dy) return;
      t.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }],
        { duration: 420, easing: "cubic-bezier(.2,.8,.2,1)" });
    });
  }

  function renderSolved(newLevel) {
    const box = $("cx-solved");
    box.replaceChildren(...state.solved.map((g) => groupBanner(g, g.level === newLevel ? "cx-new" : "")));
  }

  function renderDots() {
    const left = state.maxMistakes - state.mistakes;
    const dots = $("cx-dots");
    dots.querySelectorAll("i").forEach((dot, i) => {
      const gone = i >= left;
      if (gone && !dot.classList.contains("gone") && !reduceMotion) dot.classList.add("pop");
      dot.classList.toggle("gone", gone);
    });
    dots.setAttribute("aria-label", `${left} mistake${left === 1 ? "" : "s"} left`);
  }

  function renderControls() {
    const playing = state.status === "playing";
    $("cx-controls").hidden = !playing;
    $("cx-mistakes").hidden = !playing;
    $("cx-after").hidden = playing;
    $("cx-submit").disabled = busy || selected.size !== 4;
    $("cx-deselect").disabled = busy || selected.size === 0;
    $("cx-shuffle").disabled = busy;
  }

  function render(newLevel) {
    $("cx-number").textContent = `No. ${state.puzzle}`;
    $("cx-title").textContent = state.title;
    $("cx-loading").hidden = true;
    renderSolved(newLevel);
    renderGrid();
    renderDots();
    renderControls();
  }

  // ---------- Playing ----------

  function toggle(word) {
    if (busy || state.status !== "playing") return;
    if (selected.has(word)) selected.delete(word);
    else if (selected.size < 4) selected.add(word);
    else { toast("Four at a time!"); return; }
    grid.querySelectorAll(".cx-tile").forEach((t) => {
      const on = selected.has(t.dataset.word);
      t.classList.toggle("picked", on);
      t.setAttribute("aria-pressed", on);
    });
    renderControls();
  }

  function shuffle() {
    for (let i = order.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [order[i], order[j]] = [order[j], order[i]];
    }
    renderGrid();
  }

  function tilesFor(words) {
    return words.map((w) => grid.querySelector(`.cx-tile[data-word="${CSS.escape(w)}"]`)).filter(Boolean);
  }

  async function submit() {
    if (busy || selected.size !== 4 || state.status !== "playing") return;
    busy = true;
    renderControls();
    const words = order.filter((w) => selected.has(w));   // board order, for a tidy hop
    const tiles = tilesFor(words);

    // Little hop, one tile after another, while we wait for the verdict.
    tiles.forEach((t, i) => { t.style.animationDelay = i * 70 + "ms"; t.classList.add("hop"); });
    let data;
    try {
      [data] = await Promise.all([api("guess", { words, puzzle: state.puzzle }), wait(4 * 70 + 260)]);
    } catch (err) {
      tiles.forEach((t) => t.classList.remove("hop"));
      busy = false;
      renderControls();
      if (err.data && err.data.stale) { toast(err.message); setTimeout(() => location.reload(), 1500); }
      else toast(err.message);
      return;
    }
    tiles.forEach((t) => { t.classList.remove("hop"); t.style.animationDelay = ""; });

    const { result } = data;
    if (result.correct) {
      tiles.forEach((t) => t.classList.add("leaving", `lvl-${result.level}`));
      await wait(320);
      selected.clear();
      applyState(data.state, result.level);
      if (state.status === "playing") toast(pick(["Crimnection!", "Nicely spotted.", "Veritas!", "That's a group."]), 1200);
    } else {
      tiles.forEach((t) => t.classList.add("shake"));
      toast(result.oneAway ? "One away…" : pick(WRONG));
      await wait(450);
      tiles.forEach((t) => t.classList.remove("shake"));
      applyState(data.state);
    }
    busy = false;
    renderControls();
    if (state.status !== "playing") finish();
  }

  /** Take a new state from the server, keeping the player's own tile order. */
  function applyState(next, newLevel) {
    state = next;
    const remaining = new Set(state.remaining);
    order = order.filter((w) => remaining.has(w));
    state.remaining.forEach((w) => { if (!order.includes(w)) order.push(w); });
    for (const w of [...selected]) if (!remaining.has(w)) selected.delete(w);
    render(newLevel);
  }

  /** Game over: reveal any missed groups one at a time, then the results. */
  async function finish(instant) {
    if (state.status === "lost") {
      const box = $("cx-solved");
      for (const g of state.missed) {
        if (!instant) await wait(650);
        box.append(groupBanner(g, "cx-missed" + (instant ? "" : " cx-new")));
        order = order.filter((w) => !g.words.includes(w));
        renderGrid();
      }
    } else if (!instant) {
      confetti(state.mistakes === 0 ? 180 : 110);
    }
    if (!instant) await wait(900);
    showResults();
  }

  // ---------- Results & sharing ----------

  const EMOJI = (level) => (state.levels.find((l) => l.level === level) || {}).emoji || "⬜";

  function headline() {
    if (state.status === "won") return RESULTS[state.mistakes] || RESULTS[3];
    const found = state.solved.length;
    if (found === 3) return ["So Close!", "Three groups down, one to go. It's revealed above."];
    if (found >= 1) return ["Academic Probation", `You found ${found} of 4 groups. The rest are revealed above.`];
    return ["Back to the Stacks", "No groups this time. They're all revealed above. Tomorrow's yours."];
  }

  function shareText() {
    const [title] = headline();
    const rows = state.history.map((row) => row.map(EMOJI).join("")).join("\n");
    return `Crimnections No. ${state.puzzle}\n${title} · ${state.points}/${state.maxPoints}\n${rows}\n`
      + `${location.origin}/crimnections/`;
  }

  function showResults() {
    const [title, text] = headline();
    $("cx-res-kicker").textContent = `Crimnections No. ${state.puzzle} · ${state.title}`;
    $("cx-res-title").textContent = title;
    $("cx-res-text").textContent = text;
    $("cx-res-points").textContent = state.points;
    $("cx-res-max").textContent = state.maxPoints;

    const gridBox = $("cx-res-grid");
    gridBox.replaceChildren(...state.history.map((row, r) => {
      const div = document.createElement("div");
      div.className = "cx-res-row";
      div.style.animationDelay = r * 90 + "ms";
      row.forEach((level) => {
        const sq = document.createElement("span");
        sq.className = `lvl-${level}`;
        div.append(sq);
      });
      return div;
    }));
    $("cx-share-text").hidden = true;
    startCountdown(state.nextIn);
    const dlg = $("cx-results");
    if (!dlg.open) dlg.showModal();
  }

  async function share() {
    const text = shareText();
    // Phones: the system share sheet (Messages, Instagram, ...). Elsewhere: copy.
    const touch = window.matchMedia("(pointer: coarse)").matches;
    if (touch && navigator.share) {
      try { await navigator.share({ text }); return; }
      catch (err) { if (err.name === "AbortError") return; }
    }
    try {
      await navigator.clipboard.writeText(text);
      const btn = $("cx-share");
      btn.textContent = "Copied! Paste it anywhere";
      setTimeout(() => { btn.textContent = "Share results"; }, 2200);
    } catch (err) {
      // No clipboard (e.g. plain http on a non-localhost address): show the text to copy by hand.
      const box = $("cx-share-text");
      box.value = text;
      box.hidden = false;
      box.select();
    }
  }

  function startCountdown(seconds) {
    clearInterval(countdownTimer);
    const end = Date.now() + seconds * 1000;
    const tick = () => {
      const left = Math.max(0, Math.round((end - Date.now()) / 1000));
      const h = Math.floor(left / 3600), m = Math.floor((left % 3600) / 60), s = left % 60;
      $("cx-countdown").textContent = left
        ? [h, m, s].map((n) => String(n).padStart(2, "0")).join(":")
        : "now! Refresh the page.";
      if (!left) clearInterval(countdownTimer);
    };
    tick();
    countdownTimer = setInterval(tick, 1000);
  }

  // ---------- Confetti (crimson, gold and ivy) ----------

  function confetti(count) {
    if (reduceMotion) return;
    const box = $("cx-confetti");
    const colors = ["#a51c30", "#e2b74d", "#7fae6e", "#6f9cc9", "#fbf8f1"];
    for (let i = 0; i < count; i++) {
      const bit = document.createElement("i");
      bit.style.left = Math.random() * 100 + "vw";
      bit.style.background = pick(colors);
      bit.style.setProperty("--dx", (Math.random() * 160 - 80) + "px");
      bit.style.setProperty("--r", (Math.random() * 900 - 450) + "deg");
      bit.style.animationDuration = 1.8 + Math.random() * 1.6 + "s";
      bit.style.animationDelay = Math.random() * 0.5 + "s";
      box.append(bit);
      bit.addEventListener("animationend", () => bit.remove());
    }
  }

  // ---------- Wiring ----------

  $("cx-shuffle").addEventListener("click", shuffle);
  $("cx-deselect").addEventListener("click", () => {
    selected.clear();
    renderGrid();
    renderControls();
  });
  $("cx-submit").addEventListener("click", submit);
  $("cx-share").addEventListener("click", share);
  $("cx-show-results").addEventListener("click", showResults);
  $("cx-help-btn").addEventListener("click", () => $("cx-help").showModal());

  // Click on the dark backdrop closes a dialog.
  document.querySelectorAll(".cx-dialog").forEach((dlg) => {
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
  });

  // Keyboard: Enter submits once four are picked (when focus isn't on a button).
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || /^(BUTTON|A|TEXTAREA|INPUT)$/.test(e.target.tagName)) return;
    if (document.querySelector(".cx-dialog[open]")) return;
    submit();
  });

  api("state").then((data) => {
    state = data;
    order = [...state.remaining];
    render();
    if (state.status !== "playing") {
      finish(true);
    } else if (!localStorage.getItem("cx-seen-help")) {
      localStorage.setItem("cx-seen-help", "1");
      $("cx-help").showModal();
    }
  }).catch(() => {
    $("cx-loading").textContent = "Couldn't load today's puzzle. Try refreshing.";
  });
})();
