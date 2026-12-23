"""Error handling of the officer website (app/errors.py, used by web/server.py): every error is shown as a plain
diagnosis (kind, what, where, why, what to do, an error number and a saved report), never as a bare traceback and
never with links to outside services.

Run: pytest -q tests/test_app_errors.py
"""

import json
import sqlite3
from pathlib import Path

import pytest

from app import errors
from sakshya_trail import read

CODE = Path(__file__).resolve().parents[1]
META = {"case_id": "T01", "display_name": "Test case for errors", "fir_no": "0901", "fir_year": 2026,
        "fir_date": "2026-12-01", "ncrp_ack_nos": ["31511260901001"], "zero_fir": None, "e_zero_fir": False,
        "cnr": None, "police_station": "Cyber Crime Police Station (synthetic)", "district": "Dehradun",
        "state": "Uttarakhand", "io_name": "Synthetic IO", "io_rank": "Inspector",
        "offence_sections": ["318(4) BNS"], "legal_basis": "s106_seizure", "revision": 0}


def _raise(exc):
    try:
        raise exc
    except BaseException as e:  # noqa: BLE001
        return e


@pytest.mark.parametrize("exc, kind", [
    (PermissionError(13, "Permission denied", "M1.xlsx"), "permission"),
    (FileNotFoundError(2, "No such file", "M1.csv"), "missing"),
    (sqlite3.OperationalError("database is locked"), "case store"),
    (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"), "encoding"),
    (MemoryError(), "memory"),
    (KeyError("narration"), "fault in the program"),
])
def test_each_kind_of_error_gets_a_plain_name_causes_and_steps(tmp_path, monkeypatch, exc, kind):
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    d = errors.diagnose(_raise(exc), step="Files", case_id="T01")
    assert kind in d.kind.lower()
    assert d.likely and d.todo and d.error_id.startswith("E") and d.step == "Files"
    report = Path(d.report)
    assert report.is_file() and d.error_id in report.read_text(encoding="utf-8")


def test_where_names_the_project_line_not_the_library(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    try:
        read.parse_narration(12345, read.Direction.debit)     # a number where the reader expects text
        pytest.skip("the reader accepted the value")
    except Exception as e:  # noqa: BLE001
        d = errors.diagnose(e, step="Readings")
    assert d.where.startswith("code/sakshya_trail/read.py:"), d.where


def test_a_report_that_cannot_be_saved_says_so(tmp_path, monkeypatch):
    blocker = tmp_path / "runs"
    blocker.write_text("a file where the runs folder should be", encoding="utf-8")
    monkeypatch.setenv("SAKSHYA_RUNS", str(blocker))
    d = errors.diagnose(_raise(ValueError("x")), step="Split")
    assert d.report.startswith("not saved (")


def _case(root: Path, name: str, meta: dict | None) -> None:
    (root / name).mkdir(parents=True)
    if meta is not None:
        (root / name / "case_meta.json").write_text(json.dumps(meta), encoding="utf-8")


def test_case_folders_that_cannot_be_opened_are_listed_with_the_reason(tmp_path, monkeypatch):
    cases = tmp_path / "cases"
    _case(cases, "T01", META)
    _case(cases, "NO_META", None)
    _case(cases, "BAD_META", {**META, "case_id": "BAD_META", "fir_year": "not a year"})
    _case(cases, "WRONG_ID", {**META, "case_id": "OTHER"})
    monkeypatch.setenv("SAKSHYA_CASES", str(cases))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    from app import case as cs

    ok, skipped = cs.scan_cases()
    assert [m.case_id for m in ok] == ["T01"]
    why = dict(skipped)
    assert "no case_meta.json" in why["NO_META"]
    assert "does not pass the contract" in why["BAD_META"]
    assert "names case OTHER" in why["WRONG_ID"]
