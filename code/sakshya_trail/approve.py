"""The officer's approvals: victims' payments, the SOP rule, and the holds that go into the papers.

    approve.victim_payments(store)                     each payment proposed as, or decided to be, a victim's
    approve.confirm_payment(store, tid, victim_id, by) Decision seed/confirm_seed with exactly the v2.3 keys (#34)
    approve.withdraw_payment(store, tid, by, note)     Decision seed/reject (CONTRACTS: withdrawing one)
    approve.name_victim_payment(store, tid, by, victim_id=None, label="")
                                                       the officer says a payment read from the files is a
                                                       victim's when no complaint or trail report says so (a
                                                       statement alone): a new victim with a stand-in NCRP number
    approve.choose_rule(store, rule, by)               Decision rule_choice/choose_rule: the rule the officer
                                                       recommends to the court for sharing the held money
    approve.hold_candidates(store, rule)               [HoldCandidate] proposed | approved | rejected | stale
    approve.approve_hold(store, rule, entity_id, by)   Decision hold/approve, keeping what it was approved for
    approve.reject_hold(store, rule, entity_id, by, note)
    approve.approved_holds(store)                      the approved holds that are not stale (papers)

Holds need no rule (uv, 22 Dec): the amount to hold on an account is the same under both SOP rules, because under
both the holder's own money leaves last, so the same total of victims' money stays in each account (checked on every
demo case, tests/test_approve.py). The rules differ only in which victim the money belongs to, and sharing it out is
for the court (BNSS s.497/s.503) or an SP/DCP-approved interim custody (SOP, s.106(3)): the app shows that last, as
the officer's recommendation. Holds are worked out under HOLD_BASIS and approved for their amount and for how much
of it is the victims' money, never for a victim's share.

An approval keeps the amount, the kind of hold (exact or up to), the payments into the account (each with its UTR,
both accounts, amount, time and status) and whose money the hold is, as they were when it was given. When a later
file or correction changes any of them, the hold is stale: it says what changed, in words, and is not used for
papers until the officer approves it again. Confirming or withdrawing a victim's payment changes the split,
so it raises the revision; approving a hold or choosing a rule does not change any number.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime

from sakshya_trail import log
from sakshya_trail.common import now_ist, officer
from sakshya_trail.contracts import (
    SEED_KEYS,
    Actor,
    CheckCode,
    Decision,
    DecisionAction,
    DecisionTargetType,
    HoldCandidate,
    HoldCandidateStatus,
    HoldKind,
    Rule,
    Source,
)
from sakshya_trail.fmt import fmt_rs, fmt_when

RULE_TARGET = "case"            # one rule for the whole case (a per-account choice is an extra)
HOLD_BASIS = Rule.sequence      # any rule gives the same hold amounts; this one is used to work them out
KIND_WORDS = {HoldKind.exact.value: "exact", HoldKind.ceiling.value: "up to (no statement yet)"}
NAMED_VICTIM = "victim named by the officer: "     # starts the note of a payment named with no complaint; then the name
STAND_IN = "0000"               # a stand-in NCRP number starts so (web/incoming.PLACEHOLDER): no portal number does


@dataclass
class VictimPayment:
    transfer_id: str
    victim_id: str
    ack: str | None
    utr: str | None
    amount_paise: int
    from_entity: str
    to_entity: str
    ts: datetime | None
    state: str                  # proposed | confirmed | withdrawn | changed (confirmed, but the payment is now another)
    decision: Decision | None
    sources: list[Source]


def _decide(store, target_type, target_id: str, action, *, old=None, new=None, note: str = "", by: str,
            bump: bool) -> Decision:
    d = Decision(decision_id=f"D{len(store.decisions()) + 1:03d}", case_id=store.case_id,
                 revision=store.revision(), target_type=target_type, target_id=target_id, action=action,
                 old_value_json=old, new_value_json=new, note=note, decided_at=now_ist(), decided_by=officer(by))
    store.add_decision(d)
    if bump:
        store.bump()
    return d


# ---------------------------------------------------------------- victims' payments

def victim_payments(store) -> list[VictimPayment]:
    latest = store.latest_decisions()
    transfers = {t.transfer_id: t for t in store.all("transfers")}
    acks = {v.victim_id: v.ncrp_ack_no for v in store.all("victims")}
    by_ack = {a: vid for vid, a in acks.items()}         # victim ids follow the complaints; a decision keeps the ack
    proposed = {k.transfer_ids[0]: k.expected for k in store.all("checks")
                if k.code == CheckCode.SEED_PROPOSED and k.transfer_ids}
    seen: dict[str, VictimPayment] = {}
    tids = set(proposed) | {tid for (tt, tid) in latest if tt == DecisionTargetType.seed.value}
    for tid in tids:
        d = latest.get((DecisionTargetType.seed.value, tid))
        t = transfers.get(tid)
        if d is not None and d.action == DecisionAction.confirm_seed:
            v = d.new_value_json                          # changed: the payment under this id is now another one
            state = "changed" if t is None or any(v.get(k) != getattr(t, k) for k in
                                                  ("amount_paise", "from_entity", "to_entity")) else "confirmed"
        elif d is not None and d.action == DecisionAction.reject:
            v = d.old_value_json if isinstance(d.old_value_json, dict) else {}
            state = "withdrawn"
        else:
            v, state = proposed.get(tid) or {}, "proposed"
        victim = by_ack.get(v.get("ack") or "") or str(v.get("victim_id") or (proposed.get(tid) or {}).get("victim_id")
                                                         or "")
        if not victim or (t is None and state != "confirmed"):
            continue
        seen[tid] = VictimPayment(
            transfer_id=tid, victim_id=victim, ack=v.get("ack") or acks.get(victim),
            utr=t.utr if t else v.get("utr"), amount_paise=t.amount_paise if t else int(v.get("amount_paise") or 0),
            from_entity=t.from_entity if t else str(v.get("from_entity")),
            to_entity=t.to_entity if t else str(v.get("to_entity")), ts=t.ts if t else None, state=state,
            decision=d, sources=list(t.sources) if t else [])
    return sorted(seen.values(), key=lambda p: (p.ts is None, p.ts or now_ist(), p.transfer_id))


def confirm_payment(store, transfer_id: str, victim_id: str, by: str, ack: str | None = None) -> Decision:
    by = officer(by)
    t = store.get("transfers", transfer_id)
    if t is None:
        raise ValueError(f"{transfer_id} is not a payment of this case")
    victim = next((v for v in store.all("victims") if v.victim_id == victim_id), None)
    if victim is None:
        raise ValueError(f"{victim_id} is not a victim of this case")
    if ack is not None and ack != victim.ncrp_ack_no:
        raise ValueError(f"acknowledgement {ack} is not {victim_id}'s ({victim.ncrp_ack_no})")
    ack = victim.ncrp_ack_no                              # the victim's own complaint, never another's
    value = dict(zip(SEED_KEYS, (victim_id, ack, t.utr, t.amount_paise, t.from_entity, t.to_entity), strict=True))
    d = _decide(store, DecisionTargetType.seed, transfer_id, DecisionAction.confirm_seed, new=value,
                note=f"confirmed as {victim.name_label}'s payment", by=by, bump=True)   # a name, not V1 (B3)
    log.record(store.case_id, store.revision(), "decision", "confirm_seed",
               f"{by} confirmed the payment of {fmt_rs(t.amount_paise)} (UTR {t.utr or 'none'}) as "
               f"{victim.name_label}'s payment.", counts=(1, 1, 0, 0), actor=Actor.officer, runs_dir=store.runs_dir)
    return d


def stand_in_ack(case_id: str, key: str) -> str:
    """A 14-digit stand-in NCRP acknowledgement number (0000 + 10 digits) for a victim the officer named with no
    complaint: the same for the same case and payment, different between victims and cases."""
    return STAND_IN + str(int(hashlib.sha256(f"{case_id}:{key}".encode()).hexdigest(), 16))[-10:]


def name_victim_payment(store, transfer_id: str, by: str, victim_id: str | None = None, label: str = "") -> Decision:
    """The officer says a payment read from the files is a victim's, where no complaint or trail report says so
    (a bank statement alone, files from outside with no backstory). With victim_id, the payment is confirmed for
    that victim (one person may have paid more than once). Without, a new victim is named: a stand-in NCRP number
    (stand_in_ack, never a portal number) and the officer's label, or the sender's printed name, or "Victim n". The
    Decision is the usual confirmation (seed/confirm_seed, exactly SEED_KEYS); the note keeps the label, which the
    trail reads back (trail._named). The holds then follow the payment as any confirmed victim's payment."""
    if victim_id:
        return confirm_payment(store, transfer_id, victim_id, by)
    by = officer(by)
    t = store.get("transfers", transfer_id)
    if t is None:
        raise ValueError(f"{transfer_id} is not a payment of this case")
    d = store.latest_decisions().get((DecisionTargetType.seed.value, transfer_id))
    if d is not None and d.action == DecisionAction.confirm_seed:
        raise ValueError("this payment is already confirmed as a victim's payment")
    n = len(store.all("victims")) + 1
    printed = next((o.counterparty_raw for o in (store.get("observations", x) for x in t.obs_ids)
                    if o is not None and o.counterparty_raw and t.from_entity.startswith("unknown:")), None)
    label = " ".join(str(label or printed or "").split())[:80] or f"Victim {n}"
    ack = stand_in_ack(store.case_id, transfer_id)
    value = dict(zip(SEED_KEYS, (f"V{n}", ack, t.utr, t.amount_paise, t.from_entity, t.to_entity), strict=True))
    d = _decide(store, DecisionTargetType.seed, transfer_id, DecisionAction.confirm_seed, new=value,
                note=NAMED_VICTIM + label, by=by, bump=True)
    log.record(store.case_id, store.revision(), "decision", "name_victim",
               f"{by} named the payment of {fmt_rs(t.amount_paise)} (UTR {t.utr or 'none'}) as the payment of a "
               f"victim, {label}, with no complaint in the case; stand-in NCRP number {ack} (not a portal number).",
               counts=(1, 1, 0, 0), actor=Actor.officer, runs_dir=store.runs_dir)
    return d


