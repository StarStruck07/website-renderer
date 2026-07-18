/* Client logic for the practice pages.
   Every rule here is driven by fields in the bundle, not hardcoded per page.
   - answer checking honours input_format + tolerance  (fixes the 1.666/1.667 defect)
   - stage gating honours unlocked_by                  (fixes stages-unlocked-by-default)
   - Stage 2/3 timers derive from the measured Stage 1 time
*/

const KEY = "smartsa_poc_progress";

const store = {
  all() { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } },
  get(node) { return this.all()[node] || {}; },
  set(node, patch) {
    const all = this.all();
    all[node] = Object.assign({}, all[node] || {}, patch);
    localStorage.setItem(KEY, JSON.stringify(all));
  },
};

/* ---------------- answer checking ---------------- */

function normalise(raw, format) {
  const s = String(raw).trim().replace(/\s+/g, "");
  if (format === "pair") return s.split(",").map(Number).sort((a, b) => a - b);
  if (format === "integer" || format === "decimal") return [Number(s)];
  return [s.toLowerCase()];
}

function check(input) {
  const fmt = input.dataset.format || "integer";
  const tol = parseFloat(input.dataset.tol || "0");
  const expected = normalise(input.dataset.answer, fmt);
  const got = normalise(input.value, fmt);
  if (got.length !== expected.length) return false;
  return expected.every((e, i) => {
    const g = got[i];
    if (typeof e === "number") {
      if (Number.isNaN(g)) return false;
      // rounding rule: accept anything within tolerance, never truncate
      return Math.abs(g - e) <= Math.max(tol, 1e-9);
    }
    return String(g) === String(e);
  });
}

function mark(input, ok) {
  input.classList.remove("ok", "bad");
  input.classList.add(ok ? "ok" : "bad");
}

function say(card, kind, msg) {
  const fb = card.querySelector(".feedback");
  fb.className = "feedback " + kind;
  fb.textContent = msg;
}

/* ---------------- stages page: gating ---------------- */

function initStages() {
  const cards = document.querySelectorAll(".stage-card");
  if (!cards.length) return;
  const node = cards[0].dataset.node;
  const p = store.get(node);
  const cleared = { accuracy: !!p.accuracy_cleared, speed: !!p.speed_cleared };

  cards.forEach((c) => {
    const gatingOn = c.dataset.gating === "on";
    const req = c.dataset.unlockedBy;
    const open = !gatingOn || !req || cleared[req];
    c.classList.add(open ? "unlocked" : "locked");
    const st = c.querySelector(".status");
    st.textContent = open ? "Unlocked" : `Locked — clear ${req} stage first`;
    st.className = "status " + (open ? "open" : "shut");
    if (!open) c.querySelector(".start").setAttribute("disabled", "");
  });
}

/* ---------------- questions page ---------------- */

