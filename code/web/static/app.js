/* Sakshya-Trail website: the six steps of the officer app over the JSON API (web/server.py).
   Nothing is worked out here: every figure, word and check comes from the engine through the API, and every decision
   is sent back to it with the officer's name. This file only draws the pages and sends the clicks. */
"use strict";

const S = {
  me: null, cases: [], words: [], caseId: null, filter: "all", step: "files", head: null, body: null,
  pick: null, row: null, victim: null, focus: null, pay: null, tab: "court", sel: null, zoom: null,
};
const ORDER = ["files", "readings", "trail", "approve", "papers", "split"];
const NEED = "Sign in to record decisions.";

// ------------------------------------------------------------------ small helpers
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC[c]);
const J = (o) => esc(JSON.stringify(o));
const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + "s")}`;
const w = (o) => (o ? `<span class="w w-${esc(o.tone)}" title="${esc(o.hover)}">${esc(o.w)}</span>` : "");
const info = (text, about = "About this") => (text ? `<span class="info" tabindex="0" role="img" ` +
  `aria-label="${esc(about)}: ${esc(text)}"><span class="tip" aria-hidden="true">${esc(text)}</span></span>` : "");
const officer = () => (S.me ? S.me.name : "");
const can = () => officer().length > 0;
const api = (p) => `/api/case/${encodeURIComponent(S.caseId)}${p}`;
const stepOf = (key) => S.head.steps.find((s) => s.key === key);
const name = (key) => (stepOf(key) || {}).name || key;

function btn(label, attrs = "", kind = "", needs = true) {
  const off = needs && !can();
  return `<button type="button" class="btn ${kind}" ${attrs}${off ? ` disabled title="${esc(NEED)}"` : ""}>` +
    `${esc(label)}</button>`;
}
const need = () => (can() ? "" : `<p class="need">${esc(NEED)}</p>`);
const srcs = (list) => (list && list.length ? `<div class="srcs">` + list.map((s) =>
  `<button type="button" class="src" data-src="${J(s.src)}" title="Open the source at this place">` +
  `${esc(s.place)}</button>`).join("") + `</div>` : "");

function table(cols, rows, opts = {}) {
  const num = new Set(opts.num || []);
  const th = cols.map((c, i) => `<th${num.has(i) ? ' class="num"' : ""}>${esc(c)}</th>`).join("");
  return `<div class="tblwrap${opts.scroll ? " scroll" : ""}"><table class="tbl"><thead><tr>${th}</tr></thead>` +
    `<tbody>${rows.join("")}</tbody></table></div>`;
}

async function get(path, headers) {
  const r = await fetch(path, { headers: { Accept: "application/json", ...headers } });
  let j;
  try { j = await r.json(); } catch { throw { refused: `The site answered ${r.status}.` }; }
  if (r.status === 401 && j.signin) signedOut();
  if (!r.ok) throw j;
  return j;
}

async function post(path, body, raw, headers) {
  const r = await fetch(path, raw ? { method: "POST", body, headers } : {
    method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body),
  });
  let j;
  try { j = await r.json(); } catch { throw { refused: `The site answered ${r.status}.` }; }
  if (r.status === 401 && j.signin) signedOut();
  if (!r.ok) throw j;
  return j;
}

/* The file types a case takes come from the server (GET /api/formats, sakshya_trail/formats.py), one list for Open a
   new case and Add files: a file of another type is refused here, before it is sent, with the server's own reason (a
   video, a RAR...). ZIP files and emails are sent whole and taken apart when the case is read. Without the list (the
   site did not answer) every file is sent and the server refuses with the same reason. */
async function formatsInfo() {
  if (!S.formats) { try { S.formats = await get("/api/formats"); } catch { S.formats = null; } }
  return S.formats;
}
const suffixOf = (name) => { const m = /\.[^./\\]+$/.exec(String(name || "")); return m ? m[0].toLowerCase() : ""; };
function refusalOf(name) {          // why a file is not taken, or "" when it is
  const F = S.formats;
  if (!F) return "";
  const sfx = suffixOf(name);
  if (F.accepted.includes(sfx)) return "";
  return F.refused[sfx] || (sfx ? F.other.replace(".{0}", sfx) : F.untyped);
}
function isJunk(rel) {              // made by the computer, not the victim (archives.is_junk): skipped
  const parts = String(rel).split("/").filter(Boolean);
  const F = S.formats || { junk_names: [], junk_dirs: [] };
  const last = (parts[parts.length - 1] || "").toLowerCase();
  return parts.some((p) => /^(\.|~\$)/.test(p)) || F.junk_names.includes(last) ||
    parts.slice(0, -1).some((p) => F.junk_dirs.includes(p.toLowerCase()));
}
const acceptAttr = () => (S.formats ? S.formats.accepted.join(",") : "");

function toast(text, bad) {
  const t = document.createElement("div");
  t.className = "toast" + (bad ? " bad" : "");
  t.textContent = text;
  $("#toasts").append(t);
  setTimeout(() => t.remove(), bad ? 9000 : 5500);
}

/* The waiting overlay. The page behind it is inert at once (no click, key or screen reader reaches it) and the card
   shows after 300 ms, so a short wait shows only the progress cursor. Without opts it is the plain card it always was.
   opts.job(token) gives the URL that answers for that job: the overlay then polls it (progress.js) and draws a bar and
   the percent, which only the server's job record moves. opts.list(jobs) picks the job from GET /api/progress (Reset,
   and a job another tab started). opts.count: the browser counts itself, through done.count(). The card shows only
   its text (for a case: "Loading FIR …"), the bar and the percent (D1 a); the line under them is for a count
   ("Sending file 3 of 13", "Reading case 2 of 5") or for "Still working…". Returns the remover; done.job is the token
   to send as X-Job (made for opts.job, or opts.token with opts.list), done.ok() / done.fail() mark the end for the
   screen reader (#busy-say, outside #site, at 25/50/75 %, done and failure, at most every 5 s). */
let BUSY = 0;
let BUSY_ID = 0;
function busy(text, opts = {}) {
  const P = PROGRESS;
  const host = $("#form").open ? $("#form") : $("#dlg").open ? $("#dlg") : document.body;
  const id = `busy-text-${++BUSY_ID}`;
  const bar = Boolean(opts.job || opts.list || opts.count);
  const b = document.createElement("div");
  b.className = "busy";
  b.innerHTML = `<div class="busy-card"><p class="busy-text" id="${id}">${esc(text)}</p>` + (bar
    ? `<div class="busy-row"><div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" ` +
      `aria-labelledby="${id}">` +
    `<div class="fill"></div></div><span class="pct" translate="no">0%</span></div><p class="busy-line" hidden></p>`
    : "") + `</div>`;
  const back = document.activeElement;
  const shut = host === document.body ? [] : [...host.children].filter((el) => !el.inert);
  const keep = (ev) => ev.preventDefault();          // Esc would close the dialog and the overlay with it
  if (host !== document.body) host.addEventListener("cancel", keep);
  shut.forEach((el) => { el.inert = true; });
  if (++BUSY === 1) { $("#site").inert = true; $("#step").setAttribute("aria-busy", "true"); }
  host.append(b);
  const shown = setTimeout(() => b.classList.add("show"), P.T.card);
  const m = P.meter(Date.now());
  const say = (t) => {                              // emptied first, so the same words are spoken again
    const s = $("#busy-say");
    if (!s || !t) return;
    s.textContent = "";
    setTimeout(() => { s.textContent = t; }, 60);
  };
  const draw = (v) => {
    if (!bar) return;
    const el = $(".bar", b);
    const pct = v.percent || 0;
    $(".fill", b).style.width = `${pct}%`;
    el.setAttribute("aria-valuenow", String(pct));
    $(".pct", b).textContent = `${pct}%`;
    const ln = $(".busy-line", b);
    const t = v.stall || v.line || "";
    if (ln.textContent !== t) ln.textContent = t;
    ln.hidden = !t;
    say(v.say);
  };
  let stop = () => {};
  const tick = bar ? setInterval(() => { if (!m.ended) draw(P.frame(m, Date.now())); }, 100) : null;
  const token = opts.job || opts.token ? P.token() : undefined;
  if (opts.job || opts.list) {
    const fetchState = opts.job ? () => get(opts.job(token)) : async () => {
      const j = opts.list(P.jobs(await get("/api/progress")));
      return j || (opts.gone ? { state: opts.gone } : { state: "queued" });
    };
    stop = P.poll(fetchState, (s) => {
      const v = P.update(m, s, Date.now());
      draw(v);
      if (v.ended && opts.onEnd) opts.onEnd(v.ended);
    }, { giveUp: opts.giveUp });
  }
  let ended = false;
  const finish = (state) => { if (!ended) { ended = true; stop(); draw(P.update(m, { state }, Date.now())); } };
  let gone = false;
  const done = () => {
    if (gone) return;
    gone = true;
    stop();
    clearInterval(tick);
    clearTimeout(shown);
    // a finished bar is seen at 100% for a quarter of a second, so the end reads as done, not cut off at 69%
    if (bar && m.state === "done" && b.classList.contains("show")) setTimeout(() => b.remove(), 250);
    else b.remove();
    if (host !== document.body) host.removeEventListener("cancel", keep);
    shut.forEach((el) => { el.inert = false; });
    if (--BUSY === 0) {
      $("#site").inert = false;
      $("#step").removeAttribute("aria-busy");
      if (back && back.isConnected && document.activeElement === document.body) back.focus({ preventScroll: true });
    }
  };
  done.job = token;
  done.ok = () => finish("done");
  done.fail = () => finish("failed");
  done.count = (n, of, bytes, total) => {
    const v = P.count(m, bytes, total, Date.now());
    v.line = `Sending file ${n} of ${of}`;
    draw(v);
  };
  return done;
}

/* A job another tab (or this page before a reload) started: its overlay shows until the job ends, then the page goes
   on. Asked before the cases are loaded, because that request would wait behind the job anyway. */
async function attachRunning() {
  let running;
  try { running = PROGRESS.jobs(await get("/api/progress")); } catch { return; }
  const j = running[0];
  if (!j) return;
  let text = { read_new: "Reading the new files…", reread: "Reading that file again…",
    reset: "Resetting every case…" }[j.kind] || "Loading…";
  if (j.kind === "first_open" && j.case) {
    try { text = (await get(`/api/case/${encodeURIComponent(j.case)}/opening`)).message || text; } catch { /* Loading… */ }
  }
  await new Promise((resolve) => {
    const end = () => { done(); resolve(); };
    const done = busy(text, { list: (js) => js.find((x) => x.case === j.case && x.kind === j.kind), gone: "done",
      onEnd: end, giveUp: end });
  });
}

function errorPanel(e) {
  if (e && e.refused) return `<p class="lead">${esc(e.refused)}</p>`;
  const d = (e && e.error) || { kind: "Error", what: String(e && e.message || e) };
  return `<div class="errbox"><h2>Something went wrong: ${esc(d.kind)}</h2><p class="lead">${esc(d.what)}</p>` +
    (d.likely && d.likely.length ? `<p class="small">Why it may have happened</p><ul>${d.likely.map((x) =>
      `<li>${esc(x)}</li>`).join("")}</ul>` : "") +
    (d.todo && d.todo.length ? `<p class="small">What to do</p><ul>${d.todo.map((x) =>
      `<li>${esc(x)}</li>`).join("")}</ul>` : "") +
    (d.error_id ? `<p class="small">Error ${esc(d.error_id)}, saved in ${esc(d.report)}. Where: ${esc(d.where)}</p>`
      : "") + `</div>`;
}

// ------------------------------------------------------------------ actions
/* One officer action: sent with the officer's name; the page is drawn again from the engine's answer. What was done
   is not announced in a pop-up: the page shows it and the process log records it. Only a refusal pops up. */
async function act(action, args = {}) {
  const long = action === "read_new";
  const done = busy(action.includes("claim") || action.includes("row") ? "Saving and opening the next one…"
    : long ? "Reading the new files…" : "Saving…", long ? { job: jobUrl() } : {});
  try {
    const res = await post(api("/act"), { action, by: officer(), ...args }, false, xjob(done));
    if (long) done.ok();
    if (res.next) { S.toPanel = res.next !== S.pick; S.pick = res.next; }
    await load(false);
    return res;
  } catch (e) { if (long) done.fail(); throw e; } finally { done(); }
}

/* The X-Job header for a long request whose overlay polls its progress; the progress URL of the open case. */
const xjob = (done) => (done && done.job ? { "X-Job": done.job } : undefined);
const jobUrl = (caseId = S.caseId) => (tok) =>
  `/api/case/${encodeURIComponent(caseId)}/progress?job=${encodeURIComponent(tok)}`;
const READS_AGAIN = new Set(["set_kind", "type_statement"]);   // that file is read again: worth a bar

async function tryAct(action, args) {
  try { await act(action, args); } catch (e) { toast(e.refused || (e.error && e.error.what) || "Not recorded.", true); }
}

/* A small form in a dialog (a reason, a correction). onSubmit may refuse; the form stays open and says why. */
function form({ title, lead, fields, submit, out, wide, cls }) {
  const dlg = $("#form");
  dlg.style.width = wide ? "min(1000px, 94vw)" : "";
  $("#form-title").textContent = title;
  const body = $("#form-body");
  body.className = "dlg-body" + (cls ? ` ${cls}` : "");
  body.innerHTML = (lead ? `<p class="small">${esc(lead)}</p>` : "") + `<div class="form-err" hidden></div>` +
    fields.map((f) => f.html ? f.html : f.type === "select"
      ? `<label>${esc(f.label)}<select name="${esc(f.name)}">${f.options.map((o) =>
        `<option value="${esc(o.value)}"${o.value === f.value ? " selected" : ""}>${esc(o.label)}</option>`).join("")}` +
        `</select></label>`
      : `<label>${esc(f.label)}${f.hint ? ` <span class="hint">${esc(f.hint)}</span>` : ""}<input type="text" ` +
        `name="${esc(f.name)}" value="${esc(f.value || "")}" placeholder="${esc(f.placeholder || "")}"` +
        `${f.required ? " required" : ""} autocomplete="off"></label>`).join("") +
    `<div class="row-btns"><button type="submit" class="btn ${out ? "out" : "main"}">${esc(submit)}</button>` +
    `<button type="button" class="btn" data-close>Cancel</button></div>`;
  dlg.showModal();
  const first = body.querySelector("input, select");
  if (first) first.focus();
  return new Promise((resolve) => {
    const el = $("#form-el");
    const finish = (v) => { el.onsubmit = null; dlg.onclose = null; resolve(v); };
    dlg.onclose = () => finish(null);
    el.onsubmit = (ev) => {
      ev.preventDefault();
      const vals = Object.fromEntries(new FormData(el).entries());
      const req = fields.filter((f) => f.required && !String(vals[f.name] || "").trim());
      if (req.length) { formError(`Give ${req.map((f) => f.label.toLowerCase()).join(" and ")}.`); return; }
      finish({ vals, close: () => dlg.close(), error: formError });
    };
  });
}

function formError(text) {
  const b = $("#form-body .form-err");
  b.hidden = false;
  b.textContent = text;
}

