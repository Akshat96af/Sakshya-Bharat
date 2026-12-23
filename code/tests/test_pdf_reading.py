"""PDF statements and NCRP complaints, read by fixed rules: the text layer, scanned pages through OCR (a fake engine
here, no model needed), the officer's form when neither works, and the place of every row (page, line, box).

The anchor: C01 with its ICICI statement as a PDF (same facts as the XLSX) gives the same trail and split.
"""

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from data import pdfmake as pm
from sakshya_trail import claims, pdfread, pipeline, read, review
from sakshya_trail.common import norm_label
from sakshya_trail.contracts import IST, CheckCode, EvidenceKind, KindBy, ObservationKind, ProvenanceMethod, Severity

C01 = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases" / "C01"
OFFICER = "SI Synthetic Reviewer"

M2_COLUMNS = [("S No.", 40, "l"), ("Transaction Date", 68, "l"), ("Cheque/Ref No", 145, "l"),
              ("Transaction Remarks", 220, "l"), ("Withdrawal (INR)", 420, "r"), ("Deposit (INR)", 490, "r"),
              ("Balance (INR)", 560, "r")]
M2_DETAILS = ["Bank Name : ICICI Bank", "Account Number : 999200000202", "Account Holder : SYNTHETIC HOLDER TWO",
              "Statement Period : 01-11-2026 to 30-11-2026"]
M2_ROWS = [["1", "01/11/2026", "", "OPENING BALANCE", "", "", "1,000.00"],
           ["2", "14/11/2026 10:40", "435100000003", "UPI/CR/435100000003/\n999200000201/AXIS", "", "10,000.00",
            "11,000.00"],
           ["3", "14/11/2026 11:30", "435100000005", "NEFT/CR/435100000005/\n999100000102/PNB", "", "15,000.00",
            "26,000.00"],
           ["4", "14/11/2026 12:00", "", "AEPS/WDL/AEPS77001/\nHARIDWAR", "6,000.00", "", "20,000.00"]]
TITLE = ["ICICI Bank", "SYNTHETIC DATA - NOT A REAL DOCUMENT"]


def m2_pages(rows=M2_ROWS, per_page=2, after=("Closing Balance : 20,000.00",)):
    return pm.statement_pages(TITLE, M2_DETAILS, M2_COLUMNS, rows, after=list(after), rows_per_page=per_page)


@pytest.fixture(autouse=True)
def fresh_memo():
    pdfread._memo.clear()
    yield
    pdfread._memo.clear()


class PageOcr:
    """An OCR engine in this process: it 'reads' the boxes it was given, whatever the picture."""
    disabled = None

    def __init__(self, words):
        self.words, self.calls = words, 0

    def stop(self):
        pass

    def read(self, path, engines=("paddleocr",), sha256=None):
        self.calls += 1
        return {"engine": "paddleocr", "engine_model": "fake page reader 0.0", "seconds": 0.01, "notes": [],
                "check": None, "result": {"text": "\n".join(w["text"] for w in self.words), "words": self.words}}


@pytest.fixture
def ocr_engine(tmp_path, monkeypatch):
    """Install a fake OCR engine for the test: ocr_engine(words) -> the engine (its calls are counted)."""
    monkeypatch.setattr(claims, "CACHE_DIR", tmp_path / "ocr_cache")
    monkeypatch.setattr(claims, "tesseract_ready", lambda: "Tesseract is not installed")
    monkeypatch.setattr(claims, "engine_label", lambda engine: f"{engine} test-version")

    def install(words):
        engine = PageOcr(words)
        claims.set_worker(engine)
        monkeypatch.setattr(claims, "paddle_ready", lambda: None)
        return engine

    yield install
    claims.set_worker(None)


@pytest.fixture
def no_ocr(tmp_path, monkeypatch):
    monkeypatch.setattr(claims, "CACHE_DIR", tmp_path / "ocr_cache")
    monkeypatch.setattr(claims, "paddle_ready", lambda: "PaddleOCR is not installed")
    monkeypatch.setattr(claims, "tesseract_ready", lambda: "Tesseract is not installed")


def c01_with(tmp_path, remove=(), add=None) -> Path:
    folder = tmp_path / "C01"
    shutil.copytree(C01, folder)
    for rel in remove:
        (folder / rel).unlink()
    for rel, data in (add or {}).items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_bytes(data)
    return folder


def run(folder, tmp_path, name="runs"):
    store, res = pipeline.run_folder(folder, tmp_path / name)
    return store, res


def evidence_named(store, name):
    return next(e for e in store.all("evidence") if e.file.endswith(name))


def summary(store, res):
    """What the officer acts on: the payments, the holds under both rules, the victims' shares."""
    names = {e.entity_id: tuple(sorted(e.accounts)) for e in res.entities}
    payments = sorted((t.utr or "", t.amount_paise, names[t.from_entity], names[t.to_entity], t.ts.isoformat())
                      for t in res.transfers)
    holds = {rule: sorted((names[a.entity_id], a.hold_paise, a.hold_kind.value) for a in splits)
             for rule, splits in res.splits.items()}
    shares = {rule: sorted((s.victim_id, s.total_paise) for s in shares) for rule, shares in res.shares.items()}
    return payments, holds, shares


