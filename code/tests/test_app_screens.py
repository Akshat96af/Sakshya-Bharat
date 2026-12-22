"""Screen tests of the officer app (streamlit.testing.v1.AppTest): every step loads on C01 and on a case with a
serious check, the dialogs open, and the main actions record the officer's decisions through the engine.

Run: pytest -q tests/test_app_screens.py
The app runs on copies: SAKSHYA_CASES and SAKSHYA_RUNS point it at a temporary folder.
"""

import shutil
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from sakshya_trail import approve, pipeline, review
from sakshya_trail.contracts import EvidenceKind, Rule, Severity
from sakshya_trail.store import Store

CODE = Path(__file__).resolve().parents[1]
APP = str(CODE / "app" / "main.py")
STEPS = ["files", "readings", "trail", "split", "approve", "papers"]


@pytest.fixture
def runs(tmp_path, monkeypatch):
    cases = tmp_path / "cases"
    shutil.copytree(CODE / "data" / "cases" / "C01", cases / "C01")
    shutil.copytree(CODE / "data" / "cases" / "SOP_ILL2", cases / "SOP_ILL2")
    monkeypatch.setenv("SAKSHYA_CASES", str(cases))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    return tmp_path / "runs"


def _app() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    return at


def _visit_all(at) -> dict:
    seen = {}
    for step in STEPS:
        at.session_state["step"] = step
        at.run()
        assert not at.exception, (step, at.exception)
        seen[step] = " ".join(str(h.value) for h in at.get("html")) + " ".join(str(m.value) for m in at.markdown)
    return seen


def _worked(runs: Path) -> None:
    """The officer's work on C01 done through the engine: readings confirmed, payments confirmed, rule chosen,
    holds approved."""
    with Store("C01", runs) as s:
        review.confirm_statements(s, "SI Test")
        pipeline.confirm_proposed_seeds(s, "SI Test")
        pipeline.recompute(s)
        approve.choose_rule(s, Rule.pro_rata, "SI Test")
        for h in approve.hold_candidates(s):
            approve.approve_hold(s, h.rule, h.entity_id, "SI Test")
        pipeline.recompute(s)


def test_every_step_loads_on_c01_before_any_decision(runs):
    at = _app()
    assert at.session_state["case"] in ("C01", "SOP_ILL2")
    at.selectbox(key="case_pick").set_value("C01").run()
    assert not at.exception
    pages = _visit_all(at)
    assert "waits for" in pages["trail"]                    # K-3: the trail waits for the readings check
    at.session_state["step"] = "readings"
    at.run()
    assert "Confirm this statement as read" in [b.label for b in at.button]


