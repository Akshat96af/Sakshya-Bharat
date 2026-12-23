"""Phase 3 review (18 Dec), first set: every payment is counted once, whatever the documents repeat or disagree
on, and every disagreement is a check that shows both sides. Each test builds small synthetic files (or a copy of
C01 with one change); the expected answers come from the files themselves."""

import importlib.util
import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook

from sakshya_trail import intake, pipeline, read, sort, trail
from sakshya_trail.store import Store

CODE = Path(__file__).resolve().parents[1]
C01 = CODE / "data" / "extra_reference" / "cases" / "C01"
_spec = importlib.util.spec_from_file_location("case_builder", CODE / "data" / "build_handmade_cases.py")
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)

A, BB, CC, DD, V9 = "999300000001", "999300000002", "999300000003", "999300000004", "999100000009"
M1, M2, M3 = "999200000201", "999200000202", "999200000203"
U, U2 = "436100000001", "436100000002"
STMT_HEADER = ["Tran Date", "Particulars", "Ref No", "Debit", "Credit", "Balance"]


@pytest.fixture
def db(tmp_path):
    with Store("C01", tmp_path / "runs") as s:
        yield s


def statement(path, acct, rows, opening="0.00", bank="Axis Bank"):
    B._write_csv(path, [["Bank Name", bank], ["Account Number", acct], ["Opening Balance", opening], [],
                        STMT_HEADER, *rows])
    return path


def report(path, layers, victims=(), ack="31511260000901"):
    B._trail_report(path, ack, list(victims), layers)
    return path


def money(acct, utr, frm, when, amount, disputed=None, bank="HDFC Bank"):
    return B._money(acct, utr, bank, frm, when, amount, amount if disputed is None else disputed)


def c01_copy(tmp_path, edit_m2=None, edit_report=None):
    out = []
    for p in sorted(x for x in C01.rglob("*") if x.is_file() and x.name != "case_meta.json"):
        q = tmp_path / "files" / p.name
        q.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(p, q)
        for name, edit in (("M2_icici.xlsx", edit_m2), ("31511260000101.xlsx", edit_report)):
            if edit and p.name == name:
                wb = load_workbook(q)
                edit(wb)
                wb.save(q)
        out.append(q)
    return out


def run(db, files):
    sort.classify(intake.add(db.case_id, files, db), db)
    return trail.run(read.run(db.case_id, db), db)


def codes(checks):
    return [k.code for k in checks]


def shares(db):
    pipeline.confirm_proposed_seeds(db, "IO (test)")
    res = pipeline.recompute(db)
    return {rule: {s.victim_id: s.total_paise for s in res.shares[rule]} for rule in ("sequence", "pro_rata")}


def row_of(ws, value):
    for row in ws.iter_rows():
        for cell in row:
            if cell.value == value:
                return cell.row
    raise AssertionError(value)


# ---------------------------------------------------------------- the same payment printed twice

def test_a_statement_added_twice_counts_each_payment_once(db, tmp_path):
    again = tmp_path / "M1_axis_downloaded_again.csv"
    again.write_bytes((C01 / "statements" / "M1_axis.csv").read_bytes() + b"\n")
    _, transfers, checks = run(db, [*c01_copy(tmp_path), again])
    assert len(transfers) == 6
    (k,) = [k for k in checks if k.code == "STATEMENT_OVERLAP"]
    assert k.severity == "warn" and "4 rows" in k.message and M1 in k.entity_ids
    assert shares(db) == {"sequence": {"V1": 1000000, "V2": 900000}, "pro_rata": {"V1": 760000, "V2": 1140000}}


def test_a_payment_without_utr_printed_in_two_reports_is_one_payment(db, tmp_path):
    row = money(CC, "", BB, "14/11/2026 11:00 AM", 100)
    r1 = report(tmp_path / "r1.xlsx", {2: [row]}, ack="31511260000901")
    r2 = report(tmp_path / "r2.xlsx", {2: [row]}, ack="31511260000902")
    _, transfers, _ = run(db, [r1, r2])
    assert [(t.from_entity, t.to_entity, t.amount_paise) for t in transfers] == [(BB, CC, 10000)]


def test_two_equal_rows_in_one_report_stay_two_payments(db, tmp_path):
    pay = money(CC, "", BB, "14/11/2026 11:00 AM", 100)
    atm = B._exit(CC, "Withdrawal through ATM", "HDFC Bank", "14/11/2026 11:30 AM", 50, 50, "S1AW0009 / Agra")
    r1 = report(tmp_path / "r1.xlsx", {2: [pay, pay], 3: [atm, atm]})
    r2 = report(tmp_path / "r2.xlsx", {2: [pay], 3: [atm]}, ack="31511260000902")   # repeats one of each
    _, transfers, _ = run(db, [r1, r2])
    assert sorted((t.exit_type or "pay", t.amount_paise) for t in transfers) == \
        [("atm", 5000), ("atm", 5000), ("pay", 10000), ("pay", 10000)]


