"""Phase 3 review (18 Dec), second set: a victim's confirmed payment stays with that complaint and that payment,
whatever is added or reordered later; contested or doubtful claims are shown, never settled silently."""

import importlib.util
import json
import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook

from sakshya_trail import intake, pipeline, read, sort
from sakshya_trail.store import Store

CODE = Path(__file__).resolve().parents[1]
C01 = CODE / "data" / "extra_reference" / "cases" / "C01"
_spec = importlib.util.spec_from_file_location("case_builder", CODE / "data" / "build_handmade_cases.py")
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)

BB, CC, V9 = "999300000002", "999300000003", "999100000009"
U, X, Y = "437100000001", "437100000002", "437100000003"
STMT_HEADER = ["Tran Date", "Particulars", "Ref No", "Debit", "Credit", "Balance"]


@pytest.fixture
def db(tmp_path):
    with Store("CV", tmp_path / "runs") as s:
        yield s


def statement(path, acct, rows, opening="0.00"):
    B._write_csv(path, [["Bank Name", "Axis Bank"], ["Account Number", acct], ["Opening Balance", opening], [],
                        STMT_HEADER, *rows])
    return path


def complaint(utr, when="14/11/2026 10:00 AM", amount=100, payer=V9):
    return ["Victim 9", payer, utr, when, amount, "State Bank of India", "UPI Related Frauds"]


def report(path, ack, victims, layers):
    B._trail_report(path, ack, victims, layers)
    return path


def add(db, files):
    sort.classify(intake.add(db.case_id, files, db), db)
    read.run(db.case_id, db)
    return pipeline.recompute(db)


def proposed(res):
    return [k for k in res.checks if k.code == "SEED_PROPOSED"]


