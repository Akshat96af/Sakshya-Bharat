"""Phase 3 tests: store, process log, intake, sort, read, trail, victims, and the case folders end to end.

Case folders: data/extra_reference/cases/C01 (design 6.5.1 + B6), SOP_ILL1, SOP_ILL2 (SOP Annexure V), built by
data/build_handmade_cases.py. Expected answers come from data/truth/<case>.json (copied from the design and
the SOP) and from the files themselves, never from the code under test. Everything runs offline.
"""

import builtins
import hashlib
import io
import shutil
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from sakshya_trail import contracts as c
from sakshya_trail import intake, log, pipeline, read, sort, trail
from sakshya_trail.store import Store

IST = timezone(timedelta(hours=5, minutes=30))
CODE = Path(__file__).resolve().parents[1]
CASES = CODE / "data" / "extra_reference" / "cases"
TRUTH = CODE / "data" / "extra_reference" / "truth"
M1, M2, M3, V1A, V2A = "999200000201", "999200000202", "999200000203", "999100000101", "999100000102"


def case_files(case_id):
    return sorted(p for p in (CASES / case_id).rglob("*") if p.is_file() and p.name != "case_meta.json")


@pytest.fixture
def db(tmp_path):
    with Store("C01", tmp_path / "runs") as s:
        yield s


def ingest(db, case_id="C01", files=None):
    ev = intake.add(db.case_id, files or case_files(case_id), db)
    sort.classify(ev, db)
    return read.run(db.case_id, db)


# ---------------------------------------------------------------- store and process log

def test_store_keeps_records_in_order_and_validates_them_again(db):
    e = c.Entity(entity_id="N1", accounts=["1"], upi_ids=[], names=[], bank=None, party_class="mule", layer=1,
                 party_class_conf=1.0, linked_by_utrs=[])
    db.replace("entities", [("N1", e), ("N2", e.model_copy(update={"entity_id": "N2"}))], group="trail")
    assert [x.entity_id for x in db.all("entities")] == ["N1", "N2"]
    db.replace("entities", [("N3", e.model_copy(update={"entity_id": "N3"}))], group="trail")
    assert [x.entity_id for x in db.all("entities")] == ["N3"]                 # a recomputed stage replaces
    with pytest.raises(ValidationError):
        db.put("entities", "bad", e.model_copy(update={"layer": 0}))            # copies skip validation; the store not
    assert db.revision() == 0 and db.bump() == 1 and db.revision() == 1


def test_store_decisions_are_append_only_and_the_latest_per_target_wins(db):
    t = datetime(2026, 12, 18, 9, 0, tzinfo=IST)
    seed = {"victim_id": "V1", "ack": None, "utr": "435100000001", "amount_paise": 2000000, "from_entity": "N1",
            "to_entity": "N2"}
    for i, v in enumerate(["V1", "V2"]):
        db.add_decision(c.Decision(decision_id=f"D{i}", case_id="C01", revision=0, target_type="seed",
                                   target_id="T1", action="confirm_seed", old_value_json=None,
                                   new_value_json={**seed, "victim_id": v}, note="", decided_at=t, decided_by="IO"))
    assert len(db.decisions()) == 2
    assert db.latest_decisions()[("seed", "T1")].new_value_json["victim_id"] == "V2"


def test_process_log_appends_numbered_lines_with_a_hash_chain(tmp_path):
    runs = tmp_path / "runs"
    a = log.record("C01", 0, "intake", "add", "Added 2 files.", counts=(2, 2, 0, 0), runs_dir=runs)
    b = log.record("C01", 1, "sort", "classify", "Sorted 2 files.", runs_dir=runs)
    assert (a.seq, b.seq, a.prev_hash) == (0, 1, None) and b.prev_hash is not None
    assert [e.step for e in log.read("C01", runs)] == ["intake", "sort"] and log.chain_ok("C01", runs)
    p = runs / "C01" / "process_log.jsonl"
    p.write_text(p.read_text(encoding="utf-8").replace("Added 2 files.", "Added 3 files."), encoding="utf-8")
    assert not log.chain_ok("C01", runs)