def withdraw_payment(store, transfer_id: str, by: str, note: str = "") -> Decision:
    was = next((p for p in victim_payments(store) if p.transfer_id == transfer_id), None)
    old = None
    if was is not None:
        old = dict(zip(SEED_KEYS, (was.victim_id, was.ack, was.utr, was.amount_paise, was.from_entity,
                                   was.to_entity), strict=True))
    d = _decide(store, DecisionTargetType.seed, transfer_id, DecisionAction.reject, old=old,
                note=note or "not a victim's payment", by=by, bump=True)
    log.record(store.case_id, store.revision(), "decision", "withdraw_seed",
               f"{by} withdrew " + (f"the payment of {fmt_rs(was.amount_paise)} (UTR {was.utr or 'none'})" if was
                                    else "a payment") + " as a victim's payment" + (f": {note}" if note else "") + ".",
               counts=(1, 0, 1, 0), actor=Actor.officer, runs_dir=store.runs_dir)
    return d


# ---------------------------------------------------------------- the rule

def choose_rule(store, rule: Rule, by: str) -> Decision:
    rule = Rule(rule)
    d = _decide(store, DecisionTargetType.rule_choice, RULE_TARGET, DecisionAction.choose_rule,
                new={"rule": rule.value}, note=f"{rule.value.replace('_', '-')} rule recommended to the court",
                by=by, bump=False)
    log.record(store.case_id, store.revision(), "decision", "choose_rule",
               f"{by} recommended the {rule.value.replace('_', '-')} rule to the court for sharing the held money.",
               counts=(1, 1, 0, 0),
               actor=Actor.officer, runs_dir=store.runs_dir)
    return d


