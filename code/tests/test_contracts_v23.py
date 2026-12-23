"""CONTRACTS v2.3 additions (leader decisions #34, #38, #20 and the screenshot reading the app shows)."""

from datetime import datetime

import pytest
from pydantic import ValidationError

from sakshya_trail import contracts as c

T = datetime(2026, 11, 14, 10, 32, tzinfo=c.IST)
SEED = {"victim_id": "V1", "ack": "31411240012345", "utr": "435100000001", "amount_paise": 2000000,
        "from_entity": "N01", "to_entity": "N04"}


def sample(model):
    return next(x for x in c.sample_instances() if type(x) is model)


def seed_decision(value, action=c.DecisionAction.confirm_seed):
    return c.Decision(decision_id="D001", case_id="C01", revision=1, target_type=c.DecisionTargetType.seed,
                      target_id="T001", action=action, old_value_json=None, new_value_json=value, note="",
                      decided_at=T, decided_by="SI Synthetic")


def test_version_is_2_3_or_later():
    # v2.4 (23 Dec) adds to v2.3 only, so every v2.3 test here still holds; the exact version is in test_contracts.py
    assert tuple(int(p) for p in c.CONTRACTS_VERSION.split(".")) >= (2, 3)


# ---------------------------------------------------------------- #34 seed confirmation keys

def test_seed_confirmation_with_exactly_the_six_keys_is_valid():
    assert seed_decision(SEED).new_value_json == SEED
    assert c.SEED_KEYS == ("victim_id", "ack", "utr", "amount_paise", "from_entity", "to_entity")


def test_seed_confirmation_may_carry_no_ack_or_no_utr():
    assert seed_decision({**SEED, "ack": None, "utr": None}).new_value_json["ack"] is None


@pytest.mark.parametrize("bad", [
    {k: v for k, v in SEED.items() if k != "utr"},          # a key missing
    {**SEED, "note": "extra"},                               # an extra key
    {**SEED, "ack": "3141124001"},                           # ack not 14 digits
    {**SEED, "victim_id": ""},                               # empty victim
    {**SEED, "from_entity": None},                           # sender missing
    {**SEED, "amount_paise": -5},                            # negative amount
    {**SEED, "amount_paise": 20000.0},                       # not whole paise
    "V1",                                                    # not an object
])
def test_seed_confirmation_with_other_keys_or_bad_values_is_rejected(bad):
    with pytest.raises(ValidationError):
        seed_decision(bad)


def test_rejecting_a_seed_needs_no_keys():
    assert seed_decision(None, action=c.DecisionAction.reject).new_value_json is None


# ---------------------------------------------------------------- #38 display name

def meta(**over):
    d = dict(case_id="C01", fir_no="0142", fir_year=2026, fir_date="2026-11-15", ncrp_ack_nos=["31411240012345"],
             e_zero_fir=False, police_station="Cyber PS Dehradun", district="Dehradun", state="Uttarakhand",
             io_name="Synthetic IO", io_rank="Sub-Inspector", offence_sections=["318(4) BNS"], revision=0)
    d.update(over)
    return c.CaseMeta.model_validate(d)


def test_display_name_is_kept_and_shown():
    m = meta(display_name="UPI fraud, Dehradun, FIR 0142/2026")
    assert m.display_name == "UPI fraud, Dehradun, FIR 0142/2026"
    assert c.case_title(m) == "UPI fraud, Dehradun, FIR 0142/2026"


def test_a_case_without_display_name_still_loads_and_gets_a_plain_title():
    m = meta()
    assert m.display_name is None
    assert c.case_title(m) == "FIR 0142/2026, Cyber PS Dehradun"


def test_display_name_cannot_be_blank():
    with pytest.raises(ValidationError):
        meta(display_name="  ")


# ---------------------------------------------------------------- #20 assumption behind an exact hold

def test_account_split_names_the_accounts_its_victim_split_rests_on():
    a = sample(c.AccountSplit).model_copy(update={"assumed_via": ["N07"]})
    assert c.AccountSplit.model_validate(a.model_dump()).assumed_via == ["N07"]


def test_a_v2_2_account_split_without_assumed_via_still_loads():
    old = sample(c.AccountSplit).model_dump()
    old.pop("assumed_via")
    assert c.AccountSplit.model_validate(old).assumed_via == []


# ---------------------------------------------------------------- hold staleness reason

def test_a_stale_hold_candidate_says_why():
    h = sample(c.HoldCandidate).model_copy(update={"status": c.HoldCandidateStatus.stale,
                                                     "stale_reason": "now Rs 6,000 (was Rs 4,000)"})
    assert c.HoldCandidate.model_validate(h.model_dump()).stale_reason.startswith("now")


# ---------------------------------------------------------------- screenshot reading

def test_screen_reading_sample_round_trips():
    s = sample(c.ScreenReading)
    assert c.ScreenReading.model_validate_json(s.model_dump_json()) == s


def test_screen_reading_layouts_and_statuses_are_the_ocr_rule_words():
    assert [m.value for m in c.ScreenLayout] == ["payment_app", "sms_alert", "chat_instruction",
                                                  "transaction_list", "unknown"]
    assert [m.value for m in c.ScreenStatus] == ["success", "failed", "reversed", "pending"]


def test_screen_reading_seconds_cannot_be_negative():
    s = sample(c.ScreenReading).model_dump()
    with pytest.raises(ValidationError):
        c.ScreenReading.model_validate({**s, "seconds": -1.0})
