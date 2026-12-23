"""WP3, a reused or copied picture: the picture fingerprint (common.dhash), kept at intake, and the PICTURE_REUSED
check in claims.run.

A pair of pictures with other bytes whose fingerprints are near (claims.REUSE_DISTANCE, tuned on the dev pictures by
data/ocr/dhash_eval.py) is flagged when the values read from both say it is one receipt: the same UTR and amount
("the same receipt was sent twice"), or one of the two changed ("a near copy ... with a different amount; compare
both"). Two different receipts from one app look alike to the fingerprint; their values keep them apart.
Exact same bytes are DUPLICATE_FILE (intake), never PICTURE_REUSED.

No OCR engine is needed for the claims tests: the fake worker reads every picture as the same receipt (UTR
435100000001, Rs 20,000), and an officer's correction gives a picture other values where a test needs them. The
case tests read the committed cases through the pipeline (the shared OCR cache keeps that quick).

Run: pytest -q tests/test_picture_reused.py
"""

import hashlib
import io
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from sakshya_trail import claims, intake, pipeline, read, sort
from sakshya_trail.common import dhash, hamming
from sakshya_trail.contracts import IST, CheckCode, CheckStage, Decision, DecisionAction, DecisionTargetType, Severity
from sakshya_trail.ocr_worker import OcrWorker
from sakshya_trail.store import Store

DATA = Path(__file__).resolve().parents[1] / "data"
DEV = DATA / "ocr" / "synth" / "tampered" / "dev"
CASES, TRUTH = DATA / "cases", DATA / "truth"
FAKE = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_ocr_worker.py")]
T = datetime(2026, 12, 19, 12, 0, tzinfo=IST)


def dev(name: str) -> bytes:
    return (DEV / name).read_bytes()


def dev_truth() -> dict[str, dict]:
    return {s["file"]: s for s in json.loads((DEV / "truth.json").read_text(encoding="utf-8"))["samples"]}


def receipt(amount: str = "Rs 20,000", size=(420, 760)) -> Image.Image:
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, size[0], 90), fill=(20, 110, 60))
    d.text((30, 140), "Payment Successful", fill="black")
    d.text((30, 200), amount, fill="black")
    d.rectangle((30, 300, size[0] - 30, 420), outline=(120, 120, 120), width=3)
    d.text((30, 480), "UPI Transaction ID 435100000001", fill="black")
    return im


def saved(im: Image.Image, fmt: str = "PNG", **kw) -> bytes:
    buf = io.BytesIO()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


# ---------------------------------------------------------------- the fingerprint

def test_the_fingerprint_is_16_lowercase_hex_characters_and_the_same_every_time():
    data = dev("app_status__clean.png")
    h = dhash(data)
    assert len(h) == 16 and h == h.lower() and int(h, 16) >= 0
    assert dhash(data) == h


def test_a_picture_turned_by_its_exif_orientation_has_the_fingerprint_of_the_upright_picture():
    upright = receipt()
    exif = Image.Exif()
    exif[0x0112] = 6                                     # "rotate 90 degrees clockwise to show"
    turned = saved(upright.transpose(Image.Transpose.ROTATE_90), exif=exif)
    assert dhash(turned) == dhash(saved(upright))
    assert dhash(saved(upright.transpose(Image.Transpose.ROTATE_90))) != dhash(saved(upright))


def test_a_resaved_jpeg_and_a_whatsapp_copy_are_near_the_png():
    png = dhash(dev("app_status__clean.png"))
    for copy in ("app_status__clean.jpg", "app_status__clean_wa.jpg"):
        assert hamming(png, dhash(dev(copy))) <= claims.REUSE_DISTANCE, copy


def test_bytes_that_are_not_a_picture_have_no_fingerprint():
    with pytest.raises(ValueError):
        dhash(b"date,amount\n2026-12-01,100\n")


def test_hamming_counts_the_bits_that_differ():
    assert hamming("0000000000000000", "0000000000000000") == 0
    assert hamming("0000000000000000", "ffffffffffffffff") == 64
    assert hamming("000000000000000f", "0000000000000001") == 3


