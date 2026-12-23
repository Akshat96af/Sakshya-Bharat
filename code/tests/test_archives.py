"""Containers a victim sends (sakshya_trail/archives.py) and how intake keeps them (sakshya_trail/intake.py).

Every fixture is made here, from synthetic bytes or from the synthetic case C01, in the test's own folder. A ZIP, 7Z,
.eml or .msg gives each file inside with its folders kept, nested containers too (up to archives.DEPTH); junk the
packing computer made is skipped and listed; videos, RAR, old .doc, paths leaving the container and links are not
taken, each with its reason; a locked, damaged, over-full or zip-bomb container gives nothing, with the reason.
At intake the container is a case file itself (hashed, kind other) and its files are case files named
<container>/<inner path>, each hashed, with a process-log line naming every sha256; reading the folder again adds
nothing twice. A case given as one ZIP reads the same as the same files loose.

The Outlook (.msg) branch is checked with a stand-in object shaped like extract_msg's Message: no tool on this PC
writes a .msg file, so a real Outlook file has not been read by these tests.

Run: pytest -q tests/test_archives.py
"""

import hashlib
import io
import shutil
import zipfile
from email.message import EmailMessage
from pathlib import Path

import py7zr
import pytest
from PIL import Image

from sakshya_trail import archives, formats, intake, log, pipeline
from sakshya_trail.contracts import CheckCode, EvidenceKind, EvidenceStatus, KindBy
from sakshya_trail.store import Store

CASES = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"
VIDEO = formats.REFUSED[".mp4"]


def make_zip(entries, method=zipfile.ZIP_DEFLATED) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", method) as zf:
        for name, data in entries:                                           # a name or a ZipInfo
            zf.writestr(name, data)
    return b.getvalue()


def make_7z(entries, password=None) -> bytes:
    b = io.BytesIO()
    with py7zr.SevenZipFile(b, "w", password=password) as z:
        for name, data in entries:
            z.writestr(data, name)
    return b.getvalue()


def locked_zip(entries) -> bytes:
    """A ZIP whose entries carry the 'encrypted' flag (the stdlib cannot write a real password ZIP)."""
    data = bytearray(make_zip(entries))
    for sig, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        i = data.find(sig)
        while i != -1:
            data[i + at] |= 0x01
            i = data.find(sig, i + 4)
    return bytes(data)


def paths(files):
    return [f.path for f in files]


def why(left):
    return {x.path: x.why for x in left}


# ------------------------------------------------------------------ ZIP

def test_a_zip_gives_each_file_with_its_folders_so_the_category_stays():
    data = make_zip([("statements/M1.csv", b"Date,Debit\n"), ("complaints/V1.pdf", b"%PDF-1.4 x"),
                     ("screenshots/pay.png", b"\x89PNG x"), ("note.txt", b"hello")])
    files, left = archives.unpack(data, "bundle.zip")
    assert paths(files) == ["statements/M1.csv", "complaints/V1.pdf", "screenshots/pay.png", "note.txt"]
    assert left == []
    assert files[0].data == b"Date,Debit\n"                                    # bytes as packed
    assert formats.kind_of_folder("bundle.zip/" + files[0].path) == EvidenceKind.statement
    assert formats.kind_of_folder("bundle.zip/" + files[1].path) == EvidenceKind.ncrp_complaint


def test_a_zip_in_a_zip_is_opened_too_and_the_fourth_level_is_kept_unopened():
    level4 = make_zip([("deep.csv", b"a")])
    level3 = make_zip([("l4.zip", level4), ("c.csv", b"c")])
    level2 = make_zip([("l3.zip", level3), ("b.csv", b"b")])
    files, left = archives.unpack(make_zip([("inner/l2.zip", level2), ("a.csv", b"a")]), "top.zip")
    assert paths(files) == ["inner/l2.zip", "inner/l2.zip/l3.zip", "inner/l2.zip/l3.zip/l4.zip",
                            "inner/l2.zip/l3.zip/c.csv", "inner/l2.zip/b.csv", "a.csv"]
    assert why(left) == {"inner/l2.zip/l3.zip/l4.zip": "deep"}               # kept as a file, not opened


