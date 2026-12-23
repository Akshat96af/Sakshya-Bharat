"""What is on every step: the sidebar, the case header, the step bar, Back and Next, and the three dialogs
(checks, process log, source viewer), reachable from every step.

Dialogs are opened by name: open_dialog() records which one and reruns the app, and main.py opens it. Only one
dialog can be open at a time, so a source opened from the checks closes the checks first.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path

import streamlit as st

from app import case as cs
from app import errors
from app.look import WORDS, esc, mono, prose, rs, short, when, word
from sakshya_trail import intake, log, pdfread, tables
from sakshya_trail.common import plural
from sakshya_trail.contracts import Severity

SEVERITY_WORD = {Severity.serious: "Serious", Severity.warn: "Warning", Severity.info: "Note"}
LEGAL = {"s106_seizure": ("Seizure, s.106 BNSS",
                          ("The money is held as a seizure under section 106 of the BNSS: a notice to each bank "
                          "(s.106(1)) and a report to the Magistrate (s.106(3)). The papers are drafts for the "
                          "officer to check.")),
         "s107_attachment": ("Attachment, s.107 BNSS",
                             ("The money is to be attached under section 107 of the BNSS, on an order of the "
                             "Magistrate. The papers are drafts for the officer to check."))}
TRUTH = cs.CODE / "data" / "truth"


# ------------------------------------------------------------------ officer actions

class Ctx:
    """The open case for one screen run: its store, its view and the officer's name for decisions."""

    def __init__(self, store, view, by: str):
        self.store, self.v, self.by = store, view, by.strip()

    @property
    def can_decide(self) -> bool:
        return bool(self.by)

    def do(self, fn, message: str, recompute: bool = True, advance: str | None = None,
           keep: str | None = None) -> None:
        """Run an engine action, work the trail and split out again if numbers may change, and show the message.
        Without an officer's name nothing is recorded; an action the engine refuses says why and changes nothing.
        advance: the file just decided on the Readings step; the next reading still to check opens after the save
        (uv's test, 21 Dec). While it saves, the page says so and takes no clicks (look.css).
        keep: the key of the row just decided; the page comes back to it after the save instead of the top."""
        from sakshya_trail import pipeline

        if not self.can_decide:
            st.session_state["flash"] = "Nothing recorded: enter your name in the sidebar (Officer) first."
            st.rerun()
        with st.spinner("Saving and opening the next one…" if advance else "Saving…"):
            try:
                fn()
            except ValueError as e:
                st.session_state["flash"] = f"Nothing recorded: {e}."
                st.rerun()
            if recompute:
                pipeline.recompute(self.store)
        st.session_state["flash"] = message
        if advance:
            st.session_state["reading_advance"] = advance
        if keep:
            st.session_state["scroll_to"] = keep
        st.rerun(scope="app")


def flash() -> None:
    msg = st.session_state.pop("flash", None)
    if msg:
        st.html(f'<div class="strip">{esc(prose(msg))}</div>')


def info(text: str, about: str = "About this") -> str:
    """An (i) mark with text that is the same for every case (what a rule means, how a list is ordered): shown on
    hover, keyboard focus or tap, and read out by a screen reader as the mark's name. Never for anything the officer
    must know to act: that stays on the page (feedback B3)."""
    return (f'<span class="info" tabindex="0" role="img" aria-label="{esc(about)}: {esc(text)}">'
            f'<span class="tip" aria-hidden="true">{esc(text)}</span></span>')


def step_head(title: str, lead: str) -> None:
    """The step's title, with what the step is for in an (i) beside it."""
    st.html(f'<div class="head"><p class="title">{esc(title)}</p>{info(lead, "About this step")}</div>')


def sec_head(title: str, about: str | None = None, extra: str = "") -> str:
    """A section heading, with its (i) when the section has fixed explanation (B3); extra: e.g. the In use word."""
    return (f'<div class="head sechead"><p class="sec">{esc(title)}</p>'
            + (info(about, f"About {title}") if about else "") + (f"&ensp;{extra}" if extra else "") + "</div>")


NEED_NAME = "Enter your name at the top (Officer) to record decisions."


def need_name(ctx: Ctx) -> None:
    """Said right under the buttons it disables, so a faded button never looks broken (feedback B4)."""
    if not ctx.can_decide:
        st.html(f'<p class="say">{NEED_NAME}</p>')