/* Ask in a form, then act; a refusal shows in the form. */
async function ask(spec, action, args, mapVals) {
  if (!can()) { toast(NEED, true); return; }
  let got = await form(spec);
  while (got) {
    const done = READS_AGAIN.has(action) ? busy("Reading that file again…", { job: jobUrl() }) : null;
    try {
      const res = await post(api("/act"), { action, by: officer(), ...args, ...(mapVals ? mapVals(got.vals) : got.vals) },
        false, xjob(done));
      if (done) { done.ok(); done(); }
      got.close();
      if (res.next) S.pick = res.next;
      await load(false);
      return;
    } catch (e) {
      if (done) { done.fail(); done(); }
      got.error(e.refused || (e.error && e.error.what) || "Not recorded.");
      got = await new Promise((resolve) => {
        const el = $("#form-el");
        const dlg = $("#form");
        dlg.onclose = () => resolve(null);
        el.onsubmit = (ev) => {
          ev.preventDefault();
          resolve({ vals: Object.fromEntries(new FormData(el).entries()), close: () => dlg.close(), error: formError });
        };
      });
    }
  }
}

const REASON = (label = "Reason", placeholder = "") => ({ name: "reason", label, required: true, placeholder });

// ------------------------------------------------------------------ dialogs
function dialog(title, html, size = "") {
  $("#dlg").classList.toggle("dlg-small", size === "small");
  $("#dlg-title").textContent = title;
  $("#dlg").dataset.title = title;          // the English title: i18n.js may show another language
  $("#dlg-body").innerHTML = html;
  const d = $("#dlg");
  if (!d.open) d.showModal();
  $("#dlg-body").scrollTop = 0;
}

/* What a dialog shows once its answer arrives: only while that same dialog is still open, so a window closed while
   loading (or replaced by another) never pops back. */
function dlgFill(title, html) {
  if ($("#dlg").open && $("#dlg").dataset.title === title) dialog(title, html);
}

function checkHtml(k) {
  // a list (the files a ZIP held that were not taken): one line each, the file's name and why
  const items = (k.items || []).length ? `<ul class="check-items" translate="no">` + k.items.map((x) =>
    `<li><span class="mono">${esc(x.name)}</span><span class="why">${esc(x.why)}</span></li>`).join("") + "</ul>" : "";
  return `<div class="check${k.serious ? " serious" : ""}"><div>${w(k.word)}&ensp;<span class="msg" translate="no">` +
    `${esc(k.message)}</span></div>${items}${srcs(k.sources)}<details><summary>Cause and what to do</summary>` +
    `<dl class="facts"><dt>Likely cause</dt><dd translate="no">${esc(k.cause)}</dd><dt>What to do</dt>` +
    `<dd translate="no">${esc(k.todo)}</dd></dl>` +
    `</details></div>`;
}

async function openLog() {
  dialog("Process log", `<p class="small">Loading…</p>`);
  try {
    const l = await get(api("/log"));
    dlgFill("Process log", `<p class="lead">${plural(l.rows.length, "entry", "entries")}, newest first.&ensp;` +
      (l.chain_ok ? w({ w: "Chain intact", tone: "ok", hover: "Every line is chained to the one before it; nothing "
        + "was changed or cut." }) : w({ w: "Chain broken", tone: "serious", hover: "The log was changed or cut after "
        + "it was written." })) + `</p><p><a class="btn" href="${api("/process.html")}" download>` +
      `Download the process report</a></p>` + table(["When", "By", "What happened"], l.rows.map((r) =>
        `<tr><td class="small" style="white-space:nowrap">${esc(r.when)}</td><td>${w(r.by)}</td><td>` +
        `<span translate="no">${esc(r.text)}</span>${r.files ? `<div class="small">Files: <span translate="no">` +
        `${esc(r.files)}</span></div>` : ""}</td></tr>`)));
  } catch (e) { dlgFill("Process log", errorPanel(e)); }
}

async function openSource(src, page) {
  dialog("Source", `<p class="small">Loading…</p>`);
  try {
    const s = await get(api(`/source?s=${encodeURIComponent(JSON.stringify(src))}`));
    if (s.missing) { dlgFill("Source", `<p class="lead">${esc(s.missing)}</p>`); return; }
    let html = `<h3>${esc(s.place)}</h3><p class="small">${esc(s.evidence_id)}, ${esc(s.kind)}, added ` +
      `${esc(s.added)}<br>sha256 <span class="hash">${esc(s.sha)}</span></p>`;
    if (s.changed) {
      dlgFill("Source", html + `<p class="lead">${w({ w: "Serious", tone: "serious", hover: "" })}&ensp;` +
        `${esc(s.changed)}</p>`);
      return;
    }
    html += `<p><a class="btn small" href="${esc(s.download)}" download>Download the original file</a> ` +
      `<span class="small">The file as received, byte for byte.</span></p><div class="viewer">`;
    const v = s.view;
    if (v.type === "table") {
      if (v.hit) html += `<p class="say"><b>Row ${esc(v.hit_row)}:</b> <span translate="no">${v.hit.map(esc).join(" · ")}` +
        `</span></p>`;
      const width = Math.max(0, ...v.rows.map((r) => r[1].length));
      html += table(["Row", ...Array(width).fill("")], v.rows.map(([n, cells]) =>
        `<tr class="${n === v.hit_row ? "hit" : ""}" translate="no"><td class="small num">${esc(n)}</td>` +
        cells.map((c) => `<td>${esc(c)}</td>`).join("") + `</tr>`)) +
        (v.hit_row ? `<p class="small">The highlighted row is the one the value came from; row numbers are as shown `
          + `when the file is opened.</p>` : "");
    } else if (v.type === "picture") {
      html += `<img src="${esc(v.url)}" alt="The picture ${esc(s.file)}" style="max-width:min(560px,100%)">` +
        (v.boxed ? `<p class="small">The marigold box marks where the value was read.</p>` : "");
    } else if (v.type === "pdf") {
      const n = Math.min(Math.max(1, page || v.page), v.pages);
      const q = `?n=${n}` + (v.box ? `&box=${encodeURIComponent(v.box)}&src_page=${v.src_page || 1}` : "");
      html += (v.pages > 1 ? `<div class="row-btns" style="margin:0 0 10px">` +
        `<button type="button" class="btn small" data-pdf="${n - 1}" ${n <= 1 ? "disabled" : ""}>Previous page</button>` +
        `<span class="small">Page ${n} of ${v.pages}</span>` +
        `<button type="button" class="btn small" data-pdf="${n + 1}" ${n >= v.pages ? "disabled" : ""}>Next page` +
        `</button></div>` : "") + `<img src="${esc(v.url + q)}" alt="Page ${n} of ${esc(s.file)}">` +
        (v.box && n === (v.src_page || 1) ? `<p class="small">The box marks the row the value was read from.</p>`
          : v.src_page && n !== v.src_page ? `<p class="say">The value was read on page ${esc(v.src_page)}.</p>` : "");
    } else {
      html += `<p class="small">${esc(v.text)}</p>`;
    }
    dlgFill("Source", html + "</div>");
    $$("[data-pdf]", $("#dlg-body")).forEach((b) => b.addEventListener("click", () =>
      openSource(src, Number(b.dataset.pdf))));
  } catch (e) { dlgFill("Source", errorPanel(e)); }
}

function openPaper(n, title, file) {
  dialog("Paper", `<p class="lead">${esc(title)}</p><p class="small">As it would be saved now; download it for Word to `
    + `edit it. [verify] marks legal wording to check against the bare act and the SOP; [fill: ...] marks a fact to `
    + `add by hand.</p><p><a class="btn small" href="${api(`/paper/${n}/word`)}" download="${esc(file)}">Download for `
    + `Word</a></p><iframe class="paper-view" sandbox title="${esc(title)}"></iframe>`);
  fetch(api(`/paper/${n}`)).then((r) => (r.ok ? r.text() : Promise.reject(r))).then((html) => {
    const f = $("#dlg-body iframe.paper-view");
    if (f) f.srcdoc = html;                    // sandboxed, no scripts: the paper is only shown
  }).catch(() => { $("#dlg-body").insertAdjacentHTML("beforeend", `<p class="lead">This paper is not drafted any `
    + "more: the case changed. Close this and look again.</p>"); });
}

function openWords() {
  dialog("Words used", table(["Word", "Meaning"], S.words.map((x) => `<tr><td>${w(x)}</td><td>${esc(x.hover)}</td>` +
    `</tr>`)));
}

/* Developer: Reset alone (uv, 23 Dec: the truth-file table, the OCR engines and the counts were taken out). */
function openDev() {
  dialog("Developer", `<div class="dev-reset"><h3>Reset</h3><p class="small">Clears everything done on this website: ` +
    "every case goes back to Not started, with no readings, decisions or log. The work is moved aside, not deleted." +
    `</p><div class="row-btns"><button type="button" class="btn out" id="dev-reset">Reset every case</button></div>` +
    "</div>", "small");
}

/* Developer: every case back to Not started (POST /api/reset); the reading cache is set aside too. */
async function resetAll() {
  const got = await form({ title: "Reset every case", lead: "Every case goes back to Not started. Its readings, "
    + "decisions and log are moved aside (runs/_earlier), not deleted. The reading cache is set aside too, so every "
    + "picture is read again: this takes about as long as the first start.", fields: [],
  submit: "Reset every case", out: true });
  if (!got) return;
  const done = busy("Resetting every case…", { token: true, list: (js) => js.find((j) => j.kind === "reset") });
  try {
    const res = await post("/api/reset", {}, false, xjob(done));
    done.ok();
    done();
    got.close();
    $("#dlg").open && $("#dlg").close();
    toast(res.message);
    if (location.hash === "#/" || !location.hash) { if (await loadCases()) drawDesk(); } else location.hash = "#/";
  } catch (e) {
    done.fail();
    done();
    got.error(e.refused || (e.error && e.error.what) || "Not reset.");
  }
}

// ------------------------------------------------------------------ signing in, loading and routing
/* No session: the sign-in page. The name in every decision comes from the sign-in, on the server. */
function signedOut() {
  S.me = null;
  document.querySelectorAll("dialog[open]").forEach((d) => d.close());
  $("#site").hidden = true;
  $("#signin").hidden = false;
  $("#signin-form button[type=submit]").focus();   // the demo account is filled in for now
}

async function signIn(ev) {
  ev.preventDefault();
  const f = new FormData(ev.target);
  const err = $("#signin-err");
  err.hidden = true;
  try {
    const res = await post("/api/signin", { id: f.get("id"), password: f.get("password") });
    await enter(res.officer);
  } catch (e) {
    err.textContent = e.refused || "Not signed in.";
    err.hidden = false;
  }
}

async function enter(me) {
  S.me = me;
  $("#who-name").textContent = me.name;
  $("#who-place").textContent = me.station || "";
  $("#signin").hidden = true;
  $("#site").hidden = false;
  topSize();
  await formatsInfo();
  await load(true);
}

