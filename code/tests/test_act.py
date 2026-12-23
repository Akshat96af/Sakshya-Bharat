"""Where to act first (CONTRACTS ActionItem, act.rank): amount desc, then most recent arrival desc, then entity id.

Run: pytest -q tests/test_act.py
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from sakshya_trail import act, pipeline
from sakshya_trail.contracts import (
    IST,
    AccountSplit,
    HoldKind,
    NextNotice,
    PaperNeeded,
    Rule,
    Source,
    SourceAmount,
    Transfer,
    TxnStatus,
    TxnType,
)

CASES = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"
TRUTH = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "truth"
T0 = datetime(2026, 11, 14, 10, 0, tzinfo=IST)


def _split(entity_id, hold, kind=HoldKind.exact, rule=Rule.sequence):
    return AccountSplit(case_id="T", revision=3, rule=rule, entity_id=entity_id,
                        composition=[SourceAmount(source="V1", amount_paise=hold)], hold_paise=hold, hold_kind=kind,
                        observed_balance_paise=hold if kind == HoldKind.exact else None, cashed_out=[], working=[],
                        sources=[Source(evidence_id="E01", file="s.csv", sha256="a" * 64, row=9)])


def _in(tid, to, minutes, status=TxnStatus.ok):
    ts = T0 + timedelta(minutes=minutes)
    return Transfer(transfer_id=tid, case_id="T", utr=tid, from_entity="V1acct", to_entity=to, amount_paise=100,
                    ts=ts, txn_type=TxnType.UPI, status=status, order_key=(ts, 1), obs_ids=[], sources=[],
                    trail_report_match="matched", seen_in="both")


@pytest.mark.parametrize("case", ["C01", "SOP_ILL1", "SOP_ILL2"])
def test_rank_gives_the_truth_files_action_order(case, tmp_path):
    store, _ = pipeline.run_folder(CASES / case, runs_dir=tmp_path)
    with store:
        pipeline.confirm_proposed_seeds(store, decided_by="test")
        pipeline.recompute(store)
        want = json.loads((TRUTH / f"{case}.json").read_text(encoding="utf-8"))["action_order"]
        for rule in (Rule.sequence, Rule.pro_rata):
            items = act.rank(store.all("account_splits", group=rule.value), store.all("next_notices", group=rule.value),
                             store.all("transfers"), store.all("entities"))
            assert [i.entity_id for i in items] == want, rule
            assert [i.rank for i in items] == list(range(1, len(items) + 1))
            assert all(i.rule == rule and i.revision == store.revision() for i in items)


def test_c01_items_carry_bank_kind_paper_and_last_arrival(tmp_path):
    store, _ = pipeline.run_folder(CASES / "C01", runs_dir=tmp_path)
    with store:
        pipeline.confirm_proposed_seeds(store, decided_by="test")
        pipeline.recompute(store)
        first, second = act.rank(store.all("account_splits", group="sequence"),
                                 store.all("next_notices", group="sequence"), store.all("transfers"),
                                 store.all("entities"))
    assert (first.entity_id, first.bank, first.amount_paise, first.kind, first.paper_needed) == (
        "999200000202", "ICICI Bank", 1900000, HoldKind.exact, PaperNeeded.hold_notice)
    assert first.last_arrival_ts == datetime(2026, 11, 14, 11, 30, tzinfo=IST)       # V2's NEFT, the later of two
    assert (second.entity_id, second.bank, second.amount_paise, second.kind, second.paper_needed) == (
        "999200000203", "HDFC Bank", 200000, HoldKind.ceiling, PaperNeeded.next_bank_notice)
    assert first.sources and second.sources


def test_equal_amounts_put_the_latest_arrival_first_then_the_entity_id():
    splits = [_split("B", 500), _split("A", 500), _split("C", 500), _split("D", 900)]
    transfers = [_in("t1", "A", 5), _in("t2", "B", 30), _in("t3", "C", 5), _in("t4", "D", 1)]
    assert [i.entity_id for i in act.rank(splits, [], transfers)] == ["D", "B", "A", "C"]


def test_zero_holds_are_left_out_and_reversed_payments_are_not_arrivals():
    splits = [_split("A", 0), _split("B", 300)]
    transfers = [_in("t1", "B", 5), _in("t2", "B", 50, status=TxnStatus.reversed)]
    items = act.rank(splits, [], transfers)
    assert [i.entity_id for i in items] == ["B"]
    assert items[0].last_arrival_ts == T0 + timedelta(minutes=5)


def test_a_next_bank_notice_without_a_split_is_ranked_as_an_upper_limit():
    notice = NextNotice(case_id="T", revision=3, rule=Rule.sequence, entity_id="N", bank="Next Bank",
                        ceiling_paise=700, per_victim=[], utrs=["t9"], transfer_ids=["t9"],
                        sources=[Source(evidence_id="E03", file="r.xlsx", sha256="b" * 64, row=5)])
    items = act.rank([_split("A", 300)], [notice], [_in("t1", "A", 5), _in("t9", "N", 9)])
    assert [(i.entity_id, i.kind, i.paper_needed, i.bank) for i in items] == [
        ("N", HoldKind.ceiling, PaperNeeded.next_bank_notice, "Next Bank"),
        ("A", HoldKind.exact, PaperNeeded.hold_notice, None)]