def chosen_rule(store) -> Rule | None:
    d = store.latest_decisions().get((DecisionTargetType.rule_choice.value, RULE_TARGET))
    if d is None or not isinstance(d.new_value_json, dict):
        return None
    try:
        return Rule(d.new_value_json.get("rule"))
    except ValueError:
        return None


# ---------------------------------------------------------------- holds

def _payment_seen(t) -> list:
    return [t.utr, t.from_entity, t.to_entity, t.amount_paise, t.ts.isoformat(), t.status.value]


def _now_value(split, transfers) -> dict:
    into = sorted((t for t in transfers if t.to_entity == split.entity_id), key=lambda t: t.transfer_id)
    whose = _whose(split.composition)
    return {"amount_paise": split.hold_paise, "hold_kind": split.hold_kind.value,
            "supporting_transfers": [t.transfer_id for t in into],
            "payments": {t.transfer_id: _payment_seen(t) for t in into}, "composition": whose}


PAYMENT_PARTS = ("UTR", "from", "to", "amount", "time", "status")


def _part_words(n: int, value) -> str:
    if value in (None, ""):
        return "none"
    if n == 3:
        return fmt_rs(int(value))
    if n == 4:
        return fmt_when(datetime.fromisoformat(value))
    return str(value)


def _payment_change(tid: str, was: list, now: list) -> str:
    """'the payment UTR 4351... changed since the approval (time 11:30 on 14 Nov 2026, now 11:35 on ...)'."""
    label = f"UTR {now[0]}" if now[0] else tid
    moved = [f"{name} {_part_words(n, was[n])}, now {_part_words(n, now[n])}"
             for n, name in enumerate(PAYMENT_PARTS) if was[n] != now[n]]
    return f"the payment {label} changed since the approval ({'; '.join(moved)})"


