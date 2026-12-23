"""drafts: the papers, drafted from the officer's approved holds only, as print-ready HTML (A4).

    drafts.compose(store)              [Paper] in order: notices to the banks, the report (or application) to the
                                       Magistrate, the evidence register. Pure: the same case gives the same papers.
    drafts.save(store, by)             writes each paper to <case workspace>/papers/, records one Draft per paper
                                       (CONTRACTS) and logs it with each file's sha256
    drafts.outdated(store)             None before any save; True when the papers would now read differently
    drafts.provisional_reasons(store)  why the papers may not be issued yet ([] when they may)
    drafts.rupees_words(paise)         1900000 -> "Rupees nineteen thousand only"

Which papers, by the legal basis in case_meta.json:
  s106_seizure     one notice per bank under s.106(1) BNSS with the exact amount to hold (approved exact holds);
                   one notice per bank for accounts with no statement yet (the statement asked for under s.94 BNSS,
                   a hold up to the ceiling); the report of the seizure to the Magistrate under s.106(3) BNSS.
  s107_attachment  the same next-bank notices, and an application to the Magistrate under s.107 BNSS (with the
                   SP/CP approval line) in place of the s.106 notices and report.
  both             a request to each bank that holds more than the victims' money in an approved account (the
                   trail report's hold rows, holdcheck): release the rest, keep the victims' money on hold.
  always           the evidence register: every file of the case with its full SHA-256 and whether it was read
                   (locked, empty, damaged), a second copy with the same bytes listed under the first, for Part A of
                   the certificate in the BSA Schedule (s.63(4)).

Rules, from role D's drafts/templates/README.md: only approved holds that are not stale; the amount printed is the
approved hold's amount; every amount and UTR names the file and row it was read from, and each file referred to is
listed with its full SHA-256; the footer says the paper is a draft for the IO to check and sign. Legal wording not
yet checked against the bare act and the SOP carries [verify] (research 2026-12-17_real-cases-papers-gaps.md:
"unverified wording is marked '[verify]'"); a fact the tool does not have carries [fill: ...]. While a serious
check is open, a reading is unchecked, a victim's payment is undecided or an approval went stale, every paper says
PROVISIONAL and why. Legal sources: context/research/2026-12-17_real-cases-papers-gaps.md (papers 2, 3, 4, 6, 10) and
2026-12-17_sop-rules-tools.md; wording advice from context/roles/D-pitch-docs/claims_check.md (B2-B4, B9, B12, B18).
"""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass, field
from pathlib import Path

from sakshya_trail import approve, behaviour, holdcheck, log, read, review, tables
from sakshya_trail.common import officer, plural, snake
from sakshya_trail.contracts import (
    Actor,
    CaseMeta,
    CheckCode,
    DecisionAction,
    DecisionTargetType,
    Draft,
    DraftStatus,
    EvidenceKind,
    EvidenceStatus,
    HoldCandidate,
    HoldCandidateStatus,
    HoldKind,
    KindBy,
    LegalBasis,
    PaperType,
    PartyClass,
    Rule,
    Severity,
    Source,
    TxnStatus,
)
from sakshya_trail.fmt import fmt_date, fmt_hm, fmt_rs, fmt_when

SOP = "MHA SOP for NCRP-CFCFRMS dated 2 Jan 2026"
RULE_WORDS = {Rule.sequence: ("sequence rule", "Annexure V, Illustration 1"),
              Rule.pro_rata: ("pro-rata rule", "Annexure V, Illustration 2")}
KIND_WORDS = {EvidenceKind.statement: "Bank statement", EvidenceKind.trail_report: "NCRP trail report",
              EvidenceKind.ncrp_complaint: "NCRP complaint", EvidenceKind.screenshot: "Screenshot",
              EvidenceKind.chat: "Chat", EvidenceKind.kyc: "KYC record", EvidenceKind.cdr: "Call records",
              EvidenceKind.ip_log: "IP log", EvidenceKind.other: "Other"}
# "genuine" here can be the holder's own money or another account's holder's money sent on (review B1): a paper
# says only what is true of both
SOURCE_WORDS = {"genuine": "money that is not the victims' (the holder's own, or sent on by another account's holder)",
                "other": "money from other senders"}
LIFT = "A hold on money not traced to the offence may be lifted at the request of the investigating officer"
SP_CP = "Superintendent of Police or Commissioner of Police: name, signature and date"


# ---------------------------------------------------------------- amounts

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def _below_100(n: int) -> str:
    return _ONES[n] if n < 20 else _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")


def _below_1000(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    return " ".join(([f"{_ONES[hundreds]} hundred"] if hundreds else []) + ([_below_100(rest)] if rest else []))


def _indian(n: int) -> str:
    """A whole number above zero in words, Indian style: crore, lakh, thousand, hundred."""
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    parts = [f"{_indian(crore)} crore"] if crore else []
    parts += [f"{_below_100(lakh)} lakh"] if lakh else []
    parts += [f"{_below_100(thousand)} thousand"] if thousand else []
    parts += [_below_1000(n)] if n else []
    return " ".join(parts)


def rupees_words(paise: int) -> str:
    """20654350 -> "Rupees two lakh six thousand five hundred forty-three and fifty paise only"."""
    if paise < 0:
        raise ValueError("an amount in a paper cannot be negative")
    rupees, ps = divmod(paise, 100)
    return ("Rupees " + (_indian(rupees) if rupees else "zero") + (f" and {_below_100(ps)} paise" if ps else "")
            + " only")


def money(paise: int) -> str:
    """Rupees with paise always shown, as papers write them: 1900000 -> "Rs 19,000.00"."""
    return fmt_rs(paise) + ("" if paise % 100 else ".00")


def _grouped(n: int) -> str:
    return fmt_rs(n * 100).removeprefix("Rs ")


def esc(value) -> str:
    return html.escape(str(value), quote=True)


# ---------------------------------------------------------------- one paper

@dataclass
class Paper:
    key: str                     # the file-name part, e.g. "s106_notice_icici_bank"
    paper_type: PaperType
    title: str                   # what the app lists
    html: str
    from_approved: list[str]     # hc_id of each approved hold the paper was drafted from
    filled: dict[str, str]
    gaps: list[str]
    verify_marks: list[str]
    provisional: list[str]       # why it may not be issued yet; [] when it may


@dataclass
class _Doc:
    """Collects what one paper marks: legal wording to verify, facts to fill, values put in, files referred to."""
    verify_marks: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    filled: dict[str, str] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)            # evidence ids, in the order first referred to

    def v(self, phrase: str) -> str:
        if phrase not in self.verify_marks:
            self.verify_marks.append(phrase)
        return f'{esc(phrase)} <span class="verify">[verify]</span>'

    def fill(self, what: str) -> str:
        if what not in self.gaps:
            self.gaps.append(what)
        return f'<span class="fill">[fill: {esc(what)}]</span>'

    def put(self, key: str, value: str) -> str:
        self.filled[key] = value
        return esc(value)

    def where(self, s: Source) -> str:
        """E02 row 9 (sheet Statement); E07 page 2, row 14; E05 the marked box on the picture."""
        if s.evidence_id not in self.files:
            self.files.append(s.evidence_id)
        lines = (f"lines {s.line_start}-{s.line_end}" if s.line_end and s.line_end != s.line_start
                 else f"line {s.line_start}" if s.line_start else "")
        parts = [p for p in (f"page {s.page}" if s.page else "", f"row {s.row}" if s.row else "", lines,
                             "the marked box on the picture" if s.bbox and not s.row else "") if p]
        return s.evidence_id + (" " + ", ".join(parts) if parts else "") + (f" (sheet {s.sheet})" if s.sheet else "")


