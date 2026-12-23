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


def _view(store, case_id="C01"):
    meta = next(m for m in cs.list_cases() if m.case_id == case_id)
    return cs.load(store, meta)


def test_a_trail_is_too_large_to_draw_whole_above_the_box_limit(c01):
    """The website draws a large trail one victim at a time; too_large decides when."""
    from app import graph

    v = _view(c01)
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


