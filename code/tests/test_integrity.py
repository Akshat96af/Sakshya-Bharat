"""Phase 3 review (18 Dec), fourth set: evidence stays what it was when it reached the police, the case folder
stays inside its runs folder, unrelated accounts are never merged, and the process log shows any change."""

import importlib.util
from pathlib import Path

import pytest
from openpyxl import Workbook

from sakshya_trail import intake, log, pipeline, read, sort, tables, trail
from sakshya_trail.store import Store

CODE = Path(__file__).resolve().parents[1]
C01 = CODE / "data" / "extra_reference" / "cases" / "C01"
M1_CSV = C01 / "statements" / "M1_axis.csv"
_spec = importlib.util.spec_from_file_location("case_builder", CODE / "data" / "build_handmade_cases.py")
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)
HEADER = ["Tran Date", "Particulars", "Ref No", "Debit", "Credit", "Balance"]


@pytest.fixture
def db(tmp_path):
    with Store("C01", tmp_path / "runs") as s:
        yield s


def codes(db):
    return [k.code for k in db.all("checks")]


# ---------------------------------------------------------------- the case folder stays where it belongs

@pytest.mark.parametrize("bad", ["../outside", "a/b", "..", "", "C01\\..\\x", "con fig"])
def test_a_case_id_that_is_not_a_plain_name_is_refused(tmp_path, bad):
    with pytest.raises(ValueError):
        Store(bad, tmp_path / "runs")
    with pytest.raises(ValueError):
        log.record(bad, 0, "intake", "x", "text", runs_dir=tmp_path / "runs")
    assert not (tmp_path / "outside").exists()


# ---------------------------------------------------------------- evidence stays what it was

def test_a_missing_case_copy_is_restored_from_the_file_added_again_and_shown(db):
    (ev,) = intake.add("C01", [M1_CSV], db)
    Path(ev.stored_path).unlink()
    (again,) = intake.add("C01", [M1_CSV], db)
    assert again.evidence_id == ev.evidence_id and intake.sha256_of(Path(ev.stored_path)) == ev.sha256
    assert any("restored" in k.message for k in db.all("checks") if k.code == "HASH_CHANGED")
    sort.classify([again], db)
    assert len(read.run("C01", db)) == 4


def test_a_changed_case_copy_is_kept_aside_when_restored(db):
    (ev,) = intake.add("C01", [M1_CSV], db)
    Path(ev.stored_path).write_text("changed", encoding="utf-8")
    intake.add("C01", [M1_CSV], db)
    assert intake.sha256_of(Path(ev.stored_path)) == ev.sha256
    kept = [p for p in Path(ev.stored_path).parent.iterdir() if "changed" in p.name]
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == "changed"


def test_a_missing_case_copy_is_never_sorted_or_read_quietly(db):
    evs = intake.add("C01", [M1_CSV], db)
    sort.classify(evs, db)
    Path(evs[0].stored_path).unlink()
    sort.classify(evs, db)
    assert db.get("evidence", evs[0].evidence_id).kind == "statement"
    assert read.run("C01", db) == []
    assert [k.severity for k in db.all("checks") if k.code == "HASH_CHANGED"] == ["serious"]


def test_a_copy_changed_after_reading_makes_the_results_provisional(tmp_path):
    store, res = pipeline.run_folder(C01, runs_dir=tmp_path / "runs")
    with store:
        assert not res.provisional
        p = Path(store.all("evidence")[0].stored_path)
        p.write_bytes(p.read_bytes() + b" ")
        res = pipeline.recompute(store)
    assert res.provisional and "HASH_CHANGED" in [k.code for k in res.checks]


def test_reading_parses_the_bytes_it_hashed(db, monkeypatch):
    sort.classify(intake.add("C01", [M1_CSV], db), db)
    monkeypatch.setattr(tables, "load", lambda *a, **k: pytest.fail("the file was opened a second time"))
    assert len(read.run("C01", db)) == 4


def test_a_file_that_cannot_be_copied_is_a_check_and_takes_no_id(db, monkeypatch):
    real = intake._copy_and_hash

    def copy(src, dst):
        if src.name == "M1_axis.csv":
            raise PermissionError("locked")
        return real(src, dst)
    monkeypatch.setattr(intake, "_copy_and_hash", copy)
    out = intake.add("C01", [M1_CSV, C01 / "statements" / "M2_icici.xlsx"], db)
    assert [e.evidence_id for e in out] == ["E01"] and "FILE_UNREADABLE" in codes(db)
    assert not list((db.workspace / "evidence").glob("*M1_axis*"))