# ---------------------------------------------------------------- text PDFs

def test_a_pdf_statement_gives_the_same_trail_and_split_as_the_xlsx(tmp_path):
    xlsx_store, xlsx = run(C01, tmp_path, "runs_xlsx")
    folder = c01_with(tmp_path, remove=["statements/M2_icici.xlsx"],
                      add={"statements/M2_icici.pdf": pm.text_pdf(m2_pages())})
    store, res = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "M2_icici.pdf")
        assert (ev.kind, ev.kind_by) == (EvidenceKind.statement, KindBy.structure)
        st = next(s for s in store.all("statements") if s.evidence_id == ev.evidence_id)
        assert (st.owner_acct, st.bank, st.opening_balance_paise, st.closing_balance_paise, st.row_count) == \
            ("999200000202", "ICICI Bank", 100_000, 2_000_000, 3)
        assert st.layout == "known:pdf_columns"
        assert not [k for k in store.all("checks") if k.code in (CheckCode.BALANCE_BREAK, CheckCode.UNKNOWN_LAYOUT,
                                                                  CheckCode.FILE_KIND_UNSURE)]
        assert summary(store, res) == summary(xlsx_store, xlsx)
    finally:
        store.close()
        xlsx_store.close()


def test_every_pdf_row_keeps_its_page_line_and_box(tmp_path):
    folder = c01_with(tmp_path, remove=["statements/M2_icici.xlsx"],
                      add={"statements/M2_icici.pdf": pm.text_pdf(m2_pages())})
    store, _ = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "M2_icici.pdf")
        rows = sorted((o for o in store.all("observations") if o.source.evidence_id == ev.evidence_id),
                      key=lambda o: o.row_index)
        assert [(o.source.page, o.utr, o.amount_paise) for o in rows] == \
            [(1, "435100000003", 1_000_000), (2, "435100000005", 1_500_000), (2, None, 600_000)]
        first = rows[0]
        assert first.raw["narration"] == "UPI/CR/435100000003/999200000201/AXIS"   # wrapped over two lines
        x0, top, x1, bottom = first.source.bbox
        assert 0 <= x0 < x1 <= 595 and 0 <= top < bottom <= 842 and bottom - top > 15   # both lines in the box
        assert first.source.row >= 7                                               # its line on the page
        assert first.field_sources["ts"] == first.source and first.ts_ref.row is None
        assert len({o.obs_id for o in rows}) == 3
        assert rows[2].raw["narration"] == "AEPS/WDL/AEPS77001/HARIDWAR" and rows[2].exit_type.value == "aeps"
    finally:
        store.close()


def test_a_balance_break_in_a_pdf_names_the_page_and_line(tmp_path):
    rows = [list(r) for r in M2_ROWS]
    rows[1][6] = "11,500.00"                                     # the row after it no longer follows
    folder = c01_with(tmp_path, remove=["statements/M2_icici.xlsx"],
                      add={"statements/M2_icici.pdf": pm.text_pdf(m2_pages(rows, per_page=10))})
    store, _ = run(folder, tmp_path)
    try:
        breaks = [k for k in store.all("checks") if k.code == CheckCode.BALANCE_BREAK]
        assert breaks and all(k.severity == Severity.serious for k in breaks)
        assert any("page 1, line" in k.message for k in breaks)
        assert all(s.page == 1 and s.bbox for k in breaks for s in k.sources)
    finally:
        store.close()


def test_the_holder_printed_in_a_pdf_is_shown(tmp_path):
    path = tmp_path / "M2.pdf"
    path.write_bytes(pm.text_pdf(m2_pages()))
    details = read.printed_details(path)
    assert details and details[0]["holder"] == "SYNTHETIC HOLDER TWO" and details[0]["account"] == "999200000202"
    assert read.printed_details(path, path.read_bytes()) == details


# ---------------------------------------------------------------- scanned pages

def scanned_m2(low=None):
    items = m2_pages(per_page=10)[0]
    return pm.image_pdf([pm.render(items)]), pm.ocr_words(items, low=low)


def test_a_scanned_statement_is_read_by_ocr_and_low_confidence_is_flagged(tmp_path, ocr_engine):
    data, words = scanned_m2(low={"15,000.00": 0.55})
    engine = ocr_engine(words)
    folder = c01_with(tmp_path, remove=["statements/M2_icici.xlsx"], add={"statements/M2_scan.pdf": data})
    store, res = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "M2_scan.pdf")
        assert ev.kind == EvidenceKind.statement
        st = next(s for s in store.all("statements") if s.evidence_id == ev.evidence_id)
        assert st.layout == "known:pdf_ocr_columns" and st.row_count == 3
        rows = [o for o in store.all("observations") if o.source.evidence_id == ev.evidence_id]
        assert {o.provenance.method for o in rows} == {ProvenanceMethod.ocr_rules}
        assert all(o.source.page == 1 and o.source.bbox for o in rows)
        low = [k for k in store.all("checks") if k.code == CheckCode.OCR_LOW_CONFIDENCE]
        assert len(low) == 1 and low[0].severity == Severity.warn and "page 1, line" in low[0].message
        neft = next(o for o in rows if o.utr == "435100000005")
        assert low[0].obs_ids == [neft.obs_id] and neft.fields_conf["amount_paise"] == pytest.approx(0.55)
        assert engine.calls == 1                                 # read once: sorting and reading share it
        xlsx_store, xlsx = run(C01, tmp_path, "runs_xlsx")
        try:
            assert summary(store, res) == summary(xlsx_store, xlsx)
        finally:
            xlsx_store.close()
    finally:
        store.close()


