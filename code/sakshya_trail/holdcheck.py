"""holdcheck: the bank's own holds against the victim money, per account (brief WP1).

    holds = holdcheck.compare(rows, entities, splits)   pure: one BankHold per account the trail report holds money in
    checks = holdcheck.checks(holds, case_id, revision) REPORT_HOLD_DIFFERS (warn) for each account that differs
    holds = holdcheck.run(store, rows, entities, splits)  pipeline.recompute, after the split: compares and keeps the
                                                        checks in group "holdcheck"
    holds = holdcheck.for_case(store)                   the same comparison from the store as it stands (papers, site)

Why: banks often freeze the whole balance on an NCRP complaint, the holder's own money too, and courts lift freezes
that go beyond the money traced. The trail report says what the bank holds ("Transaction put on hold" rows, one per
complaint); the split says how much of each account is the victims' money. This module puts the two side by side:

  bank holds more    "Rs 37,000 above the victim money is frozen": the rest is the holder's own or other money;
                     once the officer approves the hold, the papers ask the bank to release it (hold_release_request)
  bank holds less    "Rs 4,000 of victim money is not held": the s.106(1) notice asks for the full victim money
  no statement       the split gives a ceiling (the most that can be victim money): flagged only when the bank holds
                     more than the ceiling; holding less is expected while the statement is awaited
  not in the trail   a hold on an account no victim money is traced to: named, never compared (the account may belong
                     to another complaint, or a payment into it is missing from the files)

A difference of Rs 1 or less counts as the same. The bank's holds are the sum of the account's hold rows as the
officer left them (a rejected row is left out, a corrected amount is used). The victim money is the split's hold under
approve.HOLD_BASIS: the amount held is the same under both SOP rules. The check only flags: it changes no money figure,
no hold and no approval. Each check names the hold rows it rests on (file, sheet, row, sha256).

    python -m sakshya_trail.holdcheck data/cases/5_holds_and_links     prints each account's comparison
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from sakshya_trail.common import make_check
from sakshya_trail.contracts import CheckCode, CheckStage, Observation, ReportRowKind, Severity
from sakshya_trail.fmt import fmt_rs

RUPEE = 100                       # a difference of Rs 1 or less is the same hold
GROUP = "holdcheck"
SITUATIONS = ("over", "under", "equal", "above_ceiling", "within_ceiling", "not_in_trail", "no_amount")
FLAGGED = frozenset({"over", "under", "above_ceiling", "not_in_trail", "no_amount"})
RELEASE = frozenset({"over", "above_ceiling"})    # the bank holds money that is not the victims': it can be released


@dataclass
class BankHold:
    """One account the trail report holds money in, against the victim money the split leaves there."""
    account: str                         # as the hold rows print it (digits only when it is a number)
    entity_id: str | None                # the trail's account; None when no account of the trail matches
    bank: str | None
    rows: list = field(default_factory=list)          # the hold rows (Observations), in file and row order
    bank_holds_paise: int | None = None  # the sum of the rows; None when a row prints no amount
    victim_paise: int | None = None      # the split's hold; None when no victim money is traced to the account
    hold_kind: str | None = None         # "exact" (a statement was read) or "ceiling" (no statement yet)
    situation: str = "equal"

    @property
    def difference_paise(self) -> int | None:
        """Bank holds minus victim money: above zero the bank holds more, below zero less."""
        if self.bank_holds_paise is None or self.victim_paise is None:
            return None
        return self.bank_holds_paise - self.victim_paise

    @property
    def release_paise(self) -> int:
        """The money the bank may be asked to release: what it holds above the victim money (or the ceiling)."""
        return self.difference_paise if self.situation in RELEASE else 0

    @property
    def sources(self) -> list:
        return [o.source for o in self.rows]


def _key(value: str | None) -> str:
    """Account numbers as digits only, UPI IDs in lower case (how a printed row is matched to the trail)."""
    text = (value or "").strip()
    digits = re.sub(r"[\s-]", "", text)
    return digits if digits.isdigit() else text.lower()


def _is_hold(o) -> bool:
    return o.report_row_kind == ReportRowKind.transaction_put_on_hold


def _row_key(o) -> tuple:
    s = o.source
    return s.file, s.sheet or "", s.row or 0, o.obs_id


def compare(rows, entities, splits) -> list[BankHold]:
    """rows: the observations as the officer left them (review.rows_as_decided); only the trail report's hold rows
    are used. entities: the trail's accounts. splits: the AccountSplits under approve.HOLD_BASIS. One BankHold per
    account held, in account order."""
    owner: dict[str, object] = {}
    for e in entities:
        for name in (e.entity_id, *e.accounts, *e.upi_ids):
            owner.setdefault(_key(name), e)
    by_entity = {a.entity_id: a for a in splits}
    grouped: dict[str, list] = {}
    for o in rows:
        if _is_hold(o):
            acct = o.claim_payer_acct or o.claim_payer_upi
            grouped.setdefault(_key(acct) or "not printed", []).append(o)
    out = []
    for acct in sorted(grouped):
        held = sorted(grouped[acct], key=_row_key)
        e = owner.get(acct)
        a = by_entity.get(e.entity_id) if e is not None else None
        bank = (e.bank if e is not None else None) or next(((o.raw or {}).get("bank") for o in held
                                                             if (getattr(o, "raw", None) or {}).get("bank")), None)
        h = BankHold(account=acct, entity_id=e.entity_id if e is not None else None, bank=bank, rows=held)
        amounts = [o.amount_paise for o in held]
        h.bank_holds_paise = None if any(x is None for x in amounts) else sum(amounts)
        if a is not None:
            h.victim_paise, h.hold_kind = a.hold_paise, a.hold_kind.value
        h.situation = _situation(h)
        out.append(h)
    return out


def _situation(h: BankHold) -> str:
    if h.victim_paise is None:
        return "not_in_trail"
    if h.bank_holds_paise is None:
        return "no_amount"
    diff = h.difference_paise
    if h.hold_kind == "ceiling":
        return "above_ceiling" if diff > RUPEE else "within_ceiling"
    if abs(diff) <= RUPEE:
        return "equal"
    return "over" if diff > 0 else "under"


def rows_text(h: BankHold) -> str:
    """"31511260000503.xlsx row 6, 31511260000504.xlsx row 5": where the bank's holds were read."""
    return ", ".join(f"{Path(o.source.file).name}" + (f" row {o.source.row}" if o.source.row else "")
                     + (f" page {o.source.page}" if o.source.page and not o.source.row else "") for o in h.rows)


