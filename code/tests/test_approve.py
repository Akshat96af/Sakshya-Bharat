"""approve.py: the victims' payments the officer confirms (v2.3 keys), the SOP rule the officer picks, and the holds
the officer approves; an approval goes stale when a later file or correction changes what it was given for."""

from pathlib import Path

import pytest

from sakshya_trail import approve, pipeline, review
from sakshya_trail.contracts import SEED_KEYS, HoldCandidateStatus, Rule

CASES = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"
BY = "SI Synthetic"
M2, M3 = "999200000202", "999200000203"


@pytest.fixture
def c01(tmp_path):
    store, _ = pipeline.run_folder(CASES / "C01", runs_dir=tmp_path)
    yield store
    store.close()


def confirmed(store):
    for p in approve.victim_payments(store):
        approve.confirm_payment(store, p.transfer_id, p.victim_id, BY)
    pipeline.recompute(store)


# ---------------------------------------------------------------- victims' payments

def test_the_proposed_victim_payments_are_listed_with_their_complaints(c01):
    ps = approve.victim_payments(c01)
    assert [(p.transfer_id, p.victim_id, p.ack, p.amount_paise, p.state) for p in ps] == [
        ("T435100000001", "V1", "31511260000101", 2000000, "proposed"),
        ("T435100000005", "V2", "31511260000102", 1500000, "proposed")]


def test_a_confirmation_keeps_exactly_the_six_keys_and_counts_in_the_split(c01):
    d = approve.confirm_payment(c01, "T435100000001", "V1", BY)
    assert tuple(d.new_value_json) == SEED_KEYS and d.new_value_json["amount_paise"] == 2000000
    res = pipeline.recompute(c01)
    assert [len(v.seed_transfer_ids) for v in res.victims] == [1, 0]
    assert [p.state for p in approve.victim_payments(c01)] == ["confirmed", "proposed"]


def test_a_withdrawn_payment_leaves_the_split_and_can_be_confirmed_again(c01):
    confirmed(c01)
    approve.withdraw_payment(c01, "T435100000005", BY, "the complainant paid this to a shop")
    res = pipeline.recompute(c01)
    assert [len(v.seed_transfer_ids) for v in res.victims] == [1, 0]
    p = next(p for p in approve.victim_payments(c01) if p.transfer_id == "T435100000005")
    assert (p.state, p.victim_id) == ("withdrawn", "V2")
    approve.confirm_payment(c01, "T435100000005", "V2", BY)
    assert next(p for p in approve.victim_payments(c01) if p.transfer_id == "T435100000005").state == "confirmed"


# ---------------------------------------------------------------- the rule

def test_no_rule_is_chosen_until_the_officer_picks_one_and_the_latest_counts(c01):
    assert approve.chosen_rule(c01) is None
    approve.choose_rule(c01, Rule.pro_rata, BY)
    approve.choose_rule(c01, Rule.sequence, BY)
    assert approve.chosen_rule(c01) == Rule.sequence


# ---------------------------------------------------------------- holds

def test_holds_are_proposed_for_each_account_with_money_to_hold(c01):
    confirmed(c01)
    hs = approve.hold_candidates(c01, Rule.sequence)
    assert [(h.entity_id, h.amount_paise, h.hold_kind.value, h.status) for h in hs] == [
        (M2, 1900000, "exact", HoldCandidateStatus.proposed), (M3, 200000, "ceiling", HoldCandidateStatus.proposed)]
    assert hs[0].supporting_transfers == ["T435100000003", "T435100000005"]


def test_an_approved_hold_stays_approved_while_nothing_changes(c01):
    confirmed(c01)
    approve.approve_hold(c01, Rule.sequence, M2, BY)
    pipeline.recompute(c01)
    (h,) = [h for h in approve.hold_candidates(c01, Rule.sequence) if h.entity_id == M2]
    assert h.status == HoldCandidateStatus.approved and h.stale_reason is None


def test_an_approved_hold_goes_stale_when_a_later_change_moves_its_amount(c01):
    confirmed(c01)
    approve.approve_hold(c01, Rule.sequence, M2, BY)
    approve.withdraw_payment(c01, "T435100000005", BY, "not a victim payment")
    pipeline.recompute(c01)
    (h,) = [h for h in approve.hold_candidates(c01, Rule.sequence) if h.entity_id == M2]
    assert h.status == HoldCandidateStatus.stale
    assert "Rs 19,000" in h.stale_reason and f"Rs {h.amount_paise // 100:,}" in h.stale_reason


def test_an_approved_hold_goes_stale_when_the_payments_behind_it_change(c01):
    confirmed(c01)
    approve.approve_hold(c01, Rule.sequence, M2, BY)
    for row in ("E01:r11", "E02:r9", "E03:s2:r7"):                   # every row of T435100000003 left out
        review.reject_row(c01, row, BY, "testing: the payment is taken out")
    pipeline.recompute(c01)
    (h,) = [h for h in approve.hold_candidates(c01, Rule.sequence) if h.entity_id == M2]
    assert h.status == HoldCandidateStatus.stale and "payments" in h.stale_reason


def test_a_rejected_hold_stays_rejected(c01):
    confirmed(c01)
    approve.reject_hold(c01, Rule.sequence, M3, BY, "no statement yet; ask the bank first")
    (h,) = [h for h in approve.hold_candidates(c01, Rule.sequence) if h.entity_id == M3]
    assert h.status == HoldCandidateStatus.rejected