# ---------------------------------------------------------------- the case as the papers need it

_PRINTED: dict[str, list[dict]] = {}       # sha256 -> what those bytes print (parsing only; every compose hashes)


class _Case:
    def __init__(self, store, meta: CaseMeta | None):
        self.store = store
        self.meta = meta
        self.revision = store.revision()
        self.rule = approve.chosen_rule(store)                # the rule the officer recommends; may be None
        self.basis = self.rule or approve.HOLD_BASIS          # hold amounts are the same under either rule
        self.latest = store.latest_decisions()
        self.gone = review.removed(store)
        self.evidence = {e.evidence_id: e for e in store.all("evidence")}
        self.entities = {e.entity_id: e for e in store.all("entities")}
        self.transfers = {t.transfer_id: t for t in store.all("transfers")}
        self.victims = {v.victim_id: v for v in store.all("victims")}
        self.splits = {a.entity_id: a for a in store.all("account_splits", group=self.basis.value)}
        self.victim_at = {}                                    # entity id -> the victim whose account it is
        for v in self.victims.values():
            for tid in v.seed_transfer_ids:
                if tid in self.transfers:
                    self.victim_at.setdefault(self.transfers[tid].from_entity, v)
        self.statement_bank = {s.owner_acct: s.bank for s in review.statements_in_use(store)}
        self.holders = self._holders()

    def _holders(self) -> dict[str, tuple[str, str]]:
        """account -> (holder as printed, evidence id), from statements whose copy is still the file received."""
        out: dict[str, tuple[str, str]] = {}
        for e in self.evidence.values():
            if e.kind != EvidenceKind.statement or e.evidence_id in self.gone:
                continue
            try:
                data = Path(e.stored_path).read_bytes()
            except OSError:
                continue
            if hashlib.sha256(data).hexdigest() != e.sha256:
                continue                                       # a changed copy is not used (HASH_CHANGED says so)
            details = _PRINTED.get(e.sha256)
            if details is None:
                details = _PRINTED.setdefault(e.sha256, read.printed_details(e.file, data))
            for d in details:
                if d.get("account") and d.get("holder"):
                    out.setdefault(str(d["account"]), (str(d["holder"]), e.evidence_id))
        return out

    def account(self, eid: str) -> str:
        """The account number, else the UPI ID; a statement row that names no other party (interest, a charge, cash)
        is said in words, never by its internal id (app check, 22 Dec: "From unknown:E06:r9" in the Magistrate
        report)."""
        e = self.entities.get(eid)
        if e is not None and e.accounts:
            return e.accounts[0]
        if e is not None and e.upi_ids:
            return e.upi_ids[0]
        return "No other party named" if eid.startswith("unknown:") else eid

    def bank(self, eid: str) -> str | None:
        e = self.entities.get(eid)
        return (e.bank if e is not None else None) or self.statement_bank.get(self.account(eid))

    def party(self, eid: str) -> str:
        """999100000102 (Victim 2, Punjab National Bank); 999200000201 (Axis Bank); AEPS77001 / Haridwar."""
        e = self.entities.get(eid)
        if e is not None and e.party_class == PartyClass.cashout_point:
            return ", ".join(e.names) or eid
        bank, v = self.bank(eid), self.victim_at.get(eid)
        said = [v.name_label] if v is not None else []
        said += [bank] if bank else []
        return self.account(eid) + (f" ({', '.join(said)})" if said else "")

    def source_name(self, source: str) -> str:
        v = self.victims.get(source)
        return v.name_label if v is not None else SOURCE_WORDS.get(source, source)

    def approval(self, h: HoldCandidate) -> str:
        d = self.latest.get((DecisionTargetType.hold.value, h.hc_id))
        if d is None:
            return ""
        return (f"{self.account(h.entity_id)}: {money(h.amount_paise)}"
                + (" (up to)" if h.hold_kind == HoldKind.ceiling else "")
                + f", approved by {d.decided_by} at {fmt_when(d.decided_at)}")

    def by_bank(self, holds: list[HoldCandidate]) -> list[tuple[str | None, list[HoldCandidate]]]:
        """Holds grouped by bank (one notice each), the largest total first. An account whose bank is not known
        gets a notice of its own."""
        groups: dict[str, list[HoldCandidate]] = {}
        for h in holds:
            bank = self.bank(h.entity_id)
            groups.setdefault(bank if bank else f"\0{h.entity_id}", []).append(h)
        order = sorted(groups.items(), key=lambda kv: (-sum(h.amount_paise for h in kv[1]), kv[0]))
        return [(None if k.startswith("\0") else k, v) for k, v in order]

    def working(self, eid: str) -> list[str]:
        """The split's working for an account, with transfer ids given as UTRs and design notes left out."""
        a = self.splits.get(eid)
        if a is None:
            return []

        def utr(m: re.Match) -> str:
            t = self.transfers.get(m.group(1))
            return f" (UTR {t.utr})" if t is not None and t.utr else ""
        return [_ID.sub(utr, line) for line in a.working]


_ID = re.compile(r"\s*\((T[^\s()]*|X-[^\s()]*|D-\d+)\)")


# ---------------------------------------------------------------- shared parts

def _io(doc: _Doc, c: _Case) -> str:
    m = c.meta
    return esc(f"{m.io_rank} {m.io_name}") if m is not None else doc.fill("name and rank of the investigating officer")


def _station(doc: _Doc, c: _Case) -> str:
    m = c.meta
    return (esc(f"{m.police_station}, {m.district}, {m.state}") if m is not None
            else doc.fill("police station and district"))


def _fir(doc: _Doc, c: _Case) -> str:
    m = c.meta
    if m is None:
        return f"FIR {doc.fill('FIR number, date and police station')}"
    sections = ", ".join(doc.v(s) for s in m.offence_sections) or doc.fill("offence sections")
    zero = (f" (Zero FIR {esc(m.zero_fir.original_no)}, received from {esc(m.zero_fir.transferring_ps)})"
            if m.zero_fir is not None and m.zero_fir.is_zero_fir else "")
    return (f"FIR No. {doc.put('fir', f'{m.fir_no}/{m.fir_year}')} dated {esc(fmt_date(m.fir_date))}{zero}, "
            f"{esc(m.police_station)}, {esc(m.district)}, under {sections}")


def _acks(c: _Case, victim_ids) -> str:
    acks = [c.victims[v].ncrp_ack_no for v in victim_ids if v in c.victims]
    if not acks and c.meta is not None:
        acks = c.meta.ncrp_ack_nos
    return ", ".join(esc(a) for a in dict.fromkeys(acks))


def _letter_head(doc: _Doc, c: _Case, to_lines: list[str], subject: str, reference: str) -> str:
    return (f'<table class="head"><tr><td>No. {doc.fill("letter number")}</td>'
            f'<td class="right">Date: {doc.fill("date of issue")}</td></tr></table>'
            f'<p class="block">From<br>{_io(doc, c)}<br>Investigating Officer<br>{_station(doc, c)}</p>'
            f'<p class="block">To<br>{"<br>".join(to_lines)}</p>'
            f'<p><b>Subject:</b> {subject}</p>'
            f'<p><b>Reference:</b> {reference}</p>')


def _signature(doc: _Doc, c: _Case) -> str:
    return (f'<div class="sign"><p>{doc.fill("signature")}<br>{_io(doc, c)}<br>Investigating Officer<br>'
            f'{_station(doc, c)}</p></div>')