function route() {
  const m = location.hash.match(/^#\/([A-Za-z0-9_-]+)(?:\/([a-z]+))?/);
  return m ? { caseId: m[1], step: ORDER.includes(m[2]) ? m[2] : "files" } : {};
}

function go(step) {
  location.hash = `#/${S.caseId}/${step}`;
}

async function start() {
  window.addEventListener("hashchange", () => {     // another page, step or case: a dialog left open would show the old one
    document.querySelectorAll("dialog[open]").forEach((d) => d.close());
    if (S.me) load(true);
  });
  try {
    const me = await get("/api/me");
    await enter(me.officer);
  } catch (e) {
    if (!(e && e.signin)) { $("#signin").hidden = false; toast(e.refused || "The site did not answer.", true); }
  }
}

/* The cases page: every case folder, Not started until it is opened after the website started. */
async function loadCases() {
  try {
    const c = await get("/api/cases");
    S.cases = c.cases;
    S.words = c.words;
    if (c.skipped.length) {
      toast(`Case folders not opened: ${c.skipped.map((x) => `${x.folder} (${x.why})`).join("; ")}`, true);
    }
  } catch (e) { $("#case-list").innerHTML = errorPanel(e); return false; }
  return true;
}

/* Your cases: the one case that needs the officer most, the totals, then every case, most urgent first. */
const RANK = { serious: 0, review: 1, turn: 2, new: 3, done: 4 };
const FLAG = { serious: "serious", review: "review", turn: "your turn", new: "new", done: "done" };
const flagOf = (c) => (c.started ? c.next.flag : "new");
const inr = (paise) => `₹${Math.round(paise / 100).toLocaleString("en-IN")}`;
const FILTERS = [
  ["all", "All open", () => true],
  ["blocked", "Blocked by a check", (c) => ["serious", "review"].includes(flagOf(c))],
  ["approve", "Waiting for your approval", (c) => c.started && c.step_key === "approve"],
  ["report", "Report to save", (c) => c.started && c.step_key === "papers"],
];

function drawDesk() {
  document.title = "Your cases · Sakshya-Trail";
  const all = [...S.cases].sort((a, b) => RANK[flagOf(a)] - RANK[flagOf(b)]);
  const opened = all.filter((c) => c.started);
  const dates = [...new Set(all.map((c) => c.registered))];
  $("#desk-sub").textContent = `${plural(all.length, "open case")}${dates.length === 1 ? `, all registered on ${dates[0]}`
    : ""}. The case that needs you most is first.`;
  const top = all[0];
  $("#desk-now").innerHTML = !top || flagOf(top) === "serious" ? "" : band(
    top.started ? `FIR ${top.fir}: ${top.next.text}` : `FIR ${top.fir} is not started yet.`,
    `<a class="btn main" href="#/${esc(top.id)}/files">Open the case</a>`, "",
    top.started ? `${top.step_label}.` : "Open it to read its files; the reading is logged at that time.");
  const sum = (k) => opened.reduce((n, c) => n + (c[k] || 0), 0);
  const inCases = (k) => opened.filter((c) => c[k] > 0).length;
  const part = !opened.length ? ", shown once a case is opened"
    : opened.length < all.length ? `, in ${plural(opened.length, "opened case")}` : "";
  const money = (k) => (opened.length ? inr(sum(k)) : "–");
  $("#desk-totals").innerHTML =
    `<div><div class="fig">${all.length}</div><div class="fig-l">open cases, ${all.reduce((n, c) => n + c.victims, 0)}` +
    ` victims</div></div><div><div class="fig">${money("lost_paise")}</div><div class="fig-l">reported lost${part}` +
    `</div></div><div><div class="fig act">${money("held_paise")}</div><div class="fig-l">held with your approval, ` +
    `in ${plural(inCases("held_paise"), "case")}</div></div><div><div class="fig">${sum("readings_left")}</div>` +
    `<div class="fig-l">screenshot readings to check</div></div><div><div class="fig${sum("serious") ? " serious" : ""}">` +
    `${sum("serious")}</div><div class="fig-l">serious checks, in ${plural(inCases("serious"), "case")}</div></div>`;
  $("#desk-filters").innerHTML = FILTERS.map(([k, label, f]) => `<button class="tab" role="tab" data-filter="${k}" ` +
    `aria-selected="${S.filter === k}">${esc(label)}<span class="c">${all.filter(f).length}</span></button>`).join("");
  const q = $("#case-find").value.trim().toLowerCase();
  const keep = FILTERS.find((x) => x[0] === S.filter)[2];
  const rows = all.filter((c) => keep(c) && (!q || `${c.fir} ${c.name}`.toLowerCase().includes(q)));
  $("#case-list").innerHTML = rows.length ? rows.map(caseRow).join("")
    : `<li><p class="empty" style="padding:16px 20px">No case here.</p></li>`;
  const feed = opened.flatMap((c) => c.decisions.map((d) => ({ ...d, fir: c.fir })))
    .sort((a, b) => (a.ts < b.ts ? 1 : -1)).slice(0, 6);
  $("#desk-feed").innerHTML = feed.length ? feed.map((d) => `<li><span class="t">${esc(d.when)}</span><span>` +
    `${esc(d.text)}<span class="case">FIR ${esc(d.fir)}</span></span></li>`).join("")
    : `<li class="empty">No decisions yet. They appear here as you work.</li>`;
  const get = {};
  opened.forEach((c) => c.to_get.forEach((g) => { (get[g.name] = get[g.name] || { where: g.where, firs: [] }).firs.push(c.fir); }));
  $("#desk-get").innerHTML = Object.keys(get).length ? Object.entries(get).map(([n, g]) => `<li><span>${esc(n)}` +
    `<span class="muted"> · ${esc(g.where)}</span></span><span class="muted">FIR ${g.firs.map(esc).join(", FIR ")}` +
    `</span></li>`).join("") : `<li class="empty">None so far. Cases show theirs once opened.</li>`;
}

function caseRow(c) {
  const f = flagOf(c);
  const meta = [plural(c.victims, "victim"), plural(c.files, "file")].concat(c.started
    ? [`${plural(c.accounts, "account")} traced`] : []).join(" · ");
  const prog = (c.marks || ["", "", "", "", "", ""]).map((m) => `<span class="${m}"></span>`).join("");
  return `<li><div class="case-row${f === "serious" ? " serious" : c.held_paise ? " ready" : ""}"><div>` +
    `<div class="c-fir">FIR ${esc(c.fir)}</div><div class="c-name" translate="no"><a href="#/${esc(c.id)}/files">${esc(c.name)}</a>` +
    `</div><div class="c-meta">${esc(meta)}</div><button type="button" class="btn small out c-remove" ` +
    `data-remove-case="${esc(c.id)}" style="margin-top:8px">Remove case</button></div><div><div class="col-k">` +
    `${c.started ? `Step ${c.step_no} of ` +
    `${c.steps}` : "Not started"}</div><div class="prog" aria-hidden="true">${prog}</div><div class="prog-l">` +
    `${esc(c.started ? c.step_label : "Files not read yet")}</div></div><div><div class="col-k">Money</div>` +
    `<dl class="money"><dt>Lost</dt><dd>${esc(c.started ? c.lost : "–")}</dd><dt>Held</dt><dd${c.held_paise
      ? ' class="held"' : ""}>${esc(c.started ? c.held : "–")}</dd></dl></div><div class="next"><span class="flag ${f}">` +
    `${FLAG[f]}</span>${esc(c.started ? c.next.text : "Open it to read its files.")}<span class="when">${c.started &&
      c.last ? `Last change ${esc(c.last.when)}, by ${esc(c.last.by)}` : "Not opened since the website started"}` +
    `</span></div></div></li>`;
}

/* Remove a case (app/case.remove_case): it leaves the Cases page; its folder and all its work move to the removed
   cases folder (code/data/removed_cases). Nothing is deleted; moving the folder back brings the case back. */
async function removeCase(id) {
  if (!can()) { toast(NEED, true); return; }
  const c = S.cases.find((x) => x.id === id);
  if (!c) return;
  let got = await form({ title: "Remove this case?", submit: "Remove the case", out: true,
    lead: `FIR ${c.fir}, ${c.name}. It leaves the Cases page. Its folder and all its work (readings, decisions, ` +
      "log) move to the removed cases folder, code/data/removed_cases. Nothing is deleted: moving the folder back " +
      "into the cases folder brings the case back.",
    fields: [{ name: "reason", label: "Reason", hint: "optional", placeholder: "For example: added twice" }] });
  while (got) {
    try {
      const res = await post("/api/remove_case", { case_id: id, reason: got.vals.reason || "" });
      got.close();
      toast(res.message);
      if (await loadCases()) drawDesk();
      return;
    } catch (e) {
      got.error(e.refused || (e.error && e.error.what) || "Not removed.");
      got = await new Promise((resolve) => {
        const el = $("#form-el");
        const dlg = $("#form");
        dlg.onclose = () => resolve(null);
        el.onsubmit = (ev) => {
          ev.preventDefault();
          resolve({ vals: Object.fromEntries(new FormData(el).entries()), close: () => dlg.close(), error: formError });
        };
      });
    }
  }
}

/* Open a new case (web/incoming.py): the browser's own folder picker opens; the picked folder's case files are sent
   one at a time to a holding folder (runs/_picked), the officer types the FIR details, and the server copies them
   into the case folder with its case_meta.json and logs who added it. The case then shows as Not started. A file of a
   type a case does not take (a video) is not sent and is named with the reason; files the computer made are skipped. */

/* One button, one place to bring the files (uv, 23 Dec): a browser's picker takes either a folder or files, never
   both, so "Open a new case" opens a drop area that takes files, a folder or a ZIP dropped together, with "Choose
   files" and "Choose a folder" for the pickers. One folder alone names the case; anything else gets an automatic name. */
function openNewCase() {
  if (!can()) { toast(NEED, true); return; }
  dialog("Open a new case", `<p class="small">Bring the case files in: single files, a whole folder or a ZIP. ` +
    "What each file is (statement, complaint, trail report, screenshot) is worked out when the case is read.</p>" +
    `<div class="drop-area" id="nc-drop" tabindex="0" aria-label="Drop files or a folder here">` +
    `<p class="drop-big">Drop files or a folder here</p><p class="small">or</p><div class="row-btns drop-btns">` +
    `<button type="button" class="btn main" id="nc-files">Choose files</button>` +
    `<button type="button" class="btn" id="nc-folder">Choose a folder</button></div></div>`);
  const zone = $("#nc-drop");
  const go = (files, top) => { $("#dlg").close(); newCase(files, top); };
  $("#nc-files").addEventListener("click", () => pickCase(true, go));
  $("#nc-folder").addEventListener("click", () => pickCase(false, go));
  ["dragenter", "dragover"].forEach((t) => zone.addEventListener(t, (ev) => {
    ev.preventDefault();
    ev.dataTransfer.dropEffect = "copy";
    zone.classList.add("over");
  }));
  zone.addEventListener("dragleave", (ev) => { if (!zone.contains(ev.relatedTarget)) zone.classList.remove("over"); });
  zone.addEventListener("drop", async (ev) => {
    ev.preventDefault();
    zone.classList.remove("over");
    const { files, top } = await droppedFiles(ev.dataTransfer);
    if (files.length) go(files, top);
  });
}

function pickCase(loose, then) {           // loose: one or more files; else a folder (its name names the case)
  const inp = document.createElement("input");
  inp.type = "file";
  inp.multiple = true;
  inp.webkitdirectory = !loose;
  inp.className = "visually-hidden";
  inp.addEventListener("change", () => {
    const picked = [...inp.files];
    inp.remove();
    if (!picked.length) return;
    const top = loose ? "" : picked[0].webkitRelativePath.split("/")[0];
    then(picked.map((f) => ({ f, rel: loose ? f.name : f.webkitRelativePath.split("/").slice(1).join("/") })), top);
  });
  inp.addEventListener("cancel", () => inp.remove());
  document.body.append(inp);
  inp.click();
}

/* What was dropped, as {f, rel}: folders walked to the end (a browser lists a folder 100 entries at a time). The
   entries are taken before any wait: the browser empties a drop's list once the handler yields. */
async function droppedFiles(dt) {
  const entries = [...dt.items].filter((i) => i.kind === "file").map((i) => i.webkitGetAsEntry && i.webkitGetAsEntry())
    .filter(Boolean);
  if (!entries.length) return { files: [...dt.files].map((f) => ({ f, rel: f.name })), top: "" };
  const out = [];
  const fileOf = (entry) => new Promise((resolve, reject) => entry.file(resolve, reject));
  async function walk(entry, at) {
    if (entry.isFile) { out.push({ f: await fileOf(entry), rel: at + entry.name }); return; }
    const reader = entry.createReader();
    for (;;) {
      const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
      if (!batch.length) break;
      for (const e of batch) await walk(e, `${at}${entry.name}/`);
    }
  }
  const one = entries.length === 1 && entries[0].isDirectory;
  if (one) {                                       // one folder: the case is named after it, paths inside it
    const reader = entries[0].createReader();
    for (;;) {
      const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
      if (!batch.length) break;
      for (const e of batch) await walk(e, "");
    }
    return { files: out, top: entries[0].name };
  }
  for (const e of entries) await walk(e, "");
  return { files: out, top: "" };
}

async function newCase(picked, top = "") {
  if (!picked.length) return;
  await formatsInfo();
  let id = top.replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^[_-]+|_+$/g, "").slice(0, 64);
  const notes = [];
  const files = [];
  picked.forEach(({ f, rel }) => {
    if (!rel || rel === "case_meta.json" || isJunk(rel)) return;
    const why = refusalOf(rel);
    if (why) notes.push(`${rel}: not added (${why})`);
    else files.push({ f, rel });
  });
  if (!files.length) {
    toast(`${top || "The picked files"}: no case files (complaints, statements, trail reports, screenshots).`, true);
    if (notes.length) toast(notes.join(" "), true);
    return;
  }
  let look;
  const done = busy("Copying the folder's files…", { count: true });
  const bytes = files.reduce((n, { f }) => n + f.size, 0);
  let sent = 0;
  try {
    id = (await post(`/api/incoming/start?folder=${encodeURIComponent(id)}`, {})).started;
    for (const [i, { f, rel }] of files.entries()) {
      done.count(i + 1, files.length, sent, bytes);
      try {
        await post(`/api/incoming/file?folder=${encodeURIComponent(id)}&path=${encodeURIComponent(rel)}`, f, true);
      } catch (e) {
        notes.push(e.refused && e.refused.startsWith(rel) ? e.refused : `${rel}: not added (${e.refused || "error"})`);
      }
      sent += f.size;
    }
    look = await get(`/api/incoming/look?folder=${encodeURIComponent(id)}`);
  } catch (e) {
    toast(e.refused || (e.error && e.error.what) || "Not added.", true);
    return;
  } finally { done(); }
  if (notes.length) toast(notes.join(" "), true);
  const d = look.defaults || {};
  const kinds = Object.entries(look.kinds).map(([k, n]) => `${n} ${k}${n === 1 ? "" : "s"}`).join(", ");
  const spec = {
    title: "Open a new case", wide: true, submit: "Add the case", cls: "nc-grid",
    lead: "Type the FIR details. The folder's files are copied into the case folder as they are; the case is then "
      + "read when you open it. Your name is recorded.",
    fields: [
      { html: `<input type="hidden" name="folder" value="${esc(id)}"><p class="nc-folder"><b translate="no">` +
        `${esc(id)}</b> · ${esc(plural(look.files, "file"))}<br><span class="small" translate="no">${esc(kinds)}` +
        `</span></p>` },
      { name: "display_name", label: "Short name for the case", placeholder: "For example: share trading fraud, three victims" },
      { name: "fir_no", label: "FIR number", value: d.fir_no, required: true },
      { name: "fir_year", label: "FIR year", value: String(d.fir_year || ""), required: true },
      { name: "fir_date", label: "FIR date", value: d.fir_date, hint: "Year first: 2026-12-18", required: true },
      { name: "ncrp_ack_nos", label: "NCRP acknowledgement numbers", value: look.acks.join(", "),
        hint: look.acks.length ? "14 digits each, one per victim; read from the complaints, check them"
          : "None found in the files. Leave empty and a placeholder number is filled in and marked" },
      { name: "offence_sections", label: "Offence sections", value: d.offence_sections, hint: "Separated by commas" },
      { name: "police_station", label: "Police station", value: d.police_station, required: true },
      { name: "district", label: "District", value: d.district, required: true },
      { name: "state", label: "State", value: d.state, required: true },
      { name: "io_rank", label: "IO rank", value: d.io_rank, required: true },
      { name: "io_name", label: "IO name", value: d.io_name, required: true },
    ],
  };
  let got = await form(spec);
  while (got) {
    try {
      const res = await post("/api/incoming/add", got.vals);
      got.close();
      toast(res.message);
      if (await loadCases()) drawDesk();
      return;
    } catch (e) {
      got.error(e.refused || (e.error && e.error.what) || "Not added.");
      got = await new Promise((resolve) => {
        $("#form").onclose = () => resolve(null);
        $("#form-el").onsubmit = (ev) => {
          ev.preventDefault();
          resolve({ vals: Object.fromEntries(new FormData($("#form-el")).entries()), close: () => $("#form").close(),
            error: formError });
        };
      });
    }
  }
}

async function load(nav) {
  const r = route();
  const onCases = !r.caseId;
  $("#cases-view").hidden = !onCases;
  $("#case-view").hidden = onCases;
  $("#crumb").hidden = onCases;
  $("#case-tools").hidden = onCases;
  if (onCases || !S.cases.length) {
    await attachRunning();
    if (!(await loadCases())) return;
  }
  $("#signout").hidden = !onCases;
  $("#who-place").hidden = !onCases;
  if (onCases) {
    S.caseId = null;
    drawDesk();
    if (nav) window.scrollTo(0, 0);
    return;
  }
  if (!S.cases.some((x) => x.id === r.caseId)) { location.hash = "#/"; return; }
  const caseId = r.caseId;
  const step = r.step || "files";
  if (!location.hash.includes(`/${step}`)) { history.replaceState(null, "", `#/${caseId}/${step}`); }
  const switched = caseId !== S.caseId;
  if (switched) {
    S.caseId = caseId;
    Object.assign(S, { pick: null, row: null, victim: null, focus: null, pay: null, tab: "court", sel: null });
    const c = S.cases.find((x) => x.id === caseId);
    $("#crumb-case").textContent = `FIR ${c.fir} · ${c.name}`;
  }
  if (step !== S.step) { S.row = null; S.sel = null; }
  S.step = step;
  const seq = (S.seq = (S.seq || 0) + 1);   // a later load wins: an older answer is never drawn on a newer step
  let done = null;
  if (switched) {
    try {
      const o = await get(api("/opening"));
      done = busy(o.message, { job: jobUrl(caseId) });
    } catch { done = busy("Loading…", { job: jobUrl(caseId) }); }
  }
  try {
    const q = step === "trail" && S.victim ? `?victim=${encodeURIComponent(S.victim)}` : "";
    const res = await get(api(`/step/${step}${q}`), xjob(done));
    if (done) done.ok();
    if (seq !== S.seq) return;
    S.head = res.head;
    S.body = res.body;
    draw();
    if (nav) { window.scrollTo(0, 0); }
  } catch (e) {
    if (done) done.fail();
    if (seq === S.seq) $("#step").innerHTML = errorPanel(e);
  } finally { if (done) done(); }
}

