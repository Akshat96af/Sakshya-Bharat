"""Case 6_deep_layers (data/build_deep_layers_case.py): four layers of mule accounts, a loop, a refund and two exits.

The case waits in data/incoming/6_deep_layers/ with no case_meta.json (the website's "Open a new case" writes one);
what the officer types is kept in data/truth/6_deep_layers.case_meta.json. The tests copy the folder and that meta
into a temporary cases folder and run the pipeline on it, as the website will.

It must rebuild byte for byte, keep its own FIR, acknowledgement numbers and accounts, draw 10 boxes (3 victims,
5 mule accounts, 2 exits), give the holds, the per-victim composition and the shares worked by hand under both rules,
and raise the checks planted in it (TIME_GAP, REPORT_ROW_NO_STATEMENT, CLAIM_NOT_FOUND for the near-miss UTR).

Run: pytest -q tests/test_case6_deep_layers.py
"""

import json
import shutil
from pathlib import Path

import pytest

from data import build_deep_layers_case as b
from sakshya_trail import pipeline
from sakshya_trail.contracts import CaseMeta, Category, PartyClass, Severity, TruthFile

DATA = Path(__file__).resolve().parents[1] / "data"
CASES, TRUTH, INCOMING = DATA / "cases", DATA / "truth", DATA / "incoming"
CASE = INCOMING / b.CASE_ID
TRUTH_FILES = [f"{b.CASE_ID}.json", f"{b.CASE_ID}.sources.json", f"{b.CASE_ID}.expected_checks.json",
               f"{b.CASE_ID}.case_meta.json", f"screens/{b.CASE_ID}.json"]
OTHERS = ["1_simple", "2_mistakes_in_xl", "3_distorted_image", "4_messy_files", "5_holds_and_links"]


def _truth(name=f"{b.CASE_ID}.json"):
    return json.loads((TRUTH / name).read_text(encoding="utf-8"))


def _files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_the_builder_rebuilds_the_committed_case_byte_for_byte(tmp_path):
    for k in ("one", "two"):
        b.build(tmp_path / k / "incoming", tmp_path / k / "truth")
    one, two = _files(tmp_path / "one"), _files(tmp_path / "two")
    assert one == two, "two builds differ"
    assert _files(tmp_path / "one" / "incoming" / b.CASE_ID) == _files(CASE), "the committed case differs from a build"
    for name in TRUTH_FILES:      # truth files are text to git: a Windows checkout may give them CRLF line ends
        built, kept = ((p / name).read_bytes().replace(b"\r\n", b"\n") for p in (tmp_path / "one" / "truth", TRUTH))
        assert built == kept, name


def test_it_waits_in_incoming_with_its_meta_in_the_truth_folder():
    assert not (CASE / "case_meta.json").exists(), "the website writes case_meta.json, not the builder"
    assert not (CASES / b.CASE_ID).exists(), "the case is opened from data/incoming, not built into data/cases"
    assert sorted(p.name for p in CASE.iterdir()) == ["complaints", "screenshots", "statements", "trail_report"]
    meta = CaseMeta.model_validate(_truth(f"{b.CASE_ID}.case_meta.json"))
    assert (meta.case_id, meta.fir_no, meta.fir_year, str(meta.fir_date)) == (b.CASE_ID, "0308", 2026, "2026-12-18")
    assert meta.display_name == ("6th deep layers: four layers of mule accounts, a loop, a refund and two exits, "
                                 "FIR 0308/2026")
    assert meta.offence_sections == ["318(4) BNS", "66D IT Act"]
    assert sorted(meta.ncrp_ack_nos) == sorted(p.stem for p in (CASE / "trail_report").iterdir())
    assert sorted(meta.ncrp_ack_nos) == sorted(p.stem for p in (CASE / "complaints").iterdir())
    others = [CaseMeta.model_validate_json((CASES / c / "case_meta.json").read_text(encoding="utf-8"))
              for c in OTHERS]
    five = others[-1]
    assert (meta.police_station, meta.district, meta.state, meta.io_name, meta.io_rank) == (
        five.police_station, five.district, five.state, five.io_name, five.io_rank)
    assert meta.fir_no not in {m.fir_no for m in others}
    assert not set(meta.ncrp_ack_nos) & {a for m in others for a in m.ncrp_ack_nos}
    mine = {p["account_or_upi"] for p in _truth()["party_classes"]}
    theirs = {p["account_or_upi"] for c in OTHERS for p in _truth(f"{c}.json")["party_classes"]}
    assert not mine & theirs, "no account is shared with cases 1 to 5"