def test_every_step_loads_on_c01_after_the_officers_work(runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    _worked(runs)
    pages = _visit_all(at)
    assert "waits for" not in pages["trail"]
    assert "₹19,000" in pages["split"] and "₹2,000" in pages["split"]
    assert "Approved" in pages["approve"]


def test_every_step_loads_on_a_case_with_a_serious_check(runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    _worked(runs)
    copy = next((runs / "C01" / "evidence").glob("E01_*"))
    copy.write_bytes(copy.read_bytes() + b"14-11-2026 12:00:00,14-11-2026,EXTRA,999,1.00,,2999.00\n")
    with Store("C01", runs) as s:
        pipeline.recompute(s)
        assert any(k.severity == Severity.serious for k in s.all("checks"))
    pages = _visit_all(at)
    assert "Provisional" in pages["files"]
    at.session_state["dialog"] = ("checks", None)
    at.run()
    assert not at.exception


def test_each_steps_explanation_sits_behind_an_info_mark_beside_its_title(runs):
    """The sentence saying what a step is for is not printed under the title: it is in an (i) beside the title,
    shown on hover, keyboard focus or tap, and read out by a screen reader."""
    at = _app()
    for step in STEPS:
        at.session_state["step"] = step
        at.run()
        heads = [str(h.value) for h in at.get("html") if 'class="title"' in str(h.value)]
        assert len(heads) == 1, step
        head = heads[0]
        assert 'class="lead"' not in head, step
        assert 'class="info" tabindex="0"' in head and 'aria-label="About this step: ' in head, step
        assert 'class="tip"' in head, step


def test_the_dialogs_open_from_any_step(runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    for kind, arg in (("checks", None), ("log", None)):
        at.session_state["dialog"] = (kind, arg)
        at.run()
        assert not at.exception, kind
    with Store("C01", runs) as s:
        src = s.all("observations")[0].source.model_dump(mode="json")
    at.session_state["dialog"] = ("source", src)
    at.run()
    assert not at.exception


def test_confirming_a_statement_on_the_readings_step_records_the_decision(runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    at.session_state["step"] = "readings"
    at.run()
    at.button(key="conf-S-E01").click().run()
    assert not at.exception
    with Store("C01", runs) as s:
        done = {i.target_id: i.state for i in review.status(s).items}
        assert done["S-E01"] == "confirmed"
        assert s.decisions()[-1].decided_by == at.session_state["officer"]


def test_confirm_and_split_confirms_every_proposed_victim_payment(runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    with Store("C01", runs) as s:
        review.confirm_statements(s, "SI Test")
    at.session_state["step"] = "split"
    at.run()
    at.button(key="confirm-split").click().run()
    assert not at.exception
    with Store("C01", runs) as s:
        assert {p.state for p in approve.victim_payments(s)} == {"confirmed"}
        assert any(a.hold_paise == 1900000 for a in s.all("account_splits", group="sequence"))


def test_choosing_a_rule_and_approving_a_hold_from_the_screens(runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    with Store("C01", runs) as s:
        review.confirm_statements(s, "SI Test")
        pipeline.confirm_proposed_seeds(s, "SI Test")
        pipeline.recompute(s)
    at.session_state["step"] = "split"
    at.run()
    at.button(key="use-sequence").click().run()
    assert not at.exception
    at.session_state["step"] = "approve"
    at.run()
    at.button(key="hold-ok-sequence:999200000202").click().run()
    assert not at.exception
    with Store("C01", runs) as s:
        assert approve.chosen_rule(s) == Rule.sequence
        assert [h.entity_id for h in approve.approved_holds(s)] == ["999200000202"]


def test_without_an_officer_name_no_decision_can_be_made(runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    at.session_state["step"] = "readings"
    at.text_input(key="officer").set_value("").run()
    assert at.button(key="conf-S-E01").disabled


def _downloads(at, key: str) -> bool:
    """A download button with this key is on the page."""
    return any(key in str(getattr(e.proto, "id", "")) for e in at.get("download_button"))


def test_the_papers_step_waits_for_an_approved_hold(runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    at.session_state["step"] = "papers"
    at.run()
    assert not at.exception
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "waits for" in page and not [b for b in at.button if b.key == "papers-save-btn"]
    assert "Process report" in page and _downloads(at, "process-report-dl")       # the log, while papers wait


def test_the_papers_step_lists_the_papers_and_saves_them(runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    _worked(runs)
    at.session_state["step"] = "papers"
    at.run()
    assert not at.exception
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "Notice to ICICI Bank" in page and "Report to the Magistrate" in page and "Evidence register" in page
    assert "Do not issue these papers" not in page and "Not saved yet" in page
    assert _downloads(at, "process-report-dl") and _downloads(at, "paper-dl-0")
    at.button(key="papers-save-btn").click().run()
    assert not at.exception
    with Store("C01", runs) as s:
        saved = s.all("drafts")
        assert [d.paper_type.value for d in saved] == ["s106_notice", "next_bank_notice",
                                                       "seizure_report_magistrate", "s63_part_a"]
        assert all((runs / d.body_path).is_file() for d in saved)
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "As DR001" in page and "Not saved yet" not in page
    at.session_state["dialog"] = ("paper", 0)                    # the reader with its Print button
    at.run()
    assert not at.exception


def test_the_papers_step_says_why_the_papers_are_provisional(runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    _worked(runs)
    copy = next((runs / "C01" / "evidence").glob("E02_*"))
    copy.write_bytes(copy.read_bytes() + b"\n")                  # the case copy changed: a serious check
    with Store("C01", runs) as s:
        pipeline.recompute(s)
    at.session_state["step"] = "papers"
    at.run()
    assert not at.exception
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "Do not issue these papers" in page and "serious check" in page


# ---------------------------------------------------------------- PDFs: statements, complaints, scanned pages

@pytest.fixture
def pdf_runs(runs, monkeypatch):
    """C01 with its ICICI statement as a text PDF, Victim 1's NCRP complaint as a PDF and a scanned page that no
    OCR engine can read here (both engines reported missing)."""
    from data import pdfmake as pm
    from sakshya_trail import claims
    from tests.test_pdf_reading import complaint_pdf, m2_pages

    monkeypatch.setattr(claims, "paddle_ready", lambda: "PaddleOCR is not installed")
    monkeypatch.setattr(claims, "tesseract_ready", lambda: "Tesseract is not installed")
    case = runs.parent / "cases" / "C01"
    (case / "statements" / "M2_icici.xlsx").unlink()
    (case / "statements" / "M2_icici.pdf").write_bytes(pm.text_pdf(m2_pages()))
    (case / "complaints").mkdir()
    (case / "complaints" / "31511260000101.pdf").write_bytes(complaint_pdf())
    (case / "scans").mkdir()
    (case / "scans" / "page.pdf").write_bytes(pm.image_pdf([pm.render(m2_pages(per_page=10)[0])]))
    return runs


def _evidence(runs, name):
    with Store("C01", runs) as s:
        return next(e for e in s.all("evidence") if e.file.endswith(name))


def test_a_pdf_statement_shows_each_rows_page_and_line(pdf_runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    pages = _visit_all(at)
    assert "waits for" in pages["trail"]
    e = _evidence(pdf_runs, "M2_icici.pdf")
    at.session_state["step"] = "readings"
    at.session_state["reading_pick"] = e.evidence_id
    at.run()
    assert not at.exception
    table = next(d.value for d in at.dataframe if "Line" in d.value.columns)
    assert list(table["Page"]) == [1, 2, 2] and "Row" not in table.columns
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "SYNTHETIC HOLDER TWO" in page                      # the holder printed in the PDF
    with Store("C01", pdf_runs) as s:
        src = next(o for o in s.all("observations") if o.source.evidence_id == e.evidence_id and
                   o.source.page == 2).source
    at.session_state["dialog"] = ("source", src.model_dump(mode="json"))
    at.run()
    assert not at.exception
    assert {"Previous page", "Next page"} <= {b.label for b in at.button}
    assert "cannot be shown" not in " ".join(str(h.value) for h in at.get("html"))     # the page was drawn


def test_a_complaint_shows_its_acknowledgement_number_and_payment(pdf_runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    e = _evidence(pdf_runs, "31511260000101.pdf")
    at.session_state["step"] = "readings"
    at.session_state["reading_pick"] = e.evidence_id
    at.run()
    assert not at.exception
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "31511260000101" in page and "Payment listed" in page and "Agrees with a payment" in page
    own = [b for b in at.button if b.label.startswith("complaints/31511260000101.pdf, page 1, line")]
    assert own and own[0].label.endswith("(box)")               # the payment's own row in the complaint, boxed
    popovers = [x.proto.popover.label for x in at.get("popover")]
    assert "Add a payment the app did not read" in popovers     # beside the payments read, one more by hand


def test_a_scanned_file_is_given_its_kind_and_then_offers_the_statement_form(pdf_runs):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    e = _evidence(pdf_runs, "page.pdf")
    assert e.kind.value == "other"
    at.session_state["step"] = "readings"
    at.session_state["reading_pick"] = e.evidence_id
    at.run()
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "scanned" in page
    at.selectbox(key=f"kind-{e.evidence_id}").set_value(EvidenceKind.statement).run()
    at.button(key=f"setkind-{e.evidence_id}").click().run()
    assert not at.exception
    assert _evidence(pdf_runs, "page.pdf").kind.value == "statement"
    assert "Save the statement" in [b.label for b in at.button]
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "No rows were taken from this file" in page
    from tests.test_pdf_reading import typed_m2
    with Store("C01", pdf_runs) as s:
        review.type_statement(s, e.evidence_id, typed_m2(), "SI Test")
        pipeline.reread(s)
        pipeline.recompute(s)
    at.run()
    assert not at.exception
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "Typed from the file by SI Test" in page


# ------------------------------------------------------------------ uv's feedback (19 Dec): A8, A10, B4, B5

def test_the_case_picker_puts_the_fir_number_first(runs):
    """A10: cut names still tell cases apart."""
    at = _app()
    labels = list(at.selectbox(key="case_pick").options)
    assert any(x.startswith("FIR ") and " · " in x for x in labels), labels


def test_split_offers_the_two_rules_as_the_step_decision_and_approve_says_excluded(runs):
    """B4: while no rule is chosen, both rule buttons are the main action. B5: no "withdraw" on screen for a
    victim's payment (in this app a withdrawal is cash taken out)."""
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    with Store("C01", runs) as s:
        review.confirm_statements(s, "SI Test")
        pipeline.confirm_proposed_seeds(s, "SI Test")
        pipeline.recompute(s)
    at.session_state["step"] = "split"
    at.run()
    assert not at.exception, at.exception
    assert at.button(key="use-sequence").proto.type == "primary"
    assert at.button(key="use-pro_rata").proto.type == "primary"
    at.session_state["step"] = "approve"
    at.run()
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "Excluding one takes it out of the split" in page and "ithdraw" not in page


def test_a_chat_picture_is_matched_to_the_account_it_names():
    """A8, C4: a chat names an account to pay; it is compared with the case's accounts, never with payments."""
    from types import SimpleNamespace

    from app.steps.readings import named_account

    v = SimpleNamespace(entities={"999200000201": SimpleNamespace(accounts=["999200000201"], upi_ids=["mule1@axl"])})
    assert named_account(v, SimpleNamespace(counterparty_acct="999200000201", counterparty_upi=None)) == "999200000201"
    assert named_account(v, SimpleNamespace(counterparty_acct=None, counterparty_upi="MULE1@axl")) == "999200000201"
    assert named_account(v, SimpleNamespace(counterparty_acct="111100002222", counterparty_upi=None)) is None


def test_after_a_reading_is_decided_the_next_one_still_to_check_opens(runs):
    """uv's test, 21 Dec: after Confirm the app stayed on the same file and the officer hunted for the next one."""
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    at.session_state["step"] = "readings"
    at.session_state["reading_pick"] = "E01"
    at.run()
    at.button(key="conf-S-E01").click().run()
    assert not at.exception
    assert at.session_state["reading_pick"] == "E02"            # the next file still to check, in list order
    at.button(key="conf-S-E02").click().run()
    assert not at.exception
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "Every reading is checked" in page and "Next: Money trail" in page


def test_saving_blocks_clicks_and_a_picture_says_it_is_loading():
    """A click while the page is working must never land on the previous file's buttons; a picture being fetched
    says so instead of showing an empty grey box."""
    from app import look

    css = look.css()
    assert 'data-test-script-state="running"' in css and "pointer-events: none" in css
    assert "Loading the picture" in css
    assert '[data-testid="stStatusWidget"] { display: none' in css and "Working on it" in css   # A4: no running man


def test_after_approving_a_hold_the_page_comes_back_to_that_hold(runs):
    """uv's test, 21 Dec: after Approve the page jumped to the top and the officer scrolled down again."""
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    with Store("C01", runs) as s:
        review.confirm_statements(s, "SI Test")
        pipeline.confirm_proposed_seeds(s, "SI Test")
        pipeline.recompute(s)
        approve.choose_rule(s, Rule.sequence, "SI Test")
    at.session_state["step"] = "approve"
    at.run()
    at.button(key="hold-ok-sequence:999200000202").click().run()
    assert not at.exception
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "scrollIntoView" in page and "st-key-row-hold-sequence-999200000202" in page


def test_the_payments_table_shows_only_columns_the_officer_reads(runs):
    """uv's test, 21 Dec: the table cut off its last column even at 1440 px; the internal payment id and an empty
    Status column took the room."""
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    with Store("C01", runs) as s:
        review.confirm_statements(s, "SI Test")
        pipeline.recompute(s)
    at.session_state["step"] = "trail"
    at.run()
    assert not at.exception
    cols = list(at.dataframe[0].value.columns)
    assert "Payment" not in cols and "Status" not in cols          # no failed or reversed payment in C01
    assert cols == ["When", "From", "To", "Amount", "Type", "UTR"]          # "Seen in" marked in the UTR column


def _dl_protos(at):
    return [e.proto for e in at.get("download_button")]


def test_download_buttons_make_their_file_on_click_so_no_link_goes_stale(runs):
    """A9: 'Download Button source error - 404' after a save or a case switch: a button still on screen asked for a
    file link the rerun had deleted. Each file is now made when the button is clicked (no link kept)."""
    _worked(runs)
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    at.session_state["step"] = "papers"
    at.run()
    assert not at.exception
    got = _dl_protos(at)
    assert got and all(p.deferred_file_id and not p.url for p in got)


def test_picking_a_file_opens_it_with_a_download_of_the_original(runs):
    """A7: clicking a file on the Files step opens its rows; the original file can be downloaded from there."""
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    e = next(x for x in cs_store_evidence(runs) if x.file.endswith("M1_axis.csv"))
    at.session_state["dialog"] = ("source", {"evidence_id": e.evidence_id, "file": e.file, "sha256": e.sha256})
    at.run()
    assert not at.exception
    labels = [p.label for p in _dl_protos(at)]
    assert "Download the original file" in labels


def cs_store_evidence(runs):
    with Store("C01", runs) as s:
        return s.all("evidence")


@pytest.fixture
def picture_case(runs, monkeypatch):
    """C01 with one payment screenshot, read by the fake OCR worker (no engine needed): UTR 435100000001,
    Rs 20,000, the payment Victim 1 made in C01."""
    import io
    import sys

    from PIL import Image

    from sakshya_trail import claims
    from sakshya_trail.ocr_worker import OcrWorker

    shots = runs.parent / "cases" / "C01" / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    Image.new("RGB", (400, 800), "white").save(buf, "PNG")
    (shots / "V1_receipt.png").write_bytes(buf.getvalue())
    w = OcrWorker(cmd=[sys.executable, str(Path(__file__).parent / "fixtures" / "fake_ocr_worker.py")],
                  first_timeout=20, timeout=3)
    claims.set_worker(w)
    monkeypatch.setattr(claims, "CACHE_DIR", runs.parent / "ocr_cache")
    monkeypatch.setattr(claims, "paddle_ready", lambda: w.disabled)
    monkeypatch.setattr(claims, "tesseract_ready", lambda: "Tesseract is not installed")
    yield runs
    w.stop()
    claims.set_worker(None)


def test_a_confirmed_picture_reading_can_still_be_corrected_and_the_step_stays_done(picture_case):
    at = _app()
    at.selectbox(key="case_pick").set_value("C01").run()
    with Store("C01", picture_case) as s:
        review.confirm_statements(s, "SI Test")
        (claim,) = [i for i in review.status(s).items if i.kind == "claim"]
        review.decide_claim(s, claim.target_id, "confirm", "SI Test")
        pipeline.recompute(s)
        assert review.status(s).done
    at.session_state["step"] = "readings"
    at.session_state["reading_pick"] = claim.evidence_id
    at.run()
    assert not at.exception
    oid = claim.target_id
    at.text_input(key=f"f-amt-{oid}").set_value("21,000")              # the officer sees the picture misread
    at.text_input(key=f"f-why-{oid}").set_value("OCR misread the amount").run()     # Save opens with a reason
    at.button(key=f"f-save-{oid}").click().run()
    assert not at.exception
    with Store("C01", picture_case) as s:
        d = s.decisions()[-1]
        assert (d.target_id, d.action.value, d.new_value_json) == (oid, "correct", {"amount_paise": 2100000})
        st = review.status(s)
        assert st.done and {i.target_id: i.state for i in st.items}[oid] == "corrected"   # Next: Money trail stays open
    from sakshya_trail import log
    entry = [x for x in log.read("C01", picture_case) if x.action == "claim_correct"][-1]   # in the process log
    assert entry.action == "claim_correct" and entry.actor == "officer" and "OCR misread the amount" in entry.plain_en
    assert at.session_state["officer"] in entry.plain_en and entry.ts is not None
    page = " ".join(str(h.value) for h in at.get("html"))
    assert "was read as: ₹20,000" in page and "₹21,000" in page        # the value in use, and what was read
    assert at.text_input(key=f"f-amt-{oid}")                           # and it can be corrected again


def test_a_refresh_comes_back_to_the_open_case_and_step(runs):
    """Round 1: the case and step are kept in the address, so reloading the page does not jump to the first case."""
    at = AppTest.from_file(APP, default_timeout=120)       # a fresh page load, address already set
    at.query_params["case"] = "SOP_ILL2"
    at.query_params["step"] = "trail"
    at.run()
    assert not at.exception
    assert at.session_state["case"] == "SOP_ILL2" and at.session_state["step"] == "trail"
