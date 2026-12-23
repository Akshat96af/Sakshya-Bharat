/* Checks for web/static/progress.js, the loading overlay's percent, poll and stall logic (no browser, no server).
   Run from code/: node tests/js/test_progress_page.js */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const STATIC = path.join(__dirname, "..", "..", "web", "static");
const P = require(path.join(STATIC, "progress.js"));

const run = (pct, extra = {}) => ({ state: "running", percent: pct, item: 1, items: 4, note: null, ...extra });

const F = (work) => Math.floor(100 * P.curve(work / 100) + 1e-9);   // the shown percent for a share of the work done

test("one bar only: a percent from the first answer, 0% before any work is done", () => {
  const m = P.meter(0, 0);
  let v = P.update(m, { state: "queued", percent: null }, 400);
  assert.deepEqual([v.determinate, v.percent], [true, 0]);
  v = P.update(m, run(0, { next: 0 }), 900);
  assert.deepEqual([v.determinate, v.percent], [true, 0]);
});

test("the shown percent speeds up towards the end: f(x) = x(1 + x)/2 of the work done", () => {
  assert.equal(F(0), 0);
  assert.equal(F(10), 5);                      // it moves at once (half the straight line's pace) ...
  assert.equal(F(50), 37);                     // 0.5 * 1.5 / 2 = 0.375
  assert.equal(F(99), 98);                     // ... and the end comes quickly (one and a half times the pace)
  const m = P.meter(0, 0);
  assert.equal(P.update(m, run(50, { next: 50 }), 2000).percent, 37);
});

test("inside a long file the bar creeps fast then slower, and never shows the file as finished", () => {
  // case 5 with an empty cache: the first picture carries the OCR engine start, 0% -> 59% over about 11.5 s
  const m = P.meter(0, 0);
  P.update(m, run(0, { next: 59, expect: 11.5, item: 1 }), 1000);
  const at = [1, 2, 4, 8, 16, 32, 120].map((sec) => P.frame(m, 1000 + sec * 1000).percent);
  for (let i = 1; i < at.length; i++) assert.ok(at[i] >= at[i - 1], `never back: ${at}`);
  assert.ok(at[0] > 0, `it moves within a second: ${at}`);
  assert.ok(at[at.length - 1] < F(59), `never reaches the file's end before the file ends: ${at}`);
  assert.equal(at[at.length - 1], F(59 * P.FILL));          // it settles at 90% of the gap
  // fast then slower: the same 4 s at the start move the work further than 4 s later on
  const w = (sec) => 59 * P.FILL * (1 - Math.exp(-sec / 11.5));
  assert.ok(w(4) - w(0) > w(8) - w(4));
  const v = P.update(m, run(59, { next: 71, expect: 2.5, item: 2 }), 13000);  // the file ended: real work moves on
  assert.ok(v.percent >= F(59));
});

test("a new file starts its creep from where the work is, not from where the last creep stopped", () => {
  const m = P.meter(0, 0);
  P.update(m, run(10, { next: 40, expect: 2, item: 1 }), 0);
  const before = P.frame(m, 60000).percent;                  // settled near 10 + 0.9 * 30 = 37
  const v = P.update(m, run(40, { next: 70, expect: 2, item: 2 }), 60000);
  assert.ok(v.percent >= before && v.percent >= F(40));
});

test("the percent never goes back, stays at 99 or below while running, and is 100 only at the end", () => {
  const m = P.meter(0, 0);
  const seen = [30, 20, 55.9, 54, 100, 120].map((p, i) => P.update(m, run(p, { next: p }), 2000 + i * 500).percent);
  assert.deepEqual(seen, [F(30), F(30), F(55.9), F(55.9), F(99), F(99)]);
  assert.ok(seen.every((p) => p <= 99));
  const end = P.update(m, { state: "done" }, 6000);
  assert.deepEqual([end.percent, end.ended], [100, "done"]);
  assert.equal(P.frame(m, 9000).percent, 100);
});

test("a failed or refused job ends without jumping to 100", () => {
  for (const state of ["failed", "refused"]) {
    const m = P.meter(0, 0);
    P.update(m, run(40, { next: 40 }), 2000);
    const v = P.update(m, { state }, 2500);
    assert.deepEqual([v.percent, v.ended, v.say], [F(40), state, "Stopped."]);
    assert.equal(P.frame(m, 60000).percent, F(40));
  }
});