def _where(h: BankHold) -> str:
    return f"Account {h.account}" + (f" ({h.bank})" if h.bank else "")


def _words(h: BankHold) -> tuple[str, str, str]:
    """(message, likely cause, what to do) for a flagged account."""
    rows, diff, where = rows_text(h), h.difference_paise, _where(h)
    if h.situation == "over":
        return ((f"{where}: {fmt_rs(diff)} above the victim money is frozen (bank holds {fmt_rs(h.bank_holds_paise)}, "
                f"victim money {fmt_rs(h.victim_paise)}); it is the holder's own or other money (trail report "
                f"{rows})."),
                "the bank froze more than the victims' money traced to the account (often the whole balance)",
                (f"Check the trail report rows. Once the hold is approved in step 4, the papers include a request to "
                f"the bank to release {fmt_rs(diff)} and keep {fmt_rs(h.victim_paise)} on hold."))
    if h.situation == "under":
        return ((f"{where}: {fmt_rs(-diff)} of victim money is not held (bank holds {fmt_rs(h.bank_holds_paise)}, "
                f"victim money {fmt_rs(h.victim_paise)}) (trail report {rows})."),
                "the bank's hold was placed before all the victims' money was traced, or on a part of it only",
                (f"Approve the hold in step 4: the s.106(1) notice to the bank asks it to hold the full "
                f"{fmt_rs(h.victim_paise)} of victim money."))
    if h.situation == "above_ceiling":
        return ((f"{where} has no statement: the bank holds {fmt_rs(h.bank_holds_paise)}, above the ceiling of "
                f"{fmt_rs(h.victim_paise)} by {fmt_rs(diff)} (trail report {rows}). The ceiling is the most victim "
                "money that can be there."),
                "the bank froze more than the victims' money sent into the account",
                (f"Ask the bank for the statement. Once the hold is approved in step 4, the papers include a request "
                f"to release the {fmt_rs(diff)} above the ceiling."))
    if h.situation == "not_in_trail":
        amount = fmt_rs(h.bank_holds_paise) if h.bank_holds_paise is not None else "an amount not printed"
        return ((f"{where}: the bank reports a hold of {amount} (trail report {rows}), but no victim money is traced "
                "to this account in the case, so the hold is not compared."),
                ("the account belongs to another complaint, its number is printed differently, or a payment into it "
                "is missing from the files"),
                ("Check the account number on the row against the money trail. No paper asks anything about this "
                "hold."))
    return ((f"{where}: a hold row prints no amount (trail report {rows}), so the bank's hold is not compared with "
            f"the victim money ({fmt_rs(h.victim_paise)})."),
            "the amount cell of the trail report row is empty or could not be read",
            "Read the row in the trail report and correct its amount in step 2, Readings.")


