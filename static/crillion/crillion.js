/*
 * Crillion front end.
 *
 * The server is in charge: it picks the prompts, keeps the clock, checks
 * answers and scores them. This file only:
 *   1. asks GET /crillion/state where the player is (so a refresh resumes),
 *   2. POSTs /crillion/next to start a prompt (that's when its clock starts),
 *   3. runs the shrinking timer bar and POSTs /crillion/answer,
 *   4. moves the rowing shell, and shows the results and the share text.
 *
 * Text that came from a player (their own rejected answer) is always put on
 * the page with textContent, never innerHTML, so it can't inject HTML.
 */
(function () {
    "use strict";

    const root = document.getElementById("crillion");
    const MAX_SCORE = Number(root.dataset.maxScore);       // 700
    const COUNT = Number(root.dataset.count);               // 7
    const SCREENS = ["cr-start", "cr-play", "cr-between", "cr-results"];
    const URGENT_SECONDS = 5;                               // timer turns darker for the last 5 seconds

    const $ = (id) => document.getElementById(id);
    const input = $("cr-input");

    // Everything the page knows. The server stays the source of truth.
    const state = {
        phase: "loading",   // "start" | "play" | "sending" | "between" | "results"
        slot: 0,            // which prompt (0-6) is current or next
        total: 0,
        history: [],        // [{slot, outcome, tier, points}] for finished prompts
        done: false,
        limit: 25,
        deadline: 0,        // performance.now() time when the current prompt's clock hits 0
        timerId: null,
        busy: false,
        nextReadyAt: 0,     // ignore "Next" until then, so a held-down Enter can't skip a screen
        results: null,
    };

    // ---------- small helpers ----------

    const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    /** Restart a CSS animation class (removing it, forcing a reflow, adding it again). */
    function replay(el, cls) {
        el.classList.remove(cls);
        void el.offsetWidth;
        el.classList.add(cls);
    }

    /** Show one screen; a screen that wasn't already showing slides in. */
    function show(screen) {
        SCREENS.forEach((id) => {
            const el = $(id);
            const wasHidden = el.hidden;
            el.hidden = id !== screen;
            if (id === screen && wasHidden) replay(el, "cr-enter");
        });
    }

    /** Count a number up (or down) to `to` over ~0.7s. Instant if motion is reduced. */
    function animateNumber(el, to, from = Number(el.textContent) || 0) {
        cancelAnimationFrame(el._countId);
        if (REDUCED_MOTION || from === to) {
            el.textContent = to;
            return;
        }
        const start = performance.now();
        const step = (t) => {
            const k = Math.min(1, (t - start) / 700);
            const eased = 1 - Math.pow(1 - k, 3);             // ease-out
            el.textContent = Math.round(from + (to - from) * eased);
            if (k < 1) el._countId = requestAnimationFrame(step);
        };
        el._countId = requestAnimationFrame(step);
    }

    let messageTimer = null;
    function message(text, ms = 2200) {
        const box = $("cr-message");
        box.textContent = text;
        box.classList.add("show");
        clearTimeout(messageTimer);
        if (ms) messageTimer = setTimeout(() => box.classList.remove("show"), ms);
    }

    /** fetch() + JSON in one call. Returns {ok, status, data}. */
    async function api(url, options = {}) {
        try {
            const res = await fetch(url, {
                method: options.method || "GET",
                headers: { "Content-Type": "application/json", Accept: "application/json" },
                body: options.body ? JSON.stringify(options.body) : undefined,
            });
            const data = await res.json().catch(() => ({}));
            return { ok: res.ok, status: res.status, data };
        } catch (err) {
            return { ok: false, status: 0, data: { error: "Network error. Check your connection." } };
        }
    }

    // ---------- the river, score and progress dots ----------

    function updateProgress() {
        animateNumber($("cr-total"), state.total);
        // --progress (0 to 1) moves the shell from Weld Boathouse to the Head of the Charles (see the CSS).
        $("cr-water").style.setProperty("--progress", Math.min(1, state.total / MAX_SCORE));
        const dots = document.querySelectorAll(".cr-dot");
        dots.forEach((dot, i) => {
            const h = state.history.find((x) => x.slot === i);
            dot.className = "cr-dot";
            if (h) dot.classList.add(`tier-${h.tier || "miss"}`);
            else if (i === state.slot && !state.done) dot.classList.add("current");
            dot.title = h ? `Prompt ${i + 1}: ${h.points} points` : `Prompt ${i + 1}`;
        });
    }

    // ---------- loading / resuming ----------

    async function load() {
        const { ok, data } = await api("/crillion/state");
        if (!ok) {
            message(data.error || "Couldn't load Crillion. Try refreshing.", 0);
            return;
        }
        $("cr-date").textContent = data.dateLabel;
        Object.assign(state, { total: data.total, history: data.history, slot: data.slot, done: data.done });
        updateProgress();

        if (data.done) return showResults();
        if (data.current) return startPrompt(data.current);   // a prompt was running: resume its clock
        if (data.slot === 0) {
            state.phase = "start";
            show("cr-start");
            $("cr-start-btn").focus();
        } else {
            showBetween(null);                                  // mid-game refresh between prompts
        }
    }

    // ---------- starting a prompt ----------

    /**
     * Start/Next button. On phones the keyboard only opens if the input is
     * focused DURING the tap, so the prompt card is shown and the input focused
     * right away, synchronously, and THEN the prompt is fetched.
     */
    async function nextPrompt() {
        if (state.busy || performance.now() < state.nextReadyAt) return;
        state.busy = true;
        show("cr-play");
        $("cr-prompt").textContent = "…";
        $("cr-count").textContent = `Prompt ${state.slot + 1} of ${COUNT}`;
        $("cr-difficulty").textContent = "";
        input.value = "";
        input.disabled = false;
        input.focus();

        const { ok, status, data } = await api("/crillion/next", { method: "POST" });
        state.busy = false;
        if (!ok) {
            if (status === 409) return load();                  // already finished (e.g. another tab)
            message(data.error || "Something went wrong.");
            return showBetween(null);
        }
        startPrompt(data);
    }

    /** Show a running prompt and start the timer from the server's secondsLeft. */
    function startPrompt(p) {
        state.phase = "play";
        state.slot = p.slot;
        state.limit = p.timeLimit;
        show("cr-play");
        $("cr-count").textContent = `Prompt ${p.slot + 1} of ${COUNT}`;
        $("cr-difficulty").textContent = p.difficulty;
        $("cr-difficulty").className = `cr-chip ${p.difficulty}`;
        $("cr-prompt").textContent = p.text;
        replay($("cr-prompt"), "cr-enter");        // the new prompt slides in
        input.disabled = false;
        input.focus();
        updateProgress();
        // The clock really lives on the server. This bar just shows it. secondsLeft
        // already accounts for any time that passed before a refresh.
        state.deadline = performance.now() + p.secondsLeft * 1000;
        cancelAnimationFrame(state.timerId);
        tick();
    }

    /** Redraws the timer about 60 times a second; when it reaches 0 the prompt is submitted empty. */
    function tick() {
        const left = Math.max(0, state.deadline - performance.now()) / 1000;
        $("cr-timer-bar").style.transform = `scaleX(${left / state.limit})`;
        $("cr-seconds").textContent = Math.ceil(left);
        $("cr-timer").classList.toggle("urgent", left <= URGENT_SECONDS);
        if (left <= 0) {
            submitAnswer(true);   // out of time: whatever was typed but not entered doesn't count
            return;
        }
        state.timerId = requestAnimationFrame(tick);
    }

    // ---------- answering ----------

    async function submitAnswer(timedOut) {
        if (state.phase !== "play" || state.busy) return;
        const text = timedOut ? "" : input.value.trim();
        if (!timedOut && !text) {                // Enter on an empty box: nudge, keep the clock running
            input.classList.remove("shake");
            void input.offsetWidth;
            input.classList.add("shake");
            return;
        }
        state.phase = "sending";
        state.busy = true;
        cancelAnimationFrame(state.timerId);
        input.disabled = true;

        const { ok, data } = await api("/crillion/answer", { method: "POST", body: { slot: state.slot, answer: text } });
        state.busy = false;
        if (!ok) {
            message(data.error || "Something went wrong.");
            return load();                       // resync with the server's view
        }
        state.total = data.total;
        state.done = data.done;
        state.history.push({ slot: data.slot, outcome: data.outcome, tier: data.tier, points: data.points });
        state.slot = data.slot + 1;
        updateProgress();
        showBetween(data);
    }

    /** The screen between prompts: how the last answer scored, then "Next" (or "See results"). */
    function showBetween(result) {
        state.phase = "between";
        const card = $("cr-between");
        card.className = "cr-card cr-between";
        if (result) {
            card.classList.add(`tier-${result.tier || "miss"}`);
            $("cr-feedback-emoji").textContent = result.emoji;
            if (result.outcome === "accepted") {
                $("cr-feedback-title").textContent = result.display;
                $("cr-feedback-detail").textContent = `${result.tierName} · +${result.points}`;
            } else if (result.outcome === "rejected") {
                $("cr-feedback-title").textContent = result.message;   // "Not on our list."
                $("cr-feedback-detail").textContent = "0 points";
            } else {
                $("cr-feedback-title").textContent = result.message;   // "Time's up!"
                $("cr-feedback-detail").textContent = "0 points";
            }
        } else {
            $("cr-feedback-emoji").textContent = "🚣";
            $("cr-feedback-title").textContent = "Ready for the next stroke?";
            $("cr-feedback-detail").textContent =
                `Prompt ${state.slot + 1} of ${COUNT} is next. Its clock starts when you press the button.`;
        }
        replay($("cr-feedback-emoji"), "cr-pop");
        $("cr-next-btn").textContent = state.done ? "See results" : "Next prompt";
        show("cr-between");
        state.nextReadyAt = performance.now() + 400;
        $("cr-next-btn").focus();                // so Enter presses it
    }

    // ---------- results + share ----------

    async function showResults() {
        const { ok, data } = await api("/crillion/results");
        if (!ok) {
            message(data.error || "Couldn't load results.");
            return;
        }
        state.phase = "results";
        state.results = data;
        state.done = true;
        state.total = data.total;
        state.slot = COUNT;
        state.history = data.items.map((i) => ({ slot: i.slot, outcome: i.outcome, tier: i.tier, points: i.points }));
        updateProgress();

        animateNumber($("cr-final-total"), data.total, 0);
        const pct = Math.round((100 * data.total) / data.maxScore);
        $("cr-final-line").textContent = `You rowed ${pct}% of the way from Weld Boathouse to the Head of the Charles.`;

        const list = $("cr-result-list");
        list.replaceChildren(...data.items.map((item, i) => resultItem(item, i)));
        $("cr-share-text").hidden = true;
        show("cr-results");
    }

    /** One <li> on the results screen, built with textContent only. Rows rise in one by one. */
    function resultItem(item, i = 0) {
        const li = document.createElement("li");
        li.className = `cr-result tier-${item.tier || "miss"}`;
        li.style.animationDelay = `${i * 70}ms`;

        const head = document.createElement("div");
        head.className = "cr-result-head";
        const emoji = document.createElement("span");
        emoji.className = "cr-badge";                    // tier badge pops in after its row
        emoji.style.animationDelay = `${200 + i * 70}ms`;
        emoji.textContent = item.emoji;
        const prompt = document.createElement("span");
        prompt.className = "cr-result-prompt";
        prompt.textContent = item.text;
        const pts = document.createElement("span");
        pts.className = "cr-result-points";
        pts.textContent = `+${item.points}`;
        head.append(emoji, prompt, pts);

        const answer = document.createElement("p");
        answer.className = "cr-result-answer";
        if (item.outcome === "accepted") {
            const strong = document.createElement("strong");
            strong.textContent = item.display;
            answer.append("Your answer: ", strong, ` · ${item.tierName}`);
        } else if (item.outcome === "rejected") {
            answer.textContent = `Your answer: “${item.yourText}” (not on our list)`;
        } else {
            answer.textContent = "No answer in time";
        }

        const top = document.createElement("p");
        top.className = "cr-result-top";
        top.textContent = item.top3.length
            ? "Most common so far: " + item.top3.map((t) => `${t.display} ${t.pct}%`).join(" · ")
            : "Nobody has given an accepted answer to this one yet.";

        li.append(head, answer, top);
        return li;
    }

    /**
     * The share text, with no answers in it:
     *   Crillion Dec 3 — 410/700
     *   ⬜🟨🟧🟥💎❌⬜
     */
    function buildShareText() {
        const r = state.results;
        return `Crillion ${r.dateLabel} — ${r.total}/${r.maxScore}\n${r.items.map((i) => i.emoji).join("")}`;
    }

    async function share() {
        const text = buildShareText();
        try {
            await navigator.clipboard.writeText(text);   // needs https or localhost
            message("Copied!");
        } catch (err) {
            const box = $("cr-share-text");               // fallback: let them copy it by hand
            box.value = text;
            box.hidden = false;
            box.select();
            message("Couldn't copy. Select the text below.");
        }
    }

    // ---------- wiring ----------

    $("cr-start-btn").addEventListener("click", nextPrompt);
    $("cr-next-btn").addEventListener("click", () => (state.done ? showResults() : nextPrompt()));
    $("cr-form").addEventListener("submit", (e) => {
        e.preventDefault();                               // no page reload
        submitAnswer(false);
    });
    $("cr-share").addEventListener("click", share);

    load();
})();
