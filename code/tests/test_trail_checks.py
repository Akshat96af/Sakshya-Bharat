"""Phase 3, second set: how reading and the trail treat values as banks print them, and every disagreement
between the documents (each one a check that shows both sides). Files are the C01 case files with one change
each, made in a temporary folder; expected answers come from the change itself."""

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from openpyxl import load_workbook

from sakshya_trail import contracts as c
from sakshya_trail import intake, pipeline, read, sort, trail
from sakshya_trail.read import paise, parse_narration, parse_ts
from sakshya_trail.store import Store

IST = timezone(timedelta(hours=5, minutes=30))
CODE = Path(__file__).resolve().parents[1]
C01 = CODE / "data" / "extra_reference" / "cases" / "C01"
M1, M2, M3, V1A, V2A = "999200000201", "999200000202", "999200000203", "999100000101", "999100000102"


@pytest.fixture
def db(tmp_path):
    with Store("C01", tmp_path / "runs") as s:
        yield s


def c01_files(tmp_path, replace: dict | None = None, edit_report=None):
    """C01's files copied to tmp_path; `replace` maps a file name to (old, new) text changes of a CSV,
    `edit_report(ws_victims, ws_actions)` changes report 31511260000101.xlsx."""
    out = []
    for p in sorted(x for x in C01.rglob("*") if x.is_file() and x.name != "case_meta.json"):
        q = tmp_path / "files" / p.name
        q.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(p, q)
        if replace and p.name in replace:
            text = q.read_text(encoding="utf-8")
            for old, new in replace[p.name]:
                assert old in text
                text = text.replace(old, new)
            q.write_text(text, encoding="utf-8")
        if edit_report and p.name == "31511260000101.xlsx":
            wb = load_workbook(q)
            edit_report(wb["Fraudulent Transaction Details"], wb["Action Taken by Bank"])
            wb.save(q)
        out.append(q)
    return out


def run_trail(db, files):
    ev = intake.add(db.case_id, files, db)
    sort.classify(ev, db)
    return trail.run(read.run(db.case_id, db), db)


def codes(checks):
    return [k.code for k in checks]


def cell_where(ws, value):
    for row in ws.iter_rows():
        for cell in row:
            if cell.value == value:
                return cell
    raise AssertionError(f"{value!r} not in sheet {ws.title}")


# ---------------------------------------------------------------- values as banks print them

def test_amounts_are_read_to_the_paisa_as_banks_print_them():
    assert paise("1,23,456.78") == 12345678 and paise(20000) == 2000000 and paise(0.1) == 10
    assert paise("500.00 Dr") == -50000 and paise("500.00 Cr") == 50000 and paise("(250.50)") == -25050
    assert paise("Rs. 1,000") == 100000 and paise("") is None and paise("abc") is None and paise(None) is None


def test_times_are_read_day_first_and_say_how_precise_they_are():
    assert parse_ts("14/11/2026 10:00 AM") == (datetime(2026, 11, 14, 10, 0, tzinfo=IST), "minute")
    assert parse_ts("14-11-2026 10:00:07") == (datetime(2026, 11, 14, 10, 0, 7, tzinfo=IST), "second")
    assert parse_ts("03/04/2026") == (datetime(2026, 4, 3, 0, 0, tzinfo=IST), "date")   # 3 April, not 4 March
    assert parse_ts("14-Nov-2026 10:05:07")[0] == datetime(2026, 11, 14, 10, 5, 7, tzinfo=IST)
    assert parse_ts("next day") is None


def test_account_and_utr_cells_keep_their_digits_as_spreadsheets_save_them():
    assert read.account_text("'999200000201") == read.account_text('="999200000201"') == "999200000201"
    assert read.account_text(999200000201.0) == read.account_text(" 9992 0000 0201 ") == "999200000201"
    assert read.utr_text("'435100000004") == read.utr_text("UTR: 435100000004") == "435100000004"
    assert read.utr_text("UTR No. 435100000004") == read.utr_text("RRN-435100000004") == "435100000004"
    assert read.utr_text("REF2026111400123") == "REF2026111400123"          # a reference that starts with REF

