"""The Report step's two parts, as HTML built from the case data only (uv, 22 Dec, from the IO's feedback):

    court(v)      the report for the court: the case at a glance, the money traced, the holds and who approved them,
                  where to act first, what is still open, and the sharing among victims as a recommendation only
    integrity(v)  files and log: every file with its full SHA-256, when and by whom it was added, the officer's
                  decisions with reasons, and whether the process log's hash chain is intact
    document(v)   both parts as one HTML file to download, print or attach

What goes in, and why (local/reports/Investigating officer powers and report): the IO freezes under s.106 BNSS and
reports to the Magistrate (s.106(3)); the police report must state the sequence of custody of electronic records
(s.193); the s.63 BSA certificate carries each file's hash; the case diary (s.192) records each day's work. Sharing the
held money among victims is decided by the court (s.497, s.503, s.107) or an SP/DCP-approved interim custody (MHA SOP),
so the report shows it last and calls it a recommendation. Left out: guilt labels, scores, predictions, full
statements, and any wording that reads like an order.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from app import case as cs
from app.look import esc, rs, when, word
from sakshya_trail import log
from sakshya_trail.common import now_ist, plural
from sakshya_trail.contracts import DecisionAction, DecisionTargetType, HoldCandidateStatus
from sakshya_trail.intake import sha256_of

HOLD_WORDS = {HoldCandidateStatus.proposed: "Waiting for approval", HoldCandidateStatus.approved: "Approved",
              HoldCandidateStatus.rejected: "Not approved", HoldCandidateStatus.stale: "Approved, now stale"}

# The officer's decisions in words (target type, action) -> what was done.
DID = {("seed", "confirm_seed"): "Confirmed a victim's payment", ("seed", "reject"): "Excluded a payment",
       ("hold", "approve"): "Approved a hold", ("hold", "reject"): "Did not approve a hold",
       ("rule_choice", "choose_rule"): "Recommended a rule to the court",
       ("observation", "accept"): "Accepted a reading", ("observation", "confirm"): "Confirmed a reading",
       ("observation", "correct"): "Corrected a reading",
       ("statement_reading", "confirm"): "Confirmed a statement as read",
       ("observation", "reject"): "Left a reading out", ("statement_reading", "accept"): "Accepted a statement",
       ("statement_reading", "correct"): "Corrected a statement",
       ("statement_reading", "reject"): "Left a statement out",
       ("evidence_kind", "correct"): "Changed a file's type", ("evidence_kind", "reject"): "Removed a file",
       ("row_class", "correct"): "Changed a row's type", ("party_class", "correct"): "Changed an account's role",
       ("genuine", "confirm"): "Marked money as not the victims'", ("row_order", "reorder"): "Changed the row order",
       ("draft", "confirm"): "Saved the papers"}


def _table(head: list[str], rows: list[list[str]], num: frozenset[int] = frozenset()) -> str:
    th = "".join(f'<th class="num">{h}</th>' if i in num else f"<th>{h}</th>" for i, h in enumerate(head))
    body = "".join("<tr>" + "".join(f'<td class="num">{c}</td>' if i in num else f"<td>{c}</td>"
                                    for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f'<div class="tblwrap"><table class="tbl"><tr>{th}</tr>{body}</table></div>'


def _h(title: str, about: str = "") -> str:
    """A section heading; what the section is shows only on the (i) beside it (uv, 22 Dec). The download shows it
    as a line under the heading (CSS below)."""
    from app.frame import info
    return (f'<div class="head sechead rphead"><p class="sec">{esc(title)}</p>'
            + (info(about, f"About {title}") if about else "") + "</div>")


def _bank(v, eid: str) -> str:
    e = v.entities.get(eid)
    return (e.bank if e and e.bank else "") or "Bank not known"


def _decision(v, h):
    return v.store.latest_decisions().get(("hold", h.hc_id)) or next(
        (d for (tt, tid), d in v.store.latest_decisions().items() if tt == "hold" and tid.endswith(f":{h.entity_id}")),
        None)


# ---------------------------------------------------------------- part 1: the report for the court

def glance(v) -> str:
    approved = [h for h in v.holds if h.status == HoldCandidateStatus.approved]
    exact = sum(h.amount_paise for h in approved if h.hold_kind.value == "exact")
    up_to = sum(h.amount_paise for h in approved if h.hold_kind.value == "ceiling")
    loss = sum(x.loss_gross_paise for x in v.victims)
    waiting = [h for h in v.holds if h.status in (HoldCandidateStatus.proposed, HoldCandidateStatus.stale)]
    figs = [(rs(loss), f"lost by {plural(len(v.victims), 'victim')}"),
            (str(len(v.transfers)), "payments traced"),
            (rs(exact), "held, approved" + (f", and up to {rs(up_to)} awaiting statements" if up_to else "")),
            (str(len(waiting)), "holds still to decide")]
    m = v.meta
    head = (f'<p class="small">FIR {esc(m.fir_no)}/{esc(m.fir_year)}, {esc(m.police_station)}, {esc(m.district)}. '
            f"Investigating officer {esc(m.io_rank)} {esc(m.io_name)}. Offences: {esc(', '.join(m.offence_sections))}. "
            f"NCRP: {esc(', '.join(m.ncrp_ack_nos))}.</p>")
    return (_h("The case at a glance") + head + '<div class="figs">'
            + "".join(f'<div><div class="fig">{esc(a)}</div><div class="fig-l">{esc(b)}</div></div>' for a, b in figs)
            + "</div>")


def victims(v) -> str:
    rows = [[esc(x.name_label), esc(x.ncrp_ack_no), esc(rs(x.loss_gross_paise)),
             esc(rs(x.already_restored_paise)) if x.already_restored_paise else "none"] for x in v.victims]
    return (_h("Victims", "As reported in their NCRP complaints.")
            + (_table(["Victim", "NCRP acknowledgement", "Loss reported", "Already restored"], rows, frozenset({2, 3}))
               if rows else '<p class="say">No victim found in the files yet.</p>'))


def money_trail(v) -> str:
    rows = [[esc(when(t.ts)), esc(v.entity_name(t.from_entity)), esc(v.entity_name(t.to_entity)),
             f'<span class="mono">{esc(t.utr or "")}</span>', esc(rs(t.amount_paise))]
            for t in sorted(v.transfers, key=lambda x: x.order_key)]
    return (_h("The money traced", "Every payment in the trail, in the order it happened; each comes from a statement "
                                   "or trail-report row whose file is hashed (second part).")
            + (_table(["When", "From", "To", "UTR", "Amount"], rows, frozenset({4})) if rows
               else '<p class="say">No payment in the trail yet.</p>'))


def holds(v) -> str:
    rows = []
    for h in sorted(v.holds, key=lambda x: -x.amount_paise):
        d = _decision(v, h)
        who = f"{esc(d.decided_by)}, {esc(when(d.decided_at))}" if d else ""
        rows.append([esc(v.entity_name(h.entity_id)), esc(_bank(v, h.entity_id)), esc(rs(h.amount_paise)),
                     "exact" if h.hold_kind.value == "exact" else "up to, statement awaited",
                     esc(HOLD_WORDS[h.status]), who])
    return (_h("Holds on the accounts (s.106 BNSS)", "The victims' money still in each account. The officer approves "
                                                     "each hold in step 4; the papers use approved holds only.")
            + (_table(["Account", "Bank", "Amount", "Type", "State", "Decided by"], rows, frozenset({2})) if rows
               else '<p class="say">No account has victims\' money to hold yet.</p>'))


def act_first(v) -> str:
    from app.steps.split import where_first
    return _h("Where to act first", "Largest amount first; for equal amounts, the account the money reached last.") \
        + where_first(v)


def still_open(v) -> str:
    reasons = list(v.papers[0].provisional if v.papers else [])
    waiting = [h for h in v.holds if h.status == HoldCandidateStatus.proposed]
    if waiting:                                           # a hold not decided yet is not in any paper
        reasons.append(f"{plural(len(waiting), 'hold')} still to approve or reject in step 4, Approve")
    if not reasons:
        return _h("Still open") + '<p class="say">Nothing stands in the way of issuing the papers.</p>'
    return (_h("Still open", "Settle these before the papers go out.")
            + '<ul class="reasons">' + "".join(f"<li>{esc(r)}</li>" for r in reasons) + "</ul>")


def recommendation(v) -> str:
    if v.rule is None:
        line = ("No rule is recommended yet (step 6). How the held money is shared among the victims is decided by "
                "the court, or by an SP/DCP-approved interim release under s.106(3) BNSS.")
        return _h("Sharing among the victims: a recommendation") + f'<p class="say">{esc(line)}</p>'
    shares = v.shares.get(v.rule.value, [])
    names = {x.victim_id: x.name_label for x in v.victims}
    rows = [[esc(names.get(s.victim_id, s.victim_id)), esc(rs(s.total_paise)), esc(rs(s.cashed_out_paise))]
            for s in shares]
    return (_h("Sharing among the victims: a recommendation",
               f"The officer recommends the {cs.rule_name(v.rule)} rule of the MHA SOP, Annexure V. Not an order: the "
               "court decides.")
            + _table(["Victim", "Proposed share", "Cashed out before the hold"], rows, frozenset({1, 2})))


def court(v) -> str:
    return glance(v) + victims(v) + money_trail(v) + holds(v) + act_first(v) + still_open(v) + recommendation(v)


# ---------------------------------------------------------------- part 2: files, hashes and log

def added_by(v) -> dict[str, str]:
    """sha256 -> who added the file: the officer who uploaded it (from the process log), else the case folder."""
    out = {}
    for e in v.log:
        if e.action == "officer_added_file" and "(sha256 " in e.plain_en:
            digest = e.plain_en.split("(sha256 ", 1)[1].split(")", 1)[0]
            out[digest] = e.plain_en.split(" added ", 1)[0]
    return out


@lru_cache(maxsize=1024)
def _sha_at(path: str, mtime_ns: int, size: int) -> str | None:
    try:
        return sha256_of(Path(path))
    except OSError:
        return None


def hash_now(e) -> str | None:
    """The case copy's SHA-256 as it is now (None: missing). Hashed again whenever the copy's time or size moves."""
    try:
        info = os.stat(e.stored_path)
    except OSError:
        return None
    return _sha_at(e.stored_path, info.st_mtime_ns, info.st_size)


def hash_changes(v) -> dict[str, str | None]:
    """evidence id -> its hash now, for every copy that no longer hashes as it did when it was added."""
    return {e.evidence_id: now for e in v.evidence if (now := hash_now(e)) != e.sha256}


def integrity_summary(v) -> str:
    ok = log.chain_ok(v.meta.case_id, v.store.runs_dir)
    changed = hash_changes(v)
    officer = [e for e in v.log if e.actor.value == "officer"]
    lines = [f"{plural(len(v.evidence), 'file')}, each hashed with SHA-256 when it was added; a copy of each is kept.",
             (f"Hashed again now ({when(now_ist())}): " + ("every file is the same as when it was added." if not
              changed else f"{plural(len(changed), 'file')} changed or missing since it was added.")),
             (f"Process log: {len(v.log)} {'entry' if len(v.log) == 1 else 'entries'} ({len(officer)} by the "
              "officer), each chained to the one before by its hash: "
              + ("intact." if ok else "BROKEN, see the process report."))]
    return (_h("Integrity at a glance", "A hash shows the file has not changed since it was added here. It does not "
                                         "show that the bank's or the complainant's file was genuine: that comes from "
                                         "the s.94 notice or the s.63 BSA certificate of whoever produced it.")
            + "<ul class='reasons'>" + "".join(f"<li>{esc(x)}</li>" for x in lines) + "</ul>")


def _check_word(e, now: str | None) -> str:
    if now == e.sha256:
        return word("Same", "Hashed again just now: the same as when the file was added.")
    if now is None:
        return word("Missing", "The case copy is not there any more.")
    return (word("Hash changed", "The case copy is not the file as received.")
            + f'<div class="mono hash">{esc(now)}</div>')


def files(v) -> str:
    who = added_by(v)
    rows = []
    for e in sorted(v.evidence, key=lambda x: x.added_at):
        rows.append([esc(e.file), esc(cs.KIND_NAMES.get(e.kind, "File")),
                     f'<span class="mono hash">{esc(e.sha256)}</span>', _check_word(e, hash_now(e)),
                     esc(when(e.added_at)), esc(who.get(e.sha256, "Case folder, copied in by the tool")),
                     esc(v.file_word(e))])
    return (_h("Files and their hashes", "Every file of the case, removed ones included: the record is kept. Each "
                                         "copy is hashed again every time this page opens; a change is logged and "
                                         "makes the papers provisional.")
            + _table(["File", "Type", "SHA-256 when added", "Hash now", "Added", "Added by", "State"], rows))


def decisions(v) -> str:
    rows = []
    for d in sorted(v.decisions, key=lambda x: x.decided_at):
        tt = d.target_type.value if isinstance(d.target_type, DecisionTargetType) else str(d.target_type)
        act = d.action.value if isinstance(d.action, DecisionAction) else str(d.action)
        target = d.target_id.split(":", 1)[1] if tt == "hold" and ":" in d.target_id else d.target_id
        if tt == "hold":
            target = v.entity_name(target)
        elif tt == "seed":                                # a payment: by its UTR and amount, not an internal id
            t = next((x for x in v.transfers if x.transfer_id == d.target_id), None)
            target = f"UTR {t.utr or 'none'}, {rs(t.amount_paise)}" if t else d.target_id
        elif tt in ("observation", "evidence_kind", "statement_reading"):   # a file's reading: by the file's name
            e = v.ev(d.target_id.split(":", 1)[0])
            target = e.file if e else d.target_id
        rows.append([esc(when(d.decided_at)), esc(d.decided_by), esc(DID.get((tt, act), f"{act} {tt}")),
                     esc(target), esc(d.note or "")])
    return (_h("The officer's decisions", "Every decision, in order, with who took it and the reason given. Nothing is "
                                          "overwritten: a later decision is added after the earlier one.")
            + (_table(["When", "Officer", "What", "On", "Reason"], rows) if rows
               else '<p class="say">No decision recorded yet.</p>'))


def integrity(v) -> str:
    return integrity_summary(v) + files(v) + decisions(v)


# ---------------------------------------------------------------- the download

CSS = """
body { margin: 24px auto; max-width: 1000px; color: #1C1F23; font: 13px/1.5 "Noto Sans", "Segoe UI", sans-serif; }
h1 { font-size: 20px; margin: 0 0 4px; } h2 { font-size: 16px; margin: 26px 0 6px; border-bottom: 1px solid #C9CEC9; }
.sec { font-weight: 600; font-size: 17px; margin: 20px 0 2px; }
.info .tip { display: block; font-size: 12px; color: #5F6670; margin: 0 0 6px; } .info::before { content: none; }
.small { font-size: 12px; color: #5F6670; margin: 0 0 6px; }
.say { color: #343A40; } table { border-collapse: collapse; width: 100%; margin: 4px 0 10px; }
th, td { border: 1px solid #C9CEC9; padding: 4px 6px; text-align: left; vertical-align: top; }
th { background: #F5F6F5; } .num { text-align: right; white-space: nowrap; }
.hash { font-family: Consolas, monospace; font-size: 10.5px; word-break: break-all; }
.figs { display: flex; gap: 28px; flex-wrap: wrap; }
.fig { font-size: 18px; font-weight: 600; } .fig-l { font-size: 12px; }
@media print { body { margin: 0; } h2 { page-break-after: avoid; } tr { page-break-inside: avoid; } }
"""


def document(v) -> str:
    title = f"Case report, {cs.title(v.meta)}"
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{esc(title)}</title>'
            f"<style>{CSS}</style></head><body><h1>{esc(title)}</h1>"
            f'<p class="small">Made by Sakshya-Trail from the case data at revision {v.revision}, '
            f"{esc(when(now_ist()))}. "
            "Every figure comes from a file listed in part 2.</p>"
            "<h2>1. Report for the court</h2>" + court(v)
            + "<h2>2. Files, hashes and the officer's decisions</h2>" + integrity(v) + "</body></html>")