def _table(head: list[str], rows: list[list[str]], num: set[int] = frozenset(), foot: list[str] | None = None,
           cls: str = "") -> str:
    """Cells are HTML already (escaped by the caller). num: the columns that hold amounts."""
    def cell(tag: str, i: int, value: str) -> str:
        return f'<{tag}{" class=num" if i in num else ""}>{value}</{tag}>'
    out = [f"<table{f' class={cls}' if cls else ''}><thead><tr>"
           + "".join(cell("th", i, h) for i, h in enumerate(head)) + "</tr></thead><tbody>"]
    out += ["<tr>" + "".join(cell("td", i, v) for i, v in enumerate(r)) + "</tr>" for r in rows]
    out.append("</tbody>")
    if foot:
        out.append("<tfoot><tr>" + "".join(cell("td", i, v) for i, v in enumerate(foot)) + "</tr></tfoot>")
    return "".join(out) + "</table>"


def _payments(doc: _Doc, c: _Case, holds: list[HoldCandidate]) -> str:
    """The payments into each account, each with the rows it was read from (one per line). A failed or reversed
    payment moved no money: it is named apart, never in the table of money received. Each account's payments are
    in time order, the earliest first."""
    many = len(holds) > 1
    rows, apart = [], []
    for h in holds:
        paid = [c.transfers[tid] for tid in h.supporting_transfers if tid in c.transfers]
        for t in sorted(paid, key=lambda t: (t.ts is None, t.ts.isoformat() if t.ts else "", t.transfer_id)):
            read_from = "<br>".join(esc(x) for x in dict.fromkeys(doc.where(s) for s in t.sources))
            if t.status != TxnStatus.ok:
                apart.append(f"UTR {esc(t.utr or 'none printed')}, {esc(money(t.amount_paise))} into "
                             f"{esc(c.account(h.entity_id))}, {esc(t.status.value)} ("
                             + "; ".join(dict.fromkeys(doc.where(s) for s in t.sources)) + ")")
                continue
            when = f'<span class="nowrap">{esc(fmt_date(t.ts))}</span> {esc(fmt_hm(t.ts))}'
            rows.append(([esc(c.account(h.entity_id))] if many else [])
                        + [esc(t.utr or "none printed"), when, esc(money(t.amount_paise)), esc(c.party(t.from_entity)),
                           read_from])
    head = (["Account"] if many else []) + ["UTR", "Date and time", "Amount", "From", "Read from"]
    out = _table(head, rows, num={3 if many else 2}, cls="small")
    if apart:
        out += ("<p class=\"small\">Not counted, as they moved no money (failed or reversed): "
                + "; ".join(apart) + ".</p>")
    return out


def _files(doc: _Doc, c: _Case) -> str:
    if not doc.files:
        return ""
    rows = [[esc(eid), esc(c.evidence[eid].file), f'<span class="hash">{esc(c.evidence[eid].sha256)}</span>']
            for eid in doc.files if eid in c.evidence]
    return ("<h2>Files referred to</h2><p>Each file as received, with its SHA-256 hash taken when it was added to "
            "the case.</p>" + _table(["Ref", "File", "SHA-256"], rows))


def _approvals(c: _Case, holds: list[HoldCandidate]) -> str:
    lines = [c.approval(h) for h in holds]
    lines = [esc(x) for x in lines if x]
    if not lines:
        return ""
    return ('<p class="small">Holds approved in the app: '
            + "; ".join(lines) + ".</p>")


def _shares(doc: _Doc, c: _Case, exact: list[HoldCandidate]) -> str:
    """Each victim's proposed share of the accounts held exactly, and the money there that is not held. Sharing
    the money out is the court's decision (or an SP/DCP-approved interim custody): the officer only proposes it."""
    if c.rule is None:
        return ("<h2>Each victim's share</h2><p>How the money held is to be shared among the victims is for the court "
                f"to decide. Proposed shares: {doc.fill('each victim’s proposed share, from the app’s recommendation')}"
                ".</p>")
    name, ill = RULE_WORDS[c.rule]
    rows = []
    for v in c.victims.values():
        held = [(h.entity_id, amt.amount_paise) for h in exact if h.entity_id in c.splits
                for amt in c.splits[h.entity_id].composition if amt.source == v.victim_id and amt.amount_paise]
        loss = money(v.loss_gross_paise) + (f" ({money(v.loss_net_paise)} after amounts already restored)"
                                           if v.loss_net_paise != v.loss_gross_paise else "")
        accounts = (c.account(held[0][0]) if len(held) == 1
                    else ", ".join(f"{c.account(e)} {money(a)}" for e, a in held) or "none")
        rows.append([esc(v.name_label), esc(v.ncrp_ack_no), esc(loss), esc(money(sum(a for _, a in held))),
                     esc(accounts)])
    own = [f"{SOURCE_WORDS[amt.source]}, {money(amt.amount_paise)} in {c.account(h.entity_id)}" for h in exact
           if h.entity_id in c.splits for amt in c.splits[h.entity_id].composition
           if amt.source in SOURCE_WORDS and amt.amount_paise]
    out = (f"<h2>Each victim's proposed share</h2><p>It is proposed that the money in the accounts be shared among "
           f"the victims under the {doc.v(f'{name} of the {SOP}, {ill}')}, subject to the orders of the court. The "
           f"amounts below are each victim's proposed share of the accounts held; how they were worked out is set "
           f"out at the end.</p>"
           + _table(["Victim", "NCRP acknowledgement", "Loss reported", "In the accounts held", "Account"], rows,
                    num={2, 3}))
    if own:
        out += ("<p>The rest of the money in these accounts is not the victims' and is not held: "
                f"{esc('; '.join(own))}.</p>")
    return out


def _awaited(doc: _Doc, c: _Case, ceiling: list[HoldCandidate], amount_head: str) -> str:
    """Accounts with no statement yet: the most the victims' money there can be, and whose it is."""
    rows = []
    for h in ceiling:
        a = c.splits.get(h.entity_id)
        whose = ", ".join(f"{c.source_name(x.source)} {money(x.amount_paise)}" for x in (a.composition if a else [])
                          if x.source in c.victims and x.amount_paise)
        rows.append([esc(c.bank(h.entity_id) or "") or doc.fill("bank"), esc(c.account(h.entity_id)),
                     esc(money(h.amount_paise)), esc(whose or "not known")])
    return _table(["Bank", "Account", amount_head, "Whose money, as far as known"], rows, num={2})


def _working(c: _Case, holds: list[HoldCandidate]) -> str:
    parts = []
    for h in holds:
        lines = c.working(h.entity_id)
        if lines:
            parts.append(f"<h3>{esc(c.party(h.entity_id))}</h3><ol>" + "".join(f"<li>{esc(x)}</li>" for x in lines)
                         + "</ol>")
    if not parts:
        return ""
    name, _ = RULE_WORDS[c.basis]
    return (f'<h2>How the amounts were worked out ({esc(name)})</h2><p class="small">The amount held in each '
            "account is the same under both rules of the SOP; only each victim's share differs.</p>"
            '<div class="working">' + "".join(parts) + "</div>")


_SIDE = {"against": "Against the holder", "for": "In the holder's favour", "neutral": "Fact"}