def test_video_rar_and_old_word_inside_are_refused_with_their_reasons_and_junk_is_listed():
    data = make_zip([("statements/M1.csv", b"x"), ("call.mp4", b"x"), ("more.rar", b"x"), ("old.doc", b"x"),
                     ("__MACOSX/statements/._M1.csv", b"x"), ("Thumbs.db", b"x"), (".DS_Store", b"x")])
    files, left = archives.unpack(data, "b.zip")
    assert paths(files) == ["statements/M1.csv"]
    reasons = {x.path: x.reason for x in left}
    assert reasons["call.mp4"] == VIDEO and "video" in VIDEO
    assert reasons["more.rar"] == formats.REFUSED[".rar"] and reasons["old.doc"] == formats.REFUSED[".doc"]
    assert {p for p, w in why(left).items() if w == "junk"} == {"__MACOSX/statements/._M1.csv", "Thumbs.db",
                                                               ".DS_Store"}


@pytest.mark.parametrize("name", ["../evil.csv", "a/../../evil.csv", "/abs/evil.csv", "C:/evil.csv",
                                  "C:evil.csv", "..\\evil.csv", "x/file.csv:stream"])
def test_a_path_that_leaves_the_archive_is_not_taken(name):
    files, left = archives.unpack(make_zip([(name, b"x"), ("ok.csv", b"y")]), "b.zip")
    assert paths(files) == ["ok.csv"]
    assert [(x.reason, x.why) for x in left] == [(archives.UNSAFE, "path")]


def test_a_link_inside_a_zip_is_not_followed():
    link = zipfile.ZipInfo("statements/M1.csv")
    link.external_attr = (0o120777 << 16)
    files, left = archives.unpack(make_zip([(link, b"/etc/passwd"), ("ok.csv", b"y")]), "b.zip")
    assert paths(files) == ["ok.csv"] and [(x.reason, x.why) for x in left] == [(archives.LINK, "path")]


def test_a_zip_bomb_gives_nothing_and_says_why():
    files, left = archives.unpack(make_zip([("big.csv", b"0" * 5_000_000), ("ok.csv", b"y")]), "b.zip")
    assert files == [] and left == [archives.NotTaken("", archives.BOMB, "limit")]


def test_a_bomb_nested_inside_stops_the_whole_container():
    inner = make_zip([("big.csv", b"0" * 5_000_000)], method=zipfile.ZIP_STORED)   # stored: the outer packs it
    files, left = archives.unpack(make_zip([("inner.zip", inner), ("ok.csv", b"y")]), "b.zip")
    assert files == [] and left[0].path == "" and left[0].why == "limit"


def test_more_than_the_file_limit_gives_nothing():
    files, left = archives.unpack(make_zip([(f"f{i}.csv", b"1") for i in range(archives.MAX_FILES + 1)]), "b.zip")
    assert files == [] and left == [archives.NotTaken("", archives.TOO_MANY, "limit")]


def test_more_than_the_size_limit_gives_nothing(monkeypatch):
    monkeypatch.setattr(archives, "MAX_BYTES", 1000)
    files, left = archives.unpack(make_zip([("a.csv", bytes(range(256)) * 3), ("b.csv", bytes(range(256)) * 3)]),
                                  "b.zip")
    assert files == [] and left[0].why == "limit" and left[0].reason == archives.TOO_LARGE


def test_a_zip_locked_with_a_password_is_refused_with_the_reason():
    files, left = archives.unpack(locked_zip([("statements/M1.csv", b"x")]), "b.zip")
    assert files == [] and left == [archives.NotTaken("", archives.LOCKED, "locked")]
    assert "without a password" in archives.LOCKED


def test_a_locked_zip_inside_is_refused_alone_and_the_rest_is_taken():
    files, left = archives.unpack(make_zip([("inner.zip", locked_zip([("x.csv", b"x")])), ("ok.csv", b"y")]),
                                  "b.zip")
    assert paths(files) == ["inner.zip", "ok.csv"]                          # the locked ZIP itself is kept
    assert left == [archives.NotTaken("inner.zip", archives.LOCKED, "locked")]


def test_a_damaged_zip_is_refused():
    assert archives.unpack(b"PK\x03\x04 not really", "b.zip") == ([], [archives.NotTaken("", archives.DAMAGED,
                                                                                         "damaged")])


# ------------------------------------------------------------------ 7Z