# ---------------------------------------------------------------- intake

def test_intake_keeps_the_fingerprint_of_pictures_only(tmp_path):
    folder = tmp_path / "case"
    (folder / "screenshots").mkdir(parents=True)
    (folder / "statements").mkdir()
    pic, csv = folder / "screenshots" / "V1.png", folder / "statements" / "M1.csv"
    pic.write_bytes(dev("app_status__clean.png"))
    csv.write_bytes(b"date,amount\n2026-12-01,100\n")
    with Store("CX", tmp_path / "runs") as db:
        e_pic, e_csv = intake.add("CX", [pic, csv], db)
        assert e_pic.dhash == dhash(pic.read_bytes()) and e_csv.dhash is None
        assert {e.evidence_id: e.dhash for e in db.all("evidence")} == {"E01": e_pic.dhash, "E02": None}


def test_a_file_named_as_a_picture_that_is_not_one_is_kept_without_a_fingerprint(tmp_path):
    p = tmp_path / "broken.png"
    p.write_bytes(b"not a picture at all")
    with Store("CX", tmp_path / "runs") as db:
        (ev,) = intake.add("CX", [p], db)
        assert ev.dhash is None and ev.sha256


# ---------------------------------------------------------------- the rule on values (no pictures)

def test_the_values_decide_once_the_pictures_are_near():
    same, amount, utr = (("435100000001", 2000000),), (("435100000001", 4800000),), (("435100000009", 2000000),)
    assert claims.reuse_verdict(list(same), list(same)) == ("same", None)
    assert claims.reuse_verdict(list(same), list(amount)) == ("differs", "amount_paise")   # a UTR names one payment
    at, later = datetime(2026, 12, 1, 10, 5, tzinfo=IST), datetime(2026, 12, 1, 11, 40, tzinfo=IST)
    assert claims.reuse_verdict([(*same[0], at)], [(*utr[0], at)]) == ("differs", "utr")
    assert claims.reuse_verdict([(*same[0], at)], [(*utr[0], later)]) is None   # two instalments of one amount
    assert claims.reuse_verdict(list(same), list(utr)) is None                    # no time read: cannot tell
    assert claims.reuse_verdict([("435100000001", 2000000)], [("999900000002", 3100000)]) is None  # another receipt
    assert claims.reuse_verdict([], list(same)) is None                     # nothing read on one picture
    assert claims.reuse_verdict([(None, None)], [(None, None)]) is None
    assert claims.reuse_verdict([("435100000001", None)], list(same)) == ("same", None)  # only the UTR read on one
    assert claims.reuse_verdict([(None, 2000000)], list(same)) is None              # an amount alone: maybe another
    assert claims.reuse_verdict([(None, 2000000, at)], [(*same[0], at)]) == ("same", None)  # ... unless same time


def test_a_list_with_one_row_changed_differs_in_that_row():
    a = [("111100000001", 100000), ("111100000002", 250000), ("111100000003", 990000)]
    b = [("111100000001", 100000), ("111100000002", 850000), ("111100000003", 990000)]
    c = [("111100000001", 100000), ("111100000099", 250000), ("111100000003", 990000)]
    assert claims.reuse_verdict(a, a[::-1]) == ("same", None)
    assert claims.reuse_verdict(a, b) == ("differs", "amount_paise")
    assert claims.reuse_verdict(a, c) == ("differs", "utr")          # the other rows are the same: no time needed
    assert claims.reuse_verdict(a, a[:2]) is None


def test_two_different_receipts_from_one_app_are_not_flagged_at_the_chosen_distance():
    """Two SMS alerts of the same layout: the fingerprint alone calls them near; their values differ in UTR and
    amount, so no check."""
    truth = dev_truth()
    a, b = "credit_sms__clean.png", "debit_sms__clean.png"
    assert hamming(dhash(dev(a)), dhash(dev(b))) <= claims.REUSE_DISTANCE, "the fingerprint alone would flag them"
    va, vb = ([(truth[f]["utr"], truth[f]["amount_paise"], truth[f]["ts"])] for f in (a, b))
    assert claims.reuse_verdict(va, vb) is None