# ---------------------------------------------------------------- intake

def test_intake_copies_hashes_and_registers_every_file(db):
    files = case_files("C01")
    ev = intake.add("C01", files, db)
    assert [e.evidence_id for e in ev] == ["E01", "E02", "E03", "E04"]
    for e, f in zip(ev, files, strict=True):
        assert e.sha256 == hashlib.sha256(f.read_bytes()).hexdigest() and e.size_bytes == f.stat().st_size
        assert Path(e.stored_path).read_bytes() == f.read_bytes() and Path(e.stored_path).is_relative_to(db.workspace)
        assert (e.status, e.kind, e.kind_by) == ("ok", None, None)
        assert e.added_at.utcoffset() == timedelta(hours=5, minutes=30)
    assert e.file == "trail_report/31511260000102.xlsx"                         # path inside the case folder
    assert [x.evidence_id for x in db.all("evidence")] == ["E01", "E02", "E03", "E04"] and db.revision() == 1
    (entry,) = log.read("C01", db.runs_dir)
    assert (entry.step, entry.counts.in_, entry.counts.kept) == ("intake", 4, 4)
    assert [f.sha256 for f in entry.files] == [e.sha256 for e in ev]


def test_intake_hashes_big_files_in_chunks(db, tmp_path, monkeypatch):
    big = tmp_path / "big.bin"
    big.write_bytes(bytes(range(256)) * 20000)                                   # 5 MB, several chunks
    asked = []

    class Recorded:                                                              # notes how much each read asks for
        def __init__(self, f):
            self.f = f

        def read(self, n=-1):
            asked.append(n)
            return self.f.read(n)

        def write(self, b):
            return self.f.write(b)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()
    monkeypatch.setattr(intake, "open", lambda *a, **k: Recorded(builtins.open(*a, **k)), raising=False)
    (e,) = intake.add("C01", [big], db)
    assert e.sha256 == hashlib.sha256(big.read_bytes()).hexdigest()
    assert len(asked) >= 10 and set(asked) == {intake.CHUNK}                    # hashed and copied 1 MiB at a time


def test_intake_registers_the_same_file_once_and_says_so(db):
    f = case_files("C01")[0]
    first = intake.add("C01", [f], db)
    again = intake.add("C01", [f], db)
    assert again == first and len(db.all("evidence")) == 1
    assert [k.code for k in db.all("checks")] == ["DUPLICATE_FILE"]


def test_intake_keeps_exif_of_images(db, tmp_path):
    img = Image.new("RGB", (8, 8), "white")
    exif = Image.Exif()
    exif[0x0131] = "Synthetic Editor 1.0"                                        # Software
    exif[0x0132] = "2026:11:14 10:05:00"                                         # DateTime
    p = tmp_path / "upi.jpg"
    img.save(p, exif=exif)
    (e,) = intake.add("C01", [p], db)
    assert e.exif_json["Software"] == "Synthetic Editor 1.0" and e.exif_json["DateTime"] == "2026:11:14 10:05:00"
    (plain,) = intake.add("C01", [case_files("C01")[0]], db)
    assert plain.exif_json is None


# ---------------------------------------------------------------- sort (file kind by structure first)