def test_sorting_starts_from_the_stored_record(db):
    (ev,) = intake.add("C01", [M1_CSV], db)
    db.put("evidence", ev.evidence_id, ev.model_copy(update={"kind": "other", "kind_by": "officer", "kind_conf": 1.0}))
    sort.classify([ev], db)                                   # an old copy of the record, from before the officer
    assert (db.get("evidence", ev.evidence_id).kind, db.get("evidence", ev.evidence_id).kind_by) == ("other", "officer")


def test_a_huge_sparse_sheet_is_refused_not_expanded(tmp_path):
    wb = Workbook()
    wb.active["A1"], wb.active["ZZ200000"] = "x", "y"
    p = tmp_path / "sparse.xlsx"
    wb.save(p)
    with pytest.raises(ValueError, match="too large"):
        tables.load(p)
    assert sort.kind_of(p)[0] == "other"


# ---------------------------------------------------------------- unrelated accounts are never merged

def test_masked_account_numbers_at_two_banks_stay_two_accounts(db, tmp_path):
    files = []
    for bank, utr in (("State Bank of India", "439100000001"), ("Punjab National Bank", "439100000002")):
        p = tmp_path / f"{bank[:3]}.csv"
        B._write_csv(p, [["Bank Name", bank], ["Account Number", "XXXXXXXX1234"], ["Opening Balance", "0.00"], [],
                         HEADER, ["14-11-2026 10:00:00", f"UPI/CR/{utr}/999300000009/AXIS", utr, "", "100.00",
                                  "100.00"]])
        files.append(p)
    sort.classify(intake.add("C01", files, db), db)
    entities, transfers, checks = trail.run(read.run("C01", db), db)
    receivers = {t.to_entity for t in transfers}
    assert len(receivers) == 2 and all("1234" in r for r in receivers)
    assert {e.bank for e in entities if e.entity_id in receivers} == {"State Bank of India", "Punjab National Bank"}
    assert "MASKED_ACCOUNT_PARTIAL" in [k.code for k in checks]


# ---------------------------------------------------------------- the process log shows any change

def test_the_log_check_catches_a_changed_last_line_a_cut_and_junk(tmp_path):
    runs = tmp_path / "runs"
    store, _ = pipeline.run_folder(C01, runs_dir=runs)
    store.close()
    p = runs / "C01" / "process_log.jsonl"
    good = p.read_text(encoding="utf-8")
    assert log.chain_ok("C01", runs)
    lines = good.splitlines()
    p.write_text("\n".join([*lines[:-1], lines[-1].replace("Split", "Splat")]) + "\n", encoding="utf-8")
    assert not log.chain_ok("C01", runs)
    p.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    assert not log.chain_ok("C01", runs)
    for junk in ("{}\n", "not json\n"):
        p.write_text(junk, encoding="utf-8")
        assert not log.chain_ok("C01", runs)


def test_a_log_cut_from_the_end_stays_broken_after_the_next_step_is_logged(tmp_path):
    """Writing the next line must not hide lines cut from the end: the break is kept in the case file."""
    runs = tmp_path / "runs"
    store, _ = pipeline.run_folder(C01, runs_dir=runs)
    store.close()
    p = runs / "C01" / "process_log.jsonl"
    lines = p.read_text(encoding="utf-8").splitlines()
    assert len(lines) > 4 and log.chain_ok("C01", runs)
    p.write_text("\n".join(lines[:-3]) + "\n", encoding="utf-8", newline="\n")
    log.record("C01", 1, "decision", "note", "A later step", actor="officer", runs_dir=runs)
    assert not log.chain_ok("C01", runs)
    page = log.report("C01", runs)
    assert "Chain broken" in page and "Chain intact" not in page
    log.record("C01", 1, "decision", "note", "And another", actor="officer", runs_dir=runs)
    assert not log.chain_ok("C01", runs)


def test_a_log_that_was_never_cut_stays_intact_as_steps_are_added(tmp_path):
    runs = tmp_path / "runs"
    for i in range(3):
        log.record("X2", 0, "decision", "note", f"Step {i}", actor="officer", runs_dir=runs)
        assert log.chain_ok("X2", runs)


def test_the_intake_log_counts_only_bytes_it_copied(db):
    intake.add("C01", [M1_CSV], db)
    intake.add("C01", [M1_CSV], db)
    assert "0 new file(s) (0.0 KB)" in log.read("C01", db.runs_dir)[-1].plain_en