def test_an_edited_copy_from_the_dev_set_is_near_and_differs_in_the_edited_value():
    truth = dev_truth()
    for edited, field in (("app_status__amount_same_font.png", "amount_paise"), ("app_status__utr_other_font.png",
                                                                                 "utr")):
        assert hamming(dhash(dev("app_status__clean.png")), dhash(dev(edited))) <= claims.REUSE_DISTANCE
        va, vb = ([(truth[f]["utr"], truth[f]["amount_paise"], truth[f]["ts"])] for f in ("app_status__clean.png",
                                                                                          edited))
        assert claims.reuse_verdict(va, vb) == ("differs", field)


# ---------------------------------------------------------------- claims.run

@pytest.fixture
def fake_ocr(tmp_path, monkeypatch):
    w = OcrWorker(cmd=FAKE, first_timeout=20, timeout=3)
    claims.set_worker(w)
    monkeypatch.setattr(claims, "CACHE_DIR", tmp_path / "ocr_cache")
    monkeypatch.setattr(claims, "paddle_ready", lambda: w.disabled)
    monkeypatch.setattr(claims, "tesseract_ready", lambda: "Tesseract is not installed")
    monkeypatch.setattr(claims, "engine_label", lambda engine: f"{engine} test-version")
    yield w
    claims.set_worker(None)


def case_with(tmp_path, files: dict[str, bytes]) -> Store:
    folder = tmp_path / "case"
    paths = []
    for name, data in files.items():
        p = folder / "screenshots" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        paths.append(p)
    db = Store("CX", tmp_path / "runs")
    sort.classify(intake.add("CX", paths, db), db)
    read.run("CX", db)
    return db


def correct(db, obs_id: str, value: dict) -> None:
    n = len(db.decisions()) + 1
    db.add_decision(Decision(decision_id=f"D{n:03d}", case_id=db.case_id, revision=db.revision(),
                             target_type=DecisionTargetType.observation, target_id=obs_id,
                             action=DecisionAction.correct, old_value_json=None, new_value_json=value, note="",
                             decided_at=T, decided_by="SI Synthetic"))


def reused(db) -> list:
    return [k for k in claims.run(db, []) if k.code == CheckCode.PICTURE_REUSED]


def test_a_resaved_jpeg_of_a_png_is_the_same_receipt_sent_twice(tmp_path, fake_ocr):
    with case_with(tmp_path, {"V1_receipt.png": dev("app_status__clean.png"),
                              "V1_receipt_resent.jpg": dev("app_status__clean.jpg")}) as db:
        (k,) = reused(db)
    assert k.severity == Severity.warn and k.stage == CheckStage.reading
    assert "the same receipt was sent twice" in k.message
    assert "V1_receipt_resent.jpg" in k.message and "V1_receipt.png" in k.message
    assert {s.file for s in k.sources} == {"V1_receipt.png", "V1_receipt_resent.jpg"}
    assert all(len(s.sha256) == 64 for s in k.sources)
    assert sorted(k.obs_ids) == ["E01:ocr", "E02:ocr"]
    assert k.observed["values"] == "same" and k.observed["distance"] <= claims.REUSE_DISTANCE
    assert k.expected["file"] == "V1_receipt.png"


def test_an_edited_amount_is_a_near_copy_that_differs(tmp_path, fake_ocr):
    with case_with(tmp_path, {"V1_receipt.png": dev("app_status__clean.png"),
                              "V2_receipt.png": dev("app_status__amount_same_font.png")}) as db:
        correct(db, "E02:ocr", {"amount_paise": 4800000})        # the edited picture reads another amount
        (k,) = reused(db)
    assert "differs" in k.message and "amount" in k.message and "compare both" in k.message
    assert "Rs 48,000" in k.message and "Rs 20,000" in k.message
    assert k.observed["values"] == "differs" and k.observed["field"] == "amount_paise"
    assert (k.observed["amount_paise"], k.expected["amount_paise"]) == (4800000, 2000000)
    assert k.message.startswith("V2_receipt.png is a near copy of V1_receipt.png")