def case_copy(tmp_path, edit_meta=None, edit_report=None):
    folder = tmp_path / "C01"
    shutil.copytree(C01, folder)
    if edit_meta:
        meta = json.loads((folder / "case_meta.json").read_text(encoding="utf-8"))
        edit_meta(meta)
        (folder / "case_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if edit_report:
        q = folder / "trail_report" / "31511260000101.xlsx"
        wb = load_workbook(q)
        edit_report(wb)
        wb.save(q)
    return folder


# ---------------------------------------------------------------- confirmations keep their identity

def test_a_confirmation_does_not_move_to_another_payment_when_files_are_added(db, tmp_path):
    r = report(tmp_path / "r.xlsx", "31511260000901", [complaint(U)],
               {1: [B._money(BB, U, "HDFC Bank", V9, "14/11/2026 10:00 AM", 100, 100)]})
    sb = statement(tmp_path / "b.csv", BB, [["14-11-2026 10:00:00", f"UPI/CR/{U}/{V9}/SBI", U, "", "100.00", "100.00"]])
    add(db, [r, sb])
    assert pipeline.confirm_proposed_seeds(db, "IO (test)") == 1
    sc = statement(tmp_path / "c.csv", CC, [["14-11-2026 10:00:00", f"UPI/CR/{U}/{V9}/SBI", U, "", "50.00", "50.00"]])
    res = add(db, [sc])                                  # the same UTR again, Rs 50 to another account
    by_id = {t.transfer_id: t for t in res.transfers}
    assert res.victims[0].seed_transfer_ids == []        # not moved to the Rs 50 payment: shown and proposed again
    assert "SEED_TOTAL_MISMATCH" in [k.code for k in res.checks]
    assert [by_id[k.transfer_ids[0]].amount_paise for k in proposed(res)] == [10000]


def test_a_confirmation_stays_with_its_complaint_when_the_case_details_are_reordered(tmp_path):
    store, _ = pipeline.run_folder(C01, runs_dir=tmp_path / "runs")
    with store:
        pipeline.confirm_proposed_seeds(store, "IO (test)")
        meta = store.get("case_meta", "C01")
        store.put("case_meta", "C01", meta.model_copy(update={"ncrp_ack_nos": list(reversed(meta.ncrp_ack_nos))}))
        res = pipeline.recompute(store)
    assert [v.ncrp_ack_no for v in res.victims] == ["31511260000102", "31511260000101"]
    assert {v.ncrp_ack_no: v.seed_transfer_ids for v in res.victims} == {
        "31511260000101": ["T435100000001"], "31511260000102": ["T435100000005"]}


def test_a_payment_named_by_two_complaints_is_not_proposed_for_either(db, tmp_path):
    pay = B._money(BB, U, "HDFC Bank", V9, "14/11/2026 10:00 AM", 100, 100)
    r1 = report(tmp_path / "r1.xlsx", "31511260000901", [complaint(U)], {1: [pay]})
    r2 = report(tmp_path / "r2.xlsx", "31511260000902", [complaint(U)], {1: [pay]})
    res = add(db, [r1, r2])
    assert proposed(res) == []
    (k,) = [k for k in res.checks if k.code == "AMBIGUOUS_MATCH"]
    assert "31511260000901" in k.message and "31511260000902" in k.message
    assert pipeline.confirm_proposed_seeds(db, "IO (test)") == 0


# ---------------------------------------------------------------- finding the complainant's payment

def test_a_wrong_utr_that_belongs_to_another_payment_falls_back_to_amount_and_time(db, tmp_path):
    r = report(tmp_path / "r.xlsx", "31511260000901", [complaint(X)], {})
    sb = statement(tmp_path / "b.csv", BB, [
        ["14-11-2026 10:00:00", f"UPI/CR/{X}/{CC}/SBI", X, "", "100.00", "100.00"],
        ["14-11-2026 10:02:00", f"UPI/CR/{Y}/{V9}/SBI", Y, "", "100.00", "200.00"]])
    res = add(db, [r, sb])
    assert "ACCOUNT_MISMATCH" in [k.code for k in res.checks]
    assert [k.transfer_ids for k in proposed(res)] == [[f"T{Y}"]]


def test_a_complaint_with_only_a_date_says_so_when_proposing(db, tmp_path):
    r = report(tmp_path / "r.xlsx", "31511260000901", [complaint(X, when="14/11/2026")], {})
    sb = statement(tmp_path / "b.csv", BB, [["14-11-2026 23:59:00", f"UPI/CR/{Y}/{V9}/SBI", Y, "", "100.00", "100.00"]])
    (k,) = proposed(add(db, [r, sb]))
    assert "same day" in k.message and "10 minutes" not in k.message


# ---------------------------------------------------------------- victims and losses counted once

def test_a_complaint_listed_twice_in_the_case_details_is_one_victim(tmp_path):
    folder = case_copy(tmp_path, edit_meta=lambda m: m.update(ncrp_ack_nos=[*m["ncrp_ack_nos"], m["ncrp_ack_nos"][0]]))
    store, res = pipeline.run_folder(folder, runs_dir=tmp_path / "runs")
    store.close()
    assert [v.ncrp_ack_no for v in res.victims] == ["31511260000101", "31511260000102"]
    assert any("31511260000101" in k.message and k.code == "SOURCES_DISAGREE" for k in res.checks)


def test_one_complaint_payment_printed_twice_with_other_times_is_one_loss(db, tmp_path):
    r = report(tmp_path / "r.xlsx", "31511260000901",
               [complaint(U, "14/11/2026 10:00 AM"), complaint(U, "14/11/2026 10:01 AM")],
               {1: [B._money(BB, U, "HDFC Bank", V9, "14/11/2026 10:00 AM", 100, 100)]})
    res = add(db, [r])
    assert [v.loss_gross_paise for v in res.victims] == [10000]


def test_a_malformed_acknowledgement_number_is_a_check_not_a_stop(tmp_path):
    folder = case_copy(tmp_path, edit_report=lambda wb: wb["Fraudulent Transaction Details"].cell(row=2, column=2,
                                                                                                    value="123"))
    store, res = pipeline.run_folder(folder, runs_dir=tmp_path / "runs")
    store.close()
    assert any("123" in k.message for k in res.checks)
    assert all(len(v.ncrp_ack_no) == 14 for v in res.victims)