def test_narration_gives_the_payment_type_party_and_exits():
    n = parse_narration("UPI/DR/435100000009/someone@okbank/HDFC", c.Direction.debit)
    assert (n.txn_type, n.utr, n.upi, n.acct, n.exit_type) == ("UPI", "435100000009", "someone@okbank", None, None)
    masked = parse_narration("NEFT/CR/N12345678901/XXXXXX1234/SBI", c.Direction.credit)
    assert (masked.party, masked.acct, masked.upi) == ("XXXXXX1234", None, None)       # masked: kept, not used
    assert parse_narration("SMS CHG FOR QTR", c.Direction.debit).exit_type == "bank_charge"
    assert parse_narration("SMS CHG REVERSAL", c.Direction.credit).exit_type is None
    assert parse_narration("POS/AMAZON RETAIL/BLR", c.Direction.debit).exit_type == "pos"


# ---------------------------------------------------------------- reading

def test_a_printed_closing_balance_that_does_not_follow_is_a_break(db, tmp_path):
    files = c01_files(tmp_path, {"M1_axis.csv": [("Closing Balance,3000.00", "Closing Balance,3500.00")]})
    run_trail(db, files)
    (k,) = [k for k in db.all("checks") if k.code == "BALANCE_BREAK"]
    assert (k.severity, k.sources[0].row, k.expected, k.observed) == (
        "serious", 13, {"balance_paise": 300000}, {"balance_paise": 350000})


def test_a_statement_with_one_amount_column_and_a_dr_cr_column_is_read(db, tmp_path):
    p = tmp_path / "one_amount_column.csv"
    p.write_text("Account No : 999200000201\n"
                 "Date,Description,Chq/Ref No,Amount (INR),Dr / Cr,Balance\n"
                 "14-11-2026 10:00:00,UPI/CR/435100000001/VICTIM1,435100000001,\"20,000.00\",CR,20000.00\n"
                 "14-11-2026 10:30:00,IMPS/DR/435100000003/999200000202/ICICI,435100000003,10000.00,Dr.,10000.00\n"
                 "14-11-2026 11:00:00,ODD ROW,,500.00,X,9500.00\n", encoding="utf-8")
    assert sort.kind_of(p)[0] == "statement"
    sort.classify(intake.add(db.case_id, [p], db), db)
    obs = read.run(db.case_id, db)
    assert [(o.direction, o.amount_paise, o.utr) for o in obs] == [("credit", 2000000, "435100000001"),
                                                                  ("debit", 1000000, "435100000003")]
    (k,) = [k for k in db.all("checks") if k.code == "UNKNOWN_LAYOUT"]
    assert k.sources[0].row == 5 and "Dr/Cr" in k.message

def test_a_damaged_file_is_a_check_and_the_run_goes_on(db, tmp_path):
    bad = tmp_path / "broken.xlsx"
    bad.write_bytes(b"this is not a spreadsheet")
    ev = intake.add("C01", [bad, C01 / "statements" / "M1_axis.csv"], db)
    sort.classify(ev, db)
    db.put("evidence", "E01", db.get("evidence", "E01").model_copy(update={"kind": "statement", "kind_by": "officer",
                                                                          "kind_conf": 1.0}))
    obs = read.run("C01", db)
    assert {o.statement_owner for o in obs} == {M1}                              # the good file is still read
    errors = [k for k in db.all("checks") if k.code == "MODULE_ERROR"]
    assert len(errors) == 1 and errors[0].severity == "serious" and errors[0].sources[0].file == "broken.xlsx"