def test_sort_tells_statements_from_trail_reports_by_their_structure(db, tmp_path):
    shot = tmp_path / "pay.png"
    Image.new("RGB", (8, 8)).save(shot)
    note = tmp_path / "note.txt"
    note.write_text("call me later", encoding="utf-8")
    ev = sort.classify(intake.add("C01", [*case_files("C01"), shot, note], db), db)
    kinds = {Path(e.file).name: (e.kind, e.kind_by) for e in ev}
    assert kinds["M1_axis.csv"] == kinds["M2_icici.xlsx"] == ("statement", "structure")
    assert kinds["31511260000101.xlsx"] == ("trail_report", "structure")
    assert kinds["pay.png"] == ("screenshot", "structure")
    assert kinds["note.txt"][0] == "other"
    assert all(e.kind_conf >= 0.9 for e in ev if e.kind in ("statement", "trail_report"))
    unsure = [k for k in db.all("checks") if k.code == "FILE_KIND_UNSURE"]
    assert len(unsure) == 1 and unsure[0].sources[0].file.endswith("note.txt")
    assert [x.kind for x in db.all("evidence")] == [e.kind for e in ev]          # stored as well


# ---------------------------------------------------------------- read: statements

def test_read_csv_statement_maps_the_columns_and_reads_every_row(db):
    obs = ingest(db)
    m1 = [o for o in obs if o.kind == "statement" and o.statement_owner == M1]
    assert [(o.direction, o.amount_paise, o.utr, o.balance_after_paise) for o in m1] == [
        ("credit", 2000000, "435100000001", 2500000), ("debit", 800000, None, 1700000),
        ("debit", 1000000, "435100000003", 700000), ("debit", 400000, "435100000004", 300000)]
    assert m1[0].ts == datetime(2026, 11, 14, 10, 0, tzinfo=IST) and m1[0].value_date.isoformat() == "2026-11-14"
    assert m1[0].counterparty_acct == V1A and m1[2].counterparty_acct == M2
    assert (m1[1].exit_type, m1[1].txn_type, m1[2].txn_type, m1[3].txn_type) == ("atm", "ATM", "UPI", "IMPS")
    assert [o.row_index for o in m1] == [9, 10, 11, 12] and m1[0].source.row == 9 and m1[0].ts_ref.row == 9
    assert m1[0].ts_ref.column == "Tran Date" and m1[0].provenance.method == "parser" and not m1[0].ai_read
    s = {x.owner_acct: x for x in db.all("statements")}[M1]
    assert (s.bank, s.opening_balance_paise, s.closing_balance_paise, s.row_count) == ("Axis Bank", 500000, 300000, 4)
    assert (s.period_start.isoformat(), s.period_end.isoformat(), s.layout) == ("2026-11-01", "2026-11-30",
                                                                                 "known:std_columns")


def test_read_xlsx_statement_with_other_column_names_and_an_opening_row(db):
    obs = ingest(db)
    m2 = [o for o in obs if o.kind == "statement" and o.statement_owner == M2]
    assert [(o.direction, o.amount_paise, o.row_index) for o in m2] == [
        ("credit", 1000000, 9), ("credit", 1500000, 10), ("debit", 600000, 11)]
    assert m2[2].exit_type == "aeps" and m2[0].source.sheet == "Statement"
    s = {x.owner_acct: x for x in db.all("statements")}[M2]
    assert (s.bank, s.opening_balance_paise, s.closing_balance_paise) == ("ICICI Bank", 100000, 2000000)


def test_read_takes_the_opening_balance_from_the_first_row_when_none_is_printed(tmp_path):
    with Store("SOP_ILL2", tmp_path) as db:
        ingest(db, "SOP_ILL2")
        (s,) = db.all("statements")
        assert (s.opening_balance_paise, s.closing_balance_paise) == (0, 20654300)


def test_read_balance_chain_break_points_to_the_row(db, tmp_path):
    bad = tmp_path / "M1_axis.csv"
    bad.write_text((CASES / "C01" / "statements" / "M1_axis.csv").read_text(encoding="utf-8")
                   .replace(",8000.00,,17000.00", ",8000.00,,17500.00"), encoding="utf-8")
    ingest(db, files=[bad])
    breaks = [k for k in db.all("checks") if k.code == "BALANCE_BREAK"]
    assert [(k.severity, k.sources[0].row) for k in breaks] == [("serious", 10), ("serious", 11)]
    assert breaks[0].expected == {"balance_paise": 1700000} and breaks[0].observed == {"balance_paise": 1750000}


