"""Trail: one canonical transfer per payment, the accounts with their party class and layer, the victims and the
proposed seeds, from the rows of the statements and trail reports.

    trail.run(observations, db) -> (entities, transfers, checks)        (victims are stored as well)

Backbone (D-17): every "Money Transfer to" row of the trail report is an edge and keeps its printed layer
(layer_source report); withdrawal rows are exits; hold rows are bank-reported holds (kept as rows, never money
moving); Other / Wrong / Old / below-Rs 500 rows are kept and counted. Statements attach to the edges and add
what only they show: the holder's own money, other credits, and onward payments the report does not list
(not_in_report, NOT_IN_REPORT; the split drafts the next-bank notice).
Which source wins: layer from the report; time, amount and balance from the statement (the sender's statement
first); every disagreement is a check that shows both.
Joins (D-18): same UTR and exact amount. Cash-outs (no UTR): same account, kind and amount within 24 hours.
Two candidates: abstain (AMBIGUOUS_MATCH): the bank's own rows stand and the report row is not joined. Times
more than 24 hours apart: TIME_GAP (the statement's time is kept).
Victims: one per complaint (acknowledgement number), in case_meta order (V1, V2, ...). The complainant's payment
is proposed as the seed (SEED_PROPOSED) and counts only once the officer confirms it (Decision target seed,
action confirm_seed). Missing or wrong UTR: exact amount from the victim's account within 10 minutes of the
complaint's time; one match is proposed, several abstain.
Victims named by the officer (approve.name_victim_payment): when no complaint or trail report names a victim (a
statement alone), the officer's confirmed payment carries a stand-in acknowledgement number; each such number is a
victim after the listed ones, labelled as the officer wrote, and the payment's sender is the victim's account.
Transfer ids stay the same when the case is read again: "T" + UTR for payments, content-based for cash-outs.
"""

import re
from dataclasses import dataclass
from datetime import timedelta
from time import perf_counter

from sakshya_trail import log
from sakshya_trail.approve import NAMED_VICTIM
from sakshya_trail.common import make_check, plural
from sakshya_trail.contracts import (
    CaseMeta,
    Category,
    Check,
    CheckCode,
    CheckStage,
    DecisionAction,
    Direction,
    Entity,
    ExitType,
    LayerSource,
    Observation,
    ObservationKind,
    PartyClass,
    ReportRowKind,
    RowClass,
    SeenIn,
    Severity,
    Statement,
    TrailReportMatch,
    Transfer,
    TxnStatus,
    TxnType,
    Victim,
)
from sakshya_trail.fmt import fmt_date, fmt_rs, fmt_when
from sakshya_trail.read import EXIT_OF_KIND, TXN_OF_EXIT, is_masked

DAY = timedelta(hours=24)
SEED_WINDOW = timedelta(minutes=10)
_INTEREST = re.compile(r"\bINT\b|\bINTEREST\b", re.I)
_FULL_ACCT = re.compile(r"[0-9]{9,18}")
_CLASS_RANK = {PartyClass.victim: 0, PartyClass.cashout_point: 1, PartyClass.mule: 2, PartyClass.genuine: 3}
_CASH_WORDS = {ExitType.atm: "ATM cash", ExitType.aeps: "AePS cash", ExitType.pos: "a POS payment",
               ExitType.cheque: "a cheque", ExitType.crypto: "a crypto exchange payment",
               ExitType.bank_charge: "a bank charge"}


def _payer(o: Observation) -> str | None:
    return o.claim_payer_acct or o.claim_payer_upi


def _payee(o: Observation) -> str | None:
    return o.counterparty_acct or o.counterparty_upi


def _kept_kind(o: Observation) -> bool:
    """A trail-report row that moves no money (hold, other, wrong, old): kept even without an amount."""
    k = o.report_row_kind
    return k is not None and k != ReportRowKind.money_transfer_to and k not in EXIT_OF_KIND


def _date_only(o: Observation) -> bool:
    return o.raw.get("ts_precision") == "date"


def _far(a: Observation, b: Observation) -> bool:
    """More than 24 hours apart (dates only: more than one day apart)."""
    if _date_only(a) or _date_only(b):
        return abs((a.ts.date() - b.ts.date()).days) > 1
    return abs(a.ts - b.ts) > DAY


def _ukey(utr: str) -> str:
    return utr.strip().upper()


def _when(o: Observation) -> str:
    """'at 10:00 on 14 Nov 2026', or 'on 14 Nov 2026' when the document gives only the date."""
    return f"on {fmt_date(o.ts)}" if _date_only(o) else f"at {fmt_when(o.ts)}"


def _other_accounts(a: str | None, b: str | None) -> bool:
    """Two full account numbers that differ (masked numbers, UPI ids and names are not compared)."""
    return bool(a and b and _FULL_ACCT.fullmatch(a) and _FULL_ACCT.fullmatch(b) and a != b)


@dataclass
class _Event:
    """One payment or cash-out printed in the trail report; the same row printed in several reports is one event."""
    rows: list[Observation]

    def __post_init__(self) -> None:
        self.rows.sort(key=lambda o: (o.ts, o.source.file, o.source.sheet or "", o.source.row or 0))

    @property
    def first(self) -> Observation:
        return self.rows[0]

    @property
    def kind(self) -> ReportRowKind:
        return self.first.report_row_kind

    @property
    def payer(self) -> str | None:
        return _payer(self.first)

    @property
    def payee(self) -> str | None:
        return _payee(self.first)

    @property
    def amount(self) -> int:
        return self.first.amount_paise

    @property
    def layer(self) -> int | None:
        layers = [o.report_layer for o in self.rows if o.report_layer is not None]
        return min(layers) if layers else None

    @property
    def disputed(self) -> int | None:
        values = [o.report_disputed_paise for o in self.rows if o.report_disputed_paise is not None]
        return max(values) if values else None

    @property
    def place(self) -> str | None:
        for o in self.rows:
            text = o.raw.get("atm_id_place") or o.raw.get("atm_id") or o.raw.get("place")
            if text:
                return text
        return None


def _per_report(rows: list[Observation]) -> list[_Event]:
    """Equal rows: the i-th row of each report is the same event; a report printing more of them adds events."""
    per_report: dict[str, list[Observation]] = {}
    for o in rows:
        per_report.setdefault(o.source.evidence_id, []).append(o)
    events: list[list[Observation]] = [[] for _ in range(max(len(x) for x in per_report.values()))]
    for same in per_report.values():
        for i, o in enumerate(same):
            events[i].append(o)
    return [_Event(x) for x in events]