# ---------------------------------------------------------------- documents that disagree

def test_one_utr_with_two_amounts_in_two_statements_is_one_payment_at_the_senders_amount(db, tmp_path):
    def edit(wb):
        ws = wb.active
        ws["F9"], ws["G9"], ws["G10"], ws["G11"] = 9000, 10000, 25000, 19000     # the receiver books Rs 9,000
    _, transfers, checks = run(db, c01_copy(tmp_path, edit_m2=edit))
    t3 = [t for t in transfers if t.utr == "435100000003"]
    assert [(t.from_entity, t.to_entity, t.amount_paise, t.trail_report_match) for t in t3] == \
        [(M1, M2, 1000000, "mismatch")]
    (k,) = [k for k in checks if k.code == "AMOUNT_MISMATCH"]
    assert (k.expected, k.observed) == ({"amount_paise": 1000000}, {"amount_paise": 900000})


def test_statements_naming_other_parties_for_one_utr_are_not_joined(db, tmp_path):
    sa = statement(tmp_path / "a.csv", A, [["14-11-2026 10:00:00", f"UPI/DR/{U}/{BB}/HDFC", U, "100.00", "", "900.00"]],
                   opening="1000.00")
    sc = statement(tmp_path / "c.csv", CC, [["14-11-2026 10:00:00", f"UPI/CR/{U}/{DD}/SBI", U, "", "100.00", "100.00"]])
    _, transfers, checks = run(db, [sa, sc])
    assert sorted((t.from_entity, t.to_entity) for t in transfers) == sorted([(A, BB), (DD, CC)])
    (k,) = [k for k in checks if k.code == "ACCOUNT_MISMATCH"]
    assert k.severity == "serious" and {A, CC} <= set(k.entity_ids)


def test_one_debit_and_two_credits_for_one_payment_leave_the_credits_out_and_say_so(db, tmp_path):
    sa = statement(tmp_path / "a.csv", A, [["14-11-2026 10:00:00", f"UPI/DR/{U}/{BB}/HDFC", U, "100.00", "", "900.00"]],
                   opening="1000.00")
    sb = statement(tmp_path / "b.csv", BB, [["14-11-2026 10:00:00", f"UPI/CR/{U}/{A}/AXIS", U, "", "100.00", "100.00"]])
    sc = statement(tmp_path / "c.csv", CC, [["14-11-2026 10:00:00", f"UPI/CR/{U}/{A}/AXIS", U, "", "100.00", "100.00"]])
    _, transfers, checks = run(db, [sa, sb, sc])
    (k,) = [k for k in checks if k.code == "AMBIGUOUS_MATCH"]
    credits = [o.obs_id for o in db.all("observations") if o.direction == "credit"]
    assert k.severity == "serious" and set(credits) <= set(k.obs_ids) and "not used" in k.message
    assert [(t.from_entity, t.to_entity) for t in transfers] == [(A, BB)]


def test_a_report_amount_that_differs_keeps_the_reports_layer_and_source(db, tmp_path):
    def edit(wb):
        act = wb["Action Taken by Bank"]
        act.cell(row=row_of(act, "435100000003"), column=8).value = 11000
    _, transfers, checks = run(db, c01_copy(tmp_path, edit_report=edit))
    t3 = next(t for t in transfers if t.utr == "435100000003")
    assert (t3.amount_paise, t3.layer, t3.layer_source, t3.report_row_kind, t3.seen_in) == \
        (1000000, 2, "report", "money_transfer_to", "both")
    assert any(s.file.endswith("31511260000101.xlsx") for s in t3.sources)
    assert codes(checks).count("AMOUNT_MISMATCH") == 1


@pytest.mark.parametrize("order", [1, -1])
def test_reports_that_disagree_on_layer_disputed_amount_and_time_are_shown(db, tmp_path, order):
    r1 = report(tmp_path / "r1.xlsx", {3: [money(CC, U, BB, "14/11/2026 11:05 AM", 100, 80)]}, ack="31511260000901")
    r2 = report(tmp_path / "r2.xlsx", {1: [money(CC, U, BB, "14/11/2026 11:00 AM", 100, 60)]}, ack="31511260000901")
    _, transfers, checks = run(db, [r1, r2][::order])                    # two versions of one complaint's report
    (t,) = transfers
    assert (t.layer, t.ts.strftime("%H:%M")) == (1, "11:00")
    (k,) = [k for k in checks if k.code == "SOURCES_DISAGREE" and t.transfer_id in k.transfer_ids]
    assert "layer" in k.message and "disputed" in k.message