def _behaviour(doc: _Doc, c: _Case, holds: list[HoldCandidate]) -> str:
    """How the money moved through each held account (behaviour.py): the facts with the rows they rest on, the
    rules that fired and their summary. Facts in the holder's favour are printed as plainly as the others; no label
    of guilt is used, and the summary is not a finding about the holder."""
    views = {b.entity_id: b for b in behaviour.from_store(c.store)}
    parts = []
    for eid in dict.fromkeys(h.entity_id for h in holds):
        b = views.get(eid)
        if b is None:
            continue
        rows = [[esc(_SIDE[f.direction]), esc(f.text),
                 "<br>".join(esc(x) for x in dict.fromkeys(doc.where(s) for s in f.sources)) or "-"]
                for f in b.facts]
        rules = ("<p class=\"small\">Rules met: " + esc("; ".join(f.words for f in b.flags)) + ".</p>"
                 if b.flags else "")
        parts.append(f"<h3>{esc(c.party(eid))}: {esc(b.pattern_words)}</h3>"
                     + _table(["", "Fact", "Read from"], rows, cls="small") + rules
                     + f"<p>{esc(b.paragraph)}</p>")
    if not parts:
        return ""
    return ("<h2>How the money moved through each account</h2><p class=\"small\">Facts measured by fixed, written "
            "rules from the payments and each account's own statement rows. The summary names the rules that "
            "fired; it is not a finding about the holder. " + esc(behaviour.CAUTION) + "</p>" + "".join(parts))


# ---------------------------------------------------------------- the page

CSS = """
@page { size: A4; margin: 18mm 17mm; }
* { box-sizing: border-box; }
html { background: #F5F4F0; }
body { margin: 0; color: #111827; font: 12pt/1.45 "Times New Roman", Times, serif; }
.sheet { background: #FFFFFF; width: 210mm; min-height: 297mm; margin: 14px auto; padding: 18mm 17mm;
         border: 1px solid #DDDAD2; }
h1 { font-size: 13pt; margin: 0 0 12pt; text-align: center; }
h2 { font-size: 12pt; margin: 16pt 0 6pt; }
h3 { font-size: 11pt; margin: 10pt 0 4pt; }
p { margin: 0 0 8pt; }
p.block { margin-bottom: 10pt; }
p.small, .small { font-size: 10pt; }
ol { margin: 0 0 8pt 18pt; padding: 0; font-size: 11pt; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 10pt; font-size: 11pt; }
th, td { border: 0.6pt solid #4B5563; padding: 3pt 5pt; text-align: left; vertical-align: top; }
th { background: #F5F4F0; }
td.num, th.num { text-align: right; white-space: nowrap; }
table.small { font-size: 10pt; }
.nowrap { white-space: nowrap; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
table.head td { border: none; padding: 0 0 8pt; }
table.head td.right { text-align: right; }
.hash { font-family: Consolas, "Courier New", monospace; font-size: 8.5pt; word-break: break-all; }
tbody.file { page-break-inside: avoid; }
.verify, .fill { color: #8F5A00; font-size: 10pt; }
.provisional { border-left: 3pt solid #9B1C1C; padding: 2pt 0 2pt 9pt; margin: 0 0 14pt; font-size: 10.5pt; }
.provisional b { color: #9B1C1C; letter-spacing: 0.08em; }
.provisional ul { margin: 3pt 0 0 16pt; padding: 0; }
.draftline { font-size: 9pt; letter-spacing: 0.08em; text-transform: uppercase; color: #374151;
             margin-bottom: 12pt; }
.sign { margin-top: 26pt; }
footer { margin-top: 18pt; padding-top: 6pt; border-top: 0.6pt solid #9CA3AF; font-size: 9pt; color: #374151; }
@media print {
  html { background: #FFFFFF; }
  .sheet { width: auto; min-height: 0; margin: 0; padding: 0; border: none; }
  .noprint { display: none; }
}
"""


_RS = re.compile(r"Rs (?=\d)")           # an amount is never split across two lines


def _page(c: _Case, title: str, body: str, counts: list[str], doc: _Doc) -> str:
    name = c.meta.display_name if c.meta is not None and c.meta.display_name else c.store.case_id
    banner = ""
    if counts:                        # counts only: a paper may reach a bank, the reasons stay in the app and log
        banner = (f'<div class="provisional"><b>PROVISIONAL</b> Not to be issued yet: {esc("; ".join(counts))} '
                  "(listed in the app, on the Papers step).</div>")
    footer = (f"<footer>Draft prepared with Sakshya-Trail from the files of case {esc(c.store.case_id)} "
              f"(revision {c.revision}), for the investigating officer to check and sign. Each figure names the file "
              "and row it was read from; the files are listed with their SHA-256 hashes. [verify] marks legal "
              "wording to check against the bare act and the SOP before use; [fill: ...] marks a fact to add."
              "</footer>")
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f"<title>{esc(title)}: {esc(name)}</title><style>{CSS}</style></head><body><div class=\"sheet\">"
            + banner + '<div class="draftline">Draft for the IO to check and sign. Not sent.</div>'
            + _RS.sub("Rs\u00a0", body + _files(doc, c)) + footer + "</div></body></html>")


def _paper(c: _Case, doc: _Doc, key: str, paper_type: PaperType, title: str, body: str, holds, reasons) -> Paper:
    """reasons: (in full, counted) as _open gives them."""
    return Paper(key=key, paper_type=paper_type, title=title, html=_page(c, title, body, reasons[1], doc),
                 from_approved=[h.hc_id for h in holds], filled=dict(doc.filled), gaps=list(doc.gaps),
                 verify_marks=list(doc.verify_marks), provisional=list(reasons[0]))


def _bank_lines(doc: _Doc, bank: str | None) -> list[str]:
    return ["The Nodal Officer / Branch Manager", esc(bank) if bank else doc.fill("bank"),
            doc.fill("branch and address")]


def _victims_in(c: _Case, holds: list[HoldCandidate]) -> list[str]:
    out = []
    for h in holds:
        a = c.splits.get(h.entity_id)
        out += [x.source for x in (a.composition if a else []) if x.source in c.victims and x.amount_paise]
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- the papers

def _s106_notice(c: _Case, bank: str | None, holds: list[HoldCandidate], reasons) -> Paper:
    doc = _Doc()
    total = sum(h.amount_paise for h in holds)
    accounts = ", ".join(c.account(h.entity_id) for h in holds)
    amount, words = doc.put("amount", money(total)), doc.put("amount_words", rupees_words(total))
    doc.put("bank", bank or "")
    doc.put("accounts", accounts)
    rows = []
    for h in holds:
        holder = c.holders.get(c.account(h.entity_id))
        if holder is not None:
            doc.where(Source(evidence_id=holder[1], file=c.evidence[holder[1]].file,
                             sha256=c.evidence[holder[1]].sha256))
        rows.append([esc(c.account(h.entity_id)),
                     f"{esc(holder[0])} (as printed in {esc(holder[1])})" if holder else doc.fill("holder's name"),
                     esc(money(h.amount_paise))])
    one = len(holds) == 1
    shows = "statement of the account shows" if one else "statements of the accounts show"
    body = (_letter_head(doc, c, _bank_lines(doc, bank),
                         f"Hold of {amount} in account{'' if one else 's'} {esc(accounts)} under "
                         f"{doc.v('section 106(1) BNSS')}",
                         f"{_fir(doc, c)}; NCRP acknowledgement no. {_acks(c, _victims_in(c, holds))}")
            + "<p>Sir/Madam,</p>"
            + f"<p>This office is investigating the case referred to above. The victims' money reached the "
              f"account{'' if one else 's'} below. The {shows} that {amount} ({words}) of it is still there.</p>"
            + _table(["Account", "Holder", "Amount to hold"], rows, num={2},
                     foot=["Total", "", f"{amount}"] if not one else None)
            + f"<p>Under {doc.v('section 106(1) BNSS')}, please hold {amount} ({words}) in the "
              f"account{'' if one else 's'} as set out above until this office or a court orders otherwise. The "
              "rest of the balance is not covered by this notice.</p>"
            + "<p>Please confirm the hold in writing with the balance when it was placed, and send the statement of "
              f"the account from {doc.fill('date')} to date, the account opening form with the KYC documents, "
              "and the details of any account the money was sent on to.</p>"
            + f"<p>A copy of the FIR is enclosed, as asked by {doc.v(f'para 5(iv) of the {SOP}')}. The seizure "
              f"will be reported to the Magistrate under {doc.v('section 106(3) BNSS')}.</p>"
            + "<h2>Payments into the account" + ("" if one else "s") + "</h2>" + _payments(doc, c, holds)
            + _approvals(c, holds) + _signature(doc, c)
            + f"<p class=\"small\">Enclosure: copy of the FIR {doc.fill('attach')}</p>")
    title = f"Notice to {bank or 'the bank'}: hold of {money(total)} under s.106(1) BNSS"
    return _paper(c, doc, f"s106_notice_{snake(bank or accounts)}", PaperType.s106_notice, title, body, holds,
                  reasons)


