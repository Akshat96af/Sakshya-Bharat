"""App check 2 (22 Dec, D1_CLEAN to D3_MESSY): the Approve step's wording and order, the sorter's words for an empty
or damaged file, and the popovers that must shut when a dialog opens (Streamlit app and website).

Run: pytest -q tests/test_app_check2.py
"""

import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from app import case as cs
from app.steps import approve as ap
from sakshya_trail import approve, pipeline, review, sort
from sakshya_trail.store import Store
from web import server as web

CODE = Path(__file__).resolve().parents[1]
CASES = CODE / "data" / "extra_reference" / "cases"
APP = str(CODE / "app" / "main.py")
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
    """Bugs 1 and 3 on the website: the Approve step's JSON carries the same words as the Streamlit app."""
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


# ------------------------------------------------------------------ popovers and dialogs (Streamlit app)

@pytest.fixture
def runs(tmp_path, monkeypatch):
    cases = tmp_path / "cases"
    shutil.copytree(CASES / "C01", cases / "C01")
    monkeypatch.setenv("SAKSHYA_CASES", str(cases))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    with Store("C01", tmp_path / "runs"):
        pass
    return tmp_path / "runs"


def _app() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    at.selectbox(key="case_pick").set_value("C01").run()
    return at


def _at_approve(runs) -> AppTest:
    """C01 on the Approve step, every payment confirmed: the holds, their Sources and Do not approve show."""
    with Store("C01", runs) as s:
        review.confirm_statements(s, BY)
        pipeline.confirm_proposed_seeds(s, BY)
        pipeline.recompute(s)
    at = _app()
    at.session_state["step"] = "approve"
    at.run()
    at.button(key="confirm-all-payments").click().run()                   # the holds wait for the payments
    assert not at.exception, at.exception
    return at


def test_a_sources_popover_shuts_when_the_source_dialog_opens(runs):
    """Bug 7: a Sources popover (Split, Approve) stayed on top of the Source dialog and covered the picture. Each
    one opened from frame.popover shuts when open_dialog() leaves a dialog for the next run."""
    at = _at_approve(runs)
    pops = [k for k in at.session_state.keys() if str(k).startswith("hold-pop-")]
    assert pops, "the Sources popovers keep their open state under a key"
    key = pops[0]
    at.session_state[key] = True
    at.run()
    assert at.session_state[key] is True                    # an open popover stays open through a rerun
    at.session_state["dialog"] = ("checks", None)           # what open_dialog() leaves for the next run
    at.run()
    assert not at.exception, at.exception
    assert at.session_state[key] is False
    at.session_state["step"] = "split"
    at.run()
    assert any(str(k).startswith("split-pop-") for k in at.session_state.keys())   # Split's use the same popover


def test_the_do_not_approve_popover_keeps_its_open_state_through_a_rerun(runs):
    """Bug 6: Enter in the reason closed the popover, so the next click could land on another hold's button. The
    popover's open state is now kept under its own key: the rerun that Enter starts leaves it open."""
    at = _at_approve(runs)
    pops = [k for k in at.session_state.keys() if str(k).startswith("hold-no-pop-")]
    assert len(pops) >= 2, pops
    at.session_state[pops[0]] = True
    at.run()
    why = next(t for t in at.text_input if t.key == pops[0].replace("hold-no-pop-", "hold-why-"))
    why.set_value("the account was closed before the fraud").run()   # what Enter does: the value is sent, a rerun
    assert not at.exception, at.exception
    assert at.session_state[pops[0]] is True and not any(at.session_state[k] for k in pops[1:])
    hc = pops[0].replace("hold-no-pop-", "")
    assert not next(b for b in at.button if b.key == f"hold-no-{hc}").disabled
    assert next(b for b in at.button if b.key == f"hold-no-{pops[1].replace('hold-no-pop-', '')}").disabled
