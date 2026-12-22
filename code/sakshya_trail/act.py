"""Where to act first (CONTRACTS ActionItem): the accounts with money to hold under one rule, in the order the
banks should be written to.

    items = act.rank(account_splits, next_notices, transfers, entities)

Order (CONTRACTS, fixed so the scorer is deterministic): the amount to hold, largest first; then the most recent
arrival into the account, newest first; then the entity id. An account with a statement needs a hold notice for the
exact amount; one with no statement yet is an upper limit and needs a notice to its bank. A next-bank notice for an
account that has no split of its own is ranked the same way, as an upper limit. Accounts with nothing to hold are
left out. Reversed and failed payments are not arrivals.
"""

from sakshya_trail.contracts import (
    AccountSplit,
    ActionItem,
    Entity,
    HoldKind,
    NextNotice,
    PaperNeeded,
    Transfer,
    TxnStatus,
)

PAPER = {HoldKind.exact: PaperNeeded.hold_notice, HoldKind.ceiling: PaperNeeded.next_bank_notice}


def rank(account_splits: list[AccountSplit], next_notices: list[NextNotice], transfers: list[Transfer],
         entities: list[Entity] = ()) -> list[ActionItem]:
    banks = {e.entity_id: e.bank for e in entities}
    banks.update({n.entity_id: banks.get(n.entity_id) or n.bank for n in next_notices})
    arrivals: dict = {}
    for t in transfers:
        if t.status == TxnStatus.ok and (t.to_entity not in arrivals or t.ts > arrivals[t.to_entity]):
            arrivals[t.to_entity] = t.ts
    rows = []
    for a in account_splits:
        if a.hold_paise > 0 and a.entity_id in arrivals:
            rows.append((a.entity_id, a.hold_paise, a.hold_kind, a.sources, a.case_id, a.revision, a.rule))
    have = {r[0] for r in rows} | {a.entity_id for a in account_splits}
    for n in next_notices:
        if n.entity_id not in have and n.ceiling_paise > 0 and n.entity_id in arrivals:
            rows.append((n.entity_id, n.ceiling_paise, HoldKind.ceiling, n.sources, n.case_id, n.revision, n.rule))
    rows.sort(key=lambda r: (-r[1], -arrivals[r[0]].timestamp(), r[0]))
    return [ActionItem(case_id=case_id, revision=revision, rule=rule, rank=n, entity_id=entity_id,
                       bank=banks.get(entity_id), amount_paise=amount, kind=kind, last_arrival_ts=arrivals[entity_id],
                       paper_needed=PAPER[kind], draft_id=None, sources=list(sources))
            for n, (entity_id, amount, kind, sources, case_id, revision, rule) in enumerate(rows, 1)]