test("Still working… shows after 30 s without a change, names the second reader, and goes when it moves", () => {
  const m = P.meter(0, 0);
  P.update(m, run(40), 2000);
  assert.equal(P.update(m, run(40), 31000).stall, null);
  assert.equal(P.update(m, run(40), 32000).stall, "Still working…");
  P.update(m, run(40, { note: "second reader" }), 33000);    // the note changed: the clock starts again
  assert.equal(P.update(m, run(40, { note: "second reader" }), 40000).stall, null);
  assert.equal(P.update(m, run(40, { note: "second reader" }), 63000).stall, "Still working: second reader…");
  assert.equal(P.update(m, run(41, { note: "second reader" }), 63500).stall, null);
});

test("a queued job that never starts also shows Still working… after 30 s", () => {
  const m = P.meter(0, 0);
  assert.equal(P.update(m, { state: "queued" }, 29000).stall, null);
  assert.equal(P.update(m, { state: "queued" }, 30000).stall, "Still working…");
});

test("the screen reader hears 25/50/75 of the shown bar at most every 5 s, and the end only when shown", () => {
  const m = P.meter(0, 0);
  assert.equal(P.update(m, run(55, { next: 55 }), 1000).say, "25% done");   // shown 42%
  assert.equal(P.update(m, run(75, { next: 75 }), 3000).say, null);         // shown 65%, under 5 s since the last
  assert.equal(P.update(m, run(90, { next: 90 }), 6000).say, "75% done");   // shown 85%: the highest step is said
  assert.equal(P.update(m, run(95, { next: 95 }), 12000).say, null);        // nothing new to say
  assert.equal(P.update(m, { state: "done" }, 12500).say, "Done");
  const quick = P.meter(0, 0);
  assert.equal(P.update(quick, { state: "done" }, 200).say, null);
});

test("Reset says which case it is reading; a case job has no line (D1 a)", () => {
  const m = P.meter(0, 0);
  assert.equal(P.update(m, { state: "running", kind: "reset", percent: 40, item: 2, items: 5 }, 2000).line,
    "Reading case 2 of 5");
  assert.equal(P.update(P.meter(0, 0), run(40, { kind: "first_open", item: 3, items: 8 }), 2000).line, null);
  assert.equal(P.line({ kind: "reset", item: 0, items: 5 }), "Reading case 1 of 5");
});

test("a jump in the work is caught up fast, then slower, within about a second, never in one leap", () => {
  const m = P.meter(0);                                    // the real easing (T.ease = 300 ms)
  P.update(m, run(10, { next: 10 }), 0);
  const v0 = P.update(m, run(60, { next: 60 }), 1000);    // case 5: 12% -> 47% in one answer before this
  const later = [1100, 1300, 1600, 2000, 3000].map((t) => P.frame(m, t).percent);
  const all = [v0.percent, ...later];
  for (let i = 1; i < all.length; i++) assert.ok(all[i] >= all[i - 1], `never back: ${all}`);
  assert.ok(later[0] < F(60) && later[0] > F(10), `not in one leap: ${all}`);
  assert.ok(later[1] - later[0] > later[3] - later[2] - 0, `fast, then slower: ${all}`);
  assert.equal(later[later.length - 1], F(60), `caught up within about a second: ${all}`);
});

test("the browser's own count fills the bar by the bytes of the files finished", () => {
  const m = P.meter(0, 0);
  assert.equal(P.count(m, 0, 1000, 1500).percent, 0);
  assert.equal(P.count(m, 250, 1000, 2000).percent, F(25));
  assert.equal(P.count(m, 1000, 1000, 2500).percent, F(99));
  assert.equal(P.count(P.meter(0, 0), 0, 0, 1500).percent, 0);
});