def checks(holds: list[BankHold], case_id: str, revision: int) -> list:
    """REPORT_HOLD_DIFFERS (warn) for each flagged account, naming its hold rows."""
    out = []
    for h in holds:
        if h.situation not in FLAGGED:
            continue
        message, cause, todo = _words(h)
        confs = [c for o in h.rows for k, c in (getattr(o, "fields_conf", None) or {}).items() if k == "amount_paise"]
        out.append(make_check(
            f"holdcheck-{h.account}", case_id, revision, CheckStage.split, CheckCode.REPORT_HOLD_DIFFERS,
            Severity.warn, message, cause, todo,
            expected={"victim_money_paise": h.victim_paise, "hold_kind": h.hold_kind},
            observed={"account": h.account, "bank_holds_paise": h.bank_holds_paise,
                      "difference_paise": h.difference_paise, "situation": h.situation,
                      "rows": [{"file": o.source.file, "sheet": o.source.sheet, "row": o.source.row,
                                "amount_paise": o.amount_paise} for o in h.rows]},
            obs_ids=[o.obs_id for o in h.rows], entity_ids=[h.entity_id] if h.entity_id else [],
            sources=h.sources, confidence=min(confs, default=1.0)))
    return out


def run(store, rows: list[Observation], entities, splits) -> list[BankHold]:
    """Compare and keep the checks in group "holdcheck" (pipeline.recompute, after the split). Never raises: an
    internal error becomes one MODULE_ERROR check naming the step (D-23)."""
    try:
        holds = compare(rows, entities, splits)
        found = checks(holds, store.case_id, store.revision())
    except Exception as exc:  # noqa: BLE001 - D-23: never crash; the error becomes a check naming the step
        holds, found = [], [make_check(
            "holdcheck-error", store.case_id, store.revision(), CheckStage.system, CheckCode.MODULE_ERROR,
            Severity.serious, f"The bank hold check stopped on an internal error: {type(exc).__name__}: "
                              f"{str(exc)[:200]}. The bank's holds were not compared.",
            "a fault in sakshya_trail/holdcheck.py or an input it does not handle",
            "Keep working on the other steps; report this message with the case files.")]
    store.replace("checks", [(k.check_id, k) for k in found], group=GROUP)
    return holds


def for_case(store) -> list[BankHold]:
    """The comparison from the store as it stands: the rows as the officer left them, the trail's accounts and the
    split under approve.HOLD_BASIS (for the papers and the website)."""
    from sakshya_trail import approve, review
    rows, _ = review.rows_as_decided(store)
    return compare(rows, store.all("entities"), store.all("account_splits", group=approve.HOLD_BASIS.value))


def summary(holds: list[BankHold]) -> str:
    """One sentence for the process log: how many accounts the bank holds money in, and which differ."""
    differ = [h for h in holds if h.situation in FLAGGED]
    said = {"above_ceiling": "above the ceiling", "not_in_trail": "not in the trail", "no_amount": "no amount"}
    return (f"Bank holds in the trail report compared with the victim money on {len(holds)} account(s): "
            + (f"{len(differ)} differ ("
               + ", ".join(f"{h.account} {said.get(h.situation, h.situation)}" for h in differ) + ")."
               if differ else "none differs."))


def main(argv=None) -> int:
    import argparse
    import tempfile

    from sakshya_trail import pipeline
    ap = argparse.ArgumentParser(prog="python -m sakshya_trail.holdcheck", description=__doc__.splitlines()[0])
    ap.add_argument("case_dir")
    args = ap.parse_args(argv)
    store, _ = pipeline.run_folder(args.case_dir, runs_dir=Path(tempfile.mkdtemp(prefix="holdcheck_")))
    with store:
        if pipeline.confirm_proposed_seeds(store, decided_by="command line (holdcheck)"):
            pipeline.recompute(store)
        holds = for_case(store)
        if not holds:
            print("No 'Transaction put on hold' row in the trail reports.")
        for h in holds:
            print(f"{h.account} ({h.bank or 'bank not known'}): bank holds "
                  f"{fmt_rs(h.bank_holds_paise) if h.bank_holds_paise is not None else 'not printed'}, victim money "
                  f"{fmt_rs(h.victim_paise) if h.victim_paise is not None else 'none traced'}"
                  f"{' (up to)' if h.hold_kind == 'ceiling' else ''}: {h.situation} [{rows_text(h)}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