def _next_bank_notice(c: _Case, bank: str | None, holds: list[HoldCandidate], reasons, s107: bool) -> Paper:
    doc = _Doc()
    total = sum(h.amount_paise for h in holds)
    accounts = ", ".join(c.account(h.entity_id) for h in holds)
    amount, words = doc.put("amount", money(total)), doc.put("amount_words", rupees_words(total))
    doc.put("bank", bank or "")
    doc.put("accounts", accounts)
    doc.put("hold_kind", "up to")
    one = len(holds) == 1
    rows = [[esc(c.account(h.entity_id)), esc(money(h.amount_paise))] for h in holds]
    hold = (f"<p>This office is applying to the Magistrate under {doc.v('section 107 BNSS')} to attach up to "
            f"{amount} ({words}) in the account{'' if one else 's'}. Please keep the account records safe "
            "meanwhile.</p>" if s107 else
            f"<p>Please also hold up to {amount} ({words}) in the account{'' if one else 's'} as set out above, "
            f"or the balance if it is lower, under {doc.v('section 106(1) BNSS')}, until the statement is "
            "examined. The rest of the balance is not covered by this notice.</p>")
    body = (_letter_head(doc, c, _bank_lines(doc, bank),
                         f"Statement of account{'' if one else 's'} {esc(accounts)}, and a hold up to {amount}",
                         f"{_fir(doc, c)}; NCRP acknowledgement no. {_acks(c, _victims_in(c, holds))}")
            + "<p>Sir/Madam,</p>"
            + f"<p>This office is investigating the case referred to above. The victims' money was sent to the "
              f"account{'' if one else 's'} below from an account under investigation. This office does not have "
              f"the statement of {'this account' if one else 'these accounts'}, so the amount still there is not "
              f"known; up to {amount} ({words}) of it may be the victims' money.</p>"
            + _table(["Account", "Victims' money, at most"], rows, num={1})
            + f"<p>Please send, under {doc.v('section 94 BNSS read with section 168 BNSS')}, the statement of the "
              f"account{'' if one else 's'} from {doc.fill('date')} to date, the account opening form with the KYC "
              "documents, and the details of any account the money was sent on to.</p>"
            + hold
            + "<h2>Payments into the account" + ("" if one else "s") + "</h2>" + _payments(doc, c, holds)
            + _approvals(c, holds) + _signature(doc, c))
    title = f"Notice to {bank or 'the next bank'}: statement, and a hold up to {money(total)}"
    return _paper(c, doc, f"next_bank_notice_{snake(bank or accounts)}", PaperType.next_bank_notice, title, body,
                  holds, reasons)


def _releasable(store, holds: list[HoldCandidate]) -> list[tuple[HoldCandidate, holdcheck.BankHold]]:
    """Each approved hold whose account the bank holds more in than the victim money (or, with no statement, the
    ceiling), with the bank's holds as the trail report gives them (holdcheck). The approved amount is what is kept."""
    bank_holds = {h.entity_id: h for h in holdcheck.for_case(store) if h.entity_id}
    out = []
    for h in holds:
        b = bank_holds.get(h.entity_id)
        if b is not None and b.situation in holdcheck.RELEASE and b.bank_holds_paise - h.amount_paise > holdcheck.RUPEE:
            out.append((h, b))
    return out


def _release_request(c: _Case, bank: str | None, pairs: list[tuple[HoldCandidate, holdcheck.BankHold]],
                     reasons) -> Paper:
    """To the bank that holds more than the victim money: release the excess, keep the victim money on hold, with
    the working for both amounts (the bank's hold rows; the split's working)."""
    doc = _Doc()
    holds = [h for h, _ in pairs]
    keep = sum(h.amount_paise for h in holds)
    held = sum(b.bank_holds_paise for _, b in pairs)
    release = held - keep
    accounts = ", ".join(c.account(h.entity_id) for h in holds)
    doc.put("bank", bank or "")
    doc.put("accounts", accounts)
    doc.put("bank_holds", money(held))
    rel, keep_s = doc.put("release", money(release)), doc.put("keep", money(keep))
    rel_words, keep_words = rupees_words(release), rupees_words(keep)
    one = len(pairs) == 1
    ceiling = [h for h in holds if h.hold_kind == HoldKind.ceiling]
    at_most = ("" if not ceiling else "at most " if len(ceiling) == len(holds)
               else "(at most, where no statement is in) ")
    rows = []
    for h, b in pairs:
        up_to = h.hold_kind == HoldKind.ceiling
        rows.append([esc(c.account(h.entity_id)), esc(money(b.bank_holds_paise)),
                     esc(("at most " if up_to else "") + money(h.amount_paise)),
                     esc(money(b.bank_holds_paise - h.amount_paise)), esc(money(h.amount_paise))])
    foot = None if one else ["Total", esc(money(held)), "", rel, keep_s]
    held_rows = []
    for h, b in pairs:
        for o in b.rows:
            ack = (o.raw or {}).get("acknowledgement_no") or ""
            held_rows.append(([esc(c.account(h.entity_id))] if not one else [])
                             + [esc(money(o.amount_paise)), esc(ack or "not printed"), esc(doc.where(o.source))])
    worked = []
    for h, b in pairs:
        lines = c.working(h.entity_id)
        title = (f"{esc(c.party(h.entity_id))}: {esc(money(b.bank_holds_paise))} held by the bank − "
                 f"{esc(money(h.amount_paise))} {'at most ' if h.hold_kind == HoldKind.ceiling else ''}victims' money"
                 f" = {esc(money(b.bank_holds_paise - h.amount_paise))} to release")
        worked.append(f"<h3>{title}</h3>" + ("<ol>" + "".join(f"<li>{esc(x)}</li>" for x in lines) + "</ol>"
                                            if lines else "<p class=\"small\">No working: the statement is "
                                                          "awaited; the amount is the most that was sent in.</p>"))
    awaited = (f"<p>This office does not have the statement of account{'' if len(ceiling) == 1 else 's'} "
               f"{esc(', '.join(c.account(h.entity_id) for h in ceiling))} yet (no statement): the victims' money "
               "there is at most the amount sent into it from the accounts under investigation, as shown.</p>"
               if ceiling else "")
    body = (_letter_head(doc, c, _bank_lines(doc, bank),
                         f"Release of {rel} held above the victims' money in account{'' if one else 's'} "
                         f"{esc(accounts)}; {keep_s} to stay on hold",
                         f"{_fir(doc, c)}; NCRP acknowledgement no. {_acks(c, _victims_in(c, holds))}")
            + "<p>Sir/Madam,</p>"
            + f"<p>This office is investigating the case referred to above. Your bank reported in the NCRP trail "
              f"report that it holds {esc(money(held))} in the account{'' if one else 's'} below. The money traced "
              f"as the victims' there is {at_most}{keep_s} ({keep_words}). The other {rel} ({rel_words}) is not "
              "traced to "
              "the victims: it is the holder's own money or money from other senders.</p>"
            + awaited
            + _table(["Account", "Held by the bank", "Victims' money", "To release", "To keep on hold"], rows,
                     num={1, 2, 3, 4}, foot=foot)
            + f"<p>Please release {rel} ({rel_words}) and keep {keep_s} ({keep_words}) on hold in the "
              f"account{'' if one else 's'} as set out above, until this office or a court orders otherwise. "
              f"{doc.v(LIFT)}.</p>"
            + "<p>Please confirm in writing the amount released, the amount still held and the date.</p>"
            + "<h2>The bank's holds, as the trail report gives them</h2>"
            + _table((["Account"] if not one else []) + ["Amount held", "NCRP acknowledgement", "Read from"],
                     held_rows, num={0 if one else 1}, cls="small")
            + f"<h2>How the victims' money was worked out ({esc(RULE_WORDS[c.basis][0])})</h2>"
              "<p class=\"small\">The amount held in each account is the same under both rules of the SOP.</p>"
            + '<div class="working">' + "".join(worked) + "</div>"
            + "<h2>Payments into the account" + ("" if one else "s") + "</h2>" + _payments(doc, c, holds)
            + _approvals(c, holds) + _signature(doc, c))
    title = f"Request to {bank or 'the bank'}: release {money(release)} held above the victims' money"
    return _paper(c, doc, f"hold_release_request_{snake(bank or accounts)}", PaperType.hold_release_request, title,
                  body, holds, reasons)