def test_holds_need_no_rule_and_an_earlier_approval_under_either_rule_counts(c01):
    confirmed(c01)
    assert approve.chosen_rule(c01) is None
    approve.approve_hold(c01, None, M2, BY)                          # no rule: the hold is the same under both
    approve.approve_hold(c01, Rule.pro_rata, M3, BY)                 # as kept before 22 Dec, under the other rule
    assert [h.entity_id for h in approve.approved_holds(c01)] == [M2, M3]
    approve.choose_rule(c01, Rule.pro_rata, BY)                      # a recommendation to the court: holds unchanged
    assert [h.entity_id for h in approve.approved_holds(c01)] == [M2, M3]
    assert all(h.revision == c01.revision() for h in approve.hold_candidates(c01))


@pytest.mark.parametrize("case", [CASES / c for c in ("C01", "C02", "SOP_ILL1", "SOP_ILL2", "D1_CLEAN", "D2_GAP")]
                         + [CASES.parents[1] / "cases" / "4_messy_files"], ids=lambda p: p.name)
def test_the_amount_to_hold_is_the_same_under_both_rules(case, tmp_path):
    """Why holds need no rule: the holder's own money leaves last under both, so the same victims' money stays."""
    store, _ = pipeline.run_folder(case, runs_dir=tmp_path)
    try:
        pipeline.confirm_proposed_seeds(store, BY)
        pipeline.recompute(store)
        holds = {r: {a.entity_id: (a.hold_paise, a.hold_kind) for a in store.all("account_splits", group=r)}
                 for r in ("sequence", "pro_rata")}
        assert holds["sequence"] == holds["pro_rata"] and holds["sequence"]
    finally:
        store.close()


# ---------------------------------------------------------------- review B fixes (19 Dec)

def _approved_m2(store):
    confirmed(store)
    approve.choose_rule(store, Rule.sequence, BY)
    approve.approve_hold(store, Rule.sequence, M2, BY)
    assert [h.status for h in approve.hold_candidates(store) if h.entity_id == M2] == [HoldCandidateStatus.approved]


def test_an_approval_goes_stale_when_a_payment_into_the_account_changes(c01):
    _approved_m2(c01)
    t = c01.get("transfers", "T435100000005")
    c01.put("transfers", t.transfer_id, t.model_copy(update={"ts": t.ts.replace(minute=35)}), group="trail")
    h = next(h for h in approve.hold_candidates(c01) if h.entity_id == M2)
    assert h.status == HoldCandidateStatus.stale and "435100000005" in h.stale_reason


def test_an_approval_is_for_the_victims_money_not_for_each_victims_share(c01):
    """Moving money between victims leaves the approval as it is (sharing it out is the court's); money that turns
    out not to be the victims' makes it stale."""
    _approved_m2(c01)
    a = next(x for x in c01.all("account_splits", group="sequence") if x.entity_id == M2)
    shared = [p.model_copy(update={"amount_paise": {"V1": 1200000, "V2": 700000}.get(p.source, p.amount_paise)})
              for p in a.composition]
    c01.put("account_splits", f"sequence:{M2}", a.model_copy(update={"composition": shared}), group="sequence")
    h = next(h for h in approve.hold_candidates(c01) if h.entity_id == M2)
    assert h.amount_paise == 1900000 and h.status == HoldCandidateStatus.approved
    moved = [p.model_copy(update={"source": "genuine"}) if p.source == "V2" else p for p in a.composition]
    c01.put("account_splits", f"sequence:{M2}", a.model_copy(update={"composition": moved}), group="sequence")
    h = next(h for h in approve.hold_candidates(c01) if h.entity_id == M2)
    assert h.status == HoldCandidateStatus.stale and "not the victims" in h.stale_reason


def test_an_approval_of_figures_that_changed_meanwhile_is_refused(c01):
    confirmed(c01)
    approve.choose_rule(c01, Rule.sequence, BY)
    with pytest.raises(ValueError, match="changed"):
        approve.approve_hold(c01, Rule.sequence, M2, BY, seen={"amount_paise": 1800000, "hold_kind": "exact"})
    approve.approve_hold(c01, Rule.sequence, M2, BY, seen={"amount_paise": 1900000, "hold_kind": "exact"})


def test_a_confirmation_takes_the_victims_own_acknowledgement(c01):
    with pytest.raises(ValueError, match="acknowledgement"):
        approve.confirm_payment(c01, "T435100000001", "V1", BY, ack="31511260000102")    # V2's
    with pytest.raises(ValueError, match="victim"):
        approve.confirm_payment(c01, "T435100000001", "V9", BY)
    d = approve.confirm_payment(c01, "T435100000001", "V1", BY)
    assert d.new_value_json["ack"] == "31511260000101"


def test_a_payment_follows_its_acknowledgement_when_victim_ids_move(c01):
    from sakshya_trail.common import now_ist
    from sakshya_trail.contracts import Decision
    value = {"victim_id": "V7", "ack": "31511260000101", "utr": "435100000001", "amount_paise": 2000000,
             "from_entity": "999100000101", "to_entity": "999200000201"}
    c01.add_decision(Decision(decision_id="D900", case_id="C01", revision=c01.revision(), target_type="seed",
                              target_id="T435100000001", action="confirm_seed", old_value_json=None,
                              new_value_json=value, note="", decided_at=now_ist(), decided_by=BY))
    p = next(p for p in approve.victim_payments(c01) if p.transfer_id == "T435100000001")
    assert p.victim_id == "V1"


def test_a_blank_officer_name_records_nothing(c01):
    with pytest.raises(ValueError, match="officer"):
        approve.choose_rule(c01, Rule.sequence, "  ")
    assert approve.chosen_rule(c01) is None