def test_sorting_never_changes_a_kind_the_officer_set(db, tmp_path):
    note = tmp_path / "statement_photo_notes.txt"
    note.write_text("typed by the officer", encoding="utf-8")
    (ev,) = intake.add("C01", [note], db)
    officer = ev.model_copy(update={"kind": "statement", "kind_by": "officer", "kind_conf": 1.0})
    db.put("evidence", ev.evidence_id, officer)
    (again,) = sort.classify([officer], db)
    assert (again.kind, again.kind_by) == ("statement", "officer") and db.get("evidence", ev.evidence_id) == officer
    assert "FILE_KIND_UNSURE" not in codes(db.all("checks"))


def test_store_updates_keep_their_place_and_deletes_remove(db):
    e = c.Entity(entity_id="A", accounts=["1"], upi_ids=[], names=[], bank=None, party_class="mule", layer=1,
                 party_class_conf=1.0, linked_by_utrs=[])
    db.put("entities", "A", e)
    db.put("entities", "B", e.model_copy(update={"entity_id": "B"}))
    db.put("entities", "A", e.model_copy(update={"layer": 2}))
    assert [(x.entity_id, x.layer) for x in db.all("entities")] == [("A", 2), ("B", 1)]
    db.delete("entities", "B")
    assert [x.entity_id for x in db.all("entities")] == ["A"]


# ---------------------------------------------------------------- the documents disagree

def test_report_amount_differs_from_the_statement_the_statement_wins(db, tmp_path):
    def edit(_, act):
        row = cell_where(act, "435100000003").row
        act.cell(row=row, column=8).value = 11000                               # Transaction Amount
    _, transfers, checks = run_trail(db, c01_files(tmp_path, edit_report=edit))
    t3 = [t for t in transfers if t.utr == "435100000003"]
    assert [(t.amount_paise, t.trail_report_match) for t in t3] == [(1000000, "mismatch")]
    assert codes(checks).count("AMOUNT_MISMATCH") == 1 and "NOT_IN_REPORT" not in codes(checks)


def test_report_names_another_sender_than_the_statement_the_statement_wins(db, tmp_path):
    def edit(_, act):
        row = cell_where(act, "435100000003").row
        act.cell(row=row, column=6).value = "999200000999"                        # Transferred From
    _, transfers, checks = run_trail(db, c01_files(tmp_path, edit_report=edit))
    t3 = next(t for t in transfers if t.utr == "435100000003")
    assert (t3.from_entity, t3.trail_report_match, t3.seen_in) == (M1, "mismatch", "both")
    assert codes(checks).count("ACCOUNT_MISMATCH") == 1


def test_report_row_missing_from_a_statement_that_covers_the_day(db, tmp_path):
    files = c01_files(tmp_path, {"M1_axis.csv": [
        ("14-11-2026 11:00:00,14-11-2026,IMPS/DR/435100000004/999200000203/HDFC,435100000004,4000.00,,3000.00\n", ""),
        ("Closing Balance,3000.00", "Closing Balance,7000.00")]})
    _, transfers, checks = run_trail(db, files)
    t4 = next(t for t in transfers if t.utr == "435100000004")
    assert (t4.seen_in, t4.trail_report_match) == ("report_only", "no_statement")
    disagree = [k for k in checks if k.code == "SOURCES_DISAGREE"]
    assert len(disagree) == 1 and disagree[0].transfer_ids == [t4.transfer_id] and M1 in disagree[0].entity_ids
    assert t4.transfer_id not in [x for k in checks if k.code == "REPORT_ROW_NO_STATEMENT" for x in k.transfer_ids]


def test_statement_cash_out_missing_from_the_report_is_noted(db, tmp_path):
    def edit(_, act):
        act.delete_rows(cell_where(act, "Withdrawal through ATM").row)
    _, transfers, checks = run_trail(db, c01_files(tmp_path, edit_report=edit))
    atm = next(t for t in transfers if t.exit_type == "atm")
    assert (atm.seen_in, atm.trail_report_match, atm.to_entity) == ("statement_only", "not_in_report",
                                                                   "atm:S1AW000123")
    (k,) = [k for k in checks if k.code == "NOT_IN_REPORT"]
    assert k.severity == "info" and k.transfer_ids == [atm.transfer_id]


