"""Case 5_holds_and_links (data/build_holds_case.py): the one small case that carries what the four demo cases lack.

It must rebuild byte for byte, keep its own FIR and acknowledgement numbers while sharing exactly one full account
number with 1_simple, read through the pipeline with the holds and shares its truth file states, give hold rows
that put each account in its intended situation (over, under, equal, above the ceiling), and read every value its
pictures are relied on for (UTR, amount, payer) correctly and without a low-confidence flag.

Run: pytest -q tests/test_case5_holds_and_links.py
"""

import json
from pathlib import Path

import pytest

from data import build_holds_case as b
from sakshya_trail import pipeline
from sakshya_trail.contracts import CaseMeta, ReportRowKind, Severity, TruthFile

DATA = Path(__file__).resolve().parents[1] / "data"
CASES, TRUTH = DATA / "cases", DATA / "truth"
CASE = CASES / b.CASE_ID
TRUTH_FILES = [f"{b.CASE_ID}.json", f"{b.CASE_ID}.sources.json", f"{b.CASE_ID}.expected_checks.json",
               f"screens/{b.CASE_ID}.json"]
DEMO = ["1_simple", "2_mistakes_in_xl", "3_distorted_image", "4_messy_files"]


def _truth(name=f"{b.CASE_ID}.json"):
    return json.loads((TRUTH / name).read_text(encoding="utf-8"))


def _files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_the_builder_rebuilds_the_committed_case_byte_for_byte(tmp_path):
    for k in ("one", "two"):
        b.build(tmp_path / k / "cases", tmp_path / k / "truth")
    one, two = _files(tmp_path / "one"), _files(tmp_path / "two")
    assert one == two, "two builds differ"
    assert _files(tmp_path / "one" / "cases" / b.CASE_ID) == _files(CASE), "the committed case differs from a build"
    for name in TRUTH_FILES:      # truth files are text to git: a Windows checkout may give them CRLF line ends
        built, kept = ((p / name).read_bytes().replace(b"\r\n", b"\n") for p in (tmp_path / "one" / "truth", TRUTH))
        assert built == kept, name


def test_its_own_fir_and_acknowledgements_and_one_account_shared_with_case_1():
    meta = CaseMeta.model_validate_json((CASE / "case_meta.json").read_text(encoding="utf-8"))
    others = [CaseMeta.model_validate_json((CASES / c / "case_meta.json").read_text(encoding="utf-8")) for c in DEMO]
    assert meta.fir_no not in {m.fir_no for m in others}
    assert not set(meta.ncrp_ack_nos) & {a for m in others for a in m.ncrp_ack_nos}
    assert sorted(meta.ncrp_ack_nos) == sorted(p.stem for p in (CASE / "trail_report").iterdir())
    assert sorted(meta.ncrp_ack_nos) == sorted(p.stem for p in (CASE / "complaints").iterdir())
    mine = {p["account_or_upi"] for p in _truth()["party_classes"]}
    case1 = {p["account_or_upi"] for p in _truth("1_simple.json")["party_classes"] if p["class"] == "mule"}
    assert mine & case1 == {b.H["s"]}, "exactly one mule account, S, is also in 1_simple"


def test_the_truth_files_are_valid_and_state_the_expected_checks():
    truth = TruthFile.model_validate(_truth())
    files = {p.relative_to(CASE).as_posix() for p in CASE.rglob("*") if p.is_file() and p.name != "case_meta.json"}
    assert {f.file for f in truth.file_kinds} == files
    assert set(_truth(f"{b.CASE_ID}.sources.json")["files"]) == files
    ex = _truth(f"{b.CASE_ID}.expected_checks.json")
    holds = {h["label"]: h for h in ex["report_holds"]}
    assert {k: (h["situation"], h["bank_holds_paise"], h["victim_money_paise"], h["difference_paise"])
            for k, h in holds.items()} == {"A": ("over", 4_500_000, 800_000, 3_700_000),
                                           "B": ("under", 800_000, 1_200_000, -400_000),
                                           "S": ("equal", 1_450_000, 1_450_000, 0),
                                           "C": ("above_ceiling", 1_100_000, 900_000, 200_000)}
    assert not holds["C"]["statement"] and all(holds[k]["statement"] for k in "ABS")
    for h in holds.values():
        assert sum(r["amount_paise"] for r in h["hold_rows"]) == h["bank_holds_paise"]
    checks = ex["expected_checks"]
    hold = {c["account"]: (c["situation"], c["amount_paise"]) for c in checks["WP1_hold_check"]}
    assert hold == {b.H["a"]: ("over", 3_700_000), b.H["b"]: ("under", 400_000),
                    b.H["c"]: ("above_ceiling", 200_000)}
    assert checks["WP1_no_check_on"] == [b.H["s"]]
    assert [(c["file"], c["expected"]) for c in checks["WP2_editing_signs"]] == [
        ("screenshots/V2_receipt_edited.png", "possible")]
    assert {(c["file"], c["values"]) for c in checks["WP3_reused_picture"]} == {
        ("screenshots/V1_receipt_resent.jpg", "same"), ("screenshots/V2_receipt_edited.png", "differs")}
    assert {(c["file"], c["differs"]) for c in checks["WP4_utr_claimed_twice"]} == {
        ("screenshots/V2_receipt_edited.png", "amount"), ("screenshots/V2_sms.png", "payer")}
    assert [(c["code"], c["value"], c["other_cases"]) for c in checks["WP5_cross_case"]] == [
        ("ACCOUNT_IN_OTHER_CASE", b.H["s"], DEMO)]
    codes = {c["code"] for k, v in checks.items() if isinstance(v, list) for c in v if isinstance(c, dict)}
    assert codes == {"REPORT_HOLD_DIFFERS", "PICTURE_EDIT_SIGNS", "PICTURE_REUSED", "UTR_CLAIMED_TWICE",
                     "ACCOUNT_IN_OTHER_CASE"}