def typed_m2() -> dict:
    t = lambda hh, mm: datetime(2026, 11, 14, hh, mm, tzinfo=IST).isoformat()     # noqa: E731
    return {"account": "999200000202", "bank": "ICICI Bank", "holder": "SYNTHETIC HOLDER TWO",
            "opening_balance_paise": 100_000,
            "rows": [{"ts": t(10, 40), "narration": "UPI/CR/435100000003/999200000201/AXIS", "utr": "435100000003",
                      "credit_paise": 1_000_000, "balance_paise": 1_100_000, "page": 1},
                     {"ts": t(11, 30), "narration": "NEFT/CR/435100000005/999100000102/PNB", "utr": "435100000005",
                      "credit_paise": 1_500_000, "balance_paise": 2_600_000, "page": 1},
                     {"ts": t(12, 0), "narration": "AEPS/WDL/AEPS77001/HARIDWAR", "debit_paise": 600_000,
                      "balance_paise": 2_000_000, "page": 1}]}


def test_with_no_ocr_engine_the_officer_sets_the_kind_and_types_the_statement(tmp_path, no_ocr):
    data, _ = scanned_m2()
    folder = c01_with(tmp_path, remove=["statements/M2_icici.xlsx"], add={"statements/M2_scan.pdf": data})
    store, _ = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "M2_scan.pdf")
        # nothing could be read to tell what it is, but it is in statements/: its folder makes it a statement (23 Dec)
        assert (ev.kind, ev.kind_by) == (EvidenceKind.statement, KindBy.structure)
        assert not [k for k in store.all("checks") if k.code == CheckCode.FILE_KIND_UNSURE]
        unread = [k for k in store.all("checks") if k.code == CheckCode.FILE_UNREADABLE
                  and k.sources[0].evidence_id == ev.evidence_id]
        assert unread and "scanned" in unread[0].likely_cause and "type" in unread[0].what_to_do.lower()
        review.set_kind(store, ev.evidence_id, "statement", OFFICER, "the ICICI statement, scanned")
        pipeline.reread(store)
        ev = store.get("evidence", ev.evidence_id)
        assert (ev.kind, ev.kind_by) == (EvidenceKind.statement, KindBy.officer)
        unread = [k for k in store.all("checks") if k.code == CheckCode.FILE_UNREADABLE
                  and k.sources[0].evidence_id == ev.evidence_id]
        assert unread and "type" in unread[0].what_to_do.lower()
        assert not [s for s in store.all("statements") if s.evidence_id == ev.evidence_id]

        review.type_statement(store, ev.evidence_id, typed_m2(), OFFICER)
        pipeline.reread(store)
        st = next(s for s in store.all("statements") if s.evidence_id == ev.evidence_id)
        assert (st.layout, st.owner_acct, st.opening_balance_paise, st.closing_balance_paise) == \
            ("known:officer_typed", "999200000202", 100_000, 2_000_000)
        rows = [o for o in store.all("observations") if o.source.evidence_id == ev.evidence_id]
        assert len(rows) == 3 and all(o.confirmed_by_officer and o.provenance.method == ProvenanceMethod.officer
                                      for o in rows)
        assert all(o.source.page == 1 for o in rows)
        item = next(i for i in review.status(store).items if i.evidence_id == ev.evidence_id)
        assert item.state == "confirmed" and item.decision.decided_by == OFFICER
        assert not [k for k in store.all("checks") if k.code == CheckCode.FILE_UNREADABLE
                    and k.sources[0].evidence_id == ev.evidence_id]
        res = pipeline.recompute(store)
        xlsx_store, xlsx = run(C01, tmp_path, "runs_xlsx")
        try:
            assert summary(store, res) == summary(xlsx_store, xlsx)
        finally:
            xlsx_store.close()
    finally:
        store.close()


@pytest.mark.parametrize("change, problem", [
    (lambda v: v.update(account=""), "account"),
    (lambda v: v.update(rows=[]), "row"),
    (lambda v: v["rows"][0].update(debit_paise=500), "debit or a credit"),
    (lambda v: v["rows"][0].update(credit_paise=None), "debit or a credit"),
    (lambda v: v["rows"][0].update(debit_paise=0, credit_paise=None), "debit or a credit"),
    (lambda v: v["rows"][0].update(debit_paise=None, credit_paise=0), "debit or a credit"),
    (lambda v: v["rows"][1].update(ts="14-11-2026 11:30"), "time"),
    (lambda v: v["rows"][1].update(balance_paise="26000"), "balance"),
    (lambda v: v.update(extra="x"), "extra"),
])
def test_a_typed_statement_with_a_problem_is_refused(tmp_path, change, problem):
    from sakshya_trail.store import Store
    store = Store("CX", tmp_path / "runs")
    try:
        p = tmp_path / "scan.pdf"
        p.write_bytes(scanned_m2()[0])
        from sakshya_trail import intake
        ev = intake.add("CX", [p], store)[0]
        value = typed_m2()
        change(value)
        with pytest.raises(ValueError, match=problem):
            review.type_statement(store, ev.evidence_id, value, OFFICER)
        with pytest.raises(ValueError, match="officer"):
            review.type_statement(store, ev.evidence_id, typed_m2(), "  ")
        assert not store.decisions()
    finally:
        store.close()