function fakeTimers() {
  const q = [];
  let now = 0;
  let id = 0;
  return {
    setTimeout: (fn, ms) => { q.push({ id: ++id, at: now + ms, fn }); return id; },
    clearTimeout: (t) => { const i = q.findIndex((x) => x.id === t); if (i >= 0) q.splice(i, 1); },
    pending: () => q.length,
    async advance(ms) {
      const until = now + ms;
      for (;;) {
        q.sort((a, b) => a.at - b.at);
        if (!q.length || q[0].at > until) break;
        const t = q.shift();
        now = t.at;
        await t.fn();
      }
      now = until;
    },
    now: () => now,
  };
}

test("the poll starts 800 ms after the request, then every 500 ms after each answer, and stops on done", async () => {
  const t = fakeTimers();
  const at = [];
  const answers = [run(10), run(30), { state: "done" }];
  const got = [];
  P.poll(async () => { at.push(t.now()); return answers.shift(); }, (s) => got.push(s.state), t);
  await t.advance(799);
  assert.deepEqual(at, []);
  await t.advance(1);
  assert.deepEqual(at, [800]);
  await t.advance(5000);
  assert.deepEqual(at, [800, 1300, 1800]);
  assert.deepEqual(got, ["running", "running", "done"]);
  assert.equal(t.pending(), 0);
});

test("stop() ends the poll at once, also while an answer is on its way", async () => {
  const t = fakeTimers();
  let calls = 0;
  const stop = P.poll(async () => { calls += 1; return run(10); }, () => {}, t);
  await t.advance(1300);
  assert.equal(calls, 2);
  stop();
  await t.advance(5000);
  assert.equal(calls, 2);
  assert.equal(t.pending(), 0);

  let release;
  const got = [];
  const stop2 = P.poll(() => new Promise((r) => { release = r; }), (s) => got.push(s), t);
  const step = t.advance(800);
  stop2();
  release(run(50));
  await step;
  assert.deepEqual(got, []);                      // an answer after the stop is not drawn
});

test("failing polls are skipped; after 6 in a row the poll gives up", async () => {
  const t = fakeTimers();
  let gaveUp = 0;
  let calls = 0;
  P.poll(async () => { calls += 1; throw new Error("no route"); }, () => {}, { ...t, giveUp: () => { gaveUp += 1; } });
  await t.advance(800 + 500 * 10);
  assert.equal(calls, 6);
  assert.equal(gaveUp, 1);
  assert.equal(t.pending(), 0);
});

test("GET /api/progress: a list or { jobs }, running jobs only", () => {
  const a = { case: "1_simple", kind: "first_open", state: "running" };
  assert.deepEqual(P.jobs([a, { ...a, state: "done" }]), [a]);
  assert.deepEqual(P.jobs({ jobs: [a] }), [a]);
  assert.deepEqual(P.jobs(null), []);
});

test("the job token fits the X-Job rule (at most 40 of A-Z a-z 0-9 -)", () => {
  for (const c of [globalThis.crypto, { getRandomValues: (b) => b.fill(7) }, null]) {
    assert.match(P.token(c), /^[A-Za-z0-9-]{1,40}$/);
  }
});

test("every overlay text is in all four catalogs, with its {n} slots", () => {
  const texts = ["Sending file {0} of {1}", "Still working…", "Still working: second reader…",
    "Reading case {0} of {1}", "Reading the new files…", "Reading the case again…", "Resetting every case…",
    "{0}% done", "Stopped.", "Done", "Loading FIR {0}…", "Loading…", "Copying and hashing…",
    "Copying the folder's files…"];
  const js = fs.readFileSync(path.join(STATIC, "app.js"), "utf8") + fs.readFileSync(path.join(STATIC, "progress.js"),
    "utf8");
  for (const code of ["hi", "bn", "mr", "te"]) {
    const cat = JSON.parse(fs.readFileSync(path.join(STATIC, "lang", `${code}.json`), "utf8"));
    for (const en of texts) {
      assert.ok(cat[en], `${code}: ${en}`);
      assert.deepEqual((cat[en].match(/\{\d\}/g) || []).sort(), (en.match(/\{\d\}/g) || []).sort(), `${code}: ${en}`);
    }
  }
  for (const en of texts.filter((x) => !x.startsWith("Loading FIR") && !x.includes("{0}%"))) {
    const shown = en.replace(/\{0\}/, "${").split("${")[0];
    assert.ok(js.includes(shown), `not used in the page: ${en}`);
  }
});
