"""App check 2 (22 Dec, context/research/2026-12-22_app-check2-d1-d3.md), bugs 4, 5, 6, 12 and 13: what the money
trail says confirms a payment, the low-confidence check after the officer's decision, the count of checked
readings, the reading time, and the width of the payments table.

Run: pytest -q tests/test_claims_check2.py
"""

from pathlib import Path
from types import SimpleNamespace

import pytest
from test_claims import case_with, fake_ocr, png  # noqa: F401  (fake_ocr is a fixture used by name)

from app import case
from app.steps import readings, trail
from sakshya_trail import claims, pipeline, review, vlm
from sakshya_trail.contracts import CheckCode
from sakshya_trail.review import Item

CODE = Path(__file__).resolve().parents[1]
D1 = CODE / "data" / "extra_reference" / "cases" / "D1_CLEAN"
D3 = CODE / "data" / "cases" / "4_messy_files"
BY = "SI Test"
V1, V2 = "T634310120501", "THDFCN26343000502"           # D1's two victim payments


def d1(tmp_path):
    store, _ = pipeline.run_folder(D1, runs_dir=tmp_path)
    return store


def view(store):
    return case.load(store, store.get("case_meta", store.case_id))


def low_confidence(store) -> list:
    return [k for k in store.all("checks") if k.code == CheckCode.OCR_LOW_CONFIDENCE]


# ---------------------------------------------------------------- bug 4: a complaint is a complaint; rejected is out
def test_a_complaint_is_named_as_a_complaint_and_a_rejected_screenshot_confirms_nothing(tmp_path):
    with d1(tmp_path) as store:
        seen = trail.seen_in_files(view(store), claims.supports(store, store.all("transfers")))
        assert seen[V1] == {"complaint": ["complaints/31511260000501.pdf"],
                            "screenshot": ["screenshots/V1_receipt.png"]}
        assert trail.seen_words(seen[V1]) == [
            "The screenshot screenshots/V1_receipt.png shows the same payment.",
            "The complaint complaints/31511260000501.pdf names the same payment."]
        review.decide_claim(store, "E05:ocr", "reject", BY, note="not the victim's receipt")
        pipeline.recompute(store)
        v = view(store)
        seen = trail.seen_in_files(v, claims.supports(store, v.transfers))
        assert "screenshot" not in seen[V2]                         # the rejected reading supports no row
        assert trail.seen_words(seen[V2]) == ["The complaint complaints/31511260000502.pdf names the same payment."]
        assert not any("screenshot" in w and ".pdf" in w for x in seen.values() for w in trail.seen_words(x))


def test_two_files_of_one_kind_are_named_in_the_plural():
    assert trail.seen_words({"screenshot": ["a.png", "b.png", "c.png"], "complaint": ["x.pdf", "y.pdf"]}) == [
        "The screenshots a.png, b.png and c.png show the same payment.",
        "The complaints x.pdf and y.pdf name the same payment."]
    assert trail.seen_words({}) == []


# ---------------------------------------------------------------- bug 5: the officer's decision answers the check
@pytest.mark.parametrize("action,value", [("confirm", None), ("correct", {"payer": "XX0501"}), ("reject", None)])
def test_low_confidence_goes_once_the_officer_decides_the_reading(tmp_path, action, value):
    """D3 (4_messy_files): a low-confidence picture kept its warning after the officer decided its reading. The
    unreadable photo moved to 3_distorted_image (uv, 23 Dec), so V1_failed_attempt.png (E08) is the picture here."""
    store, _ = pipeline.run_folder(D3, runs_dir=tmp_path)
    with store:
        before = {k.obs_ids[0]: k.check_id for k in low_confidence(store)}
        assert "E08:ocr" in before
        review.decide_claim(store, "E08:ocr", action, BY, value=value, note="compared with the picture")
        pipeline.recompute(store)
        after = {k.obs_ids[0] for k in low_confidence(store)}
        assert "E08:ocr" not in after
        pipeline.reread(store)                                     # read anew: the same reading, still decided
        pipeline.recompute(store)
        assert {k.obs_ids[0] for k in low_confidence(store)} == after


