"""review.py: the officer checks what was read (D-05) before the trail is used; corrections and rejections of
statement and trail-report rows are decisions that the trail then uses, and the original reading is kept."""

from pathlib import Path

import pytest

from sakshya_trail import pipeline, review
from sakshya_trail.contracts import CheckCode
from tests.test_claims import case_with, fake_ocr, png  # noqa: F401 - fake_ocr is a fixture used below

CASES = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"
BY = "SI Synthetic"


@pytest.fixture
def c01(tmp_path):
    store, _ = pipeline.run_folder(CASES / "C01", runs_dir=tmp_path)
    yield store
    store.close()


def states(store):
    return {i.target_id: i.state for i in review.status(store).items}


# ---------------------------------------------------------------- the checkpoint

def test_each_statement_is_to_check_until_the_officer_confirms_it(c01):
    st = review.status(c01)
    # a statement is only looked over: it does not hold the trail back (only screenshots must be confirmed)
    assert states(c01) == {"S-E01": "to_check", "S-E02": "to_check"} and st.done and st.open == 0
    assert [i.file for i in st.items] == ["statements/M1_axis.csv", "statements/M2_icici.xlsx"]
    n = review.confirm_statements(c01, BY)
    assert n == 2 and states(c01) == {"S-E01": "confirmed", "S-E02": "confirmed"} and review.status(c01).done
    d = c01.decisions()[-1]
    assert (d.target_type, d.action, d.decided_by) == ("statement_reading", "confirm", BY)
    assert d.new_value_json["owner_acct"] == "999200000202" and d.new_value_json["closing_balance_paise"] == 2000000


def test_confirming_again_writes_nothing_new(c01):
    review.confirm_statements(c01, BY)
    n = len(c01.decisions())
    assert review.confirm_statements(c01, BY) == 0 and len(c01.decisions()) == n


def test_a_confirmation_lapses_when_the_statement_reads_differently(c01):
    review.confirm_statements(c01, BY)
    st = c01.get("statements", "S-E02")
    c01.put("statements", "S-E02", st.model_copy(update={"closing_balance_paise": 1990000}), group="read")
    assert states(c01)["S-E02"] == "changed" and review.status(c01).done     # a statement does not hold the trail


def test_a_removed_file_needs_no_check(c01):
    review.remove_file(c01, "E02", BY, "added by mistake")
    assert set(states(c01)) == {"S-E01"}


def test_a_screenshot_claim_needs_a_decision_too(tmp_path, fake_ocr):  # noqa: F811
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    assert states(db) == {"E01:ocr": "to_check"}
    review.decide_claim(db, "E01:ocr", "confirm", BY)
    assert states(db) == {"E01:ocr": "confirmed"} and review.status(db).done
    d = db.decisions()[-1]
    seen = d.old_value_json                                                     # the reading it was made on
    assert (seen["utr"], seen["amount_paise"], seen["status"]) == ("435100000001", 2000000, "ok")
    assert seen["payer_upi"] == "victim1@oksbi" and seen["payee_upi"] == "holder1@okaxis" and seen["ts"]


def test_a_screenshot_decision_lapses_when_the_payee_reads_differently(tmp_path, fake_ocr):  # noqa: F811
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    review.decide_claim(db, "E01:ocr", "confirm", BY)
    o = db.get("observations", "E01:ocr")
    db.put("observations", "E01:ocr", o.model_copy(update={"counterparty_upi": "someone@okhdfc"}), group="read")
    assert states(db) == {"E01:ocr": "changed"}


def test_a_claim_corrected_or_rejected_counts_as_checked(tmp_path, fake_ocr):  # noqa: F811
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    review.decide_claim(db, "E01:ocr", "correct", BY, {"amount_paise": 2100000}, note="the picture shows 21,000")
    assert states(db) == {"E01:ocr": "corrected"}
    review.decide_claim(db, "E01:ocr", "reject", BY, note="not a payment of this case")
    assert states(db) == {"E01:ocr": "rejected"} and review.status(db).done


# ---------------------------------------------------------------- corrections and rejections of rows

def test_a_corrected_row_is_used_by_the_trail_and_the_reading_is_kept(c01):
    review.correct_row(c01, "E02:r11", {"amount_paise": 500000}, BY, note="the statement shows 5,000")
    res = pipeline.recompute(c01)
    assert c01.get("observations", "E02:r11").amount_paise == 600000                # the reading, unchanged
    cash = next(t for t in res.transfers if "E02:r11" in t.obs_ids)                # the row as corrected
    assert cash.amount_paise == 500000
    d = c01.decisions()[-1]
    assert d.old_value_json["amount_paise"] == 600000 and d.new_value_json == {"amount_paise": 500000}


def test_a_rejected_row_is_left_out_of_the_trail(c01):
    review.reject_row(c01, "E02:r11", BY, note="a bank charge, not a cash-out")
    res = pipeline.recompute(c01)
    assert not [t for t in res.transfers if t.from_entity == "999200000202" and t.exit_type is not None
                and "E02:r11" in t.obs_ids]