def test_the_kind_of_a_removed_file_cannot_be_set(tmp_path):
    store, _ = run(C01, tmp_path)
    try:
        ev = evidence_named(store, "M1_axis.csv")
        review.remove_file(store, ev.evidence_id, OFFICER, "added by mistake")
        with pytest.raises(ValueError, match="taken out"):
            review.set_kind(store, ev.evidence_id, "statement", OFFICER)
        with pytest.raises(ValueError):
            review.set_kind(store, evidence_named(store, "M2_icici.xlsx").evidence_id, "not a kind", OFFICER)
    finally:
        store.close()


# ---------------------------------------------------------------- complaints

COMPLAINT_COLUMNS = [("S No.", 40, "l"), ("Bank/Wallet", 70, "l"), ("Account No./Wallet ID", 170, "l"),
                     ("Transaction ID/UTR", 290, "l"), ("Transaction Date & Time", 385, "l"), ("Amount", 555, "r")]


COMPLAINT_TITLE_LINE = ("NATIONAL CYBER CRIME REPORTING PORTAL - complaint (synthetic layout, modelled on published "
                        "descriptions)")


def complaint_pdf(table=True, ack="31511260000101"):
    head = [COMPLAINT_TITLE_LINE, "SYNTHETIC DATA - NOT A REAL DOCUMENT"]
    details = [f"Acknowledgement Number : {ack}", "Complainant : Victim 1", "Category : Online Financial Fraud",
               "Sub Category : UPI Related Frauds"]
    rows = [["1", "State Bank of India", "999100000101", "435100000001", "14-11-2026 10:00", "20,000.00"]]
    if table:
        pages = pm.statement_pages(head, details, COMPLAINT_COLUMNS, rows,
                                   after=["Incident: the caller asked for a refund and the money was taken."])
    else:
        pages = [[(40, 60 + 14 * i, 9, t) for i, t in enumerate(
            [*head, *details, "Incident: I paid Rs 20,000 by UPI on 14-11-2026 to a caller."])]]
    return pm.text_pdf(pages)


def test_an_ncrp_complaint_pdf_gives_a_claim_that_agrees_with_the_trail(tmp_path):
    folder = c01_with(tmp_path, add={"complaints/31511260000101.pdf": complaint_pdf()})
    store, res = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "31511260000101.pdf")
        assert (ev.kind, ev.kind_by) == (EvidenceKind.ncrp_complaint, KindBy.structure)
        got = [o for o in store.all("observations") if o.source.evidence_id == ev.evidence_id]
        assert len(got) == 1
        c = got[0]
        assert c.kind == ObservationKind.claim and c.raw["ack"] == "31511260000101"
        assert (c.claim_payer_acct, c.utr, c.amount_paise) == ("999100000101", "435100000001", 2_000_000)
        assert c.ts == datetime(2026, 11, 14, 10, 0, tzinfo=IST)
        assert c.source.page == 1 and c.source.line_start and c.source.bbox
        assert c.field_sources["utr"].bbox == c.source.bbox
        assert claims.supports(store, res.transfers)                       # the claim agrees with a payment
        assert any(i.target_id == c.obs_id and i.state == "to_check" for i in review.status(store).items)
    finally:
        store.close()


def test_a_complaint_without_a_table_asks_for_the_form_which_keeps_the_ack(tmp_path):
    folder = c01_with(tmp_path, add={"complaints/31511260000101.pdf": complaint_pdf(table=False)})
    store, _ = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "31511260000101.pdf")
        assert ev.kind == EvidenceKind.ncrp_complaint
        assert not [o for o in store.all("observations") if o.source.evidence_id == ev.evidence_id]
        ask = [k for k in store.all("checks") if k.sources and k.sources[0].evidence_id == ev.evidence_id]
        assert ask and "form" in ask[0].what_to_do and "31511260000101" in ask[0].message
        when = datetime(2026, 11, 14, 10, 0, tzinfo=IST).isoformat()
        review.type_payment(store, ev.evidence_id, {"ack": "31511260000101", "utr": "435100000001",
                                                    "amount_paise": 2_000_000, "ts": when,
                                                    "payer": "999100000101"}, OFFICER)
        typed = [c for c in claims.current(store) if c.source.evidence_id == ev.evidence_id]
        assert len(typed) == 1 and typed[0].raw["ack"] == "31511260000101"
    finally:
        store.close()


# ---------------------------------------------------------------- damaged and locked files