def test_read_statement_without_a_known_header_is_an_unknown_layout(db, tmp_path):
    odd = tmp_path / "odd.csv"
    odd.write_text("Date;Narration;Amount\n14-11-2026;something;100\n", encoding="utf-8")
    ev = intake.add("C01", [odd], db)
    sort.classify(ev, db)
    db.put("evidence", ev[0].evidence_id, ev[0].model_copy(update={"kind": "statement", "kind_conf": 1.0,
                                                                   "kind_by": "officer"}))
    assert read.run("C01", db) == []
    assert [k.code for k in db.all("checks") if k.stage == "reading"][-1] == "UNKNOWN_LAYOUT"


# ---------------------------------------------------------------- read: trail report

def test_read_trail_report_keeps_layers_row_kinds_and_disputed_amounts(db):
    obs = ingest(db)
    rep = [o for o in obs if o.kind == "trail_report" and o.source.file == "trail_report/31511260000101.xlsx"]
    victim_rows = [o for o in rep if o.source.sheet == "Fraudulent Transaction Details"]
    assert [(o.claim_payer_acct, o.utr, o.amount_paise, o.ts) for o in victim_rows] == \
        [(V1A, "435100000001", 2000000, datetime(2026, 11, 14, 10, 0, tzinfo=IST))]
    assert victim_rows[0].raw["acknowledgement_no"] == "31511260000101"
    assert victim_rows[0].raw["complainant"] == "Victim 1"
    act = [o for o in rep if o.source.sheet == "Action Taken by Bank"]
    assert [(o.report_layer, o.report_row_kind, o.claim_payer_acct, o.counterparty_acct, o.amount_paise,
             o.report_disputed_paise) for o in act] == [
        (1, "money_transfer_to", V1A, M1, 2000000, 2000000),
        (1, "withdrawal_through_atm", M1, None, 800000, 800000),
        (2, "money_transfer_to", M1, M2, 1000000, 1000000),
        (2, "money_transfer_to", M1, M3, 400000, 400000),
        (2, "aeps", M2, None, 600000, 600000)]
    assert [o.exit_type for o in act] == [None, "atm", None, None, "aeps"]
    assert act[1].raw["atm_id_place"] == "S1AW000123 / Dehradun" and act[0].statement_owner is None


def test_read_trail_report_with_dates_only_marks_the_time_as_a_date(tmp_path):
    with Store("SOP_ILL2", tmp_path) as db:
        obs = ingest(db, "SOP_ILL2")
        rep = [o for o in obs if o.kind == "trail_report"]
        assert rep and all(o.ts.hour == 0 and o.ts.minute == 0 and o.raw["ts_precision"] == "date" for o in rep)


# ---------------------------------------------------------------- trail: transfers, entities, checks

def test_trail_builds_one_transfer_per_payment_from_statements_and_reports(db):
    entities, transfers, checks = trail.run(ingest(db), db)
    got = sorted((t.utr, t.from_entity, t.to_entity, t.amount_paise, t.exit_type) for t in transfers if t.utr)
    assert got == [("435100000001", V1A, M1, 2000000, None), ("435100000003", M1, M2, 1000000, None),
                   ("435100000004", M1, M3, 400000, None), ("435100000005", V2A, M2, 1500000, None)]
    exits = sorted((t.from_entity, t.amount_paise, t.exit_type) for t in transfers if t.exit_type)
    assert exits == [(M1, 800000, "atm"), (M2, 600000, "aeps")]                 # the AePS row of two reports: once
    assert len(transfers) == 6 and len({t.transfer_id for t in transfers}) == 6
    t3 = next(t for t in transfers if t.utr == "435100000003")
    assert (t3.seen_in, t3.trail_report_match, t3.layer, t3.layer_source) == ("both", "matched", 2, "report")
    assert t3.ts == datetime(2026, 11, 14, 10, 40, tzinfo=IST) and t3.ts_ref.column == "Tran Date"
    assert t3.report_row_kind == "money_transfer_to" and t3.report_disputed_paise == 1000000
    assert len(t3.obs_ids) == 3 and {s.file for s in t3.sources} == {"statements/M1_axis.csv",
                                                                     "statements/M2_icici.xlsx",
                                                                     "trail_report/31511260000101.xlsx"}
    assert db.all("transfers") == transfers and db.all("entities") == entities


