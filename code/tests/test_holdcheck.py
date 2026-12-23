"""holdcheck.py (brief WP1): the bank's own holds, from the trail report's "Transaction put on hold" rows, against the
victim money the split leaves in each account. More than Rs 1 apart gives REPORT_HOLD_DIFFERS (warn): the bank holds
more (the rest is the holder's own or other money), less (victim money not held: the s.106 notice), or, for an account
with no statement, more than the ceiling. The check only flags: no money figure changes. An approved account the bank
holds too much in gets a hold_release_request paper: release the excess, keep the victim money, with the working.

Pure cases use small stand-ins for the rows, accounts and splits; case 5_holds_and_links is the real case (its
expected checks file says what must be raised).

Run: pytest -q tests/test_holdcheck.py
"""

import html
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from sakshya_trail import approve, drafts, holdcheck, pipeline, review, score
from sakshya_trail.contracts import (
    CheckCode,
    CheckStage,
    HoldKind,
    PaperType,
    ReportRowKind,
    Severity,
    Source,
)

DATA = Path(__file__).resolve().parents[1] / "data"
CASE_ID = "5_holds_and_links"
CASE, TRUTH = DATA / "cases" / CASE_ID, DATA / "truth" / f"{CASE_ID}.json"
EXPECTED = json.loads((DATA / "truth" / f"{CASE_ID}.expected_checks.json").read_text(encoding="utf-8"))
BY = "Inspector Test Officer"
A, B, S, C = "999200000701", "999200000702", "999200000603", "999200000703"
SHA = "a" * 64


# ---------------------------------------------------------------- small stand-ins

def hold_row(acct, paise, row=5, file="trail_report/31511260000599.xlsx", kind=ReportRowKind.transaction_put_on_hold):
    return SimpleNamespace(obs_id=f"E09:s2:r{row}", report_row_kind=kind, claim_payer_acct=acct, claim_payer_upi=None,
                           amount_paise=paise, fields_conf={},
                           source=Source(evidence_id="E09", file=file, sha256=SHA, sheet="Action Taken by Bank",
                                         row=row))


def account(acct, bank="Test Bank"):
    return SimpleNamespace(entity_id=acct, accounts=[acct], upi_ids=[], bank=bank)


def split(acct, paise, kind="exact"):
    return SimpleNamespace(entity_id=acct, hold_paise=paise, hold_kind=HoldKind(kind), sources=[], working=[])


def one(rows, entities, splits):
    holds = holdcheck.compare(rows, entities, splits)
    assert len(holds) == 1
    return holds[0], holdcheck.checks(holds, "T", 3)


def test_the_same_amount_gives_no_check_and_within_rs_1_counts_as_the_same():
    for bank_paise in (1_450_000, 1_450_050, 1_449_900):
        h, ks = one([hold_row(S, bank_paise)], [account(S)], [split(S, 1_450_000)])
        assert (h.situation, ks) == ("equal", [])


def test_the_bank_holding_more_says_how_much_above_the_victim_money_is_frozen_with_the_rows():
    rows = [hold_row(A, 2_800_000, row=6, file="trail_report/31511260000503.xlsx"),
            hold_row(A, 1_700_000, row=5, file="trail_report/31511260000504.xlsx")]
    h, ks = one(rows, [account(A, "Punjab National Bank")], [split(A, 800_000)])
    assert (h.situation, h.bank_holds_paise, h.victim_paise, h.difference_paise) == ("over", 4_500_000, 800_000,
                                                                                      3_700_000)
    [k] = ks
    assert (k.code, k.severity, k.stage) == (CheckCode.REPORT_HOLD_DIFFERS, Severity.warn, CheckStage.split)
    assert "Rs 37,000 above the victim money is frozen (bank holds Rs 45,000, victim money Rs 8,000)" in k.message
    assert "holder's own or other money" in k.message
    assert "31511260000503.xlsx row 6" in k.message and "31511260000504.xlsx row 5" in k.message
    assert {(s.file, s.row) for s in k.sources} == {(r.source.file, r.source.row) for r in rows}
    assert k.obs_ids == [r.obs_id for r in rows] and k.entity_ids == [A]
    assert (k.observed["situation"], k.observed["difference_paise"], k.expected["victim_money_paise"]) == (
        "over", 3_700_000, 800_000)


def test_the_bank_holding_less_says_victim_money_is_not_held_and_points_to_the_s106_notice():
    h, [k] = one([hold_row(B, 800_000)], [account(B)], [split(B, 1_200_000)])
    assert (h.situation, h.difference_paise) == ("under", -400_000)
    assert "Rs 4,000 of victim money is not held (bank holds Rs 8,000, victim money Rs 12,000)" in k.message
    assert "s.106" in k.what_to_do


