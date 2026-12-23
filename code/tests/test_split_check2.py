"""Wording in the split engine's working and checks (app check 2, 22 Dec, bugs 7 and 12).

The working is quoted in the Magistrate report, so each phrase is checked where the engine writes it. Only words
change here: every hold, composition and share stays as it was (the money tests are in test_split.py).
"""

import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sakshya_trail import contracts as c
from sakshya_trail import pipeline, split

CODE = Path(__file__).resolve().parents[1]
IST = timezone(timedelta(hours=5, minutes=30))
SHA = "a" * 64


@pytest.fixture(scope="module")
def messy(tmp_path_factory):
    """4_messy_files (the old D3_MESSY): an ATM cash-out at Canara, other money into Yes Bank …0603."""
    tmp = tmp_path_factory.mktemp("messy")
    shutil.copytree(CODE / "data" / "cases" / "4_messy_files", tmp / "4_messy_files")
    store, _ = pipeline.run_folder(tmp / "4_messy_files", runs_dir=tmp / "runs")
    with store:
        pipeline.confirm_proposed_seeds(store, "SI Test")
        pipeline.recompute(store)
        working = {r: {a.entity_id: list(a.working) for a in store.all("account_splits", group=r)}
                   for r in ("sequence", "pro_rata")}
        checks = [k.message for k in store.all("checks")]
    return working, checks


def _lines(working) -> list[str]:
    return [w for by in working.values() for lines in by.values() for w in lines]


def test_a_cash_out_is_named_once(messy):
    """Bug 7: "Rs 6,000 left at ... as ATM cash (not recoverable) (ATM cash)" named the cash-out twice."""
    working, _ = messy
    lines = _lines(working)
    assert not [w for w in lines if "(not recoverable) (" in w], [w for w in lines if "(not recoverable) (" in w][:2]
    atm = [w for w in lines if "as ATM cash (not recoverable)" in w]
    assert atm and all(w.count("ATM cash") == 1 for w in atm), atm


def test_running_text_names_an_account_by_bank_and_ending(messy):
    """Bug 12: "came in ... from 999200000601" gave the raw number; the reader needs the bank and the ending."""
    working, checks = messy
    lines = _lines(working) + checks
    assert not [w for w in lines if re.search(r"\b(from|to|into) 9992000006\d\d\b", w)]
    assert any("from Bank of Baroda …0601 (UTR" in w for w in lines)   # its bank in this case


def test_other_money_check_counts_payments_in_words(messy):
    """Bug 12: "from 1 payment(s)" in the other-money check."""
    _, checks = messy
    other = [m for m in checks if "not traced to this case after victim money arrived" in m]
    assert other and not [m for m in other if "payment(s)" in m]
    assert any(" from 1 payment not traced" in m for m in other), other


# ---------------------------------------------------------------- small built cases (no files)

def _at(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=IST)


def _ent(eid, acct, bank, cls="mule"):
    return c.Entity(entity_id=eid, accounts=[acct], upi_ids=[], names=[], bank=bank, party_class=cls, layer=None,
                    party_class_conf=1.0, linked_by_utrs=[])


def _tr(tid, frm, to, rupees, when, row):
    t = _at(when)
    return c.Transfer(transfer_id=tid, case_id="T", utr=f"UTR{tid}", from_entity=frm, to_entity=to,
                      amount_paise=rupees * 100, ts=t, ts_ref=None, txn_type="UPI", exit_type=None, status="ok",
                      order_key=(t, row), obs_ids=[], sources=[c.Source(evidence_id="E1", file="case.csv", sha256=SHA,
                                                                       row=row)],
                      layer=None, layer_source=None, report_row_kind=None, report_disputed_paise=None,
                      trail_report_match="matched", seen_in="both")


def _stmt(eid, acct, opening, closing):
    return c.Statement(statement_id=f"S_{eid}", evidence_id=f"E_{eid}", owner_acct=acct, bank="Test Bank",
                       period_start="2024-12-01", period_end="2024-12-31", opening_balance_paise=opening,
                       closing_balance_paise=closing, row_count=1, layout="known:test")


def _victim():
    return c.Victim(victim_id="V1", case_id="T", name_label="Victim 1", complaint_evidence_id=None,
                    ncrp_ack_no="31512240000001", state="Uttarakhand", loss_gross_paise=1000000,
                    loss_net_paise=1000000, loss_reasons=[], already_restored_paise=0, seed_transfer_ids=["T1"])


def _run(entities, transfers, statements):
    splits, _, _, checks = split.run_with_checks(transfers, [_victim()], entities, statements, "sequence")
    return {a.entity_id: a.working for a in splits}, [k.message for k in checks]


def test_two_payments_of_other_money_are_counted_in_the_plural():
    entities = [_ent("VIC", "11112222", "Victim Bank", "victim"), _ent("M1", "999900001111", "Axis Bank"),
                _ent("OUT", "555500009999", None)]
    transfers = [_tr("T1", "VIC", "M1", 5000, "2024-12-02 10:00", 1),
                 _tr("T2", "OUT", "M1", 300, "2024-12-02 11:00", 2),
                 _tr("T3", "OUT", "M1", 200, "2024-12-02 12:00", 3)]
    _, checks = _run(entities, transfers, [_stmt("M1", "999900001111", 0, 550000)])
    assert any("came into Axis Bank …1111 from 2 payments not traced" in m for m in checks), checks


def test_an_account_whose_bank_is_not_known_keeps_its_full_number():
    entities = [_ent("VIC", "11112222", "Victim Bank", "victim"), _ent("M1", "999900001111", "Axis Bank"),
                _ent("M2", "777700003333", None)]
    transfers = [_tr("T1", "VIC", "M1", 5000, "2024-12-02 10:00", 1),
                 _tr("T2", "M1", "M2", 2000, "2024-12-02 11:00", 2)]
    working, _ = _run(entities, transfers, [_stmt("M1", "999900001111", 0, 300000)])
    assert any("to 777700003333" in w for w in working["M1"]), working["M1"]
    assert any("from Axis Bank …1111" in w for w in working["M2"]), working["M2"]


def test_two_accounts_with_the_same_bank_and_ending_keep_their_full_numbers():
    """Bank and ending must still tell accounts apart; where two would read the same, both keep the full number."""
    entities = [_ent("VIC", "11112222", "Victim Bank", "victim"), _ent("M1", "999900001111", "Axis Bank"),
                _ent("M2", "888800001111", "Axis Bank")]
    transfers = [_tr("T1", "VIC", "M1", 5000, "2024-12-02 10:00", 1),
                 _tr("T2", "M1", "M2", 2000, "2024-12-02 11:00", 2)]
    working, _ = _run(entities, transfers, [_stmt("M1", "999900001111", 0, 300000)])
    assert any("to 888800001111" in w for w in working["M1"]), working["M1"]
    assert any("from 999900001111" in w for w in working["M2"]), working["M2"]
