"""One UTR claimed twice (WP4, CONTRACTS v2.4 UTR_CLAIMED_TWICE): a UTR is one payment, so two files that show it
with another payer or another amount cannot both be right.

The unit tests read made-up pictures with the fake OCR worker (no engine needed) and change one claim with an officer
decision. The case tests read case 5_holds_and_links (its expected checks file says what must be raised) and the four
demo cases (one receipt or SMS and one complaint per UTR, same payer and amount: nothing may be raised).

Run: pytest -q tests/test_claims_utr_twice.py
"""

import json
import re
from pathlib import Path

import pytest

from sakshya_trail import claims, pipeline
from sakshya_trail.contracts import CheckCode, DecisionAction, DecisionTargetType, Severity
from tests.test_claims import case_with, decide, fake_ocr, png, transfer  # noqa: F401  (fake_ocr is a fixture)

UTR = "435100000001"                 # what the fake OCR worker reads on every picture, with Rs 20,000
DATA = Path(__file__).resolve().parents[1] / "data"
DEMO = ["1_simple", "2_mistakes_in_xl", "3_distorted_image", "4_messy_files"]


def twice(checks) -> list:
    return [k for k in checks if k.code == CheckCode.UTR_CLAIMED_TWICE]


def pictures(tmp_path, *names):
    """A case with one picture per name (each a different size, so different bytes: not a duplicate file)."""
    return case_with(tmp_path, {n: png(400 + i, 800) for i, n in enumerate(names)})


def claim_of(db, file_name):
    return next(o for o in claims.current(db) if o.source.file.endswith(file_name))


def correct(db, file_name, value):
    decide(db, DecisionTargetType.observation, claim_of(db, file_name).obs_id, DecisionAction.correct, value)


# ---------------------------------------------------------------- same payer and amount: they support each other

@pytest.mark.usefixtures("fake_ocr")
def test_two_pictures_with_the_same_utr_payer_and_amount_raise_nothing(tmp_path):
    db = pictures(tmp_path, "V1_receipt.png", "V1_receipt_again.png")
    assert {o.utr for o in claims.current(db)} == {UTR} and len(claims.current(db)) == 2
    assert twice(claims.run(db, [transfer("T1", UTR, 2000000)])) == []
    assert twice(claims.run(db, [])) == []                       # not in the trail yet: still nothing


@pytest.mark.usefixtures("fake_ocr")
def test_a_masked_and_a_full_account_with_the_same_last_digits_are_one_payer(tmp_path):
    db = pictures(tmp_path, "V1_receipt.png", "V1_sms.png")
    correct(db, "V1_receipt.png", {"payer": "999100000101"})
    correct(db, "V1_sms.png", {"payer": "A/c XX0101"})
    assert twice(claims.run(db, [])) == []


@pytest.mark.usefixtures("fake_ocr")
def test_a_upi_id_and_an_account_cannot_be_compared_so_nothing_is_raised(tmp_path):
    db = pictures(tmp_path, "V1_receipt.png", "V1_sms.png")      # the receipt keeps victim1@oksbi as read
    correct(db, "V1_sms.png", {"payer": "XXXX0101"})
    assert twice(claims.run(db, [])) == []


@pytest.mark.usefixtures("fake_ocr")
def test_a_upi_id_in_capitals_is_the_same_payer(tmp_path):
    db = pictures(tmp_path, "V1_receipt.png", "V1_receipt_again.png")
    correct(db, "V1_receipt_again.png", {"payer": "VICTIM1@OKSBI"})
    assert twice(claims.run(db, [])) == []


@pytest.mark.usefixtures("fake_ocr")
def test_two_claims_from_one_file_are_not_two_files(tmp_path):
    db = pictures(tmp_path, "V1_receipt.png")
    eid = db.all("evidence")[0].evidence_id
    decide(db, DecisionTargetType.observation, f"{eid}:form:2", DecisionAction.correct,
           {"utr": UTR, "amount_paise": 1500000, "payer": "victim9@oksbi"})
    assert len(claims.current(db)) == 2 and twice(claims.run(db, [])) == []


# ---------------------------------------------------------------- another payer or another amount: a check

@pytest.mark.usefixtures("fake_ocr")
def test_the_same_utr_for_another_payer_is_a_check_naming_both_files_and_both_payers(tmp_path):
    db = pictures(tmp_path, "V1_receipt.png", "V2_sms.png")
    correct(db, "V1_receipt.png", {"payer": "999100000503"})
    correct(db, "V2_sms.png", {"payer": "A/c XX0504"})            # masked: the digits it shows differ
    (k,) = twice(claims.run(db, [transfer("T1", UTR, 2000000)]))
    assert k.severity == Severity.warn and k.stage == "trail"
    assert "V2_sms.png" in k.message and "V1_receipt.png" in k.message and UTR in k.message
    assert "A/c XX0504" in k.message and "999100000503" in k.message and "another payer" in k.message
    assert k.observed["file"].endswith("V2_sms.png") and k.expected["file"].endswith("V1_receipt.png")
    assert k.observed["differs"] == ["payer"] and k.observed["payer"] == "A/c XX0504"
    assert k.expected["payer"] == "999100000503" and k.observed["utr"] == UTR
    assert {Path(s.file).name for s in k.sources} >= {"V1_receipt.png", "V2_sms.png"}
    assert all(s.sha256 for s in k.sources)
    assert set(k.obs_ids) == {claim_of(db, "V1_receipt.png").obs_id, claim_of(db, "V2_sms.png").obs_id}
    assert k.transfer_ids == ["T1"]