class _Trail:
    def __init__(self, case_id: str, revision: int, observations, meta: CaseMeta | None, decisions: dict,
                 statements: list[Statement]):
        self.case_id, self.revision, self.meta = case_id, revision, meta
        self.decisions = decisions
        self.statements = statements
        obs = [o for o in observations if o.ts is not None and (o.amount_paise is not None or _kept_kind(o))]
        self.checks: list[Check] = []
        self.twin: dict[str, str] = {}
        self.stmt_rows = self._drop_overlap([o for o in obs if o.kind == ObservationKind.statement
                                             and o.statement_owner])
        report = [o for o in obs if o.kind == ObservationKind.trail_report]
        self.victim_rows = [o for o in report if o.report_row_kind is None]
        self.action_rows = [o for o in report if o.report_row_kind is not None]
        self.has_report = bool(report)
        self.tx: list[dict] = []
        self.ids: set[str] = set()
        self.kept_rows: list[Observation] = []
        self.case_accounts: set[str] = set()
        self.stmt_conflicts: dict[str, tuple[Observation, Observation]] = {}
        self.unsure: set[str] = set()
        self.cash_places: dict[str, str] = {}
        self.stmt_utrs: set[str] = set()
        self.report_utrs: set[str] = set()
        self.named_labels: dict[str, str] = {}          # ack -> label of a victim the officer named (no complaint)
        self.victim_labels: dict[str, str | None] = {}  # victim account -> that label

    # ------------------------------------------------------------ helpers

    def _drop_overlap(self, rows: list[Observation]) -> list[Observation]:
        """A posting printed in two statements of one account (a statement added twice, or periods that overlap)
        is one row: same date and time, direction, amount, reference, balance and other party. Each statement
        keeps its own repeats (two equal rows in one statement stay two); STATEMENT_OVERLAP names both files."""
        groups: dict[tuple, dict[str, list[Observation]]] = {}
        for o in rows:
            key = (o.statement_owner, o.direction, o.amount_paise, o.ts, _ukey(o.utr) if o.utr else None,
                   o.balance_after_paise, o.counterparty_raw, o.counterparty_acct, o.counterparty_upi, o.exit_type)
            groups.setdefault(key, {}).setdefault(o.statement_id or o.obs_id, []).append(o)
        keep: set[str] = set()
        pairs: dict[tuple[str, str], list[Observation]] = {}
        for per_statement in groups.values():
            kept: list[Observation] = []
            for same in per_statement.values():
                for i, o in enumerate(same):
                    if i < len(kept):
                        self.twin[o.obs_id] = kept[i].obs_id
                        pairs.setdefault((kept[i].statement_id, o.statement_id), []).append(o)
                kept.extend(same[len(kept):])
            keep.update(o.obs_id for o in kept)
        first_row = {o.statement_id: o for o in reversed(rows)}
        for (sid_kept, sid_dropped), dropped in pairs.items():
            a, b = first_row[sid_kept], first_row[sid_dropped]
            self._check(CheckCode.STATEMENT_OVERLAP, Severity.warn,
                        f"{a.statement_owner}: {plural(len(dropped), 'row')} of {b.source.file} are already in "
                        f"{a.source.file} (same time, amount, reference and balance); each is counted once.",
                        "the same statement added twice, or two statements whose periods overlap",
                        "Nothing to do if the files are two copies; otherwise check the rows.",
                        obs_ids=[o.obs_id for o in dropped] + [self.twin[o.obs_id] for o in dropped],
                        entity_ids=[a.statement_owner], sources=[a.source, b.source])
        return [o for o in rows if o.obs_id in keep]

    def _check(self, code, severity, message, likely_cause, what_to_do, **kw) -> None:
        n = len(self.checks) + 1
        self.checks.append(make_check(f"trail-{n:03d}", self.case_id, self.revision, CheckStage.trail, code, severity,
                                      message, likely_cause, what_to_do, **kw))

    def _new_id(self, base: str) -> str:
        tid, n = base, 1
        while tid in self.ids:
            n += 1
            tid = f"{base}-{n}"
        self.ids.add(tid)
        return tid

    def _covered(self, acct: str | None, o: Observation) -> bool:
        return any(s.owner_acct == acct and s.period_start <= o.ts.date() <= s.period_end for s in self.statements)

    def _add(self, *, base, utr, frm, to, amount, chosen, rows, txn_type, exit_type, status, layer, row_kind,
             disputed, match, seen) -> dict:
        entry = {"tid": self._new_id(base), "utr": utr, "from": frm, "to": to, "amount": amount, "ts": chosen.ts,
                 "ts_ref": chosen.ts_ref, "row": chosen.row_index or chosen.source.row or 0,
                 "txn_type": txn_type or TxnType.OTHER, "exit_type": exit_type, "status": status,
                 "obs": list(dict.fromkeys(o.obs_id for o in rows)), "sources": [o.source for o in rows],
                 "layer": layer, "layer_source": LayerSource.report if layer is not None else None,
                 "row_kind": row_kind, "disputed": disputed, "match": match, "seen": seen, "rows": rows}
        self.tx.append(entry)
        return entry

    def _party(self, eid: str | None) -> str:
        """An account in the officer's words: its number or UPI ID; a cash-out by its kind and place; a row that
        names no other party in words. Never an internal id such as 'atm:CNRB0712' or 'unknown:E12:r9' (app check
        2, 22 Dec)."""
        if not eid:
            return "an account not named"
        if eid.startswith("unknown:"):
            return "an account the row does not name"
        kind = next((x for x in ExitType if eid.startswith(f"{x.value}:")), None)
        if kind is None:
            return eid
        place = self.cash_places.get(eid) or ""
        return _CASH_WORDS[kind] + ("" if not place or place.startswith(f"{kind.value} of ") else f" at {place}")

    def _where(self, e: dict) -> str:
        """Rs 6,000 taken out of 999200000602 as ATM cash at CNRB0712 / Dehradun (12:10 on 9 Dec 2026); Rs 15,000
        from 999200000601 to 999200000699 at 10:05 on 9 Dec 2026."""
        if e["exit_type"] is not None:
            return (f"{fmt_rs(e['amount'])} taken out of {self._party(e['from'])} as {self._party(e['to'])} "
                    f"({fmt_when(e['ts'])})")
        return f"{fmt_rs(e['amount'])} from {self._party(e['from'])} to {self._party(e['to'])} at {fmt_when(e['ts'])}"

    def _named(self, e: dict) -> str:
        """A payment as the officer knows it: by its UTR, else by what it was."""
        return f"UTR {e['utr']} ({self._where(e)})" if e["utr"] else self._where(e)

    @staticmethod
    def _utr(e: dict) -> str:
        return f" (UTR {e['utr']})" if e["utr"] else ""

    def _report_only_checks(self, e: dict, payer: str | None, payee: str | None) -> None:
        first = next(o for o in e["rows"] if o.kind == ObservationKind.trail_report)
        covering = [a for a in (payer, payee) if a and self._covered(a, first)]
        known = [a for a in (payee, payer) if a and not a.startswith("unknown:")]
        if covering:
            self._check(CheckCode.SOURCES_DISAGREE, Severity.warn,
                        f"The trail report shows {self._where(e)}{self._utr(e)}, but the statement of "
                        f"{' and '.join(covering)} covers that day and has no such row.",
                        "a row missed while reading, a statement of the wrong period, or a report error",
                        "Compare the report row with the statement; the statement shows what the bank booked.",
                        obs_ids=e["obs"], transfer_ids=[e["tid"]], entity_ids=covering, sources=e["sources"])
        else:
            self._check(CheckCode.REPORT_ROW_NO_STATEMENT, Severity.warn,
                        f"The trail report shows {self._where(e)}{self._utr(e)}, but no statement in the case shows "
                        "it yet; what happens to the money after it is only a ceiling.",
                        "the statement of this account has not been received or added",
                        f"Ask the bank of {known[0]} for the statement and add it to the case." if known else
                        "The report row names no account: find it in the bank's reply, then add its statement.",
                        obs_ids=e["obs"], transfer_ids=[e["tid"]], entity_ids=[a for a in (payer, payee) if a],
                        sources=e["sources"])

    # ------------------------------------------------------------ report events

    def _events(self) -> None:
        """Report rows to events. A payment with a UTR is one event however often it is printed. Rows without a
        UTR (payments and cash-outs) that look the same: the same row in several complaints' reports is one event,
        but equal rows within one report stay separate events (a report never prints one row twice)."""
        money: dict[tuple, list[Observation]] = {}
        exits: dict[tuple, list[Observation]] = {}
        for o in self.action_rows:
            if o.report_row_kind == ReportRowKind.money_transfer_to:
                key = ((_ukey(o.utr), o.amount_paise, _payer(o), _payee(o)) if o.utr else
                       (None, o.amount_paise, _payer(o), _payee(o), o.ts))
                money.setdefault(key, []).append(o)
            elif o.report_row_kind in EXIT_OF_KIND:
                key = (_payer(o), o.report_row_kind, o.amount_paise, o.ts, (o.raw.get("atm_id_place") or "").upper())
                exits.setdefault(key, []).append(o)
            else:
                self.kept_rows.append(o)
        self.money_events = [ev for key, rows in money.items()
                             for ev in ([_Event(rows)] if key[0] is not None else _per_report(rows))]
        self.exit_events = [ev for rows in exits.values() for ev in _per_report(rows)]
        self.case_accounts = ({o.statement_owner for o in self.stmt_rows}
                              | {a for ev in self.money_events for a in (ev.payer, ev.payee) if a}
                              | {ev.payer for ev in self.exit_events if ev.payer}
                              | {_payer(o) for o in [*self.victim_rows, *self.kept_rows] if _payer(o)})

    # ------------------------------------------------------------ payments with a UTR

    def _payments(self) -> None:
        groups: dict[tuple, dict[str, list]] = {}

        def group(key):
            return groups.setdefault(key, {"debit": [], "credit": [], "money": [], "victim": []})

        for o in self.stmt_rows:
            # the credit that gives back a reversed debit is the same payment coming back to the same account, not
            # the receiver's side of it: joining the two made one account pay itself (4_messy_files, first built as
            # D3_MESSY). The debit stays.
            if o.reversal_pair_id and o.direction == Direction.credit:
                continue
            if o.exit_type is None and o.utr:
                group((_ukey(o.utr), o.amount_paise))[o.direction.value].append(o)
        no_utr = []
        for ev in self.money_events:
            if ev.first.utr:
                group((_ukey(ev.first.utr), ev.amount))["money"].append(ev)
            else:
                no_utr.append(ev)
        for o in self.victim_rows:
            if o.utr:
                group((_ukey(o.utr), o.amount_paise))["victim"].append(o)
        by_utr: dict[str, list[tuple]] = {}
        for k in groups:
            by_utr.setdefault(k[0], []).append(k)
        for utr, keys in by_utr.items():                  # the sender and the receiver booked different amounts
            ds = [(k, o) for k in keys for o in groups[k]["debit"]]
            cs = [(k, o) for k in keys for o in groups[k]["credit"]]
            if len(ds) == 1 and len(cs) == 1 and ds[0][0] != cs[0][0]:
                (dk, d), (ck, c) = ds[0], cs[0]
                groups[ck]["credit"].remove(c)
                groups[dk]["credit"].append(c)            # joined at the sender's amount (D-17)
                self.stmt_conflicts[utr] = (d, c)
        self.stmt_utrs = {k[0] for k, g in groups.items() if g["debit"] or g["credit"]}
        self.report_utrs = {k[0] for k, g in groups.items() if g["money"]}
        for key in sorted(groups, key=lambda k: (not (groups[k]["debit"] or groups[k]["credit"]), k)):
            self._payment(key, groups[key])
        for ev in no_utr:
            self._payment((None, ev.amount), {"debit": [], "credit": [], "money": [ev], "victim": []})

    def _payment(self, key, g) -> None:
        utr, amount = key
        debits, credits, money, victim = g["debit"], g["credit"], g["money"], g["victim"]
        if not (debits or credits or money):
            return                                         # a complaint row alone: handled with the seeds
        report_rows = [r for ev in money for r in ev.rows] + victim
        if len(debits) > 1 or len(credits) > 1 or len(money) > 1:
            rows = [*debits, *credits, *report_rows]
            stand = debits or credits                      # the sender's rows first (D-17), else the receiver's
            left = [o for o in (*debits, *credits) if o not in stand]
            self.unsure.update(o.obs_id for o in rows)
            text = (f"UTR {utr} ({fmt_rs(amount)}): {len(debits)} statement debit(s), {len(credits)} credit(s) and "
                    f"{len(money)} different trail-report row(s) fit one payment; they are not joined. ")
            if stand:
                text += (f"The {'debits' if debits else 'credits'} are kept as the bank booked them"
                         + (f"; the {len(left)} credit(s) in "
                            f"{', '.join(dict.fromkeys(o.statement_owner for o in left))} are not used until the "
                            "officer decides." if left else "."))
            else:
                text += "No payment is made from them until the officer decides."
            self._check(CheckCode.AMBIGUOUS_MATCH, Severity.serious if (left or not stand) else Severity.warn,
                        text, "a row printed twice, a reversal, or two payments with one reference",
                        "Open the rows and say which of them are the same payment.",
                        obs_ids=[o.obs_id for o in rows], sources=[o.source for o in rows])
            for o in stand:
                self._statement_only(o, TrailReportMatch.mismatch, flag=False)
            return
        if not (debits or credits) and utr in self.stmt_utrs:
            self._amount_mismatch(utr, report_rows, money)
            return
        d = debits[0] if debits else None
        c = credits[0] if credits else None
        m = money[0] if money else None
        v = victim[0] if victim else None
        if d and c and self._parties_disagree(utr, d, c, report_rows):
            return
        booked = d.statement_owner if d else (m.payer if m else (_payee(c) if c else None))
        if v and _other_accounts(_payer(v), booked):
            self._check(CheckCode.ACCOUNT_MISMATCH, Severity.warn,
                        f"UTR {utr}: the complaint ({v.raw.get('acknowledgement_no') or 'no acknowledgement'}) says "
                        f"it was paid from {_payer(v)}; the bank's record shows {booked}. The complaint is not joined "
                        "to this payment; the complainant's payment is looked for by amount and time.",
                        "a wrong UTR in the complaint, or another person's payment",
                        "Check the UTR with the complainant.", obs_ids=[o.obs_id for o in victim],
                        sources=[o.source for o in victim])
            victim, v = [], None
            report_rows = [r for ev in money for r in ev.rows]
            if not (debits or credits or money):
                return
        frm = d.statement_owner if d else (m.payer if m else (_payee(c) if c and _payee(c) else
                                                              (_payer(v) if v else None)))
        to = c.statement_owner if c else (m.payee if m else _payee(d))
        mismatch = False
        for side, stmt, printed in (("sender", d, m.payer if m else None), ("receiver", c, m.payee if m else None)):
            if stmt and printed and printed != stmt.statement_owner:
                mismatch = True
                self._check(CheckCode.ACCOUNT_MISMATCH, Severity.warn,
                            f"UTR {utr}: the trail report names {printed} as the {side}, the statement is of "
                            f"{stmt.statement_owner}. The statement's account is used.",
                            "a typing error in the report, or the statement of another account",
                            "Check the account number in both documents.",
                            obs_ids=[stmt.obs_id, *(o.obs_id for o in m.rows)], sources=[stmt.source, m.first.source])
        chosen = d or c or m.first
        if not frm and not to:                             # a report row that prints neither account
            frm = f"unknown:{chosen.obs_id}:payer"
        frm = frm or f"unknown:{(c or d or chosen).obs_id}"
        to = to or f"unknown:{(d or c or chosen).obs_id}"
        rows = [*debits, *credits, *report_rows]
        in_report, in_stmt = bool(money or victim), bool(debits or credits)
        if in_report and in_stmt:
            match, seen = (TrailReportMatch.mismatch if mismatch else TrailReportMatch.matched), SeenIn.both
        elif in_report:
            match, seen = TrailReportMatch.no_statement, SeenIn.report_only
        else:
            match, seen = TrailReportMatch.not_in_report, SeenIn.statement_only
        stmt = d or c
        e = self._add(base=f"T{chosen.utr}" if utr else f"R-{chosen.obs_id}", utr=chosen.utr, frm=frm, to=to,
                      amount=amount, chosen=chosen, rows=rows, txn_type=stmt.txn_type if stmt else TxnType.OTHER,
                      exit_type=None, status=stmt.status if stmt else TxnStatus.ok,
                      layer=m.layer if m else None, row_kind=m.kind if m else None,
                      disputed=m.disputed if m else None, match=match, seen=seen)
        far = [o for o in rows if o is not chosen and _far(chosen, o)]
        if far:
            others = ", ".join(f"{fmt_when(o.ts)} ({o.source.file})" for o in far)
            self._check(CheckCode.TIME_GAP, Severity.warn,
                        f"{self._named(e)}: the times differ by more than 24 hours: {fmt_when(chosen.ts)} "
                        f"({chosen.source.file}) and {others}. "
                        + ("The statement's time is used." if chosen.kind == ObservationKind.statement
                           else "The earliest time is used."),
                        "a date typed wrongly in one document, or two different payments with one reference",
                        "Check the dates in both documents.",
                        expected={"ts": chosen.ts.isoformat()},
                        observed={"other_times": [o.ts.isoformat() for o in far]},
                        obs_ids=[chosen.obs_id, *(o.obs_id for o in far)], transfer_ids=[e["tid"]],
                        sources=[chosen.source, *(o.source for o in far)])
        if utr in self.stmt_conflicts and d and c:
            e["match"] = TrailReportMatch.mismatch
            self._check(CheckCode.AMOUNT_MISMATCH, Severity.warn,
                        f"UTR {utr}: the sender's statement ({d.statement_owner}) shows {fmt_rs(d.amount_paise)}, "
                        f"the receiver's ({c.statement_owner}) {fmt_rs(c.amount_paise)}. The sender's amount is used.",
                        "a part payment, a charge taken on the way, or a typing error",
                        "Check the amount in both statements.", expected={"amount_paise": d.amount_paise},
                        observed={"amount_paise": c.amount_paise}, obs_ids=[d.obs_id, c.obs_id],
                        transfer_ids=[e["tid"]], entity_ids=[d.statement_owner, c.statement_owner],
                        sources=[d.source, c.source])
        if m:
            self._report_rows_disagree(m, e)
        if seen == SeenIn.report_only:
            self._report_only_checks(e, frm, to)
        elif (seen == SeenIn.statement_only and utr not in self.report_utrs
              and (d is not None or frm in self.case_accounts)):
            self._not_in_report(e)                         # (in the report with another amount: AMOUNT_MISMATCH)

    def _parties_disagree(self, utr, d: Observation, c: Observation, report_rows) -> bool:
        """The debit names one receiver and the credit is in another account's statement (or names another
        sender): not joined; both rows stand as booked and the officer decides (serious)."""
        named = [(o, o.counterparty_acct, other.statement_owner) for o, other in ((d, c), (c, d))]
        wrong = [(o, a, b) for o, a, b in named if a and b and _FULL_ACCT.fullmatch(a) and _FULL_ACCT.fullmatch(b)
                 and a != b]
        if not wrong:
            return False
        rows = [d, c, *report_rows]
        self.unsure.update(o.obs_id for o in rows)
        said = "; ".join(f"{o.source.file} row {o.source.row} names {a}, not {b}" for o, a, b in wrong)
        self._check(CheckCode.ACCOUNT_MISMATCH, Severity.serious,
                    f"UTR {utr} ({fmt_rs(d.amount_paise)}): the debit in {d.statement_owner}'s statement and the "
                    f"credit in {c.statement_owner}'s statement name other parties ({said}). They are not joined; "
                    "each stays as its bank booked it until the officer decides.",
                    "a wrong UTR in one statement, or a narration read wrongly",
                    "Open both rows and say whether they are the same payment.",
                    obs_ids=[o.obs_id for o in rows],
                    entity_ids=list(dict.fromkeys([d.statement_owner, c.statement_owner, *(a for _, a, _ in wrong)])),
                    sources=[o.source for o in rows])
        self._statement_only(d, TrailReportMatch.mismatch, flag=False)
        self._statement_only(c, TrailReportMatch.mismatch, flag=False)
        return True

    def _report_rows_disagree(self, ev: _Event, e: dict) -> None:
        """One payment printed with another layer or disputed amount in two reports of the same complaint, or
        with another time in any two reports: shown (info). Layers and disputed amounts of different complaints'
        reports differ by design (each report counts layers from its own victim); the lowest layer is used."""
        by_ack: dict[str, list[Observation]] = {}
        for o in ev.rows:
            by_ack.setdefault(o.raw.get("acknowledgement_no") or "", []).append(o)
        parts = []
        for ack, rows in sorted(by_ack.items()):
            layers = sorted({o.report_layer for o in rows if o.report_layer is not None})
            disputed = sorted({o.report_disputed_paise for o in rows if o.report_disputed_paise is not None})
            of = f" in the reports of complaint {ack}" if ack else ""
            if len(layers) > 1:
                parts.append(f"layers {', '.join(map(str, layers))}{of} (layer {layers[0]} is used)")
            if len(disputed) > 1:
                parts.append(f"disputed amounts {', '.join(fmt_rs(x) for x in disputed)}{of} (the largest is kept)")
        times = sorted({o.ts for o in ev.rows})
        if len(times) > 1:
            parts.append(f"times {', '.join(fmt_when(x) for x in times)} (the earliest is used)")
        if parts:
            self._check(CheckCode.SOURCES_DISAGREE, Severity.info,
                        f"{self._named(e)}: the trail reports print this payment with different " + " and ".join(parts)
                        + ".", "the reports were made at different times or by different banks",
                        "Nothing to do unless the difference matters; every report row is kept as printed.",
                        obs_ids=[o.obs_id for o in ev.rows], transfer_ids=[e["tid"]],
                        sources=[o.source for o in ev.rows])

    def _statement_only(self, o: Observation, match=TrailReportMatch.not_in_report, flag: bool = True) -> None:
        if o.direction == Direction.debit:
            frm, to = o.statement_owner, _payee(o) or f"unknown:{o.obs_id}"
        else:
            frm, to = _payee(o) or f"unknown:{o.obs_id}", o.statement_owner
        e = self._add(base=f"T{o.utr}" if o.utr else f"S-{o.obs_id}", utr=o.utr, frm=frm, to=to,
                      amount=o.amount_paise, chosen=o, rows=[o], txn_type=o.txn_type, exit_type=None,
                      status=o.status, layer=None, row_kind=None, disputed=None, match=match,
                      seen=SeenIn.statement_only)
        if flag and (o.direction == Direction.debit or frm in self.case_accounts):
            self._not_in_report(e)

    def _not_in_report(self, e: dict) -> None:
        if not self.has_report or e["status"] != TxnStatus.ok:      # a failed or reversed row moved no money
            return
        to = self._party(e["to"])
        if any(s.owner_acct == e["to"] for s in self.statements):
            follow, todo = (f"The money is followed into the statement of {to}.",
                            "Check that the payment is part of the fraud.")
        else:
            follow, todo = (f"The money is followed; the bank of {to} gets a notice for what it may still hold.",
                            "Check the receiving account; send the notice if the money is part of the fraud.")
        self._check(CheckCode.NOT_IN_REPORT, Severity.warn,
                    f"{self._where(e)}{self._utr(e)} is in the statement but not in the trail report. {follow}",
                    "an onward payment the banks did not report, or the account holder's own payment", todo,
                    obs_ids=e["obs"], transfer_ids=[e["tid"]], entity_ids=[e["from"], e["to"]], sources=e["sources"])

    def _amount_mismatch(self, utr: str, report_rows: list[Observation], money: list[_Event]) -> None:
        same = [e for e in self.tx if e["utr"] and _ukey(e["utr"]) == utr]
        for e in same:
            e["match"] = TrailReportMatch.mismatch
        if len(same) == 1:                                 # the statement's amount wins; the report's row stays on it
            e = same[0]
            ev = money[0] if len(money) == 1 else None
            if ev is not None:
                if e["layer"] is None and ev.layer is not None:
                    e["layer"], e["layer_source"] = ev.layer, LayerSource.report
                e["row_kind"] = e["row_kind"] or ev.kind
                e["disputed"] = e["disputed"] if e["disputed"] is not None else ev.disputed
            new = [o for o in report_rows if o.obs_id not in e["obs"]]
            e["obs"] = list(dict.fromkeys([*e["obs"], *(o.obs_id for o in new)]))
            e["sources"] = [*e["sources"], *(o.source for o in new)]
            e["rows"] = [*e["rows"], *new]
            e["seen"] = SeenIn.both
        rows = [*report_rows, *(o for e in same for o in e["rows"])]
        self._check(CheckCode.AMOUNT_MISMATCH, Severity.warn,
                    f"UTR {utr}: the trail report prints {fmt_rs(report_rows[0].amount_paise)}, the statement "
                    f"{', '.join(fmt_rs(e['amount']) for e in same)}. The statement's amount is used.",
                    "a typing error in the report, or a part payment", "Check the amount in both documents.",
                    expected={"amount_paise": [e["amount"] for e in same]},
                    observed={"amount_paise": report_rows[0].amount_paise},
                    obs_ids=[o.obs_id for o in rows], transfer_ids=[e["tid"] for e in same],
                    sources=[o.source for o in rows])

    # ------------------------------------------------------------ cash-outs

    def _exits(self) -> None:
        sx = [o for o in self.stmt_rows if o.exit_type is not None]
        rx = self.exit_events

        def fits(ev: _Event, s: Observation) -> bool:
            return (s.statement_owner == ev.payer and s.exit_type == EXIT_OF_KIND[ev.kind]
                    and s.amount_paise == ev.amount and not _far(ev.first, s))

        by_event = [[s for s in sx if fits(ev, s)] for ev in rx]
        by_row = {s.obs_id: [i for i, ev in enumerate(rx) if fits(ev, s)] for s in sx}
        used: set[str] = set()
        told: set[frozenset] = set()
        for i, ev in enumerate(rx):
            cands = by_event[i]
            if len(cands) == 1 and len(by_row[cands[0].obs_id]) == 1:
                self._exit(ev, cands[0])
                used.add(cands[0].obs_id)
            elif cands:
                events = sorted({j for s in cands for j in by_row[s.obs_id]})
                rows = [*cands, *(r for j in events for r in rx[j].rows)]
                key = frozenset(o.obs_id for o in rows)
                if key not in told:
                    told.add(key)
                    self.unsure.update(key)
                    self._check(CheckCode.AMBIGUOUS_MATCH, Severity.warn,
                                f"{len(cands)} statement row(s) and {len(events)} trail-report row(s) fit one "
                                f"{EXIT_OF_KIND[ev.kind].value} cash-out of {fmt_rs(ev.amount)} from {ev.payer}; "
                                "they are not joined. The statement rows are kept as the bank booked them.",
                                "two cash-outs of the same amount close together", "Say which rows are the same.",
                                obs_ids=[o.obs_id for o in rows], sources=[o.source for o in rows])
            else:
                self._exit(ev, None)
        for s in sx:
            if s.obs_id not in used:
                self._exit(None, s)

    def _exit(self, ev: _Event | None, s: Observation | None) -> None:
        chosen = s or ev.first
        frm = (s.statement_owner if s else ev.payer) or f"unknown:{chosen.obs_id}"
        exit_type: ExitType = s.exit_type if s else EXIT_OF_KIND[ev.kind]
        place = (ev.place if ev else None) or (s.raw.get("exit_place") if s else None)
        place_id = place.split("/")[0].strip() if place else None
        to = f"{exit_type.value}:{place_id or frm}"
        self.cash_places.setdefault(to, place or f"{exit_type.value} of {frm}")
        rows = [*([s] if s else []), *(ev.rows if ev else [])]
        if s and ev:
            match, seen = TrailReportMatch.matched, SeenIn.both
        elif ev:
            match, seen = TrailReportMatch.no_statement, SeenIn.report_only
        else:
            match, seen = TrailReportMatch.not_in_report, SeenIn.statement_only
        e = self._add(base=f"X-{frm}-{exit_type.value}-{chosen.ts:%Y%m%d%H%M%S}", utr=None, frm=frm, to=to,
                      amount=chosen.amount_paise, chosen=chosen, rows=rows,
                      txn_type=s.txn_type if s else TXN_OF_EXIT[exit_type], exit_type=exit_type,
                      status=s.status if s else TxnStatus.ok, layer=ev.layer if ev else None,
                      row_kind=ev.kind if ev else None, disputed=ev.disputed if ev else None, match=match, seen=seen)
        if ev:
            self._report_rows_disagree(ev, e)
        if seen == SeenIn.report_only:
            self._report_only_checks(e, frm, None)
        elif (seen == SeenIn.statement_only and exit_type != ExitType.bank_charge and self.has_report
              and e["status"] == TxnStatus.ok):
            name = {"atm": "an ATM", "aeps": "an AePS", "pos": "a POS"}.get(exit_type.value, f"a {exit_type.value}")
            self._check(CheckCode.NOT_IN_REPORT, Severity.info,
                        f"{name[0].upper()}{name[1:]} cash-out of {fmt_rs(e['amount'])} from {self._party(frm)} at "
                        f"{fmt_when(e['ts'])} is in the statement but not in the trail report.",
                        "a cash-out the bank did not report", "Nothing to freeze: the money left as cash.",
                        obs_ids=e["obs"], transfer_ids=[e["tid"]], entity_ids=[frm], sources=e["sources"])

    # ------------------------------------------------------------ accounts

    def _entities(self, victims_by_acct: dict[str, Observation]) -> list[Entity]:
        info: dict[str, dict] = {}

        def ent(eid: str) -> dict:
            return info.setdefault(eid, {"cls": None, "conf": 0.0, "printed": None, "layer": None, "bank": None,
                                         "names": []})

        def give(eid: str | None, cls: PartyClass, conf: float) -> None:
            if not eid:
                return
            e = ent(eid)
            if e["cls"] is None or _CLASS_RANK[cls] < _CLASS_RANK[e["cls"]] or (cls == e["cls"] and conf > e["conf"]):
                e["cls"], e["conf"] = cls, conf

        def printed_layer(eid: str | None, layer: int | None) -> None:
            if eid and layer is not None:
                e = ent(eid)
                e["printed"] = layer if e["printed"] is None else min(e["printed"], layer)

        def bank(eid: str | None, name: str | None) -> None:
            if eid and name and ent(eid)["bank"] is None:
                ent(eid)["bank"] = name

        for s in self.statements:                     # the statement's own bank name comes first
            bank(s.owner_acct, s.bank)
        for acct, o in victims_by_acct.items():
            give(acct, PartyClass.victim, 1.0)
            bank(acct, o.raw.get("bank"))
            if o.raw.get("complainant"):
                ent(acct)["names"].append(o.raw["complainant"])
            elif self.victim_labels.get(acct):            # a victim the officer named: the officer's label
                ent(acct)["names"].append(self.victim_labels[acct])
        for ev in self.money_events:
            give(ev.payee, PartyClass.mule, 0.95)
            printed_layer(ev.payee, ev.layer)
            bank(ev.payee, ev.first.raw.get("bank"))
            give(ev.payer, PartyClass.mule, 0.6)
        for o in [*(r for ev in self.exit_events for r in ev.rows), *self.kept_rows]:
            moves = o.report_row_kind in EXIT_OF_KIND or o.report_row_kind == ReportRowKind.transaction_put_on_hold
            give(_payer(o), PartyClass.mule, 0.9 if moves else 0.5)   # other, wrong, old rows: a weak sign alone
            printed_layer(_payer(o), o.report_layer)
            bank(_payer(o), o.raw.get("bank"))
        for o in self.stmt_rows:
            give(o.statement_owner, PartyClass.mule, 0.8)
        for e in self.tx:
            if e["exit_type"] is not None:
                give(e["to"], PartyClass.cashout_point, 0.9)
                if not ent(e["to"])["names"]:
                    ent(e["to"])["names"].append(self.cash_places[e["to"]])
                give(e["from"], PartyClass.mule, 0.6)
            elif e["status"] != TxnStatus.ok:
                # a reversed or failed payment moved no money, so it makes no one a mule (app check 2: the payee of
                # a reversed payment in 4_messy_files was drawn as a layer-2 mule); other rows still can
                give(e["from"], PartyClass.genuine, 0.3)
                give(e["to"], PartyClass.genuine, 0.3)
            elif e["seen"] == SeenIn.statement_only:
                if e["rows"][0].direction == Direction.debit:
                    give(e["to"], PartyClass.mule, 0.5)       # paid onward by a case account
                else:
                    give(e["from"], PartyClass.genuine, 0.5)  # money from outside the case
            else:
                give(e["from"], PartyClass.mule, 0.6)
                give(e["to"], PartyClass.mule, 0.6)
        for e in info.values():
            if e["cls"] != PartyClass.victim:
                e["layer"] = e["printed"]
        self._infer_layers(info)
        utrs: dict[str, set[str]] = {}
        for e in self.tx:
            if e["utr"]:
                for eid in (e["from"], e["to"]):
                    utrs.setdefault(eid, set()).add(e["utr"])
        out = []
        for eid, e in info.items():
            plain = not eid.startswith(("unknown:", *(f"{x.value}:" for x in ExitType)))
            acct = eid.split(" (", 1)[0] if is_masked(eid) else eid     # a masked owner carries its bank
            out.append(Entity(entity_id=eid, accounts=[acct] if plain and "@" not in eid else [],
                              upi_ids=[eid] if "@" in eid else [], names=list(dict.fromkeys(e["names"])),
                              bank=e["bank"], party_class=e["cls"], layer=e["layer"], party_class_conf=e["conf"],
                              linked_by_utrs=sorted(utrs.get(eid, ()))))
        out.sort(key=lambda x: (_CLASS_RANK[x.party_class], x.layer or 99, x.entity_id))
        return out

    def _infer_layers(self, info: dict[str, dict]) -> None:
        """A layer the report does not print: one more than the sender's (a victim's payee is layer 1)."""
        inferred: dict[str, int] = {}
        for _ in range(len(self.tx) + 1):
            changed = False
            for e in sorted(self.tx, key=lambda x: (x["ts"], x["row"], x["tid"])):
                if e["exit_type"] is not None or e["layer"] is not None or e["status"] != TxnStatus.ok:
                    continue                          # a reversed or failed payment moved no money onward
                src, dst = info[e["from"]], info[e["to"]]
                if dst["cls"] in (PartyClass.victim, PartyClass.cashout_point, PartyClass.genuine):
                    continue
                base = 0 if src["cls"] == PartyClass.victim else src["layer"]
                if base is None or dst["printed"] is not None:
                    continue
                want = base + 1
                if dst["layer"] is None or want < dst["layer"]:
                    dst["layer"] = want
                    inferred[e["to"]] = want
                    changed = True
            if not changed:
                break
        for e in self.tx:
            if e["layer"] is None and e["exit_type"] is None and e["status"] == TxnStatus.ok and e["to"] in inferred:
                e["layer"], e["layer_source"] = info[e["to"]]["layer"], LayerSource.inferred
        for eid, layer in sorted(inferred.items()):
            who = self._party(eid)
            self._check(CheckCode.LAYER_INFERRED, Severity.info,
                        f"{who[:1].upper()}{who[1:]} is not given a layer in the trail report; it is placed at layer "
                        f"{layer}, one after the account that paid it.", "the account appears only in a statement",
                        "Nothing to do unless the report places it elsewhere.", entity_ids=[eid])

    # ------------------------------------------------------------ victims and seeds

    def _victims(self) -> tuple[list[tuple[str, str, list[Observation]]], dict[str, Observation]]:
        by_ack: dict[str, list[Observation]] = {}
        for o in self.victim_rows:
            by_ack.setdefault(o.raw.get("acknowledgement_no") or "", []).append(o)
        if "" in by_ack:
            rows = by_ack.pop("")
            self._check(CheckCode.SOURCES_DISAGREE, Severity.warn,
                        f"{len(rows)} complaint row(s) in the trail report have no acknowledgement number; they are "
                        "not linked to a victim.", "the report's acknowledgement line is missing",
                        "Add the acknowledgement number of the complaint.", obs_ids=[o.obs_id for o in rows],
                        sources=[o.source for o in rows])
        for ack in sorted(a for a in by_ack if not re.fullmatch(r"[0-9]{14}", a)):
            rows = by_ack.pop(ack)
            self._check(CheckCode.SOURCES_DISAGREE, Severity.warn,
                        f"{len(rows)} complaint row(s) name acknowledgement number '{ack}', which is not 14 digits; "
                        "they are not linked to a victim.", "a typing error in the report's acknowledgement line",
                        "Correct the acknowledgement number of the complaint.", obs_ids=[o.obs_id for o in rows],
                        sources=[o.source for o in rows])
        listed = list(dict.fromkeys(self.meta.ncrp_ack_nos)) if self.meta else []
        twice = sorted({a for a in self.meta.ncrp_ack_nos if self.meta.ncrp_ack_nos.count(a) > 1}) if self.meta else []
        if twice:
            self._check(CheckCode.SOURCES_DISAGREE, Severity.warn,
                        f"Complaint(s) {', '.join(twice)} are listed more than once in the case details; each is one "
                        "victim.", "a number typed twice", "Remove the repeated number from the case details.")
        extra = sorted(a for a in by_ack if a not in listed)
        if self.meta and extra:
            self._check(CheckCode.SOURCES_DISAGREE, Severity.warn,
                        f"Trail reports name complaint(s) {', '.join(extra)}, which are not in the case details; "
                        "they are added as victims after the listed ones.",
                        "a complaint joined to the case after the case details were typed",
                        "Add the acknowledgement number(s) to the case details, or remove the report.")
        named = self._named(set(listed) | set(extra))
        out, by_acct = [], {}
        for i, ack in enumerate(listed + extra + list(named), 1):
            one: dict[tuple, Observation] = {}            # a payment printed twice (other times) is one payment
            for o in sorted(by_ack.get(ack, []), key=lambda o: (o.ts, o.source.file, o.source.row or 0)):
                one.setdefault((_ukey(o.utr), o.amount_paise) if o.utr else (None, o.amount_paise, o.ts), o)
            rows = list(one.values())
            out.append((f"V{i}", ack, rows))
            for o in rows:
                if _payer(o):
                    by_acct.setdefault(_payer(o), o)
            if not rows:
                self._confirmed_senders(ack, by_acct)        # no complaint rows: the officer's confirmed payments
            if not rows and ack not in named:
                self._check(CheckCode.CLAIM_NOT_FOUND, Severity.warn,
                            f"Complaint {ack} has no trail report in the case, so its payments are not known.",
                            "the trail report of this complaint has not been added",
                            "Download the complaint's trail report and add it to the case.")
        return out, by_acct

    def _confirmed(self) -> list[tuple[str, dict, object]]:
        """(transfer id, confirmed value, decision) of every payment the officer confirmed as a victim's, in the order
        decided."""
        out = [(tid, d.new_value_json, d) for (tt, tid), d in self.decisions.items()
               if tt == "seed" and d.action == DecisionAction.confirm_seed and isinstance(d.new_value_json, dict)]
        return sorted(out, key=lambda x: (x[2].decided_at, x[2].decision_id))

    def _named(self, known: set[str]) -> dict[str, str]:
        """ack -> label of each victim the officer named with no complaint (approve.name_victim_payment): a confirmed
        payment whose acknowledgement number no complaint, report or case detail lists. The label is the decision's
        note after NAMED_VICTIM."""
        out: dict[str, str] = {}
        for _, cv, d in self._confirmed():
            ack = cv.get("ack")
            if ack and ack not in known and ack not in out:
                note = d.note or ""
                out[ack] = note[len(NAMED_VICTIM):].strip() if note.startswith(NAMED_VICTIM) else f"Victim {ack}"
        self.named_labels = out
        return out

    def _confirmed_senders(self, ack: str, by_acct: dict[str, Observation]) -> None:
        """A victim with no complaint rows (named by the officer, or a complaint number with no trail report): the
        sender of each payment confirmed for it is the victim's account."""
        by_tid = {e["tid"]: e for e in self.tx}
        for tid, cv, _ in self._confirmed():
            e = by_tid.get(tid)
            if cv.get("ack") == ack and e is not None and e["rows"]:
                by_acct.setdefault(e["from"], e["rows"][0])
                self.victim_labels.setdefault(e["from"], self.named_labels.get(ack))

    def _seed_for(self, vid: str, label: str, ack: str, o: Observation) -> dict | None:
        payer = _payer(o)
        joined = [e for e in self.tx if o.obs_id in e["obs"]]
        wrong = None
        if joined:
            e = joined[0]
            if e["from"] == payer:
                return e | {"how": "its UTR"}
            wrong = e
            self._check(CheckCode.ACCOUNT_MISMATCH, Severity.warn,
                        f"{label}'s payment (UTR {o.utr}) is in the trail, but it leaves {self._party(e['from'])}, "
                        f"not {payer} named in the complaint; it is not proposed as {label}'s payment. "
                        "A payment of the same amount from that account is looked for instead.",
                        "a typing error in the account number or UTR, or another person's payment",
                        "Check the complainant's account number and UTR.", obs_ids=[o.obs_id],
                        transfer_ids=[e["tid"]], sources=[o.source])
        same_day = _date_only(o)
        cands = [e for e in self.tx if e["exit_type"] is None and e["from"] == payer and e["amount"] == o.amount_paise
                 and e is not wrong
                 and (e["ts"].date() == o.ts.date() if same_day else abs(e["ts"] - o.ts) <= SEED_WINDOW)]
        if len(cands) == 1:
            return cands[0] | {"how": "the same amount from the same account on the same day (the complaint gives only "
                                      "a date; the UTR differs)" if same_day else
                                      "the same amount from the same account within 10 minutes (the UTR differs)"}
        if cands:
            self._check(CheckCode.AMBIGUOUS_MATCH, Severity.warn,
                        f"{label}'s payment of {fmt_rs(o.amount_paise)} {_when(o)} fits {len(cands)} payments "
                        f"from {payer}; none is proposed.", "several payments of the same amount close together",
                        "Pick the complainant's payment by hand.", obs_ids=[o.obs_id],
                        transfer_ids=[e["tid"] for e in cands], sources=[o.source])
            return None
        if wrong is not None:
            return None
        self._check(CheckCode.CLAIM_NOT_FOUND, Severity.warn,
                    f"{label}'s payment of {fmt_rs(o.amount_paise)} {_when(o)} (UTR {o.utr or 'not printed'}, "
                    f"complaint {ack}) is not found among the payments of the case.",
                    "the first account's statement or the report's first layer is missing, or the UTR is wrong",
                    "Add the statement of the account that received the payment.", obs_ids=[o.obs_id],
                    sources=[o.source])
        return None

    def _victim_records(self, plan) -> list[Victim]:
        """Confirmed payments (Decisions, target seed) go to the complaint they were confirmed for (by its
        acknowledgement number; by victim id for decisions that carry none). A confirmation records the payment as
        it was (amount, sender, receiver): if the payment under that id is now another one, it is not used and is
        proposed again. A payment named by two complaints is proposed for neither."""
        confirmed: dict[str, dict] = {}
        rejected: set[str] = set()
        for (target_type, tid), d in self.decisions.items():
            if target_type != "seed":
                continue
            if d.action == DecisionAction.confirm_seed and isinstance(d.new_value_json, dict):
                confirmed[tid] = d.new_value_json
            elif d.action == DecisionAction.reject:
                rejected.add(tid)
        by_tid = {e["tid"]: e for e in self.tx}
        for tid, cv in sorted(confirmed.items()):
            e = by_tid.get(tid)
            now = {"amount_paise": e["amount"], "from_entity": e["from"], "to_entity": e["to"]} if e else {}
            was = {k: cv[k] for k in now if k in cv}
            if e and any(now[k] != v for k, v in was.items()):
                del confirmed[tid]
                utr = f" with UTR {e['utr']}" if e["utr"] else ""
                self._check(CheckCode.SEED_TOTAL_MISMATCH, Severity.warn,
                            f"The payment{utr} was confirmed as a victim's payment "
                            f"({fmt_rs(was.get('amount_paise', 0))} from {self._party(was.get('from_entity'))} to "
                            f"{self._party(was.get('to_entity'))}), but it is now {self._where(e)} (files were added "
                            "or changed). The confirmation is not used; the payment is proposed again.",
                            "a file added later printed the same reference", "Confirm the victims' payments again.",
                            expected=was, observed=now, transfer_ids=[tid])
        order = [e["tid"] for e in sorted(self.tx, key=lambda x: (x["ts"], x["row"], x["tid"]))]
        missing = sorted(t for t in confirmed if t not in self.ids)
        if missing:
            said = [f"UTR {confirmed[t]['utr']}" if confirmed[t].get("utr") else
                    f"{fmt_rs(confirmed[t].get('amount_paise', 0))} from {self._party(confirmed[t].get('from_entity'))}"
                    for t in missing]
            self._check(CheckCode.SEED_TOTAL_MISMATCH, Severity.warn,
                        f"Payment(s) {', '.join(said)} were confirmed as victims' payments but are no longer in the "
                        "trail (a file was changed or removed); they are not used.",
                        "the files were read again and the payment changed", "Confirm the victims' payments again.",
                        transfer_ids=missing)

        def mine(cv: dict, vid: str, ack: str) -> bool:
            return cv.get("ack") == ack if cv.get("ack") else str(cv.get("victim_id")) == vid

        claims: dict[str, list[tuple]] = {}
        for vid, ack, rows in plan:
            label = (rows[0].raw.get("complainant") if rows else None) or f"Complainant {ack}"
            for o in rows:
                e = self._seed_for(vid, label, ack, o)
                if e is not None and e["tid"] not in rejected:
                    claims.setdefault(e["tid"], []).append((vid, ack, label, o, e))
        for tid, named in claims.items():
            acks = list(dict.fromkeys(ack for _, ack, *_ in named))
            if len(acks) > 1:
                self._check(CheckCode.AMBIGUOUS_MATCH, Severity.warn,
                            f"The payment {self._named(named[0][4])} is named by complaints {', '.join(acks)}; it is "
                            "not proposed for either. "
                            + ("It stays confirmed as decided." if tid in confirmed else ""),
                            "two complaints about one payment, or a wrong UTR in one of them",
                            "Say whose payment it is (confirm it for that victim).",
                            obs_ids=[o.obs_id for *_, o, _ in named], transfer_ids=[tid],
                            sources=[o.source for *_, o, _ in named])
                continue
            vid, ack, label, o, e = named[0]
            if tid in confirmed:
                continue
            self._check(CheckCode.SEED_PROPOSED, Severity.info,
                        f"{label}'s payment of {fmt_rs(o.amount_paise)} {_when(o)} (UTR {o.utr or 'not printed'}) is "
                        f"the payment {self._where(e)}"
                        + (f" (UTR {e['utr']})" if e["utr"] and e["utr"] != o.utr else "")
                        + f", found by {e['how']}. Confirm it as {label}'s disputed payment so the split follows it.",
                        f"the complaint (acknowledgement {ack}) names this payment",
                        "Confirm it, or reject it if it is not the complainant's payment.",
                        expected={"victim_id": vid, "ack": ack},
                        observed={"utr": o.utr, "amount_paise": o.amount_paise},
                        obs_ids=[o.obs_id], transfer_ids=[e["tid"]], entity_ids=[e["from"]], sources=[o.source])
        victims = []
        for vid, ack, rows in plan:
            label = ((rows[0].raw.get("complainant") if rows else None) or self.named_labels.get(ack)
                     or f"Complainant {ack}")
            gross = sum(o.amount_paise for o in rows)
            reasons = [f"{fmt_rs(o.amount_paise)} paid {_when(o)} (UTR {o.utr or 'not printed'}), as listed "
                       f"in the trail report ({o.source.file}, row {o.source.row})" for o in rows]
            if not rows:                                  # no complaint rows: the payments the officer confirmed
                mine_now = [cv for t, cv in confirmed.items() if mine(cv, vid, ack)]
                gross = sum(int(cv.get("amount_paise") or 0) for cv in mine_now)
                reasons = [f"{fmt_rs(int(cv.get('amount_paise') or 0))} (UTR {cv.get('utr') or 'not printed'}), "
                           "named as a victim's payment by the officer" for cv in mine_now]
            victims.append(Victim(
                victim_id=vid, case_id=self.case_id, name_label=label, complaint_evidence_id=None, ncrp_ack_no=ack,
                state=self.meta.state if self.meta else "not given", loss_gross_paise=gross, loss_net_paise=gross,
                loss_reasons=reasons or ["no trail report for this complaint yet"], already_restored_paise=0,
                seed_transfer_ids=[t for t in order if t in confirmed and mine(confirmed[t], vid, ack)]))
        return victims

    # ------------------------------------------------------------ every statement row gets one category (D-20)

    def _categories(self, victims: set[str]) -> dict[str, tuple[Category, RowClass, float]]:
        out: dict[str, tuple[Category, RowClass, float]] = {}
        # when case money (from a victim or another case account) first reached each account: the holder's own
        # payments, cash, charges and reversals before that time are not part of the trail (noisy case N01-N04:
        # 26,000 ordinary rows months before the fraud were all marked trail)
        first_in: dict[str, object] = {}
        for e in self.tx:
            if (e["from"] in victims or e["from"] in self.case_accounts) and e["from"] != e["to"]:
                for o in e["rows"]:
                    if o.kind == ObservationKind.statement and o.direction == Direction.credit and o.ts is not None \
                            and o.status == TxnStatus.ok:
                        if e["to"] not in first_in or o.ts < first_in[e["to"]]:
                            first_in[e["to"]] = o.ts
        for e in self.tx:
            for o in e["rows"]:
                if o.kind == ObservationKind.statement:
                    cat, cls, conf = self._category(o, e, victims)
                    owner = e["from"] if o.direction == Direction.debit else e["to"]
                    start = first_in.get(owner)
                    other = e["to"] if o.direction == Direction.debit else e["from"]
                    if cls == RowClass.trail and o.ts is not None and (start is None or o.ts < start) \
                            and owner not in victims and other not in victims \
                            and (other not in self.case_accounts or other == owner) \
                            and cat not in (Category.victim_credit, Category.paid_back_to_victim):
                        cls, conf = (RowClass.unrelated if cat == Category.bank_charge else RowClass.genuine), 0.7
                    out[o.obs_id] = (cat, cls, conf)
        for dup, kept in self.twin.items():               # a row printed in two statements: as its twin
            if kept in out:
                out[dup] = out[kept]
        debit_of = {o.reversal_pair_id: o.obs_id for o in self.stmt_rows
                    if o.reversal_pair_id and o.direction == Direction.debit}
        for o in self.stmt_rows:                          # the credit giving back a reversed debit: as that debit
            if o.reversal_pair_id and o.direction == Direction.credit and debit_of.get(o.reversal_pair_id) in out:
                out.setdefault(o.obs_id, out[debit_of[o.reversal_pair_id]])
        return out

    def _category(self, o: Observation, e: dict, victims: set[str]) -> tuple[Category, RowClass, float]:
        if o.status != TxnStatus.ok:
            return Category.reversal, RowClass.trail, 0.9
        if o.direction == Direction.debit:
            if e["exit_type"] == ExitType.bank_charge:
                return Category.bank_charge, RowClass.trail, 0.9      # an exit under the same rule (D-20)
            if e["exit_type"] is not None:
                return Category.cashout, RowClass.trail, 0.9
            if e["to"] in victims:
                return Category.paid_back_to_victim, RowClass.trail, 0.9
            return Category.case_transfer, RowClass.trail, 0.9 if e["to"] in self.case_accounts else 0.6
        if e["from"] in victims:
            return Category.victim_credit, RowClass.trail, 0.95
        if e["from"] in self.case_accounts:
            return Category.case_transfer, RowClass.trail, 0.9
        if _INTEREST.search(o.raw.get("narration") or ""):
            return Category.interest, RowClass.unrelated, 0.8
        return Category.other_credit, RowClass.genuine, 0.5         # money from outside the case: officer confirms

    def _cite_reversals(self) -> None:
        """A reversed payment cites the credit that gave it back as well as its debit (app check 2: the payment
        cited statement line 15 only, not the reversal on line 17). The credit is not a payment of its own and
        does not join the payment's rows, so its category still follows the debit's."""
        used = {oid for e in self.tx for oid in e["obs"]}
        back = {o.reversal_pair_id: o for o in self.stmt_rows
                if o.reversal_pair_id and o.direction == Direction.credit and o.obs_id not in used}
        for e in self.tx:
            for o in [r for r in e["rows"] if r.reversal_pair_id and r.direction == Direction.debit]:
                c = back.pop(o.reversal_pair_id, None)
                if c is not None:
                    e["obs"].append(c.obs_id)
                    e["sources"].append(c.source)

    # ------------------------------------------------------------ build

    def build(self):
        for s in self.statements:
            if is_masked(s.owner_acct):
                self._check(CheckCode.MASKED_ACCOUNT_PARTIAL, Severity.warn,
                            f"{s.owner_acct}: the statement prints the account number with hidden digits. It is kept "
                            "apart from other accounts by its bank, but rows elsewhere that name the account cannot "
                            "be matched to it by number.",
                            "the bank masked the number on the statement",
                            "Ask the bank for the statement with the full account number.",
                            entity_ids=[s.owner_acct],
                            sources=[o.source for o in self.stmt_rows if o.statement_id == s.statement_id][:1])
        self._events()
        self._payments()
        self._exits()
        for o in self.stmt_rows:
            if o.exit_type is None and not o.utr:
                self._statement_only(o)
        self._cite_reversals()
        plan, victims_by_acct = self._victims()
        entities = self._entities(victims_by_acct)
        victims = self._victim_records(plan)
        self.categories = self._categories(set(victims_by_acct))
        transfers = [Transfer(
            transfer_id=e["tid"], case_id=self.case_id, utr=e["utr"], from_entity=e["from"], to_entity=e["to"],
            amount_paise=e["amount"], ts=e["ts"], ts_ref=e["ts_ref"], txn_type=e["txn_type"], exit_type=e["exit_type"],
            status=e["status"], order_key=(e["ts"], e["row"]), obs_ids=e["obs"],
            sources=list({s.model_dump_json(): s for s in e["sources"]}.values()), layer=e["layer"],
            layer_source=e["layer_source"], report_row_kind=e["row_kind"], report_disputed_paise=e["disputed"],
            trail_report_match=e["match"], seen_in=e["seen"])
            for e in sorted(self.tx, key=lambda x: (x["ts"], x["row"], x["tid"]))]
        return entities, transfers, victims, self.checks