def test_an_account_with_no_statement_is_flagged_only_above_the_ceiling():
    h, [k] = one([hold_row(C, 1_100_000)], [account(C)], [split(C, 900_000, "ceiling")])
    assert (h.situation, h.difference_paise) == ("above_ceiling", 200_000)
    assert "no statement: the bank holds Rs 11,000, above the ceiling of Rs 9,000 by Rs 2,000" in k.message
    h, ks = one([hold_row(C, 500_000)], [account(C)], [split(C, 900_000, "ceiling")])
    assert (h.situation, ks) == ("within_ceiling", [])


def test_a_hold_row_for_an_account_not_in_the_trail_is_named_never_compared():
    for entities, splits in (([], []), ([account("999200000999")], [])):     # no account; an account with no split
        h, [k] = one([hold_row("999200000999", 600_000, row=7)], entities, splits)
        assert (h.situation, h.victim_paise, h.difference_paise) == ("not_in_trail", None, None)
        assert k.severity == Severity.warn and "999200000999" in k.message and "Rs 6,000" in k.message
        assert "no victim money is traced" in k.message and [s.row for s in k.sources] == [7]


def test_a_hold_row_with_no_amount_is_flagged_and_not_compared():
    h, [k] = one([hold_row(A, None)], [account(A)], [split(A, 800_000)])
    assert (h.situation, h.bank_holds_paise) == ("no_amount", None)
    assert "prints no amount" in k.message


def test_rows_that_are_not_holds_are_left_out_and_accounts_match_by_digits():
    rows = [hold_row(A, 900_000, kind=ReportRowKind.money_transfer_to), hold_row(" 9992-0000-0701 ", 800_000)]
    h, ks = one(rows, [account(A)], [split(A, 800_000)])
    assert (h.entity_id, h.situation, ks) == (A, "equal", [])
    assert holdcheck.compare([], [account(A)], [split(A, 800_000)]) == []


# ---------------------------------------------------------------- case 5, read for real

@pytest.fixture(scope="module")
def case5(tmp_path_factory):
    """Case 5 read by the pipeline, its proposed victim payments confirmed (as the officer does at Approve)."""
    store, _ = pipeline.run_folder(CASE, tmp_path_factory.mktemp("runs"))
    pipeline.confirm_proposed_seeds(store, BY)
    res = pipeline.recompute(store)
    yield store, res
    store.close()


def _hold_checks(checks):
    return {k.entity_ids[0]: k for k in checks if k.code == CheckCode.REPORT_HOLD_DIFFERS}


def test_case5_raises_the_hold_checks_its_expected_checks_file_names(case5):
    store, res = case5
    got = _hold_checks(res.checks)
    want = {c["account"]: c for c in EXPECTED["expected_checks"]["WP1_hold_check"]}
    assert set(got) == set(want)
    for acct, c in want.items():
        k = got[acct]
        assert (k.severity.value, k.observed["situation"], abs(k.observed["difference_paise"])) == (
            c["severity"], c["situation"], c["amount_paise"]), acct
        assert c["says"].split(";")[0] in k.message, acct
        assert sorted({s.file for s in k.sources}) == c["files"], acct
    assert not set(got) & set(EXPECTED["expected_checks"]["WP1_no_check_on"])
    assert {k.check_id for k in store.all("checks", group="holdcheck")} == {k.check_id for k in got.values()}
    rows = {(r["file"], r["row"]) for h in EXPECTED["report_holds"] for r in h["hold_rows"] if h["label"] != "S"}
    assert {(s.file, s.row) for k in got.values() for s in k.sources} == rows


def test_case5_bank_holds_are_as_the_truth_states(case5):
    store, _ = case5
    holds = {h.entity_id: h for h in holdcheck.for_case(store)}
    for t in EXPECTED["report_holds"]:
        h = holds[t["account"]]
        assert (h.bank_holds_paise, h.victim_paise, h.hold_kind, h.difference_paise, h.situation) == (
            t["bank_holds_paise"], t["victim_money_paise"], t["hold_kind"], t["difference_paise"], t["situation"])


def test_the_hold_check_changes_no_money_figure(case5, monkeypatch):
    store, res = case5
    monkeypatch.setattr(holdcheck, "run", lambda *a, **k: [])
    without = pipeline.recompute(store)
    for rule in ("sequence", "pro_rata"):
        for name in ("splits", "shares", "notices"):
            assert [x.model_dump() for x in getattr(res, name)[rule]] == [
                x.model_dump() for x in getattr(without, name)[rule]], (rule, name)
    monkeypatch.undo()
    again = pipeline.recompute(store)                      # the checks come back with the check run again
    assert set(_hold_checks(again.checks)) == {A, B, C}


