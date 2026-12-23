"""Open a new case from single files, and with no NCRP number (web/incoming.py, 23 Dec): files picked without a folder
get an automatic case name (CASE_<date>_<n>) and are sorted into their kind's folder by what they hold; the NCRP
acknowledgement numbers are taken from the complaints' and trail reports' names or first lines when the officer types
none, and when there are none anywhere a placeholder (0000 + 10 digits) is filled in, marked in the case folder and
the process log, so the case can still be added and read. Also: the two demo officers sign in with the same password
and the sign-in page lists both.

Run: pytest -q tests/test_web_incoming_files.py
"""

import json
import re
from datetime import date
from pathlib import Path

import pytest

from sakshya_trail import log
from sakshya_trail.contracts import CaseMeta
from web import auth, incoming

CODE = Path(__file__).resolve().parents[1]
REF = CODE / "data" / "extra_reference" / "cases"
FORM = {"fir_no": "0902", "fir_year": "2026", "fir_date": "2026-12-23", "ncrp_ack_nos": "",
        "police_station": "Cyber Crime Police Station (synthetic)", "district": "Dehradun", "state": "Uttarakhand",
        "io_rank": "Inspector", "io_name": "Synthetic IO", "offence_sections": "318(4) BNS"}


@pytest.fixture
def stores(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_CASES", str(tmp_path / "cases"))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    (tmp_path / "cases").mkdir()
    return tmp_path


def put(name: str, files: list[tuple[str, Path]]) -> str:
    """What the page does with picked files: start (no name for loose files), then each file by its name."""
    case_id = incoming.start(name)
    for rel, src in files:
        incoming.receive(case_id, rel, src.read_bytes())
    return case_id


def test_single_files_get_an_automatic_name_and_are_sorted_by_kind(stores):
    loose = [("M1_axis.csv", REF / "C01" / "statements" / "M1_axis.csv"),
             ("report_one.xlsx", REF / "C01" / "trail_report" / "31511260000101.xlsx"),
             ("scan1.pdf", REF / "C02" / "complaints" / "31511260000301.pdf"),
             ("V1_photo.jpg", REF / "C01_SCREENS" / "screenshots" / "V1_photo.jpg")]
    case_id = put("", loose)
    assert case_id == f"CASE_{date.today().isoformat()}_1"
    assert incoming.start("") == f"CASE_{date.today().isoformat()}_2"       # the held one is not reused
    seen = incoming.look(case_id)
    assert seen["kinds"] == {"statement": 1, "trail report": 1, "complaint": 1, "screenshot": 1}, seen
    # the complaint's number from its first page, the report's from its acknowledgement line (names give none)
    assert set(seen["acks"]) == {"31511260000301", "31511260000101"}, seen["acks"]
    meta = incoming.add(case_id, FORM, "Inspector Synthetic IO")
    assert set(meta.ncrp_ack_nos) == {"31511260000301", "31511260000101"}
    folder = stores / "cases" / case_id
    for rel, src in [("statements/M1_axis.csv", loose[0][1]), ("trail_report/report_one.xlsx", loose[1][1]),
                     ("complaints/scan1.pdf", loose[2][1]), ("screenshots/V1_photo.jpg", loose[3][1])]:
        assert (folder / rel).read_bytes() == src.read_bytes(), rel          # copied unchanged, into its kind
    assert incoming.filled_in(case_id) == []


def test_no_ncrp_number_anywhere_fills_in_a_marked_placeholder(stores):
    case_id = put("", [("V1_photo.jpg", REF / "C01_SCREENS" / "screenshots" / "V1_photo.jpg")])
    assert incoming.look(case_id)["acks"] == []
    meta = incoming.add(case_id, FORM, "Sub-Inspector Synthetic Two")
    ack = meta.ncrp_ack_nos[0]
    assert len(meta.ncrp_ack_nos) == 1 and re.fullmatch(r"0000\d{10}", ack)
    assert ack == incoming.placeholder_ack(case_id) != incoming.placeholder_ack(case_id + "x")
    CaseMeta.model_validate_json((stores / "cases" / case_id / "case_meta.json").read_text(encoding="utf-8"))
    assert incoming.filled_in(case_id) == [ack]
    said = " ".join(e.plain_en for e in log.read(case_id, stores / "runs"))
    assert "Sub-Inspector Synthetic Two" in said and f"{ack} was filled in as a placeholder" in said


def test_typed_numbers_win_and_a_folder_keeps_its_own_layout(stores):
    case_id = put("new_c01", [(p.relative_to(REF / "C01").as_posix(), p) for p in sorted((REF / "C01").rglob("*"))
                              if p.is_file() and p.name != "case_meta.json"])
    assert case_id == "new_c01"
    meta = incoming.add(case_id, {**FORM, "ncrp_ack_nos": "31511260000102"}, "Inspector Synthetic IO")
    assert meta.ncrp_ack_nos == ["31511260000102"] and incoming.filled_in(case_id) == []
    names = sorted(p.relative_to(stores / "cases" / case_id).as_posix()
                   for p in (stores / "cases" / case_id).rglob("*") if p.is_file() and not p.name.startswith("."))
    assert names == ["case_meta.json", "statements/M1_axis.csv", "statements/M2_icici.xlsx",
                     "trail_report/31511260000101.xlsx", "trail_report/31511260000102.xlsx"]


def test_two_loose_files_of_one_name_are_both_kept(stores):
    a, b = REF / "C02" / "complaints" / "31511260000301.pdf", REF / "C02" / "complaints" / "31511260000302.pdf"
    case_id = incoming.start("")
    incoming.receive(case_id, "complaints/x.pdf", b.read_bytes())       # inside the complaints folder
    incoming.receive(case_id, "x.pdf", a.read_bytes())                  # loose, sorted into complaints/ as well
    incoming.add(case_id, FORM, "Inspector Synthetic IO")
    assert (stores / "cases" / case_id / "complaints" / "x.pdf").read_bytes() == b.read_bytes()
    assert (stores / "cases" / case_id / "complaints" / "x_2.pdf").read_bytes() == a.read_bytes()


def test_both_demo_officers_sign_in_and_the_page_lists_them(monkeypatch):
    monkeypatch.setenv("SAKSHYA_OFFICERS", str(CODE / "data" / "officers.json"))
    one = auth.check("UK-DDN-CC-0417", "trail-demo-2026")
    two = auth.check("UK-DDN-CC-0418", "trail-demo-2026")
    assert one["name"] == "Inspector Synthetic IO" and two["name"] == "Sub-Inspector Synthetic Two"
    page = (CODE / "web" / "static" / "index.html").read_text(encoding="utf-8")
    for officer in ("UK-DDN-CC-0417", "UK-DDN-CC-0418"):
        assert f'<option value="{officer}"' in page
    rows = json.loads((CODE / "data" / "officers.json").read_text(encoding="utf-8"))["officers"]
    assert all("password" not in r for r in rows)                        # only salt and hash are kept