def test_two_different_receipts_from_one_app_are_not_flagged(tmp_path, fake_ocr):
    truth = dev_truth()
    with case_with(tmp_path, {"V1_sms.png": dev("credit_sms__clean.png"),
                              "V2_sms.png": dev("debit_sms__clean.png")}) as db:
        for obs_id, f in (("E01:ocr", "credit_sms__clean.png"), ("E02:ocr", "debit_sms__clean.png")):
            correct(db, obs_id, {"utr": truth[f]["utr"], "amount_paise": truth[f]["amount_paise"]})
        assert reused(db) == []


def test_two_pictures_far_apart_are_not_flagged_even_with_the_same_values(tmp_path, fake_ocr):
    """A receipt and an SMS of one payment are two pictures of it, not one picture sent twice."""
    a, b = dev("app_status__clean.png"), dev("credit_sms__clean.png")
    assert hamming(dhash(a), dhash(b)) > claims.REUSE_DISTANCE
    with case_with(tmp_path, {"V1_receipt.png": a, "V1_sms.png": b}) as db:
        assert reused(db) == []


def test_the_same_receipt_in_another_language_is_another_screen_not_a_picture_sent_twice(tmp_path, fake_ocr,
                                                                                          monkeypatch):
    """Case 1 has V1's receipt in English and in Hindi (23 Dec): one payment, two screens. At 9 x 8 the two look the
    same (0 bits apart), but the words on them differ, so one is not a copy of the other. A picture read with the
    Hindi model is compared only with pictures read with it; a changed amount under one UTR is still
    UTR_CLAIMED_TWICE."""
    a, b = dev("app_status__clean.png"), dev("app_status__clean.jpg")
    hindi = hashlib.sha256(b).hexdigest()
    monkeypatch.setattr(claims.ocr, "script_hint", lambda sha: "deva" if sha == hindi else "none")
    with case_with(tmp_path, {"V1_receipt.png": a, "V1_receipt_hindi.jpg": b}) as db:
        assert reused(db) == []
    monkeypatch.setattr(claims.ocr, "script_hint", lambda sha: "deva")           # both in Hindi: compared as before
    with case_with(tmp_path / "both", {"V1_receipt.png": a, "V1_receipt_resent.jpg": b}) as db:
        assert [k.observed["values"] for k in reused(db)] == ["same"]


def test_identical_bytes_are_a_duplicate_file_not_a_reused_picture(tmp_path, fake_ocr):
    data = dev("app_status__clean.png")
    with case_with(tmp_path, {"V1_receipt.png": data, "V1_receipt_copy.png": data}) as db:
        assert reused(db) == []
        assert [k.code for k in db.all("checks", "intake")] == [CheckCode.DUPLICATE_FILE]


def test_an_older_store_without_fingerprints_still_gets_the_check(tmp_path, fake_ocr):
    with case_with(tmp_path, {"V1_receipt.png": dev("app_status__clean.png"),
                              "V1_receipt_resent.jpg": dev("app_status__clean.jpg")}) as db:
        for e in db.all("evidence"):
            db.put("evidence", e.evidence_id, e.model_copy(update={"dhash": None}))   # as written before v2.4
        (k,) = reused(db)
        assert k.observed["values"] == "same"
        assert all(e.dhash is None for e in db.all("evidence")), "the stored evidence is not rewritten"


def test_a_changed_case_copy_is_not_fingerprinted_on_the_fly(tmp_path, fake_ocr):
    with case_with(tmp_path, {"V1_receipt.png": dev("app_status__clean.png"),
                              "V1_receipt_resent.jpg": dev("app_status__clean.jpg")}) as db:
        for e in db.all("evidence"):
            db.put("evidence", e.evidence_id, e.model_copy(update={"dhash": None}))
        second = db.get("evidence", "E02")
        Path(second.stored_path).write_bytes(saved(receipt()))                    # not the file as received
        assert reused(db) == []