def _seized_table(doc: _Doc, c: _Case, exact: list[HoldCandidate], with_notice: bool) -> str:
    rows = []
    for h in exact:
        holder = c.holders.get(c.account(h.entity_id))
        rows.append([esc(c.bank(h.entity_id) or "") or doc.fill("bank"), esc(c.account(h.entity_id)),
                     esc(holder[0]) if holder else doc.fill("holder's name"), esc(money(h.amount_paise))]
                    + ([doc.fill(f"notice no. and date, {c.account(h.entity_id)}") + "<br>held from "
                        + doc.fill(f"date the bank confirmed the hold, {c.account(h.entity_id)}")]
                       if with_notice else []))
    total = sum(h.amount_paise for h in exact)
    head = ["Bank", "Account", "Holder", "Amount"] + (["Notice, and the bank's confirmation"] if with_notice else [])
    foot = ["Total", "", "", esc(money(total))] + ([""] if with_notice else [])
    return _table(head, rows, num={3}, foot=foot if len(exact) > 1 else None)


def _seizure_report(c: _Case, holds: list[HoldCandidate], reasons) -> Paper:
    doc = _Doc()
    exact = [h for h in holds if h.hold_kind == HoldKind.exact]
    ceiling = [h for h in holds if h.hold_kind == HoldKind.ceiling]
    total, up_to = sum(h.amount_paise for h in exact), sum(h.amount_paise for h in ceiling)
    amount, words = doc.put("amount", money(total)), doc.put("amount_words", rupees_words(total))
    if ceiling:
        doc.put("up_to_amount", money(up_to))
    doc.put("rule", RULE_WORDS[c.rule][0] if c.rule else "not recommended yet")
    doc.put("accounts", ", ".join(c.account(h.entity_id) for h in holds))
    district = esc(c.meta.district) if c.meta is not None else doc.fill("district")
    seized = (_seized_table(doc, c, exact, with_notice=True) + f"<p>Total: {amount} ({words}).</p>") if exact else ""
    opening = (f"<p>In the case referred to above, the amounts below in the accounts named were seized under "
               f"{doc.v('section 106(1) BNSS')} by notice to the banks, and each bank confirmed its hold on the date "
               f"shown. This report is made under {doc.v('section 106(3) BNSS')}.</p>" if exact else
               f"<p>In the case referred to above, the banks below were asked under {doc.v('section 106(1) BNSS')} to "
               "hold up to the amount shown in accounts whose statements are awaited. This report is made under "
               f"{doc.v('section 106(3) BNSS')}.</p>")
    awaited = ""
    if ceiling:
        awaited = ("<h2>Accounts whose statement is awaited</h2><p>The banks below were asked for the statement and to "
                   f"hold up to the amount shown, by notice {doc.fill('notice no. and date')}. The amount actually "
                   "held will be reported when the bank confirms it.</p>" + _awaited(doc, c, ceiling, "Hold up to"))
    body = (_letter_head(doc, c, [f"The {doc.fill('Magistrate having jurisdiction')}", district],
                         f"Report of the seizure under {doc.v('section 106(3) BNSS')}",
                         _fir(doc, c))
            + "<p>Sir/Madam,</p>" + opening
            + seized + awaited + (_shares(doc, c, exact) if exact else "")
            + f"<p>{doc.v('Submitted for information and orders')}.</p>"
            + _signature(doc, c)
            + f"<p class=\"small\">Enclosures: copy of the FIR {doc.fill('attach')}; copies of the notices to the "
              f"banks {doc.fill('attach')}; the evidence register with the SHA-256 hash of each file.</p>"
            + _payments_section(doc, c, holds) + _working(c, holds) + _behaviour(doc, c, holds) + _approvals(c, holds))
    title = ("Report to the Magistrate under s.106(3) BNSS: "
             + (f"seizure of {money(total)}" + (f", and holds up to {money(up_to)}" if ceiling else "") if exact
                else f"holds up to {money(up_to)}"))
    return _paper(c, doc, "seizure_report_magistrate", PaperType.seizure_report_magistrate, title, body, holds,
                  reasons)


def _payments_section(doc: _Doc, c: _Case, holds: list[HoldCandidate]) -> str:
    return "<h2>Payments into the accounts</h2>" + _payments(doc, c, holds)


def _s107_application(c: _Case, holds: list[HoldCandidate], reasons) -> Paper:
    doc = _Doc()
    exact = [h for h in holds if h.hold_kind == HoldKind.exact]
    ceiling = [h for h in holds if h.hold_kind == HoldKind.ceiling]
    total, most = sum(h.amount_paise for h in exact), sum(h.amount_paise for h in ceiling)
    amount, words = doc.put("amount", money(total)), doc.put("amount_words", rupees_words(total))
    if ceiling:
        doc.put("up_to_amount", money(most))
    doc.put("rule", RULE_WORDS[c.rule][0] if c.rule else "not recommended yet")
    doc.put("accounts", ", ".join(c.account(h.entity_id) for h in holds))
    district = esc(c.meta.district) if c.meta is not None else doc.fill("district")
    sought = ((f"{amount}" + (f" and of up to {esc(money(most))} more" if ceiling else "")) if exact
              else f"up to {esc(money(most))}")
    still = (f"The statements show that {amount} ({words}) of it is still there." if exact else
             "Their statements are awaited, so the amount still in them is not known.")
    up_to = ""
    if ceiling:
        up_to = ("<p>The statements of the accounts below are awaited; the attachment sought there is up to the "
                 "amount shown.</p>" + _awaited(doc, c, ceiling, "Attach up to"))
    body = (_letter_head(doc, c, [f"The {doc.fill('court of the Magistrate having jurisdiction')}", district],
                         f"Application under {doc.v('section 107 BNSS')} for the attachment of {sought}",
                         _fir(doc, c))
            + "<p>Sir/Madam,</p>"
            + f"<p>In the case referred to above, the investigation traced the victims' money to the accounts below. "
              f"{still}</p>"
            + (_seized_table(doc, c, exact, with_notice=False) if exact else "") + up_to
            + (_shares(doc, c, exact) if exact else "")
            + f"<p>The applicant requests an order under {doc.v('section 107 BNSS')} attaching the amounts above in "
              "the accounts named, and directing the banks to hold them until further orders.</p>"
            + f"<p>Approval for this application: {doc.fill(SP_CP)} "
              f"({doc.v('section 107(1) BNSS: approval of the SP or CP')}).</p>"
            + _signature(doc, c)
            + _payments_section(doc, c, holds) + _working(c, holds) + _behaviour(doc, c, holds) + _approvals(c, holds))
    title = ("Application to the Magistrate under s.107 BNSS: attachment of "
             + ((money(total) + (f" and up to {money(most)} more" if ceiling else "")) if exact
                else f"up to {money(most)}"))
    return _paper(c, doc, "s107_application", PaperType.s107_application, title, body, holds, reasons)