// ------------------------------------------------------------------ the frame
function draw() {
  const h = S.head;
  document.title = `${name(S.step)}: ${h.title} · Sakshya-Trail`;
  $("#steps").innerHTML = h.steps.map((s, i) => {
    const cls = [s.key === S.step ? "here" : "", s.word.w === "Done" ? "done" : "", s.word.w === "Waiting" ? "wait" : ""];
    return `<li class="${cls.join(" ")}"><button type="button" data-go="${s.key}" title="${esc(s.hover)}"` +
      `${s.key === S.step ? ' aria-current="step"' : ""}><span class="n">${i + 1}</span>` +
      `<span class="name">${esc(s.name)}</span>${w(s.word)}</button></li>`;
  }).join("");
  $("#case-head").innerHTML = `<h1>${esc(h.facts[0].label)}</h1><div class="bits">` +
    `<span><b>${plural(h.victims, "victim")}</b>, ${esc(h.lost)} lost</span>` +
    `<span>${esc(h.facts[3].label)}</span><span>${esc(h.facts[4].label)}</span>` +
    (h.provisional ? w({ w: "Provisional", tone: "serious", hover: "A serious check is open: holds and papers are "
      + "drafts until it is resolved." }) : "") +
    `<span class="synthetic" title="Every file in this case is made up for testing and the demo">Synthetic data` +
    `</span></div><span class="more"><button type="button" class="chip" id="case-details">Case details</button></span>`;
  const state = stepOf(S.step);
  const blocked = state.blocked_by && (S.step !== "approve" || ["files", "readings"].includes(state.go));
  $("#now").innerHTML = blocked ? band(`This step waits for ${state.blocked_by}.`, btn(`Go to ${name(state.go)}`,
    `data-go="${state.go}"`, "main", false), "") : (NOW[S.step]() ? band(...NOW[S.step]()) : "");
  $("#step").innerHTML = blocked ? stepTitle() + `<p class="lead">Finish the earlier step first: the numbers here ` +
    `are worked out from it.</p>` : STEPS[S.step]();
  drawFoot(state);
  AFTER[S.step] && !blocked && AFTER[S.step]();
}

/* The band under the header: what to do now, or that the step is done. There is no red "Look first" band (uv,
   23 Dec): a check shows on the file it is about (web/check_place.py), not in a band; an action that was urgent
   (an approval gone stale, a file changed) is an ordinary "Now". */
function band(text, button = "", tone = "", sub = "") {
  if (tone === "serious") tone = "";
  return `<div class="now-band ${tone}"><span class="now-k">${tone === "done" ? "Done" : "Now"}</span><div class="now-text">${esc(text)}${sub ? `<small>${esc(sub)}</small>` : ""}</div>` +
    `${button}</div>`;
}

const ABOUT = {
  files: "Every file of the case, kept as received with its sha256. The app reads only new or changed files and reuses "
    + "what it has already read.",
  readings: "What the app read from each file. Look over the statements and reports; confirm each payment read from a "
    + "screenshot. The money trail opens once those are confirmed.",
  trail: "The path of the money: victims on the left, the last accounts and cash exits on the right. Click an account "
    + "to follow its money; pick a payment to open its source.",
  approve: "Confirm which payments are the victims', then approve the hold on each account: the amount to keep frozen "
    + "under s.106 BNSS. The report and papers use approved holds only.",
  papers: "Two parts: the report for the court (what was traced and held, and the papers to send), and the files with "
    + "their hashes, who added them and every decision taken.",
  split: "How the money held could be shared among the victims under both SOP rules (Annexure V). This is only a "
    + "recommendation: the court decides, or the SP/DCP approves an interim release under s.106(3) BNSS.",
};

function stepTitle() {
  return `<div class="step-title"><h1>${esc(name(S.step))}</h1>${info(ABOUT[S.step], "About this step")}</div>`;
}

function drawFoot(state) {
  const i = ORDER.indexOf(S.step);
  const ready = state.word.w === "Done" || (S.step === "trail" && S.body && S.body.payments && S.body.payments.length);
  $("#foot").innerHTML = (i > 0 ? btn(`Back: ${name(ORDER[i - 1])}`, `data-go="${ORDER[i - 1]}"`, "", false) : "<span></span>")
    + (i < ORDER.length - 1 ? btn(`Next: ${name(ORDER[i + 1])}`, `data-go="${ORDER[i + 1]}"`, ready ? "main" : "", false)
      : "");
}

/* Case details: what does not change while the officer works (FIR, station, IO, sections, NCRP, revision). */
function openDetails() {
  const h = S.head;
  dialog("Case details", `<p class="lead">${esc(h.title)}</p>` + h.facts.map((f) =>
    `<div class="check"><p class="msg"><b>${esc(f.label)}</b></p>` + (f.rows.length ? `<dl class="facts">` +
      f.rows.map(([k, val]) => val ? `<dt>${esc(k)}</dt><dd>${esc(val)}</dd>`
        : `<dt></dt><dd class="${f.mono ? "mono" : ""}">${esc(k)}</dd>`).join("") + `</dl>` : "") +
    `<p class="small">${esc(f.about)}</p></div>`).join("") +
    `<p class="small">Revision ${h.revision}: it goes up with every new file and every correction.</p>`);
}

// ------------------------------------------------------------------ "Now": the one thing to do on each step
const nextBtn = (key) => btn(`Next: ${name(key)}`, `data-go="${key}"`, "main", false);

const NOW = {
  files() {
    const b = S.body;
    if (b.pending.length) {
      return [`${plural(b.pending.length, "new file")} waiting to be read.`, btn("Read new files",
        `data-do="read_new"`, "main", false), "", b.pending.slice(0, 4).map((p) => p.file).join(", ") +
        (b.pending.length > 4 ? ` and ${b.pending.length - 4} more` : "")];
    }
    if (!b.rows.length) return ["Add the case files: the statements, the trail report and any screenshots.", "", ""];
    const s = stepOf("files");
    if (s && s.word && s.word.w === "Needs review") {   // a file gave nothing or could not be sorted: never "done"
      const first = b.rows.find((r) => !r.removed && ["Unsure", "Not read"].includes(r.status.w));
      return [s.hover, first && first.id !== S.sel ? btn(`Look at ${first.file.split("/").pop()}`,
        `data-sel="${esc(first.id)}"`, "main", false) : nextBtn("readings"), ""];
    }
    return [`${plural(b.rows.filter((r) => !r.removed).length, "file")} in the case, each hashed when it was added.`,
      nextBtn("readings"), "done"];
  },
  readings() {
    const b = S.body;
    if (b.left) {
      const f = b.files.find((x) => x.open);
      return [`${plural(b.left, "screenshot reading")} to confirm before the money trail opens.`,
        f && f.id !== S.pick ? btn(`Open ${f.file}`, `data-pick="${esc(f.id)}"`, "main", false) : "", "",
        `${b.counted || `${b.total - b.left} of ${b.total} confirmed.`} Compare each value with the picture, then confirm, correct or reject.`];
    }
    return [b.total ? "Every screenshot reading is checked." : "No screenshots to confirm. Look over each file, then "
      + "go on to the money trail.", nextBtn("trail"), "done"];
  },
  trail() {
    const b = S.body;
    if (!b.payments.length) return ["No payments were found in the files read so far: add a statement or the trail "
      + "report.", btn("Go to Files", `data-go="files"`, "main", false), ""];
    const held = b.graph.nodes.some((n) => n.hold);
    return [`${plural(b.payments.length, "payment")} traced.` + (held ? " Green boxes still hold victims' money." : ""),
      nextBtn("approve"), "", held ? "Click an account to follow only its money; click it again to see the whole trail."
        : "The money to hold is worked out once the victims' payments are confirmed in step 4, Approve. Click an "
        + "account to follow only its money."];
  },
  approve() {
    const b = S.body;
    if (b.unsettled) return [`Confirm ${plural(b.unsettled, "victim payment")}, then approve the holds.`,
      btn("Confirm every payment", `data-do="confirm_all_payments"`, "main"), "",
      "The holds count only confirmed payments, so a hold approved now could leave a victim out."];
    const stale = b.holds.filter((h) => h.raw === "stale");
    if (stale.length) return [`${plural(stale.length, "approval")} went stale: a later file or correction changed the `
      + "numbers. Approve again.", btn("Show it", `data-jump="hold-${esc(stale[0].id)}"`, "main", false), "serious"];
    const open = b.holds.filter((x) => x.raw === "proposed").sort((x, y) => y.paise - x.paise);
    if (open.length) return [`${plural(open.length, "hold")} to approve or reject. Largest first: ${open[0].name}, `
      + `${open[0].amount}.`, btn("Show it", `data-jump="hold-${esc(open[0].id)}"`, "main", false), ""];
    if (!b.holds.length) return ["No account has victims' money to hold.", nextBtn("papers"), "done"];
    return [`Every payment and hold is decided: ${b.approved_total} approved to hold.`, nextBtn("papers"), "done"];
  },
  papers() {
    const b = S.body;
    if (b.hashes.changed) return [`${plural(b.hashes.changed, "case file")} changed or went missing since it was `
      + "added. The papers are provisional.", btn("See files and hashes", `data-tab="files"`, "", false), "serious"];
    if (!b.papers) return ["The files, hashes and log are ready. The report for the court is drafted once a hold is "
      + "approved.", btn("Go to Approve", `data-go="approve"`, "main", false), ""];
    const s = stepOf("papers");
    if (s.word.w === "Done") return [s.hover, nextBtn("split"), "done", "The recommendation to the court is optional."];
    const why = b.papers.reasons.length;
    return [s.hover, btn("Save the papers", `data-do="save_papers"`, "main"), s.word.w === "Needs review" ? "serious"
      : "", (why ? `They are provisional for now: ${plural(why, "reason")} under Papers to send. ` : "")
      + "Read each paper first. Saving writes them into the case folder, each with its sha256 in the log."];
  },
  split() {
    const b = S.body;
    if (b.chosen) return null;        // a rule is recommended: no banner (the page shows which, and it can be changed)
    return ["Optional: recommend how the held money is shared among the victims.", "", "",
      "Both rules hold the same amount; they differ only in which victim gets what. The court decides."];
  },
};

// ------------------------------------------------------------------ step 1: files
const STEPS = {};
const AFTER = {};

STEPS.files = () => {
  const b = S.body;
  const rows = b.rows.map((r) => `<tr class="pick${S.sel === r.id ? " sel" : ""}" data-sel="${esc(r.id)}" tabindex="0">` +
    `<td class="strong">${esc(r.file)}</td><td>${esc(r.kind)}</td><td>${w(r.status)}</td>` +
    `<td class="num">${esc(r.size)}</td><td class="small nw">${esc(r.added)}</td>` +
    `<td><span class="mono" title="${esc(r.sha)}">${esc(r.sha.slice(0, 12))}</span></td></tr>`).concat(
    b.pending.map((p) => `<tr class="focus-row"><td class="strong">${esc(p.file)}</td><td></td><td>${w(p.status)}</td>` +
      `<td class="num">${esc(p.size)}</td><td></td><td></td></tr>`));
  const pick = b.rows.find((r) => r.id === S.sel);
  let detail = `<p class="small" style="margin:12px 0 0">Pick a file to open it, set what it is, or remove it.</p>`;
  if (pick) {
    detail = `<div class="strip" style="margin:14px 0 0"><b>${esc(pick.file)}</b> (${esc(pick.id)}), ${w(pick.status)}` +
      `<div class="small">sha256 <span class="hash">${esc(pick.sha)}</span></div><div class="row-btns">` +
      `<button type="button" class="btn" data-src="${J(pick.src)}">Open</button>` +
      (pick.removed ? "" : btn("Set what it is", `data-kind="${esc(pick.id)}"`) +
        btn("Remove from the case", `data-remove="${esc(pick.id)}"`, "out")) + `</div>${pick.removed ? "" : need()}</div>`;
  }
  return stepTitle() + `<div class="panel">` + (rows.length ? table(["File", "Type", "Status", "Size", "Added",
    "SHA-256"], rows, { num: [3] }) + detail : `<p class="lead">No files yet. Add the statements, the trail report and `
    + `any screenshots below.</p>`) + `</div><div class="panel"><div class="sec"><h2>Add files</h2>` +
    info("The app copies each file into the case and hashes it. Nothing leaves this computer.", "About adding files") +
    `</div><p class="small">Statements, complaints, the trail report and screenshots: pictures (iPhone too), PDF, Excel, ` +
    `CSV, Word, text, emails, ZIP or 7Z (taken apart when read). Videos are not taken. Up to ${b.max_mb} MB each.</p>` +
    `<label class="btn" style="width:max-content">Choose files<input type="file" id="upload" multiple ` +
    `accept="${esc(acceptAttr())}" class="visually-hidden"></label></div>`;
};

AFTER.files = () => {
  const up = $("#upload");
  if (up) up.addEventListener("change", async () => {
    const notes = [];
    const done = busy("Copying and hashing…", { count: true });
    const list = [...up.files];
    const bytes = list.reduce((n, f) => n + f.size, 0);
    let sent = 0;
    try {
      for (const [i, f] of list.entries()) {
        done.count(i + 1, list.length, sent, bytes);
        const why = refusalOf(f.name);
        if (why) { notes.push(`${f.name}: not added (${why})`); sent += f.size; continue; }
        try {
          const r = await post(api(`/upload?name=${encodeURIComponent(f.name)}&by=${encodeURIComponent(officer())}`),
            f, true);
          if (!r.saved) notes.push(r.message.startsWith(f.name) ? r.message : `${f.name}: ${r.message}`);
        } catch (e) { notes.push(`${f.name}: not added (${e.refused || "error"})`); }
        sent += f.size;
      }
    } finally { done(); }
    if (notes.length) toast(notes.join(" "), true);
    await load(false);
  });
};

// ------------------------------------------------------------------ step 2: readings
STEPS.readings = () => {
  const b = S.body;
  if (!b.files.length) return stepTitle() + `<p class="lead">No files in the case yet.</p>`;
  if (!S.pick || !b.files.some((f) => f.id === S.pick)) S.pick = b.first;
  const list = b.files.map((f) => `<li class="${f.id === S.pick ? "cur" : ""}${f.open ? " open" : ""}">` +
    `<button type="button" data-pick="${esc(f.id)}" title="${esc(f.path)}"${f.id === S.pick ? ' aria-current="true"'
      : ""}><div class="fn">${esc(f.file)}</div><div class="fk">${esc(f.kind)} ${w(f.state)}</div></button></li>`);
  return stepTitle() + `<div class="readings"><ul class="flist" style="list-style:none;margin:0" aria-label="Files">` +
    `${list.join("")}</ul><div class="rpanel panel" id="rpanel"><p class="small">Loading…</p></div></div>` +
    `<div class="panel" id="whois"><p class="small">Loading…</p></div>`;
};

AFTER.readings = () => { if (S.body.files.length) { loadPanel(); loadWhois(); } };

/* Who is the victim (whois.py): files with no backstory (a statement alone) do not say whose money it is. The
   officer finds the victim's payment among everything read (by UTR, account, name, amount or date; suggestions
   with their reasons) and names it; the trail and the holds then follow it. Suggestions are a reading aid only. */