SOURCE_WORDS = {"genuine": "money that is not the victims'", "other": "other senders"}   # review B1


def _what_changed(was: dict, now: dict) -> str | None:
    parts = []
    if was.get("amount_paise") != now["amount_paise"] or was.get("hold_kind") != now["hold_kind"]:
        parts.append(f"approved at {fmt_rs(int(was.get('amount_paise') or 0))} "
                     f"({KIND_WORDS.get(str(was.get('hold_kind')), was.get('hold_kind'))}); now "
                     f"{fmt_rs(now['amount_paise'])} ({KIND_WORDS[now['hold_kind']]})")
    before, after = set(was.get("supporting_transfers") or []), set(now["supporting_transfers"])
    if before != after:
        moved = [f"new: {', '.join(sorted(after - before))}" if after - before else "",
                 f"gone: {', '.join(sorted(before - after))}" if before - after else ""]
        parts.append("the payments into this account changed since the approval ("
                     + "; ".join(m for m in moved if m) + ")")
    was_paid, now_paid = was.get("payments"), now["payments"]
    if isinstance(was_paid, dict):                        # approvals kept since 19 Dec carry each payment as seen
        for tid in sorted(set(was_paid) & set(now_paid)):
            if list(was_paid[tid]) != now_paid[tid]:
                parts.append(_payment_change(tid, list(was_paid[tid]), now_paid[tid]))
    was_whose, now_whose = was.get("composition"), now["composition"]
    if isinstance(was_whose, dict) and was_whose != now_whose and not parts:
        moved = [f"{SOURCE_WORDS.get(k, k)} {fmt_rs(int(was_whose.get(k, 0)))}, now {fmt_rs(now_whose.get(k, 0))}"
                 for k in sorted(set(was_whose) | set(now_whose)) if int(was_whose.get(k, 0)) != now_whose.get(k, 0)]
        parts.append("whose money it is changed since the approval (" + "; ".join(moved) + ")")
    return "; ".join(parts) or None


def _whose(parts) -> dict[str, int]:
    """How much of a hold is the victims' money and how much is not: never which victim (that is the court's)."""
    whose: dict[str, int] = {}
    for part in parts:
        key = part.source if part.source in SOURCE_WORDS else "victims"
        whose[key] = whose.get(key, 0) + part.amount_paise
    return whose


def _old_whose(value: dict) -> dict:
    """An approval kept before 22 Dec named each victim's part: add them up, as holds are approved now."""
    was = value.get("composition")
    if not isinstance(was, dict) or set(was) <= {"victims", *SOURCE_WORDS}:
        return value
    whose: dict[str, int] = {}
    for k, amt in was.items():
        key = k if k in SOURCE_WORDS else "victims"
        whose[key] = whose.get(key, 0) + int(amt or 0)
    return {**value, "composition": whose}


