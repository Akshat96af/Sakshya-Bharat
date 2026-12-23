"""Account behaviour: how each account behaved around the victims' money, as facts with their rows, by fixed rules.

    behaviour.run(transfers, entities, victims, statements, observations) -> list[AccountBehaviour]
    behaviour.from_store(store)                                            -> the same, from a case store

For every account that received victim money (research 2026-12-23_account-behaviour.md, Way A):
- facts, each with the rows it rests on (file, page or sheet, row, sha256) and a direction: against the holder,
  for the holder, or neutral. Facts in the holder's favour are listed as plainly as the others;
- the rules that fired, each with its threshold in words;
- a pattern line that summarises the rules (pass-through pattern, some pass-through signs, signs both ways,
  ordinary-use pattern, no pass-through signs, not enough to judge). It is never a verdict, and no output uses a
  label of guilt: courts treat "mule account" as no reason on its own (Rajasthan HC, Shree Balaji Enterprises v.
  RBI, Aug 2026);
- a plain paragraph for the case diary or a s.107 BNSS application, made from the facts by a fixed template.

Where the numbers come from:
- which payments carried victim money, and how much, is the split engine's own tracing (victim money first,
  D-14), so every fact agrees with the holds. The engine is run read-only; nothing here feeds the split, the holds
  or the shares;
- the account's ordinary life before the first victim credit is read from its own statement rows. Interest and
  bank charges are not the holder's activity and are left out of the counts;
- a statement that starts only days before the fraud gives "not enough history", never a guess.

Thresholds are named constants below, chosen before the data was looked at and not tuned to any case. Offline,
pure Python, no randomness: the same case gives the same facts.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta
from enum import StrEnum
from statistics import median

from sakshya_trail.contracts import (
    GENUINE,
    IST,
    OTHER,
    Category,
    Direction,
    Entity,
    ExitType,
    ObservationKind,
    PartyClass,
    ReportRowKind,
    Rule,
    Source,
    TxnStatus,
)
from sakshya_trail.fmt import fmt_date, fmt_rs, fmt_when

# ---------------------------------------------------------------- rules (named thresholds)

ONWARD_SHARE = 0.75               # QUICK_ONWARD: this share of victim money or more left within ONWARD_HOURS
ONWARD_HOURS = 24
FIRST_MOVE_MIN = 120              # FAST_FIRST_MOVE: the first payment out within this many minutes
CASH_MIN = 180                    # QUICK_CASH: victim money taken as cash (or crypto) within this many minutes
SPREAD_ACCOUNTS = 2               # SPREAD: sent on to this many accounts or more within ONWARD_HOURS
MANY_COMPLAINTS = 3               # MANY_COMPLAINTS: money from this many complaints or more
HISTORY_DAYS_FOR_ORDINARY = 90    # LONG_ORDINARY_HISTORY needs this much statement before the first victim credit
ORDINARY_MONTHS = 3               # ... with ordinary use in this many different months
HISTORY_DAYS_FOR_DORMANT = 60     # DORMANT_THEN_BUSY needs this much history before
DORMANT_ROWS_A_MONTH = 2          # ... at most this many rows a month before
BUSY_FACTOR = 10                  # ... and at least this many times that rate after (rate never taken below 0.5)
REGULAR_TIMES = 3                 # REGULAR_PAYER: the same payer this many times or more
REGULAR_GAP_DAYS = (25, 35)       # ... each about a month apart
REGULAR_AMOUNT_SPREAD = 0.25      # ... amounts within 25% of their median
SMALL_PAYERS_DAYS = 30            # MANY_SMALL_PAYERS: in the last 30 days before the first victim credit
SMALL_PAYERS_CREDITS = 20         # ... this many credits or more
SMALL_PAYERS_DISTINCT = 10        # ... from this many payers or more
SMALL_PAYERS_MEDIAN_PAISE = 200000  # ... with a median credit of Rs 2,000 or less

CAUTION = ("No single fact here is enough on its own: the officer weighs them with the rest of the case "
           "(FATF, INTERPOL and Egmont Group, Illicit Financial Flows from Cyber-Enabled Fraud, 2023, Annex A).")

CASH_EXITS = {ExitType.atm: "ATM", ExitType.aeps: "AePS", ExitType.pos: "POS", ExitType.cheque: "cheque",
              ExitType.crypto: "crypto"}
BILL_WORDS = re.compile(r"\b(BBPS|BILL|ELECTRICITY|ELEC|WATER|GAS|RECHARGE|DTH|BROADBAND|INSURANCE|LIC|EMI|NACH|"
                        r"ECS|RENT|SCHOOL|FEES?)\b")
NOT_ACTIVITY = {Category.interest, Category.bank_charge}


class Pattern(StrEnum):
    pass_through = "pass_through"
    some_signs = "some_signs"
    mixed = "mixed"
    ordinary_use = "ordinary_use"
    no_signs = "no_signs"
    not_enough = "not_enough"


PATTERN_WORDS = {
    Pattern.pass_through: "Pass-through pattern",
    Pattern.some_signs: "Some pass-through signs",
    Pattern.mixed: "Signs both ways",
    Pattern.ordinary_use: "Ordinary-use pattern",
    Pattern.no_signs: "No pass-through signs found",
    Pattern.not_enough: "Not enough to judge",
}
PATTERN_HELP = {
    Pattern.pass_through: "the victim money moved on quickly, to cash or to several accounts",
    Pattern.some_signs: "some pass-through rules fired, not all of them",
    Pattern.mixed: "rules fired against the holder and in the holder's favour: weigh both",
    Pattern.ordinary_use: "the statement shows ordinary use and the money did not move on quickly",
    Pattern.no_signs: "no rule fired",
    Pattern.not_enough: "no statement of the account is in the case, so its use is not known",
}


# ---------------------------------------------------------------- output

@dataclass
class Fact:
    key: str
    direction: str                     # "against" | "for" | "neutral"
    text: str
    sources: list[Source] = field(default_factory=list)


@dataclass
class Flag:
    key: str
    direction: str                     # "against" | "for"
    words: str                         # the rule and its threshold, in words
    fact_keys: list[str]


@dataclass
class Metrics:
    victim_in_paise: int
    victim_out_24h_paise: int
    share_out_24h: float
    first_move_min: int | None
    first_cash_min: int | None
    onward_accounts: int
    complaints: list[str]
    victim_left_paise: int | None
    own_money_paise: int | None
    other_money_paise: int | None
    balance_before_paise: int | None
    history_days: int | None
    rows_before: int
    hours_seen: float | None


@dataclass
class AccountBehaviour:
    entity_id: str
    account: str
    layer: int | None
    has_statement: bool
    metrics: Metrics
    facts: list[Fact]
    flags: list[Flag]
    pattern: Pattern
    pattern_words: str
    pattern_help: str
    paragraph: str
    caution: str = CAUTION

    def to_json(self) -> dict:
        d = asdict(self)
        d["pattern"] = self.pattern.value
        for f, fj in zip(self.facts, d["facts"], strict=True):
            fj["sources"] = [s.model_dump(mode="json") for s in f.sources]
        return d


# ---------------------------------------------------------------- helpers

def _minutes(a: datetime, b: datetime) -> int:
    return round((b - a).total_seconds() / 60)


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def account_words(e: Entity | None, eid: str) -> str:
    """Bank and account ending, the UPI ID, or the cash point: never an internal id."""
    if e is None:
        return eid
    if e.party_class == PartyClass.cashout_point:
        return e.names[0] if e.names else "a cash point"
    if e.accounts:
        acct = e.accounts[0]
        return f"{e.bank or 'Bank not known'} …{acct[-4:]}" if len(acct) > 6 else f"{e.bank or ''} {acct}".strip()
    if e.upi_ids:
        return e.upi_ids[0]
    return e.names[0] if e.names else "an account, number not given"


def _narration(o) -> str:
    raw = o.raw or {}
    text = raw.get("narration") or raw.get("description") or raw.get("particulars") or o.counterparty_raw or ""
    return str(text)


def _payer_key(o) -> str:
    """Who paid a credit: the UPI ID or account when read, else the name words of the narration."""
    if o.counterparty_upi:
        return o.counterparty_upi.lower()
    if o.counterparty_acct:
        return o.counterparty_acct
    parts = [p.strip() for p in re.split(r"[/|]", _narration(o)) if p.strip()]
    words = [p for p in parts if not re.search(r"\d{3,}", p)
             and p.upper() not in {"UPI", "CR", "DR", "NEFT", "IMPS", "RTGS", "SALARY", "PAY", "TRF"}]
    return (max(words, key=len) if words else _narration(o)).upper()


def _payer_words(o) -> str:
    if o.counterparty_upi:
        return o.counterparty_upi
    return _payer_key(o)


def _regular(rows) -> list | None:
    """The longest run of credits about a month apart with similar amounts, if REGULAR_TIMES or more."""
    rows = sorted(rows, key=lambda o: o.ts)
    best: list = []
    run = rows[:1]
    for prev, o in zip(rows, rows[1:], strict=False):
        gap = (o.ts.date() - prev.ts.date()).days
        if REGULAR_GAP_DAYS[0] <= gap <= REGULAR_GAP_DAYS[1]:
            run.append(o)
        else:
            run = [o]
        if len(run) > len(best):
            best = list(run)
    if len(best) < REGULAR_TIMES:
        return None
    mid = median(o.amount_paise for o in best)
    if any(abs(o.amount_paise - mid) > REGULAR_AMOUNT_SPREAD * mid for o in best):
        return None
    return best


# ---------------------------------------------------------------- the rules

def run(transfers, entities, victims, statements, observations, rule: Rule | str = Rule.sequence
        ) -> list[AccountBehaviour]:
    """Facts, rules and pattern for every account that received victim money. Reads its inputs, changes none."""
    from sakshya_trail.split.engine import VictimOrder, _Run  # the engine's own tracing, run read-only

    transfers, entities, victims = list(transfers), list(entities), list(victims)
    statements = list(statements)
    if not victims or not transfers:
        return []
    case_id = transfers[0].case_id
    r = _Run(transfers, victims, entities, statements, Rule(rule), 0, VictimOrder.most_recent_first, case_id).compute()
    splits = {a.entity_id: a for a in r.outputs()[0]}
    ents = {e.entity_id: e for e in entities}
    ack = {v.victim_id: v.ncrp_ack_no for v in victims}
    in_use = {s.statement_id for s in statements}

    incoming: dict[str, list] = defaultdict(list)
    outgoing: dict[str, list] = defaultdict(list)
    for t in transfers:
        if t.status != TxnStatus.ok or t.report_row_kind == ReportRowKind.transaction_put_on_hold:
            continue
        part = r.victim_part.get(t.transfer_id, 0)
        if not part:
            continue
        carried = sorted(r.carried.get(t.transfer_id, (frozenset(), 0))[0])
        outgoing[t.from_entity].append((t, part, carried))
        if t.exit_type is None:
            incoming[t.to_entity].append((t, part, carried))

    rows_of: dict[str, list] = defaultdict(list)
    for o in observations:
        if (o.kind == ObservationKind.statement and o.statement_owner and o.ts is not None
                and o.status == TxnStatus.ok and (o.statement_id in in_use)):
            rows_of[o.statement_owner].append(o)

    out = []
    for eid, ins in incoming.items():
        e = ents.get(eid)
        if e is not None and e.party_class in (PartyClass.victim, PartyClass.cashout_point):
            continue
        accts = set(e.accounts) if e else {eid}
        stmts = [s for s in statements if s.owner_acct in accts]
        led = r.ledgers.get(eid)
        has_statement = bool(stmts) and led is not None and led.exact
        rows = sorted((o for a in accts for o in rows_of.get(a, [])), key=lambda o: (o.ts, o.row_index or 0))
        out.append(_account(eid, e, ins, outgoing.get(eid, []), stmts if has_statement else [], rows, splits.get(eid),
                            ents, ack))
    out.sort(key=lambda b: (b.layer or 99, b.entity_id))
    return out


def from_store(store) -> list[AccountBehaviour]:
    """The same views from a case store, as the website and the papers read it."""
    from sakshya_trail import review
    return run(store.all("transfers"), store.all("entities"), store.all("victims"), review.statements_in_use(store),
               store.all("observations"))


def _account(eid, e, ins, outs, stmts, rows, split, ents, ack) -> AccountBehaviour:
    name = account_words(e, eid)
    ins = sorted(ins, key=lambda x: x[0].order_key)
    outs = sorted(outs, key=lambda x: x[0].order_key)
    first_in = ins[0][0].ts
    victim_in = sum(p for _, p, _ in ins)
    complaints = sorted({ack[v] for _, _, vs in ins for v in vs if v in ack})
    in_sources = [s for t, _, _ in ins for s in t.sources]

    has_statement = bool(stmts)
    end_ts = None
    if has_statement:
        end_ts = datetime.combine(max(s.period_end for s in stmts), time(23, 59, 59), tzinfo=IST)
    window_end = first_in + timedelta(hours=ONWARD_HOURS)
    hours_seen = round((end_ts - first_in).total_seconds() / 3600, 1) if end_ts else None
    in_window = [x for x in outs if x[0].ts <= window_end]
    out_24h = sum(p for _, p, _ in in_window)
    share = out_24h / victim_in if victim_in else 0.0
    first_move = _minutes(first_in, outs[0][0].ts) if outs else None
    cash = [x for x in outs if x[0].exit_type in CASH_EXITS]
    first_cash = _minutes(first_in, cash[0][0].ts) if cash else None
    onward = [x for x in in_window if x[0].exit_type is None]
    onward_to = list(dict.fromkeys(t.to_entity for t, _, _ in onward))

    victim_left = own = other = None
    if split is not None:
        victim_left = split.hold_paise if has_statement else None
        if has_statement:
            own = sum(c.amount_paise for c in split.composition if c.source == GENUINE)
            other = sum(c.amount_paise for c in split.composition if c.source == OTHER)

    before = [o for o in rows if o.ts < first_in]
    activity = [o for o in before if o.category not in NOT_ACTIVITY]
    after = [o for o in rows if o.ts >= first_in and o.category not in NOT_ACTIVITY]
    history_days = (first_in.date() - min(s.period_start for s in stmts)).days if has_statement else None
    balance_before = None
    if has_statement:
        with_bal = [o for o in before if o.balance_after_paise is not None]
        if with_bal:
            balance_before = with_bal[-1].balance_after_paise
        else:
            first = min(stmts, key=lambda s: s.period_start)
            balance_before = first.opening_balance_paise

    m = Metrics(victim_in_paise=victim_in, victim_out_24h_paise=out_24h, share_out_24h=share,
                first_move_min=first_move, first_cash_min=first_cash, onward_accounts=len(onward_to),
                complaints=complaints, victim_left_paise=victim_left, own_money_paise=own, other_money_paise=other,
                balance_before_paise=balance_before, history_days=history_days, rows_before=len(activity),
                hours_seen=hours_seen)

    facts: list[Fact] = []
    flags: list[Flag] = []

    def fact(key, direction, text, sources=()):
        seen, kept = set(), []
        for s in sources:                                   # each place once (records are not hashable)
            k = s.model_dump_json()
            if k not in seen:
                seen.add(k)
                kept.append(s)
        facts.append(Fact(key, direction, text, kept))

    def flag(key, direction, words, *keys):
        flags.append(Flag(key, direction, words, list(keys)))

    # what came in
    parts = []
    for t, p, vs in ins:
        who = ", ".join(f"complaint {ack[v]}" for v in vs if v in ack)
        parts.append(f"{fmt_rs(p)} at {fmt_when(t.ts)}" + (f" ({who})" if who else ""))
    fact("VICTIM_IN", "neutral", f"{fmt_rs(victim_in)} of the victims' money came in: " + "; ".join(parts) + ".",
         in_sources)
    many = len(complaints) >= MANY_COMPLAINTS
    fact("COMPLAINTS", "against" if many else "neutral",
         f"Money from {len(complaints)} complaint{'s' if len(complaints) != 1 else ''} reached this account"
         + (f": {', '.join(complaints)}." if complaints else "."), in_sources)
    if many:
        flag("MANY_COMPLAINTS", "against", f"money from {MANY_COMPLAINTS} or more complaints", "COMPLAINTS")

    if not has_statement:
        known = "; ".join(f"{fmt_rs(t.amount_paise)} to {account_words(ents.get(t.to_entity), t.to_entity)} at "
                          f"{fmt_when(t.ts)}" for t, _, _ in outs)
        fact("NO_STATEMENT", "neutral",
             "No statement of this account is in the case yet, so how it was used is not known. "
             + (f"The trail report lists money leaving it: {known}." if known else
                "Ask the bank for the statement under s.94 BNSS."),
             [s for t, _, _ in outs for s in t.sources])
        return _finish(eid, e, name, has_statement, m, facts, flags, Pattern.not_enough, ack)

    # how fast it left
    out_sources = [s for t, _, _ in in_window for s in t.sources]
    seen = ""
    if hours_seen is not None and hours_seen < ONWARD_HOURS:
        seen = f" (only {hours_seen:g} hours after the first victim credit are seen in the statement)"
    quick = share >= ONWARD_SHARE
    if out_24h:
        fact("ONWARD_24H", "against" if quick else "neutral",
             f"{fmt_rs(out_24h)} of it ({_pct(share)}) left within {ONWARD_HOURS} hours of the first victim credit"
             f"{seen}.", out_sources)
    else:
        fact("ONWARD_24H", "neutral", f"None of it left within {ONWARD_HOURS} hours of the first victim credit{seen}.",
             in_sources)
    if quick:
        flag("QUICK_ONWARD", "against", f"{round(ONWARD_SHARE * 100)}% or more of the victim money left within "
                                        f"{ONWARD_HOURS} hours", "ONWARD_24H")
    if outs:
        t0, p0, _ = outs[0]
        where = (CASH_EXITS.get(t0.exit_type, "cash") + " withdrawal" if t0.exit_type
                 else f"to {account_words(ents.get(t0.to_entity), t0.to_entity)}")
        fast = first_move is not None and first_move <= FIRST_MOVE_MIN
        fact("FIRST_MOVE", "against" if fast else "neutral",
             f"The first payment out came {first_move} minutes after the victim money arrived: "
             f"{fmt_rs(t0.amount_paise)} {where} at {fmt_when(t0.ts)}.", t0.sources)
        if fast:
            flag("FAST_FIRST_MOVE", "against", f"the first payment out within {FIRST_MOVE_MIN} minutes", "FIRST_MOVE")
    if cash:
        quick_cash = first_cash is not None and first_cash <= CASH_MIN
        lines = "; ".join(f"{fmt_rs(p)} by {CASH_EXITS[t.exit_type]} at {fmt_when(t.ts)}" for t, p, _ in cash)
        fact("CASH_OUT", "against" if quick_cash else "neutral",
             f"{fmt_rs(sum(p for _, p, _ in cash))} of the victim money was taken out as cash: {lines}. The first "
             f"cash came out {first_cash} minutes after the victim money arrived.",
             [s for t, _, _ in cash for s in t.sources])
        if quick_cash:
            flag("QUICK_CASH", "against", f"victim money taken as cash within {CASH_MIN} minutes", "CASH_OUT")
    if onward_to:
        spread = len(onward_to) >= SPREAD_ACCOUNTS
        fact("SPREAD", "against" if spread else "neutral",
             f"Within {ONWARD_HOURS} hours it was sent on to {len(onward_to)} account"
             f"{'s' if len(onward_to) != 1 else ''}: "
             + ", ".join(account_words(ents.get(x), x) for x in onward_to) + ".",
             [s for t, _, _ in onward for s in t.sources])
        if spread:
            flag("SPREAD", "against", f"sent on to {SPREAD_ACCOUNTS} or more accounts within {ONWARD_HOURS} hours",
                 "SPREAD")

    # what is still there
    split_sources = list(split.sources) if split is not None else []
    if victim_left is not None:
        fact("STILL_THERE", "neutral",
             f"{fmt_rs(victim_left)} of the victims' money is still in the account at the end of the statement: the "
             "amount the bank can be asked to hold.", split_sources or in_sources)
    if own:
        fact("OWN_MONEY", "for",
             f"{fmt_rs(own)} of the balance at the end is the holder's own money, not the victims': a hold above "
             f"{fmt_rs(victim_left or 0)} would freeze it.", split_sources or in_sources)
    if other:
        fact("OTHER_MONEY", "neutral",
             f"{fmt_rs(other)} at the end came from other senders after the victim money arrived.", split_sources)
    if balance_before is not None:
        bal_src = [before[-1].source] if before else []
        fact("BALANCE_BEFORE", "neutral", f"The balance just before the victim money was {fmt_rs(balance_before)}.",
             bal_src)

    # its life before the victim money
    _history(m, stmts, first_in, before, activity, after, end_ts, fact, flag)

    keys = {f.key for f in flags}
    against = {f.key for f in flags if f.direction == "against"}
    favour = {f.key for f in flags if f.direction == "for"}
    strong = {"QUICK_ONWARD", "FAST_FIRST_MOVE"} <= keys and bool({"QUICK_CASH", "SPREAD"} & keys)
    if favour and against:
        pattern = Pattern.mixed
    elif strong:
        pattern = Pattern.pass_through
    elif favour:
        pattern = Pattern.ordinary_use
    elif against:
        pattern = Pattern.some_signs
    else:
        pattern = Pattern.no_signs if (history_days or 0) >= HISTORY_DAYS_FOR_ORDINARY else Pattern.not_enough
    return _finish(eid, e, name, has_statement, m, facts, flags, pattern, ack)


def _history(m, stmts, first_in, before, activity, after, end_ts, fact, flag) -> None:
    days = m.history_days or 0
    start = min(s.period_start for s in stmts)
    if days < HISTORY_DAYS_FOR_ORDINARY:
        shown = ""
        if activity:
            shown = " Before it: " + "; ".join(
                f"{'a credit' if o.direction == Direction.credit else 'a debit'} of {fmt_rs(o.amount_paise)} "
                f"({_payer_words(o)}) on {fmt_date(o.ts)}" for o in activity[:3]) + "."
        fact("SHORT_HISTORY", "neutral",
             f"The statement starts {days} day{'s' if days != 1 else ''} before the first victim credit "
             f"({fmt_date(start)}): not enough to judge how the account was used before. Ask the bank for six "
             f"months of statement.{shown}", [o.source for o in activity[:3]])
    else:
        months = sorted({(o.ts.year, o.ts.month) for o in activity})
        ordinary = len(months) >= ORDINARY_MONTHS
        fact("HISTORY", "for" if ordinary else "neutral",
             f"The statement shows {days} days before the first victim credit, from {fmt_date(start)}, with "
             f"{len(activity)} row{'s' if len(activity) != 1 else ''} of the holder's own use in "
             f"{len(months)} different month{'s' if len(months) != 1 else ''}.",
             [o.source for o in activity[:1] + activity[-1:]])
        if ordinary:
            flag("LONG_ORDINARY_HISTORY", "for", f"{HISTORY_DAYS_FOR_ORDINARY} days or more of statement with "
                                                 f"ordinary use in {ORDINARY_MONTHS} or more months", "HISTORY")

    credits = [o for o in activity if o.direction == Direction.credit and o.amount_paise]
    by_payer: dict[str, list] = defaultdict(list)
    for o in credits:
        by_payer[_payer_key(o)].append(o)
    best = None
    for rows in by_payer.values():
        reg = _regular(rows)
        if reg and (best is None or len(reg) > len(best)):
            best = reg
    if best:
        fact("REGULAR_PAYER", "for",
             f"{_payer_words(best[0])} paid in {len(best)} times about a month apart ("
             + ", ".join(fmt_date(o.ts) for o in best)
             + f", around {fmt_rs(round(median(o.amount_paise for o in best)))} each): a regular income such as "
               "salary, rent or a pension.", [o.source for o in best])
        flag("REGULAR_PAYER", "for", f"the same payer {REGULAR_TIMES} or more times about a month apart",
             "REGULAR_PAYER")

    bills = [o for o in activity if o.direction == Direction.debit and BILL_WORDS.search(_narration(o).upper())]
    if bills:
        fact("BILLS", "for",
             f"{len(bills)} bill or household payment{'s' if len(bills) != 1 else ''} before the victim money "
             f"(such as {_narration(bills[0])} on {fmt_date(bills[0].ts)}).", [o.source for o in bills[:6]])

    recent = [o for o in credits if o.ts >= first_in - timedelta(days=SMALL_PAYERS_DAYS)]
    payers = {_payer_key(o) for o in recent}
    if (len(recent) >= SMALL_PAYERS_CREDITS and len(payers) >= SMALL_PAYERS_DISTINCT
            and median(o.amount_paise for o in recent) <= SMALL_PAYERS_MEDIAN_PAISE):
        fact("SMALL_PAYERS", "for",
             f"In the {SMALL_PAYERS_DAYS} days before, {len(recent)} credits came from {len(payers)} different "
             f"payers, half of them {fmt_rs(round(median(o.amount_paise for o in recent)))} or less: the way a shop "
             "or a service is paid.", [o.source for o in recent[:6]])
        flag("MANY_SMALL_PAYERS", "for", f"{SMALL_PAYERS_CREDITS} or more small credits from "
                                         f"{SMALL_PAYERS_DISTINCT} or more payers in {SMALL_PAYERS_DAYS} days",
             "SMALL_PAYERS")

    if days >= HISTORY_DAYS_FOR_DORMANT and end_ts is not None:
        rate_before = len(activity) / (days / 30)
        days_after = max((end_ts - first_in).total_seconds() / 86400, 1.0)
        rate_after = len(after) / (days_after / 30)
        if rate_before <= DORMANT_ROWS_A_MONTH and rate_after >= BUSY_FACTOR * max(rate_before, 0.5):
            fact("DORMANT", "against",
                 f"In the {days} days before the victim money the account had {len(activity)} row"
                 f"{'s' if len(activity) != 1 else ''} of use; from the first victim credit it had {len(after)} in "
                 f"{days_after:.0f} day{'s' if round(days_after) != 1 else ''}.",
                 [o.source for o in activity[-2:] + after[:2]])
            flag("DORMANT_THEN_BUSY", "against",
                 f"{DORMANT_ROWS_A_MONTH} rows a month or fewer for {HISTORY_DAYS_FOR_DORMANT} days or more, then "
                 f"{BUSY_FACTOR} times as busy", "DORMANT")


def _finish(eid, e, name, has_statement, m, facts, flags, pattern, ack) -> AccountBehaviour:
    return AccountBehaviour(entity_id=eid, account=name, layer=e.layer if e else None, has_statement=has_statement,
                            metrics=m, facts=facts, flags=flags, pattern=pattern,
                            pattern_words=PATTERN_WORDS[pattern], pattern_help=PATTERN_HELP[pattern],
                            paragraph=_paragraph(name, m, facts, flags, pattern, has_statement))


def _paragraph(name, m: Metrics, facts, flags, pattern, has_statement) -> str:
    """The facts as plain sentences for the case diary, by a fixed template: no number that is not a fact."""
    s = [f"{name} received {fmt_rs(m.victim_in_paise)} of the complainants' money"
         + (f" (complaint{'s' if len(m.complaints) != 1 else ''} {', '.join(m.complaints)})" if m.complaints else "")
         + "."]
    if not has_statement:
        s.append("No statement of this account is in the case yet, so how the account was used is not known; the "
                 "statement should be asked for before anything is said about it.")
        return " ".join(s)
    if m.victim_out_24h_paise:
        s.append(f"{fmt_rs(m.victim_out_24h_paise)} of it ({_pct(m.share_out_24h)}) left within {ONWARD_HOURS} "
                 f"hours of the first victim credit.")
    else:
        s.append(f"None of it left within {ONWARD_HOURS} hours of the first victim credit.")
    if m.first_move_min is not None:
        s.append(f"The first payment out came {m.first_move_min} minutes after the money arrived.")
    if m.first_cash_min is not None:
        s.append(f"Victim money was first taken out as cash {m.first_cash_min} minutes after it arrived.")
    if m.onward_accounts:
        s.append(f"It was sent on to {m.onward_accounts} account{'s' if m.onward_accounts != 1 else ''}.")
    if m.victim_left_paise is not None:
        s.append(f"{fmt_rs(m.victim_left_paise)} of the victims' money is still in the account"
                 + (f", with {fmt_rs(m.own_money_paise)} of the holder's own money" if m.own_money_paise else "")
                 + ".")
    for f in facts:
        if f.key in ("REGULAR_PAYER", "BILLS", "SMALL_PAYERS", "DORMANT", "HISTORY", "SHORT_HISTORY"):
            s.append(f.text.split(" Ask the bank")[0].rstrip(".") + ".")
    if flags:
        s.append("Rules met: " + "; ".join(f.words for f in flags) + ".")
    s.append(f"Summary of the rules: {PATTERN_WORDS[pattern].lower()}.")
    return " ".join(s)