async function loadWhois() {
  const box = $("#whois");
  if (!box) return;
  const w = S.who && S.who.caseId === S.caseId ? S.who
    : (S.who = { caseId: S.caseId, q: "", side: "in", from: 0, guess: false });
  let d;
  try {
    d = await get(api(`/whois?q=${encodeURIComponent(w.q)}&side=${w.side}&from=${w.from}&guess=${w.guess ? 1 : 0}`));
  } catch (e) { box.innerHTML = `<p class="small">${esc(e.refused || "Not available.")}</p>`; return; }
  if (!box.isConnected) return;
  const sit = d.situation;
  const named = (r) => r.state ? `<span class="w w-ok">${esc(r.state)}</span>`
    : btn("Victim's payment", `data-whois="${esc(r.id)}"`, "", true);
  const head = ["When", "", "Other party, as printed", "Amount", "UTR"];
  const line = (r, last) => `<tr><td class="small" style="white-space:nowrap">${esc(r.when)}</td>` +
    `<td class="small">${r.side === "in" ? "In" : r.side === "out" ? "Out" : "Between"}</td><td>${esc(r.other)}</td>` +
    `<td class="num">${esc(r.amount)}</td><td><span class="mono">${esc(r.utr)}</span>` +
    (r.status ? ` <span class="w">${esc(r.status)}</span>` : "") + `</td><td class="small">${last}</td>` +
    `<td>${named(r)}</td></tr>`;
  const sideBtn = (k, label) => `<button type="button" class="pill" data-who-side="${k}" aria-pressed="${w.side === k}">` +
    `${label}</button>`;
  const more = d.total > d.from + d.page;
  box.innerHTML = `<div class="sec"><h2>Who is the victim?</h2>` +
    info("A victim is known from a complaint, a trail report, or you. When the files do not say whose money it is "
      + "(a bank statement alone), find the victim's payment here and name it. The suggestions are fixed rules with "
      + "their reasons: a reading aid, never a finding. Nothing is held until a payment is named.", "About naming the victim") +
    `</div><div class="lined${sit.state === "none" ? " warn" : ""}" style="margin:0 0 14px"><p>${esc(sit.words)}</p></div>` +
    (!d.guessed ? `<div class="trail-tools" style="margin:0 0 12px"><button type="button" class="btn" ` +
      `data-who-guess="1">Guess for me</button><span class="small">Shows the payments that look like a victim's, ` +
      `with the reasons. A guess only: you name the payment.</span></div>` :
      `<div class="sec"><h3>Guesses</h3><button type="button" class="btn small ghost" data-who-guess="0">` +
      `Hide the guesses</button></div>` +
      d.holders.map((h) => `<p class="small"><b>${esc(h.account)}</b>: ${esc(h.facts.join(" "))} ${esc(h.pattern)}</p>`).join("") +
      `<div class="trail-tools" style="margin:12px 0"><span class="small">Whose statement is it?</span>` +
      sideBtn("in", "It received the fraud money: look at money in") +
      sideBtn("out", "It is the victim's own: look at money out") + `</div>` +
      (d.suggest.length ? `<div class="sec"><h3>Look at these first</h3></div>` +
        table([...head, "Why", ""], d.suggest.map((r) => line(r, esc(r.reasons.join("; "))))) :
        `<p class="small">No payment meets two of the suggestion rules on this side.</p>`)) +
    `<div class="sec" style="margin-top:16px"><h3>Find a payment</h3></div>` +
    `<form id="who-find" class="trail-tools" style="margin:0 0 10px"><input type="search" name="q" value="${esc(w.q)}" ` +
    `placeholder="UTR, account, name, amount or date" aria-label="Find a payment" style="min-width:320px">` +
    `<button type="submit" class="btn">Find</button><span class="small">${esc(plural(d.total, "payment"))}` +
    `${d.total > d.page ? `, ${d.from + 1} to ${Math.min(d.total, d.from + d.page)}` : ""}</span>` +
    (d.from ? `<button type="button" class="btn small ghost" data-who-page="-1">Previous</button>` : "") +
    (more ? `<button type="button" class="btn small ghost" data-who-page="1">Next</button>` : "") + `</form>` +
    (d.rows.length ? table([...head, "Balance after", ""], d.rows.map((r) => line(r, esc(r.balance))), { num: [3] })
      : `<p class="small">No payment holds those words.</p>`);
  const rows = new Map([...d.suggest, ...d.rows].map((r) => [r.id, r]));
  $("#who-find").onsubmit = (ev) => {
    ev.preventDefault();
    w.q = new FormData(ev.target).get("q") || ""; w.from = 0; loadWhois();
  };
  box.onclick = (ev) => {
    const gb = ev.target.closest("[data-who-guess]");
    if (gb) { w.guess = gb.dataset.whoGuess === "1"; loadWhois(); return; }
    const s = ev.target.closest("[data-who-side]");
    if (s) { w.side = s.dataset.whoSide; w.from = 0; loadWhois(); return; }
    const pg = ev.target.closest("[data-who-page]");
    if (pg) { w.from = Math.max(0, w.from + Number(pg.dataset.whoPage) * d.page); loadWhois(); return; }
    const b = ev.target.closest("[data-whois]");
    if (!b) return;
    const r = rows.get(b.dataset.whois);
    const empty = sit.victims.find((x) => !x.payments);
    ask({ title: "Name the victim's payment", wide: false, submit: "Name it",
      lead: `${r.amount}, ${r.when}, ${r.side === "in" ? "paid in by" : "paid out to"} ${r.other}` +
        (r.utr ? ` (UTR ${r.utr})` : "") + ". The trail and the holds will follow this payment. You can withdraw it in " +
        "step 4, Approve.",
      fields: [{ type: "select", name: "victim_id", label: "Whose payment", value: empty ? empty.id : "",
        options: [{ value: "", label: "A new victim" }, ...sit.victims.map((x) => ({ value: x.id,
          label: `${x.name}${x.payments ? ` (${plural(x.payments, "payment")} named)` : " (no payment yet)"}` }))] },
      { name: "label", label: "The victim's name, for a new victim", hint: "optional",
        placeholder: r.side === "in" ? r.other : "Victim" }] }, "name_victim", { transfer_id: r.id });
  };
}

async function loadPanel() {
  const box = $("#rpanel");
  const pick = S.pick;
  try {
    const p = await get(api(`/reading/${encodeURIComponent(pick)}`));
    if (pick !== S.pick || !box.isConnected) return;   // another file was opened meanwhile
    S.panel = p;
    box.innerHTML = PANELS[p.type](p);
    if (S.toPanel) { S.toPanel = false; box.scrollIntoView({ block: "start" }); }
  } catch (e) { if (pick === S.pick && box.isConnected) box.innerHTML = errorPanel(e); }
}

const ptitle = (p) => `<div class="sec"><h2 style="overflow-wrap:anywhere">${esc(p.file)}</h2>${w(p.state)}</div>`;
const checks = (list) => (list || []).map(checkHtml).join("");
const openFile = (p, label = "Open the file") => `<button type="button" class="btn small" data-src="${J(p.src)}">` +
  `${esc(label)}</button>`;

function rowsTable(t) {
  if (!t.rows.length) return `<p class="small">No rows.</p>`;
  const rows = t.rows.map((r) => `<tr class="pick${S.row === r.id ? " sel" : ""}" data-row="${esc(r.id)}" tabindex="0">` +
    r.cells.map((c, i) => `<td translate="no"${t.num.includes(i) ? ' class="num"' : ""}>${esc(c ?? "")}</td>`).join("") +
    `<td>${w(r.decision)}</td><td class="small">${esc(r.was)}</td></tr>`);
  const row = t.rows.find((r) => r.id === S.row);
  return table(t.columns, rows, { num: t.num, scroll: t.rows.length > 14 }) + (row
    ? `<div class="strip" style="margin-top:12px"><b>${esc(row.where)}</b> ${w(row.decision)}<div class="row-btns">` +
      `<button type="button" class="btn" data-src="${J(row.src)}">Open the source</button>` +
      btn("Correct", `data-fix-row="${esc(row.id)}"`) + btn("Leave out of the trail", `data-out-row="${esc(row.id)}"`,
      "out") + `</div>${need()}</div>`
    : `<p class="small" style="margin-top:8px">Pick a row to open its source, correct it or leave it out.</p>`);
}

const PANELS = {
  statement(p) {
    if (p.empty) {
      return ptitle(p) + `<p class="lead">No rows were taken from this file.</p>` + checks(p.checks) +
        `<div class="row-btns">${openFile(p)}${btn("Type the statement from the file", `data-type-statement`, "main")}` +
        `</div>${need()}`;
    }
    return ptitle(p) + p.statements.map((s) => `<dl class="facts">` + s.facts.map(([k, val, mono]) =>
      `<dt>${esc(k)}</dt><dd${mono ? ' class="mono"' : ""}>${esc(val)}</dd>`).join("") + `</dl>` + alsoLine(s.also) +
      (s.balance_ok ? `<p class="say">Each row's balance follows from the row before it.</p>` : checks(s.breaks)) +
      (s.can_confirm ? (s.changed ? `<p class="say">The file reads differently since it was confirmed. Check it again.`
        + `</p>` : "") + `<div class="row-btns">${btn("Confirm this statement as read", `data-do="confirm_statement" ` +
        `data-args="${J({ evidence_id: p.id, statement_id: s.id })}"`, "main")}${openFile(p)}</div>${need()}`
        : `<p class="small">${esc(s.decided || "")}</p><div class="row-btns">${openFile(p)}</div>`)).join("") +
      checks(p.checks) + `<div class="sec" style="margin-top:18px"><h3>Rows</h3></div>` + rowsTable(p.table);
  },
  report(p) {
    return ptitle(p) + `<p class="lead">${esc(p.lead)} ${info(p.about, "About the trail report")}</p>` +
      checks(p.checks) + rowsTable(p.table);
  },
  screenshot(p) {
    return ptitle(p) + `<p class="small">${esc(p.how || "")} ${info(p.about, "About pictures")}</p>` +
      `<div class="shot"><div>${signsPic(p, `<img src="${esc(p.picture)}" alt="The picture ${esc(p.file)}, with a ` +
      `box around each value read">`)}<div class="row-btns">${openFile(p, "Open in the viewer")}` +
      `${p.ela ? btn("Compare (ELA)", `data-ela="${esc(p.ela)}" data-plain="${esc(p.plain)}" ` +
        `data-file="${esc(p.file)}"`, "small", false) : ""}</div></div><div>` + checks(p.checks) +
      (p.claims.length ? p.claims.map(claimHtml).join("") : p.unreadable ? unreadableHtml(p.unreadable, p.typed)
        : `<p class="lead">No payment could be read from this picture.</p>` + typedHtml(p.typed, false)) +
      `</div></div>`;
  },
  complaint(p) {
    return ptitle(p) + `<p class="small">An NCRP complaint${p.ack ? `, acknowledgement no. <span class="mono">` +
      `${esc(p.ack)}</span>` : ""}. ${info(p.about, "About complaints")}</p>` + checks(p.checks) +
      `<div class="row-btns" style="margin-bottom:12px">${openFile(p, "Open the complaint")}</div>` +
      (p.claims.length ? "" : `<p class="lead">No payment could be read from this complaint.</p>`) +
      p.claims.map(claimHtml).join("") + typedHtml(p.typed, true, p.typed_ack);
  },
  other(p) {
    return ptitle(p) + `<p class="lead">${esc(p.lead)}</p>` + checks(p.checks) + `<div class="row-btns">` +
      `${openFile(p, "Open")}${btn("Set what it is", `data-kind="${esc(p.id)}"`)}</div>${need()}`;
  },
};

function typedHtml(t, complaint, ack) {
  if (!t) return "";
  return (t.done ? `<p class="small">${esc(t.done)}</p>` : "") + `<div class="row-btns">` +
    btn(t.label, `data-typed="${J({ add: t.add, complaint, ack: ack || "" })}"`) + `</div>${need()}`;
}

/* Signs of editing (WP2): each boxed sign drawn over the picture in ochre, its reason on hover. Reasons to look
   closer, never proof: the check beside the picture lists every one. */
function signsPic(p, img) {
  const [W, H] = p.size || [0, 0];
  const boxes = W && H ? (p.signs || []).map((s) => {
    const [x0, y0, x1, y1] = s.bbox;
    const pc = (a, b) => `${(100 * a / b).toFixed(2)}%`;
    return `<span class="sign-box" style="left:${pc(x0, W)};top:${pc(y0, H)};width:${pc(x1 - x0, W)};` +
      `height:${pc(y1 - y0, H)}" title="${esc(`Sign of editing (${s.strength}): ${s.reason}`)}" ` +
      `aria-label="${esc(`Sign of editing: ${s.reason}`)}"></span>`;
  }).join("") : "";
  return boxes ? `<div class="pic" style="--ratio:${(W / H).toFixed(4)}">${img}${boxes}</div><p class="small">Ochre dashed boxes: signs of editing. ` +
    `Point at one for its reason. Reasons to look closer, not proof.</p>` : img;
}

/* Compare (ELA): the picture beside its error level picture, for the officer to look at; never a score. */
function openEla(ela, plain, file) {
  dialog("Compare (ELA)", `<p class="small">Error level analysis: the picture saved once more as JPEG and the `
    + "difference brightened. A pasted or repainted area may stand out, but text edges always do, and a PNG straight "
    + "from a phone shows little. A picture to look at beside the original, never proof.</p><div class=\"ela\">"
    + `<figure><img src="${esc(plain)}" alt="The picture ${esc(file)}"><figcaption>The picture</figcaption></figure>`
    + `<figure><img src="${esc(ela)}" alt="Error level picture of ${esc(file)}"><figcaption>Error levels (ELA)`
    + "</figcaption></figure></div>");
}

/* A picture no reader could read: what each reader tried, what to ask the victim for, and the case's payment it most
   likely shows, tagged "AI suggestion". The suggestion is never a reading: the officer verifies it and saves it. */
function unreadableHtml(u, typed) {
  const s = u.suggestion;
  const box = `<div class="unread"><h3>${esc(u.title)}</h3><p class="small">${esc(u.lead)}</p>` +
    `<table class="tbl">${u.tried.map(([who, what]) => `<tr><td>${esc(who)}</td><td>${esc(what)}</td></tr>`).join("")}` +
    `</table><p class="todo">${esc(u.todo)}</p></div>`;
  if (!s) return box + `<p class="say">${esc(u.none || "")}</p>` + typedHtml(typed, false);
  const rows = s.fields.map(([k, val, mark]) => `<tr><td>${esc(k)}</td><td class="low"><b>${esc(val)}</b></td>` +
    `<td>${w(mark)}</td></tr>`).join("");
  return box + `<div class="claim suggest"><div class="sec"><h3>Payment it most likely shows</h3>${w(s.tag)}</div>` +
    `<table class="tbl">${rows}</table>` + s.why.map((x) => `<p class="small">${esc(x)}</p>`).join("") +
    s.also.map((x) => `<p class="small">${esc(x)}</p>`).join("") + srcs(s.sources) +
    (s.used ? `<p class="say">${esc(s.used)}</p>`
      : `<p class="small">Check each value against the bank statement before using it.</p><div class="row-btns">` +
        btn("Verify and use this payment", `data-suggest`, "main") + `</div>${need()}`) +
    `</div>` + (typed && typed.done ? `<p class="small">${esc(typed.done)}</p>` : "");
}

