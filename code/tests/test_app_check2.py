"""App check 2 (22 Dec, D1_CLEAN to D3_MESSY): the Approve step's wording and order, the sorter's words for an empty
or damaged file, on the website.

Run: pytest -q tests/test_app_check2.py
"""

import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import case as cs
from app.steps import approve as ap
from sakshya_trail import approve, pipeline, review, sort
from sakshya_trail.store import Store
from web import server as web

CODE = Path(__file__).resolve().parents[1]
CASES = CODE / "data" / "extra_reference" / "cases"
BY = "Inspector Synthetic IO"


# ------------------------------------------------------------------ Approve: "Money came in"

def _view(*transfers):
    named = {"x:axis": "Axis Bank …0201"}
    return SimpleNamespace(transfers=list(transfers),
                           entity_name=lambda e: "No other party named" if e.startswith("unknown:") else named[e])


def _t(tid, rupees, frm, ts):
    return SimpleNamespace(transfer_id=tid, amount_paise=rupees * 100, from_entity=frm, ts=ts)


def test_money_came_in_is_listed_earliest_first():
    """Bug 1: Rs 35,000 on 9 Dec was listed before Rs 1,500 on 8 Dec (the order the engine kept the ids in)."""
    late = _t("T1", 35000, "x:axis", datetime(2026, 12, 9, 10, 0))
    early = _t("T2", 1500, "x:axis", datetime(2026, 12, 8, 12, 30))
    words = ap.payments_into(_view(late, early), ["T1", "T2"])
    assert words.index("₹1,500") < words.index("₹35,000"), words


def test_a_row_with_no_other_party_is_not_worded_as_a_sender():
    """Bug 2: "₹23 from No other party named" (a capital No mid-sentence)."""
    words = ap.payments_into(_view(_t("T1", 23, "unknown:E06:r9", datetime(2026, 12, 8, 9, 0))), ["T1"])
    assert "No other party" not in words and "from" not in words
    assert words.startswith("₹23 (the row names no other party), "), words


def test_the_stale_text_starts_with_a_capital():
    """Bug 3: "approved at ₹18,000 …" started the line in lower case (the engine words it to sit mid-sentence)."""
    assert ap.stale_words("approved at Rs 18,000 exact; now Rs 15,000") == "Approved at ₹18,000 exact; now ₹15,000"
    assert ap.stale_words(None) == ""


@pytest.fixture(scope="module")
def d1(tmp_path_factory):
    """D1_CLEAN worked through the engine: readings and payments confirmed, every hold approved, then one payment
    excluded, so an approval goes stale."""
    runs = tmp_path_factory.mktemp("d1")
    env = pytest.MonkeyPatch()
    env.setenv("SAKSHYA_CASES", str(CASES))
    store, _ = pipeline.run_folder(CASES / "D1_CLEAN", runs_dir=runs)
    with store:
        review.confirm_statements(store, BY)
        for i in review.status(store).items:
            if i.is_open:
                review.decide_claim(store, i.target_id, "confirm", BY)
        pipeline.confirm_proposed_seeds(store, BY)
        pipeline.recompute(store)
        for h in approve.hold_candidates(store):
            if h.amount_paise:
                approve.approve_hold(store, h.rule, h.entity_id, BY)
        pay = next(p for p in cs.load(store, _meta("D1_CLEAN")).payments if p.state == "confirmed")
        approve.withdraw_payment(store, pay.transfer_id, BY, "test: not the victim's")
        pipeline.recompute(store)
    yield runs
    env.undo()


def _meta(case_id):
    return next(m for m in cs.list_cases() if m.case_id == case_id)


def test_the_website_approve_step_lists_money_in_time_order_and_words_stale_text(d1):
    """Bugs 1 and 3 on the website: the Approve step's JSON carries the plain words."""
    with Store("D1_CLEAN", d1) as store:
        body = web.approve_body(cs.load(store, _meta("D1_CLEAN")))
    assert any(len(h["came_in"].split("; ")) > 1 for h in body["holds"])
    for h in body["holds"]:
        days = [datetime.strptime(", ".join(p.split(", ")[-2:]), "%d %b %Y, %H:%M")
                for p in h["came_in"].split("; ") if p != "none"]
        assert days == sorted(days), h["came_in"]
        assert "No other party" not in h["came_in"]
    stale = [h["stale"] for h in body["holds"] if h["stale"]]
    assert stale and all(s[0].isupper() for s in stale), stale


# ------------------------------------------------------------------ the sorter's words

def test_an_empty_file_is_called_empty(tmp_path):
    """Bug 4: a 0-byte CSV was "a table without statement or trail-report columns"."""
    f = tmp_path / "M3_yes_part2.csv"
    f.write_bytes(b"")
    kind, conf, why = sort.kind_of(f)
    assert kind == "other" and conf == 0.0
    assert "empty" in why and "columns" not in why


def test_a_damaged_spreadsheet_is_described_without_a_python_error_name(tmp_path):
    """Bug 5: "could not be opened (BadZipFile)" was shown to the officer."""
    f = tmp_path / "M4_icici_resent.xlsx"
    f.write_bytes(b"not a workbook at all")
    with pytest.raises(Exception) as exc:
        sort.kind_of(f)
    why = sort.damaged(f, exc.value)
    assert "damaged or not really an Excel file" in why and "BadZipFile" not in why


def test_the_checks_for_an_empty_and_a_damaged_file_say_so_in_plain_words(tmp_path):
    case = tmp_path / "cases" / "C01"
    shutil.copytree(CASES / "C01", case)
    (case / "statements" / "empty.csv").write_bytes(b"")
    (case / "statements" / "resent.xlsx").write_bytes(b"not a workbook at all")
    store, _ = pipeline.run_folder(case, runs_dir=tmp_path / "runs")
    with store:
        said = {c.message for c in store.all("checks") if c.code == "FILE_KIND_UNSURE"}
    empty = next(m for m in said if "empty.csv" in m)
    bad = next(m for m in said if "resent.xlsx" in m)
    assert "empty (0 bytes)" in empty and "columns" not in empty, empty
    assert "damaged or not really an Excel file" in bad and "BadZipFile" not in bad, bad



