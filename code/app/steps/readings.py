"""Step 2, Readings: what was read from each file, and the officer's check of it before the trail is used (D-05).

One panel per file. A statement is confirmed as read (account, holder, bank, period, balances) or its rows are
corrected; a payment read from a picture or listed in an NCRP complaint is a claim, confirmed, corrected or
rejected, never proof by itself. A statement no reader could read is typed by the officer; a file the sorter could
not place is given its kind. Every correction is a decision: the reading stays as read, and the trail and split are
worked out again.
"""

from __future__ import annotations

import re

from app.look import rs, when
from sakshya_trail import read, review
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


def next_to_check(v, ids: list[str], current: str | None) -> str | None:
    """The file to open after a decision on `current`: itself while it still has a reading to check, else the next
    file in list order with one (from the top again after the last), else None."""
    open_ids = {i.evidence_id for i in v.review.items if i.is_open}
    if current in open_ids:
        return current
    start = ids.index(current) + 1 if current in ids else 0
    return next((i for i in ids[start:] + ids[:start] if i in open_ids), None)


# ------------------------------------------------------------------ panels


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


def named_account(v, o):
    """For a chat picture: the case account the message names (by account number or UPI ID), or None (C4)."""
    acct, upi = (o.counterparty_acct or "").strip(), (o.counterparty_upi or "").strip().lower()
    for eid, ent in v.entities.items():
        if (acct and (acct == eid or acct in ent.accounts)) or (upi and upi in [u.lower() for u in ent.upi_ids]):
            return eid
    return None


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


SETTABLE = [EvidenceKind.statement, EvidenceKind.ncrp_complaint, EvidenceKind.screenshot, EvidenceKind.trail_report,
            EvidenceKind.kyc, EvidenceKind.chat, EvidenceKind.cdr, EvidenceKind.ip_log, EvidenceKind.other]


# ------------------------------------------------------------------ the statement form (nothing could be read)

FORM_COLUMNS = ["Page", "Date and time", "Narration", "UTR", "Debit (₹)", "Credit (₹)", "Balance (₹)"]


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
