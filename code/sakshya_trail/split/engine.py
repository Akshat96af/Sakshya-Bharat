"""Split engine: whose money is left in each account, under the SOP's two rules (design v3 6.5, D-14).

Every rupee is a lot tagged with its source: a victim id, "genuine" (the holder's own money) or "other"
(money from unknown senders after victim money arrived, L6). Transfers are processed in order_key order
(time, then statement row order, then transfer_id). Every debit takes victim money first, then other
money, then the holder's own money last (D-14), under both rules:
- sequence: victim money goes out lot by lot, the most recent victim credit first (VictimOrder setting);
- pro_rata (rolling): a debit is shared among the victims whose money is in the account at that moment,
  in proportion to their current amounts; what stays is split by largest remainder, so it reproduces the
  SOP's "balance x credit / total credits" (Annexure V Illustration 2) to the paisa.
Where money goes:
- an exit (ATM, AePS, POS, cheque, crypto, bank charge) ends the branch: cashed out, not recoverable;
- a payment to a victim's own account leaves the case (paid back);
- a payment to another account carries its tags there (loops keep their tags);
- an account with no statement is followed with what is known about it (transfers in, and departures the
  trail report lists); what may still be there is a ceiling, and a next-bank notice asks for it;
- intermediaries, wallets and merchants (L10, L11): nothing is tagged inside them; the ceiling is the victim
  money that arrived.
Reversed and failed transfers and holds reported by a bank move no money.
Statements: an account's statements are reconciled where each one starts and ends, in time order. A
difference between the computed balance and the statement is a serious check; the gap is treated as money
that left (victim money first) or arrived (other money), so a hold never exceeds the balance.
Seeds: a disputed payment counts for a victim only when it is confirmed for exactly one victim and comes
from a victim's account; anything else is a serious check and the money goes to no victim.
Errors never stop a run (D-23): run_with_checks turns them into a system check. No randomness.
Pure Python; never imports the screens.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time
from enum import StrEnum
from typing import NamedTuple

from sakshya_trail.common import plural
from sakshya_trail.contracts import (
    GENUINE,
    IST,
    OTHER,
    RESERVED_SOURCES,
    AccountSplit,
    CashedOut,
    Check,
    CheckCode,
    CheckStage,
    Entity,
    EntityAmount,
    ExitType,
    HoldKind,
    NextNotice,
    PartyClass,
    ReportRowKind,
    Rule,
    Severity,
    Source,
    SourceAmount,
    Statement,
    Transfer,
    TxnStatus,
    Victim,
    VictimAmount,
    VictimShare,
    largest_remainder,
)
from sakshya_trail.fmt import fmt_date, fmt_hm, fmt_rs, fmt_when


class VictimOrder(StrEnum):
    """Order of victim money under the sequence rule (leader's answer, 17 Dec: most recent first)."""
    most_recent_first = "most_recent_first"
    oldest_first = "oldest_first"


CEILING_CLASSES = frozenset({PartyClass.wallet_gateway, PartyClass.intermediary, PartyClass.merchant_end_use})
TIE_PAIRS_CHECKED = 20          # most same-time pairs re-run in the other order (those that may matter first)

_EXIT_WORDS = {
    ExitType.atm: "as ATM cash",
    ExitType.aeps: "as AePS cash",
    ExitType.pos: "at a POS terminal",
    ExitType.cheque: "by cheque",
    ExitType.crypto: "to a crypto exchange",
    ExitType.bank_charge: "as a bank charge",
}
_TAG_WORDS = {GENUINE: "the holder's own money", OTHER: "other money"}


class _Part(NamedTuple):
    """Money taken from an account: source (None = not traced there), amount, and the lot it came from."""
    source: str | None
    amount: int
    seq: int
    original: int
    ts: datetime | None


@dataclass
class _Lot:
    source: str
    amount: int
    original: int
    ts: datetime | None
    via: str | None
    seq: int


@dataclass
class _Ledger:
    entity_id: str
    label: str
    bank: str | None
    exact: bool = False                    # has a statement and is followed exactly
    sink: bool = False                     # intermediary or merchant: nothing tagged inside
    observed: int | None = None            # the statement's closing balance (the last one)
    vlots: list[_Lot] = field(default_factory=list)              # victim lots in arrival order (sequence)
    head: int = 0                                                # first live victim lot (oldest first)
    by_src: dict[str, list[_Lot]] = field(default_factory=dict)  # victim lots per victim (pro-rata)
    tags: dict[str, list[_Lot]] = field(default_factory=dict)    # "other" and "genuine" lots
    bal: Counter = field(default_factory=Counter)                # money held per source
    deficit: int = 0                       # overdraft: money owed to the bank
    victim_seen: bool = False
    touched: bool = False                  # a transfer moved money in or out
    flow_in: Counter = field(default_factory=Counter)
    flow_out: Counter = field(default_factory=Counter)
    cashed: Counter = field(default_factory=Counter)
    returned: Counter = field(default_factory=Counter)
    unexplained: Counter = field(default_factory=Counter)
    repaid: Counter = field(default_factory=Counter)
    arrived_victim: Counter = field(default_factory=Counter)
    cashed_rows: list[CashedOut] = field(default_factory=list)
    notice_transfers: list[Transfer] = field(default_factory=list)
    other_in: list[tuple[str, int]] = field(default_factory=list)
    working: list[str] = field(default_factory=list)
    sources: dict[str, Source] = field(default_factory=dict)
    overdraft_flagged: bool = False
    assumed_via: set = field(default_factory=set)  # accounts with no statement that victim money came through (#20)

    def held(self) -> Counter:
        return Counter({s: a for s, a in self.bal.items() if a})


_PLACE_WORDS = {
    ExitType.atm: "an ATM",
    ExitType.aeps: "an AePS cash point",
    ExitType.pos: "a POS terminal",
    ExitType.cheque: "a cheque",
    ExitType.crypto: "a crypto exchange",
    ExitType.bank_charge: "the bank (a charge)",
}


def _short_account(e: Entity | None) -> str | None:
    """Bank and account ending ("Yes Bank …0601"), as the app names an account in prose; None when the bank is not
    known or the number is too short to shorten."""
    if e is None or not e.accounts or not e.bank or len(e.accounts[0]) <= 6:
        return None
    return f"{e.bank} …{e.accounts[0][-4:]}"


def _entity_label(e: Entity | None, eid: str, ambiguous: frozenset = frozenset()) -> str:
    """What an account or party is called in the working and the papers: its bank and account ending, else its
    account number (bank not known, or another account reads the same) or UPI ID, else what it is in words; never an
    internal id (app check, 22 Dec: the Magistrate report said "money of the holder of unknown:E06:r9"; app check 2:
    "from 999200000601" gave the number where the reader needs the bank)."""
    short = _short_account(e)
    if short is not None and short not in ambiguous:
        return short
    if e is not None and e.accounts:
        return e.accounts[0]
    if e is not None and e.upi_ids:
        return e.upi_ids[0]
    kind = eid.split(":", 1)[0]
    if kind == "unknown":                   # a statement row that names no other party: interest, a charge, cash
        return "a row that names no other party"
    if kind in {x.value for x in ExitType}:
        return _PLACE_WORDS[ExitType(kind)]
    return eid


def _bank_key(bank: str | None) -> str:
    words = re.findall(r"[a-z0-9]+", (bank or "").lower())
    return "".join(w for w in words if w not in {"bank", "ltd", "limited", "of", "the"})


def _take(led: _Ledger, amount: int, rule: Rule, order: VictimOrder) -> list[_Part]:
    """Take `amount` out of an account: victim money first (by the rule), then other, then genuine (D-14).
    A part with source None is money the account did not hold as far as we know (overdraft or untraced)."""
    parts: list[_Part] = []
    left = amount
    bal = led.bal
    if rule == Rule.sequence:
        lots = led.vlots
        if order == VictimOrder.most_recent_first:
            while left and len(lots) > led.head:
                lot = lots[-1]
                if lot.amount:
                    x = min(lot.amount, left)
                    lot.amount -= x
                    left -= x
                    bal[lot.source] -= x
                    parts.append(_Part(lot.source, x, lot.seq, lot.original, lot.ts))
                if not lot.amount:
                    lots.pop()
        else:
            while left and led.head < len(lots):
                lot = lots[led.head]
                if lot.amount:
                    x = min(lot.amount, left)
                    lot.amount -= x
                    left -= x
                    bal[lot.source] -= x
                    parts.append(_Part(lot.source, x, lot.seq, lot.original, lot.ts))
                if not lot.amount:
                    led.head += 1
    else:
        names = sorted(v for v, a in bal.items() if a > 0 and v not in RESERVED_SOURCES)  # equal remainders: id
        in_account = sum(bal[v] for v in names)
        if in_account:
            keep = largest_remainder(max(in_account - left, 0), [bal[v] for v in names])
            for v, k in zip(names, keep, strict=True):
                before = bal[v]
                x = before - k
                if not x:
                    continue
                stack, rest, last_seq = led.by_src[v], x, 0
                while rest:
                    lot = stack[-1]
                    y = min(lot.amount, rest)
                    lot.amount -= y
                    rest -= y
                    if y:
                        last_seq = max(last_seq, lot.seq)
                    if not lot.amount:
                        stack.pop()
                bal[v] = k
                parts.append(_Part(v, x, last_seq, before, None))
            left -= min(left, in_account)
    for tag in (OTHER, GENUINE):
        stack = led.tags.get(tag)
        while left and stack:
            lot = stack[-1]
            x = min(lot.amount, left)
            lot.amount -= x
            left -= x
            bal[tag] -= x
            if x:
                parts.append(_Part(tag, x, lot.seq, lot.original, lot.ts))
            if not lot.amount:
                stack.pop()
    if left:
        parts.append(_Part(None, left, 0, 0, None))
    return parts


class _Run:
    """One split of one case under one rule. full=False skips the working log and sources (tie re-runs)."""

    def __init__(self, transfers, victims, entities, statements, rule, revision, victim_order, case_id,
                 full: bool = True):
        self.transfers: list[Transfer] = list(transfers)
        self.victims: list[Victim] = list(victims)
        self.entities: dict[str, Entity] = {e.entity_id: e for e in entities}
        self.statements: list[Statement] = list(statements)
        self.rule = Rule(rule)
        self.order_setting = VictimOrder(victim_order)
        self.revision = revision
        self.case_id = case_id
        self.full = full
        self.labels = {v.victim_id: v.name_label for v in self.victims}
        self.victim_rank = {v.victim_id: i for i, v in enumerate(self.victims)}
        self.net = {v.victim_id: v.loss_net_paise for v in self.victims}
        self.victim_entities = {eid for eid, e in self.entities.items() if e.party_class == PartyClass.victim}
        short = Counter(_short_account(e) for e in self.entities.values())
        self.ambiguous = frozenset(k for k, n in short.items() if k is not None and n > 1)   # these keep the number
        self.by_id = {t.transfer_id: t for t in self.transfers}
        self.ledgers: dict[str, _Ledger] = {}
        self.seed_of: dict[str, str] = {}
        self.contested: set[str] = set()
        self.victim_of_entity: dict[str, str] = {}
        self.seeds_total: Counter = Counter()
        self.orphan_cashed: Counter = Counter()
        self.orphan_returned: Counter = Counter()
        self.victim_part: dict[str, int] = {}
        self.carried: dict[str, tuple[frozenset, int]] = {}   # transfer -> (victims carried, untraced amount)
        self.seen_before: dict[str, bool | None] = {}         # transfer -> receiver had victim money already
        self.checkpoints: list[tuple] = []
        self.final: dict[str, int | None] = {}                # entity -> closing balance to reconcile at the end
        self.checks: list[Check] = []
        self.order: list[Transfer] = []
        self._seq = 0

    # ------------------------------------------------------------ helpers

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _check(self, code, severity, message, likely_cause, what_to_do, *, expected=None, observed=None,
               transfer_ids=(), entity_ids=()):
        sources: dict[str, Source] = {}
        for tid in transfer_ids:
            t = self.by_id.get(tid)
            for s in (t.sources if t else []):
                sources.setdefault(s.model_dump_json(), s)
        self.checks.append(Check(
            check_id=f"split-{self.rule.value}-{len(self.checks) + 1:03d}", case_id=self.case_id,
            revision=self.revision, stage=CheckStage.split, code=code, severity=severity, message=message,
            likely_cause=likely_cause, what_to_do=what_to_do, expected=expected or {}, observed=observed or {},
            obs_ids=[], transfer_ids=list(transfer_ids), entity_ids=list(entity_ids), sources=list(sources.values()),
            confidence=1.0))

    def _ledger(self, eid: str) -> _Ledger | None:
        if eid in self.victim_entities:
            return None
        led = self.ledgers.get(eid)
        if led is None:
            e = self.entities.get(eid)
            led = _Ledger(entity_id=eid, label=_entity_label(e, eid, self.ambiguous), bank=e.bank if e else None,
                          sink=bool(e is not None and e.party_class in CEILING_CLASSES))
            self.ledgers[eid] = led
        return led

    def _add_lot(self, led: _Ledger, source: str, amount: int, ts, via) -> None:
        lot = _Lot(source, amount, amount, ts, via, self._next_seq())
        if source in RESERVED_SOURCES:
            led.tags.setdefault(source, []).append(lot)
        else:
            led.vlots.append(lot)
            led.by_src.setdefault(source, []).append(lot)
        led.bal[source] += amount

    def _note_sources(self, led: _Ledger, t: Transfer) -> None:
        if self.full:
            for s in t.sources:
                led.sources.setdefault(s.model_dump_json(), s)

    def _say(self, led: _Ledger, line) -> None:
        """Working-log line; `line` may be a function so that re-runs skip building the text."""
        if self.full:
            led.working.append(line() if callable(line) else line)

    def _source_words(self, source: str) -> str:
        return self.labels.get(source, _TAG_WORDS.get(source, source))

    def _party_words(self, eid: str) -> str:
        victim = self.victim_of_entity.get(eid)
        if victim is not None:
            return self.labels[victim]
        return _entity_label(self.entities.get(eid), eid, self.ambiguous)

    def _item_words(self, led: _Ledger, eid: str, x: SourceAmount) -> str:
        """One part of what is left, in words. The holder's own money is called that only in the holder's own
        account: own money another account sent on is named by where it came from (review B1, 21 Dec: the
        Magistrate report called Axis …0201's holder's money "the holder's own money" in HDFC …0203)."""
        if x.source != GENUINE:
            return f"{self._source_words(x.source)} {fmt_rs(x.amount_paise)}"
        by_tid = {t.transfer_id: t for t in self.order}
        came: dict[str, int] = {}
        for lot in led.tags.get(GENUINE, []):
            t = by_tid.get(lot.via) if lot.via else None
            sender = t.from_entity if t is not None and t.from_entity != eid else ""
            # only an account followed on its own statement can pass on its holder's money; money from a party with
            # no statement (a row naming no one, an outside UPI ID) came in untraced and is this holder's own, as
            # the line for that payment says (app check, 22 Dec: "the holder's own money Rs 23 (came in before any
            # victim money)", then "money of the holder of unknown:E06:r9, sent on from there, Rs 23")
            if sender and not (sender in self.ledgers and self.ledgers[sender].exact):
                sender = ""
            came[sender] = came.get(sender, 0) + lot.amount
        if sum(came.values()) != x.amount_paise or set(came) == {""}:
            return f"{_TAG_WORDS[GENUINE]} {fmt_rs(x.amount_paise)}"
        out = [f"{_TAG_WORDS[GENUINE]} {fmt_rs(came[''])}"] if came.get("") else []
        out += [f"money of the holder of {self.ledgers[s].label}, sent on from there, {fmt_rs(a)}"
                for s, a in sorted(came.items()) if s and a]
        return ", ".join(out)

    @staticmethod
    def _ref(t) -> str:
        """How a payment is named in words the officer reads: its UTR, else its cash-out kind; never the internal id
        (review B3, 21 Dec)."""
        if t.utr:
            return f" (UTR {t.utr})"
        if t.exit_type is not None:
            return f" ({_EXIT_WORDS.get(t.exit_type, 'a cash-out').replace('as ', '', 1)})"
        return ""

    def _source_rank(self, source: str):
        if source in self.victim_rank:
            return (0, self.victim_rank[source], source)
        return (1 if source == OTHER else 2, 0, source)

    # ------------------------------------------------------------ set-up

    def _seeds(self) -> None:
        claimed: dict[str, list[str]] = {}
        for v in self.victims:
            for tid in v.seed_transfer_ids:
                if v.victim_id not in claimed.setdefault(tid, []):
                    claimed[tid].append(v.victim_id)
        for tid, vids in claimed.items():
            names = " and ".join(self.labels[v] for v in vids)
            t = self.by_id.get(tid)
            if t is None:
                self._check(CheckCode.SEED_TOTAL_MISMATCH, Severity.warn,
                            f"Disputed payment {tid} of {names} is not among the case's transfers, so it is not "
                            "counted in the split.",
                            "the payment was confirmed before its bank rows were read, or the id is wrong",
                            "Add the statement or trail report that shows this payment, or correct the seed.")
                continue
            if len(vids) > 1:
                self.contested.add(tid)
                self._check(CheckCode.SEED_TOTAL_MISMATCH, Severity.serious,
                            f"The payment{self._ref(t)} of {fmt_rs(t.amount_paise)} is confirmed as a disputed payment "
                            f"of {names}; "
                            "it is given to no victim until the officer decides whose payment it is.",
                            "the same payment was confirmed for more than one victim",
                            "Open the complaints and keep the payment with the one victim who made it.",
                            transfer_ids=[tid])
                continue
            sender = self.entities.get(t.from_entity)
            if sender is not None and sender.party_class != PartyClass.victim:
                self._check(CheckCode.SEED_TOTAL_MISMATCH, Severity.serious,
                            f"The payment{self._ref(t)} of {fmt_rs(t.amount_paise)} is confirmed as a disputed payment "
                            f"of {names}, "
                            f"but it leaves {_entity_label(sender, sender.entity_id, self.ambiguous)}, which the trail "
                            f"treats as {sender.party_class.value}, not as the victim's account. It is followed as an "
                            "ordinary payment and given to no victim.",
                            "a payment between case accounts confirmed as a victim's payment by mistake, or the "
                            "victim's account linked to the wrong party",
                            "Check the payment's sending account; confirm the victim's own payment instead.",
                            transfer_ids=[tid], entity_ids=[sender.entity_id])
                continue
            self.seed_of[tid] = vids[0]
            if sender is None:                       # the victim's own account, not listed among the entities
                self.victim_entities.add(t.from_entity)
            self.victim_of_entity.setdefault(t.from_entity, vids[0])

    def _statements_by_entity(self) -> dict[str, list[Statement]]:
        """Each statement goes to the one account it belongs to: same account number, and the same bank when two
        accounts share the number. A statement that fits more than one account is used for none."""
        index: dict[str, list[Entity]] = {}
        for e in self.entities.values():
            if e.party_class == PartyClass.victim or e.party_class in CEILING_CLASSES:
                continue
            for key in dict.fromkeys([*e.accounts, *e.upi_ids]):
                index.setdefault(key, []).append(e)
        out: dict[str, list[Statement]] = {}
        for s in self.statements:
            cands = index.get(s.owner_acct, [])
            if len(cands) > 1:
                cands = [e for e in cands if _bank_key(e.bank) == _bank_key(s.bank)]
            if len(cands) == 1:
                out.setdefault(cands[0].entity_id, []).append(s)
            elif index.get(s.owner_acct):
                ids = sorted(e.entity_id for e in index[s.owner_acct])
                self._check(CheckCode.AMBIGUOUS_MATCH, Severity.warn,
                            f"Statement {s.statement_id} (account {s.owner_acct}, {s.bank}) fits more than one account "
                            f"({', '.join(ids)}); it is not used, so those accounts get ceilings.",
                            "the same account number at two banks, or the bank name differs in the files",
                            "Link the statement to the right account (bank and account number).", entity_ids=ids)
        return out

    def _open_accounts(self) -> None:
        for eid, stmts in sorted(self._statements_by_entity().items()):
            led = self._ledger(eid)
            led.exact = True
            per_acct: dict[str, list[Statement]] = {}
            for s in stmts:
                per_acct.setdefault(s.owner_acct, []).append(s)
            if len(per_acct) == 1:
                ss = sorted(stmts, key=lambda s: (s.period_start, s.period_end, s.statement_id))
                self.checkpoints.append((datetime.combine(ss[0].period_start, time.min, IST), -1, self._next_seq(),
                                         "open", eid, ss[0].opening_balance_paise, ss[0], True))
                for prev, nxt in zip(ss, ss[1:], strict=False):
                    if nxt.period_start <= prev.period_end:
                        continue                     # overlapping statements: no boundary to check (reading check)
                    self.checkpoints.append((datetime.combine(prev.period_end, time.max, IST), 1, self._next_seq(),
                                             "close", eid, prev.closing_balance_paise, prev, False))
                    self.checkpoints.append((datetime.combine(nxt.period_start, time.min, IST), -1, self._next_seq(),
                                             "open", eid, nxt.opening_balance_paise, nxt, False))
                led.observed = self.final[eid] = ss[-1].closing_balance_paise
            else:                                    # several accounts of one holder: opening and closing summed
                opening, unknown, closing = 0, [], 0
                for acct in sorted(per_acct):
                    ss = sorted(per_acct[acct], key=lambda s: (s.period_start, s.period_end, s.statement_id))
                    if ss[0].opening_balance_paise is None:
                        unknown.append(acct)
                    else:
                        opening += ss[0].opening_balance_paise
                    closing = None if closing is None or ss[-1].closing_balance_paise is None \
                        else closing + ss[-1].closing_balance_paise
                start = min(s.period_start for s in stmts)
                self.checkpoints.append((datetime.combine(start, time.min, IST), -1, self._next_seq(), "open", eid,
                                         opening, None, True))
                for acct in unknown:
                    self._check(CheckCode.OPENING_BALANCE_ASSUMED, Severity.info,
                                f"The opening balance of account {acct} ({led.label}) is not known; the split takes it "
                                "as Rs 0.", "the statement has no opening line and no running balance to work it out",
                                "Ask the bank for the balance on the first day, or confirm Rs 0.", entity_ids=[eid])
                    self._say(led, f"Opening balance of account {acct} not shown: taken as Rs 0 (assumption).")
                led.observed = self.final[eid] = closing

    # ------------------------------------------------------------ statement boundaries

    def _balance(self, led: _Ledger) -> int:
        return sum(led.bal.values()) - led.deficit

    def _reconcile(self, led: _Ledger, target: int, where: str) -> int:
        """Bring the computed balance to the statement's figure; returns the gap (statement minus computed)."""
        computed = self._balance(led)
        gap = target - computed
        if gap < 0:
            for p in _take(led, -gap, self.rule, self.order_setting):
                if p.source is None:
                    led.deficit += p.amount
                else:
                    led.unexplained[p.source] += p.amount
            self._say(led, lambda: f"{where}: the statement shows {fmt_rs(target)} but the payments give "
                                   f"{fmt_rs(computed)}; {fmt_rs(-gap)} left through rows we do not have, treated "
                                   "as money that left (victim money first), so the hold stays within the balance.")
        elif gap > 0:
            repay = min(led.deficit, gap)
            led.deficit -= repay
            if gap - repay:
                tag = OTHER if led.victim_seen else GENUINE
                self._add_lot(led, tag, gap - repay, None, None)
                led.flow_in[tag] += gap - repay
            self._say(led, lambda: f"{where}: the statement shows {fmt_rs(target)} but the payments give "
                                   f"{fmt_rs(computed)}; {fmt_rs(gap)} came in through rows we do not have, treated as "
                                   "money that is not the victims' (never given to a victim).")
        return gap

    def _gap_check(self, led: _Ledger, target: int, gap: int, where: str) -> None:
        self._check(CheckCode.BALANCE_GAP, Severity.serious,
                    f"{led.label}: {where} the statement shows {fmt_rs(target)} but the payments give "
                    f"{fmt_rs(target - gap)} (difference {fmt_rs(gap)}). The split is provisional.",
                    "rows missing from the reading (a page not read), a period with no statement, or payments "
                    "dated outside the statement",
                    "Check every page was read and that the statements cover the whole period; add what is missing.",
                    expected={"balance_paise": target - gap}, observed={"balance_paise": target},
                    entity_ids=[led.entity_id])

    def _checkpoint(self, cp: tuple) -> None:
        when, _, _, kind, eid, figure, stmt, first = cp
        led = self.ledgers[eid]
        day = fmt_date(when)
        if kind == "open" and first and not led.touched:
            if figure is None:
                self._say(led, "Opening balance not shown in the statement: taken as Rs 0 (assumption).")
                self._check(CheckCode.OPENING_BALANCE_ASSUMED, Severity.info,
                            f"The opening balance of {led.label} is not known; the split takes it as Rs 0.",
                            "the statement has no opening line and no running balance to work it out from",
                            "Ask the bank for the balance on the first day, or confirm Rs 0.", entity_ids=[eid])
                return
            if figure > 0:
                self._add_lot(led, GENUINE, figure, None, None)
                led.flow_in[GENUINE] += figure
                self._say(led, f"Opening balance {fmt_rs(figure)}: the holder's own money; it goes out last.")
            elif figure < 0:
                led.deficit = -figure
                self._say(led, f"Opening balance {fmt_rs(figure)} (overdrawn): money coming in first repays the bank.")
                self._overdraft(led, -figure, f"its statement opens overdrawn at {fmt_rs(figure)}", [])
            else:
                self._say(led, "Opening balance Rs 0.")
            return
        if figure is None:
            if kind == "open" and first:
                self._say(led, "Opening balance not shown; the payments before the statement are used instead.")
            return
        where = (f"At the start of statement {stmt.statement_id} ({day})" if kind == "open" and stmt is not None
                 else f"At the start of the statements ({day})" if kind == "open"
                 else f"At the end of statement {stmt.statement_id} ({day})")
        gap = self._reconcile(led, figure, where)
        if gap:
            self._gap_check(led, figure, gap, where.replace("At", "at", 1))

    def _overdraft(self, led: _Ledger, amount: int, how: str, tids: list[str]) -> None:
        if led.overdraft_flagged:
            return
        led.overdraft_flagged = True
        self._check(CheckCode.OVERDRAFT, Severity.info,
                    f"{led.label} went into overdraft: {how}. Money coming in later repays the bank first "
                    "(victim money first).",
                    "an overdraft or credit line on the account, or a missing credit row",
                    "Check the statement for an overdraft limit or a missing credit.",
                    observed={"overdraft_paise": amount}, transfer_ids=tids, entity_ids=[led.entity_id])

    # ------------------------------------------------------------ the run

    def compute(self, order: list[Transfer] | None = None) -> "_Run":
        self._seeds()
        self._open_accounts()
        self.order = order if order is not None else sorted(
            self.transfers, key=lambda t: (t.order_key[0], t.order_key[1], t.transfer_id))
        cps = sorted(self.checkpoints, key=lambda c: c[:3])
        i = 0
        for t in self.order:
            when = t.order_key[0]
            while i < len(cps) and (cps[i][0], cps[i][1]) < (when, 0):
                self._checkpoint(cps[i])
                i += 1
            self._apply(t)
        for cp in cps[i:]:
            self._checkpoint(cp)
        self._close_accounts()
        return self

    def _skip(self, t: Transfer, why: str) -> None:
        for eid in (t.from_entity, t.to_entity):
            led = self.ledgers.get(eid)
            if led is not None:
                self._say(led, lambda: f"{fmt_rs(t.amount_paise)} at {fmt_when(t.ts)}{self._ref(t)} {why}: shown, "
                                       "not counted as money moving.")
                self._note_sources(led, t)

    def _apply(self, t: Transfer) -> None:
        if t.status != TxnStatus.ok:
            self._skip(t, f"is {t.status.value}")
            return
        if t.report_row_kind == ReportRowKind.transaction_put_on_hold:
            self._skip(t, "is a hold reported by the bank")
            return
        if t.amount_paise == 0 or (t.from_entity == t.to_entity and t.exit_type is None):
            return
        tid = t.transfer_id
        victim = self.seed_of.get(tid)
        sender: _Ledger | None = None
        receiver = None if t.exit_type is not None else self._ledger(t.to_entity)
        if victim is not None:
            parts = [_Part(victim, t.amount_paise, self._next_seq(), t.amount_paise, t.ts)]
            self.seeds_total[victim] += t.amount_paise
        else:
            sender = self._ledger(t.from_entity)
            if sender is None:
                parts = [_Part(None, t.amount_paise, 0, 0, None)]
                if tid not in self.contested:
                    self._unconfirmed_victim_payment(t, receiver)
            elif sender.sink:
                parts = [_Part(None, t.amount_paise, 0, 0, None)]
                sender.touched = True
                self._say(sender, lambda: f"{fmt_rs(t.amount_paise)} left at {fmt_when(t.ts)}{self._ref(t)}: "
                                          "not followed inside an intermediary or merchant.")
                self._note_sources(sender, t)
            else:
                sender.touched = True
                parts = _take(sender, t.amount_paise, self.rule, self.order_setting)
                self._note_sources(sender, t)
                untraced = sum(p.amount for p in parts if p.source is None)
                if untraced and sender.exact:
                    sender.deficit += untraced
                    self._overdraft(sender, untraced, f"it paid out {fmt_rs(untraced)} more than it held at "
                                                      f"{fmt_when(t.ts)}{self._ref(t)}", [tid])
        carried = frozenset(p.source for p in parts if p.source is not None and p.source not in RESERVED_SOURCES)
        self.victim_part[tid] = sum(p.amount for p in parts if p.source in carried)
        self.carried[tid] = (carried, sum(p.amount for p in parts if p.source is None))

        if t.exit_type is not None:
            for p in parts:
                if p.source is None:
                    continue
                if sender is not None and not sender.sink:
                    sender.cashed[p.source] += p.amount
                    if self.full:
                        sender.cashed_rows.append(CashedOut(source=p.source, amount_paise=p.amount,
                                                            transfer_id=tid, exit_type=t.exit_type))
                elif sender is None:
                    self.orphan_cashed[p.source] += p.amount
            if sender is not None and not sender.sink:
                self._say(sender, lambda: self._debit_line(sender, t, parts,
                                                           f"{_EXIT_WORDS[t.exit_type]} (not recoverable)"))
            return
        if receiver is None:                          # a victim's own account: the money leaves the case
            for p in parts:
                if p.source is None:
                    continue
                if sender is not None and not sender.sink:
                    sender.returned[p.source] += p.amount
                elif sender is None:
                    self.orphan_returned[p.source] += p.amount
            if sender is not None and not sender.sink:
                self._say(sender, lambda: self._debit_line(
                    sender, t, parts, f"back to {self._party_words(t.to_entity)}'s account (paid back: money "
                                      "returned to a victim is not held)"))
            return
        if sender is not None and not sender.sink:
            for p in parts:
                if p.source is not None:
                    sender.flow_out[p.source] += p.amount
            self._say(sender, lambda: self._debit_line(sender, t, parts, f"to {receiver.label}"))
        self.seen_before[tid] = receiver.victim_seen
        self._deliver(receiver, t, parts, sender)

    def _unconfirmed_victim_payment(self, t: Transfer, receiver: _Ledger | None) -> None:
        if receiver is None:
            tag = "money that stays with the victims"
        elif receiver.sink:
            tag = "money not followed inside an intermediary"
        elif receiver.victim_seen:
            tag = "other money"
        else:
            tag = "the holder's own money (no victim money had arrived there yet)"
        self._check(CheckCode.VICTIM_PAYMENT_NOT_SEED, Severity.warn,
                    f"{fmt_rs(t.amount_paise)} from a victim's account at {fmt_when(t.ts)}{self._ref(t)} is not "
                    f"confirmed as a disputed payment, so it is treated as {tag} and given to no victim.",
                    "a payment the complaint does not list, or a seed not yet confirmed",
                    "Confirm it as a disputed payment of the right victim if it is one.",
                    transfer_ids=[t.transfer_id])

    def _deliver(self, led: _Ledger, t: Transfer, parts: list[_Part], sender: _Ledger | None) -> None:
        self._note_sources(led, t)
        led.touched = True
        pieces = []
        victim_parts = sorted((p for p in parts if p.source is not None and p.source not in RESERVED_SOURCES),
                              key=lambda p: p.seq)
        for p in victim_parts:
            self._add_lot(led, p.source, p.amount, t.ts, t.transfer_id)
            led.flow_in[p.source] += p.amount
            led.arrived_victim[p.source] += p.amount
            if self.full:
                pieces.append(f"{self.labels[p.source]} {fmt_rs(p.amount)}")
        if victim_parts:
            led.victim_seen = True
            led.notice_transfers.append(t)
            if sender is not None and not sender.sink:
                # #20: through an account with no statement, victim money leaving first is an assumption (D-14);
                # the assumption travels on with the money
                led.assumed_via |= sender.assumed_via | ({sender.entity_id} if not sender.exact else set())
        if led.sink:                                  # L10, L11: only the victim money that arrived is kept
            rest = sum(p.amount for p in parts if p.source is None or p.source in RESERVED_SOURCES)
            if rest and self.full:
                pieces.append(f"{fmt_rs(rest)} that is not the victims' (not followed inside)")
        else:
            for p in parts:
                if p.source in RESERVED_SOURCES:
                    self._add_lot(led, p.source, p.amount, t.ts, t.transfer_id)
                    led.flow_in[p.source] += p.amount
                    if self.full:
                        pieces.append(f"{_TAG_WORDS[p.source]} {fmt_rs(p.amount)}")
            untraced = sum(p.amount for p in parts if p.source is None)
            if untraced:
                tag = OTHER if led.victim_seen else GENUINE
                self._add_lot(led, tag, untraced, t.ts, t.transfer_id)
                led.flow_in[tag] += untraced
                if tag == OTHER:
                    led.other_in.append((t.transfer_id, untraced))
                    if self.full:
                        pieces.append(f"other money {fmt_rs(untraced)} (not traced to this case after victim money "
                                      "arrived: the holder's own or other complaints; never given to this case's "
                                      "victims)")
                elif self.full:
                    pieces.append(f"the holder's own money {fmt_rs(untraced)} (came in before any victim money)")
        if self.full:
            from_words = self._party_words(t.from_entity) if sender is None else sender.label
            led.working.append(f"{fmt_rs(t.amount_paise)} came in at {fmt_when(t.ts)} from {from_words}"
                               f"{self._ref(t)}: {', '.join(pieces)}.")
        if led.exact and led.deficit > 0:
            x = min(led.deficit, t.amount_paise)
            repaid = _take(led, x, self.rule, self.order_setting)
            for p in repaid:
                if p.source is not None:
                    led.repaid[p.source] += p.amount
            led.deficit -= sum(p.amount for p in repaid if p.source is not None)
            self._say(led, lambda: f"{fmt_rs(x)} of it repaid the overdraft first; " + self._describe(led, t, repaid))

    def _describe(self, led: _Ledger, t: Transfer, parts: list[_Part]) -> str:
        """How a debit was taken, in words (the working log, design 6.5)."""
        held = led.bal
        victim_parts = [p for p in parts if p.source is not None and p.source not in RESERVED_SOURCES]
        bits = []
        if victim_parts:
            touched = list(dict.fromkeys(p.source for p in victim_parts))
            if self.rule == Rule.sequence:
                lots = []
                for p in victim_parts:
                    when = ""
                    if p.ts is not None:
                        when = f" at {fmt_hm(p.ts)}" + ("" if p.ts.date() == t.ts.date() else f" on {fmt_date(p.ts)}")
                    lots.append(f"{self.labels[p.source]}'s {fmt_rs(p.original)} credit{when}"
                                + (f" ({fmt_rs(p.amount)})" if len(victim_parts) > 1 else ""))
                leaving = ", ".join(f"{fmt_rs(held[v])} for {self.labels[v]}" for v in touched)
                bits.append(f"taken from {' and '.join(lots)}, leaving {leaving}")
            else:
                taken = Counter()
                for p in victim_parts:
                    taken[p.source] += p.amount
                shares = ", ".join(f"{self.labels[v]} {fmt_rs(taken[v])} of {fmt_rs(held[v] + taken[v])} "
                                   f"(leaving {fmt_rs(held[v])})" for v in touched)
                bits.append(f"shared among the victims in proportion to their money in the account: {shares}")
        else:
            bits.append("no victim money was in the account")
        for tag in (OTHER, GENUINE):
            x = sum(p.amount for p in parts if p.source == tag)
            if x:
                bits.append(f"then {fmt_rs(x)} of {_TAG_WORDS[tag]}")
        untraced = sum(p.amount for p in parts if p.source is None)
        if untraced:
            bits.append(f"and {fmt_rs(untraced)} more than the account held (overdraft)" if led.exact else
                        f"and {fmt_rs(untraced)} not traced here (no statement: the account's own or unknown money)")
        return "; ".join(bits) + "."

    def _debit_line(self, led: _Ledger, t: Transfer, parts: list[_Part], where: str) -> str:
        # a cash-out with no UTR is already named by `where` ("as ATM cash (not recoverable)"): _ref() would name it
        # again (app check 2, 22 Dec: "as ATM cash (not recoverable) (ATM cash)" in the Magistrate report)
        ref = self._ref(t) if t.exit_type is None or t.utr else ""
        return f"{fmt_rs(t.amount_paise)} left at {fmt_when(t.ts)} {where}{ref}; " + self._describe(led, t, parts)

    def _close_accounts(self) -> None:
        for eid in sorted(self.final):
            target = self.final[eid]
            if target is None:
                continue
            led = self.ledgers[eid]
            gap = self._reconcile(led, target, "At the end")
            if gap:
                self._gap_check(led, target, gap, "at the end")
        for eid in sorted(self.ledgers):
            led = self.ledgers[eid]
            if led.other_in:
                total = sum(a for _, a in led.other_in)
                self._check(CheckCode.OTHER_MONEY, Severity.warn,
                            f"{fmt_rs(total)} came into {led.label} from {plural(len(led.other_in), 'payment')} not "
                            "traced to this case after victim money arrived; kept as other money (the holder's own or "
                            "other complaints), never given to this case's victims.",
                            "credits from unknown senders; they may belong to complaints in other cases",
                            "Move a credit to a victim of this case only when that victim's complaint is added.",
                            observed={"other_paise": total}, transfer_ids=[tid for tid, _ in led.other_in],
                            entity_ids=[eid])

    # ------------------------------------------------------------ outputs

    def capped_shares(self) -> dict[str, tuple[int, int]]:
        """Per victim: (share = money left in exact accounts, capped at the net loss; ceiling elsewhere)."""
        out = {}
        for v in self.victims:
            vid = v.victim_id
            exact = sum(led.bal[vid] for led in self.ledgers.values() if led.exact)
            ceiling = sum(led.bal[vid] for led in self.ledgers.values() if not led.exact)
            out[vid] = (min(exact, self.net[vid]), ceiling)
        return out

    def outputs(self):
        splits: list[AccountSplit] = []
        notices: list[NextNotice] = []
        held_by = {eid: led.held() for eid, led in self.ledgers.items()}
        for eid in sorted(self.ledgers):
            led, held = self.ledgers[eid], held_by[eid]
            arrived = sum(led.arrived_victim.values())
            if not led.exact and arrived == 0:
                continue
            hold = sum(a for s, a in held.items() if s not in RESERVED_SOURCES)
            composition = [SourceAmount(source=s, amount_paise=a)
                           for s, a in sorted(held.items(), key=lambda kv: self._source_rank(kv[0])) if a > 0]
            items = ", ".join(self._item_words(led, eid, x) for x in composition) or "nothing"
            assumed = sorted(led.assumed_via)
            if led.exact:
                tail = f"Hold {fmt_rs(hold)} (exact" + (f"; statement balance {fmt_rs(led.observed)})."
                                                         if led.observed is not None else ").")
                last = f"Left in the account: {items}. {tail}"
                if assumed and hold:
                    names = ", ".join(self.ledgers[x].label for x in assumed)
                    last += (f" Which victim this money belongs to rests on an assumption: it came through {names}, "
                             "which has no statement, where victim money is taken to leave first.")
            elif led.sink:
                last = (f"Victim money that arrived: {items}. Not followed inside (intermediary, wallet or merchant): "
                        f"hold up to {fmt_rs(hold)} (ceiling); a notice asks the holder for the facts.")
            else:
                last = (f"Left in the account as far as known: {items}. Hold up to {fmt_rs(hold)} (ceiling, no "
                        "statement): a next-bank notice asks for the rest of the facts.")
            kind = HoldKind.exact if led.exact else HoldKind.ceiling
            splits.append(AccountSplit(
                case_id=self.case_id, revision=self.revision, rule=self.rule, entity_id=eid, composition=composition,
                hold_paise=hold, hold_kind=kind, observed_balance_paise=led.observed if led.exact else None,
                cashed_out=list(led.cashed_rows), working=[*led.working, last], sources=list(led.sources.values()),
                assumed_via=assumed))
            if not led.exact and arrived > 0:
                notice_sources: dict[str, Source] = {}
                for t in led.notice_transfers:
                    for s in t.sources:
                        notice_sources.setdefault(s.model_dump_json(), s)
                notices.append(NextNotice(
                    case_id=self.case_id, revision=self.revision, rule=self.rule, entity_id=eid, bank=led.bank,
                    ceiling_paise=arrived,
                    per_victim=[VictimAmount(victim_id=v, amount_paise=a)
                                for v, a in sorted(led.arrived_victim.items(), key=lambda kv: self._source_rank(kv[0]))
                                if a > 0],
                    utrs=list(dict.fromkeys(t.utr for t in led.notice_transfers if t.utr)),
                    transfer_ids=[t.transfer_id for t in led.notice_transfers],
                    sources=list(notice_sources.values())))
        shares: list[VictimShare] = []
        for v in self.victims:
            vid = v.victim_id
            per = [(eid, held_by[eid][vid]) for eid in sorted(self.ledgers)
                   if self.ledgers[eid].exact and held_by[eid][vid] > 0]
            total = sum(a for _, a in per)
            if total > v.loss_net_paise:
                capped = largest_remainder(v.loss_net_paise, [a for _, a in per])
                self._check(CheckCode.SHARE_CAPPED, Severity.warn,
                            f"{v.name_label}'s money traced in frozen accounts is {fmt_rs(total)}, more than the net "
                            f"loss of {fmt_rs(v.loss_net_paise)}; the share is capped at the net loss.",
                            "money sent back to the victim earlier (lure or return), or a seed counted twice",
                            "Check the victim's payments and the money sent back; the officer decides the excess.",
                            expected={"share_paise": v.loss_net_paise}, observed={"traced_paise": total},
                            entity_ids=[eid for eid, _ in per])
                per = [(eid, a) for (eid, _), a in zip(per, capped, strict=True)]
                total = v.loss_net_paise
            cashed = sum(led.cashed[vid] for led in self.ledgers.values()) + self.orphan_cashed[vid]
            ceiling = sum(held_by[eid][vid] for eid, led in self.ledgers.items() if not led.exact)
            shares.append(VictimShare(
                case_id=self.case_id, revision=self.revision, rule=self.rule, victim_id=vid,
                per_account=[EntityAmount(entity_id=eid, amount_paise=a) for eid, a in per if a > 0],
                total_paise=total, cashed_out_paise=cashed, ceiling_paise=ceiling))
        return splits, shares, notices

    # ------------------------------------------------------------ checks on the results

    def invariant_checks(self, splits: list[AccountSplit], shares: list[VictimShare]) -> None:
        """Money conserved per account and per victim; hold <= balance; share <= net loss; shares <= frozen.
        These hold by construction; a failure here means a fault in the engine."""
        what = "Report it with the case files; do not use these numbers until it is fixed."
        for eid in sorted(self.ledgers):
            led = self.ledgers[eid]
            for s in sorted(set(led.flow_in) | set(led.held()), key=self._source_rank):
                out = led.flow_out[s] + led.cashed[s] + led.returned[s] + led.unexplained[s] + led.repaid[s]
                if led.flow_in[s] != out + led.bal[s]:
                    self._check(CheckCode.CONSERVATION_BREAK, Severity.serious,
                                f"{led.label}: money of {self._source_words(s)} does not add up: in "
                                f"{fmt_rs(led.flow_in[s])}, out {fmt_rs(out)}, left {fmt_rs(led.bal[s])}.",
                                "a fault in the split engine", what, entity_ids=[eid])
        for v in self.victims:
            vid = v.victim_id
            accounted = (sum(led.bal[vid] + led.cashed[vid] + led.returned[vid] + led.unexplained[vid]
                             + led.repaid[vid] for led in self.ledgers.values())
                         + self.orphan_cashed[vid] + self.orphan_returned[vid])
            if accounted != self.seeds_total[vid]:
                self._check(CheckCode.CONSERVATION_BREAK, Severity.serious,
                            f"{v.name_label}: {fmt_rs(self.seeds_total[vid])} paid in, but {fmt_rs(accounted)} is "
                            "accounted for.", "a fault in the split engine", what)
        for a in splits:
            if a.observed_balance_paise is not None and a.hold_paise > max(a.observed_balance_paise, 0):
                self._check(CheckCode.HOLD_ABOVE_BALANCE, Severity.serious,
                            f"Hold {fmt_rs(a.hold_paise)} is above the balance {fmt_rs(a.observed_balance_paise)}.",
                            "a fault in the split engine", what, entity_ids=[a.entity_id])
        for s in shares:
            if s.total_paise > self.net[s.victim_id]:
                self._check(CheckCode.SHARE_ABOVE_LOSS, Severity.serious,
                            f"{self.labels[s.victim_id]}'s share {fmt_rs(s.total_paise)} is above the net loss "
                            f"{fmt_rs(self.net[s.victim_id])}.", "a fault in the split engine", what)
        frozen = sum(a.hold_paise for a in splits if a.hold_kind == HoldKind.exact)
        if sum(s.total_paise for s in shares) > frozen:
            self._check(CheckCode.SHARES_ABOVE_FROZEN, Severity.serious,
                        f"Shares add up to {fmt_rs(sum(s.total_paise for s in shares))}, above the "
                        f"{fmt_rs(frozen)} held.", "a fault in the split engine", what)

    def disputed_checks(self) -> None:
        """The trail report's disputed amount next to the victim money the engine traced in that row (D-17)."""
        for t in self.order:
            if t.report_disputed_paise is None or t.transfer_id not in self.victim_part:
                continue
            computed = self.victim_part[t.transfer_id]
            if computed != t.report_disputed_paise:
                self._check(CheckCode.DISPUTED_VS_COMPUTED, Severity.info,
                            f"The payment{self._ref(t)}: the trail report says {fmt_rs(t.report_disputed_paise)} of "
                            f"{fmt_rs(t.amount_paise)} is disputed; the split traces {fmt_rs(computed)} of victim "
                            "money in it.", "the bank's own view of the disputed part differs from the traced part",
                            "Both are shown; no action needed unless the difference is large.",
                            expected={"disputed_paise": t.report_disputed_paise},
                            observed={"victim_paise": computed}, transfer_ids=[t.transfer_id])

    def _may_matter(self, a: Transfer, b: Transfer) -> bool:
        """False only when swapping two adjacent same-time transfers provably changes nothing: two arrivals into
        one account whose money and tags are the same in either order. Anything else is re-run."""
        shared = {a.from_entity, a.to_entity} & {b.from_entity, b.to_entity}
        x = a.to_entity
        if a.exit_type or b.exit_type or shared != {x} or b.to_entity != x or x in (a.from_entity, b.from_entity):
            return True
        ca, cb = self.carried.get(a.transfer_id), self.carried.get(b.transfer_id)
        if ca is None or cb is None:
            return False                              # one of them moves no money (zero, same account, a hold)
        (va, ua), (vb, ub) = ca, cb
        if a.from_entity == b.from_entity and (va or vb):
            return True                               # one sender: what each takes depends on the order
        led = self.ledgers.get(x)
        if led is None or led.sink:
            return False                              # paid back to a victim, or no tagging inside
        if not self.seen_before.get(a.transfer_id) and ((va and ub) or (vb and ua)):
            return True                               # untraced money is "genuine" before victim money, "other" after
        if self.rule == Rule.sequence and va and vb and len(va | vb) > 1:
            return True                               # which victim's money is the most recent changes
        return False

    def tie_checks(self, inputs) -> None:
        """D-21: same-time transfers are taken in row order; warn when the other order changes a share.
        No confirmed victim payment (uv, 23 Dec): victim money enters only through one (seed_of, fixed before the
        order), so every share is zero in any order and nothing is re-run (about 5 s on 4,000 rows)."""
        if not self.seed_of:
            return
        pairs = []
        for i in range(len(self.order) - 1):
            a, b = self.order[i], self.order[i + 1]
            if (a.order_key[0] == b.order_key[0] and a.status == TxnStatus.ok and b.status == TxnStatus.ok
                    and {a.from_entity, a.to_entity} & {b.from_entity, b.to_entity} and self._may_matter(a, b)):
                pairs.append(i)
        # the pairs carrying the most victim money first
        pairs.sort(key=lambda i: (-(self.victim_part.get(self.order[i].transfer_id, 0)
                                    + self.victim_part.get(self.order[i + 1].transfer_id, 0)), i))
        base = self.capped_shares()
        for i in sorted(pairs[:TIE_PAIRS_CHECKED]):
            swapped = list(self.order)
            swapped[i], swapped[i + 1] = swapped[i + 1], swapped[i]
            alt = _Run(*inputs, full=False).compute(swapped).capped_shares()
            if alt == base:
                continue
            a, b = self.order[i], self.order[i + 1]
            diffs = ", ".join(
                f"{self.labels[v]} share {fmt_rs(alt[v][0])} (now {fmt_rs(base[v][0])})"
                + (f" and up to {fmt_rs(alt[v][1])} in accounts with no statement (now {fmt_rs(base[v][1])})"
                   if alt[v][1] != base[v][1] else "")
                for v in base if alt[v] != base[v])
            self._check(CheckCode.TIE_ORDER_CHANGES_SHARE, Severity.warn,
                        f"The payments{self._ref(a)} and{self._ref(b)} have the same time ({fmt_when(a.ts)}); the "
                        "statement's "
                        f"row order was used. In the other order: {diffs}.",
                        "the documents give the same time for both, so their order is not certain",
                        "Check the row order in the statement; reorder them if the bank's order is different.",
                        transfer_ids=[a.transfer_id, b.transfer_id])
        if len(pairs) > TIE_PAIRS_CHECKED:
            self._check(CheckCode.TIE_ORDER_CHANGES_SHARE, Severity.info,
                        f"{len(pairs) - TIE_PAIRS_CHECKED} more pairs of same-time transfers that may change a share "
                        "were not tried in the other order (the ones carrying the most victim money were).",
                        "many rows share a time (often a statement with dates only)",
                        "Look at the same-time rows of the busiest accounts.")


def _case_id(transfers, victims) -> str:
    for x in (*transfers, *victims):
        return x.case_id
    return "unknown"


def _error_check(rule, revision, case_id, exc: Exception) -> Check:
    """The D-23 system check; built only from safe values so that it cannot fail itself."""
    rule_text = rule.value if isinstance(rule, Rule) else rule if rule in ("sequence", "pro_rata") else "unknown"
    cid = case_id if isinstance(case_id, str) and case_id.isprintable() and case_id.strip() else "unknown"
    rev = revision if type(revision) is int and revision >= 0 else 0
    detail = f"{type(exc).__name__}: {exc}".encode("utf-8", "replace").decode("utf-8")[:300]
    try:
        return Check(check_id=f"split-{rule_text}-error", case_id=cid, revision=rev, stage=CheckStage.system,
                     code=CheckCode.MODULE_ERROR, severity=Severity.serious,
                     message=f"The split step ({rule_text}) stopped on an internal error: {detail}. "
                             "No split results for this rule.",
                     likely_cause="a fault in the split engine (sakshya_trail/split/engine.py) or an input it does "
                                  "not handle",
                     what_to_do="Keep working on the other steps; report this message with the case files.",
                     expected={}, observed={}, obs_ids=[], transfer_ids=[], entity_ids=[], sources=[], confidence=1.0)
    except Exception:  # noqa: BLE001 - last resort: constant text only
        return Check(check_id="split-error", case_id="unknown", revision=0, stage=CheckStage.system,
                     code=CheckCode.MODULE_ERROR, severity=Severity.serious,
                     message="The split step stopped on an internal error. No split results.",
                     likely_cause="a fault in the split engine", what_to_do="Report this with the case files.",
                     expected={}, observed={}, obs_ids=[], transfer_ids=[], entity_ids=[], sources=[], confidence=1.0)


def run_with_checks(transfers: list[Transfer], victims: list[Victim], entities: list[Entity],
                    statements: list[Statement], rule: Rule | str, *, revision: int = 0,
                    victim_order: VictimOrder | str = VictimOrder.most_recent_first, case_id: str | None = None):
    """Split one case under one rule. Returns (account_splits, victim_shares, next_notices, checks).
    Never raises: an internal error becomes one system check and empty results (D-23)."""
    try:
        transfers, victims, entities, statements = list(transfers), list(victims), list(entities), list(statements)
        cid = case_id or _case_id(transfers, victims)
        inputs = (transfers, victims, entities, statements, rule, revision, victim_order, cid)
        r = _Run(*inputs).compute()
        splits, shares, notices = r.outputs()
        r.invariant_checks(splits, shares)
        r.disputed_checks()
        r.tie_checks(inputs)
        return splits, shares, notices, r.checks
    except Exception as exc:  # noqa: BLE001 - D-23: never crash; the error becomes a check naming the step
        return [], [], [], [_error_check(rule, revision, case_id, exc)]


def run(transfers: list[Transfer], victims: list[Victim], entities: list[Entity], statements: list[Statement],
        rule: Rule | str, *, revision: int = 0, victim_order: VictimOrder | str = VictimOrder.most_recent_first,
        case_id: str | None = None):
    """CONTRACTS interface: (list[AccountSplit], list[VictimShare], list[NextNotice]) for one rule."""
    splits, shares, notices, _ = run_with_checks(transfers, victims, entities, statements, rule, revision=revision,
                                                 victim_order=victim_order, case_id=case_id)
    return splits, shares, notices
