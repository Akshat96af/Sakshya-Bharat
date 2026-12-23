"""Tests for the split engine (sakshya_trail.split), written before the engine.

Expected figures come from the SOP on NCRP-CFCFRMS (MHA, 2 Jan 2026), Annexure V, printed pages 93-96
of 98 (PDF pages 95-98), and from design v3 section 6.5.1 and Part B6; none is computed with the code
under test. How the SOP tables were rebuilt as transaction sequences, and every difference, is in
SOP_NOTES.md. Rules under test: D-14 (victim money out first, the holder's own last, under both rules),
rolling pro-rata and most-recent-first sequence (leader's answers, 17 Dec), L6 (other money), D-20
(exits, bank charges, reversals), ceilings for accounts with no statement, D-21 (same-time ties).
"""

import random
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sakshya_trail import contracts as c
from sakshya_trail import split
from sakshya_trail.fmt import fmt_rs

IST = timezone(timedelta(hours=5, minutes=30))
CODE_DIR = Path(__file__).resolve().parents[1]
CASE = "T"
SHA = "a" * 64
RULES = ["sequence", "pro_rata"]


# ---------------------------------------------------------------- builders (inputs only, no answers)

def rs(rupees: int) -> int:
    return rupees * 100


def at(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=IST)


def ent(eid, cls="mule", bank="Test Bank"):
    return c.Entity(entity_id=eid, accounts=[f"ACC_{eid}"], upi_ids=[], names=[], bank=bank, party_class=cls,
                    layer=None, party_class_conf=1.0, linked_by_utrs=[])


def stmt(eid, opening, closing, start="2024-12-01", end="2024-12-31"):
    return c.Statement(statement_id=f"S_{eid}", evidence_id=f"E_{eid}", owner_acct=f"ACC_{eid}", bank="Test Bank",
                       period_start=start, period_end=end, opening_balance_paise=opening,
                       closing_balance_paise=closing, row_count=1, layout="known:test")


def tr(tid, frm, to, paise, when, row, *, exit_type=None, status="ok", utr="auto", disputed=None, txn_type="UPI"):
    t = at(when)
    if utr == "auto":
        utr = None if exit_type else f"UTR{tid}"
    return c.Transfer(transfer_id=tid, case_id=CASE, utr=utr, from_entity=frm, to_entity=to, amount_paise=paise,
                      ts=t, ts_ref=None, txn_type=txn_type, exit_type=exit_type, status=status, order_key=(t, row),
                      obs_ids=[], sources=[c.Source(evidence_id="E1", file="case.csv", sha256=SHA, row=row)],
                      layer=None, layer_source=None, report_row_kind=None, report_disputed_paise=disputed,
                      trail_report_match="matched", seen_in="both")


def vic(vid, label, seeds, gross, net=None, n=1):
    return c.Victim(victim_id=vid, case_id=CASE, name_label=label, complaint_evidence_id=None,
                    ncrp_ack_no=f"3151224{n:07d}", state="Uttarakhand", loss_gross_paise=gross,
                    loss_net_paise=gross if net is None else net, loss_reasons=[], already_restored_paise=0,
                    seed_transfer_ids=seeds)


def sop_ill1():
    """SOP Annexure V Illustration 1 (sequence), printed p. 93-94: the mule's statement on 14-15.12.2024."""
    entities = [ent("VA", "victim"), ent("VB", "victim"), ent("VC", "victim"), ent("M"), ent("NEXT1"), ent("NEXT2")]
    statements = [stmt("M", rs(873), rs(158873), "2024-12-14", "2024-12-15")]
    transfers = [
        tr("T1", "VA", "M", rs(97000), "2024-12-15 13:02", 2),
        tr("T2", "M", "NEXT1", rs(97000), "2024-12-15 13:09", 3),
        tr("T3", "VB", "M", rs(58000), "2024-12-15 14:17", 4),
        tr("T4", "M", "NEXT2", rs(50000), "2024-12-15 14:22", 5),
        tr("T5", "VC", "M", rs(150000), "2024-12-15 15:11", 6),
    ]
    victims = [vic("A", "Victim A", ["T1"], rs(97000), n=1), vic("B", "Victim B", ["T3"], rs(58000), n=2),
               vic("C", "Victim C", ["T5"], rs(150000), n=3)]
    return transfers, victims, entities, statements


ILL2_CREDITS = [("V", "VV", 85326, "12:20"), ("W", "VW", 38443, "12:51"), ("X", "VX", 50000, "13:23"),
                ("Y", "VY", 50000, "13:55"), ("Z", "VZ", 30000, "14:30")]


def sop_ill2():
    """SOP Annexure V Illustration 2 (pro-rata), printed p. 95-96: five credits, one debit, then the freeze."""
    entities = [ent(e, "victim") for _, e, _, _ in ILL2_CREDITS] + [ent("M"), ent("NEXT1")]
    statements = [stmt("M", 0, rs(206543), "2024-12-15", "2024-12-15")]
    transfers = [tr(f"T{i}", e, "M", rs(amt), f"2024-12-15 {hm}", i)
                 for i, (_, e, amt, hm) in enumerate(ILL2_CREDITS, 1)]
    transfers.append(tr("T6", "M", "NEXT1", rs(47226), "2024-12-15 15:06", 6))
    victims = [vic(v, f"Victim {v}", [f"T{i}"], rs(amt), n=i) for i, (v, _, amt, _) in enumerate(ILL2_CREDITS, 1)]
    return transfers, victims, entities, statements


def c01():
    """Design v3 section 6.5.1 + Part B6: M1 (own Rs 5,000) gets V1's Rs 20,000; ATM Rs 8,000, M2 Rs 10,000,
    M3 Rs 4,000 (no statement); M2 (own Rs 1,000) gets V2's Rs 15,000, then loses Rs 6,000 by AePS."""
    entities = [ent("V1E", "victim"), ent("V2E", "victim"), ent("M1"), ent("M2"), ent("M3", bank="HDFC"),
                ent("ATM1", "cashout_point"), ent("AEPS1", "cashout_point")]
    statements = [stmt("M1", rs(5000), rs(3000), "2026-11-01", "2026-11-30"),
                  stmt("M2", rs(1000), rs(20000), "2026-11-01", "2026-11-30")]
    transfers = [
        tr("T1", "V1E", "M1", rs(20000), "2026-11-14 10:00", 1),
        tr("T2", "M1", "ATM1", rs(8000), "2026-11-14 10:20", 2, exit_type="atm", txn_type="ATM"),
        tr("T3", "M1", "M2", rs(10000), "2026-11-14 10:40", 3),
        tr("T4", "M1", "M3", rs(4000), "2026-11-14 11:00", 4, txn_type="IMPS"),
        tr("T5", "V2E", "M2", rs(15000), "2026-11-14 11:30", 5),
        tr("T6", "M2", "AEPS1", rs(6000), "2026-11-14 12:00", 6, exit_type="aeps", txn_type="AEPS"),
    ]
    victims = [vic("V1", "Victim 1", ["T1"], rs(20000), n=1), vic("V2", "Victim 2", ["T5"], rs(15000), n=2)]
    return transfers, victims, entities, statements


def run(case, rule, **kw):
    return split.run(*case, rule, **kw)


def run_checks(case, rule, **kw):
    return split.run_with_checks(*case, rule, **kw)


def by_entity(splits):
    return {s.entity_id: s for s in splits}


def by_victim(shares):
    return {s.victim_id: s for s in shares}


def comp(account_split):
    return {x.source: x.amount_paise for x in account_split.composition}


def codes(checks):
    return [k.code for k in checks]


# ---------------------------------------------------------------- SOP Annexure V Illustration 1 (sequence)