@pytest.fixture(scope="module")
def read_case(tmp_path_factory):
    """The case read by the pipeline, its proposed victim payments confirmed (as the officer does at Approve)."""
    store, _ = pipeline.run_folder(CASE, tmp_path_factory.mktemp("runs"))
    pipeline.confirm_proposed_seeds(store, "Inspector Test Officer")
    res = pipeline.recompute(store)
    yield store, res
    store.close()


def test_the_pipeline_gives_the_holds_and_shares_of_the_truth_file(read_case):
    _, res = read_case
    truth = _truth()
    for rule, want in truth["splits"].items():
        got = {(a.entity_id, a.hold_paise, a.hold_kind.value) for a in res.splits[rule] if a.hold_paise}
        assert got == {(h["account_or_upi"], h["hold_paise"], h["hold_kind"]) for h in want["holds"]}, rule
        assert {(s.victim_id, s.total_paise) for s in res.shares[rule]} == {
            (s["victim_id"], s["total_paise"]) for s in want["shares"]}, rule
        assert {(n.entity_id, n.ceiling_paise) for n in res.notices[rule]} == {
            (n["account_or_upi"], n["ceiling_paise"]) for n in truth["next_notices"]}, rule
    assert not [k for k in res.checks if k.severity == Severity.serious]


def test_each_hold_row_is_read_where_the_truth_file_says(read_case):
    store, _ = read_case
    seen = {(o.source.file, o.source.row, o.claim_payer_acct, o.amount_paise) for o in store.all("observations")
            if o.report_row_kind == ReportRowKind.transaction_put_on_hold}
    want = {(r["file"], r["row"], h["account"], r["amount_paise"])
            for h in _truth(f"{b.CASE_ID}.expected_checks.json")["report_holds"] for r in h["hold_rows"]}
    assert seen == want


def test_every_relied_on_picture_value_reads_right_and_sure(read_case):
    store, _ = read_case
    truth = {f["file"]: f for f in _truth()["fields"]}
    read = {o.source.file: o for o in store.all("observations") if o.source.file.startswith("screenshots/")}
    assert set(read) == set(truth)
    for file, t in truth.items():
        o = read[file]
        assert (o.utr, o.amount_paise) == (t["utr"], t["amount_paise"]), file
        assert o.claim_payer_acct and o.claim_payer_acct[-4:] == t["payer"].removeprefix("acct:"), file
    unsure = [k.message for k in store.all("checks") if k.code.value == "OCR_LOW_CONFIDENCE"]
    assert unsure == []
    mismatch = [k for k in store.all("checks") if k.code.value == "CLAIM_MISMATCH"]
    assert [k.sources[0].file for k in mismatch] == ["screenshots/V2_receipt_edited.png"]


def test_the_editing_signs_today_fall_on_the_edited_receipt_only():
    """Measured with authentic.signs as it stands (23 Dec): the near-white patch over the edited amount gives a sign;
    the receipt, its JPEG re-send and the SMS give none. The truth file still marks the edit "possible"."""
    from sakshya_trail import authentic, ocr
    found = {}
    for p in sorted((CASE / "screenshots").iterdir()):
        data = p.read_bytes()
        res = ocr.read_image(data)
        res = getattr(res, "result", res)
        found[p.name] = {s.rule for s in authentic.signs(data, res.words, ocr.analyse(res)["fields"])}
    assert found.pop("V2_receipt_edited.png"), "the edited receipt shows a sign of editing"
    assert found == {"V1_receipt.png": set(), "V1_receipt_resent.jpg": set(), "V2_sms.png": set()}