_DAMAGED: dict[str, bool] = {}            # sha256 -> the table in those bytes could not be opened


def _damaged(e) -> bool:
    """A table file whose bytes do not open (a damaged workbook): read again from the case copy, cached by hash."""
    if Path(e.file).suffix.lower() not in tables.TABLE_SUFFIXES:
        return False
    if e.sha256 not in _DAMAGED:
        try:
            tables.load_bytes(Path(e.stored_path).read_bytes(), Path(e.file).suffix)
            _DAMAGED[e.sha256] = False
        except tables.TooLarge:
            return False
        except OSError:
            return False                                       # a missing copy: HASH_CHANGED says so
        except Exception:  # noqa: BLE001 - any failure to open the bytes is what "damaged" means here
            _DAMAGED[e.sha256] = True
    return _DAMAGED[e.sha256]


def _file_state(c: _Case, e, checks: dict[str, set], changed: set[str]) -> tuple[str, str]:
    """(kind, status) of one file in the register, from the officer's decisions and the checks on it."""
    codes = checks.get(e.evidence_id, set())
    unsure = e.kind == EvidenceKind.other and e.kind_by != KindBy.officer and bool(
        codes & {CheckCode.FILE_KIND_UNSURE, CheckCode.PASSWORD_PENDING})
    kind = "Not known" if unsure else KIND_WORDS.get(e.kind, "Not sorted yet")
    d = c.latest.get((DecisionTargetType.evidence_kind.value, e.evidence_id))
    if d is not None and d.action == DecisionAction.reject:
        return kind, f"Taken out of the case by {d.decided_by} at {fmt_when(d.decided_at)}: {d.note}"
    if e.evidence_id in changed:
        return kind, "The case copy no longer matches this hash (see the checks)"
    if e.status == EvidenceStatus.password_pending or CheckCode.PASSWORD_PENDING in codes:
        return kind, "Locked (password), not read"
    if e.status == EvidenceStatus.unreadable:
        return kind, "Could not be read"
    if e.size_bytes == 0:
        return kind, "Empty, not read"
    if CheckCode.FILE_KIND_UNSURE in codes and _damaged(e):
        return kind, "Damaged, could not be opened"
    if unsure:
        return kind, "Kind not known, not read"
    return kind, "In use"


def _received_again(c: _Case) -> dict[str, list[str]]:
    """evidence id -> the other names its bytes were received under (DUPLICATE_FILE: intake keeps one copy)."""
    out: dict[str, list[str]] = {}
    files = {e.file for e in c.evidence.values()}
    for k in c.store.all("checks"):
        if k.code != CheckCode.DUPLICATE_FILE:
            continue
        first = (k.expected or {}).get("evidence_id") or (k.sources[0].evidence_id if k.sources else None)
        name = (k.observed or {}).get("file")
        if first in c.evidence and name and name not in files and name not in out.get(first, []):
            out.setdefault(first, []).append(name)             # the same file read again is not a second copy
    return {eid: sorted(names) for eid, names in out.items()}


def _register(c: _Case, reasons) -> Paper:
    doc = _Doc()
    checks: dict[str, set] = {}
    for k in c.store.all("checks"):
        for s in k.sources:
            checks.setdefault(s.evidence_id, set()).add(k.code)
    changed = {eid for eid, codes in checks.items() if CheckCode.HASH_CHANGED in codes}
    again = _received_again(c)
    rows = []

    def row(ref: str, file: str, kind: str, e, added: str, state: str) -> None:
        rows.append(f"<tbody class=file><tr><td>{len(rows) + 1}</td><td>{esc(ref)}</td><td>{esc(file)}</td>"
                    f"<td>{esc(kind)}</td><td class=num>{esc(_grouped(e.size_bytes))}</td><td>{added}</td>"
                    f"<td>{esc(state)}</td></tr>"
                    f'<tr><td></td><td colspan=6>SHA-256 <span class="hash">{esc(e.sha256)}</span></td></tr></tbody>')

    for e in c.evidence.values():
        kind, state = _file_state(c, e, checks, changed)
        row(e.evidence_id, e.file, kind, e,
            f'<span class="nowrap">{esc(fmt_date(e.added_at))}</span> {esc(fmt_hm(e.added_at))}', state)
        for name in again.get(e.evidence_id, []):
            row("", name, kind, e, "Not copied", f"Same bytes as {e.evidence_id}, not used twice")
    register = ('<table class="small"><thead><tr><th>#</th><th>Ref</th><th>File</th><th>Kind</th>'
                '<th class=num>Size (bytes)</th><th>Added at</th><th>Status</th></tr></thead>'
                + "".join(rows) + "</table>")
    doc.put("files", str(len(rows)))
    doc.put("algorithm", "SHA-256")
    part_a = [["Name, designation and address of the person giving Part A", doc.fill("name, designation, address")],
              ["Device or system the files were taken from (computer, mobile phone, server, cloud, other)",
               doc.fill("device or system")],
              ["Make, model, serial number or IMEI", doc.fill("make, model, serial number or IMEI")],
              ["Owned, maintained or managed by", doc.fill("owner or manager of the device")],
              ["Hash value of each file", "As listed above, SHA-256"],
              ["Date, time and place", doc.fill("date, time and place")],
              ["Signature", doc.fill("signature")]]
    body = (f"<h1>Evidence register and hash list</h1><p>{_fir(doc, c)}.</p>"
            "<p>The files below were received in this case and copied into it at the times shown. The SHA-256 hash "
              "of each copy was taken when it was added; the app hashes every copy again before it works out the "
              "trail, and a copy that no longer matches is reported as a serious check. A file taken out of the "
              "case stays listed with the reason."
            + (" A file received twice with the same bytes is copied once; the second copy is listed under the "
               "first, with the same hash." if again else "") + "</p>"
             f"<p>Received from: {doc.fill('who handed over each file, when and how')}</p>"
            + register
            + "<p>Hash algorithm: SHA-256.</p>"
            + f"<h2>For Part A of the certificate under {doc.v('section 63(4) BSA')}</h2>"
            + f"<p>The certificate in the {doc.v('Schedule of the BSA')} asks for the hash value of each record. "
              f"{doc.v('Part A is filled by the party who produces the records; Part B by the expert')}. This list "
              "gives the hash values only: the device details, the declaration and the signatures stay with the "
              "party and the expert.</p>"
            + _table(["Part A detail", "Entry"], part_a)
            + f"<p>Enclose this hash list with the certificate {doc.v('as a hash report')}.</p>"
            + "<h2>What the hash shows</h2><p>A matching SHA-256 hash shows that the copy is the same file as when "
              "it was added to the case. It does not show that the record is genuine, who made it, or that what it "
              "says is true.</p>"
            + _signature(doc, c))
    return _paper(c, doc, "s63_part_a", PaperType.s63_part_a, "Evidence register and hash list (s.63 BSA, Part A)",
                  body, [], reasons)


