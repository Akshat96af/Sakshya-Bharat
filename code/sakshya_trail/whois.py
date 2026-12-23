"""Who is the victim: help for files with no backstory (a bank statement alone, files from outside the case).

    rows = whois.rows(store)                     every payment read, as the officer searches it (Row)
    whois.situation(store, rows)                 is a victim known? what the officer is asked to do, in words
    whois.search(rows, "41264 usha", side)       the rows that hold every word typed (UTR, account, name, amount, date)
    whois.suggest(rows, side)                    payments that look like a victim's, each with its reasons (Suggestion)
    whois.holder_facts(rows)                     per statement account: how money came in and went out, as facts

A victim is known only from a complaint, a trail report, or the officer (approve.name_victim_payment). With none,
the system reads every payment but cannot say whose money it is, so it says so and lets the officer name the
victim's payment from a search over everything read, with suggestions. The suggestions are fixed rules with named
thresholds, chosen before any case was looked at; each gives its reason in words. They are a reading aid: never a
verdict, never used by the trail or the holds, and no output calls an account a mule (behaviour.py's words: a
"pass-through pattern" is a pattern, not guilt).

side: "in" = payments into a statement's account (the account received the money: a victim's payment is among them
when the account is the one the fraud money went to); "out" = payments out of it (the victim's own statement: the
fraud payments are among them). Offline, pure Python, no randomness.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import median

from sakshya_trail import approve
from sakshya_trail.contracts import Source
from sakshya_trail.fmt import fmt_rs

LARGE_TIMES = 3                      # large: at least 3 times the account's usual (median) payment that way
MIN_NOTABLE = 5_000_00               # paise: below Rs 5,000 no rule calls a payment large or round
ROUND = 1_000_00                     # paise: a round amount is a whole multiple of Rs 1,000
LEFT_WITHIN = timedelta(hours=24)    # the money left again: payments out within 24 hours ...
LEFT_SHARE = 0.8                     # ... adding up to at least 80 % of the payment in
BURST_N, BURST_WITHIN = 3, timedelta(hours=2)    # several payments out: 3 or more within 2 hours
MIN_REASONS = 2                      # a suggestion needs at least two reasons
SUGGEST_MAX = 20
PASS_SHARE, PASS_SENDERS = 0.5, 20   # pass-through signs: half the payments in left within a day, 20+ senders

_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


@dataclass
class Row:
    """One payment read from the files, as the officer searches it."""
    transfer_id: str
    ts: datetime
    side: str                        # in | out | between (two statement accounts) | other (no statement account)
    holder: str | None               # the statement's account on this side (None for other)
    other: str                       # the other party as printed: a name, a UPI ID or an account
    other_id: str                    # the trail's id of the other party
    amount_paise: int
    utr: str | None
    balance_after_paise: int | None
    status: str                      # ok | reversed | failed
    victim_id: str | None = None     # the victim it is confirmed or proposed for
    state: str = ""                  # confirmed | proposed | withdrawn | changed | ""
    sources: list[Source] = field(default_factory=list)
    text: str = ""                   # what the search looks in (lower case)


@dataclass
class Suggestion:
    row: Row
    reasons: list[str]


def _key(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().upper()


def _rupees(paise: int) -> list[str]:
    r = paise // 100
    plain = str(r) if paise % 100 == 0 else f"{paise / 100:.2f}"
    return [plain, fmt_rs(paise).replace("Rs ", "").replace("₹", "").strip(), f"{r:,}"]


def rows(store) -> list[Row]:
    """Every payment of the case with the statement account it touches, the other party as printed, the balance
    after it and whether it is a victim's payment (confirmed or proposed)."""
    owners = {s.owner_acct for s in store.all("statements") if s.owner_acct}
    obs = {o.obs_id: o for o in store.all("observations")}
    pays = {p.transfer_id: p for p in approve.victim_payments(store)}
    out = []
    for t in store.all("transfers"):
        f_in, t_in = t.from_entity in owners, t.to_entity in owners
        side = "between" if f_in and t_in else "in" if t_in else "out" if f_in else "other"
        holder = t.to_entity if side in ("in", "between") else t.from_entity if side == "out" else None
        other_id = t.from_entity if side in ("in", "between") else t.to_entity
        stmt = [obs[x] for x in t.obs_ids if x in obs and obs[x].statement_owner]
        row = next((o for o in stmt if o.statement_owner == holder), stmt[0] if stmt else None)
        printed = (row.counterparty_upi or row.counterparty_acct or row.counterparty_raw) if row else None
        other = printed or ("" if other_id.startswith("unknown:") else other_id) or "not printed"
        p = pays.get(t.transfer_id)
        r = Row(transfer_id=t.transfer_id, ts=t.ts, side=side, holder=holder, other=str(other), other_id=other_id,
                amount_paise=t.amount_paise, utr=t.utr, balance_after_paise=row.balance_after_paise if row else None,
                status=t.status.value, victim_id=p.victim_id if p else None, state=p.state if p else "",
                sources=list(t.sources))
        d = t.ts
        r.text = " ".join([t.utr or "", str(other), other_id, holder or "", *_rupees(t.amount_paise),
                           d.strftime("%Y-%m-%d"), d.strftime("%d-%m-%Y"), d.strftime("%d/%m/%Y"),
                           f"{d.day} {_MONTHS[d.month - 1]}", side]).lower()
        out.append(r)
    out.sort(key=lambda r: (r.ts, r.transfer_id))
    return out