def test_trail_gives_party_classes_and_keeps_the_printed_layers(db):
    entities, _, _ = trail.run(ingest(db), db)
    e = {x.entity_id: x for x in entities}
    assert (e[V1A].party_class, e[V1A].layer) == ("victim", None) and e[V2A].party_class == "victim"
    assert [(e[m].party_class, e[m].layer) for m in (M1, M2, M3)] == [("mule", 1), ("mule", 1), ("mule", 2)]
    assert e[M1].bank == "Axis Bank" and e[M3].bank == "HDFC Bank"
    assert sorted(x.party_class for x in entities if x.party_class == "cashout_point") == ["cashout_point"] * 2


def test_trail_proposes_each_victim_payment_as_a_seed(db):
    _, _, checks = trail.run(ingest(db), db)
    seeds = [k for k in checks if k.code == "SEED_PROPOSED"]
    assert sorted(k.expected["victim_id"] for k in seeds) == ["V1", "V2"]
    assert all(k.severity == "info" and len(k.transfer_ids) == 1 for k in seeds)


def test_trail_report_row_without_a_statement_is_report_only(db):
    files = [f for f in case_files("C01") if f.name != "M1_axis.csv"]
    _, transfers, checks = trail.run(ingest(db, files=files), db)
    t1 = next(t for t in transfers if t.utr == "435100000001")
    assert (t1.seen_in, t1.trail_report_match) == ("report_only", "no_statement")
    assert t1.ts_ref.column == "Txn Date"                                        # the report's time, said so
    assert "REPORT_ROW_NO_STATEMENT" in [k.code for k in checks]


def test_trail_statement_debit_missing_from_the_report_is_flagged(db, tmp_path):
    f = tmp_path / "M1_axis.csv"
    text = (CASES / "C01" / "statements" / "M1_axis.csv").read_text(encoding="utf-8")
    f.write_text(text.replace("Closing Balance,3000.00",
                              "14-11-2026 13:00:00,14-11-2026,IMPS/DR/435100000099/999200000299/BOB,435100000099,"
                              "1000.00,,2000.00\nClosing Balance,2000.00"), encoding="utf-8")
    files = [f, *[p for p in case_files("C01") if p.name != "M1_axis.csv"]]
    _, transfers, checks = trail.run(ingest(db, files=files), db)
    t = next(t for t in transfers if t.utr == "435100000099")
    assert (t.seen_in, t.trail_report_match, t.to_entity) == ("statement_only", "not_in_report", "999200000299")
    assert [k.transfer_ids for k in checks if k.code == "NOT_IN_REPORT"] == [[t.transfer_id]]


def test_trail_abstains_when_two_rows_fit_one_payment(db, tmp_path):
    f = tmp_path / "M1_axis.csv"
    text = (CASES / "C01" / "statements" / "M1_axis.csv").read_text(encoding="utf-8")
    f.write_text(text.replace("Closing Balance,3000.00",
                              "14-11-2026 11:05:00,14-11-2026,IMPS/DR/435100000004/999200000203/HDFC,435100000004,"
                              "4000.00,,-1000.00\nClosing Balance,-1000.00"), encoding="utf-8")
    files = [f, *[p for p in case_files("C01") if p.name != "M1_axis.csv"]]
    _, transfers, checks = trail.run(ingest(db, files=files), db)
    amb = [k for k in checks if k.code == "AMBIGUOUS_MATCH"]
    assert len(amb) == 1 and len(amb[0].obs_ids) >= 2
    assert not any(t.utr == "435100000004" and t.seen_in == "both" for t in transfers)


