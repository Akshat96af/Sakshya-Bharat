"""app/report.py: the Report step's two parts. The report for the court shows what was traced and held and calls the
sharing among victims a recommendation; the files part lists every file with its full SHA-256, who added it, the
officer's decisions with reasons, and whether the log's chain is intact.

Run: pytest -q tests/test_app_report.py
"""

from pathlib import Path

import pytest

from app import case as cs
from app import report as rp
from sakshya_trail import approve, pipeline

CASES = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"
BY = "Inspector Synthetic IO"


@pytest.fixture
def c01(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_CASES", str(CASES))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    store = cs.open_store("C01")
    yield store
    store.close()


def view(store):
    meta = next(m for m in cs.list_cases() if m.case_id == store.case_id)
    return cs.load(store, meta)


def test_the_files_part_lists_every_file_with_its_full_hash_and_the_log_chain(c01):
    v = view(c01)
    html = rp.integrity(v)
    assert all(e.sha256 in html for e in v.evidence)
    assert "Case folder, copied in by the tool" in html and "intact" in html


def test_a_file_the_officer_adds_names_the_officer(c01):
    path, what = cs.save_upload(c01, "note.csv", b"a,b\n1,2\n", BY)
    assert what == "saved"
    cs.read_new(c01)
    v = view(c01)
    assert any(who == BY for who in rp.added_by(v).values())
    assert BY in rp.files(v)


def test_holds_need_no_rule_and_the_sharing_is_only_a_recommendation(c01):
    for p in approve.victim_payments(c01):
        approve.confirm_payment(c01, p.transfer_id, p.victim_id, BY)
    pipeline.recompute(c01)
    v = view(c01)
    assert v.rule is None and v.holds                     # the holds are there before any rule
    h = v.holds[0]
    approve.approve_hold(c01, None, h.entity_id, BY, note="money still in the account")
    v = view(c01)
    court = rp.court(v)
    assert "Approved" in court and BY in court and "No rule is recommended yet" in court
    assert "money still in the account" in rp.decisions(v)
    approve.choose_rule(c01, "pro_rata", BY)
    v = view(c01)
    assert "recommends the pro-rata rule" in rp.recommendation(v)
    assert "Recommended a rule to the court" in rp.decisions(v)


def test_the_whole_report_is_one_html_file_with_both_parts(c01):
    doc = rp.document(view(c01))
    assert doc.startswith("<!DOCTYPE html>") and "1. Report for the court" in doc
    assert "2. Files, hashes and the officer's decisions" in doc


def test_the_steps_run_approve_report_then_recommendation(c01):
    assert [s.key for s in cs.steps(view(c01))] == ["files", "readings", "trail", "approve", "papers", "split"]
    assert [s.name for s in cs.steps(view(c01))][3:] == ["Approve", "Report", "Recommendation"]


def test_a_case_copy_that_changes_after_it_was_added_shows_in_the_hash_columns(c01):
    v = view(c01)
    assert rp.hash_changes(v) == {} and "Hash now" in rp.files(v)
    e = v.evidence[0]
    with open(e.stored_path, "ab") as f:                 # someone edits the case copy
        f.write(b"\n")
    changed = rp.hash_changes(v)
    assert list(changed) == [e.evidence_id] and changed[e.evidence_id] != e.sha256
    assert "Hash changed" in rp.files(v) and "1 file changed or missing" in rp.integrity_summary(v)