@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("order", ["most_recent_first", "oldest_first"])
def test_sop_ill1_restoration_is_a_0_b_8000_c_150000(rule, order):
    _, shares, _ = run(sop_ill1(), rule, victim_order=order)
    assert {v: s.total_paise for v, s in by_victim(shares).items()} == {"A": 0, "B": rs(8000), "C": rs(150000)}


@pytest.mark.parametrize("rule", RULES)
def test_sop_ill1_opening_balance_of_873_never_goes_to_a_victim(rule):
    splits, shares, _ = run(sop_ill1(), rule)
    m = by_entity(splits)["M"]
    assert comp(m) == {"B": rs(8000), "C": rs(150000), c.GENUINE: rs(873)}
    assert (m.hold_paise, m.hold_kind, m.observed_balance_paise) == (rs(158000), "exact", rs(158873))
    assert sum(s.total_paise for s in shares) == rs(158000)


def test_sop_ill1_working_log_explains_each_debit_in_words():
    splits, _, _ = run(sop_ill1(), "sequence")
    lines = " | ".join(by_entity(splits)["M"].working)
    assert "Rs 50,000 left at 14:22" in lines
    assert "Victim B's Rs 58,000 credit at 14:17" in lines
    assert "leaving Rs 8,000 for Victim B" in lines
    assert "Opening balance Rs 873" in lines


# ---------------------------------------------------------------- SOP Annexure V Illustration 2 (pro-rata)

def test_sop_ill2_pro_rata_shares_match_the_sop_to_the_paisa():
    _, shares, _ = run(sop_ill2(), "pro_rata")
    got = {v: s.total_paise for v, s in by_victim(shares).items()}
    # 69,446.97  31,288.82  40,695.08  40,695.08  24,417.05  (SOP Ill. 2 action summary)
    assert got == {"V": 6944697, "W": 3128882, "X": 4069508, "Y": 4069508, "Z": 2441705}
    assert sum(got.values()) == rs(206543)


def test_sop_ill2_pro_rata_holds_exactly_the_frozen_balance():
    splits, _, _ = run(sop_ill2(), "pro_rata")
    m = by_entity(splits)["M"]
    assert m.hold_paise == m.observed_balance_paise == rs(206543)


def test_sop_ill2_under_sequence_most_recent_credit_goes_out_first():
    _, shares, _ = run(sop_ill2(), "sequence", victim_order="most_recent_first")
    got = {v: s.total_paise for v, s in by_victim(shares).items()}
    assert got == {"V": rs(85326), "W": rs(38443), "X": rs(50000), "Y": rs(32774), "Z": 0}


def test_sop_ill2_under_sequence_oldest_first_setting():
    _, shares, _ = run(sop_ill2(), "sequence", victim_order="oldest_first")
    got = {v: s.total_paise for v, s in by_victim(shares).items()}
    assert got == {"V": rs(38100), "W": rs(38443), "X": rs(50000), "Y": rs(50000), "Z": rs(30000)}


# ---------------------------------------------------------------- C01: design 6.5.1 + B6 (dissipation)

def test_c01_sequence_m2_holds_v1_10000_and_v2_9000():
    splits, _, _ = run(c01(), "sequence")
    m2 = by_entity(splits)["M2"]
    assert comp(m2) == {"V1": rs(10000), "V2": rs(9000), c.GENUINE: rs(1000)}
    assert (m2.hold_paise, m2.hold_kind, m2.observed_balance_paise) == (rs(19000), "exact", rs(20000))


def test_c01_pro_rata_m2_holds_v1_7600_and_v2_11400():
    splits, _, _ = run(c01(), "pro_rata")
    m2 = by_entity(splits)["M2"]
    assert comp(m2) == {"V1": rs(7600), "V2": rs(11400), c.GENUINE: rs(1000)}
    assert m2.hold_paise == rs(19000)


@pytest.mark.parametrize("rule", RULES)
def test_c01_m1_holds_nothing_and_keeps_its_own_3000(rule):
    splits, _, _ = run(c01(), rule)
    m1 = by_entity(splits)["M1"]
    assert comp(m1) == {c.GENUINE: rs(3000)}
    assert (m1.hold_paise, m1.observed_balance_paise) == (0, rs(3000))


@pytest.mark.parametrize("rule", RULES)
def test_c01_m3_has_no_statement_so_a_ceiling_and_a_next_bank_notice_of_2000(rule):
    splits, _, notices = run(c01(), rule)
    m3 = by_entity(splits)["M3"]
    assert (m3.hold_paise, m3.hold_kind, m3.observed_balance_paise) == (rs(2000), "ceiling", None)
    assert comp(m3) == {"V1": rs(2000), c.GENUINE: rs(2000)}          # Rs 2,000 victim + Rs 2,000 of M1's own
    (n,) = notices
    assert (n.entity_id, n.bank, n.ceiling_paise) == ("M3", "HDFC", rs(2000))
    assert [(x.victim_id, x.amount_paise) for x in n.per_victim] == [("V1", rs(2000))]
    assert (n.utrs, n.transfer_ids, n.rule) == (["UTRT4"], ["T4"], rule)


@pytest.mark.parametrize("rule, want", [
    ("sequence", {"V1": (rs(10000), rs(8000), rs(2000)), "V2": (rs(9000), rs(6000), 0)}),
    ("pro_rata", {"V1": (rs(7600), rs(10400), rs(2000)), "V2": (rs(11400), rs(3600), 0)}),
])
def test_c01_victim_shares_with_cash_outs_and_ceilings(rule, want):
    _, shares, _ = run(c01(), rule)
    got = {v: (s.total_paise, s.cashed_out_paise, s.ceiling_paise) for v, s in by_victim(shares).items()}
    assert got == want
    assert [(e.entity_id, e.amount_paise) for e in by_victim(shares)["V1"].per_account] == [("M2", want["V1"][0])]


@pytest.mark.parametrize("rule", RULES)
def test_c01_cash_outs_are_listed_with_their_exit(rule):
    splits, _, _ = run(c01(), rule)
    s = by_entity(splits)
    assert [(x.source, x.amount_paise, x.transfer_id, x.exit_type) for x in s["M1"].cashed_out] == \
        [("V1", rs(8000), "T2", "atm")]
    m2 = sorted((x.source, x.amount_paise, x.transfer_id, x.exit_type) for x in s["M2"].cashed_out)
    if rule == "sequence":
        assert m2 == [("V2", rs(6000), "T6", "aeps")]
    else:
        assert m2 == [("V1", rs(2400), "T6", "aeps"), ("V2", rs(3600), "T6", "aeps")]
    assert "ATM1" not in s and "AEPS1" not in s                       # an exit ends the branch


@pytest.mark.parametrize("rule", RULES)
def test_c01_every_rupee_of_each_victim_is_accounted_for(rule):
    case = c01()
    _, shares, _ = run(case, rule)
    seeds = {"V1": rs(20000), "V2": rs(15000)}
    assert [s.victim_id for s in shares] == ["V1", "V2"]                      # every victim, once
    for v, s in by_victim(shares).items():
        assert s.total_paise + s.cashed_out_paise + s.ceiling_paise == seeds[v]


@pytest.mark.parametrize("rule", RULES)
def test_c01_raises_no_serious_split_check(rule):
    *_, checks = run_checks(c01(), rule)
    assert [k for k in checks if k.severity == "serious"] == []


# ---------------------------------------------------------------- D-14 and how money is tagged