@pytest.mark.usefixtures("fake_ocr")
def test_the_same_utr_for_another_amount_is_a_check_beside_claim_mismatch(tmp_path):
    db = pictures(tmp_path, "V1_receipt.png", "V2_receipt_edited.png")
    correct(db, "V2_receipt_edited.png", {"amount_paise": 4800000})
    checks = claims.run(db, [transfer("T1", UTR, 2000000)])
    (k,) = twice(checks)
    assert k.observed["differs"] == ["amount"] and k.observed["amount_paise"] == 4800000
    assert k.expected["amount_paise"] == 2000000
    assert "Rs 48,000" in k.message and "Rs 20,000" in k.message
    assert "The trail has Rs 20,000 for that UTR" in k.message
    (m,) = [c for c in checks if c.code == CheckCode.CLAIM_MISMATCH]   # the bank's amount is not the edited one
    assert m.sources[0].file.endswith("V2_receipt_edited.png")


@pytest.mark.usefixtures("fake_ocr")
def test_the_claim_that_fits_the_bank_is_the_one_the_other_is_compared_with(tmp_path):
    db = pictures(tmp_path, "A_receipt.png", "B_receipt.png")      # A comes first by name but has the wrong amount
    correct(db, "A_receipt.png", {"amount_paise": 1800000})
    (k,) = twice(claims.run(db, [transfer("T1", UTR, 2000000)]))
    assert k.observed["file"].endswith("A_receipt.png") and k.expected["file"].endswith("B_receipt.png")


@pytest.mark.usefixtures("fake_ocr")
def test_another_payer_and_amount_together_is_one_check_naming_both(tmp_path):
    db = pictures(tmp_path, "V1_receipt.png", "V2_sms.png")
    correct(db, "V2_sms.png", {"payer": "victim2@oksbi", "amount_paise": 1000000})
    (k,) = twice(claims.run(db, []))
    assert k.observed["differs"] == ["payer", "amount"]
    assert "victim2@oksbi" in k.message and "Rs 10,000" in k.message


@pytest.mark.usefixtures("fake_ocr")
def test_two_files_that_agree_and_one_that_does_not_give_one_check(tmp_path):
    db = pictures(tmp_path, "V1_receipt.png", "V1_receipt_again.png", "V2_sms.png")
    correct(db, "V2_sms.png", {"payer": "victim2@oksbi"})
    (k,) = twice(claims.run(db, []))
    assert k.observed["file"].endswith("V2_sms.png")


@pytest.mark.usefixtures("fake_ocr")
def test_a_check_never_changes_a_money_figure_and_goes_when_the_officer_rejects_the_claim(tmp_path):
    db = pictures(tmp_path, "V1_receipt.png", "V2_sms.png")
    correct(db, "V2_sms.png", {"amount_paise": 4800000})
    ts = [transfer("T1", UTR, 2000000)]
    before = [t.model_dump() for t in ts]
    assert len(twice(claims.run(db, ts))) == 1
    assert [t.model_dump() for t in ts] == before and claims.supports(db, ts) == {"T1": [claim_of(db, "V1_receipt.png")
                                                                                       .obs_id]}
    decide(db, DecisionTargetType.observation, claim_of(db, "V2_sms.png").obs_id, DecisionAction.reject)
    assert twice(claims.run(db, ts)) == []
    assert twice(db.all("checks", group="claims")) == []


# ---------------------------------------------------------------- the cases

def _digits(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


def _read(case_id, runs):
    store, _ = pipeline.run_folder(DATA / "cases" / case_id, runs)
    pipeline.confirm_proposed_seeds(store, "Inspector Test Officer")
    pipeline.recompute(store)
    return store


@pytest.fixture(scope="module")
def case5(tmp_path_factory):
    store = _read("5_holds_and_links", tmp_path_factory.mktemp("runs"))
    yield store
    store.close()


def test_case_5_raises_exactly_the_checks_its_truth_expects(case5):
    want = json.loads((DATA / "truth" / "5_holds_and_links.expected_checks.json").read_text(encoding="utf-8"))
    want = want["expected_checks"]["WP4_utr_claimed_twice"]
    got = twice(case5.all("checks"))
    assert len(got) == len(want) == 2
    have = {(k.observed["file"], k.expected["file"], tuple(k.observed["differs"])): k for k in got}
    for w in want:
        k = have[(w["file"], w["other_file"], (w["differs"],))]
        assert k.code == w["code"] and k.severity == w["severity"] and k.observed["utr"] == w["utr"]
        if w["differs"] == "amount":
            assert (k.observed["amount_paise"], k.expected["amount_paise"]) == (w["this"], w["other"])
        else:
            assert _digits(k.observed["payer"]).endswith(_digits(w["this"]))
            assert _digits(k.expected["payer"]).endswith(_digits(w["other"]))
        assert {w["file"], w["other_file"]} <= {s.file for s in k.sources}


def test_case_5_the_resent_receipt_and_the_complaint_support_the_receipt(case5):
    named = {s.file for k in twice(case5.all("checks")) for s in k.sources}
    assert "screenshots/V1_receipt_resent.jpg" not in named
    assert not any(f.startswith("complaints/") for f in named)


@pytest.mark.parametrize("case_id", DEMO)
def test_the_demo_cases_repeat_a_utr_only_with_the_same_payer_and_amount(case_id, tmp_path):
    """Each demo UTR is in a complaint and a receipt or SMS that agree: nothing may be raised."""
    store = _read(case_id, tmp_path / "runs")
    try:
        assert twice(store.all("checks")) == []
    finally:
        store.close()
