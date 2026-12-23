"""Step 2, Readings: what was read from each file, and the officer's check of it before the trail is used (D-05).

One panel per file. A statement is confirmed as read (account, holder, bank, period, balances) or its rows are
corrected; a payment read from a picture or listed in an NCRP complaint is a claim, confirmed, corrected or
rejected, never proof by itself. A statement no reader could read is typed by the officer; a file the sorter could
not place is given its kind. Every correction is a decision: the reading stays as read, and the trail and split are
worked out again.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd
import streamlit as st

from app import case as cs
from app import frame, look
from app.look import REPORT_KIND, day, esc, mono, rs, when, word
from sakshya_trail import claims, pipeline, read, review
from sakshya_trail.common import plural
from sakshya_trail.contracts import CheckCode, EvidenceKind, ObservationKind

STATE_WORD = {"to_check": "To check", "changed": "Changed", "confirmed": "Confirmed", "corrected": "Corrected",
              "rejected": "Rejected"}
DECISION_WORD = {"correct": "Corrected", "reject": "Left out", "confirm": "Confirmed", "accept": "Confirmed"}
BALANCE_CODES = (CheckCode.BALANCE_BREAK, CheckCode.OPENING_BALANCE_ASSUMED, CheckCode.OVERDRAFT)
FORM_KEY = {"utr": "utr", "amount_paise": "amount_paise", "ts": "ts", "claim_payer_upi": "payer",
            "claim_payer_acct": "payer", "counterparty_upi": "payee", "counterparty_acct": "payee"}
FIELD_NAMES = {"utr": "UTR", "amount_paise": "Amount", "ts": "Date and time", "claim_payer_upi": "Paid from",
               "claim_payer_acct": "Paid from", "counterparty_upi": "Paid to", "counterparty_acct": "Paid to"}


def file_state(v, e) -> str:
    items = [i for i in v.review.items if i.evidence_id == e.evidence_id]
    if not items or not any(i.picture for i in items) and all(i.state in ("to_check", "changed") for i in items):
        return v.file_word(e)        # a statement or report only looked over: shown as read, not "To check"
    order = ["changed", "to_check", "rejected", "corrected", "confirmed"]
    return STATE_WORD[min((i.state for i in items), key=order.index)]


def checked_words(items) -> str:
    """How far the officer is with the screenshot readings, each decision counted apart (app check 2, bug 6: "5 of
    5 confirmed" counted rejected and corrected readings as confirmed): "5 screenshot readings: 3 confirmed,
    1 corrected, 1 rejected." A reading read anew since the decision is still to check."""
    pics = [i for i in items if i.picture]
    if not pics:
        return ""
    count = {s: sum((i.state if not i.is_open else "to_check") == s for i in pics)
             for s in ("confirmed", "corrected", "rejected", "to_check")}
    words = {"to_check": "still to check"}
    return (f"{plural(len(pics), 'screenshot reading')}: "
            + ", ".join(f"{n} {words.get(s, s)}" for s, n in count.items() if n) + ".")


def how_read(screen) -> str:
    """How a picture was read, for the officer: the OCR engine and its own time, then the second reader (the local AI
    model) and its own time, or that it gave no answer (app check 2, bug 12: "read by paddleocr, 81.3 s" included
    the second reader's failed try)."""
    if screen.engine is None:
        return "no OCR engine could read it"
    how = f"read by {screen.engine}" + (f", {screen.seconds:.1f} s" if screen.seconds and not screen.from_cache else "")
    helped = next((n for n in screen.notes if n.startswith("second reader ") and ": agrees on" in n), None)
    failed = next((n for n in screen.notes if n.startswith("second reader: ")), None)
    if helped:                                           # vlm.py: the local model checked or filled values
        model = helped.removeprefix("second reader ").split(" (")[0]
        took = re.search(r"; took ([\d.]+) s$", helped)
        how += f", then by a second reader, the local AI model {model}" + (f", {took.group(1)} s" if took else "")
    elif failed:                                         # vlm._failed: "second reader: <why>; the picture was ..."
        why = failed.removeprefix("second reader: ").split("; the picture")[0]
        after = re.search(r"after (\d+) s", why)
        timed_out = after is not None and ("timeout" in why.lower() or "timed out" in why.lower())
        how += ("; the second reader (the local AI model) "
                + (f"timed out after {after.group(1)} s" if timed_out
                   else "gave no usable answer" + (f" after {after.group(1)} s" if after else ""))
                + ", so OCR's reading is used")
    return how + (" (read before; the stored reading was used)" if screen.from_cache else "")


def _do(ctx, e, fn, message: str, recompute: bool = True) -> None:
    """A decision on a reading: saved, then the next reading still to check opens (uv's test, 21 Dec)."""
    ctx.do(fn, message, recompute=recompute, advance=e.evidence_id)


def next_to_check(v, ids: list[str], current: str | None) -> str | None:
    """The file to open after a decision on `current`: itself while it still has a reading to check, else the next
    file in list order with one (from the top again after the last), else None."""
    open_ids = {i.evidence_id for i in v.review.items if i.is_open}
    if current in open_ids:
        return current
    start = ids.index(current) + 1 if current in ids else 0
    return next((i for i in ids[start:] + ids[:start] if i in open_ids), None)


def show(ctx: frame.Ctx, state, states) -> None:
    v = ctx.v
    frame.step_head("Readings", "What the app read from each file. Look over the statements and reports; confirm "
                                "each payment read from a screenshot. The money trail opens once those are confirmed.")
    frame.flash()
    files = [e for e in v.evidence if e.evidence_id not in v.removed]
    if not files:
        st.html('<p class="lead">No files in the case yet.</p>')
        frame.foot(states, "readings")
        return
    total, left = sum(i.picture for i in v.review.items), v.review.open
    if total:
        st.html(f'<div class="strip">{esc(checked_words(v.review.items))}'
                + (" The trail uses the rows as read, with your corrections." if not left else "") + "</div>")
    else:
        st.html('<div class="strip">No screenshots to confirm. Look over each file below, then go on to the '
                "money trail.</div>")
    ids = [e.evidence_id for e in files]
    decided = st.session_state.pop("reading_advance", None)
    if decided is not None:
        nxt = next_to_check(v, ids, decided)
        if nxt:
            st.session_state["reading_pick"] = nxt
        else:
            st.html('<div class="strip">Every reading is checked. <b>Next: Money trail</b> at the foot of the page '
                    "opens the trail.</div>")
    _panel(ctx.store.case_id, str(ctx.store.runs_dir), v, ctx.by, ids)
    frame.foot(states, "readings", ready=not left)


@st.fragment
def _panel(case_id: str, runs: str, v, by: str, ids: list[str]) -> None:
    """The file list and the open file's reading. Picking another file reruns only this part, with the case data
    of the last full run (feedback: switching pictures took 1.5-3 s on busy cases while the whole case was rebuilt).
    The store is opened here because the full run closes its own; a decision still reruns the whole page."""
    from app import errors
    from sakshya_trail.store import Store

    try:
        with Store(case_id, runs) as store:
            ctx = frame.Ctx(store, v, by)
            files = [e for e in v.evidence if e.evidence_id in ids]
            sel = st.session_state.get("reading_pick")
            if sel not in ids:
                sel = next((i.evidence_id for i in v.review.items if i.is_open), ids[0])
            col_list, col_panel = st.columns([1, 2.7], gap="large")
            with col_list, st.container(key="readlist", gap=None):   # grey list beside a white reading (look.css)
                for e in files:
                    key = f"picked-{e.evidence_id}" if e.evidence_id == sel else f"pick-{e.evidence_id}"
                    with st.container(key=key, gap=None):
                        if st.button(look.breakable(Path(e.file).name), key=f"pickbtn-{e.evidence_id}", type="tertiary",
                                     width="stretch", help=e.file):
                            st.session_state["reading_pick"] = e.evidence_id
                            st.rerun(scope="fragment")     # only this panel: the case is not rebuilt
                        kind = esc(cs.KIND_NAMES.get(e.kind, "File"))
                        st.html(f'<div class="small" style="padding:0 0 6px 10px">{kind}'
                                f"&ensp;{word(file_state(v, e))}</div>")
            with col_panel, st.container(key="readpanel"):
                e = v.ev(sel)
                if e.kind == EvidenceKind.statement:
                    _statement(ctx, e)
                elif e.kind == EvidenceKind.trail_report:
                    _report(ctx, e)
                elif e.kind == EvidenceKind.screenshot:
                    _screenshot(ctx, e)
                elif e.kind == EvidenceKind.ncrp_complaint:
                    _complaint(ctx, e)
                else:
                    _other(ctx, e)
    except Exception as exc:  # noqa: BLE001 - a fragment's own rerun is outside the page's error guard
        errors.show(errors.diagnose(exc, step="Readings", case_id=case_id))


# ------------------------------------------------------------------ panels

def _title(e, state_word: str) -> None:
    st.html(f'<p class="sec">{esc(e.file)}&ensp;{word(state_word)}</p>')


def _checks_here(v, e, codes=None) -> list:
    return [k for k in v.checks_for(e.evidence_id) if codes is None or k.code in codes]


def _statement(ctx, e) -> None:
    v = ctx.v
    _title(e, file_state(v, e))
    statements = [s for s in v.statements if s.evidence_id == e.evidence_id]
    printed = read.printed_details(e.stored_path)
    if not statements:
        st.html('<p class="lead">No rows were taken from this file.</p>')
        for n, k in enumerate(_checks_here(v, e)):
            frame.check_item({"check": k, "rules": set()}, f"stchk-{e.evidence_id}-{n}")
        _open_button(e)
        with st.expander("Type the statement from the file", expanded=e.stored_path.lower().endswith(".pdf")):
            _statement_form(ctx, e)
        return
    for s in statements:
        d = next((x for x in printed if str(x.get("account") or "") == s.owner_acct), {})   # by account, not order
        item = next((i for i in v.review.items if i.target_id == s.statement_id), None)
        st.html('<dl class="facts">'
                f"<dt>Account</dt><dd>{mono(s.owner_acct)}</dd>"
                f"<dt>Holder</dt><dd>{esc(d.get('holder') or 'not printed in the file')}</dd>"
                f"<dt>Bank</dt><dd>{esc(s.bank)}</dd>"
                f"<dt>Period</dt><dd>{esc(day(s.period_start))} to {esc(day(s.period_end))}</dd>"
                f"<dt>Opening balance</dt><dd>{esc(rs(s.opening_balance_paise)) or 'not printed'}</dd>"
                f"<dt>Closing balance</dt><dd>{esc(rs(s.closing_balance_paise)) or 'not printed'}</dd>"
                f"<dt>Rows read</dt><dd>{s.row_count}</dd></dl>")
        breaks = _checks_here(v, e, BALANCE_CODES)
        if not breaks:
            st.html('<p class="say">Each row\'s balance follows from the row before it.</p>')
        for m, k in enumerate(breaks):
            frame.check_item({"check": k, "rules": set()}, f"bal-{s.statement_id}-{m}")
        if item and item.state in ("to_check", "changed"):
            if item.state == "changed":
                st.html('<p class="say">The file reads differently since it was confirmed. Check it again.</p>')
            if st.button("Confirm this statement as read", type="primary", key=f"conf-{s.statement_id}",
                         disabled=not ctx.can_decide):
                _do(ctx, e, lambda sid=s.statement_id: review.confirm_statements(ctx.store, ctx.by, [sid]),
                       f"{e.file}: confirmed as read.", recompute=False)
            frame.need_name(ctx)
        elif item and item.decision and s.layout == read.TYPED_LAYOUT:
            st.html(f'<p class="small">Typed from the file by {esc(item.decision.decided_by)}, '
                    f"{esc(when(item.decision.decided_at))}. A row can still be corrected or left out below.</p>")
        elif item and item.decision:
            st.html(f'<p class="small">Confirmed by {esc(item.decision.decided_by)}, '
                    f"{esc(when(item.decision.decided_at))}.</p>")
    rows = [o for o in v.observations if o.kind == ObservationKind.statement
            and o.source.evidence_id == e.evidence_id]
    for n, k in enumerate(_checks_here(v, e, (CheckCode.OCR_LOW_CONFIDENCE, CheckCode.FILE_UNREADABLE))):
        frame.check_item({"check": k, "rules": set()}, f"ocrchk-{e.evidence_id}-{n}")
    st.html('<p class="sub">Rows</p>')
    _rows(ctx, e, rows, report=False)


def _report(ctx, e) -> None:
    v = ctx.v
    _title(e, "Read" if v.file_word(e) == "Read" else v.file_word(e))
    rows = [o for o in v.observations if o.kind == ObservationKind.trail_report
            and o.source.evidence_id == e.evidence_id]
    layers = sorted({o.report_layer for o in rows if o.report_layer})
    st.html(f'<p class="lead">{len(rows)} rows in {plural(len(layers), "layer")}. The trail report is the banks\' '
            "account of where the money went; the app checks each row against the statements.</p>")
    for n, k in enumerate(_checks_here(v, e)):
        if k.severity.value != "info":
            frame.check_item({"check": k, "rules": set()}, f"repchk-{e.evidence_id}-{n}")
    _rows(ctx, e, rows, report=True)


def _rows(ctx, e, obs: list, report: bool) -> None:
    if not obs:
        st.html('<p class="small">No rows.</p>')
        return
    latest = ctx.store.latest_decisions()
    used, lapsed = review.rows_as_decided(ctx.store)       # what the trail uses: the rows with the decisions applied
    used = {x.obs_id: x for x in used}
    lapsed = {x.obs_id for x, _ in lapsed}
    pdf = any(o.source.page for o in obs)
    sheets = len({o.source.sheet for o in obs if o.source.sheet}) > 1
    # in file order: sheet, then row (a report has two sheets, so "row 5" can be on each: the Sheet column says which)
    obs = sorted(obs, key=lambda o: (o.source.sheet or "", o.source.page or 0, o.source.row or o.row_index or 0))
    data = []
    for o in obs:
        d = latest.get(("observation", o.obs_id))
        u = used.get(o.obs_id, o)
        decided, was = "", ""
        if o.obs_id in lapsed:
            decided = "Changed"
        elif d is not None:
            decided = DECISION_WORD.get(d.action.value, "")
            if d.action.value == "correct":
                was = as_read(o, d.new_value_json or {})
        at = {"Page": o.source.page, "Line": o.source.row or o.row_index} if pdf else {"Row": o.source.row}
        if sheets:
            at = {"Sheet": o.source.sheet or "", **at}
        if report:
            data.append({**at, "Layer": str(u.report_layer) if u.report_layer else "",
                         "Kind": REPORT_KIND.get(u.report_row_kind.value, "") if u.report_row_kind else "",
                         "From": u.claim_payer_acct or u.claim_payer_upi or "",
                         "To": u.counterparty_acct or u.counterparty_upi or u.counterparty_raw or "",
                         "Amount": rs(u.amount_paise), "UTR": u.utr or "", "When": when(u.ts),
                         "Disputed": rs(u.report_disputed_paise), "Decision": decided, "As read": was})
        else:
            data.append({**at, "When": when(u.ts),
                         "Dr/Cr": "Dr" if u.direction and u.direction.value == "debit" else "Cr",
                         "Amount": rs(u.amount_paise), "Balance": rs(u.balance_after_paise), "UTR": u.utr or "",
                         "Details": u.raw.get("narration") or u.counterparty_raw or "",
                         "Status": "" if u.status.value == "ok" else u.status.value, "Decision": decided,
                         "As read": was})
    right = st.column_config.TextColumn(alignment="right", width=95)
    # every row whole (no half row at the bottom) and the money in view: long text gets a set width (feedback A6)
    event = st.dataframe(pd.DataFrame(data), hide_index=True, on_select="rerun", selection_mode="single-row",
                         key=f"rows-{e.evidence_id}", height="content" if len(data) <= 25 else "auto",
                         column_config={"Amount": right, "Balance": right, "Disputed": right,
                                        "Details": st.column_config.TextColumn("Details", width=220),
                                        "When": st.column_config.TextColumn("When", width=130),
                                        "Kind": st.column_config.TextColumn("Kind", width=170),
                                        "Sheet": st.column_config.TextColumn("Sheet", width=150),
                                        "Layer": st.column_config.TextColumn("Layer", width=55),
                                        "Row": st.column_config.NumberColumn("Row", width="small", format="%d"),
                                        "Page": st.column_config.NumberColumn("Page", width="small", format="%d"),
                                        "Line": st.column_config.NumberColumn(
                                            "Line", width="small", format="%d",
                                            help="The row's line on its page, counted from the top (typed rows: "
                                                 "their number in the form)"),
                                        "Decision": st.column_config.TextColumn(
                                            "Decision", help="Corrected: the trail uses your values. Left out: not in "
                                                             "the trail. Changed: the file reads differently since "
                                                             "your decision; it is not used, decide again."),
                                        "As read": st.column_config.TextColumn(
                                            "As read", help="What the file says, where you corrected it")})
    picked = event.selection.rows if event and event.selection else []
    if not picked:
        st.html('<p class="small">Pick a row to open its source, correct it or leave it out.</p>')
        return
    o = obs[picked[0]]
    word_now = data[picked[0]]["Decision"]
    if word_now:
        st.html(f'<p class="small">{esc(where_text(o).capitalize())}: {word(word_now)}</p>')
    with st.container(horizontal=True, gap="small"):
        if st.button("Open the source", key=f"src-{o.obs_id}"):
            frame.open_dialog("source", o.source.model_dump(mode="json"))
        with st.popover("Correct", disabled=not ctx.can_decide):
            _row_form(ctx, e, used.get(o.obs_id, o))
        with st.popover("Leave out of the trail", disabled=not ctx.can_decide, key=f"danger-out-{o.obs_id}"):
            why = st.text_input("Reason", key=f"why-out-{o.obs_id}")
            if st.button("Leave this row out", key=f"out-{o.obs_id}", disabled=not why.strip()):
                _do(ctx, e, lambda: review.reject_row(ctx.store, o.obs_id, ctx.by, why.strip()),
                       f"{where_text(o).capitalize()} of {e.file} is left out of the trail.")
    frame.need_name(ctx)


def _row_form(ctx, e, o) -> None:
    """o: the row as the trail uses it now (with any earlier correction), so a second correction starts there."""
    st.html('<p class="small">Only the UTR, the amount and the time can be corrected. The row as read is kept.</p>')
    utr = st.text_input("UTR", value=o.utr or "", key=f"c-utr-{o.obs_id}")
    amt = st.text_input("Amount (₹)", value=_plain(o.amount_paise), key=f"c-amt-{o.obs_id}")
    ts = st.text_input("Date and time", value=time_text(o.ts), key=f"c-ts-{o.obs_id}",
                       help="Day first, for example 14-11-2026 10:32")
    why = st.text_input("Reason", key=f"c-why-{o.obs_id}")
    if st.button("Save the correction", key=f"c-save-{o.obs_id}", disabled=not why.strip()):
        values, problem = row_values(o, utr, amt, ts, need=True)
        if problem:
            st.html(f'<p>{word("Warning", problem)}&ensp;{esc(problem)}</p>')
        elif not values:
            st.html('<p class="small">Nothing was changed.</p>')
        else:
            _do(ctx, e, lambda: review.correct_row(ctx.store, o.obs_id, values, ctx.by, why.strip()),
                   f"{where_text(o).capitalize()} of {e.file} corrected "
                   f"({', '.join(FIELD_NAMES.get(k, k) for k in values)}).")


def where_text(o) -> str:
    """A row's place in words: "row 9", "page 2, line 14", "typed row 3"."""
    if o.source.page and o.source.row:
        return f"page {o.source.page}, line {o.source.row}"
    if o.provenance.method.value == "officer" and o.kind == ObservationKind.statement:
        return f"typed row {o.row_index}"
    return f"row {o.source.row or o.row_index}"


def as_read(o, corrected: dict) -> str:
    """The values the file gives for the fields the officer corrected, in words."""
    parts = []
    if "amount_paise" in corrected:
        parts.append(rs(o.amount_paise) or "no amount")
    if "utr" in corrected:
        parts.append(f"UTR {o.utr}" if o.utr else "no UTR")
    if "ts" in corrected:
        parts.append(when(o.ts) or "no time")
    for key, name in (("payer", "from"), ("payee", "to")):
        if key in corrected:
            parts.append(f"{name} " + ((o.claim_payer_upi or o.claim_payer_acct) if key == "payer"
                                       else (o.counterparty_upi or o.counterparty_acct) or "not read"))
    return ", ".join(parts)


def time_text(ts) -> str:
    """A time as the forms show it: seconds kept when the file has them, so an untouched field changes nothing."""
    if ts is None:
        return ""
    return f"{ts:%d-%m-%Y %H:%M:%S}" if ts.second else f"{ts:%d-%m-%Y %H:%M}"


def _plain(paise) -> str:
    if paise is None:
        return ""
    rupees, ps = divmod(int(paise), 100)
    return f"{rupees}.{ps:02d}" if ps else str(rupees)


def parse_amount(text: str) -> tuple[int | None, str | None]:
    if not text.strip():
        return None, None
    p = read.paise(text)
    if p is None or p < 0:
        return None, f"'{text}' is not an amount in rupees"
    return p, None


def parse_time(text: str) -> tuple[str | None, str | None]:
    if not text.strip():
        return None, None
    got = read.parse_ts(text.replace(",", " "))
    if got is None:
        return None, f"'{text}' is not a date and time (day first, for example 14-11-2026 10:32)"
    return got[0].isoformat(), None


def row_values(o, utr: str, amt: str, ts: str, need: bool = False) -> tuple[dict, str | None]:
    """The fields the officer changed, as review.correct_row takes them, or a problem in words. A field left as
    shown is not a change. need: a statement or report row keeps an amount and a time (leaving a row out is a
    separate action)."""
    values: dict = {}
    if (utr.strip() or None) != (o.utr or None):
        values["utr"] = utr.strip() or None
    if need and not amt.strip():
        return {}, "type the amount (to take the row out of the trail, use Leave out of the trail)"
    if amt.strip() != _plain(o.amount_paise):
        paise, problem = parse_amount(amt)
        if problem:
            return {}, problem
        if paise != o.amount_paise:
            values["amount_paise"] = paise
    if need and not ts.strip():
        return {}, "type the date and time (to take the row out of the trail, use Leave out of the trail)"
    if ts.strip() != time_text(o.ts):
        iso, problem = parse_time(ts)
        if problem:
            return {}, problem
        if iso != (o.ts.isoformat() if o.ts else None):
            values["ts"] = iso
    return values, None


# ------------------------------------------------------------------ screenshots

def _screenshot(ctx, e) -> None:
    v = ctx.v
    screen = next((s for s in v.screens if s.evidence_id == e.evidence_id), None)
    obs = [o for o in v.observations if o.kind == ObservationKind.claim and o.source.evidence_id == e.evidence_id]
    _title(e, file_state(v, e))
    if screen:
        st.html(f'<p class="small">A {esc(claims.KIND_WORDS.get(screen.layout.value, "picture"))}, '
                f"{esc(how_read(screen))}"
                ". A picture is a claim: the app checks it against the statements and never uses it as proof "
                "by itself.</p>")
    pic, fields = st.columns([1, 1.3], gap="medium")
    with pic:
        _picture(e, obs)
    with fields:
        for k in _checks_here(v, e):
            frame.check_item({"check": k, "rules": set()}, f"scrchk-{e.evidence_id}-{k.check_id}")
        if not obs:
            st.html('<p class="lead">No payment could be read from this picture.</p>')
            _typed(ctx, e)
        chat = bool(screen and screen.layout.value == "chat_instruction")
        for o in obs:
            _claim(ctx, e, o, chat=chat)


def named_account(v, o):
    """For a chat picture: the case account the message names (by account number or UPI ID), or None (C4)."""
    acct, upi = (o.counterparty_acct or "").strip(), (o.counterparty_upi or "").strip().lower()
    for eid, ent in v.entities.items():
        if (acct and (acct == eid or acct in ent.accounts)) or (upi and upi in [u.lower() for u in ent.upi_ids]):
            return eid
    return None


def _picture(e, obs) -> None:
    from PIL import Image, ImageDraw

    data = Path(e.stored_path).read_bytes()
    problem, _ = claims.picture_problem(data)
    if problem:
        st.html(f'<p class="small">The picture {esc(problem["message"])}.</p>')
        return
    im = Image.open(io.BytesIO(data), formats=claims.FORMATS)
    im.seek(0)
    im = im.convert("RGB")
    draw = ImageDraw.Draw(im)
    for o in obs:
        for src in o.field_sources.values():
            if src.bbox:
                x0, y0, x1, y1 = src.bbox
                draw.rectangle((x0 - 3, y0 - 3, x1 + 3, y1 + 3), outline=(15, 35, 65), width=2)
    with st.container(key="picture"):          # look.css: "Loading the picture" until it arrives
        st.image(im, width="stretch")


def _claim(ctx, e, read_as: object, noun: str = "picture", chat: bool = False) -> None:
    """One payment read from a picture or a complaint. A chat picture names an account to pay; it is never a payment,
    so it shows the account named and whether that account is in the trail (feedback A8, C4)."""
    v = ctx.v
    item = next((i for i in v.review.items if i.target_id == read_as.obs_id), None)
    rejected = bool(item and item.state == "rejected")
    o = _claims_now(ctx).get(read_as.obs_id, read_as)    # as the officer left it (corrected values), else as read
    rows = []
    shown = [("utr", o.utr), ("amount_paise", rs(o.amount_paise)), ("ts", when(o.ts)),
             ("claim_payer_upi" if o.claim_payer_upi else "claim_payer_acct", o.claim_payer_upi or o.claim_payer_acct),
             ("counterparty_upi" if o.counterparty_upi else "counterparty_acct",
              o.counterparty_upi or o.counterparty_acct)]
    if chat:                                             # only the account or UPI ID the message names
        shown = [x for x in shown if x[0].startswith("counterparty")]
    d = item.decision if item else None
    fixed = set(d.new_value_json or {}) if d is not None and d.action.value == "correct" else set()
    agreed, filled = ({k for k in (o.raw.get(f"second_reader_{x}") or "").split(", ") if k}
                      for x in ("agreed", "filled"))
    for name, value in shown:
        conf = o.fields_conf.get(name)
        if FORM_KEY[name] in fixed:
            mark = word("Corrected")
        elif conf is None:
            mark = ""
        # the second reader's tags are no wider than "Warning", so a narrow column keeps them whole (22 Dec check)
        elif FORM_KEY[name] in filled:                   # the second reader's value, found in this line of OCR's text
            mark = word("AI", "Read by the local AI model (second reader) and found in this line of the OCR "
                        "text: compare with the picture", tone="warn")
        elif FORM_KEY[name] in agreed:
            mark = word("OCR+AI", "OCR and the local AI model (second reader) read the same value "
                        f"(OCR confidence {conf:.2f})")
        elif conf < 0.80:
            mark = word("Warning", f"OCR confidence {conf:.2f}: compare with the picture")
        else:
            mark = word("OCR", f"OCR confidence {conf:.2f}")
        label = "Account or UPI ID" if chat else FIELD_NAMES[name]
        rows.append(f"<tr><td class='small'>{label}</td><td>{esc(value) or '<span class=say>not '
                    'read</span>'}</td><td>{mark}</td></tr>")
    status = "" if o.status.value == "ok" else f" The {noun} shows the payment as {o.status.value}."
    was = as_read(read_as, d.new_value_json or {}) if d is not None and d.action.value == "correct" else ""
    head = "Account named" if chat else "Payment shown" if noun == "picture" else "Payment listed"
    st.html(f'<p class="sub">{head}&ensp;{word(STATE_WORD.get(item.state, "To check") if item else "To check")}'
            f'</p><table class="tbl">{"".join(rows)}</table>'
            + (f'<p class="say">{esc(status)}</p>' if status else "")
            + (f'<p class="small">Corrected by the officer; the {noun} was read as: {esc(was)}.</p>' if was else ""))
    if noun == "complaint" and o.source.page:
        frame.source_buttons([o.source], f"clmown-{o.obs_id}")       # its own row in the complaint, boxed
    if chat and not rejected:
        eid = named_account(v, o)
        named = o.counterparty_acct or o.counterparty_upi
        if eid:
            ent = v.entities[eid]
            st.html(f'<p class="say">Named account: {esc(v.entity_name(eid))}'
                    + (f", layer {ent.layer}" if ent.layer else "") + ", in the trail. The message ties the "
                    "fraudster's instruction to this account.</p>")
        elif named:
            st.html(f'<p class="say">Named account: {mono(named)}, not in the trail. A lead to ask the bank '
                    "about.</p>")
        t, how = None, "chat"
    elif rejected:
        st.html('<p class="say">Rejected: this reading is not compared with the trail.</p>')
        t, how = None, "rejected"
    else:
        t, how = claims.match(o, v.transfers) if o.status.value == "ok" else (None, "")
    if t is not None and how == "utr_other_amount":
        st.html(f'<p class="lead">{word("Warning")}&ensp;The trail has a payment with this UTR but another amount: '
                f"{esc(rs(t.amount_paise))} in the trail ({esc(v.entity_name(t.from_entity))} to "
                f"{esc(v.entity_name(t.to_entity))}, {esc(when(t.ts))}), {esc(rs(o.amount_paise))} in the "
                f"{noun}.</p>")
        frame.source_buttons(t.sources, f"clm-{o.obs_id}")
    elif t is not None:
        said = {"utr": "the same UTR and amount", "amount_time": "the same amount within 10 minutes; the UTR "
                                                                "was not compared"}
        st.html(f'<p class="say">Agrees with a payment in the trail ({esc(v.entity_name(t.from_entity))} to '
                f"{esc(v.entity_name(t.to_entity))}, {esc(rs(t.amount_paise))}, {esc(when(t.ts))}): "
                f"{esc(said.get(how, how))}.</p>")
        frame.source_buttons(t.sources, f"clm-{o.obs_id}")
    elif how == "ambiguous":
        st.html(f'<p class="say">More than one payment in the trail fits this {noun}; it is not matched.</p>')
    elif o.status.value == "ok" and not rejected and how != "chat":
        st.html(f'<p class="say">No payment in the trail fits this {noun} yet.</p>')
    if item and item.state in ("to_check", "changed"):
        if item.state == "changed":
            st.html(f'<p class="say">The {noun} reads differently since your decision. Decide again.</p>')
        with st.container(horizontal=True, gap="small"):
            if st.button("Confirm as read", type="primary", key=f"cc-{o.obs_id}", disabled=not ctx.can_decide):
                _do(ctx, e, lambda: review.decide_claim(ctx.store, o.obs_id, "confirm", ctx.by),
                       f"{e.file}: the {'account named' if chat else 'payment shown'} is confirmed as read.")
            with st.popover("Correct", disabled=not ctx.can_decide):
                _claim_form(ctx, e, read_as, o, noun, chat)
            with st.popover("Reject", disabled=not ctx.can_decide, key=f"danger-cr-{o.obs_id}"):
                why = st.text_input("Reason", key=f"cr-why-{o.obs_id}")
                if st.button("Reject this reading", key=f"cr-{o.obs_id}", disabled=not why.strip()):
                    _do(ctx, e, lambda: review.decide_claim(ctx.store, o.obs_id, "reject", ctx.by, note=why.strip()),
                           f"{e.file}: the reading is rejected.")
        frame.need_name(ctx)
    elif item and item.decision:
        d = item.decision
        st.html(f'<p class="small">{esc(STATE_WORD[item.state])} by {esc(d.decided_by)}, {esc(when(d.decided_at))}'
                + (f": {esc(d.note)}" if d.note else "") + ".</p>")
        # a decided reading can still be corrected (OCR misreads are found late, uv 21 Dec); a correction is a
        # decision too, so the step stays done and the trail and split are worked out again
        with st.container(horizontal=True, gap="small"):
            if item.state in ("rejected", "corrected") and st.button(
                    "Confirm as read", key=f"cc2-{o.obs_id}", disabled=not ctx.can_decide):
                _do(ctx, e, lambda: review.decide_claim(ctx.store, o.obs_id, "confirm", ctx.by),
                       f"{e.file}: the {'account named' if chat else 'payment shown'} is confirmed as read.")
            with st.popover("Correct what was read", disabled=not ctx.can_decide):
                _claim_form(ctx, e, read_as, o, noun, chat)
            # found wrong after deciding: reject it here too (uv, 22 Dec); it leaves the case, the reading stays
            if item.state != "rejected":
                with st.popover("Reject", disabled=not ctx.can_decide, key=f"danger-cr2-{o.obs_id}"):
                    st.html(f'<p class="small">Takes this {noun}\'s reading out of the case. The picture and the '
                            "reading stay on record.</p>")
                    why = st.text_input("Reason", key=f"cr2-why-{o.obs_id}")
                    if st.button("Reject this reading", key=f"cr2-{o.obs_id}", disabled=not why.strip()):
                        _do(ctx, e, lambda: review.decide_claim(ctx.store, o.obs_id, "reject", ctx.by,
                                                                note=why.strip()),
                            f"{e.file}: the reading is rejected.")
        frame.need_name(ctx)


def _claim_form(ctx, e, read_as, now=None, noun: str = "picture", chat: bool = False) -> None:
    """The correction form. It starts from the values in use now (an earlier correction included) and saves every
    field that differs from what was read, so a second correction never drops the first one's fields. A chat
    picture names only an account or UPI ID, so its form has that one field."""
    o, now = read_as, now or read_as
    st.html(f'<p class="small">Type what the {noun} shows. The reading is kept on record.</p>')
    payee_now = now.counterparty_upi or now.counterparty_acct or ""
    payer_now = now.claim_payer_upi or now.claim_payer_acct or ""
    if chat:
        utr, amt, ts, payer = o.utr or "", _plain(o.amount_paise), time_text(o.ts), \
            o.claim_payer_upi or o.claim_payer_acct or ""
        payee = st.text_input("Account or UPI ID named", value=payee_now, key=f"f-to-{o.obs_id}")
    else:
        utr = st.text_input("UTR", value=now.utr or "", key=f"f-utr-{o.obs_id}")
        amt = st.text_input("Amount (₹)", value=_plain(now.amount_paise), key=f"f-amt-{o.obs_id}")
        ts = st.text_input("Date and time", value=time_text(now.ts), key=f"f-ts-{o.obs_id}",
                           help="Day first, for example 14-11-2026 10:32")
        payer = st.text_input("Paid from (UPI id or account)", value=payer_now, key=f"f-from-{o.obs_id}")
        payee = st.text_input("Paid to (UPI id or account)", value=payee_now, key=f"f-to-{o.obs_id}")
    why = st.text_input("Reason", key=f"f-why-{o.obs_id}", placeholder="For example: OCR read 7 for ₹")
    if st.button("Save the correction", key=f"f-save-{o.obs_id}", type="primary", disabled=not why.strip()):
        value, problem = claim_values(o, utr, amt, ts, payer, payee)
        if problem:
            st.html(f'<p>{word("Warning", problem)}&ensp;{esc(problem)}</p>')
        elif not value:
            st.html('<p class="small">These are the values as read. To keep them, use Confirm as read.</p>')
        else:
            _do(ctx, e, lambda: review.decide_claim(ctx.store, o.obs_id, "correct", ctx.by, value=value,
                                                    note=why.strip()),
                   f"{e.file}: the {'account named' if chat else 'payment shown'} is corrected.")


def claim_values(o, utr, amt, ts, payer, payee) -> tuple[dict, str | None]:
    values: dict = {}
    if (utr.strip() or None) != (o.utr or None):
        values["utr"] = utr.strip() or None
    if amt.strip() != _plain(o.amount_paise):
        paise, problem = parse_amount(amt)
        if problem:
            return {}, problem
        if paise != o.amount_paise:
            values["amount_paise"] = paise
    if ts.strip() != time_text(o.ts):
        iso, problem = parse_time(ts)
        if problem:
            return {}, problem
        if iso != (o.ts.isoformat() if o.ts else None):
            values["ts"] = iso
    if (payer.strip() or None) != (o.claim_payer_upi or o.claim_payer_acct or None):
        values["payer"] = payer.strip() or None
    if (payee.strip() or None) != (o.counterparty_upi or o.counterparty_acct or None):
        values["payee"] = payee.strip() or None
    return values, None


def _claims_now(ctx) -> dict:
    """Claims as the officer left them (claims.current), once per screen run."""
    cache = st.session_state.setdefault("_claims_now", {})
    key = (ctx.store.case_id, ctx.v.revision, len(ctx.v.decisions))
    if key not in cache:
        cache.clear()
        cache[key] = {c.obs_id: c for c in claims.current(ctx.store)}
    return cache[key]


def _typed(ctx, e, ack: str | None = None, complaint: bool = False, add: bool = False) -> None:
    """The payment form. add: one more payment from a complaint, beside those read (each kept on its own)."""
    latest = None if add else ctx.store.latest_decisions().get(("observation", f"{e.evidence_id}:form"))
    if latest is not None:
        v = latest.new_value_json or {}
        st.html(f'<p class="small">Typed by {esc(latest.decided_by)}: UTR {esc(v.get("utr") or "none")}, '
                f'{esc(rs(v.get("amount_paise")))}'
                + (f', acknowledgement no. {esc(v["ack"])}' if v.get("ack") else "") + ".</p>")
    label = "Add a payment the app did not read" if add else "Type the payment" if latest is None else "Type it again"
    k = f"{e.evidence_id}{'-add' if add else ''}"
    with st.popover(label, disabled=not ctx.can_decide):
        ack_no = (st.text_input("Acknowledgement no.", value=ack or "", key=f"t-ack-{k}",
                                help="The complaint's 14-digit NCRP acknowledgement number") if complaint else "")
        utr = st.text_input("UTR", key=f"t-utr-{k}")
        amt = st.text_input("Amount (₹)", key=f"t-amt-{k}")
        ts = st.text_input("Date and time", key=f"t-ts-{k}", help="Day first, for example 14-11-2026 10:32")
        payer = st.text_input("Paid from (UPI id or account)", key=f"t-from-{k}")
        payee = st.text_input("Paid to (UPI id or account)", key=f"t-to-{k}")
        if st.button("Save", key=f"t-save-{k}"):
            paise, p1 = parse_amount(amt)
            iso, p2 = parse_time(ts)
            problem = p1 or p2
            value = {k: x for k, x in {"utr": utr.strip() or None, "amount_paise": paise, "ts": iso,
                                       "payer": payer.strip() or None, "payee": payee.strip() or None,
                                       "ack": ack_no.strip() or None}.items() if x is not None}
            if ack_no.strip() and not (ack_no.strip().isdigit() and len(ack_no.strip()) == 14):
                problem = problem or f"'{ack_no.strip()}' is not a 14-digit acknowledgement number"
            if problem:
                st.html(f'<p>{word("Warning", problem)}&ensp;{esc(problem)}</p>')
            elif not set(value) - {"ack"}:
                st.html('<p class="small">Type at least the UTR or the amount.</p>')
            else:
                _do(ctx, e, lambda: review.type_payment(ctx.store, e.evidence_id, value, ctx.by, add=add),
                       f"{e.file}: the payment was typed from the {'complaint' if complaint else 'picture'}.")


def _open_button(e, label: str = "Open the file") -> None:
    if st.button(label, key=f"open-file-{e.evidence_id}"):
        from sakshya_trail.contracts import Source
        frame.open_dialog("source", Source(evidence_id=e.evidence_id, file=e.file, sha256=e.sha256,
                                           page=1 if e.stored_path.lower().endswith(".pdf") else None
                                           ).model_dump(mode="json"))


SETTABLE = [EvidenceKind.statement, EvidenceKind.ncrp_complaint, EvidenceKind.screenshot, EvidenceKind.trail_report,
            EvidenceKind.kyc, EvidenceKind.chat, EvidenceKind.cdr, EvidenceKind.ip_log, EvidenceKind.other]


def kind_setter(ctx, e) -> None:
    """The officer says what the file is; the case is then read again."""
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom"):
        kind = st.selectbox("What this file is", SETTABLE, index=SETTABLE.index(e.kind) if e.kind in SETTABLE else 0,
                            format_func=lambda k: cs.KIND_NAMES.get(k, str(k)), key=f"kind-{e.evidence_id}")
        if st.button("Set and read again", key=f"setkind-{e.evidence_id}", disabled=not ctx.can_decide):
            def act():
                review.set_kind(ctx.store, e.evidence_id, kind.value, ctx.by)
                pipeline.reread(ctx.store)
            ctx.do(act, f"{e.file} is now a {cs.KIND_NAMES.get(kind, 'file').lower()}; the case was read again.")
    frame.need_name(ctx)


def _other(ctx, e) -> None:
    v = ctx.v
    _title(e, v.file_word(e))
    st.html(f'<p class="lead">{esc(cs.KIND_NAMES.get(e.kind, "This file"))}: nothing is read from this kind of file. '
            "It stays in the case with its hash. If it is a statement, a complaint or a screenshot, say so below and "
            "the app reads it.</p>")
    for n, k in enumerate(_checks_here(v, e)):
        frame.check_item({"check": k, "rules": set()}, f"othchk-{e.evidence_id}-{n}")
    _open_button(e, "Open")
    kind_setter(ctx, e)


# ------------------------------------------------------------------ NCRP complaints

def _complaint(ctx, e) -> None:
    v = ctx.v
    obs = [o for o in v.observations if o.kind == ObservationKind.claim and o.source.evidence_id == e.evidence_id]
    _title(e, file_state(v, e))
    ack = next((o.raw.get("ack") for o in obs if o.raw.get("ack")), None)
    st.html('<p class="small">An NCRP complaint' + (f", acknowledgement no. {mono(ack)}" if ack else "")
            + ". Each payment it lists is a claim: the app checks it against the statements and never uses it as "
              "proof by itself.</p>")
    for k in _checks_here(v, e):
        frame.check_item({"check": k, "rules": set()}, f"cmpchk-{e.evidence_id}-{k.check_id}")
    _open_button(e, "Open the complaint")
    if not obs:
        st.html('<p class="lead">No payment could be read from this complaint.</p>')
        _typed(ctx, e, ack=ack, complaint=True)
    for o in obs:
        _claim(ctx, e, o, noun="complaint")
    if obs:                                     # a payment the table did not give: typed, each kept on its own
        _typed(ctx, e, ack=ack, complaint=True, add=True)


# ------------------------------------------------------------------ the statement form (nothing could be read)

FORM_COLUMNS = ["Page", "Date and time", "Narration", "UTR", "Debit (₹)", "Credit (₹)", "Balance (₹)"]


def _statement_form(ctx, e) -> None:
    st.html('<p class="small">Type the account and each row as printed. The file stays in the case as received; what '
            "you type is recorded as your reading of it, with your name, and the balance of each row is checked.</p>")
    k = e.evidence_id
    c1, c2 = st.columns(2)
    acct = c1.text_input("Account number", key=f"ts-acct-{k}")
    bank = c2.text_input("Bank", key=f"ts-bank-{k}")
    holder = c1.text_input("Account holder, as printed", key=f"ts-holder-{k}")
    opening = c2.text_input("Opening balance (₹)", key=f"ts-open-{k}")
    blank = pd.DataFrame([{c: (1 if c == "Page" else "") for c in FORM_COLUMNS}])
    text = st.column_config.TextColumn
    table = st.data_editor(blank, num_rows="dynamic", hide_index=True, key=f"ts-rows-{k}", width="stretch",
                           column_config={"Page": st.column_config.NumberColumn("Page", min_value=1, step=1,
                                                                                width="small"),
                                          "Date and time": text("Date and time", help="Day first: 14-11-2026 10:32"),
                                          "Narration": text("Narration", width="large"), "UTR": text("UTR"),
                                          "Debit (₹)": text("Debit (₹)"), "Credit (₹)": text("Credit (₹)"),
                                          "Balance (₹)": text("Balance (₹)")})
    if st.button("Save the statement", type="primary", key=f"ts-save-{k}", disabled=not ctx.can_decide):
        value, problem = statement_value(acct, bank, holder, opening, table.to_dict("records"))
        if problem:
            st.html(f'<p>{word("Warning", problem)}&ensp;{esc(problem)}</p>')
        else:
            def act():
                review.type_statement(ctx.store, k, value, ctx.by)
                pipeline.reread(ctx.store)
            _do(ctx, e, act, f"{e.file}: the statement you typed is read ({len(value['rows'])} rows).")
    frame.need_name(ctx)


def statement_value(acct: str, bank: str, holder: str, opening: str, records: list[dict]) -> tuple[dict, str | None]:
    """The form as review.type_statement takes it, or the first problem in words (row numbers as in the table)."""
    open_paise, problem = parse_amount(opening or "")
    if problem:
        return {}, f"opening balance: {problem}"
    rows = []
    for n, r in enumerate(records, 1):
        cells = {c: ("" if r.get(c) is None or (isinstance(r.get(c), float) and r.get(c) != r.get(c))
                     else str(r.get(c)).strip()) for c in FORM_COLUMNS}
        if not any(cells[c] for c in FORM_COLUMNS if c != "Page"):
            continue                                       # an empty line of the table
        iso, problem = parse_time(cells["Date and time"])
        if problem or iso is None:
            return {}, f"row {n}: " + (problem or "the date and time is needed")
        amounts = {}
        for c, key in (("Debit (₹)", "debit_paise"), ("Credit (₹)", "credit_paise"), ("Balance (₹)", "balance_paise")):
            amounts[key], problem = parse_amount(cells[c])
            if problem:
                return {}, f"row {n}: {problem}"
        page = int(float(cells["Page"])) if cells["Page"] else None
        rows.append({"ts": iso, "narration": cells["Narration"] or None, "utr": cells["UTR"] or None, **amounts,
                     "page": page})
    value = {"account": acct.strip(), "bank": bank.strip() or None, "holder": holder.strip() or None,
             "opening_balance_paise": open_paise, "rows": rows}
    try:
        return review.typed_value(value), None
    except ValueError as exc:
        return {}, str(exc)