def test_a_correction_raises_the_revision(c01):
    before = c01.revision()
    review.correct_row(c01, "E02:r11", {"amount_paise": 500000}, BY)
    assert c01.revision() == before + 1


def test_a_row_decision_made_on_another_reading_is_not_used_and_says_so(c01):
    review.correct_row(c01, "E02:r11", {"amount_paise": 500000}, BY)
    o = c01.get("observations", "E02:r11")
    c01.put("observations", "E02:r11", o.model_copy(update={"amount_paise": 650000}), group="read")   # read again
    res = pipeline.recompute(c01)
    cash = next(t for t in res.transfers if "E02:r11" in t.obs_ids)
    assert cash.amount_paise == 650000
    k = [k for k in res.checks if k.code == CheckCode.SOURCES_DISAGREE and k.check_id.startswith("review-")]
    assert len(k) == 1 and "Rs 6,000" in k[0].message and "Rs 6,500" in k[0].message


def test_only_utr_amount_and_time_can_be_corrected(c01):
    with pytest.raises(ValueError, match="cannot be corrected"):
        review.correct_row(c01, "E02:r11", {"direction": "credit"}, BY)


# ---------------------------------------------------------------- reading only what is new (U2-09)

def test_reading_the_folder_again_reuses_every_file_and_flags_nothing(c01):
    before = {k.check_id for k in c01.all("checks")}
    new, reused = pipeline.read_new(c01, pipeline.case_files(CASES / "C01"))
    assert (new, reused) == (0, 4)
    assert not [k for k in c01.all("checks") if k.check_id not in before and k.code == CheckCode.DUPLICATE_FILE]


def test_only_a_new_file_is_added_and_read(c01, tmp_path):
    extra = tmp_path / "upload" / "note.txt"
    extra.parent.mkdir()
    extra.write_text("Officer's note: the complainant called at 14:00.", encoding="utf-8")
    rev = c01.revision()
    new, reused = pipeline.read_new(c01, [*pipeline.case_files(CASES / "C01"), extra])
    assert (new, reused) == (1, 4) and c01.revision() == rev + 1
    assert [e.file for e in c01.all("evidence")][-1] == "note.txt"


def test_the_same_bytes_under_another_name_are_still_a_duplicate(c01, tmp_path):
    copy = tmp_path / "upload" / "M1_copy.csv"
    copy.parent.mkdir()
    copy.write_bytes((CASES / "C01" / "statements" / "M1_axis.csv").read_bytes())
    new, reused = pipeline.read_new(c01, [copy])
    assert (new, reused) == (1, 0)
    assert [k for k in c01.all("checks") if k.code == CheckCode.DUPLICATE_FILE]


# ---------------------------------------------------------------- review B fixes (19 Dec)

def test_a_removed_statement_no_longer_makes_its_account_exact(c01):
    pipeline.confirm_proposed_seeds(c01, BY)
    res = pipeline.recompute(c01)
    m2 = next(a for a in res.splits["sequence"] if a.entity_id == "999200000202")
    assert m2.hold_kind.value == "exact"
    review.remove_file(c01, "E02", BY, "added by mistake")                        # M2's ICICI statement
    res = pipeline.recompute(c01)
    m2 = next(a for a in res.splits["sequence"] if a.entity_id == "999200000202")
    assert m2.hold_kind.value == "ceiling" and m2.observed_balance_paise is None
    assert "S-E02" not in {s.statement_id for s in review.statements_in_use(c01)}


def test_a_second_correction_keeps_the_first(c01):
    review.correct_row(c01, "E02:r11", {"amount_paise": 500000}, BY)
    review.correct_row(c01, "E02:r11", {"ts": "2026-11-14T12:05:00+05:30"}, BY)
    res = pipeline.recompute(c01)
    cash = next(t for t in res.transfers if "E02:r11" in t.obs_ids)
    assert cash.amount_paise == 500000 and cash.ts.isoformat() == "2026-11-14T12:05:00+05:30"


def test_a_correction_cannot_clear_the_amount_or_the_time(c01):
    for values in ({"amount_paise": None}, {"ts": None}, {"ts": "not a time"}, {"amount_paise": -5},
                   {"amount_paise": "500"}):
        with pytest.raises(ValueError):
            review.correct_row(c01, "E02:r11", values, BY)


def test_a_decision_needs_an_officer_name(c01):
    with pytest.raises(ValueError, match="officer"):
        review.confirm_statements(c01, "   ")
    with pytest.raises(ValueError, match="officer"):
        review.reject_row(c01, "E02:r11", "")


def test_a_row_decision_lapses_when_the_row_reads_another_direction_or_party(c01):
    review.reject_row(c01, "E02:r11", BY)
    o = c01.get("observations", "E02:r11")
    c01.put("observations", "E02:r11", o.model_copy(update={"counterparty_raw": "SOMEONE ELSE"}), group="read")
    res = pipeline.recompute(c01)
    assert [t for t in res.transfers if "E02:r11" in t.obs_ids]                    # the rejection no longer applies