def test_the_reading_log_claims_no_balance_check_when_no_balances_are_printed(db, tmp_path):
    s = tmp_path / "no_balance.csv"
    B._write_csv(s, [["Account Number", "999300000001"], ["Tran Date", "Particulars", "Ref No", "Debit", "Credit"],
                     ["14-11-2026 10:00:00", "UPI/CR/439100000003/999300000009/AXIS", "439100000003", "", "100.00"]])
    sort.classify(intake.add("C01", [s], db), db)
    assert len(read.run("C01", db)) == 1
    text = log.read("C01", db.runs_dir)[-1].plain_en
    assert "continues" not in text and "no balances" in text.lower()


def test_call_records_kyc_and_login_logs_are_told_by_their_columns(tmp_path):
    """Noisy cases N01-N04 hold a CDR, a KYC sheet and a note: they were all sorted as 'other'."""
    from sakshya_trail import sort as sorting
    cases = {
        "cdr.csv": "Calling Number,Called Number,Call Date,Call Time,Duration (s),Cell ID,IMEI\n"
                   "9811111111,9822222222,01/11/2026,10:00:00,40,404-10-1234,356789012345678\n",
        "kyc.csv": "Customer ID,Customer Name,Account No,PAN (masked),Mobile,Address\n"
                   "1,A,999200000201,XXXXX1234X,98,X\n",
        "ip.csv": "IP Address,Login Time,User Agent,Port\n10.0.0.1,01/11/2026 10:00,Mozilla,443\n",
        "list.csv": "Name,Mobile,City\nA,98,Dehradun\n",          # one key word only: stays other
    }
    got = {}
    for name, text in cases.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
        got[name] = sorting.kind_of(tmp_path / name)[0].value
    assert got == {"cdr.csv": "cdr", "kyc.csv": "kyc", "ip.csv": "ip_log", "list.csv": "other"}


def test_call_records_kyc_and_login_logs_printed_in_a_pdf_are_told_by_their_columns(tmp_path):
    """A KYC sheet saved as a PDF was sorted as 'other' (uv, 23 Dec): the printed column names now tell it, as in a
    table; a fixed-width text without table cells too. A printed list with one key word stays other."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from data import pdfmake as pm

    tables_ = {
        "cdr": (["Calling Number", "Called Number", "Call Date", "Call Time", "Duration", "First Cell ID", "IMEI"],
                ["5511111111", "5522222222", "01/11/2026", "10:00:00", "40", "405-10-1234-11111", "356789012345678"]),
        "kyc": (["Customer ID", "Customer Name", "Account No", "PAN", "Aadhaar", "Mobile", "Address"],
                ["CIF100000001", "ASHA NEGI", "999200000201", "XXXXX1234X", "XXXX XXXX 1234", "5500000001", "Roorkee"]),
        "ip_log": (["User ID", "Login Time", "IP Address", "Port", "User Agent", "Session ID"],
                   ["asha1@ybl", "01-11-2026 10:00:00", "203.0.113.7", "443", "okhttp/4.9.3", "a1b2c3d4"]),
        "other": (["Name", "Mobile", "City"], ["ASHA NEGI", "5500000001", "Dehradun"]),
    }
    got = {}
    for kind, (header, row) in tables_.items():
        xs = [40 + 110 * i for i in range(len(header))]
        page = [(40, 50, 9, "SYNTHETIC DATA - NOT A REAL DOCUMENT")]
        for y, cells in ((80, header), *((95 + 13 * n, row) for n in range(5))):
            page += [(x, y, 6, c) for x, c in zip(xs, cells, strict=True)]
        (tmp_path / f"{kind}.pdf").write_bytes(pm.text_pdf([page], size=(842.0, 595.0)))
        got[f"{kind}.pdf"] = sort.kind_of(tmp_path / f"{kind}.pdf")[0].value
        lines = ["SYNTHETIC DATA - NOT A REAL DOCUMENT", "", *("".join(c.ljust(22) for c in r)
                                                            for r in (header, row, row))]
        (tmp_path / f"{kind}.txt").write_text("\n".join(lines), encoding="utf-8")
        got[f"{kind}.txt"] = sort.kind_of(tmp_path / f"{kind}.txt")[0].value
    assert got == {"cdr.pdf": "cdr", "kyc.pdf": "kyc", "ip_log.pdf": "ip_log", "other.pdf": "other",
                   "cdr.txt": "cdr", "kyc.txt": "kyc", "ip_log.txt": "ip_log", "other.txt": "other"}
