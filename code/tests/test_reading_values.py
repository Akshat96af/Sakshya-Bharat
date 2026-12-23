"""Phase 3 review (18 Dec), third set: values read as banks and spreadsheets print them. Nothing a file shows is
dropped quietly: a value that cannot be read is a check naming its row."""

import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import Workbook

from sakshya_trail import intake, pipeline, read, sort, tables
from sakshya_trail.common import IST
from sakshya_trail.read import paise, parse_narration, parse_ts
from sakshya_trail.store import Store

CODE = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("case_builder", CODE / "data" / "build_handmade_cases.py")
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)

A, V9 = "999300000001", "999100000009"
U = "438100000001"
HEADER = ["Tran Date", "Particulars", "Ref No", "Debit", "Credit", "Balance"]


@pytest.fixture
def db(tmp_path):
    with Store("CR", tmp_path / "runs") as s:
        yield s


def csv_file(path, rows):
    B._write_csv(path, rows)
    return path


def statement(path, rows, header=HEADER, acct=A, opening="0.00"):
    return csv_file(path, [["Bank Name", "Axis Bank"], ["Account Number", acct], ["Opening Balance", opening], [],
                           header, *rows])


def read_files(db, files):
    sort.classify(intake.add(db.case_id, files, db), db)
    return read.run(db.case_id, db)


def checks(db, code):
    return [k for k in db.all("checks") if k.code == code]


# ---------------------------------------------------------------- reversals, failures, cash-outs

def test_a_credit_that_mentions_an_atm_is_not_a_cash_out():
    assert parse_narration("ATM/REVERSAL/S1AW0001/AGRA", read.Direction.credit).exit_type is None
    assert parse_narration("ATM-WDL/S1AW0001/AGRA", read.Direction.debit).exit_type == "atm"


def test_a_cash_withdrawal_given_back_moves_no_money(db, tmp_path):
    s = statement(tmp_path / "a.csv", [
        ["14-11-2026 10:00:00", f"UPI/CR/{U}/{V9}/SBI", U, "", "100.00", "100.00"],
        ["14-11-2026 10:10:00", "ATM-WDL/S1AW0001/AGRA", "", "50.00", "", "50.00"],
        ["14-11-2026 10:12:00", "ATM/REVERSAL/S1AW0001/AGRA", "", "", "50.00", "100.00"]])
    r = tmp_path / "31511260000901.xlsx"
    B._trail_report(r, "31511260000901", [["Victim 9", V9, U, "14/11/2026 10:00 AM", 100, "SBI", "UPI"]],
                    {1: [B._money(A, U, "Axis Bank", V9, "14/11/2026 10:00 AM", 100, 100)]})
    read_files(db, [s, r])
    pipeline.recompute(db)
    assert pipeline.confirm_proposed_seeds(db, "IO (test)") == 1
    res = pipeline.recompute(db)
    assert "NOT_IN_REPORT" not in [k.code for k in res.checks]          # a cash-out given back is not a gap
    for rule in ("sequence", "pro_rata"):
        assert [(a.entity_id, a.hold_paise) for a in res.splits[rule] if a.hold_paise] == [(A, 10000)]
        assert [s.cashed_out_paise for s in res.shares[rule]] == [0]
    pair = [o for o in db.all("observations") if o.status == "reversed"]
    assert len(pair) == 2 and len({o.reversal_pair_id for o in pair}) == 1 and pair[0].reversal_pair_id
    assert {o.category for o in pair} == {"reversal"}
    assert checks(db, "REVERSED_OR_FAILED")


def test_a_reversal_with_no_debit_to_pair_is_flagged(db, tmp_path):
    s = statement(tmp_path / "a.csv", [["14-11-2026 10:12:00", "UPI/REVERSAL/438100000009/BANK", "", "", "50.00",
                                        "50.00"]])
    read_files(db, [s])
    assert checks(db, "REVERSAL_UNPAIRED")