def test_a_damaged_pdf_is_a_check_never_a_stop(tmp_path):
    folder = c01_with(tmp_path, add={"statements/broken.pdf": b"%PDF-1.4\n1 0 obj << /Type /Catalog >>\n%%EOF"})
    store, res = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "broken.pdf")
        assert ev.kind == EvidenceKind.other
        assert any(k.code == CheckCode.FILE_KIND_UNSURE and k.sources[0].evidence_id == ev.evidence_id
                   for k in store.all("checks"))
        review.set_kind(store, ev.evidence_id, "statement", OFFICER)
        pipeline.reread(store)
        assert any(k.severity == Severity.serious and k.sources[0].evidence_id == ev.evidence_id
                   for k in store.all("checks") if k.sources)
        assert res.transfers                                                  # the rest of the case still works
    finally:
        store.close()


def test_a_pdf_locked_with_a_password_says_so(tmp_path):
    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    path = tmp_path / "locked.pdf"
    c = canvas.Canvas(str(path), encrypt="secret-user-password")
    c.drawString(72, 720, "Account Number : 999200000202")
    c.save()
    folder = c01_with(tmp_path, add={"statements/locked.pdf": path.read_bytes()})
    store, _ = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "locked.pdf")
        locked = [k for k in store.all("checks") if k.code == CheckCode.PASSWORD_PENDING]
        assert locked and locked[0].sources[0].evidence_id == ev.evidence_id
        assert "password" in locked[0].message and ev.kind == EvidenceKind.other
    finally:
        store.close()


# ---------------------------------------------------------------- lines and cells

def test_a_time_printed_under_the_date_joins_its_row(tmp_path):
    cols = [("Date", 40, "l"), ("Narration", 120, "l"), ("Debit", 420, "r"), ("Credit", 490, "r"),
            ("Balance", 560, "r")]
    rows = [["14-11-2026\n10:40:12", "UPI/CR/435100000003/999200000201", "", "10,000.00", "10,000.00"]]
    doc = pdfread.load(pm.text_pdf(pm.statement_pages(["X"], ["Account Number : 999200000202"], cols, rows)))
    out, places, head = pdfread.table(doc, read.statement_header, date_role="date",
                                      value_roles=("debit", "credit", "balance", "amount"), parse_date=read.parse_ts)
    data = [r for g, r in out if g > head[0]]
    assert data[0][:2] == ["14-11-2026 10:40:12", "UPI/CR/435100000003/999200000201"]
    assert len(data) == 1                                       # "Page 1 of 1" is not a row
    assert hashlib.sha256(pm.text_pdf([[(40, 60, 9, "a")]])).hexdigest() == \
        hashlib.sha256(pm.text_pdf([[(40, 60, 9, "a")]])).hexdigest()       # same input, same bytes


def test_label_value_lines_above_the_table_become_details():
    cs = [pdfread.Cell("Account No :", 40, 90, 1.0), pdfread.Cell("1234567890", 100, 150, 1.0),
          pdfread.Cell("Period : 01-11-2026 to 30-11-2026", 200, 330, 1.0), pdfread.Cell(":", 340, 342, 1.0)]
    assert pdfread._label_groups(cs) == [["Account No :", "1234567890"], ["Period : 01-11-2026 to 30-11-2026"]]
    assert json.dumps(pdfread._label_groups([])) == "[[]]"


def paddle_like(words: list[dict], joins: list[tuple[str, str, str]]) -> list[dict]:
    """Boxes as PaddleOCR gave them for a page printed with close columns: some neighbours on a line run into one
    box (joins: first text, next text, what stands between them: a space, or nothing when glued)."""
    out = [dict(w) for w in words]
    for first, second, sep in joins:
        a = next(w for w in out if w["text"] == first)
        b = next(w for w in out if w["text"] == second and abs(w["bbox"][1] - a["bbox"][1]) < 5)
        out.remove(b)
        box = [min(a["bbox"][0], b["bbox"][0]), min(a["bbox"][1], b["bbox"][1]), max(a["bbox"][2], b["bbox"][2]),
               max(a["bbox"][3], b["bbox"][3])]
        a.update(text=a["text"] + sep + b["text"], bbox=box)
    return out


PADDLE_JOINS = [("Transaction Date", "Cheque/Ref No", " "), ("S No.", "Transaction Date Cheque/Ref No", " "),
                ("14/11/2026 10:40", "435100000003", "")]


def test_a_scanned_page_whose_ocr_runs_columns_together_is_still_cut_into_its_columns(tmp_path, ocr_engine):
    """PaddleOCR boxes text segments: on this page it gave the header's first three names as one box and glued a
    time to the next column's reference ("14/11/2026 10:40435100000003"), as it did on a real run."""
    items = m2_pages(per_page=10)[0]
    ocr_engine(paddle_like(pm.ocr_words(items), PADDLE_JOINS))
    folder = c01_with(tmp_path, remove=["statements/M2_icici.xlsx"],
                      add={"statements/M2_scan.pdf": pm.image_pdf([pm.render(items)])})
    store, res = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "M2_scan.pdf")
        assert ev.kind == EvidenceKind.statement
        upi = next(o for o in store.all("observations") if o.source.evidence_id == ev.evidence_id
                   and o.utr == "435100000003")
        assert (upi.ts.hour, upi.ts.minute) == (10, 40)
        xlsx_store, xlsx = run(C01, tmp_path, "runs_xlsx")
        try:
            assert summary(store, res) == summary(xlsx_store, xlsx)
        finally:
            xlsx_store.close()
    finally:
        store.close()