def test_the_truth_files_are_valid_and_state_the_expected_checks():
    truth = TruthFile.model_validate(_truth())
    files = {p.relative_to(CASE).as_posix() for p in CASE.rglob("*") if p.is_file()}
    assert {f.file for f in truth.file_kinds} == files
    assert set(_truth(f"{b.CASE_ID}.sources.json")["files"]) == files
    assert {p.expect_check.value for p in truth.planted} == {"TIME_GAP", "REPORT_ROW_NO_STATEMENT",
                                                              "CLAIM_NOT_FOUND"}
    ex = _truth(f"{b.CASE_ID}.expected_checks.json")
    assert ex["boxes"]["total"] == 10 < 12
    assert {c["code"] for c in ex["planted"]} == {p.expect_check.value for p in truth.planted}
    assert {c["code"] for c in ex["not_raised_by_engine"]} == {"LOOP_DETECTED", "PAID_BACK_TO_VICTIM",
                                                                "UTR_NEAR_MISS"}
    v1 = next(v for v in truth.victims if v.victim_id == "V1")
    assert (v1.loss_gross_paise, v1.loss_net_paise) == (4_500_000, 4_000_000), "V1 got Rs 5,000 back"


def test_the_hand_worked_numbers_add_up():
    """85,000 paid in = 5,000 paid back + 23,000 cashed out + the holds; each rule's shares are its exact holds."""
    holds = {k: r for k, (r, _) in b.HOLDS.items()}
    assert 85000 == 5000 + 6000 + 17000 + sum(holds.values())
    for rule, comp in b.COMPOSITION.items():
        assert {k: sum(v.values()) for k, v in comp.items()} == holds, rule
        exact = [comp[k] for k, (_, kind) in b.HOLDS.items() if kind == "exact"]
        assert {v: sum(c.get(v, 0) for c in exact) for v in ("V1", "V2", "V3")} == b.SHARES[rule], rule
    assert b.SHARES["sequence"] != b.SHARES["pro_rata"]


@pytest.fixture(scope="module")
def read_case(tmp_path_factory):
    """The case opened as the website will (folder + the officer's case_meta.json), read by the pipeline, its
    proposed victim payments confirmed (as the officer does at Approve)."""
    case = tmp_path_factory.mktemp("cases") / b.CASE_ID
    shutil.copytree(CASE, case)
    shutil.copy(TRUTH / f"{b.CASE_ID}.case_meta.json", case / "case_meta.json")
    store, _ = pipeline.run_folder(case, tmp_path_factory.mktemp("runs"))
    pipeline.confirm_proposed_seeds(store, "Inspector Test Officer")
    res = pipeline.recompute(store)
    yield store, res
    store.close()


def test_the_trail_draws_ten_boxes_in_four_mule_layers(read_case):
    store, _ = read_case
    ents = store.all("entities")
    assert len(ents) == 10
    by_class = {c: sorted(e.entity_id for e in ents if e.party_class == c) for c in PartyClass}
    assert by_class[PartyClass.victim] == [b.H["v1"], b.H["v2"], b.H["v3"]]
    assert by_class[PartyClass.cashout_point] == ["aeps:AEPS55021", "pos:TID81230045"]
    assert {e.entity_id: e.layer for e in ents if e.party_class == PartyClass.mule} == {
        b.H["m1"]: 1, b.H["m2"]: 2, b.H["m3"]: 2, b.H["m4"]: 3, b.H["m5"]: 4}