def _three_debits_case():
    entities = [ent("VE", "victim"), ent("M"), ent("OUT", "genuine"), ent("N")]
    statements = [stmt("M", rs(5000), rs(2000))]
    transfers = [
        tr("T1", "VE", "M", rs(20000), "2026-11-14 10:00", 1),
        tr("T2", "OUT", "M", rs(3000), "2026-11-14 10:30", 2),     # unknown sender after the fraud began
        tr("T3", "M", "N", rs(10000), "2026-11-14 11:00", 3),
        tr("T4", "M", "N", rs(12000), "2026-11-14 11:30", 4),
        tr("T5", "M", "N", rs(4000), "2026-11-14 12:00", 5),
    ]
    return transfers, [vic("V1", "Victim 1", ["T1"], rs(20000))], entities, statements


@pytest.mark.parametrize("rule", RULES)
def test_debits_take_victim_money_first_then_other_money_then_the_holders_own(rule):
    case = _three_debits_case()
    splits, shares, _ = run(case, rule)
    assert comp(by_entity(splits)["M"]) == {c.GENUINE: rs(2000)}       # 5,000 own - 3,000 taken last
    n = by_entity(splits)["N"]
    assert comp(n) == {"V1": rs(20000), c.OTHER: rs(3000), c.GENUINE: rs(3000)}
    assert by_victim(shares)["V1"].ceiling_paise == rs(20000)


@pytest.mark.parametrize("rule", RULES)
def test_other_money_is_flagged_and_never_shared(rule):
    case = _three_debits_case()
    transfers, victims, entities, statements = case
    case = (transfers[:3], victims, entities, [stmt("M", rs(5000), rs(18000))])
    splits, shares, _, checks = run_checks(case, rule)
    assert comp(by_entity(splits)["M"]) == {"V1": rs(10000), c.OTHER: rs(3000), c.GENUINE: rs(5000)}
    assert by_entity(splits)["M"].hold_paise == rs(10000)
    assert by_victim(shares)["V1"].total_paise == rs(10000)
    other = [k for k in checks if k.code == "OTHER_MONEY"]
    assert len(other) == 1 and other[0].severity == "warn" and other[0].transfer_ids == ["T2"]


@pytest.mark.parametrize("rule", RULES)
def test_money_from_outside_before_any_victim_money_is_the_holders_own(rule):
    entities = [ent("VE", "victim"), ent("M"), ent("OUT", "genuine"), ent("N")]
    transfers = [tr("T1", "OUT", "M", rs(3000), "2026-11-14 09:00", 1),
                 tr("T2", "VE", "M", rs(20000), "2026-11-14 10:00", 2),
                 tr("T3", "M", "N", rs(21000), "2026-11-14 11:00", 3)]
    case = (transfers, [vic("V1", "Victim 1", ["T2"], rs(20000))], entities, [stmt("M", rs(5000), rs(7000))])
    splits, _, _, checks = run_checks(case, rule)
    assert comp(by_entity(splits)["M"]) == {c.GENUINE: rs(7000)}
    assert "OTHER_MONEY" not in codes(checks)


@pytest.mark.parametrize("rule", RULES)
def test_money_moving_between_case_accounts_keeps_its_tags_even_in_a_loop(rule):
    entities = [ent("VE", "victim"), ent("M1"), ent("M2")]
    transfers = [tr("T1", "VE", "M1", rs(10000), "2026-11-14 10:00", 1),
                 tr("T2", "M1", "M2", rs(6000), "2026-11-14 10:10", 2),
                 tr("T3", "M2", "M1", rs(7000), "2026-11-14 10:20", 3)]
    statements = [stmt("M1", rs(1000), rs(12000)), stmt("M2", rs(2000), rs(1000))]
    splits, shares, _ = run((transfers, [vic("V1", "Victim 1", ["T1"], rs(10000))], entities, statements), rule)
    s = by_entity(splits)
    assert comp(s["M1"]) == {"V1": rs(10000), c.GENUINE: rs(2000)}
    assert comp(s["M2"]) == {c.GENUINE: rs(1000)}
    assert by_victim(shares)["V1"].total_paise == rs(10000)


@pytest.mark.parametrize("rule", RULES)
def test_payment_from_a_victim_not_confirmed_as_a_seed_is_other_money_with_a_check(rule):
    entities = [ent("VE1", "victim"), ent("VE2", "victim"), ent("M")]
    transfers = [tr("T1", "VE1", "M", rs(10000), "2026-11-14 10:00", 1),
                 tr("T2", "VE2", "M", rs(5000), "2026-11-14 10:30", 2)]
    victims = [vic("V1", "Victim 1", ["T1"], rs(10000), n=1), vic("V2", "Victim 2", [], rs(5000), n=2)]
    splits, shares, _, checks = run_checks((transfers, victims, entities, [stmt("M", 0, rs(15000))]), rule)
    assert comp(by_entity(splits)["M"]) == {"V1": rs(10000), c.OTHER: rs(5000)}
    assert by_victim(shares)["V2"].total_paise == 0
    flagged = [k for k in checks if k.code == "VICTIM_PAYMENT_NOT_SEED"]
    assert len(flagged) == 1 and flagged[0].transfer_ids == ["T2"]


# ---------------------------------------------------------------- exits, bank charges, reversals, paid back

@pytest.mark.parametrize("rule", RULES)
def test_bank_charge_is_an_exit_that_takes_victim_money_first(rule):
    entities = [ent("VE", "victim"), ent("M"), ent("BANK", "cashout_point")]
    transfers = [tr("T1", "VE", "M", rs(10000), "2026-11-14 10:00", 1),
                 tr("T2", "M", "BANK", rs(18), "2026-11-14 10:05", 2, exit_type="bank_charge", txn_type="OTHER")]
    splits, shares, _ = run((transfers, [vic("V1", "Victim 1", ["T1"], rs(10000))], entities,
                             [stmt("M", rs(500), rs(10482))]), rule)
    m = by_entity(splits)["M"]
    assert [(x.source, x.amount_paise, x.exit_type) for x in m.cashed_out] == [("V1", rs(18), "bank_charge")]
    assert comp(m) == {"V1": rs(9982), c.GENUINE: rs(500)}
    assert by_victim(shares)["V1"].cashed_out_paise == rs(18)


@pytest.mark.parametrize("rule", RULES)
def test_reversed_and_failed_transfers_move_no_money(rule):
    entities = [ent("VE", "victim"), ent("M"), ent("N"), ent("N2")]
    transfers = [tr("T1", "VE", "M", rs(10000), "2026-11-14 10:00", 1),
                 tr("T2", "M", "N", rs(4000), "2026-11-14 10:10", 2, status="reversed"),
                 tr("T3", "N", "M", rs(4000), "2026-11-14 10:40", 3, status="reversed", utr="UTRT2"),
                 tr("T4", "M", "N2", rs(1000), "2026-11-14 11:00", 4, status="failed")]
    splits, shares, notices = run((transfers, [vic("V1", "Victim 1", ["T1"], rs(10000))], entities,
                                   [stmt("M", 0, rs(10000))]), rule)
    assert comp(by_entity(splits)["M"]) == {"V1": rs(10000)}
    assert notices == [] and set(by_entity(splits)) == {"M"}
    assert by_victim(shares)["V1"].total_paise == rs(10000)


@pytest.mark.parametrize("rule", RULES)
def test_money_paid_back_to_a_victim_leaves_the_case_without_a_next_bank_notice(rule):
    entities = [ent("VE", "victim"), ent("M")]
    transfers = [tr("T1", "VE", "M", rs(10000), "2026-11-14 10:00", 1),
                 tr("T2", "M", "VE", rs(2000), "2026-11-14 10:30", 2)]
    splits, shares, notices = run((transfers, [vic("V1", "Victim 1", ["T1"], rs(10000), net=rs(8000))], entities,
                                   [stmt("M", 0, rs(8000))]), rule)
    m = by_entity(splits)["M"]
    assert comp(m) == {"V1": rs(8000)} and notices == []
    assert any("paid back" in line for line in m.working)
    assert by_victim(shares)["V1"].total_paise == rs(8000)