def test_header_names_printed_together_are_cut_apart_and_nothing_else_is():
    def texts(text, names=read.HEADER_NAMES):
        line = pdfread.Line(1, 1, pdfread._segment_words(text, 39, 100, 39 + 4.9 * len(text), 111, 0.9))
        return [c.text for c in pdfread.cells(line, names)]

    assert texts("S No. Transaction Date Cheque/Ref No") == ["S No.", "Transaction Date", "Cheque/Ref No"]
    assert texts("Withdrawal (INR) Deposit (INR)") == ["Withdrawal (INR)", "Deposit (INR)"]
    assert texts("S No. Transaction Date Cheque/Ref No", frozenset()) == ["S No. Transaction Date Cheque/Ref No"]
    for one in ("Transaction Date", "Opening Balance", "UPI/CR/435100000003/ 999200000201/AXIS", "Date Time"):
        assert texts(one) == [one]


@pytest.mark.parametrize("before, after", [
    (["14/11/2026", "10:40435100000003"], ["14/11/2026 10:40", "435100000003"]),
    (["14/11/2026 10:40435100000003", None], ["14/11/2026 10:40", "435100000003"]),
    (["14/11/2026", "10:40 435100000003"], ["14/11/2026 10:40", "435100000003"]),
    (["14/11/202611:30435100000005", None], ["14/11/2026 11:30", "435100000005"]),     # a real run, photocopy specks
    (["14/11/2026", "435100000005"], ["14/11/2026", "435100000005"]),
    (["14/11/2026 11:30", "435100000005"], ["14/11/2026 11:30", "435100000005"]),
    (["14-11-2026 10:00:00", "14-11-2026"], ["14-11-2026 10:00:00", "14-11-2026"]),
    (["10:40", None], ["10:40", None]),
    (["01/11/2026", None], ["01/11/2026", None]),
])
def test_a_dates_time_glued_to_the_next_column_goes_back_to_the_date(before, after):
    row = list(before)
    pdfread._date_back(row, 0, read.parse_ts)
    assert row == after


def test_ocr_look_alike_digits_in_a_label_are_read_as_letters(tmp_path, ocr_engine):
    """OCR read "Account" as "Acc0unt" on a real run: the label must still name the account."""
    items = m2_pages(per_page=10)[0]
    words = [dict(w, text="Acc0unt Number:999200000202") if w["text"].startswith("Account Number") else w
             for w in pm.ocr_words(items)]
    ocr_engine(words)
    folder = c01_with(tmp_path, remove=["statements/M2_icici.xlsx"],
                      add={"statements/M2_scan.pdf": pm.image_pdf([pm.render(items)])})
    store, res = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "M2_scan.pdf")
        st = next(s for s in store.all("statements") if s.evidence_id == ev.evidence_id)
        assert st.owner_acct == "999200000202" and st.row_count == 3
    finally:
        store.close()


def test_a_sentence_under_the_complaint_table_is_a_note_not_a_payment(tmp_path):
    head = [COMPLAINT_TITLE_LINE, "SYNTHETIC DATA - NOT A REAL DOCUMENT"]
    details = ["Acknowledgement Number : 31511260000101", "Complainant : Victim 1", "Category : Online Financial Fraud",
               "Sub Category : UPI Related Frauds"]
    rows = [["1", "State Bank of India", "999100000101", "435100000001", "14-11-2026 10:00", "20,000.00"]]
    story = "Incident: a caller offering a refund asked me to approve a UPI request; Rs 20,000 went."
    data = pm.text_pdf(pm.statement_pages(head, details, COMPLAINT_COLUMNS, rows, after=[story]))
    store, _ = run(c01_with(tmp_path, add={"complaints/31511260000101.pdf": data}), tmp_path)
    try:
        ev = evidence_named(store, "31511260000101.pdf")
        claims_read = [o for o in store.all("observations") if o.source.evidence_id == ev.evidence_id]
        assert [(o.utr, o.amount_paise) for o in claims_read] == [("435100000001", 2_000_000)]
        assert not [k for k in store.all("checks") if k.code == CheckCode.UNKNOWN_LAYOUT]
    finally:
        store.close()


@pytest.mark.parametrize("text, words", [("Acc0unt No", "account no"), ("Particu1ars", "particulars"),
                                         ("Ba1ance (INR)", "balance"), ("S No.", "s no"),
                                         ("999200000402", "999200000402"), ("5 No", "5 no")])
def test_label_words_read_look_alike_digits_inside_words_only(text, words):
    assert norm_label(text) == words


# ---------------------------------------------------------------- limits: a small file must not take all memory or time

def test_a_huge_page_is_drawn_for_ocr_within_the_pixel_limit(tmp_path, ocr_engine, monkeypatch):
    monkeypatch.setattr(pdfread, "MAX_OCR_PIXELS", 1_000_000, raising=False)
    ocr_engine([])
    data = pm.text_pdf([[]], size=(2000, 2000))           # a blank 2000-point page: 30 MP at 200 dpi
    doc = pdfread.load(data)
    assert doc.pages[0].how == "ocr"
    from PIL import Image
    pictures = list((claims.CACHE_DIR / "pages").glob("*.png"))
    assert len(pictures) == 1
    with Image.open(pictures[0]) as im:
        assert im.width * im.height <= 1_010_000
    assert "dpi" in doc.pages[0].note