def open_dialog(kind: str, arg=None) -> None:
    st.session_state["dialog"] = (kind, arg)
    st.rerun()


def popover(label: str, key: str, **kw):
    """A popover that shuts when a dialog opens (app check 2: Split's Source popover stayed on top of the Source
    dialog and covered the picture). Its open state is kept under its key, so it also stays open through a rerun
    started inside it and never closes under the officer's next click."""
    if st.session_state.get("dialog") is not None and st.session_state.get(key):
        st.session_state[key] = False                  # set before it is drawn in this run: allowed
    return st.popover(label, key=key, on_change="rerun", **kw)


# ------------------------------------------------------------------ places and sources

def place(src) -> str:
    """Where a value was read, in the officer's words: "file, sheet X, row 9"; "file, page 2, line 14" (a PDF);
    "file, page 1, lines 12-13" (a complaint's row over two lines)."""
    parts = [src.file]
    if src.page:
        parts.append(f"page {src.page}")
    if src.sheet:
        parts.append(f"sheet {src.sheet}")
    if src.row:
        parts.append(f"line {src.row}" if src.page else f"row {src.row}")
    elif src.line_start:
        parts.append(f"lines {src.line_start}-{src.line_end}" if src.line_end and src.line_end != src.line_start
                     else f"line {src.line_start}")
    return ", ".join(parts)


def _where(s) -> tuple:
    return (s.evidence_id, s.page, s.sheet, s.row, s.line_start, tuple(s.bbox) if s.bbox else None)


def source_buttons(sources, key: str, limit: int = 3) -> None:
    """Each source as a quiet button that opens the source viewer at that place (two boxes on one picture are two
    places). Past the first few, the rest sit in a list that opens on click."""
    seen, keys = [], set()
    for s in sources:
        if _where(s) not in keys:
            keys.add(_where(s))
            seen.append(s)

    def button(n: int, s) -> None:
        label = place(s) + (" (box)" if s.bbox else "")
        if st.button(label, key=f"{key}-src-{n}", type="tertiary", help="Open the source at this place",
                     icon=":material/open_in_new:"):           # looks clickable, not like plain text (A12)
            open_dialog("source", s.model_dump(mode="json"))

    for n, s in enumerate(seen[:limit]):
        button(n, s)
    if len(seen) > limit:
        with popover(plural(len(seen) - limit, "more place"), f"{key}-more", type="tertiary"):
            for n, s in enumerate(seen[limit:], limit):
                button(n, s)


# ------------------------------------------------------------------ top bar and sidebar
# uv, 22 Dec: the six steps are the sidebar (the process the officer follows, always in view); the case, the officer's
# name, the checks and the process log sit in one slim bar at the top, with fewer details than the old sidebar.

def topbar():
    """The bar at the top of the page: the case picker goes in first, the tools once the case is open."""
    return st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="topbar")


def sidebar(cases: list, case_id: str | None, bar=None) -> str | None:
    """The case picker, in the top bar. Returns the case picked, or None when there is none."""
    with st.sidebar:
        st.html('<div class="sub" style="margin-top:0">Sakshya-Trail</div>'
                '<div class="small">Money trail and holds for cyber fraud cases</div>')
    if not cases:
        st.html('<p class="say">No case folders found.</p>')
        return None
    ids = [m.case_id for m in cases]
    names = {m.case_id: cs.picker_name(m) for m in cases}
    index = ids.index(case_id) if case_id in ids else 0
    with bar if bar is not None else st.container():
        return st.selectbox("Case", ids, index=index, format_func=lambda c: names[c], key="case_pick", width=440)


def sidebar_case(ctx: Ctx, bar=None) -> None:
    """The officer's name, the checks and the process log, in the top bar."""
    v = ctx.v
    with bar if bar is not None else st.container():
        st.text_input("Officer", key="officer", width=230,
                      help="Your name and rank, recorded with every decision you make.")
        serious = len(v.serious)
        label = f"Checks ({len(group_checks(v))})" + (f", {serious} serious" if serious else "")
        if st.button(label, key="open-checks", type="primary" if serious else "secondary"):
            open_dialog("checks")
        if st.button("Process log", key="open-log"):
            open_dialog("log")