def test_the_scoreboard_counts_the_bank_holds_of_case5(case5):
    store, _ = case5
    m = score.case(CASE_ID, TRUTH, store).get("bank holds against the victim money (hold check)")
    assert m is not None and (m.right, m.total) == (4, 4), m.misses


def test_the_scoreboard_misses_a_hold_check_that_is_not_raised(case5, monkeypatch):
    store, _ = case5
    real = store.all

    def without_b(table, group=None):
        rows = real(table, group=group) if group is not None else real(table)
        return [k for k in rows if not (table == "checks" and B in getattr(k, "entity_ids", []))]
    monkeypatch.setattr(store, "all", without_b)
    m = score.case(CASE_ID, TRUTH, store).get("bank holds against the victim money (hold check)")
    assert (m.right, m.total) == (3, 4) and B in m.misses[0]


# ---------------------------------------------------------------- the release paper and the website

def text(p) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", p.html)))


@pytest.fixture
def worked5(tmp_path):
    store, _ = pipeline.run_folder(CASE, tmp_path)
    review.confirm_statements(store, BY)
    pipeline.confirm_proposed_seeds(store, BY)
    pipeline.recompute(store)
    yield store
    store.close()


def test_the_release_request_is_drafted_only_for_approved_accounts_the_bank_holds_too_much_in(worked5):
    store = worked5
    assert not [p for p in drafts.compose(store) if p.paper_type == PaperType.hold_release_request]
    approve.approve_hold(store, None, B, BY)                 # under-held: no release
    approve.approve_hold(store, None, S, BY)                 # equal: no release
    assert not [p for p in drafts.compose(store) if p.paper_type == PaperType.hold_release_request]
    approve.approve_hold(store, None, A, BY)
    approve.approve_hold(store, None, C, BY)
    papers = drafts.compose(store)
    release = [p for p in papers if p.paper_type == PaperType.hold_release_request]
    assert [(p.from_approved, p.filled["release"], p.filled["keep"]) for p in release] == [
        ([f"sequence:{A}"], "Rs 37,000.00", "Rs 8,000.00"), ([f"sequence:{C}"], "Rs 2,000.00", "Rs 9,000.00")]
    kinds = [p.paper_type for p in papers]
    assert kinds.index(PaperType.hold_release_request) < kinds.index(PaperType.seizure_report_magistrate)
    words = text(release[0])
    assert "Punjab National Bank" in words and A in words
    assert "release Rs 37,000.00" in words and "keep Rs 8,000.00" in words and "Rs 45,000.00" in words
    ev = {e.file: e.evidence_id for e in store.all("evidence")}
    for r in EXPECTED["report_holds"][0]["hold_rows"]:                 # A's two hold rows, each with its place
        assert f"{ev[r['file']]} row {r['row']} (sheet {r['sheet']})" in words
    assert all(line.split(" (")[0][:40] in words for line in drafts._Case(store, None).working(A)[:2])
    assert "[verify]" in words
    with_ceiling = text(release[1])
    assert "no statement" in with_ceiling and "at most Rs 9,000.00" in with_ceiling


def test_the_release_request_opens_in_word(worked5):
    from sakshya_trail.drafts import word
    if not word.available():
        pytest.skip("python-docx is not installed (an extra)")
    approve.approve_hold(worked5, None, A, BY)
    [p] = [p for p in drafts.compose(worked5) if p.paper_type == PaperType.hold_release_request]
    assert word.docx(p.html)[:2] == b"PK"


def test_the_split_and_approve_steps_show_the_bank_hold_line_per_account(worked5):
    from app import case as cs
    from web import server as web
    store = worked5
    v = cs.load(store, store.get("case_meta", CASE_ID))
    lines = {h["entity_id"]: h["bank_hold"] for h in web.approve_body(v)["holds"]}
    assert lines[A]["text"] == "Bank holds ₹45,000 · Victim money ₹8,000 · Above it ₹37,000"
    assert lines[B]["text"] == "Bank holds ₹8,000 · Victim money ₹12,000 · Not held ₹4,000"
    assert lines[S]["text"] == "Bank holds ₹14,500 · Victim money ₹14,500 · The same"
    assert lines[C]["text"] == "Bank holds ₹11,000 · Victim money at most ₹9,000 · Above it ₹2,000"
    assert lines[A]["tone"] == "warn" and lines[S]["tone"] == "quiet" and lines[A]["sources"]
    rows = {r["full"]: r.get("bank_hold") for rule in web.split_body(v)["rules"] for r in rule["rows"]}
    assert rows[A]["text"] == lines[A]["text"] and rows[C]["text"] == lines[C]["text"]