# ---------------------------------------------------------------- ceilings (accounts with no statement)

@pytest.mark.parametrize("rule", RULES)
def test_no_statement_ceiling_subtracts_the_departures_the_trail_report_lists(rule):
    entities = [ent("VE", "victim"), ent("M"), ent("N3"), ent("N4")]
    transfers = [tr("T1", "VE", "M", rs(10000), "2026-11-14 10:00", 1),
                 tr("T2", "M", "N3", rs(4000), "2026-11-14 10:10", 2),
                 tr("T3", "N3", "N4", rs(1000), "2026-11-14 10:20", 3)]
    splits, shares, notices = run((transfers, [vic("V1", "Victim 1", ["T1"], rs(10000))], entities,
                                   [stmt("M", 0, rs(6000))]), rule)
    s = by_entity(splits)
    assert (s["N3"].hold_paise, s["N3"].hold_kind) == (rs(3000), "ceiling")
    assert (s["N4"].hold_paise, s["N4"].hold_kind) == (rs(1000), "ceiling")
    assert {n.entity_id: n.ceiling_paise for n in notices} == {"N3": rs(4000), "N4": rs(1000)}   # what arrived
    v1 = by_victim(shares)["V1"]
    assert (v1.total_paise, v1.ceiling_paise) == (rs(6000), rs(4000))


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("cls", ["wallet_gateway", "intermediary", "merchant_end_use"])
def test_intermediary_or_merchant_gets_a_ceiling_for_what_arrived_and_no_tagging_inside(rule, cls):
    entities = [ent("VE", "victim"), ent("M"), ent("W", cls), ent("N")]
    transfers = [tr("T1", "VE", "M", rs(10000), "2026-11-14 10:00", 1),
                 tr("T2", "M", "W", rs(6000), "2026-11-14 10:10", 2),
                 tr("T3", "W", "N", rs(5000), "2026-11-14 10:20", 3)]
    statements = [stmt("M", 0, rs(4000)), stmt("W", rs(100000), rs(101000)), stmt("N", 0, rs(5000))]
    splits, _, notices = run((transfers, [vic("V1", "Victim 1", ["T1"], rs(10000))], entities, statements), rule)
    s = by_entity(splits)
    assert (s["W"].hold_paise, s["W"].hold_kind) == (rs(6000), "ceiling")
    assert [n.entity_id for n in notices] == ["W"] and notices[0].ceiling_paise == rs(6000)
    assert s["N"].hold_paise == 0                                        # the pool's payout is not victim money


# ---------------------------------------------------------------- split checks (flag, never stop)

def test_statement_balance_lower_than_the_rows_is_a_serious_gap_and_the_hold_stays_within_the_balance():
    entities = [ent("VE", "victim"), ent("M")]
    case = ([tr("T1", "VE", "M", rs(20000), "2026-11-14 10:00", 1)], [vic("V1", "Victim 1", ["T1"], rs(20000))],
            entities, [stmt("M", 0, rs(15000))])
    for rule in RULES:
        splits, _, _, checks = run_checks(case, rule)
        m = by_entity(splits)["M"]
        assert m.hold_paise == rs(15000) <= m.observed_balance_paise
        gap = [k for k in checks if k.code == "BALANCE_GAP"]
        assert len(gap) == 1 and gap[0].severity == "serious" and gap[0].entity_ids == ["M"]


def test_statement_balance_higher_than_the_rows_is_a_gap_and_the_extra_is_other_money():
    entities = [ent("VE", "victim"), ent("M")]
    case = ([tr("T1", "VE", "M", rs(20000), "2026-11-14 10:00", 1)], [vic("V1", "Victim 1", ["T1"], rs(20000))],
            entities, [stmt("M", 0, rs(25000))])
    splits, _, _, checks = run_checks(case, "sequence")
    assert comp(by_entity(splits)["M"]) == {"V1": rs(20000), c.OTHER: rs(5000)}
    assert "BALANCE_GAP" in codes(checks)


def test_unknown_opening_balance_is_taken_as_zero_and_said_so():
    entities = [ent("VE", "victim"), ent("M")]
    case = ([tr("T1", "VE", "M", rs(10000), "2026-11-14 10:00", 1)], [vic("V1", "Victim 1", ["T1"], rs(10000))],
            entities, [stmt("M", None, rs(10000))])
    splits, _, _, checks = run_checks(case, "sequence")
    assert by_entity(splits)["M"].hold_paise == rs(10000)
    assert [k.severity for k in checks if k.code == "OPENING_BALANCE_ASSUMED"] == ["info"]
    assert any("assumption" in line for line in by_entity(splits)["M"].working)


@pytest.mark.parametrize("rule", RULES)
def test_overdraft_is_repaid_from_the_next_money_in_victim_money_first(rule):
    entities = [ent("VE", "victim"), ent("M"), ent("N")]
    transfers = [tr("T1", "M", "N", rs(3000), "2026-11-14 09:00", 1),
                 tr("T2", "VE", "M", rs(10000), "2026-11-14 10:00", 2)]
    splits, _, _, checks = run_checks((transfers, [vic("V1", "Victim 1", ["T2"], rs(10000))], entities,
                                       [stmt("M", rs(1000), rs(8000))]), rule)
    m = by_entity(splits)["M"]
    assert comp(m) == {"V1": rs(8000)} and m.hold_paise == rs(8000)
    assert "OVERDRAFT" in codes(checks)
    assert [k for k in checks if k.severity == "serious"] == []


@pytest.mark.parametrize("rule", RULES)
def test_share_above_the_net_loss_is_capped_and_flagged(rule):
    entities = [ent("VE", "victim"), ent("M")]
    case = ([tr("T1", "VE", "M", rs(20000), "2026-11-14 10:00", 1)],
            [vic("V1", "Victim 1", ["T1"], rs(20000), net=rs(15000))], entities, [stmt("M", 0, rs(20000))])
    splits, shares, _, checks = run_checks(case, rule)
    assert by_victim(shares)["V1"].total_paise == rs(15000)
    assert [k.severity for k in checks if k.code == "SHARE_CAPPED"] == ["warn"]
    assert by_entity(splits)["M"].hold_paise == rs(20000)


def _tie_case():
    entities = [ent("VE1", "victim"), ent("VE2", "victim"), ent("M"), ent("N")]
    transfers = [tr("T1", "VE1", "M", rs(10000), "2026-11-14 10:20", 1),
                 tr("T2", "VE2", "M", rs(10000), "2026-11-14 10:20", 2),
                 tr("T3", "M", "N", rs(6000), "2026-11-14 11:00", 3)]
    victims = [vic("V1", "Victim 1", ["T1"], rs(10000), n=1), vic("V2", "Victim 2", ["T2"], rs(10000), n=2)]
    return transfers, victims, entities, [stmt("M", 0, rs(14000))]


def test_same_time_tie_that_changes_a_share_is_warned_with_the_other_result():
    _, shares, _, checks = run_checks(_tie_case(), "sequence")
    assert {v: s.total_paise for v, s in by_victim(shares).items()} == {"V1": rs(10000), "V2": rs(4000)}
    tie = [k for k in checks if k.code == "TIE_ORDER_CHANGES_SHARE"]
    assert len(tie) == 1 and tie[0].severity == "warn" and set(tie[0].transfer_ids) == {"T1", "T2"}
    assert "Rs 4,000" in tie[0].message