def situation(store, all_rows: list[Row] | None = None) -> dict:
    """Is a victim known? state: known (a victim's payment is confirmed), proposed (a complaint or report names one,
    waiting for the officer's confirmation), none (nothing says whose money it is). words: what the officer sees."""
    all_rows = rows(store) if all_rows is None else all_rows
    victims = store.all("victims")
    confirmed = [v for v in victims if v.seed_transfer_ids]
    proposed = [r for r in all_rows if r.state == "proposed"]
    kinds = Counter(e.kind.value for e in store.all("evidence") if e.kind)
    backstory = kinds.get("ncrp_complaint", 0) + kinds.get("trail_report", 0)
    holders = sorted({r.holder for r in all_rows if r.holder})
    if confirmed:
        state = "known"
        words = (f"{len(confirmed)} victim(s) known: " + ", ".join(v.name_label for v in confirmed) + ". Name another "
                 "victim's payment below if one is missing.")
    elif proposed:
        state = "proposed"
        words = (f"{len(proposed)} payment(s) are proposed as victims' payments from the complaints or the trail "
                 "report. Confirm them in step 4, Approve, or name the victim's payment below.")
    else:
        state = "none"
        why = ("no complaint and no trail report is in the case" if not backstory
               else "the complaints and trail reports name no payment found in these files")
        words = (f"No victim is known in this case: {why}, so the files do not say whose money it is. "
                 f"{len(all_rows)} payments were read" + (f" in {len(holders)} statement account(s)" if holders else "")
                 + ". Find the victim's payment below (by UTR, account, name, amount or date) and name it; "
                 "the trail and the holds then follow it.")
    return {"state": state, "words": words, "payments": len(all_rows), "holders": holders,
            "backstory_files": backstory, "victims": [{"id": v.victim_id, "name": v.name_label,
                                                       "ack": v.ncrp_ack_no, "payments": len(v.seed_transfer_ids)}
                                                      for v in victims]}


def search(all_rows: list[Row], q: str, side: str | None = None) -> list[Row]:
    """The rows that hold every word typed (UTR, account, UPI ID, printed name, amount, date as 2026-11-14,
    14-11-2026 or "14 nov"), on one side or both; a word with commas is matched without them too."""
    words = [w.lower() for w in str(q or "").split() if w.strip()]
    out = []
    for r in all_rows:
        if side and r.side != side:
            continue
        if all(w in r.text or w.replace(",", "") in r.text for w in words):
            out.append(r)
    return out


def _by_holder(all_rows: list[Row], side: str) -> dict[str, list[Row]]:
    out: dict[str, list[Row]] = {}
    for r in all_rows:
        if r.holder and r.side in ("in", "out", "between"):
            out.setdefault(r.holder, []).append(r)
    return out