def test_a_payment_that_came_back_is_not_one_account_paying_itself(db, tmp_path):
    """4_messy_files: a debit and its reversal print the same UTR and the payee's full account; joined as the two sides
    of one payment, they made the statement's own account the receiver (a serious ACCOUNT_MISMATCH)."""
    rv = "438100000077"
    s = statement(tmp_path / "a.csv", [
        ["14-11-2026 10:00:00", f"UPI/CR/{U}/{V9}/SBI", U, "", "100.00", "100.00"],
        ["14-11-2026 10:05:00", f"IMPS/DR/{rv}/999300000099/PNB", rv, "60.00", "", "40.00"],
        ["14-11-2026 10:08:00", f"IMPS/RVSL/{rv}/999300000099/PNB", rv, "", "60.00", "100.00"]])
    r = tmp_path / "31511260000901.xlsx"
    B._trail_report(r, "31511260000901", [["Victim 9", V9, U, "14/11/2026 10:00 AM", 100, "SBI", "UPI"]],
                    {1: [B._money(A, U, "Axis Bank", V9, "14/11/2026 10:00 AM", 100, 100)]})
    read_files(db, [s, r])
    pipeline.recompute(db)
    assert pipeline.confirm_proposed_seeds(db, "IO (test)") == 1
    res = pipeline.recompute(db)
    assert not checks(db, "ACCOUNT_MISMATCH") and checks(db, "REVERSED_OR_FAILED")
    for rule in ("sequence", "pro_rata"):
        assert [(a.entity_id, a.hold_paise) for a in res.splits[rule] if a.hold_paise] == [(A, 10000)]


def test_a_csv_saved_in_utf16_is_read(db, tmp_path):
    """4_messy_files: Excel's 'Unicode' save (UTF-16 with a byte-order mark) was read as text full of NULs."""
    s = statement(tmp_path / "a.csv", [["14-11-2026 10:00:00", f"UPI/CR/{U}/{V9}/SBI", U, "", "100.00", "100.00"]])
    s.write_bytes(s.read_text(encoding="utf-8").encode("utf-16"))
    (o,) = read_files(db, [s])
    assert (o.amount_paise, o.utr) == (10000, U)


def test_a_failed_row_in_a_status_column_moves_no_money(db, tmp_path):
    row = ["14-11-2026 10:00:00", f"UPI/DR/{U}/999300000002/HDFC", U, "50.00", "", "100.00", "FAILED"]
    s = statement(tmp_path / "a.csv", [row], header=[*HEADER, "Status"], opening="100.00")
    (o,) = read_files(db, [s])
    assert o.status == "failed"


# ---------------------------------------------------------------- amounts and signs

def test_an_amount_that_cannot_be_read_is_a_check_not_a_quiet_skip(db, tmp_path):
    s = statement(tmp_path / "a.csv", [["14-11-2026 10:00:00", "UPI/DR/438100000002/999300000002/HDFC", "", "1O0", "",
                                        "900.00"]], opening="1000.00")
    assert read_files(db, [s]) == []
    (k,) = checks(db, "UNKNOWN_LAYOUT")
    assert k.sources[0].row == 6 and "amount" in k.message


def test_a_hold_row_without_an_amount_is_kept(db, tmp_path):
    hold = [A, "", "Transaction put on hold", "Axis Bank", "", "14/11/2026 11:00 AM", None, 20, "", "", "Axis", "x"]
    r = tmp_path / "31511260000901.xlsx"
    B._trail_report(r, "31511260000901", [], {1: [hold]})
    (o,) = read_files(db, [r])
    assert (o.report_row_kind, o.amount_paise, o.report_disputed_paise) == ("transaction_put_on_hold", None, 2000)


def test_signs_and_dr_cr_marks_never_cancel_out():
    assert paise("-500.00 Dr") == paise("(500) Dr") == paise("500 Dr") == -50000
    assert paise("-500.00 Cr") is None and paise("(500) Cr") is None
    assert paise("500.00 Cr") == 50000