@pytest.mark.parametrize("rule", RULES)
def test_no_confirmed_victim_payment_tries_no_other_order(rule, monkeypatch):
    """No victim payment confirmed (a statement alone, uv 23 Dec): every share is zero in any order, so the
    same-time pairs are not re-run (they took about 5 s on 4,000 rows) and no tie check is raised."""
    from sakshya_trail.split import engine
    transfers, victims, entities, statements = _tie_case()
    victims = [v.model_copy(update={"seed_transfer_ids": []}) for v in victims]
    runs = []
    real = engine._Run.compute
    monkeypatch.setattr(engine._Run, "compute", lambda self, order=None: runs.append(order) or real(self, order))
    _, shares, _, checks = run_checks((transfers, victims, entities, statements), rule)
    assert runs == [None]                              # the split itself, and no re-run in another order
    assert all(s.total_paise == 0 for s in shares) and "TIE_ORDER_CHANGES_SHARE" not in codes(checks)
    runs.clear()
    run_checks(_tie_case(), rule)                      # with the victims' payments the pair is still tried where
    assert len(runs) == (2 if rule == "sequence" else 1)   # it may matter (pro rata: two arrivals, provably not)


def test_same_time_tie_that_changes_nothing_raises_no_warning():
    _, shares, _, checks = run_checks(_tie_case(), "pro_rata")
    assert {v: s.total_paise for v, s in by_victim(shares).items()} == {"V1": rs(7000), "V2": rs(7000)}
    assert "TIE_ORDER_CHANGES_SHARE" not in codes(checks)


def test_disputed_amount_that_differs_from_the_computed_victim_part_is_an_info_check():
    entities = [ent("VE", "victim"), ent("M"), ent("N")]
    transfers = [tr("T1", "VE", "M", rs(10000), "2026-11-14 10:00", 1, disputed=rs(9000)),
                 tr("T2", "M", "N", rs(4000), "2026-11-14 10:10", 2, disputed=rs(4000))]
    *_, checks = run_checks((transfers, [vic("V1", "Victim 1", ["T1"], rs(10000))], entities,
                             [stmt("M", 0, rs(6000))]), "sequence")
    found = [k for k in checks if k.code == "DISPUTED_VS_COMPUTED"]
    assert len(found) == 1 and found[0].severity == "info" and found[0].transfer_ids == ["T1"]