# ---------------------------------------------------------------- bug 6: each decision counted apart
def test_the_readings_count_says_confirmed_corrected_and_rejected_apart(tmp_path):
    with d1(tmp_path) as store:
        assert readings.checked_words(review.status(store).items) == "3 screenshot readings: 3 still to check."
        review.decide_claim(store, "E03:ocr", "confirm", BY)
        review.decide_claim(store, "E04:ocr", "correct", BY, value={"payer": "XX0501"})
        review.decide_claim(store, "E05:ocr", "reject", BY)
        assert readings.checked_words(review.status(store).items) == \
            "3 screenshot readings: 1 confirmed, 1 corrected, 1 rejected."


def test_a_reading_read_anew_counts_as_still_to_check():
    items = [Item("claim", "E1:ocr", "E1", "a.png", "confirmed"), Item("claim", "E2:ocr", "E2", "b.jpg", "changed"),
             Item("claim", "E3:c9", "E3", "c.pdf", "rejected"), Item("statement", "S1", "E4", "s.csv", "to_check")]
    assert readings.checked_words(items) == "2 screenshot readings: 1 confirmed, 1 still to check."
    assert readings.checked_words(items[2:]) == ""


# ---------------------------------------------------------------- bug 12: OCR's time apart from the second reader's
def screen(seconds=3.2, notes=(), from_cache=False):
    return SimpleNamespace(engine="paddleocr", seconds=seconds, notes=list(notes), from_cache=from_cache)


def test_the_reading_time_is_ocrs_and_the_second_readers_is_shown_apart():
    assert readings.how_read(screen()) == "read by paddleocr, 3.2 s"
    late = "second reader: TimeoutError after 75 s; the picture was read as before"
    assert readings.how_read(screen(notes=[late])) == (
        "read by paddleocr, 3.2 s; the second reader (the local AI model) timed out after 75 s, so OCR's reading is "
        "used")
    helped = ("second reader qwen3-vl:2b (abc), prompt v1: agrees on utr; filled from the OCR text: nothing; not in "
              "the OCR text: nothing; differs on nothing; took 78.1 s")
    assert readings.how_read(screen(notes=[helped])) == (
        "read by paddleocr, 3.2 s, then by a second reader, the local AI model qwen3-vl:2b, 78.1 s")
    assert readings.how_read(screen(0.0, from_cache=True)) == \
        "read by paddleocr (read before; the stored reading was used)"
    assert readings.how_read(SimpleNamespace(engine=None, seconds=0.0, notes=[], from_cache=False)) == \
        "no OCR engine could read it"


@pytest.mark.parametrize("answer", [None, {"utr": "435100000001"}])
def test_the_second_readers_time_is_not_added_to_the_ocr_time(tmp_path, fake_ocr, monkeypatch, answer):  # noqa: F811
    def slow(data, sha256, cache_dir=None):
        if answer is None:
            return vlm.Seen(None, "m", seconds=75.0, note="second reader: TimeoutError after 75 s; the picture was "
                                                          "read as before")
        return vlm.Seen(dict(dict.fromkeys(vlm.KEYS, ""), **answer), "m", "m (abc), prompt v", seconds=78.1)

    monkeypatch.setattr(vlm, "needed", lambda fields, kind: True)
    monkeypatch.setattr(vlm, "read", slow)
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    (sr,) = db.all("screen_readings")
    assert sr.seconds < 75
    words = readings.how_read(sr)
    assert ("timed out after 75 s" in words) if answer is None else words.endswith("the local AI model m, 78.1 s")


# ---------------------------------------------------------------- bug 13: no cell of the payments table cut
def test_each_payments_column_is_as_wide_as_its_longest_cell():
    rows = [{"When": "1 Dec 2026, 00:15", "From": "No other party named", "To": "YESB0091, Muzaffarnagar",
             "Amount": "₹45,000", "Type": "Other", "UTR": "HDFCN26343000502 · OCR · report only"},
            {"When": "9 Dec 2026, 10:05", "From": "payer.0888@okicici", "To": "Canara Bank …0712", "Amount": "₹500",
             "Type": "UPI", "UTR": "634310120501"}]
    w = trail.widths(rows)
    assert list(w) == list(rows[0])
    for col, px in w.items():
        longest = max(len(r[col]) for r in rows)
        assert px >= longest * trail.CHAR_PX + trail.CELL_PX, (col, px)
    assert w["From"] > 140 and w["To"] > 150 and w["UTR"] > 168           # the old fixed widths cut these
    assert trail.widths([]) == {}