# ---------------------------------------------------------------- balances printed on dated lines

def test_brought_forward_and_closing_lines_are_found_wherever_the_label_is(db, tmp_path):
    s = statement(tmp_path / "a.csv", [
        ["01-11-2026", "B/F", "", "", "", "1000.00"],
        ["14-11-2026 10:00:00", "UPI/DR/438100000003/999300000002/HDFC", "438100000003", "100.00", "", "800.00"],
        ["30-11-2026", "Closing Balance", "", "", "", "700.00"]], opening="")
    read_files(db, [s])
    (st,) = db.all("statements")
    assert st.opening_balance_paise == 100000
    assert [(k.sources[0].row, k.expected, k.observed) for k in checks(db, "BALANCE_BREAK")] == [
        (7, {"balance_paise": 90000}, {"balance_paise": 80000}),
        (8, {"balance_paise": 80000}, {"balance_paise": 70000})]


# ---------------------------------------------------------------- times

def test_two_digit_years_and_twelve_hour_times_are_read():
    assert parse_ts("03/04/26 10:00 PM") == (datetime(2026, 4, 3, 22, 0, tzinfo=IST), "minute")
    assert parse_ts("14-11-26 18:30:05") == (datetime(2026, 11, 14, 18, 30, 5, tzinfo=IST), "second")


def test_separate_date_and_time_columns_are_joined(db, tmp_path):
    s = statement(tmp_path / "a.csv", [["14/11/2026", "18:30", "UPI/CR/438100000004/999300000002/HDFC", "438100000004",
                                        "", "100.00", "100.00"]],
                  header=["Date", "Time", "Particulars", "Ref No", "Debit", "Credit", "Balance"])
    (o,) = read_files(db, [s])
    assert (o.ts, o.raw["ts_precision"]) == (datetime(2026, 11, 14, 18, 30, tzinfo=IST), "minute")