def test_an_error_inside_the_engine_becomes_a_system_check_and_never_raises(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("simulated fault")
    monkeypatch.setattr(split.engine, "_take", boom)
    splits, shares, notices, checks = run_checks(c01(), "sequence")
    assert (splits, shares, notices) == ([], [], [])
    (k,) = checks
    assert (k.code, k.stage, k.severity) == ("MODULE_ERROR", "system", "serious")
    assert "simulated fault" in k.message
    assert run(c01(), "sequence") == ([], [], [])


# ---------------------------------------------------------------- invariants on random cases

def random_case(rnd: random.Random):
    """A random layered case whose statements close exactly (balances tracked here, not by the engine)."""
    nv, nm = rnd.randint(1, 4), rnd.randint(2, 6)
    vids = [f"V{i}" for i in range(1, nv + 1)]
    mules = [f"M{i}" for i in range(1, nm + 1)]
    with_stmt = [m for m in mules if rnd.random() < 0.7] or mules[:1]
    entities = [ent(f"{v}E", "victim") for v in vids] + [ent(m) for m in mules] + \
        [ent("OUT", "genuine"), ent("ATM", "cashout_point")]
    opening = {m: (rs(rnd.randint(0, 5000)) if m in with_stmt else 0) for m in mules}
    bal = dict(opening)
    seeds = {v: [] for v in vids}
    gross = {v: 0 for v in vids}
    transfers = []
    t = at("2026-11-14 09:00")
    for i in range(1, rnd.randint(8, 30) + 1):
        t += timedelta(minutes=rnd.randint(1, 20))
        when = t.strftime("%Y-%m-%d %H:%M")
        kind = rnd.choices(["seed", "move", "exit", "outside"], [4, 4, 2, 1])[0]
        payers = [m for m in mules if bal[m] > 0]
        if kind in ("move", "exit") and not payers:
            kind = "seed"
        if kind == "seed":
            v, to = rnd.choice(vids), rnd.choice(mules)
            amt = rs(rnd.randint(1000, 50000))
            transfers.append(tr(f"T{i}", f"{v}E", to, amt, when, i))
            seeds[v].append(f"T{i}")
            gross[v] += amt
            bal[to] += amt
        elif kind == "outside":
            to, amt = rnd.choice(mules), rs(rnd.randint(100, 5000))
            transfers.append(tr(f"T{i}", "OUT", to, amt, when, i))
            bal[to] += amt
        else:
            frm = rnd.choice(payers)
            amt = rnd.randint(1, bal[frm])
            if kind == "move":
                to = rnd.choice([m for m in mules if m != frm])
                transfers.append(tr(f"T{i}", frm, to, amt, when, i))
                bal[to] += amt
            else:
                ex = rnd.choice(["atm", "aeps", "bank_charge"])
                transfers.append(tr(f"T{i}", frm, "ATM", amt, when, i, exit_type=ex, txn_type="ATM"))
            bal[frm] -= amt
    victims = [vic(v, f"Victim {v}", seeds[v], gross[v], n=k) for k, v in enumerate(vids, 1)]
    statements = [stmt(m, opening[m], bal[m], "2026-11-01", "2026-11-30") for m in with_stmt]
    return (transfers, victims, entities, statements), gross, set(with_stmt)


@pytest.mark.parametrize("rule", RULES)
def test_invariants_hold_on_200_random_cases(rule):
    rnd = random.Random(18122026)
    for _ in range(200):
        case, gross, exact = random_case(rnd)
        splits, shares, notices, checks = run_checks(case, rule)
        assert [k for k in checks if k.severity == "serious"] == [], [k.message for k in checks]
        s = by_entity(splits)
        frozen = 0
        for eid in exact:
            a = s[eid]
            assert sum(comp(a).values()) == a.observed_balance_paise          # money in the account = the bank's figure
            assert a.hold_paise <= max(a.observed_balance_paise, 0)            # hold <= balance
            assert a.hold_paise == sum(v for k, v in comp(a).items() if k not in c.RESERVED_SOURCES)
            frozen += a.hold_paise
        total_shares = 0
        assert sorted(v.victim_id for v in shares) == sorted(gross)            # every victim, once
        for v in shares:
            assert v.total_paise + v.cashed_out_paise + v.ceiling_paise == gross[v.victim_id]   # conservation
            assert v.total_paise <= gross[v.victim_id]                         # share <= net loss (net = gross here)
            total_shares += v.total_paise
        assert total_shares <= frozen                                          # shares <= total frozen
        for a in splits:                                                       # genuine/other never in a hold
            assert a.hold_paise == sum(v for k, v in comp(a).items() if k not in c.RESERVED_SOURCES)


# ---------------------------------------------------------------- output shape, determinism, formatting, isolation

@pytest.mark.parametrize("rule", RULES)
def test_outputs_are_contract_models_for_this_case_revision_and_rule(rule):
    splits, shares, notices = run(c01(), rule, revision=3)
    assert all(isinstance(x, c.AccountSplit) for x in splits)
    assert all(isinstance(x, c.VictimShare) for x in shares)
    assert all(isinstance(x, c.NextNotice) for x in notices)
    for x in [*splits, *shares, *notices]:
        assert (x.case_id, x.revision, x.rule) == (CASE, 3, rule)
    assert [x.entity_id for x in splits] == sorted(x.entity_id for x in splits)
    assert [x.victim_id for x in shares] == ["V1", "V2"]


@pytest.mark.parametrize("rule", RULES)
def test_same_input_gives_the_same_output_byte_for_byte(rule):
    rnd = random.Random(7)
    case, _, _ = random_case(rnd)
    first = [x.model_dump_json() for part in run_checks(case, rule) for x in part]
    again = [x.model_dump_json() for part in run_checks(case, rule) for x in part]
    assert first == again


@pytest.mark.parametrize("paise, text", [(0, "Rs 0"), (87300, "Rs 873"), (5000000, "Rs 50,000"),
                                         (20654300, "Rs 2,06,543"), (6944697, "Rs 69,446.97"),
                                         (15000000, "Rs 1,50,000"), (1234567890, "Rs 1,23,45,678.90"),
                                         (-50000, "-Rs 500"), (5, "Rs 0.05")])
def test_rupees_are_written_in_the_indian_format(paise, text):
    assert fmt_rs(paise) == text


def test_the_split_engine_never_imports_the_screens():
    r = subprocess.run([sys.executable, "-c", "import sys, sakshya_trail.split; print('streamlit' in sys.modules)"],
                       cwd=CODE_DIR, capture_output=True, text=True, timeout=120)
    assert r.stdout.strip() == "False", r.stdout + r.stderr


def test_split_self_checks_pass_when_run_as_a_script():
    r = subprocess.run([sys.executable, "-m", "sakshya_trail.split"], cwd=CODE_DIR, capture_output=True, text=True,
                       timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "FAIL" not in r.stdout and "Illustration 2" in r.stdout


# ---------------------------------------------------------------- review fixes (phase 2 review, 18 Dec)

def ent_at(eid, accounts, cls="mule", bank="Test Bank"):
    return c.Entity(entity_id=eid, accounts=accounts, upi_ids=[], names=[], bank=bank, party_class=cls, layer=None,
                    party_class_conf=1.0, linked_by_utrs=[])


def stmt_of(sid, acct, opening, closing, start, end, bank="Test Bank"):
    return c.Statement(statement_id=sid, evidence_id=f"E_{sid}", owner_acct=acct, bank=bank, period_start=start,
                       period_end=end, opening_balance_paise=opening, closing_balance_paise=closing, row_count=1,
                       layout="known:test")


@pytest.mark.parametrize("rule", RULES)
def test_money_that_left_between_two_statements_is_taken_before_later_credits(rule):
    entities = [ent("VA", "victim"), ent("VB", "victim"), ent("M")]
    statements = [stmt_of("S1", "ACC_M", 0, rs(100), "2026-11-14", "2026-11-15"),
                  stmt_of("S2", "ACC_M", 0, rs(100), "2026-11-17", "2026-11-18")]
    transfers = [tr("T1", "VA", "M", rs(100), "2026-11-14 10:00", 1), tr("T2", "VB", "M", rs(100),
                 "2026-11-17 10:00", 1)]
    victims = [vic("A", "Victim A", ["T1"], rs(100), n=1), vic("B", "Victim B", ["T2"], rs(100), n=2)]
    _, shares, _, checks = run_checks((transfers, victims, entities, statements), rule)
    assert {v: s.total_paise for v, s in by_victim(shares).items()} == {"A": 0, "B": rs(100)}
    gap = [k for k in checks if k.code == "BALANCE_GAP"]
    assert len(gap) == 1 and gap[0].severity == "serious"


@pytest.mark.parametrize("rule", RULES)
def test_a_statement_is_matched_by_bank_as_well_as_account_number(rule):
    entities = [ent("VA", "victim"), ent("VB", "victim"), ent_at("M", ["123"], bank="Bank A"),
                ent_at("N", ["123"], bank="Bank B")]
    transfers = [tr("T1", "VA", "M", rs(100), "2026-11-14 10:00", 1), tr("T2", "VB", "N", rs(100),
                 "2026-11-14 10:05", 2)]
    victims = [vic("A", "Victim A", ["T1"], rs(100), n=1), vic("B", "Victim B", ["T2"], rs(100), n=2)]
    splits, shares, _ = run((transfers, victims, entities,
                             [stmt_of("S1", "123", 0, rs(100), "2026-11-01", "2026-11-30", bank="Bank A")]), rule)
    s = by_entity(splits)
    assert (s["M"].hold_kind, s["N"].hold_kind) == ("exact", "ceiling")
    assert {v: (x.total_paise, x.ceiling_paise) for v, x in by_victim(shares).items()} == \
        {"A": (rs(100), 0), "B": (0, rs(100))}


@pytest.mark.parametrize("rule", RULES)
def test_a_seed_confirmed_for_two_victims_goes_to_neither_until_resolved(rule):
    entities = [ent("VA", "victim"), ent("M")]
    victims = [vic("A", "Victim A", ["T1"], rs(100), n=1), vic("B", "Victim B", ["T1"], rs(100), n=2)]
    case = ([tr("T1", "VA", "M", rs(100), "2026-11-14 10:00", 1)], victims, entities, [stmt("M", 0, rs(100))])
    _, shares, _, checks = run_checks(case, rule)
    _, shares_rev, _, _ = run_checks((case[0], victims[::-1], entities, case[3]), rule)
    assert [s.total_paise for s in shares] == [0, 0] and [s.total_paise for s in shares_rev] == [0, 0]
    assert [k.severity for k in checks if k.code == "SEED_TOTAL_MISMATCH"] == ["serious"]


@pytest.mark.parametrize("rule", RULES)
def test_a_seed_from_a_case_account_is_not_turned_into_victim_money(rule):
    entities = [ent("M"), ent("N")]
    case = ([tr("T1", "M", "N", rs(100), "2026-11-14 10:00", 1)], [vic("A", "Victim A", ["T1"], rs(100))], entities,
            [stmt("M", rs(100), 0), stmt("N", 0, rs(100))])
    splits, shares, _, checks = run_checks(case, rule)
    assert comp(by_entity(splits)["N"]) == {c.GENUINE: rs(100)} and by_victim(shares)["A"].total_paise == 0
    assert [k.severity for k in checks if k.code == "SEED_TOTAL_MISMATCH"] == ["serious"]


@pytest.mark.parametrize("rule", RULES)
def test_a_seed_sender_missing_from_the_entities_is_the_victims_own_account(rule):
    transfers = [tr("T1", "VA", "M", rs(100), "2026-11-14 10:00", 1), tr("T2", "M", "VA", rs(100),
                 "2026-11-14 10:30", 2)]
    splits, shares, notices = run((transfers, [vic("A", "Victim A", ["T1"], rs(100))], [ent("M")],
                                   [stmt("M", 0, 0)]), rule)
    assert notices == [] and "VA" not in by_entity(splits)
    a = by_victim(shares)["A"]
    assert (a.total_paise, a.ceiling_paise, a.cashed_out_paise) == (0, 0, 0)


@pytest.mark.parametrize("rule", RULES)
def test_an_unknown_opening_of_one_account_keeps_the_known_openings_of_the_others(rule):
    entities = [ent("VA", "victim"), ent_at("M", ["ACC_M1", "ACC_M2"]), ent("ATM", "cashout_point")]
    statements = [stmt_of("S1", "ACC_M1", rs(100), 0, "2026-11-01", "2026-11-30"),
                  stmt_of("S2", "ACC_M2", None, rs(100), "2026-11-01", "2026-11-30")]
    transfers = [tr("T1", "M", "ATM", rs(100), "2026-11-14 09:00", 1, exit_type="atm", txn_type="ATM"),
                 tr("T2", "VA", "M", rs(100), "2026-11-14 10:00", 2)]
    _, shares, _, checks = run_checks((transfers, [vic("A", "Victim A", ["T2"], rs(100))], entities, statements), rule)
    assert by_victim(shares)["A"].total_paise == rs(100)
    assert "OVERDRAFT" not in codes(checks) and "OPENING_BALANCE_ASSUMED" in codes(checks)


@pytest.mark.parametrize("rule", RULES)
def test_an_exit_written_as_a_payment_to_the_same_account_is_still_an_exit(rule):
    entities = [ent("VA", "victim"), ent("VB", "victim"), ent("M")]
    transfers = [tr("T1", "VA", "M", rs(100), "2026-11-14 10:00", 1),
                 tr("T2", "M", "M", rs(40), "2026-11-14 10:05", 2, exit_type="bank_charge", txn_type="OTHER"),
                 tr("T3", "VB", "M", rs(100), "2026-11-14 10:10", 3)]
    victims = [vic("A", "Victim A", ["T1"], rs(100), n=1), vic("B", "Victim B", ["T3"], rs(100), n=2)]
    _, shares, _ = run((transfers, victims, entities, [stmt("M", 0, rs(160))]), rule)
    assert {v: (s.total_paise, s.cashed_out_paise) for v, s in by_victim(shares).items()} == \
        {"A": (rs(60), rs(40)), "B": (rs(100), 0)}


@pytest.mark.parametrize("rule", RULES)
def test_a_hold_reported_by_the_bank_moves_no_money(rule):
    entities = [ent("VA", "victim"), ent("M"), ent("BANK", "intermediary")]
    t2 = tr("T2", "M", "BANK", rs(60), "2026-11-14 10:30", 2).model_copy(
        update={"report_row_kind": "transaction_put_on_hold"})
    case = ([tr("T1", "VA", "M", rs(100), "2026-11-14 10:00", 1), t2], [vic("A", "Victim A", ["T1"], rs(100))],
            entities, [stmt("M", 0, rs(100))])
    _, shares, notices, checks = run_checks(case, rule)
    assert by_victim(shares)["A"].total_paise == rs(100) and notices == []
    assert "BALANCE_GAP" not in codes(checks)


@pytest.mark.parametrize("rule", RULES)
def test_an_intermediary_shows_only_the_victim_money_that_arrived(rule):
    entities = [ent("VA", "victim"), ent("W", "wallet_gateway"), ent("OUT", "genuine"), ent("N")]
    transfers = [tr("T1", "VA", "W", rs(100), "2026-11-14 10:00", 1), tr("T2", "OUT", "W", rs(40),
                 "2026-11-14 10:10", 2),
                 tr("T3", "W", "N", rs(140), "2026-11-14 10:20", 3)]
    splits, _, notices, checks = run_checks((transfers, [vic("A", "Victim A", ["T1"], rs(100))], entities, []), rule)
    w = by_entity(splits)["W"]
    assert (comp(w), w.hold_paise, w.hold_kind) == ({"A": rs(100)}, rs(100), "ceiling")
    assert [n.ceiling_paise for n in notices if n.entity_id == "W"] == [rs(100)]
    assert "OTHER_MONEY" not in codes(checks)
    assert "Rs 140" not in w.working[-1] and "Victim A Rs 100" in w.working[-1]     # what arrived, not a balance


def test_a_tie_that_matters_is_found_even_after_many_ties_that_do_not():
    entities = [ent("VA", "victim"), ent("VB", "victim"), ent("OUT", "genuine"), ent("M"), ent("N")]
    transfers = [tr(f"T{i:02d}", "OUT", "M", rs(1), "2026-11-14 10:00", i) for i in range(1, 22)]
    transfers += [tr("TA", "VA", "M", rs(100), "2026-11-14 10:00", 22), tr("TB", "VB", "M", rs(100),
                  "2026-11-14 10:00", 23),
                  tr("TX", "M", "N", rs(100), "2026-11-14 11:00", 24)]
    victims = [vic("A", "Victim A", ["TA"], rs(100), n=1), vic("B", "Victim B", ["TB"], rs(100), n=2)]
    _, shares, _, checks = run_checks((transfers, victims, entities, [stmt("M", 0, rs(121))]), "sequence")
    assert {v: s.total_paise for v, s in by_victim(shares).items()} == {"A": rs(100), "B": 0}
    tie = [k for k in checks if k.code == "TIE_ORDER_CHANGES_SHARE" and k.severity == "warn"]
    assert [set(k.transfer_ids) for k in tie] == [{"TA", "TB"}]


def test_a_tie_that_changes_nothing_after_the_net_loss_cap_raises_no_warning():
    entities = [ent("VA", "victim"), ent("VB", "victim"), ent("M"), ent("ATM", "cashout_point")]
    transfers = [tr("TA", "VA", "M", rs(100), "2026-11-14 10:00", 1), tr("TB", "VB", "M", rs(100),
                 "2026-11-14 10:00", 2),
                 tr("TX", "M", "ATM", rs(60), "2026-11-14 11:00", 3, exit_type="atm", txn_type="ATM")]
    victims = [vic("A", "Victim A", ["TA"], rs(100), net=rs(30), n=1), vic("B", "Victim B", ["TB"], rs(100),
               net=rs(30), n=2)]
    _, shares, _, checks = run_checks((transfers, victims, entities, [stmt("M", 0, rs(140))]), "sequence")
    assert [s.total_paise for s in shares] == [rs(30), rs(30)]
    assert "TIE_ORDER_CHANGES_SHARE" not in codes(checks)


@pytest.mark.parametrize("rule", RULES)
def test_many_same_time_rows_split_within_the_speed_target(rule):
    import time
    entities = [ent(f"V{i}E", "victim") for i in range(25)] + [ent(f"M{i}") for i in range(25)]
    transfers, victims = [], []
    for i in range(2500):
        transfers.append(tr(f"S{i:04d}", f"V{i % 25}E", f"M{i % 25}", rs(100), "2026-11-14 10:00", i + 1))
    for i in range(2500):
        transfers.append(tr(f"D{i:04d}", f"M{i % 25}", f"M{(i + 1) % 25}", rs(1), "2026-11-14 10:00", 2501 + i))
    for v in range(25):
        victims.append(vic(f"V{v}", f"Victim {v}", [f"S{i:04d}" for i in range(v, 2500, 25)], rs(10000), n=v + 1))
    statements = [stmt(f"M{i}", 0, rs(10000)) for i in range(25)]
    start = time.perf_counter()
    splits, shares, _, checks = run_checks((transfers, victims, entities, statements), rule)
    took = time.perf_counter() - start
    assert splits and not [k for k in checks if k.code == "MODULE_ERROR"]
    assert took < 5.0, f"{took:.1f} s for 5,000 same-time rows (target under 5 s, design B3.9)"


def test_the_never_raise_fallback_survives_bad_identifiers():
    for kwargs, rule in [({"case_id": 123}, "sequence"), ({}, "\ud800"), ({"revision": -1}, "pro_rata")]:
        out = run_checks(c01(), rule, **kwargs)
        assert out[:3] == ([], [], []) and [k.code for k in out[3]] == ["MODULE_ERROR"]


@pytest.mark.parametrize("rule", RULES)
def test_a_negative_opening_balance_is_reported_as_an_overdraft(rule):
    entities = [ent("VA", "victim"), ent("M")]
    case = ([tr("T1", "VA", "M", rs(100), "2026-11-14 10:00", 1)], [vic("A", "Victim A", ["T1"], rs(100))], entities,
            [stmt("M", -rs(60), rs(40))])
    _, shares, _, checks = run_checks(case, rule)
    assert by_victim(shares)["A"].total_paise == rs(40)
    assert [k.severity for k in checks if k.code == "OVERDRAFT"] == ["info"]


def test_an_unconfirmed_victim_payment_is_described_by_the_tag_it_got():
    entities = [ent("VE1", "victim"), ent("VE2", "victim"), ent("M")]
    transfers = [tr("T1", "VE2", "M", rs(50), "2026-11-14 09:00", 1), tr("T2", "VE1", "M", rs(100),
                 "2026-11-14 10:00", 2)]
    victims = [vic("V1", "Victim 1", ["T2"], rs(100), n=1), vic("V2", "Victim 2", [], rs(50), n=2)]
    splits, _, _, checks = run_checks((transfers, victims, entities, [stmt("M", 0, rs(150))]), "sequence")
    assert comp(by_entity(splits)["M"]) == {"V1": rs(100), c.GENUINE: rs(50)}
    (k,) = [k for k in checks if k.code == "VICTIM_PAYMENT_NOT_SEED"]
    assert "holder's own" in k.message and "other money" not in k.message


def test_the_paid_back_line_states_only_what_happened():
    entities = [ent("VE", "victim"), ent("M")]
    transfers = [tr("T1", "VE", "M", rs(100), "2026-11-14 10:00", 1), tr("T2", "M", "VE", rs(50),
                 "2026-11-14 10:30", 2)]
    splits, _, _ = run((transfers, [vic("V1", "Victim 1", ["T1"], rs(100))], entities, [stmt("M", 0, rs(50))]),
                       "sequence")
    (line,) = [x for x in by_entity(splits)["M"].working if "paid back" in x]
    assert "already" not in line and "Victim 1" in line


def test_rolling_pro_rata_with_a_credit_between_two_debits():
    entities = [ent("VA", "victim"), ent("VB", "victim"), ent("VC", "victim"), ent("M"), ent("N")]
    transfers = [tr("T1", "VA", "M", rs(100), "2026-11-14 10:00", 1), tr("T2", "VB", "M", rs(100),
                 "2026-11-14 10:10", 2),
                 tr("T3", "M", "N", rs(100), "2026-11-14 10:20", 3), tr("T4", "VC", "M", rs(100),
                    "2026-11-14 10:30", 4),
                 tr("T5", "M", "N", rs(100), "2026-11-14 10:40", 5)]
    victims = [vic("A", "Victim A", ["T1"], rs(100), n=1), vic("B", "Victim B", ["T2"], rs(100), n=2),
               vic("C", "Victim C", ["T4"], rs(100), n=3)]
    _, shares, _ = run((transfers, victims, entities, [stmt("M", 0, rs(100))]), "pro_rata")
    # by hand: 50/50 after T3; then 50/50/100 and Rs 100 out -> 25/25/50
    assert {v: s.total_paise for v, s in by_victim(shares).items()} == {"A": rs(25), "B": rs(25), "C": rs(50)}


def test_pro_rata_paise_left_over_go_to_the_victim_whose_id_sorts_first():
    entities = [ent("VA", "victim"), ent("VB", "victim"), ent("VC", "victim"), ent("M"), ent("N")]
    transfers = [tr("T1", "VC", "M", 1, "2026-11-14 10:00", 1), tr("T2", "VB", "M", 1, "2026-11-14 10:01", 2),
                 tr("T3", "VA", "M", 1, "2026-11-14 10:02", 3), tr("T4", "M", "N", 1, "2026-11-14 10:03", 4)]
    victims = [vic("A", "Victim A", ["T3"], 1, n=1), vic("B", "Victim B", ["T2"], 1, n=2),
               vic("C", "Victim C", ["T1"], 1, n=3)]
    _, shares, _ = run((transfers, victims, entities, [stmt("M", 0, 2)]), "pro_rata")
    # 2 paise stay over three equal amounts: 2/3 each, equal remainders -> A and B keep 1 paisa, C none
    assert {v: s.total_paise for v, s in by_victim(shares).items()} == {"A": 1, "B": 1, "C": 0}


def test_one_holders_own_money_sent_on_is_not_called_the_next_holders_own_money(tmp_path):
    """Review B1 (21 Dec): Axis …0201 sent Rs 4,000 to HDFC …0203, of which Rs 2,000 was Axis's holder's own money.
    HDFC's working (quoted in the Magistrate report) said 'the holder's own money Rs 2,000'. It must say whose:
    the holder of Axis …0201. The money's tags and every hold and share stay as they were."""
    import shutil
    from pathlib import Path

    from sakshya_trail import pipeline

    code = Path(__file__).resolve().parents[1]
    shutil.copytree(code / "data" / "extra_reference" / "cases" / "C01", tmp_path / "C01")
    store, _ = pipeline.run_folder(tmp_path / "C01", runs_dir=tmp_path / "runs")
    with store:
        pipeline.confirm_proposed_seeds(store, "SI Test")
        pipeline.recompute(store)
        for rule in ("sequence", "pro_rata"):
            by = {a.entity_id: a for a in store.all("account_splits", group=rule)}
            hdfc, icici = by["999200000203"], by["999200000202"]
            assert {c.source: c.amount_paise for c in hdfc.composition}.get("genuine") == 200000   # tags unchanged
            assert hdfc.hold_paise == 200000
            last = hdfc.working[-1]
            assert "the holder's own money" not in last and "sent on from" in last and "0201" in last, last
            assert "the holder's own money" in icici.working[-1]           # ICICI's own opening money stays its own


@pytest.mark.parametrize("case", ["extra_reference/cases/D1_CLEAN", "cases/4_messy_files"])
def test_money_from_a_party_with_no_statement_stays_the_holders_own_and_no_id_is_printed(tmp_path, case):
    """App check, 22 Dec: Yes Bank ...0601's working (quoted in the Magistrate report) said "Rs 23 came in ... from
    unknown:E06:r9: the holder's own money Rs 23", then "money of the holder of unknown:E06:r9, sent on from there,
    Rs 23"; Canara ...0602 named Rs 1,500 from payer.0888@okicici the same way. A party with no statement cannot pass
    on its holder's money: it is this holder's own, and a row with no other party is named in words."""
    import shutil
    from pathlib import Path

    from sakshya_trail import pipeline

    code = Path(__file__).resolve().parents[1]
    name = case.rsplit("/", 1)[1]
    shutil.copytree(code / "data" / case, tmp_path / name)
    store, _ = pipeline.run_folder(tmp_path / name, runs_dir=tmp_path / "runs")
    with store:
        pipeline.confirm_proposed_seeds(store, "SI Test")
        pipeline.recompute(store)
        for rule in ("sequence", "pro_rata"):
            by = {a.entity_id: a for a in store.all("account_splits", group=rule)}
            texts = [w for a in by.values() for w in a.working]
            assert not [w for w in texts if "unknown:" in w], rule
            yes = by["999200000601"]
            assert {c.source: c.amount_paise for c in yes.composition}.get("genuine") == 125000   # tags unchanged
            assert "sent on from there" not in yes.working[-1] and "the holder's own money Rs 1,250" in yes.working[-1]
            assert any("from a row that names no other party: the holder's own money Rs 23" in w for w in yes.working)
            if name == "D1_CLEAN":
                assert "payer.0888@okicici, sent on" not in by["999200000602"].working[-1]


def test_officer_facing_words_never_show_internal_ids(tmp_path):
    """Review B3 (21 Dec): '(D-14)', 'T435100000001', 'X-999200000201-atm-…' and 'confirmed as V1's payment' were
    on the officer's screens. A payment is named by its UTR (or its cash-out place), a victim by name."""
    import re
    import shutil
    from pathlib import Path

    from sakshya_trail import pipeline

    code = Path(__file__).resolve().parents[1]
    shutil.copytree(code / "data" / "extra_reference" / "cases" / "C01", tmp_path / "C01")
    store, _ = pipeline.run_folder(tmp_path / "C01", runs_dir=tmp_path / "runs")
    ids = re.compile(r"\bT\d{6,}\b|\bX-\d|\(D-\d+\)|\bV\d+'s\b|\bS-E\d+")
    with store:
        pipeline.confirm_proposed_seeds(store, "SI Test")
        pipeline.recompute(store)
        texts = [w for r in ("sequence", "pro_rata") for a in store.all("account_splits", group=r) for w in a.working]
        texts += [k.message for k in store.all("checks")]
        texts += [d.note or "" for d in store.decisions()]
        bad = [x for x in texts if ids.search(x)]
        assert not bad, bad[:3]