@pytest.mark.parametrize("size, dpi, budget, expected", [
    ((595, 842), 200, 20_000_000, 200),                   # A4: drawn as asked
    ((14_400, 14_400), 200, 20_000_000, None),            # huge: as much as the budget allows
    ((595, 842), 110, 6_000_000, 110),
])
def test_the_drawing_dpi_keeps_a_page_within_its_pixel_budget(size, dpi, budget, expected):
    got = pdfread.fit_dpi(*size, dpi, budget)
    w, h = (v / 72 * got for v in size)
    assert w * h <= budget * 1.001
    if expected is not None:
        assert got == expected


def test_ocr_words_over_the_word_limit_skip_the_page_with_a_note(tmp_path, ocr_engine, monkeypatch):
    monkeypatch.setattr(pdfread, "MAX_WORDS", 50)
    ocr_engine([{"text": f"w{i} x{i}", "bbox": [10, 10 + i * 30, 200, 30 + i * 30], "conf": 0.99}
                for i in range(30)])                      # 30 boxes, 60 words
    doc = pdfread.load(pm.text_pdf([[]]))
    assert doc.pages[0].how == "skipped" and doc.pages[0].words == []
    assert any("more than 50 words" in n for n in doc.notes)


def test_a_line_of_twenty_thousand_close_words_is_grouped_and_split_quickly():
    import time
    words = [pdfread.Word("Date", 1.0 + i * 0.5, 100.0, 1.4 + i * 0.5, 108.0) for i in range(20_000)]
    doc = pdfread.Doc([pdfread.Page(1, 12_000.0, 800.0, words)], 1)
    start = time.perf_counter()
    rows = pdfread.line_rows(doc, read.HEADER_NAMES)
    assert time.perf_counter() - start < 3.0
    assert len(rows) == 1


# ---------------------------------------------------------------- tables: accounts, merged names, times, columns

DC_COLUMNS = [("Date", 40, "l"), ("Narration", 110, "l"), ("Debit", 400, "r"), ("Credit", 480, "r"),
              ("Balance", 560, "r")]


DC_CLOSE = [("Date", 40, "l"), ("Narration", 110, "l"), ("Debit", 400, "r"), ("Credit", 432, "r"),
            ("Balance", 560, "r")]                # Debit and Credit printed close: OCR can box them together


def one_account(account, rows, holder="SYNTHETIC HOLDER", columns=DC_COLUMNS):
    return pm.statement_pages(TITLE, [f"Account Number : {account}", f"Account Holder : {holder}"], columns, rows,
                              rows_per_page=10)


def table_of(doc):
    return pdfread.table(doc, read.statement_header, date_role="date", value_roles=read.MONEY_ROLES,
                         parse_date=read.parse_ts, names=read.HEADER_NAMES)


def body(got, header):
    return [cells for g, cells in got if g > header[0] and cells[header[1]["date"]]
            and read.parse_ts(cells[header[1]["date"]])]


def test_a_pdf_with_two_accounts_reads_the_rows_of_both(tmp_path):
    """The second account prints its header again under its own account line: that header must not be dropped as
    a repeat, or the second account's rows are lost without a word."""
    pages = (one_account("999200000401", [["03-12-2026", "ATM WDL HARIDWAR", "500.00", "", "1,500.00"]])
             + one_account("999200000402", [["03-12-2026", "ATM WDL DEHRADUN", "700.00", "", "2,300.00"]]))
    data = pm.text_pdf(pages)
    assert [d["account"] for d in read.printed_details("two.pdf", data)] == ["999200000401", "999200000402"]
    store, _ = run(c01_with(tmp_path, add={"statements/two_accounts.pdf": data}), tmp_path)
    try:
        ev = evidence_named(store, "two_accounts.pdf")
        owners = sorted(o.statement_owner for o in store.all("observations") if o.source.evidence_id == ev.evidence_id)
        assert owners == ["999200000401", "999200000402"]
    finally:
        store.close()


def test_a_time_starting_a_narration_stays_in_the_narration_of_a_text_pdf():
    doc = pdfread.load(pm.text_pdf(one_account("999200000401", [["03-12-2026", "10:05 ATM WDL", "500.00", "",
                                                                 "1,500.00"]])))
    got, _, header = table_of(doc)
    row = body(got, header)[0]
    assert (row[header[1]["date"]], row[header[1]["narration"]]) == ("03-12-2026", "10:05 ATM WDL")


def test_on_a_scanned_page_a_time_starting_a_narration_is_not_taken_for_the_dates(tmp_path, ocr_engine):
    items = one_account("999200000401", [["03-12-2026", "10:05 ATM WDL", "500.00", "", "1,500.00"]])[0]
    ocr_engine(pm.ocr_words(items))
    doc = pdfread.load(pm.image_pdf([pm.render(items)]))
    got, _, header = table_of(doc)
    row = body(got, header)[0]
    assert (row[header[1]["date"]], row[header[1]["narration"]]) == ("03-12-2026", "10:05 ATM WDL")