function claimHtml(c) {
  const rows = c.fields.map((f) => `<tr><td>${esc(f.label)}</td><td class="${f.low ? "low" : ""}">` +
    (f.value ? `<b>${esc(f.value)}</b>` : `<span class="say">not read</span>`) + `</td><td>${w(f.mark)}</td></tr>`);
  const args = J({ evidence_id: S.pick, obs_id: c.id, chat: c.chat });
  let acts;
  if (c.open) {
    acts = (c.changed ? `<p class="say">The ${esc(c.noun)} reads differently since your decision. Decide again.</p>` : "") +
      `<div class="row-btns">${btn("Confirm as read", `data-do="confirm_claim" data-args="${args}"`, "main")}` +
      btn("Correct", `data-fix-claim="${esc(c.id)}"`) + btn("Reject", `data-reject-claim="${esc(c.id)}"`, "out") +
      `</div>${need()}`;
  } else {
    acts = `<p class="small">${esc(c.decided || "")}</p><div class="row-btns">` +
      (c.rejected || c.state.w === "Corrected" ? btn("Confirm as read", `data-do="confirm_claim" data-args="${args}"`)
        : "") + btn("Correct what was read", `data-fix-claim="${esc(c.id)}"`) +
      (c.rejected ? "" : btn("Reject", `data-reject-claim="${esc(c.id)}"`, "out")) + `</div>${need()}`;
  }
  const m = c.match;
  return `<div class="claim${c.open ? " open" : ""}"><div class="sec"><h3>${esc(c.head)}</h3>${w(c.state)}</div>` +
    `<table class="tbl">${rows.join("")}</table>` + (c.status ? `<p class="say">${esc(c.status)}</p>` : "") +
    (c.was ? `<p class="small">Corrected by the officer; the ${esc(c.noun)} was read as: ${esc(c.was)}.</p>` : "") +
    srcs(c.own) + (m ? `<div class="match ${esc(m.tone)}">${esc(m.text)}${srcs(m.sources)}</div>` : "") + acts + `</div>`;
}

// ------------------------------------------------------------------ step 3: money trail
STEPS.trail = () => {
  const b = S.body;
  if (!b.payments.length) return stepTitle() + `<p class="lead">No payments were found in the files read so far.</p>`;
  const tools = `<button type="button" class="btn small ghost" id="zoom" hidden></button><button type="button" ` +
    `class="btn small ghost" id="save-svg">Save drawing (SVG)</button>`;
  if (b.too_large && !S.victim && b.victims.length) { S.victim = b.victims[0].id; setTimeout(() => load(false)); }
  const pills = b.victims.length > 1 ? `<div class="trail-tools"><span class="small">Show the trail of</span>` +
    (b.too_large ? "" : `<button type="button" class="pill" data-victim="" aria-pressed="${!S.victim}">` +
      `${b.of === "file" ? "Every file" : "Every victim"}</button>`) + b.victims.map((x) => `<button type="button" ` +
      `class="pill" data-victim="${esc(x.id)}" aria-pressed="${S.victim === x.id}"${x.full ? ` title="${esc(x.full)}"`
        : ""}>${esc(x.name)}</button>`).join("") +
    `<span style="margin-left:auto"></span>${tools}</div>` : `<div class="trail-tools"><span style="margin-left:auto">` +
    `</span>${tools}</div>`;
  const nobody = b.no_victim ? `<div class="lined warn" style="margin:0 0 14px"><p>${esc(b.no_victim)}</p>` +
    `<p class="small">Until then the drawing shows the money in and out of each statement account: the largest ` +
    `senders and receivers by name as printed (one name may be more than one person), the rest in one box. ` +
    `<a href="#/${esc(S.caseId)}/readings">Name the victim on the Readings page</a>.</p></div>` : "";
  return stepTitle() + checks(b.serious) + nobody + `<div class="panel">` + pills +
    (b.too_large ? `<p class="small">This trail has too many accounts to read in one drawing, so it is drawn one victim `
      + `at a time. Accounts with only ordinary traffic are left out of the drawing; every payment stays in the table.`
      + `</p>` : "") + `<div class="graph-box" id="graph"></div><div class="legend"><span class="l-hold">Money to hold ` +
    `(${esc(b.graph.rule)} rule)</span><span class="l-nost">No statement yet: figures are upper limits</span>` +
    `<span class="l-dash">In the trail report only</span><span class="l-dot">Reversed or failed, not counted</span>` +
    `</div></div><div class="panel"><div class="sec"><h2>Payments</h2>${info("OCR: a screenshot in the case shows the "
      + "same payment. Report only / statement only: found in one of the two; no mark: in both.", "About the payments")}` +
    `</div><div id="pays"></div></div>` +
    ((b.behaviour || []).length ? `<div class="panel"><div class="sec"><h2>How the money moved through each account</h2>` +
      `${info("Facts measured by fixed, written rules from the payments and the account's own statement rows, each "
        + "with the rows it rests on. Facts in the holder's favour are listed as plainly as the others. The summary line "
        + "names the rules that fired; it is not a finding about the holder. The officer decides.",
        "About account behaviour")}</div><div id="behaviour"></div></div>` :
      `<div class="panel"><div class="sec"><h2>How the money moved through each account</h2></div><p class="small">` +
      `Shown once the victims' payments are confirmed in step 4, Approve: the facts are measured from the victims' ` +
      `money only.</p></div>`);
};

AFTER.trail = () => {
  if (!S.body.payments.length) return;
  drawGraph();
  drawPays();
  drawBehaviour();
  const save = $("#save-svg");
  if (save) save.addEventListener("click", saveSvg);
};

function drawPays() {
  const b = S.body;
  const f = S.focus;
  const list = f ? b.payments.filter((p) => p.from_id === f || p.to_id === f) : b.payments;
  const hasStatus = b.payments.some((p) => p.status);
  const rows = list.map((p) => `<tr class="pick${S.pay === p.id ? " sel" : ""}" data-pay="${esc(p.id)}" tabindex="0">` +
    `<td class="small" style="white-space:nowrap">${esc(p.when)}</td><td>${esc(p.from)}</td><td>${esc(p.to)}</td>` +
    `<td class="num">${esc(p.amount)}</td><td>${esc(p.type)}</td><td><span class="mono">${esc(p.utr)}</span>` +
    (p.ocr ? ` <span class="w w-ok" title="A screenshot in the case shows the same payment">ocr</span>` : "") +
    (p.seen ? ` <span class="w" title="Found in one of the two only">${esc(p.seen)}</span>` : "") + `</td>` +
    (hasStatus ? `<td>${esc(p.status)}</td>` : "") + `</tr>`);
  const sel = b.payments.find((p) => p.id === S.pay);
  const focusName = f ? (b.graph.nodes.find((n) => n.id === f) || {}).name : null;
  $("#pays").innerHTML = (f ? `<p class="strip">Showing ${plural(list.length, "payment")} in and out of ` +
    `<b>${esc(focusName)}</b>. <button type="button" class="link-btn" data-focus="">Show every payment</button></p>` : "") +
    table(["When", "From", "To", "Amount", "Type", "UTR", ...(hasStatus ? ["Status"] : [])], rows, { num: [3] }) +
    (sel ? `<div class="strip" style="margin-top:12px">${sel.utr ? `UTR <span class="mono">${esc(sel.utr)}</span>: `
      : ""}<b>${esc(sel.amount)}</b> from ${esc(sel.from)} to ${esc(sel.to)}, ${esc(sel.when)}.` +
      ((sel.seen_words || []).length ? ` ${esc(sel.seen_words.join(" "))}` : "") + srcs(sel.sources) +
      `</div>` : `<p class="small" style="margin-top:8px">Pick a payment to see each place it was read from.</p>`);
}

const DIRECTION = { against: ["against the holder", "w-warn"], for: ["in the holder's favour", "w-ok"],
  neutral: ["fact", ""] };

/* Account behaviour (behaviour.py): one line per account, or the clicked account's facts, rules and paragraph. */
function drawBehaviour() {
  const box = $("#behaviour");
  const list = S.body.behaviour || [];
  if (!box || !list.length) return;
  const one = list.find((x) => x.entity_id === S.focus);
  if (!one) {
    box.innerHTML = `<p class="small">Click an account in the drawing, or below, to see its facts.</p>` +
      table(["Account", "Layer", "Summary of the rules", "Rules met"], list.map((x) =>
        `<tr class="pick" data-node="${esc(x.entity_id)}" tabindex="0"><td title="${esc(x.full)}">${esc(x.account)}` +
        `</td><td>${x.layer || ""}</td><td><b>${esc(x.pattern.words)}</b></td><td class="small">` +
        `${esc(x.flags.map((f) => f.words).join("; ") || (x.has_statement ? "none" : "no statement yet"))}</td></tr>`));
    return;
  }
  const facts = one.facts.map((f) => `<tr><td><span class="w ${DIRECTION[f.direction][1]}">` +
    `${esc(DIRECTION[f.direction][0])}</span></td><td>${esc(f.text)}${srcs(f.sources)}</td></tr>`);
  box.innerHTML = `<p class="strip"><b>${esc(one.account)}</b>: ${esc(one.pattern.words)} (${esc(one.pattern.help)}). ` +
    `<button type="button" class="link-btn" data-focus="">Every account</button></p>` +
    table(["", "Fact, with the rows it rests on"], facts) +
    (one.flags.length ? `<p class="small" style="margin-top:10px">Rules met: ${esc(one.flags.map((f) =>
      f.words + (f.direction === "for" ? " (in the holder's favour)" : "")).join("; "))}.</p>` : "") +
    `<div class="sec" style="margin-top:14px"><h3>For the case diary</h3></div><p>${esc(one.paragraph)}</p>` +
    `<p class="small">${esc(one.caution)}</p>`;
}

/* Cross-case (WP5): the other cases an account is also in, each a link that opens that case. */
function alsoTitle(also) {
  return also.map((a) => `${a.sure ? "Also in" : "Possibly in (a masked number)"} case ${a.case_id}` +
    (a.fir ? `, FIR ${a.fir}` : "")).join("; ");
}
function alsoLine(also) {
  if (!also || !also.length) return "";
  const list = (xs) => xs.map((a) => `<a href="#/${esc(a.case_id)}/files" translate="no">${esc(a.case_id)}</a>` +
    (a.fir ? ` (FIR ${esc(a.fir)})` : "")).join(", ");
  const sure = also.filter((a) => a.sure), maybe = also.filter((a) => !a.sure);
  return `<p class="small also">` + [sure.length ? `Also in case ${list(sure)}` : "",
    maybe.length ? `Possibly in case ${list(maybe)} (a masked number)` : ""].filter(Boolean).join(". ") + `</p>`;
}

/* The trail in columns: victims, then each layer, then cash exits. Within a column the boxes are ordered to cross
   as few arrows as possible (a few passes of the barycentre method). */
function drawGraph() {
  const g = S.body.graph;
  if (!g.nodes.length) {
    $("#graph").innerHTML = `<p class="small" style="padding:16px">Nothing to draw: no payment here names an account, ` +
      `a UPI ID or a name on both sides. Every payment is in the table below.</p>`;
    return;
  }
  const NW = 204, GX = 118, PX = 24, PY = 30, GAP = 22;
  const cols = [...new Set(g.nodes.map((n) => n.col))].sort((a, b) => a - b);
  const ci = new Map(cols.map((c, i) => [c, i]));
  const byId = new Map(g.nodes.map((n) => [n.id, n]));
  g.nodes.forEach((n) => {
    n.c = ci.get(n.col);
    n.h = 22 + 18 + 16 * n.lines.length + (n.hold ? 19 : 0) + (n.serious ? 16 : 0) + (n.also && n.also.length ? 16 : 0);
  });
  const seen = new Map();
  g.edges.forEach((e, i) => { [e.from, e.to].forEach((x) => { if (!seen.has(x)) seen.set(x, i); }); });
  const colLists = cols.map((_, i) => g.nodes.filter((n) => n.c === i).sort((a, b) => seen.get(a.id) - seen.get(b.id)));
  const pos = () => colLists.forEach((l) => l.forEach((n, k) => { n.k = k; }));
  pos();
  const nb = (n, dir) => g.edges.filter((e) => (dir < 0 ? e.to === n.id : e.from === n.id))
    .map((e) => byId.get(dir < 0 ? e.from : e.to)).filter((m) => m && (dir < 0 ? m.c < n.c : m.c > n.c));
  for (let pass = 0; pass < 4; pass++) {
    const dir = pass % 2 === 0 ? -1 : 1;
    const order = dir < 0 ? colLists.slice(1) : colLists.slice(0, -1).reverse();
    order.forEach((l) => {
      l.forEach((n) => { const m = nb(n, dir); n.bc = m.length ? m.reduce((s, x) => s + x.k, 0) / m.length : n.k; });
      l.sort((a, b) => a.bc - b.bc);
      l.forEach((n, k) => { n.k = k; });
    });
  }
  const heights = colLists.map((l) => l.reduce((s, n) => s + n.h, 0) + GAP * Math.max(0, l.length - 1));
  const H = Math.max(...heights) + PY * 2;
  colLists.forEach((l, i) => {
    let y = PY + (H - PY * 2 - heights[i]) / 2;
    l.forEach((n) => { n.x = PX + i * (NW + GX); n.y = y; y += n.h + GAP; });
  });
  const W = PX * 2 + cols.length * NW + (cols.length - 1) * GX;
  const room = $("#graph").clientWidth / W;
  const fit = S.zoom ? S.zoom === "fit" : room >= 0.75;
  const z = $("#zoom");
  if (z) { z.hidden = room >= 1; z.textContent = fit ? "Full size" : "Fit to the panel"; z.dataset.zoom = fit ? "full" : "fit"; }
  const pairs = new Map();
  g.edges.forEach((e) => {
    const k = e.from + ">" + e.to;
    e.nth = pairs.get(k) || 0;
    pairs.set(k, e.nth + 1);
  });
  const edges = g.edges.map((e) => {
    const a = byId.get(e.from), b = byId.get(e.to);
    const off = (e.nth - ((pairs.get(e.from + ">" + e.to) - 1) / 2)) * 10;
    const y1 = a.y + a.h / 2 + off, y2 = b.y + b.h / 2 + off;
    let d, lx, ly;
    if (b.c > a.c) {
      const x1 = a.x + NW, x2 = b.x - 4, dx = (x2 - x1) / 2;
      d = `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`;
      lx = (x1 + x2) / 2; ly = (y1 + y2) / 2;
    } else if (b.c === a.c) {
      const x = a.x + NW, bend = 70 + 12 * e.nth;
      d = `M${x},${y1} C${x + bend},${y1} ${x + bend},${y2} ${x + 4},${y2}`;
      lx = x + bend * 0.78; ly = (y1 + y2) / 2;
    } else {
      const x1 = a.x, x2 = b.x + NW + 4;
      d = `M${x1},${y1} C${x1 - 80},${y1 + 60} ${x2 + 80},${y2 + 60} ${x2},${y2}`;
      lx = (x1 + x2) / 2; ly = Math.max(y1, y2) + 50;
    }
    const t1 = e.ok ? e.amount : `${e.amount} ${e.status}`;
    const t2 = e.ok ? e.time : "";
    const tw = Math.max(t1.length, t2.length) * 6.6 + 10;
    const th = t2 ? 32 : 18;
    return `<g class="g-edge${e.dashed ? " dashed" : ""}${e.ok ? "" : " void"}${e.serious ? " bad" : ""}" ` +
      `data-edge="${esc(e.id)}" data-from="${esc(e.from)}" data-to="${esc(e.to)}" tabindex="0" role="button" ` +
      `aria-label="${esc(`${t1} from ${a.name} to ${b.name}, ${t2}`)}"><path d="${d}" marker-end="url(#arr)"/>` +
      `<rect class="lbl-bg" x="${lx - tw / 2}" y="${ly - th / 2}" width="${tw}" height="${th}" rx="3"/>` +
      `<text x="${lx}" y="${ly - (t2 ? 3 : -4)}" text-anchor="middle" font-weight="600">${esc(t1)}</text>` +
      (t2 ? `<text x="${lx}" y="${ly + 12}" text-anchor="middle">${esc(t2)}</text>` : "") + `</g>`;
  });
  const nodes = g.nodes.map((n) => {
    let y = n.y + 25;
    const lines = [`<text x="${n.x + 14}" y="${y}" font-size="13.5" font-weight="700">${esc(n.name)}</text>`];
    n.lines.forEach((l) => { y += 16; lines.push(`<text class="t-sub" x="${n.x + 14}" y="${y}">${esc(l)}</text>`); });
    if (n.hold) { y += 19; lines.push(`<text class="t-hold" x="${n.x + 14}" y="${y}">${esc(n.hold)}</text>`); }
    if (n.serious) { y += 16; lines.push(`<text class="t-bad" x="${n.x + 14}" y="${y}">serious check open</text>`); }
    if (n.also && n.also.length) {                   // cross-case: the same account in another case (WP5)
      const a = n.also[0], more = n.also.length > 1 ? ` +${n.also.length - 1}` : "";
      y += 16;
      lines.push(`<a href="#/${esc(a.case_id)}/files" class="also-link"><title>${esc(alsoTitle(n.also))}</title>` +
        `<text class="t-also" x="${n.x + 14}" y="${y}">${a.sure ? "Also in case" : "Possibly in case"} ${esc(a.case_id)}${more}</text></a>`);
    }
    return `<g class="g-node ${esc(n.cls)}${n.dashed ? " dashed" : ""}${n.hold ? " hold" : ""}" data-node="${esc(n.id)}" ` +
      `tabindex="0" role="button" data-full="${esc(n.full)}" ` +
      `aria-label="${esc(`${n.name}, ${n.full}. ${n.lines.join(". ")}. ${n.hold || ""}`)}"><rect x="${n.x}" y="${n.y}" width="${NW}" height="${n.h}" rx="5"/>` +
      lines.join("") + `</g>`;
  });
  const head = (["Victims", ...cols.slice(1).map((c) => (c === 99 ? "Cash out" : c === 50 ? "Other" : `Layer ${c}`))]);
  const heads = cols.map((c, i) => `<text x="${PX + i * (NW + GX)}" y="16" font-size="12" font-weight="700" ` +
    `fill="#5D6670" font-family="Noto Sans, Segoe UI, sans-serif">${esc((g.heads && g.heads[c]) ||
      (c === 0 ? "Victims" : head[i]))}</text>`);
  $("#graph").innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H + 10}" ` +
    `style="${fit ? `width:100%;height:auto;max-width:${W}px` : ""}" ` +
    `viewBox="0 0 ${W} ${H + 10}" role="img" aria-label="The money trail drawing"><defs>` +
    `<marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">` +
    `<path d="M0,0 L10,5 L0,10 z" fill="#333B42"/></marker></defs>${heads.join("")}${edges.join("")}${nodes.join("")}` +
    `</svg>`;
  focusGraph();
}