def sidebar_foot(v) -> None:
    """Under the steps: the words used, and the team's developer panel."""
    with st.sidebar, st.container(key="sidefoot"):
        with st.popover("Words used", width="stretch"):
            st.html('<table class="tbl"><tr><th>Word</th><th>Meaning</th></tr>' + "".join(
                f"<tr><td>{word(w)}</td><td>{esc(m)}</td></tr>" for w, m in WORDS.items()) + "</table>")
        with st.expander("Developer", expanded=False):
            developer(v)


def developer(v) -> None:
    """Expected answers, OCR engine and timings, record counts. Never needed for casework."""
    st.html('<p class="small">For the team: not part of the officer\'s work.</p>')
    truth = TRUTH / f"{v.meta.case_id}.json"
    if truth.is_file():
        want = json.loads(truth.read_text(encoding="utf-8"))["splits"]
        rows = []
        for rule in ("sequence", "pro_rata"):
            got = {a.entity_id: a for a in v.splits.get(rule, [])}
            for h in want[rule]["holds"]:
                a = got.get(h["account_or_upi"])
                same = a is not None and a.hold_paise == h["hold_paise"] and a.hold_kind.value == h["hold_kind"]
                rows.append(f"<tr><td>{cs.rule_name(rule)}</td><td>{mono(h['account_or_upi'])}</td>"
                            f"<td class='num'>{rs(h['hold_paise'])}</td>"
                            f"<td class='num'>{rs(a.hold_paise) if a else '-'}</td>"
                            f"<td>{word('Done' if same else 'Changed', 'Same as expected' if same else 'Differs')}"
                            "</td></tr>")
        st.html('<div class="small">Expected holds (truth file) and computed</div><table class="tbl"><tr><th>Rule'
                '</th><th>Account</th><th class="num">Expected</th><th class="num">Now</th><th></th></tr>'
                + "".join(rows) + "</table>")
    for s in v.screens:
        st.html(f'<div class="small">{esc(s.evidence_id)}: {esc(s.engine or "no engine")} '
                f'{esc((s.engine_model or "")[:60])}, {s.seconds:.1f} s{" (cache)" if s.from_cache else ""}</div>')
    st.html(f'<div class="small">{len(v.evidence)} files, {len(v.observations)} rows read, {len(v.transfers)} '
            f'payments, {len(v.entities)} accounts, {len(v.checks)} checks, {len(v.decisions)} decisions, '
            f'{len(v.log)} log lines. Store: {esc(v.store.path)}</div>')


# ------------------------------------------------------------------ case header

def header(v) -> None:
    m = v.meta
    left, right = st.columns([5, 1.3], vertical_alignment="top")
    with left:
        st.html(f'<p class="case-name">{esc(cs.title(m))}</p>')
    with right:
        words = ([word("Provisional")] if v.provisional else []) + [
            (f'<span class="small" title="The revision goes up with every new file and every correction">'
            f"Revision {v.revision}</span>")]
        st.html('<div style="text-align:right;line-height:1.9">' + "&ensp;".join(words)
                + '<div class="synthetic" title="Every file in this case is made up for testing and the demo">'
                  "synthetic data</div></div>")
    legal, legal_help = LEGAL.get(m.legal_basis.value, (m.legal_basis.value, ""))
    with st.container(horizontal=True, gap="small", key="casefacts"):
        with st.popover(f"FIR {m.fir_no}/{m.fir_year}", icon=":material/info:", type="tertiary"):
            st.html(f'<dl class="facts"><dt>FIR</dt><dd>{esc(m.fir_no)}/{m.fir_year}</dd>'
                    f"<dt>Date</dt><dd>{esc(m.fir_date)}</dd>"
                    + (f"<dt>Zero FIR</dt><dd>transferred from {esc(m.zero_fir.transferring_ps)} "
                       f"({esc(m.zero_fir.original_no)})</dd>" if m.zero_fir and m.zero_fir.is_zero_fir else "")
                    + (f"<dt>CNR</dt><dd>{esc(m.cnr)}</dd>" if m.cnr else "") + "</dl>"
                    '<p class="small">The First Information Report. Every paper quotes its number and date.</p>')
        with st.popover(f"{m.police_station}, {m.district}", icon=":material/info:", type="tertiary"):
            st.html(f'<dl class="facts"><dt>Police station</dt><dd>{esc(m.police_station)}</dd>'
                    f"<dt>District</dt><dd>{esc(m.district)}</dd><dt>State</dt><dd>{esc(m.state)}</dd></dl>")
        with st.popover(f"IO {m.io_rank} {m.io_name}", icon=":material/info:", type="tertiary"):
            st.html(f'<p class="small">The Investigating Officer named in the case file: {esc(m.io_rank)} '
                    f"{esc(m.io_name)}. Decisions record the name entered in the sidebar.</p>")
        with st.popover(", ".join(m.offence_sections) or "Sections", icon=":material/info:", type="tertiary"):
            st.html('<p class="small">The offence sections in the FIR, as written there.</p>'
                    + "".join(f"<div>{esc(s)}</div>" for s in m.offence_sections))
        with st.popover(legal, icon=":material/info:", type="tertiary"):
            st.html(f'<p class="small">{esc(legal_help)}</p>')
        with st.popover(f"NCRP: {plural(len(m.ncrp_ack_nos), 'complaint')}", icon=":material/info:", type="tertiary"):
            st.html('<p class="small">Acknowledgement numbers of the complaints on the National Cybercrime '
                    "Reporting Portal, one per victim.</p>"
                    + "".join(f"<div>{mono(a)}</div>" for a in m.ncrp_ack_nos))