def test_debit_and_credit_read_as_one_box_are_cut_into_their_columns(tmp_path, ocr_engine):
    rows = [["03-12-2026", "ATM WDL HARIDWAR", "500.00", "", "1,500.00"],
            ["03-12-2026", "UPI/CR/433700000101", "", "2,000.00", "3,500.00"]]
    items = one_account("999200000401", rows, columns=DC_CLOSE)[0]
    ocr_engine(paddle_like(pm.ocr_words(items), [("Debit", "Credit", " ")]))
    doc = pdfread.load(pm.image_pdf([pm.render(items)]))
    got, _, header = table_of(doc)
    assert header is not None
    roles = header[1]
    assert [(c[roles["debit"]], c[roles["credit"]]) for c in body(got, header)] == [("500.00", None),
                                                                                    (None, "2,000.00")]


def test_a_short_value_wholly_in_the_next_column_is_cut_from_a_long_one():
    long_then_short = pdfread._cell([pdfread.Word("12,000.00", 20, 0, 98, 8), pdfread.Word("5", 102, 0, 105, 8)])
    assert pdfread._assign([100.0], long_then_short) == [(0, "12,000.00"), (1, "5")]
    date_and_time = pdfread._cell([pdfread.Word("14/11/2026", 40, 0, 90, 8), pdfread.Word("10:40", 93, 0, 110, 8)])
    assert pdfread._assign([105.0], date_and_time) == [(0, "14/11/2026 10:40")]     # over the edge, still one value


def test_a_payment_row_whose_values_cannot_be_read_is_flagged_not_taken_for_a_note(tmp_path):
    head = [COMPLAINT_TITLE_LINE, "SYNTHETIC DATA - NOT A REAL DOCUMENT"]
    details = ["Acknowledgement Number : 31511260000101", "Complainant : Victim 1", "Category : Online Financial Fraud",
               "Sub Category : UPI Related Frauds"]
    rows = [["1", "State Bank of India", "999100000101", "435100000001", "14-11-2026 10:00", "20,000.00"],
            ["2", "Paytm", "ravi@oksbi", "illegible", "14/11/2O26 1O:3O", "5,OOO.OO"]]
    data = pm.text_pdf(pm.statement_pages(head, details, COMPLAINT_COLUMNS, rows))
    store, _ = run(c01_with(tmp_path, add={"complaints/31511260000101.pdf": data}), tmp_path)
    try:
        ev = evidence_named(store, "31511260000101.pdf")
        flagged = [k for k in store.all("checks") if k.code == CheckCode.UNKNOWN_LAYOUT
                   and k.sources and k.sources[0].evidence_id == ev.evidence_id]
        assert len(flagged) == 1
    finally:
        store.close()


def test_an_acknowledgement_number_read_with_low_confidence_is_flagged_with_its_place(tmp_path, ocr_engine):
    head = [COMPLAINT_TITLE_LINE, "SYNTHETIC DATA - NOT A REAL DOCUMENT"]
    ack_line = "Acknowledgement Number : 31511260000101"
    details = [ack_line, "Complainant : Victim 1", "Category : Online Financial Fraud"]
    rows = [["1", "State Bank of India", "999100000101", "435100000001", "14-11-2026 10:00", "20,000.00"]]
    items = pm.statement_pages(head, details, COMPLAINT_COLUMNS, rows)[0]
    ocr_engine(pm.ocr_words(items, low={ack_line: 0.42}))
    folder = c01_with(tmp_path, add={"complaints/31511260000101.pdf": pm.image_pdf([pm.render(items)])})
    store, _ = run(folder, tmp_path)
    try:
        ev = evidence_named(store, "31511260000101.pdf")
        low = [k for k in store.all("checks") if k.code == CheckCode.OCR_LOW_CONFIDENCE
               and k.sources and k.sources[0].evidence_id == ev.evidence_id and "acknowledgement" in k.message]
        assert len(low) == 1
        src = low[0].sources[0]
        assert src.page == 1 and src.bbox is not None and src.line_start
    finally:
        store.close()


def test_the_officer_can_add_payments_the_complaint_reading_missed(tmp_path):
    """A complaint read in part: each payment the officer adds is its own decision, so a second does not replace
    the first, and the payments read from the table stay."""
    store, _ = run(c01_with(tmp_path, add={"complaints/31511260000101.pdf": complaint_pdf()}), tmp_path)
    try:
        ev = evidence_named(store, "31511260000101.pdf")
        for utr, amount in (("435100000091", 500_000), ("435100000092", 700_000)):
            review.type_payment(store, ev.evidence_id, {"utr": utr, "amount_paise": amount,
                                                        "ts": "2026-11-14T10:30:00+05:30"}, OFFICER, add=True)
        got = claims.current(store)
        got = got[0] if isinstance(got, tuple) else got
        mine = sorted((o.utr, o.amount_paise) for o in got if o.source.evidence_id == ev.evidence_id)
        assert mine == [("435100000001", 2_000_000), ("435100000091", 500_000), ("435100000092", 700_000)]
    finally:
        store.close()