def test_a_7z_gives_its_files_with_folders_and_refuses_a_video():
    files, left = archives.unpack(make_7z([("statements/M2.csv", b"Date,Debit\n"), ("clip.mov", b"x"),
                                           ("trail_report/r.xlsx", b"PK x")]), "b.7z")
    assert sorted(paths(files)) == ["statements/M2.csv", "trail_report/r.xlsx"]
    assert [f.data for f in files if f.path == "statements/M2.csv"] == [b"Date,Debit\n"]
    assert left == [archives.NotTaken("clip.mov", formats.REFUSED[".mov"], "type")]


def test_a_7z_with_a_password_is_refused():
    files, left = archives.unpack(make_7z([("M2.csv", b"x")], password="secret"), "b.7z")
    assert files == [] and left == [archives.NotTaken("", archives.LOCKED, "locked")]


# ------------------------------------------------------------------ emails

def bank_email() -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "alerts@bank.example", "victim1@example.test", "Your statement"
    m["Date"] = "Tue, 15 Dec 2026 10:00:00 +0530"
    m.set_content("Dear customer, your statement is attached.\nUTR 612345678901")
    m.add_attachment(b"Date,Debit\n", maintype="text", subtype="csv", filename="statement.csv")
    m.add_attachment(b"\x89PNG x", maintype="image", subtype="png", filename="..\\..\\pay.png")
    m.add_attachment(b"x", maintype="video", subtype="mp4", filename="call.mp4")
    fwd = EmailMessage()
    fwd["Subject"] = "Fwd: complaint"
    fwd.set_content("forwarded")
    fwd.add_attachment(b"%PDF-1.4 x", maintype="application", subtype="pdf", filename="complaint.pdf")
    m.add_attachment(fwd)
    return m.as_bytes()


def test_an_email_gives_its_text_and_each_attachment_and_an_attached_email_in_turn():
    files, left = archives.unpack(bank_email(), "mail.eml")
    assert paths(files) == ["message.txt", "statement.csv", "pay.png", "Fwd_ complaint.eml",
                            "Fwd_ complaint.eml/message.txt", "Fwd_ complaint.eml/complaint.pdf"]
    text = files[0].data.decode("utf-8")
    assert text.startswith("From: alerts@bank.example\nTo: victim1@example.test\nDate: Tue, 15 Dec 2026")
    assert "Subject: Your statement" in text and "UTR 612345678901" in text
    assert files[1].data == b"Date,Debit\n" and files[2].data == b"\x89PNG x"    # the attachment's own bytes
    assert left == [archives.NotTaken("call.mp4", VIDEO, "type")]


def test_an_html_only_email_is_kept_as_sent_and_as_text():
    m = EmailMessage()
    m["Subject"] = "Alert"
    m.set_content("<html><body><p>Rs 5,000 debited</p><table><tr><td>UTR</td><td>612345678901</td></tr></table>"
                  "<script>x()</script></body></html>", subtype="html")
    files, _ = archives.unpack(m.as_bytes(), "alert.eml")
    assert paths(files) == ["message.txt", "message.html"]
    text = files[0].data.decode()
    assert "Rs 5,000 debited" in text and "UTR\t612345678901" in text and "x()" not in text
    assert b"<table>" in files[1].data


class FakeAttachment:
    def __init__(self, name, data):
        self.longFilename, self.data = name, data


class FakeMsg:
    """Shaped like extract_msg's Message (the attributes archives._msg reads)."""

    def __init__(self, subject, body, attachments, html=None):
        self.sender, self.to, self.cc, self.date = "bank@example.test", "v2@example.test", None, "2026-12-15 10:00"
        self.subject, self.body, self.htmlBody, self.attachments = subject, body, html, attachments
        self.closed = False

    def exportBytes(self):
        return b"EMBEDDED-MSG:" + self.subject.encode()

    def close(self):
        self.closed = True


def test_an_outlook_email_gives_its_text_and_attachments(monkeypatch):
    embedded = FakeMsg("Fwd proof", "inner", [FakeAttachment("p.pdf", b"%PDF")])
    top = FakeMsg("Statement", "Statement attached", [FakeAttachment("M2.xlsx", b"PK x"),
                                                      FakeAttachment("clip.mp4", b"x"),
                                                      FakeAttachment("web link", object()),
                                                      FakeAttachment(None, embedded)])
    opened = {b"TOP": top, b"EMBEDDED-MSG:Fwd proof": embedded}
    monkeypatch.setattr(archives, "_open_msg", lambda data: opened[data])
    files, left = archives.unpack(b"TOP", "mail.msg")
    assert paths(files) == ["message.txt", "M2.xlsx", "Fwd proof.msg", "Fwd proof.msg/message.txt",
                            "Fwd proof.msg/p.pdf"]
    assert files[0].data.decode().startswith("From: bank@example.test\nTo: v2@example.test\nDate: 2026-12-15")
    assert why(left) == {"clip.mp4": "type", "web link": "type"}
    assert top.closed and embedded.closed


