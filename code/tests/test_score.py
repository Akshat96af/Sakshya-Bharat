"""The scoreboard: a case that matches its truth scores every item, and each kind of wrong answer is counted as a
miss in its own measure (a scorer that passes everything would prove nothing)."""

import copy
import json
import shutil
from pathlib import Path

import pytest

from sakshya_trail import pipeline, score
from sakshya_trail.contracts import TruthFile

CODE = Path(__file__).resolve().parents[1]
CASES, TRUTHS = CODE / "data" / "extra_reference" / "cases", CODE / "data" / "extra_reference" / "truth"
C01_TRUTH = json.loads((TRUTHS / "C01.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def c01(tmp_path_factory):
    store, _ = pipeline.run_folder(CASES / "C01", tmp_path_factory.mktemp("runs"))
    pipeline.confirm_proposed_seeds(store, score.STAND_IN)
    pipeline.recompute(store)
    yield store
    store.close()


def truth_file(tmp_path, change=None, base=C01_TRUTH):
    data = copy.deepcopy(base)
    if change:
        change(data)
    path = tmp_path / "truth.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def missed(result):
    return {m.name: m.misses for m in result.measures if m.right != m.total}


def test_c01_scores_every_item_of_its_truth(c01, tmp_path):
    truth = TruthFile.model_validate(C01_TRUTH)
    r = score.case("C01", truth_file(tmp_path), c01)
    assert missed(r) == {}
    assert r.get("file kinds").total == len(truth.file_kinds)
    assert r.get("truth transfers found (recall)").total == len(truth.transfers)
    assert r.get("statement rows: class").total == len(truth.row_classes)
    assert r.get("parties: class and layer").total == len(truth.party_classes)
    assert r.get("holds, sequence rule (to Rs 1)").total == len(truth.splits.sequence.holds)
    assert r.get("shares, pro-rata rule (to Rs 1)").total == len(truth.splits.pro_rata.shares)
    assert r.get("planted problems caught").total == 1
    assert r.get("sources of payments and checks that resolve to the file (sha256)").total > 0


def _hold(t, rule, i, by):
    t["splits"][rule]["holds"][i]["hold_paise"] += by


def _transfer_amount(t):
    t["transfers"][1]["amount_paise"] += 100_00


def _decoy(t):
    t["planted"].append({"id": "D1", "kind": "decoy", "file": "trail_report/31511260000101.xlsx",
                         "expect_check": "DISPUTED_VS_COMPUTED", "is_decoy": True})


WRONG = {
    "file kinds": lambda t: t["file_kinds"][0].update(kind="other"),
    "statement rows: class": lambda t: t["row_classes"][0].update({"class": "unrelated"}),
    "parties: class and layer": lambda t: t["party_classes"][2].update(layer=7),
    "victim payments proposed": lambda t: t["victims"][0].update(seed_utrs=["435199999999"]),
    "holds, sequence rule (to Rs 1)": lambda t: _hold(t, "sequence", 1, 101),
    "holds, pro-rata rule (to Rs 1)": lambda t: t["splits"]["pro_rata"]["holds"][2].update(hold_kind="exact"),
    "shares, sequence rule (to Rs 1)": lambda t: t["splits"]["sequence"]["shares"][0].update(total_paise=1),
    "shares, pro-rata rule (to Rs 1)": lambda t: t["splits"]["pro_rata"]["shares"][1].update(victim_id="V9"),
    "next-bank notices, sequence rule (up to, to Rs 1)": lambda t: t["next_notices"][0].update(ceiling_paise=300000),
    "where to act first, sequence rule (whole order)": lambda t: t["action_order"].reverse(),
    "planted problems caught": lambda t: t["planted"][0].update(expect_check="OVERDRAFT"),
    "decoys left alone (no false alarm)": _decoy,
}


@pytest.mark.parametrize("measure", list(WRONG))
def test_a_wrong_answer_is_counted_as_a_miss_in_its_measure(c01, tmp_path, measure):
    r = score.case("C01", truth_file(tmp_path, WRONG[measure]), c01)
    assert measure in missed(r), missed(r)
    assert all(m.misses for m in r.measures if m.right != m.total)     # every miss says what was wrong


def test_a_wrong_transfer_lowers_both_precision_and_recall(c01, tmp_path):
    r = score.case("C01", truth_file(tmp_path, _transfer_amount), c01)
    assert r.get("truth transfers found (recall)").right == len(C01_TRUTH["transfers"]) - 1
    assert r.get("transfers found that are in the truth (precision)").right == len(C01_TRUTH["transfers"]) - 1


@pytest.fixture
def c01_own(tmp_path):
    """C01 run in this test's own folder, for tests that change what the tool found."""
    store, _ = pipeline.run_folder(CASES / "C01", tmp_path / "runs")
    pipeline.confirm_proposed_seeds(store, score.STAND_IN)
    pipeline.recompute(store)
    yield store
    store.close()


def _swap_victims(t):
    a, b = t["victims"][0], t["victims"][1]
    a["seed_utrs"], b["seed_utrs"] = b["seed_utrs"], a["seed_utrs"]


def test_a_victim_payment_found_for_the_wrong_victim_is_a_miss(c01, tmp_path):
    r = score.case("C01", truth_file(tmp_path, _swap_victims), c01)
    m = r.get("victim payments proposed")
    assert (m.right, m.total) == (0, 2) and len(m.misses) == 2


def test_a_wrong_notice_under_the_pro_rata_rule_is_a_miss_there(c01_own, tmp_path):
    db = c01_own
    n = db.all("next_notices", group="pro_rata")[0]
    db.replace("next_notices", [(n.entity_id, n.model_copy(update={"ceiling_paise": n.ceiling_paise // 10}))],
               group="pro_rata")
    r = score.case("C01", truth_file(tmp_path), db)
    assert "next-bank notices, pro-rata rule (up to, to Rs 1)" in missed(r)
    assert "next-bank notices, sequence rule (up to, to Rs 1)" not in missed(r)


def test_a_transfer_listed_twice_in_the_truth_must_be_found_twice(c01, tmp_path):
    r = score.case("C01", truth_file(tmp_path, lambda t: t["transfers"].append(dict(t["transfers"][0]))), c01)
    m = r.get("truth transfers found (recall)")
    assert (m.right, m.total) == (len(C01_TRUTH["transfers"]), len(C01_TRUTH["transfers"]) + 1)


def test_a_truth_row_printed_on_two_pages_is_never_scored_against_one_of_them_silently(c01_own, tmp_path):
    db = c01_own
    rc = C01_TRUTH["row_classes"][0]
    o = next(x for x in db.all("observations") if x.kind.value == "statement" and x.source.row == rc["row"]
             and x.source.file.replace("\\", "/").endswith(rc["file"]))
    twin = o.model_copy(update={"obs_id": o.obs_id + "_p2", "source": o.source.model_copy(update={"page": 2})})
    db.put("observations", twin.obs_id, twin)
    r = score.case("C01", truth_file(tmp_path), db)
    assert any("page" in x for x in missed(r).get("statement rows: class", []))


def test_holds_and_shares_count_as_right_within_one_rupee(c01, tmp_path):
    r = score.case("C01", truth_file(tmp_path, lambda t: _hold(t, "sequence", 1, 100)), c01)
    assert "holds, sequence rule (to Rs 1)" not in missed(r)
    r = score.case("C01", truth_file(tmp_path, lambda t: _hold(t, "sequence", 1, -101)), c01)
    assert "holds, sequence rule (to Rs 1)" in missed(r)


def test_a_case_file_changed_after_reading_does_not_resolve(tmp_path):
    store, _ = pipeline.run_folder(CASES / "C01", tmp_path / "runs")
    try:
        ev = next(e for e in store.all("evidence") if e.file.endswith("M1_axis.csv"))
        Path(ev.stored_path).write_bytes(Path(ev.stored_path).read_bytes() + b"\n")
        r = score.case("C01", truth_file(tmp_path), store)
    finally:
        store.close()
    m = r.get("sources of payments and checks that resolve to the file (sha256)")
    assert 0 < m.total - m.right < m.total
    assert all("M1_axis.csv" in why for why in m.misses)


def test_an_sop_illustration_counts_as_reproduced_only_when_every_hold_and_share_is_right(tmp_path):
    name = "SOP Annexure V Ill. 1 reproduced (both rules)"
    r = score.run_case(CASES / "SOP_ILL1", TRUTHS / "SOP_ILL1.json")
    assert (r.get(name).right, r.get(name).total) == (1, 1)
    base = json.loads((TRUTHS / "SOP_ILL1.json").read_text(encoding="utf-8"))
    wrong = truth_file(tmp_path, lambda t: t["splits"]["pro_rata"]["shares"][2].update(total_paise=1_000_00), base)
    r = score.run_case(CASES / "SOP_ILL1", wrong)
    assert (r.get(name).right, r.get(name).total) == (0, 1)


@pytest.mark.parametrize("truth, got, ok", [
    ("acct:0101", "XXXXXXX0101", True), ("acct:0101", "XXXXXXX0102", False), ("acct:0101", None, False),
    ("Geeta.1@OKICICI", "geeta.1@okicici", True), (None, None, True), (None, "x@y", False),
    (2000000, 2000000, True), (2000000, 200000, False),
])
def test_screenshot_values_are_compared_as_printed(truth, got, ok):
    assert score._field_ok(truth, got) is ok


def _result(case_id, right, total):
    return score.CaseResult(case_id, 1.0, [score.Measure("file kinds", right, total, [] if right == total else ["x"])])


def test_the_report_keeps_development_and_held_out_cases_apart():
    js, md = score.report([_result("C01", 4, 4)], [_result("H01", 1, 3)], commit="abc1234")
    data = json.loads(js)
    assert [r["case_id"] for r in data["dev"]] == ["C01"] and [r["case_id"] for r in data["heldout"]] == ["H01"]
    dev, held = md.split("## Held-out cases (blind)")
    assert "| Development cases (not blind) | C01 | All |" in dev and "| file kinds | 4/4 | 4/4 |" in dev
    assert "H01" not in dev and "| Held-out cases (blind) | H01 | All |" in held
    assert "| file kinds | 1/3 | 1/3 |" in held
    assert "%" not in md                                          # counts with denominators, no targets


def test_the_report_says_when_no_held_out_case_was_run():
    _, md = score.report([_result("C01", 4, 4)], commit="abc1234")
    assert "Not run here: no held-out case" in md


def test_the_scoreboard_writes_results_the_explain_page_can_read(tmp_path, monkeypatch):
    monkeypatch.setattr(score, "EVAL", tmp_path)
    assert score.main(["--case", "SOP_ILL2", "--write"]) == 0
    data = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert [r["case_id"] for r in data["dev"]] == ["SOP_ILL2"] and data["heldout"] == []
    table = [x for x in (tmp_path / "results.md").read_text(encoding="utf-8").splitlines() if x.startswith("|")]
    assert table[0].startswith("| Development cases (not blind) | SOP_ILL2 |") and len(table) > 10


def test_c02_matches_its_hand_worked_truth_with_its_scan_read_as_printed(tmp_path, monkeypatch):
    """C02 without its pictures (reading them needs the OCR engine; the scoreboard measures that) and with an OCR
    engine that reads the scanned statement as printed: every other item of the hand-worked truth is found."""
    from data import pdfmake as pm
    from data.build_handmade_cases import c02_pages
    from sakshya_trail import claims
    from tests.test_pdf_reading import PageOcr

    monkeypatch.setattr(claims, "CACHE_DIR", tmp_path / "ocr_cache")
    monkeypatch.setattr(claims, "tesseract_ready", lambda: "Tesseract is not installed")
    monkeypatch.setattr(claims, "paddle_ready", lambda: None)
    monkeypatch.setattr(claims, "engine_label", lambda engine: f"{engine} test-version")
    claims.set_worker(PageOcr(pm.ocr_words(c02_pages()["M2"][0])))
    folder = tmp_path / "C02"
    shutil.copytree(CASES / "C02", folder, ignore=shutil.ignore_patterns("screenshots"))
    base = json.loads((TRUTHS / "C02.json").read_text(encoding="utf-8"))

    def no_pictures(t):
        for key in ("file_kinds", "planted"):
            t[key] = [x for x in t[key] if not x["file"].startswith("screenshots/")]
        t["fields"] = []

    try:
        r = score.run_case(folder, truth_file(tmp_path, no_pictures, base))
    finally:
        claims.set_worker(None)
    assert missed(r) == {}
    assert r.get("statement rows: class").total == 9 and r.get("decoys left alone (no false alarm)").total == 1
    assert r.notes and "interest" in r.notes[0]