def test_layer_is_inferred_for_an_account_only_a_statement_shows(db, tmp_path):
    extra = ("14-11-2026 13:00:00,14-11-2026,IMPS/DR/435100000099/999200000299/BOB,435100000099,1000.00,,2000.00\n"
             "Closing Balance,2000.00")
    files = c01_files(tmp_path, {"M1_axis.csv": [("Closing Balance,3000.00", extra)]})
    entities, transfers, checks = run_trail(db, files)
    e = next(x for x in entities if x.entity_id == "999200000299")
    t = next(x for x in transfers if x.utr == "435100000099")
    assert (e.party_class, e.layer, t.layer, t.layer_source) == ("mule", 2, 2, "inferred")
    assert [k.entity_ids for k in checks if k.code == "LAYER_INFERRED"] == [["999200000299"]]


# ---------------------------------------------------------------- victims and seeds

def test_seed_is_found_by_amount_and_time_when_the_complaint_has_a_wrong_utr(db, tmp_path):
    def edit(vic, _):
        cell_where(vic, "435100000001").value = "435100000777"
        cell_where(vic, "14/11/2026 10:00 AM").value = "14/11/2026 10:04 AM"     # 4 minutes off: inside the window
    _, transfers, checks = run_trail(db, c01_files(tmp_path, edit_report=edit))
    seeds = {k.expected["victim_id"]: k for k in checks if k.code == "SEED_PROPOSED"}
    assert seeds["V1"].transfer_ids == ["T435100000001"] and "10 minutes" in seeds["V1"].message


def test_a_complaint_payment_found_nowhere_is_claim_not_found(db, tmp_path):
    def edit(vic, _):
        cell_where(vic, "435100000001").value = "435100000777"
        vic.cell(row=cell_where(vic, "435100000777").row, column=6).value = 20500    # Amount
    _, _, checks = run_trail(db, c01_files(tmp_path, edit_report=edit))
    assert "V1" not in [k.expected.get("victim_id") for k in checks if k.code == "SEED_PROPOSED"]
    (k,) = [k for k in checks if k.code == "CLAIM_NOT_FOUND"]
    assert k.severity == "warn" and "Victim 1" in k.message


def test_a_rejected_seed_is_not_proposed_again(tmp_path):
    store, _ = pipeline.run_folder(C01, runs_dir=tmp_path)
    with store:
        store.add_decision(c.Decision(decision_id="D900", case_id="C01", revision=store.revision(),
                                      target_type="seed", target_id="T435100000001", action="reject",
                                      old_value_json=None, new_value_json=None, note="not the complainant's",
                                      decided_at=datetime(2026, 12, 18, 9, 0, tzinfo=IST), decided_by="IO (test)"))
        res = pipeline.recompute(store)
        proposed = [k.transfer_ids[0] for k in res.checks if k.code == "SEED_PROPOSED"]
        assert proposed == ["T435100000005"] and res.victims[0].seed_transfer_ids == []
        assert pipeline.confirm_proposed_seeds(store, decided_by="IO (test)") == 1