# ------------------------------------------------------------------ step bar and foot

def go(step: str) -> None:
    """Open another step, at its top: Next, Back and the step bar never leave the officer at the bottom of the new
    step (feedback A4)."""
    st.session_state["step"] = step
    st.session_state["scroll_top"] = st.session_state.get("scroll_top_n", 0) + 1
    st.session_state["scroll_top_n"] = st.session_state["scroll_top"]
    st.rerun()


# Fixed scripts, no case data in them (st.html runs them only with unsafe_allow_javascript).
_TOP = ("<script>/*{n}*/(function(){{const m=document.querySelector('[data-testid=\"stMain\"]');"
        "if(m)m.scrollTo(0,0);window.scrollTo(0,0);}})();</script>")
# Esc hides an open (i) until the pointer or focus moves on (WCAG 2.2 SC 1.4.13, dismissible; feedback B3).
_ESC = ("<script>if(!window.__tipEsc){window.__tipEsc=1;"
        "document.addEventListener('keydown',e=>{if(e.key==='Escape')document.body.classList.add('tip-off');});"
        "const on=e=>{if(!(e.target.closest&&e.target.closest('.info')))document.body.classList.remove('tip-off');};"
        "document.addEventListener('mouseover',on);document.addEventListener('focusin',on);}</script>")


# Back to the row just decided (Approve): waits for the row to be drawn, then centres it (uv's test, 21 Dec).
_KEEP = ("<script>(function(){{let k=0;const go=()=>{{const el=document.querySelector('.st-key-{key}');"
         "if(el){{el.scrollIntoView({{block:'center'}});}}else if(k++<40){{setTimeout(go,100);}}}};"
         "setTimeout(go,50);}})();</script>")


def page_scripts() -> None:
    """The small page scripts: back to the top after a step change, back to a decided row, Esc for the (i) marks."""
    n = st.session_state.pop("scroll_top", None)
    keep = re.sub(r"[^A-Za-z0-9_-]", "-", st.session_state.pop("scroll_to", "") or "")
    st.html(_ESC + (_TOP.format(n=n) if n else "") + (_KEEP.format(key=keep) if keep else ""),
            unsafe_allow_javascript=True, width="content")


def stepbar(states: list, current: str) -> str:
    """The six steps down the sidebar, in order, each with its status word; the open one is marked."""
    with st.sidebar, st.container(key="stepnav", gap=None):
        st.html('<p class="navhead">Steps</p>')
        for n, s in enumerate(states, 1):
            key = f"stepcur-{s.key}" if s.key == current else f"step-{s.key}"
            with st.container(key=key, gap=None):
                if st.button(f"{n}\u2002{s.name}", key=f"go-{s.key}", type="tertiary", help=s.hover,
                             width="stretch"):
                    go(s.key)
                st.html(word(s.word, s.hover))
    return current