def test_a_rejected_reading_takes_its_picture_out_of_the_comparison(tmp_path, fake_ocr):
    with case_with(tmp_path, {"V1_receipt.png": dev("app_status__clean.png"),
                              "V1_receipt_resent.jpg": dev("app_status__clean.jpg")}) as db:
        n = len(db.decisions()) + 1
        db.add_decision(Decision(decision_id=f"D{n:03d}", case_id="CX", revision=db.revision(),
                                 target_type=DecisionTargetType.observation, target_id="E02:ocr",
                                 action=DecisionAction.reject, old_value_json=None, new_value_json=None, note="",
                                 decided_at=T, decided_by="SI Synthetic"))
        assert reused(db) == []


# ---------------------------------------------------------------- the committed cases

def _expected_reuse() -> list[tuple]:
    ex = json.loads((TRUTH / "5_holds_and_links.expected_checks.json").read_text(encoding="utf-8"))
    return sorted((c["file"], c["other_file"], c["values"], c.get("field"))
                  for c in ex["expected_checks"]["WP3_reused_picture"])


def _raised(store) -> list[tuple]:
    return sorted((k.observed["file"], k.expected["file"], k.observed["values"], k.observed.get("field"))
                  for k in store.all("checks") if k.code == CheckCode.PICTURE_REUSED)


@pytest.fixture(scope="module")
def case5(tmp_path_factory):
    store, res = pipeline.run_folder(CASES / "5_holds_and_links", tmp_path_factory.mktemp("runs"))
    yield store, res
    store.close()


def test_case_5_raises_exactly_the_reused_pictures_its_truth_expects(case5):
    store, _ = case5
    assert _expected_reuse() == [
        ("screenshots/V1_receipt_resent.jpg", "screenshots/V1_receipt.png", "same", None),
        ("screenshots/V2_receipt_edited.png", "screenshots/V1_receipt.png", "differs", "amount")]
    want = [(f, o, v, {"amount": "amount_paise"}.get(fld, fld)) for f, o, v, fld in _expected_reuse()]
    assert _raised(store) == want
    for k in store.all("checks"):
        if k.code == CheckCode.PICTURE_REUSED:
            assert k.severity == Severity.warn
    edited = next(k for k in store.all("checks") if k.code == CheckCode.PICTURE_REUSED
                  and k.observed["values"] == "differs")
    assert "Rs 48,000" in edited.message and "Rs 40,000" in edited.message and "compare both" in edited.message


def test_case_5_fingerprints_are_kept_at_intake(case5):
    store, _ = case5
    for e in store.all("evidence"):
        is_picture = Path(e.file).suffix.lower() in intake.IMAGE_SUFFIXES
        assert (e.dhash is not None) == is_picture, e.file


def test_the_check_changes_no_money(case5, monkeypatch, tmp_path):
    """The same case worked out with the check switched off gives the same holds and shares."""
    store, res = case5
    monkeypatch.setattr(claims, "reused", lambda *a, **k: [])
    again = pipeline.recompute(store)
    for rule in res.splits:
        assert [(a.entity_id, a.hold_paise) for a in again.splits[rule]] == [(a.entity_id, a.hold_paise)
                                                                            for a in res.splits[rule]]
        assert [(s.victim_id, s.total_paise) for s in again.shares[rule]] == [(s.victim_id, s.total_paise)
                                                                             for s in res.shares[rule]]
    assert not [k for k in store.all("checks") if k.code == CheckCode.PICTURE_REUSED]
    pipeline.recompute(store)                                       # put the case back as it was for other tests
    monkeypatch.undo()
    pipeline.recompute(store)
    assert _raised(store)


@pytest.mark.parametrize("case_id", ["1_simple", "2_mistakes_in_xl", "3_distorted_image", "4_messy_files"])
def test_the_four_demo_cases_raise_no_reused_picture(case_id, tmp_path):
    store, _ = pipeline.run_folder(CASES / case_id, tmp_path / "runs")
    try:
        assert _raised(store) == []
    finally:
        store.close()
