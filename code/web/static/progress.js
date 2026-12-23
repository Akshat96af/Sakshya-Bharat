/* Sakshya-Trail website: how much of a long wait is done, for the loading overlay in app.js. One bar, a percent.
   The work done comes only from the server's job record (GET /api/case/<id>/progress?job=<token>, GET /api/progress)
   or from a count the browser itself makes (files sent). Inside the file being read the bar creeps towards where that
   file will take it, never past it; the whole bar follows an accelerating curve (see "How the bar moves" below). It
   never goes back, stays at 99 or below while the work runs, and shows 100 only when the work has ended. Pure logic,
   no page: app.js draws what this returns, and tests/js/test_progress_page.js checks it with node. */
"use strict";

const PROGRESS = (() => {
  const T = {
    card: 300,        // ms before the card shows: a shorter wait shows nothing but the progress cursor
    ease: 300,        // ms: a jump in the work is caught up fast, then slower (about 1 s), never in one leap
    first: 800,       // ms from the request to the first poll
    every: 500,       // ms between polls (a setTimeout chain, never setInterval)
    stall: 30000,     // ms with no change in the percent or the note before "Still working…" shows
    say: 5000,        // ms between two spoken updates at most
    errors: 6,        // polls in a row that fail before the poll gives up
  };
  const ENDED = new Set(["done", "failed", "refused"]);
  const STEPS = [25, 50, 75];

  /* How the bar moves (uv, 23 Dec: one percent bar only, quick to start, and research-based).
     The work: the server's percent (files finished, each weighted by its measured seconds) and `next`, the percent
     once the file being read now is finished, with `expect`, that file's median seconds.
     Inside a file the bar creeps from percent towards next: fast at first, slower as it nears, 90% of the gap at most,
     so it never shows a file as finished before it is (gap * 0.9 * (1 - e^(-t / expect))). This removes the long
     stand-stills (measured on case 5: 0% for 8.4 s while the OCR engine started, then 59%).
     Over the whole job the shown value speeds up towards the end: f(x) = x (1 + x) / 2, which starts at half the
     straight line's pace and ends at one and a half times it. Harrison et al. (Rethinking the progress bar, UIST 2007;
     22 people, 990 paired comparisons of nine curves) found that only the two curves speeding up towards the end were
     seen as faster than a straight line, that pauses near the end were seen as slower, and that a curve which starts
     fast and slows at the end was no faster. Their own "Power" curve, (x + 0.03 (1 - x))^2, shows 0% for the first
     seconds, which looks stuck; this curve keeps their speed-up and still moves at once. It never goes back, stays
     at 99 or below while the work runs, and is 100 only when the work has ended. */
  const FILL = 0.9;
  const curve = (x) => (x * (1 + x)) / 2;

  /* A new meter for one overlay, started at `now` (ms). */
  function meter(now, ease = T.ease) {
    return { start: now, work: 0, next: 0, expect: 0, since: now, key: "", shownPct: 0, disp: 0, at: now, ease,
      note: null, changed: now, said: -Infinity, spoken: 0, state: "queued", line: null, ended: false };
  }

  const num = (x) => (typeof x === "number" && Number.isFinite(x) ? x : null);

  /* The line under the bar that a job's own count gives (Reset: "Reading case 2 of 5"); none for a case job (D1 a). */
  function line(snap) {
    const items = num(snap.items);
    if (snap.kind !== "reset" || !items) return null;
    const item = Math.min(items, Math.max(1, num(snap.item) || 1));
    return `Reading case ${item} of ${items}`;
  }

  /* The percent to show at `now`: the work done, plus the creep inside the open file, through the curve. */
  function shown(m, now) {
    if (m.ended) return m.shownPct;
    let w = m.work;
    if (m.next > m.work && m.expect > 0) {
      const t = Math.max(0, now - m.since) / 1000;
      w += (m.next - m.work) * FILL * (1 - Math.exp(-t / m.expect));
    }
    const target = 100 * curve(Math.min(1, Math.max(0, w / 100)));
    // a jump in the work (a file read faster than its median) is caught up fast, then slower: e^(-dt / ease)
    const dt = Math.max(0, now - m.at);
    m.disp = m.ease > 0 ? m.disp + (target - m.disp) * (1 - Math.exp(-dt / m.ease)) : target;
    if (Math.abs(target - m.disp) < 0.05) m.disp = target;
    m.at = Math.max(m.at, now);
    m.shownPct = Math.max(m.shownPct, Math.min(99, Math.floor(m.disp + 1e-9)));
    return m.shownPct;
  }

  /* What to draw at `now` without a new answer (the overlay redraws about ten times a second). */
  function frame(m, now) {
    const percent = shown(m, now);
    let say = null;
    if (!m.ended) {
      const reached = STEPS.filter((x) => percent >= x).pop() || 0;
      if (reached > m.spoken && now - m.said >= T.say) { say = `${reached}% done`; m.spoken = reached; m.said = now; }
    }
    return { determinate: true, percent, line: m.line, stall: stall(m, now), say, ended: m.ended ? m.state : null };
  }

  /* One answer folded into the meter. Returns what to draw: { determinate, percent, line, stall, say, ended } */
  function update(m, snap, now) {
    const state = String((snap && snap.state) || "queued");
    m.state = state;
    if (ENDED.has(state)) {
      if (state === "done") m.shownPct = 100;
      m.ended = true;
      const say = now - m.start >= T.card ? (state === "done" ? "Done" : "Stopped.") : null;
      return { determinate: true, percent: m.shownPct, line: m.line, stall: null, say, ended: state };
    }
    const pct = num(snap.percent);
    if (state === "running" && pct != null) {
      const work = Math.min(99, Math.max(m.work, pct));
      const next = Math.min(99, Math.max(work, num(snap.next) ?? work));
      const key = `${num(snap.item)}|${next}`;
      if (work !== m.work) m.changed = now;
      if (key !== m.key) { m.key = key; m.since = now; }   // a new file started: its creep starts now
      m.work = work;
      m.next = next;
      m.expect = Math.max(0, num(snap.expect) || 0);
    }
    const note = snap.note == null ? null : String(snap.note);
    if (note !== m.note) { m.note = note; m.changed = now; }
    const ln = line(snap) || m.line;
    if (ln !== m.line) { m.line = ln; m.changed = now; }
    return frame(m, now);
  }

  /* "Still working…" once nothing has changed for 30 s; it names the second reader while that note is set. */
  function stall(m, now) {
    if (ENDED.has(m.state) || now - m.changed < T.stall) return null;
    return /second reader/i.test(m.note || "") ? "Still working: second reader…" : "Still working…";
  }

  /* The browser's own count (files sent): the percent by the bytes of the files finished. */
  function count(m, done, total, now) {
    const pct = total > 0 ? (100 * done) / total : 0;
    return update(m, { state: "running", percent: pct, next: pct, items: 1 }, now);
  }

  /* Poll fetchState() 800 ms after the start, then 500 ms after each answer, until the job ends, stop() is called, or
     `errors` polls in a row fail (then giveUp() runs). onState(answer) gets every answer. Timers are injectable. */
  function poll(fetchState, onState, opts = {}) {
    const set = opts.setTimeout || setTimeout;
    const clear = opts.clearTimeout || clearTimeout;
    let stopped = false;
    let timer = null;
    let failed = 0;
    const run = async () => {
      timer = null;
      if (stopped) return;
      let s = null;
      try { s = await fetchState(); failed = 0; } catch { failed += 1; }
      if (stopped) return;
      if (s) onState(s);
      if (s && ENDED.has(s.state)) { stopped = true; return; }
      if (failed >= T.errors) { stopped = true; if (opts.giveUp) opts.giveUp(); return; }
      timer = set(run, opts.every ?? T.every);
    };
    timer = set(run, opts.first ?? T.first);
    return () => { stopped = true; if (timer != null) clear(timer); timer = null; };
  }

  /* The running jobs from GET /api/progress: a list, or { jobs: [...] }. */
  function jobs(answer) {
    const list = Array.isArray(answer) ? answer : (answer && Array.isArray(answer.jobs) ? answer.jobs : []);
    return list.filter((j) => j && j.state === "running");
  }

  /* A job token for the X-Job header: at most 40 characters of A-Z, a-z, 0-9 and "-". */
  function token(c = globalThis.crypto) {
    if (c && typeof c.randomUUID === "function") return c.randomUUID();
    const b = new Uint8Array(16);
    if (c && typeof c.getRandomValues === "function") c.getRandomValues(b);
    else for (let i = 0; i < b.length; i++) b[i] = Math.floor(Math.random() * 256);
    return [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  }

  return { T, ENDED, FILL, curve, meter, update, frame, shown, count, line, stall, poll, jobs, token };
})();

if (typeof module !== "undefined" && module.exports) module.exports = PROGRESS;