def test_a_file_that_is_not_an_outlook_email_is_refused():
    assert archives.unpack(b"not an outlook file", "mail.msg")[1] == [archives.NotTaken("", archives.DAMAGED,
                                                                                         "damaged")]


# ------------------------------------------------------------------ intake

@pytest.fixture
def db(tmp_path):
    with Store("CZ", tmp_path / "runs") as s:
        yield s


def case_with(tmp_path, files: dict) -> list[Path]:
    root = tmp_path / "CZ"
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    (root / "case_meta.json").write_text("{}", encoding="utf-8")
    return pipeline.case_files(root)


def test_intake_keeps_the_container_and_adds_each_file_inside_hashed_and_logged(tmp_path, db):
    inner = {"statements/M1.csv": b"Date,Debit\n1,2\n", "complaints/V1.pdf": b"%PDF-1.4 x",
             "nested.zip": make_zip([("trail_report/r.csv", b"a,b\n")])}
    box = make_zip([*inner.items(), ("clip.mp4", b"x"), ("Thumbs.db", b"x")])
    out = intake.add("CZ", case_with(tmp_path, {"evidence/bundle.zip": box}), db)
    by = {e.file: e for e in out}
    assert list(by) == ["evidence/bundle.zip", "evidence/bundle.zip/statements/M1.csv",
                        "evidence/bundle.zip/complaints/V1.pdf", "evidence/bundle.zip/nested.zip",
                        "evidence/bundle.zip/nested.zip/trail_report/r.csv"]
    container = by["evidence/bundle.zip"]
    assert container.sha256 == hashlib.sha256(box).hexdigest()
    assert (container.kind, container.kind_by, container.kind_conf) == (EvidenceKind.other, KindBy.structure, 1.0)
    assert by["evidence/bundle.zip/nested.zip"].kind == EvidenceKind.other
    for rel, data in inner.items():
        ev = by[f"evidence/bundle.zip/{rel}"]
        assert ev.sha256 == hashlib.sha256(data).hexdigest() == intake.sha256_of(Path(ev.stored_path))
        assert ev.size_bytes == len(data)
    assert by["evidence/bundle.zip/statements/M1.csv"].kind is None          # sorted later, like any file
    assert [e.evidence_id for e in out] == ["E01", "E02", "E03", "E04", "E05"]
    unpack = [x for x in log.read("CZ", db.runs_dir) if x.action == "unpack"]
    assert len(unpack) == 1
    assert [(f.evidence_id, f.sha256) for f in unpack[0].files] == [(e.evidence_id, e.sha256) for e in out]
    assert container.sha256 in unpack[0].plain_en and all(e.sha256 in unpack[0].plain_en for e in out)
    assert "Thumbs.db" in unpack[0].plain_en and VIDEO in unpack[0].plain_en
    check = db.get("checks", f"{intake.INSIDE}{container.evidence_id}")
    assert check.code == CheckCode.FILE_UNREADABLE and check.severity.value == "warn"
    assert check.observed == {"not_taken": [{"path": "clip.mp4", "reason": VIDEO}]}
    assert check.sources[0].sha256 == container.sha256
    assert db.revision() == 1


def test_reading_the_folder_again_adds_nothing_twice(tmp_path, db):
    files = case_with(tmp_path, {"bundle.zip": make_zip([("statements/M1.csv", b"x,y\n"), ("a.png", b"\x89PNG")])})
    first = intake.add("CZ", files, db)
    checks = {k.check_id for k in db.all("checks")}
    intake.add("CZ", files, db)
    assert [e.evidence_id for e in db.all("evidence")] == [e.evidence_id for e in first] == ["E01", "E02", "E03"]
    assert not [k for k in db.all("checks") if k.check_id not in checks and "bundle.zip/" in k.message]
    assert pipeline.read_new(db, files) == (0, 1)                             # the website's Read new files