# ---------------------------------------------------------------- what may be issued

def _is(n: int) -> str:
    return "is" if n == 1 else "are"


def _open(store, extra=()) -> tuple[list[str], list[str]]:
    """(reasons, counts): why the papers may not be issued yet in full, for the app and the log; and the same
    matters counted in a few words, for the banner on a paper (which may reach a bank, so it names nothing)."""
    reasons, counts = [], []
    serious = list({(k.code, k.message): k for k in store.all("checks")       # one check kept under two rules is one
                    if k.severity == Severity.serious}.values())
    if serious:
        said = f"{plural(len(serious), 'serious check')} {_is(len(serious))} open"
        shown = "; ".join(k.message.rstrip(". ") for k in serious[:3]) + ("; and more" if len(serious) > 3 else "")
        reasons.append(f"{said}: {shown}")
        counts.append(said)
    left = review.status(store).open
    if left:
        reasons.append(f"{plural(left, 'reading')} not yet checked by the officer")
        counts.append(f"{plural(left, 'reading')} {_is(left)} not yet checked by the officer")
    undecided = [p for p in approve.victim_payments(store) if p.state in ("proposed", "changed")]
    if undecided:
        reasons.append(f"{plural(len(undecided), 'victim payment')} not yet confirmed or withdrawn")
        counts.append(f"{plural(len(undecided), 'victim payment')} {_is(len(undecided))} not yet confirmed or "
                      "withdrawn")
    stale = [h for h in approve.hold_candidates(store) if h.status == HoldCandidateStatus.stale]
    for h in stale:
        why = (h.stale_reason or "").rstrip(". ")
        reasons.append(f"the approval of the hold on {h.entity_id} went stale ({why}); it is left out of these "
                       "papers until it is approved again")
    if stale:
        counts.append(f"{plural(len(stale), 'hold')} {_is(len(stale))} to be approved again")
    more = [str(x).rstrip(". ") for x in extra]
    return reasons + more, counts + more


def provisional_reasons(store, extra=()) -> list[str]:
    """Why the papers may not be issued yet, in words; [] when nothing stands in the way. extra: reasons the
    caller knows of (the app adds files added but not read yet)."""
    return _open(store, extra)[0]


def compose(store, meta: CaseMeta | None = None, extra=()) -> list[Paper]:
    """The papers for the case as it stands, from the approved holds that are not stale."""
    c = _Case(store, meta if meta is not None else store.get("case_meta", store.case_id))
    reasons = _open(store, extra)
    holds = approve.approved_holds(store)
    exact = [h for h in holds if h.hold_kind == HoldKind.exact]
    ceiling = [h for h in holds if h.hold_kind == HoldKind.ceiling]
    s107 = c.meta is not None and c.meta.legal_basis == LegalBasis.s107_attachment
    papers = [] if s107 else [_s106_notice(c, bank, group, reasons) for bank, group in c.by_bank(exact)]
    papers += [_next_bank_notice(c, bank, group, reasons, s107) for bank, group in c.by_bank(ceiling)]
    release = {h.hc_id: (h, b) for h, b in _releasable(store, holds)}    # the bank holds more: release it
    to_release = [(bank, [release[h.hc_id] for h in group]) for bank, group in
                  c.by_bank([h for h in holds if h.hc_id in release])]        # the most to release first
    to_release.sort(key=lambda g: -sum(b.bank_holds_paise - h.amount_paise for h, b in g[1]))
    papers += [_release_request(c, bank, pairs, reasons) for bank, pairs in to_release]
    if holds:
        papers.append(_s107_application(c, holds, reasons) if s107 else _seizure_report(c, holds, reasons))
    papers.append(_register(c, reasons))
    return papers


# ---------------------------------------------------------------- saving

def _papers_folder(store) -> Path:
    """<case workspace>/papers, made when missing; refused when it is a link or junction that leads elsewhere."""
    folder = store.workspace / "papers"
    folder.mkdir(parents=True, exist_ok=True)
    if folder.is_symlink() or folder.is_junction() or folder.resolve() != store.workspace.resolve() / "papers":
        raise ValueError(f"the case's papers folder ({folder}) leads outside the case folder; nothing was saved")
    return folder


def save(store, by: str, meta: CaseMeta | None = None, extra=()) -> list[Draft]:
    """Write each paper as it is composed now to <workspace>/papers/DRnnn-mm_<key>.html (never over an earlier
    file), keep one Draft record per paper (the earlier set is replaced) and log the save with each file's sha256.
    All or nothing: when any step fails, the files written so far are removed and the earlier records stay."""
    by = officer(by)
    meta = meta if meta is not None else store.get("case_meta", store.case_id)
    papers = compose(store, meta, extra)
    folder = _papers_folder(store)
    n = sum(e.action == "draft_papers" for e in log.read(store.case_id, store.runs_dir)) + 1
    while any(folder.glob(f"DR{n:03d}-*")):
        n += 1
    revision = store.revision()
    basis = meta.legal_basis if meta is not None else LegalBasis.s106_seizure
    previous = store.all("drafts")
    drafts, files, written = [], [], []
    try:
        for i, p in enumerate(papers, 1):
            draft_id = f"DR{n:03d}-{i:02d}"
            path = folder / f"{draft_id}_{p.key}.html"
            data = p.html.encode("utf-8")
            with open(path, "xb") as f:
                written.append(path)
                f.write(data)
            drafts.append(Draft(draft_id=draft_id, case_id=store.case_id, revision=revision,
                                paper_type=p.paper_type, legal_basis=basis, language="en",
                                from_approved=p.from_approved, filled=p.filled, gaps=p.gaps,
                                verify_marks=p.verify_marks,
                                status=DraftStatus.provisional if p.provisional else DraftStatus.draft,
                                body_path=path.relative_to(store.runs_dir).as_posix()))
            files.append((draft_id, hashlib.sha256(data).hexdigest()))
        store.replace("drafts", [(d.draft_id, d) for d in drafts])
        reasons = papers[0].provisional if papers else []
        try:
            log.record(store.case_id, revision, "papers", "draft_papers",
                       f"{by} saved {plural(len(papers), 'paper')}: " + "; ".join(p.title for p in papers) + "."
                       + (" They are provisional: " + "; ".join(reasons) + "." if reasons else ""),
                       counts=(len(papers), len(papers), 0, 0), files=files, warnings=reasons, actor=Actor.officer,
                       runs_dir=store.runs_dir)
        except BaseException:
            store.replace("drafts", [(d.draft_id, d) for d in previous])
            raise
    except BaseException:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    return drafts


def outdated(store, meta: CaseMeta | None = None, extra=(), papers: list[Paper] | None = None) -> bool | None:
    """None when no paper was saved; True when the papers composed now differ from the files saved (a new
    approval, a changed figure, a check opened or closed, a saved file changed or missing); False otherwise.
    papers: the papers already composed for this state of the case (saves composing them twice)."""
    saved = store.all("drafts")
    if not saved:
        return None
    now = papers if papers is not None else compose(store, meta, extra)
    if [p.paper_type for p in now] != [d.paper_type for d in saved]:
        return True
    folder = (store.workspace / "papers").resolve()
    for p, d in zip(now, saved, strict=True):
        path = store.runs_dir / d.body_path
        try:
            if path.resolve().parent != folder or path.read_bytes() != p.html.encode("utf-8"):
                return True
        except OSError:
            return True
    return False