def hold_candidates(store, rule: Rule | None = None) -> list[HoldCandidate]:
    """Each account with money to hold (worked out under HOLD_BASIS unless a rule is given), as the officer left it.
    An approval given under the other rule before 22 Dec still counts: the amounts are the same."""
    rule = Rule(rule) if rule is not None else HOLD_BASIS
    other = Rule.pro_rata if rule == Rule.sequence else Rule.sequence
    latest = store.latest_decisions()
    transfers = store.all("transfers")
    revision = store.revision()
    out = []
    splits = {a.entity_id: a for a in store.all("account_splits", group=rule.value)}
    decided = {tid.split(":", 1)[1] for (tt, tid) in latest
               if tt == DecisionTargetType.hold.value and tid.startswith((f"{rule.value}:", f"{other.value}:"))}
    for entity_id in sorted(set(splits) | decided, key=lambda e: (e not in splits, e)):
        d = (latest.get((DecisionTargetType.hold.value, f"{rule.value}:{entity_id}"))
             or latest.get((DecisionTargetType.hold.value, f"{other.value}:{entity_id}")))
        a = splits.get(entity_id)
        now = _now_value(a, transfers) if a is not None else {"amount_paise": 0, "hold_kind": HoldKind.exact.value,
                                                              "supporting_transfers": []}
        if d is None and now["amount_paise"] == 0:
            continue
        reason = None
        if d is None:
            status = HoldCandidateStatus.proposed
        elif d.action == DecisionAction.reject:
            status = HoldCandidateStatus.rejected
        else:
            reason = _what_changed(_old_whose(d.new_value_json) if isinstance(d.new_value_json, dict) else {}, now)
            if a is None:
                reason = "this account is no longer in the split"
            status = HoldCandidateStatus.stale if reason else HoldCandidateStatus.approved
        out.append(HoldCandidate(hc_id=f"{rule.value}:{entity_id}", case_id=store.case_id, revision=revision,
                                 rule=rule, entity_id=entity_id, amount_paise=now["amount_paise"],
                                 hold_kind=HoldKind(now["hold_kind"]),
                                 supporting_transfers=now["supporting_transfers"], status=status,
                                 stale_reason=reason))
    return out


def _split_or_fail(store, rule: Rule, entity_id: str):
    a = next((x for x in store.all("account_splits", group=Rule(rule).value) if x.entity_id == entity_id), None)
    if a is None:
        raise ValueError(f"{entity_id} has no split under the {Rule(rule).value} rule")
    return a


def approve_hold(store, rule: Rule | None, entity_id: str, by: str, note: str = "",
                 seen: dict | None = None) -> Decision:
    """seen: the amount and kind the officer was shown ({"amount_paise", "hold_kind"}); when the figures changed
    meanwhile (another window, a recompute) nothing is recorded and the officer looks again."""
    rule, by = Rule(rule) if rule is not None else HOLD_BASIS, officer(by)
    a = _split_or_fail(store, rule, entity_id)
    value = _now_value(a, store.all("transfers"))
    if seen is not None and (seen.get("amount_paise"), seen.get("hold_kind")) != (value["amount_paise"],
                                                                                 value["hold_kind"]):
        raise ValueError(f"the figures changed since they were shown: now {fmt_rs(value['amount_paise'])} "
                         f"({KIND_WORDS[value['hold_kind']]}); look again before approving")
    d = _decide(store, DecisionTargetType.hold, f"{rule.value}:{entity_id}", DecisionAction.approve, new=value,
                note=note or "hold approved", by=by, bump=False)
    log.record(store.case_id, store.revision(), "decision", "approve_hold",
               f"{by} approved a hold of {fmt_rs(a.hold_paise)} ({KIND_WORDS[a.hold_kind.value]}) on {entity_id}.",
               counts=(1, 1, 0, 0), actor=Actor.officer,
               runs_dir=store.runs_dir)
    return d


def reject_hold(store, rule: Rule | None, entity_id: str, by: str, note: str = "") -> Decision:
    rule = Rule(rule) if rule is not None else HOLD_BASIS
    d = _decide(store, DecisionTargetType.hold, f"{rule.value}:{entity_id}", DecisionAction.reject,
                note=note or "hold not approved", by=by, bump=False)
    log.record(store.case_id, store.revision(), "decision", "reject_hold",
               f"{by} did not approve a hold on {entity_id}" + (f": {note}" if note else "") + ".",
               counts=(1, 0, 1, 0), actor=Actor.officer,
               runs_dir=store.runs_dir)
    return d


def approved_holds(store) -> list[HoldCandidate]:
    """What the papers are drafted from: the holds that are approved and not stale."""
    return [h for h in hold_candidates(store) if h.status == HoldCandidateStatus.approved]


def record_candidates(store) -> None:
    """Keep both rules' candidates in the store (pipeline.recompute calls this after every split)."""
    for rule in (Rule.sequence, Rule.pro_rata):
        store.replace("hold_candidates", [(h.hc_id, h) for h in hold_candidates(store, rule)], group=rule.value)