def test_trail_time_more_than_24_hours_apart_is_a_check(db, tmp_path):
    f = tmp_path / "31511260000102.xlsx"
    shutil.copy(CASES / "C01" / "trail_report" / "31511260000102.xlsx", f)
    from openpyxl import load_workbook
    wb = load_workbook(f)
    ws = wb["Action Taken by Bank"]
    for row in ws.iter_rows():
        for cell in row:
            if cell.value == "14/11/2026 11:30 AM":
                cell.value = "16/11/2026 11:30 AM"
    wb.save(f)
    files = [f, *[p for p in case_files("C01") if p.name != "31511260000102.xlsx"]]
    _, transfers, checks = trail.run(ingest(db, files=files), db)
    gaps = [k for k in checks if k.code == "TIME_GAP"]
    assert len(gaps) == 1 and gaps[0].severity == "warn"
    t5 = next(t for t in transfers if t.utr == "435100000005")
    assert t5.ts == datetime(2026, 11, 14, 11, 30, tzinfo=IST)                  # the statement's time wins


# ---------------------------------------------------------------- victims and seeds

def test_victims_come_from_case_meta_and_the_trail_report_and_seeds_need_the_officer(tmp_path):
    store, res = pipeline.run_folder(CASES / "C01", runs_dir=tmp_path)
    with store:
        assert [(v.victim_id, v.name_label, v.ncrp_ack_no, v.loss_gross_paise, v.seed_transfer_ids)
                for v in res.victims] == [("V1", "Victim 1", "31511260000101", 2000000, []),
                                          ("V2", "Victim 2", "31511260000102", 1500000, [])]
        assert all(s.total_paise == 0 for shares in res.shares.values() for s in shares)   # nothing before confirmation
        n = pipeline.confirm_proposed_seeds(store, decided_by="IO (test)")
        assert n == 2 and all(d.action == "confirm_seed" for d in store.decisions())
        res = pipeline.recompute(store)
        assert [len(v.seed_transfer_ids) for v in res.victims] == [1, 1]


# ---------------------------------------------------------------- end to end (files -> split), offline

def truth(case_id):
    return c.TruthFile.model_validate_json((TRUTH / f"{case_id}.json").read_text(encoding="utf-8"))


def run_case(case_id, runs_dir):
    store, _ = pipeline.run_folder(CASES / case_id, runs_dir=runs_dir)
    pipeline.confirm_proposed_seeds(store, decided_by="IO (test)")
    res = pipeline.recompute(store)
    store.close()
    return res


@pytest.mark.parametrize("case_id", ["C01", "SOP_ILL1", "SOP_ILL2"])
def test_case_folder_end_to_end_matches_its_truth_file(case_id, tmp_path):
    want = truth(case_id)
    res = run_case(case_id, tmp_path)
    assert [(v.victim_id, v.loss_gross_paise, v.loss_net_paise) for v in res.victims] == \
        [(v.victim_id, v.loss_gross_paise, v.loss_net_paise) for v in want.victims]
    for rule in ("sequence", "pro_rata"):
        w = getattr(want.splits, rule)
        assert {s.victim_id: s.total_paise for s in res.shares[rule]} == {s.victim_id: s.total_paise for s in w.shares}
        got_holds = {a.entity_id: (a.hold_paise, a.hold_kind) for a in res.splits[rule]}
        for h in w.holds:
            assert got_holds[h.account_or_upi] == (h.hold_paise, h.hold_kind), (rule, h.account_or_upi)
        assert {n.entity_id: n.ceiling_paise for n in res.notices[rule]} == \
            {n.account_or_upi: n.ceiling_paise for n in want.next_notices}
        assert not [k for k in res.checks if k.severity == "serious"], [k.message for k in res.checks]
    for p in want.party_classes:
        e = next(x for x in res.entities if p.account_or_upi in x.accounts)
        assert (e.party_class, e.layer) == (p.class_, p.layer)
    got_t = sorted((t.utr, t.from_entity, t.to_entity, t.amount_paise) for t in res.transfers if t.utr)
    assert got_t == sorted((t.utr, t.from_, t.to, t.amount_paise) for t in want.transfers)
    for p in want.planted:
        assert p.expect_check in [k.code for k in res.checks]
    with Store(case_id, tmp_path) as store:
        rows = {(o.source.file, o.source.row): o for o in store.all("observations") if o.kind == "statement"}
    assert all(o.category and o.row_class for o in rows.values())        # every statement row, one category (D-20)
    for r in want.row_classes:
        assert rows[(r.file, r.row)].row_class == r.class_, (r.file, r.row)