def test_a_file_inside_that_is_already_in_the_case_is_kept_once(tmp_path, db):
    same = b"Date,Debit\n1,2\n"
    out = intake.add("CZ", case_with(tmp_path, {"a_loose.csv": same, "b.zip": make_zip([("copy.csv", same)])}), db)
    assert [e.file for e in db.all("evidence")] == ["a_loose.csv", "b.zip"]
    assert [e.file for e in out] == ["a_loose.csv", "b.zip"]                  # each Evidence returned once
    dup = [k for k in db.all("checks") if k.code == CheckCode.DUPLICATE_FILE]
    assert len(dup) == 1 and "b.zip/copy.csv" in dup[0].message


def test_a_locked_container_is_kept_and_says_why(tmp_path, db):
    (ev,) = intake.add("CZ", case_with(tmp_path, {"locked.7z": make_7z([("M.csv", b"x")], password="pw")}), db)
    ev = db.get("evidence", ev.evidence_id)
    assert ev.status == EvidenceStatus.password_pending and len(db.all("evidence")) == 1
    check = db.get("checks", f"intake-container-{ev.evidence_id}")
    assert check.code == CheckCode.PASSWORD_PENDING and "without a password" in check.message


def test_an_email_at_intake_gives_its_text_and_attachments(tmp_path, db):
    out = intake.add("CZ", case_with(tmp_path, {"complaints/mail.eml": bank_email()}), db)
    names = [e.file for e in out]
    assert names[:4] == ["complaints/mail.eml", "complaints/mail.eml/message.txt",
                         "complaints/mail.eml/statement.csv", "complaints/mail.eml/pay.png"]
    assert formats.kind_of_folder(names[2]) == EvidenceKind.ncrp_complaint   # the email's folder gives the category


def test_an_iphone_picture_is_a_picture_at_intake(tmp_path, db):
    b = io.BytesIO()
    im = Image.new("RGB", (64, 48), (200, 30, 30))
    exif = Image.Exif()
    exif[0x010F] = "Apple"
    im.save(b, format="HEIF", quality=60, exif=exif.tobytes())
    (ev,) = intake.add("CZ", case_with(tmp_path, {"screenshots/IMG_0001.HEIC": b.getvalue()}), db)
    assert ".heic" in intake.IMAGE_SUFFIXES
    assert ev.exif_json is not None and ev.exif_json.get("Make") == "Apple"
    assert ev.dhash is not None and len(ev.dhash) == 16


def test_case_files_skip_what_a_computer_made(tmp_path):
    files = case_with(tmp_path, {"statements/M1.csv": b"x", "__MACOSX/statements/._M1.csv": b"x",
                                 "Thumbs.db": b"x", "statements/desktop.ini": b"x"})
    assert [p.name for p in files] == ["M1.csv"]


# ------------------------------------------------------------------ end to end

def test_a_case_given_as_one_zip_reads_the_same_as_the_files_loose(tmp_path):
    zipped = tmp_path / "cases" / "C01"
    zipped.mkdir(parents=True)
    shutil.copy(CASES / "C01" / "case_meta.json", zipped / "case_meta.json")
    loose = [p for p in pipeline.case_files(CASES / "C01")]
    (zipped / "all_files.zip").write_bytes(make_zip([(p.relative_to(CASES / "C01").as_posix(), p.read_bytes())
                                                     for p in loose]))
    a, res_loose = pipeline.run_folder(CASES / "C01", runs_dir=tmp_path / "runs_loose")
    b, res_zip = pipeline.run_folder(zipped, runs_dir=tmp_path / "runs_zip")
    with a, b:
        assert len(res_zip.transfers) == len(res_loose.transfers) > 0
        for rule in ("sequence", "pro_rata"):
            assert ({x.entity_id: x.hold_paise for x in res_zip.splits[rule]}
                    == {x.entity_id: x.hold_paise for x in res_loose.splits[rule]})
        kinds = {e.file: e.kind for e in b.all("evidence")}
        assert kinds["all_files.zip"] == EvidenceKind.other
        assert {k: v for k, v in kinds.items() if k != "all_files.zip"} == {
            f"all_files.zip/{e.file}": e.kind for e in a.all("evidence")}
        assert not [k for k in b.all("checks") if k.code == CheckCode.FILE_KIND_UNSURE]   # a container is not unsure


def test_the_module_check_runs():
    import subprocess
    import sys
    out = subprocess.run([sys.executable, "-m", "sakshya_trail.archives"], cwd=Path(__file__).resolve().parents[1],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "archives: ok" in out.stdout, out.stderr