def run(observations: list[Observation], db, stored: dict[str, Observation] | None = None,
        statements: list[Statement] | None = None) -> tuple[list[Entity], list[Transfer], list[Check]]:
    """The trail from these observations (the rows as the officer decided them). Each statement row's category is
    written back onto the stored reading (stored: obs_id -> the reading as read; by default the rows given), so an
    officer's correction never overwrites what was read. statements: the ones in use (default: every stored one;
    the pipeline leaves out those of files the officer removed)."""
    started = perf_counter()
    t = _Trail(db.case_id, db.revision(), observations, db.get("case_meta", db.case_id), db.latest_decisions(),
               db.all("statements") if statements is None else statements)
    entities, transfers, victims, checks = t.build()
    changed = []
    for o in observations:
        if o.kind == ObservationKind.statement:
            cat, cls, conf = t.categories.get(o.obs_id, (None, None, None))
            r = (stored or {}).get(o.obs_id, o)
            if (r.category, r.row_class, r.row_class_conf) != (cat, cls, conf):
                changed.append((r.obs_id, r.model_copy(update={"category": cat, "row_class": cls,
                                                               "row_class_conf": conf})))
    db.put_many("observations", changed, group="read")              # stays in the reading's group, one commit
    db.replace("entities", [(e.entity_id, e) for e in entities], group="trail")
    db.replace("transfers", [(x.transfer_id, x) for x in transfers], group="trail")
    db.replace("victims", [(v.victim_id, v) for v in victims], group="trail")
    db.replace("checks", [(k.check_id, k) for k in checks], group="trail")
    seen = {s: sum(x.seen_in == s for x in transfers) for s in SeenIn}
    classes = {}
    for e in entities:
        classes[e.party_class.value] = classes.get(e.party_class.value, 0) + 1
    proposed = sum(k.code == CheckCode.SEED_PROPOSED for k in checks)
    text = (f"Joined {len(t.stmt_rows) + len(t.victim_rows) + len(t.action_rows)} rows into {len(transfers)} payments "
            f"({seen[SeenIn.both]} in both a statement and the trail report, {seen[SeenIn.report_only]} in the report "
            f"only, {seen[SeenIn.statement_only]} in a statement only; "
            f"{sum(x.exit_type is not None for x in transfers)} cash-outs). Accounts: "
            + ", ".join(plural(n, c.replace("_", " ")) for c, n in sorted(classes.items()))
            + f". {len(victims)} victim(s); {proposed} payment(s) proposed for the officer to confirm as victims' "
            f"payments. {len(t.kept_rows)} report row(s) kept that move no money (holds, other, wrong, old).")
    log.record(db.case_id, db.revision(), "trail", "join", text,
               counts=(len(observations), len(observations) - len(t.unsure), 0, len(t.unsure)),
               duration_ms=int((perf_counter() - started) * 1000),
               warnings=[k.message for k in checks if k.severity != Severity.info], runs_dir=db.runs_dir)
    return entities, transfers, checks