function focusGraph() {
  const f = S.focus;
  const svg = $("#graph svg");
  if (!svg) return;
  const near = new Set([f]);
  $$(".g-edge", svg).forEach((e) => {
    const on = f && (e.dataset.from === f || e.dataset.to === f);
    const picked = S.pay && e.dataset.edge === S.pay;
    e.classList.toggle("lit", Boolean(on || picked));
    e.classList.toggle("faded", Boolean(f && !on));
    if (on) { near.add(e.dataset.from); near.add(e.dataset.to); }
  });
  $$(".g-node", svg).forEach((n) => {
    n.classList.toggle("focus", n.dataset.node === f);
    n.classList.toggle("faded", Boolean(f && !near.has(n.dataset.node)));
  });
}

function saveSvg() {
  const svg = $("#graph svg");
  if (!svg) return;
  const css = [...document.styleSheets].flatMap((s) => { try { return [...s.cssRules]; } catch { return []; } })
    .map((r) => r.cssText).filter((t) => /^\.(g-|faded)/.test(t)).join("\n")
    .replace(/var\(--([a-z-]+)\)/g, (_, k) => getComputedStyle(document.documentElement).getPropertyValue(`--${k}`).trim());
  const clone = svg.cloneNode(true);
  const style = document.createElementNS("http://www.w3.org/2000/svg", "style");
  style.textContent = css + "\nsvg{background:#F4F6F2;font-family:'Noto Sans','Segoe UI',sans-serif}";
  clone.insertBefore(style, clone.firstChild);
  const blob = new Blob([new XMLSerializer().serializeToString(clone)], { type: "image/svg+xml" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${S.caseId}_money_trail${S.victim ? "_" + S.victim : ""}.svg`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// ------------------------------------------------------------------ step 4: approve
// the bank's own hold (trail report "Transaction put on hold" rows) against the victim money, per account (WP1)
const bankHold = (b) => (b ? `<div class="small" title="${esc(b.sources.map((x) => x.place).join("; "))}">` +
  (b.tone === "warn" ? w({ w: "Differs", tone: "warn", hover: "The bank's own hold differs from the victim money: "
    + "see the check on the trail report." }) + "&ensp;" : "") + `${esc(b.text)}</div>` : "");
STEPS.approve = () => {
  const b = S.body;
  const pays = b.payments.length ? b.payments.map((p) => {
    const todo = ["proposed", "changed"].includes(p.raw_state);
    return `<div class="item${todo ? " todo" : ""}"><div><div class="what">${w(p.state)}&ensp;<b>${esc(p.victim)}</b>` +
      `</div><div class="money">${esc(p.amount)}</div><div class="small">UTR <span class="mono">${esc(p.utr)}</span>, ` +
      `<span title="${esc(p.hover)}">${esc(p.from)} to ${esc(p.to)}</span>, ${esc(p.when)}, NCRP ${esc(p.ack)}</div>` +
      (p.decided ? `<div class="small">${esc(p.decided)}</div>` : "") + srcs(p.sources.slice(0, 2)) + `</div>` +
      `<div class="acts">` + (["proposed", "changed", "withdrawn"].includes(p.raw_state)
        ? btn(p.raw_state === "withdrawn" ? "Confirm again" : "Confirm", `data-do="confirm_payment" ` +
          `data-args="${J({ transfer_id: p.id })}"`, todo ? "main" : "") : "") +
      (p.raw_state !== "withdrawn" ? btn("Not the victim's", `data-exclude="${esc(p.id)}"`, "out") : "") + `</div></div>`;
  }).join("") : `<p class="say" style="padding:14px 16px">No payment from a victim was found yet.</p>`;
  let holds;
  if (b.unsettled) {
    holds = `<div style="padding:14px 16px"><p class="say">The holds wait until each victim's payment above is confirmed `
      + `or excluded: the holds count only confirmed payments, so a hold approved now could leave a victim out.</p>` +
      btn("Confirm every payment above", `data-do="confirm_all_payments"`, "main") + need() + `</div>`;
  } else if (!b.holds.length) {
    holds = `<p class="say" style="padding:14px 16px">No account has victims' money to hold.</p>`;
  } else {
    holds = [...b.holds].sort((x, y) => y.paise - x.paise).map((h) => `<div class="item${h.raw === "proposed" ? " todo" : ""}${h.raw === "stale" ? " stale" : ""}" ` +
      `id="hold-${esc(h.id)}"><div><div class="what">${w(h.status)}&ensp;<b title="${esc(h.full)}">${esc(h.name)}</b>` +
      `</div><div class="money act">${esc(h.amount)} ${w(h.kind)}</div><div class="small">Money came in: ` +
      `${esc(h.came_in)}</div>` + (h.stale ? `<div class="say">${esc(h.stale)}. Approve again to use it.</div>` : "") +
      bankHold(h.bank_hold) +
      (h.decided ? `<div class="small">${esc(h.decided)}</div>` : "") +
      (h.sources.length ? `<details><summary>The rows this hold is worked out from (${h.sources.length})</summary>` +
        srcs(h.sources) + `</details>` : "") + `</div><div class="acts">` +
      (h.can_approve ? btn(h.approve_label, `data-do="approve_hold" data-args="${J({ hc_id: h.id })}"`, "main") : "") +
      (h.can_reject ? btn("Do not approve", `data-reject-hold="${esc(h.id)}"`, "out") : "") + `</div></div>`).join("");
  }
  const payPanel = `<div class="panel flush"><div class="sec" style="padding:16px 16px 0"><h2>Victims' payments</h2>` +
    info("A confirmation records the victim, the NCRP acknowledgement, the UTR, the amount and both accounts. "
      + "Excluding one takes it out of the holds.", "About victims' payments") + `</div>${pays}</div>`;
  const holdPanel = `<div class="panel flush"><div class="sec" style="padding:16px 16px 0"><h2>Holds</h2>` +
    info("The victims' money still in each account. The amount is the same under both SOP rules; which victim gets "
      + "what is for the court (step 6, Recommendation).", "About holds") + `</div>${holds}</div>`;
  return stepTitle() + `<div class="figs"><div><div class="fig act">${esc(b.approved_total)}</div><div class="fig-l">` +
    `approved to hold, on ${plural(b.approved, "account")}</div></div><div><div class="fig">${b.holds.length}</div>` +
    `<div class="fig-l">accounts with victims' money</div></div><div><div class="fig">${b.payments.length}</div>` +
    `<div class="fig-l">victims' payments</div></div></div>` +
    (b.unsettled ? payPanel + holdPanel : holdPanel + payPanel) + need();
};

// ------------------------------------------------------------------ step 5: report
STEPS.papers = () => {
  const b = S.body;
  const tabs = `<div class="tabs" role="tablist"><button type="button" class="tab" role="tab" data-tab="court" ` +
    `aria-selected="${S.tab === "court"}">Report for the court</button><button type="button" class="tab" role="tab" ` +
    `data-tab="files" aria-selected="${S.tab === "files"}">Files, hashes and log</button></div>`;
  let part;
  if (S.tab === "court") {
    let papers = `<div class="sechead"><p class="sec">Papers to send</p>${info("Drafted from the approved holds only. "
      + "Read each, download it for Word to fill and sign, then save them: the saved copies go into the case folder "
      + "with their hashes.", "About the papers")}</div>`;
    if (!b.papers) {
      papers += `<p class="say">The papers are drafted once a hold is approved in step 4, Approve.</p>`;
    } else {
      const p = b.papers;
      papers += (p.reasons.length ? `<div class="lined" style="margin:10px 0">${w({ w: "Provisional", tone: "serious",
        hover: "Do not issue these papers yet." })}&ensp;Do not issue these papers until these are settled:` +
        `<ul class="reasons">${p.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></div>` : "") +
        `<div class="row-btns" style="margin:6px 0 10px">${w(p.saved.word)}<span class="small">${esc(p.saved.text)}` +
        `</span>${btn("Save the papers", `data-do="save_papers"`, p.save_main ? "main" : "")}</div>${need()}` +
        p.rows.map((r) => `<div class="paper"><div><b>${esc(r.title)}</b><div class="small">${esc(r.from)}. ` +
          `${esc(r.marks)}.</div></div><div class="row-btns" style="margin:0;flex:none">` +
          `<button type="button" class="btn small" data-paper="${r.n}">Read</button>` +
          `<a class="btn small" href="${api(`/paper/${r.n}/word`)}" download="${esc(r.file)}">Download for Word</a>` +
          `</div></div>`).join("");
    }
    part = `<div class="panel report-body" translate="no">${b.court}</div><div class="panel">${papers}</div>`;
  } else {
    part = `<div class="panel"><div class="row-btns" style="margin:0">` +
      btn("Check hashes now", `data-do="hash_check"`, "") + `<span class="small">` +
      (b.hashes.last_check ? `Last checked by hand: ${esc(b.hashes.last_check)}.` : "Every copy is also hashed again "
        + "each time this step opens.") + `</span></div>${need()}</div><div class="panel report-body" translate="no">${b.integrity}` +
      `</div><div class="panel"><div class="paper"><div><b>Process report</b><div class="small">Every step the tool and ` +
      `the officer took, in order, with each file's sha256 and whether the log's chain is intact. Built from the ` +
      `process log only.</div></div><a class="btn small" href="${api("/process.html")}" download>Download</a></div></div>`;
  }
  return stepTitle() + `<div class="row-btns" style="margin:-4px 0 8px"><a class="btn" href="${api("/report.html")}" ` +
    `download>Download the whole report</a><span class="small">Both parts as one HTML file: open it in a browser to ` +
    `read, print or save as PDF.</span></div>` + tabs + part;
};

AFTER.papers = () => {                         // a file that changed or went missing: the eye goes to its row
  $$(".report-body tr").forEach((tr) => { if (tr.querySelector(".w-serious")) tr.classList.add("bad-row"); });
};

// ------------------------------------------------------------------ step 6: recommendation
STEPS.split = () => {
  const b = S.body;
  if (b.unconfirmed) return stepTitle() + `<p class="lead">Confirm the victims' payments first, in step 4, Approve.</p>`;
  const rules = b.rules.map((r) => {
    const rows = r.rows.map((a) => `<tr><td title="${esc(a.full)}"><b>${esc(a.account)}</b>${srcs(a.sources.slice(0, 1))}` +
      `</td><td class="num">${esc(a.hold)}</td><td>${w(a.kind)}</td><td>${a.parts.map((p) =>
        p.quiet ? `<span class="quiet">${esc(p.text)}</span>` : esc(p.text)).join("<br>")}</td></tr>` +
      (a.bank_hold ? `<tr><td colspan="4">${bankHold(a.bank_hold)}</td></tr>` : "") +
      (a.assumed ? `<tr><td colspan="4" class="say">This split assumes the money came through ${esc(a.assumed)}, which `
        + `has no statement yet.</td></tr>` : ""));
    const label = !b.chosen ? "Recommend this rule" : "Recommend this one instead";
    return `<div class="panel rule${r.in_use ? " chosen" : ""}"><div class="sec"><h2>${esc(r.name)}</h2>` +
      `${info(r.about, `About the ${r.name.toLowerCase()}`)}${r.in_use ? w({ w: "Recommended", tone: "ok",
        hover: "The officer's recommendation to the court; the court decides how the money is shared." }) : ""}</div>` +
      `<div class="fig">${esc(r.exact)}</div><div class="fig-l">held exactly${r.ceiling ? `, and up to ${esc(r.ceiling)}`
        + " where no statement is in yet" : ""} (the same under both rules)</div><div class="gap"></div>` +
      (rows.length ? table(["Account", "Hold", "", "Money in it"], rows, { num: [1] })
        : `<p class="say">Nothing to hold under this rule.</p>`) +
      (r.shares.length ? `<div class="gap"></div>` + table(["Victim", "Proposed share", "Cashed out",
        "Up to, no statement"], r.shares.map((s) => `<tr><td><b>${esc(s.victim)}</b></td><td class="num">` +
        `${esc(s.share)}</td><td class="num">${esc(s.cashed)}</td><td class="num">${esc(s.ceiling)}</td></tr>`),
      { num: [1, 2, 3] }) : "") + (r.in_use ? "" : `<div class="row-btns">${btn(label, `data-do="choose_rule" ` +
        `data-args="${J({ rule: r.key })}"`, b.chosen ? "" : "main")}</div>`) + `</div>`;
  }).join("");
  const working = b.working.map((x) => `<details><summary style="font-size:15px;color:var(--ink)">${esc(x.title)}` +
    `</summary>${x.lines.map((l) => `<p style="margin:6px 0 0">${esc(l)}</p>`).join("")}${srcs(x.sources)}</details>`)
    .join("");
  return stepTitle() + (b.note ? `<p class="lead">${esc(b.note)}</p>` : "") + `<div class="rules">${rules}</div>` +
    (b.chosen ? "" : need()) + `<div class="panel"><div class="sec"><h2>The working, ${esc(b.working_rule)} rule</h2>` +
    `</div>${working || `<p class="say">No working to show.</p>`}</div>`;
};

// ------------------------------------------------------------------ clicks
document.addEventListener("click", async (ev) => {
  const t = ev.target.closest("button, [data-sel], [data-row], [data-pay], [data-node], [data-edge], [data-close]");
  if (!t) {
    closeFacts();
    return;
  }
  const d = t.dataset;
  if ("close" in d) { t.closest("dialog").close(); return; }
  if (!t.matches("[data-fact]")) closeFacts();
  if (d.go) { go(d.go); return; }
  if (d.src) { openSource(JSON.parse(d.src)); return; }
  if (d.ela) { openEla(d.ela, d.plain, d.file); return; }
  if (t.id === "case-details") { openDetails(); return; }
  if (t.id === "dev-reset") { resetAll(); return; }
  if (d.pick) { S.pick = d.pick; S.row = null; await load(false); $("#rpanel") && $("#rpanel").scrollIntoView({ block: "nearest" }); return; }
  if (d.sel) { S.sel = S.sel === d.sel ? null : d.sel; draw(); return; }
  if (d.row) { S.row = S.row === d.row ? null : d.row; $("#rpanel").innerHTML = PANELS[S.panel.type](S.panel); return; }
  if (d.pay) { S.pay = S.pay === d.pay ? null : d.pay; drawPays(); focusGraph(); return; }
  if (d.edge) { S.pay = d.edge; drawPays(); focusGraph(); $(`[data-pay="${CSS.escape(d.edge)}"]`)?.scrollIntoView({ block: "center" }); return; }
  if (d.node !== undefined) { S.focus = S.focus === d.node ? null : d.node; S.pay = null; drawPays(); drawBehaviour(); focusGraph(); return; }
  if (d.focus !== undefined) { S.focus = null; drawPays(); drawBehaviour(); focusGraph(); return; }
  if (d.zoom) { S.zoom = d.zoom; drawGraph(); return; }
  if (d.victim !== undefined) { S.victim = d.victim || null; S.focus = null; S.pay = null; await load(false); return; }
  if (d.tab) { S.tab = d.tab; if (S.step !== "papers") go("papers"); else draw(); return; }
  if (d.jump) { const el = document.getElementById(d.jump); if (el) { el.scrollIntoView({ block: "center" }); el.querySelector("button")?.focus(); } return; }
  if (d.paper) { const r = S.body.papers.rows[Number(d.paper)]; openPaper(r.n, r.title, r.file); return; }
  if (d.fact) { toggleFact(t, Number(d.fact)); return; }
  if (d.do) {
    if (d.do !== "read_new" && !can()) { toast(NEED, true); return; }
    await tryAct(d.do, d.args ? JSON.parse(d.args) : {});
    return;
  }
  if (d.remove) {
    const r = S.body.rows.find((x) => x.id === d.remove);
    await ask({ title: "Remove from the case", lead: `${r.file}: for a file added by mistake. Its copy and hash stay on `
      + "record; the trail and split are worked out again without it.", fields: [REASON()], submit: "Remove",
    out: true }, "remove_file", { evidence_id: r.id });
    S.sel = null;
    return;
  }
  if (d.kind) {
    const kinds = S.body.kinds || (S.panel && S.panel.kinds) || [];
    const row = (S.body.rows || []).find((x) => x.id === d.kind);
    const cur = row ? row.kind_value : S.panel && S.panel.kind_value;
    await ask({ title: "Set what it is", lead: "Set the right type and that file alone is read again.",
      fields: [{ name: "kind", label: "Type of file", type: "select", options: kinds, value: cur }],
      submit: "Set and read it again" }, "set_kind", { evidence_id: d.kind });
    return;
  }
  if (d.fixRow) {
    const r = S.panel.table.rows.find((x) => x.id === d.fixRow);
    await ask({ title: `Correct ${r.where.toLowerCase()}`, lead: "Only the UTR, the amount and the time can be "
      + "corrected. The row as read is kept.", fields: [{ name: "utr", label: "UTR", value: r.form.utr },
      { name: "amount", label: "Amount (₹)", value: r.form.amount }, { name: "ts", label: "Date and time",
        value: r.form.ts, hint: "Day first, for example 14-11-2026 10:32" }, REASON()], submit: "Save the correction" },
    "correct_row", { evidence_id: S.pick, obs_id: r.id });
    return;
  }
  if (d.outRow) {
    const r = S.panel.table.rows.find((x) => x.id === d.outRow);
    await ask({ title: "Leave out of the trail", lead: `${r.where} is left out of the trail; the reading stays on `
      + "record.", fields: [REASON()], submit: "Leave this row out", out: true }, "reject_row",
    { evidence_id: S.pick, obs_id: r.id });
    S.row = null;
    return;
  }
  if (d.fixClaim) {
    const c = S.panel.claims.find((x) => x.id === d.fixClaim);
    const f = c.form;
    const fields = c.chat ? [{ name: "payee", label: "Account or UPI ID named", value: f.payee }] : [
      { name: "utr", label: "UTR", value: f.utr }, { name: "amount", label: "Amount (₹)", value: f.amount },
      { name: "ts", label: "Date and time", value: f.ts, hint: "Day first, for example 14-11-2026 10:32" },
      { name: "payer", label: "Paid from (UPI id or account)", value: f.payer },
      { name: "payee", label: "Paid to (UPI id or account)", value: f.payee }];
    await ask({ title: c.open ? "Correct" : "Correct what was read", lead: `Type what the ${c.noun} shows. The reading `
      + "is kept on record.", fields: [...fields, REASON("Reason", "For example: OCR read 7 for ₹")],
    submit: "Save the correction" }, "correct_claim", { evidence_id: S.pick, obs_id: c.id, chat: c.chat });
    return;
  }
  if (d.rejectClaim) {
    const c = S.panel.claims.find((x) => x.id === d.rejectClaim);
    await ask({ title: "Reject this reading", lead: `Takes this ${c.noun}'s reading out of the case. The ${c.noun} and `
      + "the reading stay on record.", fields: [REASON()], submit: "Reject this reading", out: true }, "reject_claim",
    { evidence_id: S.pick, obs_id: c.id });
    return;
  }
  if (d.typed) {
    const o = JSON.parse(d.typed);
    await ask({ title: o.add ? "Add a payment the app did not read" : "Type the payment", lead: `Type the payment as `
      + `the ${o.complaint ? "complaint" : "picture"} shows it. It is recorded as your reading, with your name.`,
    fields: [...(o.complaint ? [{ name: "ack", label: "Acknowledgement no.", value: o.ack,
      hint: "The complaint's 14-digit NCRP acknowledgement number" }] : []), { name: "utr", label: "UTR" },
    { name: "amount", label: "Amount (₹)" }, { name: "ts", label: "Date and time", hint: "Day first, for example "
      + "14-11-2026 10:32" }, { name: "payer", label: "Paid from (UPI id or account)" },
    { name: "payee", label: "Paid to (UPI id or account)" }], submit: "Save" }, "type_payment",
    { evidence_id: S.pick, add: o.add, complaint: o.complaint });
    return;
  }
  if ("suggest" in d) {
    const f = S.panel.unreadable.suggestion.form;
    await ask({ title: "Verify the AI suggestion", lead: "These values were not read from the picture: the app matched "
      + "them with the case records. Check each one against the bank statement and change any that are wrong. It is "
      + "saved as your reading, with your name.", fields: [{ name: "utr", label: "UTR", value: f.utr },
      { name: "amount", label: "Amount (₹)", value: f.amount }, { name: "ts", label: "Date and time", value: f.ts,
        hint: "Day first, for example 14-11-2026 10:32" },
      { name: "payer", label: "Paid from (UPI id or account)", value: f.payer },
      { name: "payee", label: "Paid to (UPI id or account)", value: f.payee }], submit: "Save as verified" },
    "type_payment", { evidence_id: S.pick, add: false, complaint: false, from_suggestion: true });
    return;
  }
  if ("typeStatement" in d) { typeStatement(); return; }
  if (d.exclude) {
    const p = S.body.payments.find((x) => x.id === d.exclude);
    await ask({ title: "Not the victim's payment", lead: `${p.victim}, ${p.amount}, UTR ${p.utr}: excluding it takes it `
      + "out of the holds. The decision is kept on record.", fields: [REASON()], submit: "Exclude from the holds",
    out: true }, "exclude_payment", { transfer_id: p.id });
    return;
  }
  if (d.rejectHold) {
    const h = S.body.holds.find((x) => x.id === d.rejectHold);
    await ask({ title: "Do not approve", lead: `The hold of ${h.amount} on ${h.name} is recorded as not approved, with `
      + "your reason.", fields: [REASON()], submit: "Record: not approved", out: true }, "reject_hold", { hc_id: h.id });
  }
});

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape") { document.body.classList.add("tip-off"); closeFacts(); }
  if ((ev.key === "Enter" || ev.key === " ") && ev.target.matches("tr.pick, .g-node, .g-edge")) {
    ev.preventDefault();
    ev.target.click();
  }
});
/* The full account of a trail box, in a label just above the box (below it when there is no room above): the
   browser's own tooltip sat under the pointer, over the box's text (uv, 23 Dec). */
