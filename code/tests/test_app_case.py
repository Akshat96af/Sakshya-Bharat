"""app/case.py: files the officer adds in the app are saved only inside the case's uploads folder, under a safe
Windows name, never twice, and a file whose bytes are already in the case is not offered for reading again.

Run: pytest -q tests/test_app_case.py
"""

from pathlib import Path

import pytest

from app import case as cs
from sakshya_trail import pipeline

CASES = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"


@pytest.fixture
def c01(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_CASES", str(CASES))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    store = cs.open_store("C01")
    yield store
    store.close()


@pytest.mark.parametrize("name, safe", [
    ("x/D:C:proof.csv", "D_C_proof.csv"),          # a drive-relative name would leave the folder
    ("..\\..\\evil.csv", "evil.csv"),
    ("C:\\Users\\x\\M1.csv", "M1.csv"),
    ("NUL.csv", "file_NUL.csv"), ("con", "file_con"), ("COM1.xlsx", "file_COM1.xlsx"),
    ("a:stream.png", "a_stream.png"), ("<x>|y?.png", "_x__y_.png"), ("", "file"),
    ("statement nov.xlsx", "statement nov.xlsx"),
])
def test_a_browser_file_name_becomes_a_safe_windows_name(name, safe):
    assert cs.safe_name(name) == safe


def test_a_long_name_keeps_its_extension():
    got = cs.safe_name("a" * 300 + ".xlsx")
    assert len(got) == 120 and got.endswith(".xlsx")


def test_uploads_stay_in_the_uploads_folder(c01):
    root = cs.uploads_dir(c01).resolve()
    for name in ("x/D:C:proof.csv", "..\\..\\evil.csv", "NUL.csv"):
        path, what = cs.save_upload(c01, name, f"Officer's note for {name}".encode())
        assert what == "saved" and path.resolve().parent == root


def test_the_same_bytes_are_never_saved_twice(c01):
    data = b"Officer's note: the complainant called at 14:00."
    first, what = cs.save_upload(c01, "note.txt", data)
    again, what2 = cs.save_upload(c01, "note.txt", data)
    assert what == "saved" and again == first and "waits to be read" in what2
    other, what3 = cs.save_upload(c01, "note.txt", b"another note")
    assert what3 == "saved" and other.name == "note (2).txt"


def test_a_file_already_in_the_case_is_not_added_again(c01):
    data = (CASES / "C01" / "statements" / "M1_axis.csv").read_bytes()
    path, what = cs.save_upload(c01, "copy of M1.csv", data)
    assert path is None and "already in the case as E01" in what
    assert cs.pending(c01) == []


@pytest.mark.parametrize("name, why", [("call.mp4", "a video cannot be used"), ("voice.ogg", "voice recording"),
                                       ("files.rar", "send the files as a ZIP"), ("old.doc", "DOCX or PDF"),
                                       ("app.apk", "phone app"), ("data.xyz", ".xyz is not a file type")])
def test_a_file_of_a_type_a_case_does_not_take_is_refused_with_the_reason(c01, name, why):
    path, what = cs.save_upload(c01, name, b"x")
    assert path is None and what.startswith(f"{name}: not added (") and why in what
    assert not cs.uploads_dir(c01).exists() or not any(cs.uploads_dir(c01).iterdir())


@pytest.mark.parametrize("name", ["IMG_0042.HEIC", "statement.xls", "mail.eml", "outlook.msg", "bundle.7z",
                                  "note.docx", "page.html", "sheet.ods"])
def test_every_type_a_case_takes_is_saved(c01, name):
    assert cs.save_upload(c01, name, f"bytes of {name}".encode())[1] == "saved"


def test_a_zip_added_in_the_app_is_taken_apart_when_read_and_a_video_inside_is_named(c01):
    import io
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as zf:
        zf.writestr("complaints/note.txt", "The complainant called at 14:00.")
        zf.writestr("screenshots/call.mp4", "x")
    assert cs.save_upload(c01, "from victim.zip", b.getvalue())[1] == "saved"
    new, _ = cs.read_new(c01)
    assert new == 1
    files = {e.file: e for e in c01.all("evidence")}
    assert "from victim.zip/complaints/note.txt" in files and "from victim.zip/screenshots/call.mp4" not in files
    from sakshya_trail.contracts import CaseMeta
    meta = CaseMeta.model_validate_json((CASES / "C01" / "case_meta.json").read_text(encoding="utf-8"))
    v = cs.load(c01, meta)                                           # what the screens see
    box = files["from victim.zip"]
    assert v.file_word(box) == "Kept"                                 # opened; the video is its own check
    (check,) = [k for k in v.checks_for(box.evidence_id) if k.check_id.startswith("intake-inside-")]
    assert "screenshots/call.mp4" in check.message and "a video cannot be used" in check.message
    from web import server

    shown = server.check_json(check)                                  # on the page: one line a file (uv, 23 Dec)
    assert shown["message"] == "1 file inside from victim.zip was not taken."
    assert shown["items"] == [{"name": "screenshots/call.mp4", "why": check.observed["not_taken"][0]["reason"]}]


def test_a_file_that_could_not_be_sorted_is_unsure_never_kept_and_a_locked_inner_archive_says_so(c01):
    """uv, 23 Dec: an empty, damaged or unknown file showed 'Other, Kept' like a KYC sheet kept on purpose, and
    counted nowhere; a locked 7Z inside a ZIP had no line of its own. Now: 'Unsure' and the Files step needs review
    until the officer sets what it is; the locked archive is 'Not read' with its own password check."""
    import io
    import zipfile

    import py7zr

    from sakshya_trail import review
    from sakshya_trail.contracts import CaseMeta, CheckCode
    locked = io.BytesIO()
    with py7zr.SevenZipFile(locked, "w", password="synthetic") as z:
        z.writestr("SYNTHETIC", "note.txt")
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as zf:
        zf.writestr("x81.pdf", b"")                                           # empty
        zf.writestr("q7.txt", "To the SHO, some money was taken from my account. Kindly help.")   # a letter
        zf.writestr("k2.csv", "Customer ID,Customer Name,Account No,PAN\nCIF1,ASHA,999200000201,XXXXX1234X\n")
        zf.writestr("inner.7z", locked.getvalue())
    assert cs.save_upload(c01, "bundle.zip", b.getvalue())[1] == "saved"
    cs.read_new(c01)
    meta = CaseMeta.model_validate_json((CASES / "C01" / "case_meta.json").read_text(encoding="utf-8"))
    v = cs.load(c01, meta)
    files = {e.file: e for e in v.evidence}
    words = {name: v.file_word(files[f"bundle.zip/{name}"]) for name in ("x81.pdf", "q7.txt", "k2.csv", "inner.7z")}
    assert words == {"x81.pdf": "Unsure", "q7.txt": "Unsure", "k2.csv": "Kept", "inner.7z": "Not read"}
    inner = files["bundle.zip/inner.7z"]
    assert [k.code for k in v.checks_for(inner.evidence_id)] == [CheckCode.PASSWORD_PENDING]
    files_step = next(s for s in cs.steps(v) if s.key == "files")
    assert files_step.word == "Needs review" and "2 files could not be sorted" in files_step.hover
    assert "inner.7z" not in files_step.hover and "1 file gave no rows" in files_step.hover

    for name in ("x81.pdf", "q7.txt"):                                          # the officer says what they are
        review.set_kind(c01, files[f"bundle.zip/{name}"].evidence_id, "other", "IO test")
    v = cs.load(c01, meta)
    assert v.file_word(files["bundle.zip/q7.txt"]) == "Kept"
    files_step = next(s for s in cs.steps(v) if s.key == "files")
    assert "could not be sorted" not in files_step.hover


def test_a_file_larger_than_the_limit_is_refused(c01, monkeypatch):
    monkeypatch.setattr(cs, "MAX_UPLOAD", 10)
    with pytest.raises(ValueError, match="larger than"):
        cs.save_upload(c01, "big.csv", b"x" * 11)


def test_a_duplicate_in_the_case_folder_is_not_pending_for_ever(tmp_path, monkeypatch):
    import shutil
    cases = tmp_path / "cases"
    shutil.copytree(CASES / "C01", cases / "C01")
    shutil.copy(cases / "C01" / "statements" / "M1_axis.csv", cases / "C01" / "statements" / "M1_copy.csv")
    monkeypatch.setenv("SAKSHYA_CASES", str(cases))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    store = cs.open_store("C01")
    try:
        assert cs.pending(store) == []
        assert cs.read_new(store) == (0, 5)
    finally:
        store.close()


def test_a_store_is_closed_when_taking_the_folder_in_fails(tmp_path, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("reader failed")
    monkeypatch.setattr(pipeline.read, "run", broken)
    with pytest.raises(RuntimeError):
        pipeline.run_folder(CASES / "C01", runs_dir=tmp_path)
    (tmp_path / "C01.sqlite").unlink()                  # Windows refuses this while a connection is open


def test_opening_a_case_says_what_it_is_doing():
    """uv's test, 21 Dec: on a case switch the old case stayed on screen for 20 s with no word."""
    from app import case as cs

    assert cs.opening_message("FIR 0102/2026", first=True, pictures=5) == (
        "Opening FIR 0102/2026: copying, hashing and reading its files, with 5 pictures (first time only; "
        "later visits open at once)…")
    assert cs.opening_message("FIR 0101/2026", first=True, pictures=0) == (
        "Opening FIR 0101/2026: copying, hashing and reading its files (first time only; later visits open at once)…")
    assert cs.opening_message("FIR 0101/2026", first=False, pictures=5) == "Opening FIR 0101/2026…"


def test_a_case_switch_clears_the_ticked_rows_of_every_table():
    """uv's test, 21 Dec: C01's ticked first file stayed ticked on the next case's first file."""
    from app import case as cs

    state = {"files-table": 1, "trail-table": 2, "rows-E01": 3, "rows-E07": 4, "files-table-0a1b2c3d4e5f": 5,
             "officer": "SI X", "case": "C01"}
    cs.clear_selections(state)
    assert state == {"officer": "SI X", "case": "C01"}


def test_removing_a_file_leaves_no_other_file_ticked():
    """App check, 22 Dec (D1): after chat_instruction.png was removed, the table ticked V1_receipt.png (the file now in
    its row), opened it and offered to remove it. The table's key names its rows in order, so a removal (or a new
    file) starts it with nothing ticked; the same rows keep their key, so a tick survives a rerun."""
    from types import SimpleNamespace as NS

    from app.steps import files

    a, b, c = NS(evidence_id="E01"), NS(evidence_id="E02"), NS(evidence_id="E03")
    before = files.table_key([a, b, c], [])
    assert files.table_key([a, b, c], []) == before                     # a rerun keeps the tick
    assert files.table_key([a, c, b], []) != before                     # E02 removed: moved to the end
    assert files.table_key([a, b, c], [NS(name="new.png")]) != before   # a file added
    assert before.startswith("files-table-")                            # cleared on a case switch


def _view(store, case_id="C01"):
    meta = next(m for m in cs.list_cases() if m.case_id == case_id)
    return cs.load(store, meta)


def test_an_arrow_between_two_accounts_of_one_layer_has_its_label_beside_it(c01):
    """uv's test, 21 Dec: '₹10,000, 14 Nov, 10:40' (Axis …0201 to ICICI …0202, both layer 1) was drawn on its arrow."""
    from app import graph

    text = graph.dot(_view(c01))
    same = next(line for line in text.splitlines() if '"999200000201" -> "999200000202"' in line)
    assert "headlabel=" in same and "labelangle=" in same and "[label=" not in same


def test_a_large_trail_is_shown_one_victim_at_a_time(c01):
    """A trail too large to read in the window is drawn per victim; accounts with only ordinary traffic fold."""
    from app import graph

    v = _view(c01)
    whole = graph.dot(v)
    v2 = graph.dot(v, victim="V2")                  # Victim 2 paid ICICI …0202, which went to AePS
    assert '"999200000202"' in v2 and '"999200000201"' not in v2
    assert '"999200000201"' in whole
    assert graph.too_large(v, limit=3) and not graph.too_large(v, limit=50)


def test_an_account_is_never_named_by_the_end_of_an_internal_id():
    """A11: an account with no number showed as 'Bank not known …8:r9'; a UPI ID was cut to '…@ybl'."""
    from types import SimpleNamespace as N

    def name(**kw):
        e = N(party_class=N(value="mule"), names=kw.get("names", []), accounts=kw.get("accounts", []),
              upi_ids=kw.get("upi_ids", []), bank=kw.get("bank"))
        return cs.View.entity_name(N(entities={"X": e}), "X")

    assert name(accounts=["999200000201"], bank="Axis Bank") == "Axis Bank …0201"
    assert name(upi_ids=["shop1.1@ybl"]) == "shop1.1@ybl"
    assert name(bank="ICICI Bank") == "ICICI Bank account, number not given"
    assert name() == "Account, number not given"
    assert name(names=["SYNTHETIC HOLDER NINE"]) == "SYNTHETIC HOLDER NINE (number not given)"


def test_the_full_account_number_shows_on_hover_in_the_trail_drawing(c01):
    """A12 (U2-16): wherever a number is shortened ('ICICI Bank …0202'), hovering shows the whole number."""
    from app import graph

    text = graph.dot(_view(c01))
    box = next(line for line in text.splitlines() if line.strip().startswith('"999200000202" ['))
    assert 'tooltip="999200000202' in box


def test_the_sidebar_close_button_is_always_shown():
    """A12 (U2-07): Streamlit shows it only while the pointer is over the sidebar."""
    from app import look

    assert '[data-testid="stSidebarCollapseButton"]' in look.css()


def test_a_row_with_no_other_party_is_not_drawn_as_a_payment_box(tmp_path, monkeypatch):
    """Review B2 (21 Dec): C02's interest credit 'INT.PD…' was drawn as a Rs 23 payment from 'Bank not known …8:r9'
    (a placeholder made from the row id). It stays in the payments table, named plainly, and off the drawing."""
    import shutil

    from app import graph

    shutil.copytree(CASES / "C01", tmp_path / "cases" / "C01")
    p = tmp_path / "cases" / "C01" / "statements" / "M1_axis.csv"
    text = p.read_text(encoding="utf-8").replace(
        "Opening Balance,5000.00", "Opening Balance,4977.00").replace(
        '14-11-2026 10:00:00,14-11-2026,UPI/CR/', '01-11-2026 00:10:00,01-11-2026,"INT.PD:01-08-2026 TO 31-10-2026",,,'
        '23.00,5000.00\n14-11-2026 10:00:00,14-11-2026,UPI/CR/', 1)
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("SAKSHYA_CASES", str(tmp_path / "cases"))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    store = cs.open_store("C01")
    try:
        v = _view(store)
        unnamed = [eid for eid in v.entities if eid.startswith("unknown:")]
        assert unnamed, "the interest row should come in as a payment with no named party"
        assert v.entity_name(unnamed[0]) == "No other party named"
        assert "unknown:" not in graph.dot(v)
    finally:
        store.close()


def test_the_trail_drawing_uses_the_app_palette_with_money_to_hold_in_green(c01):
    """uv, 21 Dec: one simple palette. The drawing sits on the off-white surface, arrows and borders are graphite and
    readable (never pale grey), and an account with money to hold has the green border: green means "act here"."""
    from app import graph, look
    from sakshya_trail import pipeline

    pipeline.confirm_proposed_seeds(c01, "SI Test")          # the victims' payments confirmed, as the officer would
    pipeline.recompute(c01)
    text = graph.dot(_view(c01), rule="sequence")
    c = look.LIGHT
    assert f'bgcolor="{c["surface"]}"' in text
    assert "#8A909C" not in text and "#CFCBC3" not in text            # the old pale grey arrows and borders
    hold = next(line for line in text.splitlines() if line.strip().startswith('"999200000202" ['))
    assert f'color="{c["accent"]}"' in hold and "penwidth=2.6" in hold  # ICICI …0202 holds Rs 19,000
    victim = next(line for line in text.splitlines() if line.strip().startswith('"999100000101" ['))
    assert c["accent"] not in victim                                   # only money to hold is green


def test_the_saved_trail_drawing_has_a_file_name_that_works_on_every_system():
    from app import drawing
    assert drawing.file_name("C01") == "C01_money-trail"
    assert drawing.file_name("FIR 0101/2026", "V 1") == "FIR-0101-2026_money-trail_V-1"   # no space, slash or colon


def test_the_saved_trail_drawing_copies_its_own_drawing_and_carries_the_key():
    from app import drawing
    js = drawing._JS
    assert "g.graph" in js and "XMLSerializer" in js and "image/png" in js   # copies the drawing on screen
    assert any("Green border" in k for k in drawing.KEY)                     # the key explains the green box
    assert "parentElement" in js and "document.querySelector" not in js      # finds its own drawing, not any


def test_a_paper_downloads_as_an_editable_word_document_in_a4():
    from app.steps import papers
    html = ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Notice: C01</title><style>h1 { '
            'font-size: 13pt; }</style></head><body><div class="sheet"><h1>Notice</h1><p>[fill: attach]</p>'
            '</div></body></html>')
    doc = papers.word_doc(html).decode("utf-8")
    assert doc.startswith("\ufeff<html") and "urn:schemas-microsoft-com:office:word" in doc
    assert "<w:View>Print</w:View>" in doc and "size: 595.3pt 841.9pt" in doc             # Print Layout, A4
    assert "<h1>Notice</h1><p>[fill: attach]</p>" in doc and "font-size: 13pt" in doc     # the paper as drafted
    assert "window.print" not in doc


def test_a_paper_downloads_as_a_real_docx_when_python_docx_is_installed(monkeypatch):
    pytest.importorskip("docx")
    from types import SimpleNamespace

    from app.steps import papers
    from sakshya_trail.drafts import word
    p = SimpleNamespace(key="s106_notice_icici_bank", html="<html><head><title>Notice</title></head><body>"
                                                           "<h1>Notice</h1><p>[fill: attach]</p></body></html>")
    name, mime, data = papers.word_file("C01", 0, p)
    assert name == "C01_01_s106_notice_icici_bank.docx" and mime == word.MIME
    assert data()[:2] == b"PK"                                                   # a real Word file (a zip)
    monkeypatch.setattr(word, "available", lambda: False)                        # without python-docx: the .doc
    name, mime, data = papers.word_file("C01", 0, p)
    assert name.endswith(".doc") and mime == "application/msword" and data().startswith("\ufeff<html".encode())


def test_the_trail_boxes_are_rounded_with_dark_borders_and_filled_by_kind(c01):
    from app import graph, look
    text = graph.dot(_view(c01))
    assert 'style="rounded,filled"' in text and "penwidth=1.4" in text and f'color="{look.LIGHT["ink"]}"' in text
    victim = next(line for line in text.splitlines() if line.strip().startswith('"999100000101" ['))
    assert f'fillcolor="{look.LIGHT["tint"]}"' in victim                       # where the money starts