def test_end_to_end_gives_the_same_split_every_time(tmp_path):
    a = run_case("C01", tmp_path / "a")
    b = run_case("C01", tmp_path / "b")
    for rule in ("sequence", "pro_rata"):
        for part in ("splits", "shares", "notices"):
            assert [x.model_dump_json() for x in getattr(a, part)[rule]] == \
                [x.model_dump_json() for x in getattr(b, part)[rule]]
    assert [x.model_dump_json() for x in a.transfers] == [x.model_dump_json() for x in b.transfers]
    assert [x.model_dump_json() for x in a.entities] == [x.model_dump_json() for x in b.entities]
    assert [(k.check_id, k.code, k.severity, k.message) for k in a.checks] == \
        [(k.check_id, k.code, k.severity, k.message) for k in b.checks]


def test_end_to_end_runs_offline_and_never_opens_a_truth_file(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        raise OSError("network is off in this test")
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    real_open, real_io_open = builtins.open, io.open

    def guarded(opener):
        def inner(file, *args, **kwargs):
            if "truth" in Path(str(file)).parts:
                raise AssertionError(f"the pipeline opened a truth file: {file}")
            return opener(file, *args, **kwargs)
        return inner
    monkeypatch.setattr(builtins, "open", guarded(real_open))
    monkeypatch.setattr(io, "open", guarded(real_io_open))
    res = run_case("C01", tmp_path)
    assert {s.victim_id: s.total_paise for s in res.shares["pro_rata"]} == {"V1": 760000, "V2": 1140000}


def test_process_log_tells_each_step_in_plain_words(tmp_path):
    run_case("C01", tmp_path)
    steps = [e.step for e in log.read("C01", tmp_path)]
    for step in ("intake", "sort", "read", "trail", "split"):
        assert step in steps
    assert log.chain_ok("C01", tmp_path)
    entries = log.read("C01", tmp_path)
    assert [e.seq for e in entries] == list(range(len(entries))) and all(e.plain_en.endswith(".") for e in entries)
    added = next(e for e in entries if e.step == "intake")
    assert added.files and all(f"{f.evidence_id}, sha256 {f.sha256[:12]}" in added.plain_en for f in added.files)
    reading = next(e for e in entries if e.step == "read")
    assert reading.plain_en.startswith("Read 4 file(s): 2 statement(s) with 7 rows and 9 trail-report rows. Every")
    last = entries[-1]
    assert last.step == "split" and "sequence:" in last.plain_en and "pro-rata:" in last.plain_en


def test_command_line_prints_each_check_with_the_rule_it_belongs_to(tmp_path, capsys):
    assert pipeline.main([str(CASES / "C01"), "--confirm-seeds", "--runs", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    head, checks = out.split("\nchecks:\n")
    assert "pro-rata:" in head and "DISPUTED_VS_COMPUTED" not in head
    lines = [x for x in checks.splitlines() if "DISPUTED_VS_COMPUTED" in x]
    assert len(lines) == 2 and "(sequence)" in lines[0] and "(pro-rata)" in lines[1]