def test_different_complaints_reports_may_print_other_layers_for_one_payment(db, tmp_path):
    r1 = report(tmp_path / "r1.xlsx", {2: [money(CC, U, BB, "14/11/2026 11:00 AM", 100, 80)]}, ack="31511260000901")
    r2 = report(tmp_path / "r2.xlsx", {1: [money(CC, U, BB, "14/11/2026 11:00 AM", 100, 60)]}, ack="31511260000902")
    _, transfers, checks = run(db, [r1, r2])
    assert [t.layer for t in transfers] == [1] and "SOURCES_DISAGREE" not in codes(checks)


def test_a_time_gap_between_two_reports_does_not_claim_a_statement(db, tmp_path):
    r1 = report(tmp_path / "r1.xlsx", {1: [money(CC, U, BB, "14/11/2026 11:00 AM", 100)]}, ack="31511260000901")
    r2 = report(tmp_path / "r2.xlsx", {1: [money(CC, U, BB, "17/11/2026 11:00 AM", 100)]}, ack="31511260000902")
    _, _, checks = run(db, [r1, r2])
    (k,) = [k for k in checks if k.code == "TIME_GAP"]
    assert "statement" not in k.message and "earliest" in k.message


def test_a_credit_from_a_case_account_missing_from_the_report_is_flagged(db, tmp_path):
    r = report(tmp_path / "r.xlsx", {1: [money(BB, U, A, "14/11/2026 10:00 AM", 100)]})
    sb = statement(tmp_path / "b.csv", BB, [["14-11-2026 10:00:00", f"UPI/CR/{U}/{A}/AXIS", U, "", "100.00", "100.00"]])
    sc = statement(tmp_path / "c.csv", CC, [["14-11-2026 10:30:00", f"UPI/CR/{U2}/{A}/AXIS", U2, "", "50.00", "50.00"]])
    _, transfers, checks = run(db, [r, sb, sc])
    t2 = next(t for t in transfers if t.utr == U2)
    assert [k.transfer_ids for k in checks if k.code == "NOT_IN_REPORT"] == [[t2.transfer_id]]


def test_not_in_report_promises_a_notice_only_where_no_statement_is_in(db, tmp_path):
    def edit(wb):
        act = wb["Action Taken by Bank"]
        act.delete_rows(row_of(act, "435100000004"))
        act.delete_rows(row_of(act, "435100000003"))
    _, transfers, checks = run(db, c01_copy(tmp_path, edit_report=edit))
    by_utr = {t.utr: t.transfer_id for t in transfers if t.utr}
    msg = {k.transfer_ids[0]: k.message for k in checks if k.code == "NOT_IN_REPORT"}
    assert "notice" not in msg[by_utr["435100000003"]]          # M2's statement is in the case
    assert "notice" in msg[by_utr["435100000004"]]              # M3's is not


def test_a_row_that_moves_no_money_alone_is_a_weak_sign_of_a_mule(db, tmp_path):
    wrong = B._exit(CC, "Wrong Transaction", "HDFC Bank", "14/11/2026 11:30 AM", 700, 700, "")
    entities, _, _ = run(db, [report(tmp_path / "r.xlsx", {1: [wrong]})])
    e = next(x for x in entities if x.entity_id == CC)
    assert e.party_class == "mule" and e.party_class_conf <= 0.5


# ---------------------------------------------------------------- every statement row gets one category (D-20)

def test_every_statement_row_gets_a_category_and_a_row_class(db, tmp_path):
    run(db, c01_copy(tmp_path))
    got = {(o.source.file.split("/")[-1], o.source.row): (o.category, o.row_class)
           for o in db.all("observations") if o.kind == "statement"}
    assert got == {("M1_axis.csv", 9): ("victim_credit", "trail"), ("M1_axis.csv", 10): ("cashout", "trail"),
                   ("M1_axis.csv", 11): ("case_transfer", "trail"), ("M1_axis.csv", 12): ("case_transfer", "trail"),
                   ("M2_icici.xlsx", 9): ("case_transfer", "trail"), ("M2_icici.xlsx", 10): ("victim_credit", "trail"),
                   ("M2_icici.xlsx", 11): ("cashout", "trail")}


def test_credits_from_outside_the_case_and_interest_are_not_trail_rows(db, tmp_path):
    s = statement(tmp_path / "a.csv", A, [
        ["14-11-2026 09:00:00", "NEFT/CR/SALARY NOV/ACME LTD", "N1234567", "", "500.00", "1500.00"],
        ["15-11-2026 09:00:00", "INT.PD:01-10-2026 TO 31-10-2026", "", "", "5.00", "1505.00"]], opening="1000.00")
    run(db, [s])
    got = sorted((o.category, o.row_class) for o in db.all("observations"))
    assert got == [("interest", "unrelated"), ("other_credit", "genuine")]