def waiting(state, states) -> bool:
    """A step that cannot run yet says what to finish first, with a way there (K-3). True when waiting."""
    if not state.blocked_by:
        return False
    st.html(f'<p class="lead">This step waits for {esc(state.blocked_by)}.</p>')
    first = next((s for s in states if s.key == state.go), None)
    if first and st.button(f"Go to {first.name}", key=f"wait-go-{state.key}", type="primary"):
        go(first.key)
    return True


def foot(states: list, current: str, ready: bool = False) -> None:
    """Back and Next. Next is the main action once the step's own work is done (ready)."""
    keys = [s.key for s in states]
    i = keys.index(current)
    st.html('<div style="height:10px;border-bottom:1px solid var(--hair);margin-bottom:10px"></div>')
    with st.container(horizontal=True, gap="small"):
        if i > 0 and st.button(f"Back: {states[i - 1].name}", key="foot-back"):
            go(keys[i - 1])
        if i < len(keys) - 1 and st.button(f"Next: {states[i + 1].name}", key="foot-next",
                                           type="primary" if ready else "secondary"):
            go(keys[i + 1])


# ------------------------------------------------------------------ checks

def group_checks(v) -> list[dict]:
    """Checks as the officer reads them: one per finding (a split check found under both rules is one item)."""
    out: dict = {}
    for k in v.checks:
        rule = next((r for r in ("sequence", "pro_rata") if k.check_id.startswith(f"split-{r}-")), None)
        key = (k.code, k.message)
        if key in out:
            if rule:
                out[key]["rules"].add(rule)
            out[key]["sources"] += k.sources
            continue
        out[key] = {"check": k, "rules": {rule} if rule else set(), "sources": list(k.sources)}
    order = {Severity.serious: 0, Severity.warn: 1, Severity.info: 2}
    return sorted(out.values(), key=lambda g: order[g["check"].severity])


def check_item(g: dict, key: str) -> None:
    k = g["check"]
    rules = g["rules"]
    tag = "" if not rules or len(rules) == 2 else f" (under the {cs.rule_name(next(iter(rules)))} rule)"
    cls = "rule-serious" if k.severity == Severity.serious else ""
    st.html(f'<div class="{cls}" style="margin-top:6px">{word(SEVERITY_WORD[k.severity])}&ensp;'
            f'<span style="color:var(--ink)">{esc(prose(k.message))}{esc(tag)}</span></div>')
    source_buttons(g.get("sources", k.sources), key)
    with st.expander("Cause and what to do"):
        st.html(f'<dl class="facts"><dt>Likely cause</dt><dd>{esc(prose(k.likely_cause))}</dd>'
                f"<dt>What to do</dt><dd>{esc(prose(k.what_to_do))}</dd></dl>")


@st.dialog("Checks", width="large")
def checks_dialog(v) -> None:
    groups = group_checks(v)
    if not groups:
        st.html('<p class="lead">No checks: the files, the trail and the split agree with each other.</p>')
        return
    serious = [g for g in groups if g["check"].severity == Severity.serious]
    warns = [g for g in groups if g["check"].severity == Severity.warn]
    notes = [g for g in groups if g["check"].severity == Severity.info]
    counts = [(f"no {w}s" if not n else plural(n, w)) for n, w in
              ((len(serious), "serious check"), (len(warns), "warning"), (len(notes), "note"))]
    line = f"{counts[0]}, {counts[1]} and {counts[2]}."
    st.html(f'<p class="lead">{esc(line[:1].upper() + line[1:])}'
            + (" Holds and papers stay provisional until every serious check is resolved." if serious else "")
            + "</p>")
    for n, g in enumerate(serious + warns):
        check_item(g, f"chk-{n}")
    if notes:
        with st.expander(f"Notes ({len(notes)})"):
            for n, g in enumerate(notes):
                check_item(g, f"note-{n}")


# ------------------------------------------------------------------ process log