def test_complaints_and_case_details_that_disagree_are_shown(tmp_path):
    folder = tmp_path / "C01"
    shutil.copytree(C01, folder)
    meta = json.loads((folder / "case_meta.json").read_text(encoding="utf-8"))
    meta["ncrp_ack_nos"] = ["31511260000102", "31511260000109"]                 # 101 left out, 109 has no report
    (folder / "case_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    store, res = pipeline.run_folder(folder, runs_dir=tmp_path / "runs")
    with store:
        assert [(v.victim_id, v.ncrp_ack_no, v.name_label, v.loss_gross_paise) for v in res.victims] == [
            ("V1", "31511260000102", "Victim 2", 1500000), ("V2", "31511260000109", "Complainant 31511260000109", 0),
            ("V3", "31511260000101", "Victim 1", 2000000)]
        trail_codes = [k.code for k in res.checks if k.stage == "trail"]
        assert "CLAIM_NOT_FOUND" in trail_codes and "SOURCES_DISAGREE" in trail_codes


def test_account_details_printed_as_label_and_value_in_one_cell_are_read(db, tmp_path):
    f = tmp_path / "hdfc.csv"
    f.write_text("Bank Name : HDFC Bank\nAccount No : 999200000203\nStatement From : 01/11/2026 To : 30/11/2026\n\n"
                 "Date,Narration,Chq./Ref.No.,Withdrawal Amt.,Deposit Amt.,Closing Balance\n"
                 "14/11/26,IMPS/CR/435100000004/999200000201/AXIS,435100000004,,4000.00,4000.00\n", encoding="utf-8")
    ev = intake.add("C01", [f], db)
    sort.classify(ev, db)
    (o,) = read.run("C01", db)
    (s,) = db.all("statements")
    assert (s.owner_acct, s.bank, s.period_start.isoformat(), s.period_end.isoformat()) == (
        M3, "HDFC Bank", "2026-11-01", "2026-11-30")
    assert (o.direction, o.amount_paise, o.utr, o.counterparty_acct, o.ts.date().isoformat()) == (
        "credit", 400000, "435100000004", M1, "2026-11-14")


def test_a_stored_copy_changed_after_intake_is_not_read(db):
    ev = intake.add("C01", [C01 / "statements" / "M1_axis.csv"], db)
    sort.classify(ev, db)
    stored = Path(ev[0].stored_path)
    stored.write_text(stored.read_text(encoding="utf-8").replace("20000.00", "2000.00"), encoding="utf-8")
    assert read.run("C01", db) == []
    (k,) = [k for k in db.all("checks") if k.code == "HASH_CHANGED"]
    assert k.severity == "serious" and k.expected == {"sha256": ev[0].sha256} and k.sources[0].file == ev[0].file


def test_report_rows_with_empty_account_cells_do_not_stop_the_trail(db, tmp_path):
    def edit(_, act):
        act.cell(row=cell_where(act, "435100000004").row, column=6).value = None        # Transferred From
        act.cell(row=cell_where(act, "Withdrawal through ATM").row, column=2).value = None  # Account No.
    files = [f for f in c01_files(tmp_path, edit_report=edit) if f.name != "M1_axis.csv"]
    entities, transfers, checks = run_trail(db, files)
    t4 = next(t for t in transfers if t.utr == "435100000004")
    atm = next(t for t in transfers if t.exit_type == "atm")
    assert t4.from_entity.startswith("unknown") and t4.to_entity == M3 and t4.seen_in == "report_only"
    assert atm.from_entity.startswith("unknown") and atm.from_entity != t4.from_entity
    assert {t.from_entity for t in transfers} <= {e.entity_id for e in entities}


def test_a_report_row_naming_neither_account_is_not_a_loop_and_the_split_runs(db, tmp_path):
    def edit(_, act):
        row = cell_where(act, "435100000004").row
        act.cell(row=row, column=2).value = None                                  # Account No.
        act.cell(row=row, column=6).value = None                                  # Transferred From
    run_trail(db, [f for f in c01_files(tmp_path, edit_report=edit) if f.name != "M1_axis.csv"])
    pipeline.confirm_proposed_seeds(db, "IO Test")
    res = pipeline.recompute(db)
    t4 = next(t for t in res.transfers if t.utr == "435100000004")
    assert t4.from_entity.startswith("unknown:") and t4.to_entity.startswith("unknown:")
    assert t4.from_entity != t4.to_entity
    assert not [k for k in res.checks if "unknown:" in k.what_to_do]
    assert [s.victim_id for s in res.shares["sequence"]] == ["V1", "V2"]