function nodeTip(e) {
  const n = e.target.closest && e.target.closest(".g-node[data-full]");
  let t = $("#gtip");
  if (!n) { if (t) t.hidden = true; return; }
  if (!t) { t = document.createElement("div"); t.id = "gtip"; t.className = "gtip"; t.setAttribute("aria-hidden", "true"); document.body.append(t); }
  t.textContent = n.dataset.full;
  t.hidden = false;
  const r = n.querySelector("rect").getBoundingClientRect();
  const h = t.offsetHeight;
  t.style.left = `${Math.max(4, r.left)}px`;
  t.style.top = `${r.top - h - 6 >= 4 ? r.top - h - 6 : r.bottom + 6}px`;
}
document.addEventListener("mouseover", nodeTip);
document.addEventListener("focusin", nodeTip);
document.addEventListener("scroll", () => { const t = $("#gtip"); if (t) t.hidden = true; }, true);

const tipOn = (e) => { if (!(e.target.closest && e.target.closest(".info"))) document.body.classList.remove("tip-off"); };
document.addEventListener("mouseover", tipOn);
document.addEventListener("focusin", tipOn);

function closeFacts() {
  $$(".chip[aria-expanded='true']").forEach((c) => { c.setAttribute("aria-expanded", "false"); c.querySelector(".pop")?.remove(); });
}

function toggleFact(chip, i) {
  const open = chip.getAttribute("aria-expanded") === "true";
  closeFacts();
  if (open) return;
  const f = S.head.facts[i];
  const pop = document.createElement("span");
  pop.className = "pop";
  pop.innerHTML = (f.rows.length ? `<dl class="facts">${f.rows.map(([k, val]) => val
    ? `<dt>${esc(k)}</dt><dd>${esc(val)}</dd>` : `<dt></dt><dd class="${f.mono ? "mono" : ""}">${esc(k)}</dd>`).join("")}` +
    `</dl>` : "") + `<span class="small" style="display:block">${esc(f.about)}</span>`;
  chip.append(pop);
  chip.setAttribute("aria-expanded", "true");
}

/* A statement no reader could read, typed by the officer: account, bank, holder, opening balance and each row. */
async function typeStatement() {
  if (!can()) { toast(NEED, true); return; }
  const cols = S.panel.columns;
  const row = () => `<tr>${cols.map((c) => `<td><input type="text" data-col="${esc(c)}" aria-label="${esc(c)}"` +
    `${c === "Page" ? ' value="1"' : ""}></td>`).join("")}</tr>`;
  const grid = `<div class="grid2"><label>Account number<input type="text" name="account"></label><label>Bank` +
    `<input type="text" name="bank"></label><label>Account holder, as printed<input type="text" name="holder"></label>` +
    `<label>Opening balance (₹)<input type="text" name="opening"></label></div><div class="tblwrap"><table ` +
    `class="tbl edit-tbl"><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>` +
    `<tbody id="st-rows">${row()}${row()}${row()}</tbody></table></div><p><button type="button" class="btn small" ` +
    `id="st-add">Add a row</button> <span class="hint">Dates day first: 14-11-2026 10:32</span></p>`;
  const p = form({ title: "Type the statement from the file", wide: true, lead: "Type the account and each row as "
    + "printed. The file stays in the case as received; what you type is recorded as your reading of it, with your "
    + "name, and the balance of each row is checked.", fields: [{ html: grid }], submit: "Save the statement" });
  $("#st-add").addEventListener("click", () => $("#st-rows").insertAdjacentHTML("beforeend", row()));
  const rows = () => $$("#st-rows tr").map((tr) => Object.fromEntries($$("input", tr).map((i) => [i.dataset.col, i.value])));
  let got = await p;
  while (got) {
    const done = busy("Reading that file again…", { job: jobUrl() });
    try {
      const res = await post(api("/act"), { action: "type_statement", by: officer(), evidence_id: S.pick,
        ...got.vals, rows: rows() }, false, xjob(done));
      done.ok();
      done();
      got.close();
      await load(false);
      return;
    } catch (e) {
      done.fail();
      done();
      got.error(e.refused || "Not recorded.");
      got = await new Promise((resolve) => {
        $("#form").onclose = () => resolve(null);
        $("#form-el").onsubmit = (ev) => {
          ev.preventDefault();
          resolve({ vals: Object.fromEntries(new FormData($("#form-el")).entries()), close: () => $("#form").close(),
            error: formError });
        };
      });
    }
  }
}

// ------------------------------------------------------------------ sign-in, the cases page, the top bar
$("#signin-form").addEventListener("submit", signIn);
/* The demo accounts (data/officers.md): picking one fills its ID and password, so officers can be switched by signing
   out and picking the other. Typing another ID still works; the record line then names no one until signed in. */
function pickOfficer() {
  const o = $("#signin-pick").selectedOptions[0];
  const f = $("#signin-form");
  f.elements.id.value = o.value;
  f.elements.password.value = o.dataset.password;
  $("#signin-as").textContent = o.dataset.name;
  $("#signin-err").hidden = true;
}
$("#signin-pick").addEventListener("change", pickOfficer);
$("#signin-form").elements.id.addEventListener("input", (ev) => {
  const o = [...$("#signin-pick").options].find((x) => x.value === ev.target.value.trim());
  if (o) $("#signin-pick").value = o.value;
  $("#signin-as").textContent = o ? o.dataset.name : "the officer of this ID";
});
$("#signout").addEventListener("click", async () => {
  try { await post("/api/signout", {}); } catch { /* signed out either way */ }
  location.hash = "#/";
  signedOut();
});
$("#case-find").addEventListener("input", drawDesk);
$("#desk-filters").addEventListener("click", (e) => {
  const t = e.target.closest("[data-filter]");
  if (t) { S.filter = t.dataset.filter; drawDesk(); }
});
$("#new-case").addEventListener("click", openNewCase);
$("#case-list").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-remove-case]");
  if (b) removeCase(b.dataset.removeCase);
});
$("#open-log").addEventListener("click", openLog);
$("#open-words").addEventListener("click", openWords);
$("#open-dev").addEventListener("click", openDev);
$("#dlg").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); });

const topSize = () => document.documentElement.style.setProperty("--top", `${$("#top").offsetHeight}px`);
new ResizeObserver(topSize).observe($("#top"));
start();