@st.dialog("Process log", width="large")
def log_dialog(v) -> None:
    ok = log.chain_ok(v.meta.case_id, v.store.runs_dir)
    st.html(f'<p class="lead">{len(v.log)} entries, newest first.&ensp;'
            + (word("Chain intact", "Every line is chained to the one before it; nothing was changed or cut.")
               if ok else word("Chain broken", "The log was changed or cut after it was written.", "serious"))
            + "</p>")
    make = getattr(log, "report", None)
    if make:                                            # made on click: no stale link after a rerun (A9)
        st.download_button("Download the process report", lambda: make(v.meta.case_id, v.store.runs_dir),
                           file_name=f"{v.meta.case_id}_process_report.html",
                           mime="text/html", icon=":material/download:", key=f"log-report-{v.meta.case_id}",
                           on_click="ignore")
    rows = []
    for e in reversed(v.log):
        files = ", ".join(f"{f.evidence_id} {short(f.sha256)}" for f in e.files)
        rows.append(f"<tr><td class='small' style='white-space:nowrap'>{esc(when(e.ts))}</td>"
                    f"<td>{word('Officer' if e.actor.value == 'officer' else 'Tool', 'Who did this step')}</td>"
                    f"<td>{esc(prose(e.plain_en))}"
                    + (f"<div class='small'>Files: {esc(files)}</div>" if files else "") + "</td></tr>")
    st.html('<table class="tbl"><tr><th>When</th><th>By</th><th>What happened</th></tr>' + "".join(rows)
            + "</table>")


# ------------------------------------------------------------------ source viewer

@st.dialog("Source", width="large")
def source_dialog(v, src: dict) -> None:
    from sakshya_trail.contracts import Source

    s = Source.model_validate(src)
    ev = v.ev(s.evidence_id)
    if ev is None:
        st.html(f'<p class="lead">{esc(s.file)} is not in this case any more.</p>')
        return
    st.html(f'<p class="sub" style="margin-top:0">{esc(place(s))}</p>'
            f'<p class="small">{esc(ev.evidence_id)}, {esc(cs.KIND_NAMES.get(ev.kind, "file"))}, '
            f'sha256 <span class="mono">{esc(short(ev.sha256))}</span> (in full in the evidence register), '
            f"added {esc(when(ev.added_at))}</p>")
    path = Path(ev.stored_path)
    try:
        data = path.read_bytes()                          # read once: the bytes shown are the bytes hashed
    except OSError:
        data = None
    now = hashlib.sha256(data).hexdigest() if data is not None else None
    if now != ev.sha256:                                  # never show changed bytes as the source that was read
        st.html('<p class="lead">' + word("Serious") + "&ensp;The case copy of this file "
                + ("is missing" if now is None else "changed after it was added (its sha256 differs)")
                + ", so it is not shown. See the checks (HASH_CHANGED); add the file as received again.</p>")
        return
    # the original file, the very bytes that were hashed; made on click, so no link goes stale (A7, A9)
    st.download_button("Download the original file", lambda: path.read_bytes(), file_name=Path(ev.file).name,
                       key=f"orig-{ev.evidence_id}", type="tertiary", on_click="ignore", icon=":material/download:",
                       help="The file as received, byte for byte (its sha256 is above)")
    suffix = path.suffix.lower()
    if suffix in tables.TABLE_SUFFIXES:
        _table_view(data, suffix, s)
    elif suffix in intake.IMAGE_SUFFIXES:
        _picture_view(data, s)
    elif suffix == ".pdf":
        _pdf_view(data, s)
    else:
        st.html('<p class="small">No preview for this kind of file. The copy in the case is the file as received '
                "(its sha256 is above).</p>")


def _table_view(data: bytes, suffix: str, s) -> None:
    try:
        sheets = tables.load_bytes(data, suffix)
    except Exception as e:  # noqa: BLE001 - shown only
        st.html(errors.inline(e, "The file cannot be shown", "file preview"))
        return
    sheet = next((x for x in sheets if x[0] == s.sheet), sheets[0] if sheets else None)
    if sheet is None:
        st.html('<p class="small">The file has no rows.</p>')
        return
    rows = sheet[1]
    if s.row:
        near = [r for r in rows if abs(r[0] - s.row) <= 6]
        hit = next((cells for n, cells in near if n == s.row), None)
        if hit:                                      # the row's every value in view, money included (feedback A6)
            st.html(f'<p class="say"><b>Row {s.row}:</b> '
                    + " · ".join(esc(_cell(c)) for c in hit if c not in (None, "")) + "</p>")
    else:
        near = rows[:16]
    width = max((len(c) for _, c in near), default=0)
    out = []
    for n, cells in near:
        cls = ' class="hit"' if n == s.row else ""
        tds = "".join(f"<td>{esc(_cell(c))}</td>" for c in cells + [None] * (width - len(cells)))
        out.append(f'<tr{cls}><td class="small num">{n}</td>{tds}</tr>')
    st.html('<div style="overflow-x:auto"><table class="tbl"><tr><th class="num">Row</th>'
            + "<th></th>" * width + "</tr>" + "".join(out) + "</table></div>"
            + ('<p class="small">The highlighted row is the one the value came from; row numbers are as shown '
               "when the file is opened.</p>" if s.row else ""))