def test_xlsx_cells_keep_what_their_format_shows(db, tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Bank Name", "Axis Bank"])
    ws.append(["Account Number", 123456789])
    ws["B2"].number_format = "000000000000"
    ws.append([])
    ws.append(HEADER)
    ws.append([datetime(2026, 11, 14, 0, 0), "UPI/CR/438100000005/999300000002/HDFC", "438100000005", None, 100, 100])
    ws["A5"].number_format = "dd/mm/yyyy hh:mm"
    ws.append([datetime(2026, 11, 15, 0, 0), "UPI/CR/438100000006/999300000002/HDFC", "438100000006", None, 100, 200])
    ws["A6"].number_format = "dd/mm/yyyy"
    p = tmp_path / "a.xlsx"
    wb.save(p)
    obs = read_files(db, [p])
    assert {o.statement_owner for o in obs} == {"000123456789"}
    assert [o.raw["ts_precision"] for o in obs] == ["minute", "date"]


# ---------------------------------------------------------------- columns and sections

def test_an_explicit_utr_column_wins_over_a_cheque_number(db, tmp_path):
    s = statement(tmp_path / "a.csv", [["14-11-2026 10:00:00", "NEFT CR FROM SOMEONE", "123456", "438100000007", "",
                                        "100.00", "100.00"]],
                  header=["Tran Date", "Particulars", "Cheque No", "UTR", "Debit", "Credit", "Balance"])
    (o,) = read_files(db, [s])
    assert o.utr == "438100000007"


def test_debit_and_credit_headers_with_dr_cr_in_brackets_are_known(tmp_path):
    row = ["14-11-2026 10:00:00", "UPI/CR/438100000008/999300000002/HDFC", "", "", "100.00", "100.00"]
    header = ["Date", "Narration", "Ref", "Debit (Dr)", "Credit (Cr)", "Balance"]
    s = statement(tmp_path / "a.csv", [row], header=header)
    assert sort.kind_of(s)[0] == "statement"


def test_a_ledger_whose_account_line_names_no_number_is_not_read_as_an_account(db, tmp_path):
    s = statement(tmp_path / "a.csv", [["14-11-2026 10:00:00", "Hotel", "", "100.00", "", "900.00"]], acct="Travel",
                  opening="1000.00")
    assert read_files(db, [s]) == []
    assert checks(db, "UNKNOWN_LAYOUT")


def test_two_accounts_in_one_sheet_are_read_as_two_statements(db, tmp_path):
    s = csv_file(tmp_path / "both.csv", [
        ["Account Number", "111111111"], HEADER,
        ["14-11-2026 10:00:00", "UPI/CR/438100000010/999300000002/HDFC", "438100000010", "", "100.00", "100.00"],
        [],
        ["Account Number", "222222222"], HEADER,
        ["14-11-2026 11:00:00", "UPI/DR/438100000011/999300000002/HDFC", "438100000011", "50.00", "", "450.00"]])
    obs = read_files(db, [s])
    assert [(o.statement_owner, o.direction) for o in obs] == [("111111111", "credit"), ("222222222", "debit")]
    assert sorted(st.owner_acct for st in db.all("statements")) == ["111111111", "222222222"]


# ---------------------------------------------------------------- a file that fails is left out whole

def test_a_layer_line_that_cannot_be_used_is_a_check(db, tmp_path):
    r = tmp_path / "31511260000901.xlsx"
    B._trail_report(r, "31511260000901", [], {0: [B._money(A, U, "Axis Bank", V9, "14/11/2026 10:00 AM", 100, 100)]})
    obs = read_files(db, [r])
    assert [o.report_layer for o in obs] == [None]
    assert not checks(db, "MODULE_ERROR") and any("Layer" in k.message for k in checks(db, "UNKNOWN_LAYOUT"))


def test_a_file_that_fails_halfway_leaves_none_of_its_rows(db, tmp_path, monkeypatch):
    r = tmp_path / "31511260000901.xlsx"
    rows = [B._money(A, f"43810000002{i}", "Axis Bank", V9, "14/11/2026 10:00 AM", 100, 100) for i in range(3)]
    B._trail_report(r, "31511260000901", [], {1: rows})
    real = read.utr_text
    monkeypatch.setattr(read, "utr_text", lambda v: (_ for _ in ()).throw(RuntimeError("x"))
                        if v == "438100000022" else real(v))
    assert read_files(db, [r]) == []
    assert checks(db, "MODULE_ERROR")


def test_csv_rows_are_numbered_as_a_spreadsheet_shows_them(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text('a,b\n1,"two\nlines"\n3,x\n', encoding="utf-8")
    ((_, rows),) = tables.load(p)
    assert [(n, cells[0]) for n, cells in rows] == [(1, "a"), (2, "1"), (3, "3")]


def test_statement_labels_printed_without_spaces_are_read():
    """Scanned statement (test case UV01): OCR read 'Account No:' as 'Acc0untNo:'; the statement was dropped."""
    m = read._meta([(1, ["Acc0untNo:999200004204"]), (2, ["BankName : Canara Bank"]),
                    (3, ["OpeningBalance", "500.00"])])
    assert (m["account"], m["bank"], m["opening"]) == ("999200004204", "Canara Bank", 50000)


def test_a_cut_off_upi_handle_in_a_narration_is_not_taken_as_the_other_party():
    """Scanned statement (test case UV01): OCR read 'deepak.52@ybl' as 'deepak.52@yb', a UPI ID that does not exist."""
    n = parse_narration("UPI/CR/433411110041/deepak.52@yb/SBI", read.Direction.credit)
    assert (n.utr, n.upi) == ("433411110041", None)
    assert parse_narration("UPI/CR/433411110041/deepak.52@ybl/SBI", read.Direction.credit).upi == "deepak.52@ybl"


def test_dash_separated_narrations_name_the_utr_and_the_other_party():
    """Banks that print 'UPI-NAME-upi@handle-IFSC-UTR-REMARK' (noisy case N01-N04: 657 payments were missed)."""
    d = read.Direction.debit
    n = parse_narration("UPI-REKHA.6332-rekha.6332@axl-PUNB04214-400425341646-PAYMENT", d)
    assert (n.txn_type, n.utr, n.upi, n.acct) == ("UPI", "400425341646", "rekha.6332@axl", None)
    n = parse_narration("IMPS-412345678901-999200000201-AXIS", read.Direction.credit)
    assert (n.txn_type, n.utr, n.acct) == ("IMPS", "412345678901", "999200000201")
    n = parse_narration("NEFT-SBINN26307209457-RAHUL KUMAR-999200000201", read.Direction.credit)
    assert (n.utr, n.acct) == ("SBINN26307209457", "999200000201")
    n = parse_narration("UPI-PAYMENT-SHOP", d)            # nothing printed: nothing guessed
    assert (n.utr, n.upi, n.acct) == (None, None, None)
    n = parse_narration("UPI/DR/435100000009/someone@okbank/HDFC", d)     # the slash form is unchanged
    assert (n.utr, n.upi) == ("435100000009", "someone@okbank")

def test_the_holders_own_rows_before_any_case_money_are_not_trail(db, tmp_path):
    """Noisy cases N01-N04: thousands of ordinary rows months before the fraud were all marked trail. Before the
    first money from a victim or another case account arrives, the holder's payments, cash, charges and reversal
    pairs are the holder's own; from then on every debit is part of the trail as before."""
    s = statement(tmp_path / "a.csv", [
        ["01-09-2026 10:00:00", "UPI/DR/438100000101/freshmart.4@ybl/AXIS", "438100000101", "300.00", "", "700.00"],
        ["01-09-2026 11:00:00", "SMS CHGS FOR QTR", "", "17.70", "", "682.30"],
        ["02-09-2026 09:00:00", "UPI/DR/438100000102/rahul.9@okaxis/NA", "438100000102", "100.00", "", "582.30"],
        ["02-09-2026 09:05:00", "REV/UPI/438100000102/rahul.9@okaxis/REVERSAL", "438100000102", "", "100.00",
         "682.30"],
        ["14-11-2026 10:00:00", f"UPI/CR/{U}/{V9}/SBI", U, "", "100.00", "782.30"],
        ["14-11-2026 10:10:00", "ATM-WDL/S1AW0001/AGRA", "", "50.00", "", "732.30"]], opening="1000.00")
    r = tmp_path / "31511260000901.xlsx"
    B._trail_report(r, "31511260000901", [["Victim 9", V9, U, "14/11/2026 10:00 AM", 100, "SBI", "UPI"]],
                    {1: [B._money(A, U, "Axis Bank", V9, "14/11/2026 10:00 AM", 100, 100)]})
    read_files(db, [s, r])
    pipeline.recompute(db)
    got = {o.source.row: o.row_class for o in db.all("observations") if o.kind == "statement"}
    assert got == {6: "genuine", 7: "unrelated", 8: "genuine", 9: "genuine", 10: "trail", 11: "trail"}, got

def test_an_atm_card_fee_is_a_charge_not_cash_taken_out():
    """Noisy cases N01-N04: 'ATM AMC CHG INCL GST' (the card's yearly fee) was read as an ATM cash withdrawal."""
    d = read.Direction.debit
    assert parse_narration("ATM AMC CHG INCL GST", d).exit_type == "bank_charge"
    assert parse_narration("POS ANNUAL FEE", d).exit_type == "bank_charge"
    assert parse_narration("ATM-WDL/S1AW0001/AGRA", d).exit_type == "atm"
    assert parse_narration("NFS/CASH WDL/123456/DEHRADUN", d).exit_type == "atm"
    assert parse_narration("ATM CASH WDL CHG", d).exit_type == "atm"     # says cash: still a withdrawal