function initQuestions() {
  const banner = document.querySelector(".stage-banner");
  if (!banner) return;

  const node = banner.dataset.node;
  const stage = Number(banner.dataset.stage);
  const timed = banner.dataset.timed === "true";
  const total = Number(banner.dataset.count);
  const cards = [...document.querySelectorAll(".qcard")];

  let qi = 0, attempts = 0, correct = 0, startedAt = Date.now(), timer = null;

  const fill = banner.querySelector(".fill");
  const setProgress = (frac) => {
    fill.style.width = Math.round(frac * 100) + "%";
    banner.querySelector(".progress-t").textContent =
      "Progress: " + Math.round(frac * 100) + "%";
    banner.querySelector(".accuracy-t").textContent =
      "Accuracy: " + (attempts ? Math.round((correct / attempts) * 100) : 0) + "%";
    banner.querySelector(".qcount").textContent =
      `Question ${Math.min(qi + 1, total)} of ${total}`;
  };

  /* timer: limit comes from the recorded Stage 1 / Stage 2 time */
  if (timed) {
    const prev = store.get(node);
    const base = stage === 2 ? prev.accuracy_seconds : prev.speed_seconds;
    const limit = Math.max(30, Math.round((base || 120) * 0.9));
    let left = limit;
    const tick = () => {
      const mm = String(Math.floor(left / 60)).padStart(2, "0");
      const ss = String(left % 60).padStart(2, "0");
      banner.querySelector(".timer-t").textContent = `Timer: ${mm}:${ss}`;
      document.querySelectorAll(".tleft").forEach((e) => (e.textContent = `${mm}:${ss}`));
      if (left-- <= 0) { clearInterval(timer); finish(true); }
    };
    tick();
    timer = setInterval(tick, 1000);
  }

  function nextQuestion() {
    cards[qi].hidden = true;
    qi += 1;
    if (qi >= total) return finish(false);
    cards[qi].hidden = false;
    setProgress(qi / total);
    if (window.MathJax?.typesetPromise) MathJax.typesetPromise();
  }

  function finish(timeout) {
    if (timer) clearInterval(timer);
    cards.forEach((c) => (c.hidden = true));
    const secs = Math.round((Date.now() - startedAt) / 1000);
    const acc = attempts ? Math.round((correct / attempts) * 100) : 0;
    const passed = acc >= 80 && !timeout;

    const key = { 1: "accuracy", 2: "speed", 3: "exam" }[stage];
    const patch = { [`${key}_seconds`]: secs };
    if (passed) patch[`${key}_cleared`] = true;
    store.set(node, patch);

    setProgress(1);
    const done = document.querySelector(".done");
    done.hidden = false;
    done.querySelector(".result").textContent = timeout
      ? `Time up. Accuracy ${acc}%. The stage was not cleared.`
      : passed
        ? `Accuracy ${acc}% in ${secs}s. Stage cleared — the next stage is now unlocked.`
        : `Accuracy ${acc}% in ${secs}s. You need 80% to clear this stage.`;
  }

  /* Stage 1: one step at a time, cannot advance until correct */
  cards.forEach((card) => {
    card.querySelectorAll(".submit").forEach((btn) => {
      btn.addEventListener("click", () => {
        const step = btn.closest(".step");
        const input = step.querySelector(".ans");
        attempts += 1;
        const ok = check(input);
        mark(input, ok);
        if (!ok) { correct += 0; say(card, "bad", "Not quite. Try again — you cannot move on until this step is correct."); setProgress(qi / total); return; }
        correct += 1;
        say(card, "good", "Correct! Moving to the next step.");
        const steps = [...card.querySelectorAll(".step")];
        const i = steps.indexOf(step);
        setTimeout(() => {
          if (i + 1 < steps.length) {
            step.hidden = true;
            steps[i + 1].hidden = false;
            card.querySelector(".step-title").textContent = `Step ${i + 2} of ${steps.length}`;
            banner.querySelector(".step-t").textContent = `Step ${i + 2} of ${steps.length}`;
            setProgress((qi + (i + 1) / steps.length) / total);
            if (window.MathJax?.typesetPromise) MathJax.typesetPromise();
          } else {
            nextQuestion();
          }
        }, 550);
      });
    });

    /* Stage 2: all blanks at once */
    const all = card.querySelector(".submit-all");
    if (all) all.addEventListener("click", () => {
      const inputs = [...card.querySelectorAll(".ans")];
      let good = 0;
      inputs.forEach((i) => { const ok = check(i); mark(i, ok); if (ok) good += 1; });
      attempts += inputs.length; correct += good;
      if (good === inputs.length) {
        say(card, "good", "All blanks correct.");
        setTimeout(nextQuestion, 550);
      } else {
        say(card, "bad", `${good} of ${inputs.length} blanks correct.`);
        setProgress(qi / total);
      }
    });

    /* Stage 3: final answer only */
    const fin = card.querySelector(".submit-final");
    if (fin) fin.addEventListener("click", () => {
      const input = card.querySelector(".ans");
      attempts += 1;
      const ok = check(input);
      mark(input, ok);
      if (ok) { correct += 1; say(card, "good", "Correct."); setTimeout(nextQuestion, 550); }
      else { say(card, "bad", "Incorrect."); setProgress(qi / total); }
    });

    card.querySelectorAll(".hint").forEach((b) =>
      b.addEventListener("click", () => {
        say(card, "info", "Hint: " + b.dataset.hint);
        if (window.MathJax?.typesetPromise) MathJax.typesetPromise();
      }));

    card.querySelectorAll(".audio").forEach((b) =>
      b.addEventListener("click", () => {
        // stands in for the pre-rendered TTS file referenced from the bundle
        const u = new SpeechSynthesisUtterance(b.dataset.script || "");
        speechSynthesis.cancel(); speechSynthesis.speak(u);
        say(card, "info", "🔊 " + (b.dataset.script || ""));
      }));

    card.querySelectorAll(".reveal").forEach((b) =>
      b.addEventListener("click", () => {
        const vis = card.querySelector(".step:not([hidden]) .ans") || card.querySelector(".ans");
        vis.value = vis.dataset.answer;
        say(card, "info", "Answer shown. This attempt will count as incorrect.");
        attempts += 1;
      }));

    const rall = card.querySelector(".reveal-all");
    if (rall) rall.addEventListener("click", () => {
      card.querySelectorAll(".ans").forEach((i) => (i.value = i.dataset.answer));
      say(card, "info", "Answers shown. This attempt will count as incorrect.");
      attempts += card.querySelectorAll(".ans").length;
    });
  });

  setProgress(0);
}

document.addEventListener("DOMContentLoaded", () => {
  initStages();
  initQuestions();
});