def _cell(c) -> str:
    if c is None:
        return ""
    if hasattr(c, "strftime"):
        return c.strftime("%d-%m-%Y %H:%M:%S") if getattr(c, "hour", 0) or getattr(c, "minute", 0) else \
            c.strftime("%d-%m-%Y")
    return str(c)


def _picture_view(data: bytes, s) -> None:
    from PIL import Image, ImageDraw

    from sakshya_trail import claims

    problem, _ = claims.picture_problem(data)
    if problem:
        st.html(f'<p class="small">The picture {esc(problem["message"])}.</p>')
        return
    im = Image.open(io.BytesIO(data), formats=claims.FORMATS)
    im.seek(0)
    im = im.convert("RGB")
    boxes = [s.bbox] if s.bbox else []
    draw = ImageDraw.Draw(im)
    for b in boxes:
        x0, y0, x1, y1 = b
        draw.rectangle((x0 - 4, y0 - 4, x1 + 4, y1 + 4), outline=(15, 35, 65), width=3)
    st.image(im, width=min(560, im.width))
    if boxes:
        st.html('<p class="small">The box marks where the value was read.</p>')


def _turn(key: str, step: int) -> None:
    st.session_state[key] = st.session_state.get(key, 1) + step


def _pdf_view(data: bytes, s) -> None:
    """The page the value came from, its row boxed; other pages one click away."""
    try:
        import pdfplumber
    except ImportError:
        st.html('<p class="small">PDF preview needs pdfplumber.</p>')
        return
    key = f"pdfpage-{s.evidence_id}-{s.page}-{s.row}-{s.line_start}"
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            count = len(pdf.pages)
            shown = min(max(1, st.session_state.setdefault(key, s.page or 1)), count)
            st.session_state[key] = shown
            if count > 1:
                with st.container(horizontal=True, gap="small", vertical_alignment="center"):
                    st.button("Previous page", key=f"{key}-prev", disabled=shown <= 1, on_click=_turn,
                              args=(key, -1), icon=":material/chevron_left:")
                    st.html(f'<p class="small" style="margin:0">Page {shown} of {count}</p>')
                    st.button("Next page", key=f"{key}-next", disabled=shown >= count, on_click=_turn,
                              args=(key, 1), icon=":material/chevron_right:")
            page = pdf.pages[shown - 1]
            img = page.to_image(resolution=pdfread.fit_dpi(page.width, page.height, 110, pdfread.PREVIEW_PIXELS))
            here = s.bbox and shown == (s.page or 1)
            if here:
                x0, top, x1, bottom = s.bbox
                img.draw_rect((max(0, x0 - 3), max(0, top - 2), x1 + 3, bottom + 2), stroke=(15, 35, 65),
                              stroke_width=2, fill=None)
            st.image(img.annotated, width=700)
            if here:
                st.html('<p class="small">The box marks the row the value was read from.</p>')
            elif s.page and shown != s.page:
                st.html(f'<p class="say">The value was read on page {s.page}.</p>')
    except Exception as e:  # noqa: BLE001 - shown only
        st.html(errors.inline(e, "The page cannot be shown", "PDF preview"))


def money(paise) -> str:
    return rs(paise)


def skipped_cases(skipped: list[tuple[str, str]]) -> None:
    """Case folders the picker cannot open, each with its reason (a folder never disappears without one)."""
    if skipped:
        st.sidebar.html('<p class="small"><b>Case folders not opened:</b></p><ul class="small">'
                        + "".join(f"<li><b>{esc(name)}</b>: {esc(why)}</li>" for name, why in skipped) + "</ul>")