def suggest(all_rows: list[Row], side: str = "in") -> list[Suggestion]:
    """Payments that look like a victim's, with their reasons (at least MIN_REASONS), the most reasons first, then
    the largest. side "in": payments into a statement's account; "out": payments out of it (the victim's own
    statement). Reversed or failed payments and payments already confirmed are left out."""
    out: list[Suggestion] = []
    for holder, mine in _by_holder(all_rows, side).items():
        ins = [r for r in mine if r.side in ("in", "between") and r.holder == holder and r.status == "ok"]
        outs = sorted((r for r in mine if r.side == "out" and r.status == "ok"), key=lambda r: r.ts)
        out_ts = [r.ts for r in outs]
        out_sum = [0]
        for r in outs:
            out_sum.append(out_sum[-1] + r.amount_paise)
        pool = ins if side == "in" else outs
        if not pool:
            continue
        usual = median(r.amount_paise for r in pool)
        names = Counter(_key(r.other) for r in pool if r.other != "not printed")
        seen_before: dict[str, datetime] = {}
        for r in sorted(mine, key=lambda r: r.ts):
            seen_before.setdefault(_key(r.other), r.ts)
        for r in pool:
            if r.state == "confirmed":
                continue
            why = []
            if r.amount_paise >= MIN_NOTABLE and r.amount_paise >= LARGE_TIMES * usual:
                why.append(f"{fmt_rs(r.amount_paise)} is {r.amount_paise / usual:.0f} times this account's usual "
                           f"payment {'in' if side == 'in' else 'out'} ({fmt_rs(int(usual))})")
            if r.amount_paise >= MIN_NOTABLE and r.amount_paise % ROUND == 0:
                why.append("a round amount")
            if side == "in":
                if r.other != "not printed" and names[_key(r.other)] == 1:
                    why.append(f"{r.other} paid this account only once")
                lo, hi = bisect_right(out_ts, r.ts), bisect_right(out_ts, r.ts + LEFT_WITHIN)
                left = out_sum[hi] - out_sum[lo]
                if left >= LEFT_SHARE * r.amount_paise:
                    why.append(f"{fmt_rs(left)} left the account again within 24 hours")
            else:
                if r.other != "not printed" and seen_before.get(_key(r.other)) == r.ts:
                    why.append(f"{r.other} was not paid before in this statement")
                lo, hi = bisect_left(out_ts, r.ts - BURST_WITHIN), bisect_right(out_ts, r.ts + BURST_WITHIN)
                if hi - lo >= BURST_N:
                    why.append(f"{hi - lo} payments out within 2 hours of it")
            if len(why) >= MIN_REASONS:
                out.append(Suggestion(r, why))
    out.sort(key=lambda s: (-len(s.reasons), -s.row.amount_paise, s.row.ts))
    return out[:SUGGEST_MAX]


def holder_facts(all_rows: list[Row]) -> list[dict]:
    """Per statement account: payments in and out, different senders, and how often the money left again within a
    day, as facts; pattern words "pass-through signs" only when both thresholds are met (never "mule")."""
    out = []
    for holder, mine in sorted(_by_holder(all_rows, "in").items()):
        ins = [r for r in mine if r.side in ("in", "between") and r.holder == holder and r.status == "ok"]
        outs = sorted((r for r in mine if r.side == "out" and r.status == "ok"), key=lambda r: r.ts)
        out_ts = [r.ts for r in outs]
        out_sum = [0]
        for r in outs:
            out_sum.append(out_sum[-1] + r.amount_paise)
        fast = 0
        for r in ins:
            lo, hi = bisect_right(out_ts, r.ts), bisect_right(out_ts, r.ts + LEFT_WITHIN)
            fast += (out_sum[hi] - out_sum[lo]) >= LEFT_SHARE * r.amount_paise
        senders = len({_key(r.other) for r in ins if r.other != "not printed"})
        share = fast / len(ins) if ins else 0.0
        passing = bool(ins) and share >= PASS_SHARE and senders >= PASS_SENDERS
        facts = [(f"{len(ins)} payments in ({fmt_rs(sum(r.amount_paise for r in ins))}) from {senders} different "
                  f"senders; {len(outs)} payments out ({fmt_rs(sum(r.amount_paise for r in outs))})."),
                 (f"After {fast} of the {len(ins)} payments in ({share:.0%}), at least 80 % of the amount left the "
                  "account again within 24 hours.")]
        out.append({"holder": holder, "facts": facts, "pass_through": passing,
                    "pattern": ("Pass-through signs: money comes in from many senders and leaves again within a day. "
                                "A pattern, not a finding: the victim's payment must still be named.")
                    if passing else "No clear pass-through pattern in these rows."})
    return out
