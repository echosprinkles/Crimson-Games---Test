/*
 * Yardle front end.
 *
 * The browser never knows the answer during play. It only:
 *   1. asks GET /yardle/state for the board (so a refresh restores it),
 *   2. collects letters from the on-screen or physical keyboard,
 *   3. POSTs each finished guess to /yardle/guess and draws the colors it gets back.
 * All checking (word list, scoring, game over) happens on the server.
 */
(function () {
    "use strict";

    const WORD_LENGTH = 5;
    const FLIP_STAGGER = 300;   // ms between one tile flipping and the next
    const FLIP_HALF = 250;      // ms until a tile is edge-on, when its color changes
    const EMOJI = { green: "🟩", yellow: "🟨", gray: "⬛" };
    // Key colors only go up: green (3) beats yellow (2) beats gray (1).
    const RANK = { gray: 1, yellow: 2, green: 3 };

    // Everything the page knows about the game.
    const state = {
        puzzle: null,
        maxGuesses: 6,
        guesses: [],          // [{word: "HOUSE", colors: ["gray", "green", ...]}, ...]
        status: "loading",    // "loading" | "playing" | "won" | "lost"
        answer: null,         // filled in only by the server, only after the game ends
        current: "",          // letters typed in the current row so far
        busy: false,          // true while a guess is being sent or animated
    };

    // ---------- DOM lookups ----------
    const $ = (id) => document.getElementById(id);
    const rows = Array.from(document.querySelectorAll(".yardle-row"));
    const tile = (r, c) => rows[r].children[c];
    const keyButton = (letter) => document.querySelector(`.yardle-key[data-key="${letter}"]`);

    // ---------- Messages ----------
    let messageTimer = null;
    function showMessage(text, ms = 1500) {
        const box = $("yardle-message");
        box.textContent = text;
        box.classList.add("show");
        clearTimeout(messageTimer);
        if (ms) {
            messageTimer = setTimeout(() => {
                box.textContent = "";
                box.classList.remove("show");
            }, ms);
        }
    }

    const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

    // ---------- Drawing ----------

    /** Draw the letters typed so far in the current row. */
    function drawCurrentRow() {
        const r = state.guesses.length;
        if (r >= state.maxGuesses) return;
        for (let c = 0; c < WORD_LENGTH; c++) {
            const t = tile(r, c);
            const letter = state.current[c] || "";
            t.textContent = letter;
            t.classList.toggle("filled", letter !== "");
        }
    }

    /** Color one keyboard key, never downgrading it (green > yellow > gray). */
    function colorKey(letter, color) {
        const key = keyButton(letter);
        if (!key) return;
        const old = key.dataset.state;
        if (old && RANK[old] >= RANK[color]) return;
        if (old) key.classList.remove(old);
        key.classList.add(color);
        key.dataset.state = color;
    }

    /** Paint a guessed row with no animation (used to restore the board after a refresh). */
    function paintRow(r, word, colors) {
        for (let c = 0; c < WORD_LENGTH; c++) {
            const t = tile(r, c);
            t.textContent = word[c];
            t.classList.add(colors[c]);
            colorKey(word[c], colors[c]);
        }
    }

    /**
     * Flip a row's tiles one after another. Each tile's color is changed halfway
     * through its flip, when it's edge-on, so the change can't be seen.
     * Resolves when the last tile has finished.
     */
    async function revealRow(r, word, colors) {
        for (let c = 0; c < WORD_LENGTH; c++) {
            const t = tile(r, c);
            setTimeout(() => {
                t.classList.add("flip");
                setTimeout(() => t.classList.add(colors[c]), FLIP_HALF);
            }, c * FLIP_STAGGER);
        }
        await wait((WORD_LENGTH - 1) * FLIP_STAGGER + 2 * FLIP_HALF);
        // Keys update only after the reveal, so they don't give the colors away early.
        for (let c = 0; c < WORD_LENGTH; c++) colorKey(word[c], colors[c]);
    }

    function shakeRow(r) {
        const row = rows[r];
        row.classList.remove("shake");
        void row.offsetWidth;            // force a reflow so the animation can replay
        row.classList.add("shake");
        row.addEventListener("animationend", () => row.classList.remove("shake"), { once: true });
    }

    function bounceRow(r) {
        for (let c = 0; c < WORD_LENGTH; c++) {
            const t = tile(r, c);
            t.style.animationDelay = `${c * 100}ms`;
            t.classList.remove("flip");
            t.classList.add("bounce");
        }
    }

    // ---------- Modal + share ----------

    /**
     * The one end-of-game pop-up, used for both a win and a loss; only the text changes.
     * The answer comes from the server, which sends it only once the game is over.
     */
    function showModal() {
        const won = state.status === "won";
        const n = state.guesses.length;
        $("yardle-modal-title").textContent = won ? "Veritas! You got it." : "So close!";
        $("yardle-modal-text").textContent = won
            ? `You found it in ${n} ${n === 1 ? "guess" : "guesses"}:`
            : "Today's word was";
        $("yardle-modal-answer").textContent = state.answer || "";
        $("yardle-share-text").hidden = true;
        const modal = $("yardle-modal");
        clearTimeout(modalTimer);
        modal.hidden = false;
        // Wait two frames so the browser paints the closed state first; then
        // adding .open fades the backdrop in and scales the card up (see the CSS).
        requestAnimationFrame(() => requestAnimationFrame(() => modal.classList.add("open")));
        $("yardle-results-btn").hidden = false;
        $("yardle-share").focus();
    }

    let modalTimer = null;
    function hideModal() {
        const modal = $("yardle-modal");
        modal.classList.remove("open");                         // fade + scale out...
        clearTimeout(modalTimer);
        modalTimer = setTimeout(() => { modal.hidden = true; }, 220);   // ...then remove it
    }

    /**
     * A short burst of crimson and gold confetti for a win. Only transform and
     * opacity are animated, and it's skipped for people who prefer less motion.
     */
    function confetti() {
        if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
        if (!Element.prototype.animate) return;
        const layer = document.createElement("div");
        layer.className = "yardle-confetti";
        layer.setAttribute("aria-hidden", "true");
        const colors = ["#a51c30", "#7a1424", "#c9a227", "#e0b341", "#ffffff"];
        for (let i = 0; i < 70; i++) {
            const piece = document.createElement("span");
            piece.style.left = `${Math.random() * 100}%`;
            piece.style.background = colors[i % colors.length];
            layer.appendChild(piece);
            const drift = (Math.random() - 0.5) * 160;
            const fall = window.innerHeight * (0.6 + Math.random() * 0.5);
            const spin = (Math.random() - 0.5) * 900;
            piece.animate(
                [
                    { transform: "translate(0, 0) rotate(0deg)", opacity: 1 },
                    { transform: `translate(${drift}px, ${fall}px) rotate(${spin}deg)`, opacity: 0 },
                ],
                { duration: 1400 + Math.random() * 900, delay: Math.random() * 250,
                  easing: "cubic-bezier(0.2, 0.6, 0.4, 1)", fill: "forwards" }
            );
        }
        document.body.appendChild(layer);
        setTimeout(() => layer.remove(), 2600);
    }

    /**
     * The share text, e.g.
     *   Yardle 4/6
     *
     *   ⬛🟨⬛⬛⬛
     *   ...
     * Colors only, no letters, so the answer isn't spoiled. A loss is shown as X/6.
     */
    function buildShareText() {
        const score = state.status === "won" ? state.guesses.length : "X";
        const grid = state.guesses
            .map((g) => g.colors.map((color) => EMOJI[color]).join(""))
            .join("\n");
        return `Yardle ${score}/${state.maxGuesses}\n\n${grid}`;
    }

    async function share() {
        const text = buildShareText();
        try {
            // Needs a secure context (https or localhost) and permission from the user's click.
            await navigator.clipboard.writeText(text);
            showMessage("Copied!");
        } catch (err) {
            // Fallback: show the text so the player can copy it by hand.
            const box = $("yardle-share-text");
            box.value = text;
            box.hidden = false;
            box.select();
            showMessage("Couldn't copy. Select the text below.", 2500);
        }
    }

    // ---------- Talking to the server ----------

    /** Load today's board (also how a refresh restores progress). */
    async function loadState() {
        try {
            const res = await fetch("/yardle/state", { headers: { Accept: "application/json" } });
            const data = await res.json();
            state.puzzle = data.puzzle;
            state.maxGuesses = data.maxGuesses;
            state.guesses = data.guesses;
            state.status = data.status;
            state.answer = data.answer;
            data.guesses.forEach((g, r) => paintRow(r, g.word, g.colors));
            // Game already over (e.g. a refresh after losing): lock the keyboard and
            // show the pop-up again. Only in this case did the server include the answer.
            if (state.status !== "playing") {
                lockKeyboard();
                setTimeout(showModal, 500);
            }
        } catch (err) {
            showMessage("Couldn't load Yardle. Try refreshing.", 0);
        }
    }

    /** Send the current row to the server, then animate the result. */
    async function submitGuess() {
        const r = state.guesses.length;
        if (state.current.length < WORD_LENGTH) {
            shakeRow(r);
            showMessage("Not enough letters");
            return;
        }

        state.busy = true;
        try {
            const res = await fetch("/yardle/guess", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ guess: state.current, puzzle: state.puzzle }),
            });
            const data = await res.json();

            if (!res.ok) {
                // 400 = invalid word, 409 = game over or a new day's puzzle.
                shakeRow(r);
                showMessage(data.error || "Something went wrong");
                if (data.stale) setTimeout(() => location.reload(), 1500);
                return;
            }

            await revealRow(r, data.word, data.colors);
            state.guesses.push({ word: data.word, colors: data.colors });
            state.current = "";
            state.status = data.status;
            state.answer = data.answer;

            // We only get here AFTER `await revealRow(...)`, i.e. once the last tile
            // has finished flipping, so the pop-up can't spoil the reveal.
            if (state.status === "won") {
                lockKeyboard();
                bounceRow(r);
                confetti();                              // only for a live win, never on reload
                const praise = ["Genius!", "Magnificent!", "Impressive!", "Splendid!", "Great!", "Phew!"];
                showMessage(praise[r] || "Nice!");
                setTimeout(showModal, 1600);
            } else if (state.status === "lost") {
                // 6th wrong guess: the server sent the answer with this response. Show it.
                lockKeyboard();
                setTimeout(showModal, 600);
            }
        } catch (err) {
            showMessage("Network error. Try again.");
        } finally {
            state.busy = false;
        }
    }

    // ---------- Input ----------

    /**
     * Once the game is over, grey out and disable the on-screen keys. handleKey()
     * also ignores input when status isn't "playing", which covers the physical
     * keyboard, and the server refuses extra guesses (409) in any case.
     */
    function lockKeyboard() {
        $("yardle-keyboard").classList.add("locked");
        document.querySelectorAll(".yardle-key").forEach((key) => { key.disabled = true; });
    }

    /** One place for both keyboards: key is "A"-"Z", "ENTER" or "BACKSPACE". */
    function handleKey(key) {
        if (state.status !== "playing" || state.busy) return;

        if (key === "ENTER") {
            submitGuess();
        } else if (key === "BACKSPACE") {
            state.current = state.current.slice(0, -1);
            drawCurrentRow();
        } else if (/^[A-Z]$/.test(key) && state.current.length < WORD_LENGTH) {
            state.current += key;
            drawCurrentRow();
        }
    }

    // On-screen keyboard: one listener on the container instead of 28 separate ones.
    $("yardle-keyboard").addEventListener("click", (e) => {
        const button = e.target.closest(".yardle-key");
        if (!button) return;
        button.blur();   // so a later physical Enter doesn't "click" this button again
        handleKey(button.dataset.key);
    });

    // Physical keyboard.
    document.addEventListener("keydown", (e) => {
        if (e.ctrlKey || e.metaKey || e.altKey) return;          // leave Cmd+R etc. alone
        const tag = e.target.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA") return;        // e.g. a search box in the navbar
        if (!$("yardle-modal").hidden) {
            if (e.key === "Escape") hideModal();
            return;
        }
        if (e.key === "Enter") {
            e.preventDefault();
            handleKey("ENTER");
        } else if (e.key === "Backspace") {
            handleKey("BACKSPACE");
        } else if (/^[a-zA-Z]$/.test(e.key)) {
            handleKey(e.key.toUpperCase());
        }
    });

    $("yardle-share").addEventListener("click", share);
    $("yardle-modal-close").addEventListener("click", hideModal);
    $("yardle-results-btn").addEventListener("click", showModal);
    $("yardle-modal").addEventListener("click", (e) => {
        if (e.target.id === "yardle-modal") hideModal();          // click on the dark backdrop
    });

    loadState();
})();