def test_the_pipeline_gives_the_holds_and_shares_worked_by_hand(read_case):
    _, res = read_case
    truth = _truth()
    names = {b.H[k]: k for k in b.HOLDS}
    for rule, want in truth["splits"].items():
        got = {(a.entity_id, a.hold_paise, a.hold_kind.value) for a in res.splits[rule] if a.hold_paise}
        assert got == {(h["account_or_upi"], h["hold_paise"], h["hold_kind"]) for h in want["holds"]}, rule
        comp = {names[a.entity_id]: {c.source: c.amount_paise for c in a.composition if c.source.startswith("V")}
                for a in res.splits[rule]}
        assert comp == {k: {v: x * 100 for v, x in c.items()} for k, c in b.COMPOSITION[rule].items()}, rule
        assert {(s.victim_id, s.total_paise) for s in res.shares[rule]} == {
            (s["victim_id"], s["total_paise"]) for s in want["shares"]}, rule
        assert {(n.entity_id, n.ceiling_paise) for n in res.notices[rule]} == {
            (n["account_or_upi"], n["ceiling_paise"]) for n in truth["next_notices"]}, rule
    assert not [k for k in res.checks if k.severity == Severity.serious]


def test_the_planted_checks_fire(read_case):
    store, res = read_case
    checks = [k for k in res.checks if k.severity != Severity.info]
    by_code = {}
    for k in checks:
        by_code.setdefault(k.code.value, []).append(k)
    gap = by_code["TIME_GAP"]
    assert [(k.transfer_ids, sorted(s.file for s in k.sources)) for k in gap] == [
        ([f"T{b.H['u45']}"], ["statements/M4_federal.csv", f"trail_report/{b.H['ack1']}.xlsx"])]
    none = by_code["REPORT_ROW_NO_STATEMENT"]
    assert [(k.entity_ids, [s.file for s in k.sources]) for k in none] == [
        ([b.H["m5"]], [f"trail_report/{b.H['ack1']}.xlsx"])]
    miss = by_code["CLAIM_NOT_FOUND"]
    assert [k.sources[0].file for k in miss] == ["screenshots/V2_sms.png"]
    assert b.NEAR_UTR in miss[0].message
    assert set(by_code) == {"TIME_GAP", "REPORT_ROW_NO_STATEMENT", "CLAIM_NOT_FOUND"}


def test_the_loop_and_the_refund_are_followed(read_case):
    """LOOP_DETECTED and PAID_BACK_TO_VICTIM are not raised by any module today; the money is still handled: the loop
    is a payment M4 -> M2 the split follows, and the refund is a paid-back row that leaves the case."""
    store, res = read_case
    pays = {t.utr: (t.from_entity, t.to_entity, t.amount_paise) for t in store.all("transfers") if t.utr}
    assert pays[b.H["u42"]] == (b.H["m4"], b.H["m2"], 400_000)
    assert pays[b.H["back"]] == (b.H["m1"], b.H["v1"], 500_000)
    back = [o for o in store.all("observations") if o.utr == b.H["back"] and o.statement_owner == b.H["m1"]]
    assert [o.category for o in back] == [Category.paid_back_to_victim]
    for rule in ("sequence", "pro_rata"):
        m1 = next(a for a in res.splits[rule] if a.entity_id == b.H["m1"])
        assert any("paid back" in line for line in m1.working), rule


def test_the_picture_values_read_right_or_stay_unread(read_case):
    store, _ = read_case
    truth = {f["file"]: f for f in _truth()["fields"]}
    read = {o.source.file: o for o in store.all("observations") if o.source.file.startswith("screenshots/")}
    assert set(read) == set(truth)
    for file, t in truth.items():
        o = read[file]
        assert (o.utr, o.amount_paise) == (t["utr"], t["amount_paise"]), file
        if o.claim_payer_acct:                   # the receipts' "SBI •••• 0505" reads as two pieces: left unread
            assert o.claim_payer_acct[-4:] == t["payer"].removeprefix("acct:"), file
    for file in ("screenshots/V1_receipt.png", "screenshots/V3_receipt.png"):
        assert read[file].ts.isoformat() == truth[file]["ts"], file
    assert [k for k in store.all("checks") if k.code.value in ("OCR_LOW_CONFIDENCE", "PICTURE_REUSED",
                                                               "PICTURE_EDIT_SIGNS", "UTR_CLAIMED_TWICE")] == []


@pytest.mark.xfail(strict=True, reason="engine: ocr._find_ts gives midnight when it reads the date but not the time "
                                       "('11:1O' on V2's SMS), a wrong time instead of an unread one (23 Dec)")
def test_the_sms_time_is_read_or_left_unread(read_case):
    store, _ = read_case
    o = next(o for o in store.all("observations") if o.source.file == "screenshots/V2_sms.png")
    assert o.ts is None or o.ts.isoformat() == "2026-12-12T11:10:00+05:30"
