"""Tests for sakshya_trail.contracts (CONTRACTS v2.4; the v2.3 additions also in test_contracts_v23.py, the v2.4
additions at the end of this file).

Expected values here are written by hand from context/project/CONTRACTS.md and from the SOP
Annexure V Illustration 2 table (printed page 96 of 98); none is computed with the code under test.
"""

import hashlib
import json
import random
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from sakshya_trail import contracts as c

SHA = hashlib.sha256(b"SBI-01.pdf").hexdigest()
CODE_DIR = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- literal inputs (from CONTRACTS)

def source(**over):
    d = {"evidence_id": "E03", "file": "SBI-01.pdf", "sha256": SHA, "page": 1, "sheet": None,
         "row": 22, "line_start": None, "line_end": None, "bbox": None}
    d.update(over)
    return d


def observation(**over):
    d = {"obs_id": "O017", "case_id": "C01", "kind": "statement", "statement_owner": "ACC_SBI_1234",
         "direction": "debit", "utr": "412700000870", "amount_paise": 5000000,
         "ts": "2026-11-14T10:32:05+05:30",
         "counterparty_raw": "UPI/412700000870/mule1@okaxis/payment", "counterparty_upi": "mule1@okaxis",
         "counterparty_acct": None, "ts_ref": {"evidence_id": "E03", "column": "Txn Date", "row": 22},
         "value_date": "2026-11-14", "balance_after_paise": 12034500, "txn_type": "UPI",
         "exit_type": None, "status": "ok", "category": "case_transfer", "reversal_pair_id": None,
         "row_class": "trail", "row_class_conf": 0.9, "ai_read": False, "confirmed_by_officer": False,
         "statement_id": "S02", "row_index": 22, "block_id": None,
         "raw": {"utr": "412700000870", "amount": "50,000.00"},
         "field_sources": {"utr": source(), "amount_paise": source()},
         "fields_conf": {"utr": 1.0, "amount_paise": 1.0},
         "source": source(), "provenance": {"method": "parser", "model": None,
                                            "prompt_version": None, "cache_key": None}}
    d.update(over)
    return d


def transfer(**over):
    d = {"transfer_id": "T005", "case_id": "C01", "utr": "412700000870", "from_entity": "N01",
         "to_entity": "N04", "amount_paise": 5000000, "ts": "2026-11-14T10:32:05+05:30",
         "ts_ref": {"evidence_id": "E03", "column": "Txn Date", "row": 22},
         "txn_type": "UPI", "exit_type": None, "status": "ok",
         "order_key": ["2026-11-14T10:32:05+05:30", 22], "obs_ids": ["O017", "O042"],
         "sources": [source(), source(row=7)], "layer": 1, "layer_source": "report",
         "report_row_kind": "money_transfer_to", "report_disputed_paise": 5000000,
         "trail_report_match": "matched", "seen_in": "both"}
    d.update(over)
    return d


def entity(**over):
    d = {"entity_id": "N04", "accounts": ["ACC_AXIS_7788"], "upi_ids": ["mule1@okaxis"],
         "names": ["R. Kumar"], "bank": "Axis Bank", "party_class": "mule", "layer": 1,
         "party_class_conf": 0.9, "linked_by_utrs": ["412700000870"]}
    d.update(over)
    return d


def victim(**over):
    d = {"victim_id": "V1", "case_id": "C01", "name_label": "Victim 1", "complaint_evidence_id": "E01",
         "ncrp_ack_no": "31411240012345", "state": "Uttarakhand", "loss_gross_paise": 2000000,
         "loss_net_paise": 2000000, "loss_reasons": [], "already_restored_paise": 0,
         "seed_transfer_ids": ["T005"]}
    d.update(over)
    return d


# ---------------------------------------------------------------- field names exactly as in CONTRACTS

FIELDS = {
    "CaseMeta": "case_id display_name fir_no fir_year fir_date ncrp_ack_nos zero_fir e_zero_fir cnr police_station "
                "district state io_name io_rank offence_sections legal_basis revision",
    "ZeroFir": "is_zero_fir original_no transferring_ps",
    "Source": "evidence_id file sha256 page sheet row line_start line_end bbox",
    "TimeRef": "evidence_id column row",
    "Evidence": "evidence_id case_id file stored_path sha256 size_bytes added_at kind kind_conf kind_by "
                "status exif_json dhash",
    "Statement": "statement_id evidence_id owner_acct bank period_start period_end opening_balance_paise "
                 "closing_balance_paise row_count layout",
    "Observation": "obs_id case_id kind statement_owner claim_payer_upi claim_payer_acct direction utr "
                   "amount_paise ts counterparty_raw counterparty_upi counterparty_acct ts_ref value_date "
                   "balance_after_paise txn_type exit_type status category reversal_pair_id row_class "
                   "row_class_conf ai_read confirmed_by_officer statement_id row_index block_id "
                   "report_layer report_row_kind report_disputed_paise raw field_sources fields_conf "
                   "source provenance",
    "Provenance": "method model prompt_version cache_key",
    "Victim": "victim_id case_id name_label complaint_evidence_id ncrp_ack_no state loss_gross_paise "
              "loss_net_paise loss_reasons already_restored_paise seed_transfer_ids",
    "Entity": "entity_id accounts upi_ids names bank party_class layer party_class_conf linked_by_utrs",
    "Transfer": "transfer_id case_id utr from_entity to_entity amount_paise ts ts_ref txn_type exit_type "
                "status order_key obs_ids sources layer layer_source report_row_kind "
                "report_disputed_paise trail_report_match seen_in",
    "Lot": "source amount_paise ts via_transfer",
    "AccountSplit": "case_id revision rule entity_id composition hold_paise hold_kind "
                    "observed_balance_paise cashed_out working sources assumed_via",
    "VictimShare": "case_id revision rule victim_id per_account total_paise cashed_out_paise ceiling_paise",
    "NextNotice": "case_id revision rule entity_id bank ceiling_paise per_victim utrs transfer_ids sources",
    "ActionItem": "case_id revision rule rank entity_id bank amount_paise kind last_arrival_ts "
                  "paper_needed draft_id sources",
    "Check": "check_id case_id revision stage code severity message likely_cause what_to_do expected "
             "observed obs_ids transfer_ids entity_ids sources confidence",
    "Decision": "decision_id case_id revision target_type target_id action old_value_json new_value_json "
                "note decided_at decided_by",
    "HoldCandidate": "hc_id case_id revision rule entity_id amount_paise hold_kind supporting_transfers status "
                     "stale_reason",
    "Draft": "draft_id case_id revision paper_type legal_basis language from_approved filled gaps "
             "verify_marks status body_path",
    "ProcessLogEntry": "seq ts case_id revision step actor action counts files duration_ms warnings "
                       "plain_en provenance prev_hash",
    "Counts": "in kept dropped unsure",
    "TruthFile": "case_id victims file_kinds transfers row_classes party_classes splits next_notices "
                 "action_order planted fields sop_illustration",
    "TruthTransfer": "utr from to amount_paise",
    "TruthRowClass": "file row class",
    "TruthPartyClass": "account_or_upi class layer",
    # the nested shapes and the truth file parts (review 17 Dec: every model is listed)
    "CaseRevision": "case_id revision",
    "SourceAmount": "source amount_paise",
    "CashedOut": "source amount_paise transfer_id exit_type",
    "EntityAmount": "entity_id amount_paise",
    "VictimAmount": "victim_id amount_paise",
    "FileRef": "evidence_id sha256",
    "TruthVictim": "victim_id loss_gross_paise loss_net_paise seed_utrs",
    "TruthFileKind": "file kind",
    "TruthHold": "account_or_upi hold_paise hold_kind",
    "TruthShare": "victim_id total_paise",
    "TruthRuleSplit": "holds shares",
    "TruthSplits": "sequence pro_rata",
    "TruthNextNotice": "account_or_upi ceiling_paise",
    "TruthPlanted": "id kind file expect_check is_decoy",
    "TruthField": "file utr amount_paise payer payee ts",
    "OcrWord": "text bbox conf",
    "OcrResult": "text words",
    "ScreenReading": "evidence_id case_id sha256 layout layout_why status engine engine_model seconds from_cache "
                     "lines extras list_rows claim_ids notes",
}

# Fields that may be left out: the `|null` fields of CONTRACTS, plus legal_basis (CONTRACTS gives its default)
# AccountSplit.assumed_via (v2.3, defaults to [] so v2.2 stores still load) and Evidence.dhash (v2.4, null).
# Everything else is required ("every other field is required"), lists and dicts included.
OPTIONAL = {
    "CaseMeta": "display_name zero_fir cnr legal_basis",
    "Source": "page sheet row line_start line_end bbox",
    "TimeRef": "column row",
    "Evidence": "kind kind_conf kind_by exif_json dhash",
    "Statement": "opening_balance_paise closing_balance_paise",
    "Observation": "statement_owner claim_payer_upi claim_payer_acct direction utr amount_paise ts "
                   "counterparty_raw counterparty_upi counterparty_acct ts_ref value_date balance_after_paise "
                   "txn_type exit_type category reversal_pair_id row_class row_class_conf statement_id "
                   "row_index block_id report_layer report_row_kind report_disputed_paise",
    "Provenance": "model prompt_version cache_key",
    "Victim": "complaint_evidence_id",
    "Entity": "bank layer",
    "Transfer": "utr ts_ref exit_type layer layer_source report_row_kind report_disputed_paise",
    "Lot": "ts via_transfer",
    "AccountSplit": "observed_balance_paise assumed_via",
    "HoldCandidate": "stale_reason",
    "ScreenReading": "status engine engine_model",
    "NextNotice": "bank",
    "ActionItem": "bank draft_id",
    "ProcessLogEntry": "prev_hash",
    "TruthPartyClass": "layer",
    "TruthField": "utr amount_paise payer payee ts",
    "TruthFile": "sop_illustration",
}


@pytest.mark.parametrize("name", sorted(FIELDS))
def test_json_field_names_are_exactly_the_contract_names(name):
    model = getattr(c, name)
    json_names = [f.alias or n for n, f in model.model_fields.items()]
    assert json_names == FIELDS[name].split()


def test_every_model_is_listed_with_its_contract_fields():
    assert set(FIELDS) == set(c.ALL_MODELS)


@pytest.mark.parametrize("name", sorted(FIELDS))
def test_only_null_marked_fields_may_be_left_out(name):
    model = getattr(c, name)
    optional = {f.alias or n for n, f in model.model_fields.items() if not f.is_required()}
    assert optional == set(OPTIONAL.get(name, "").split())


ENUMS = {
    "EvidenceKind": "statement trail_report ncrp_complaint screenshot chat kyc cdr ip_log other",
    "KindBy": "structure ai officer",
    "EvidenceStatus": "ok password_pending unreadable",
    "ObservationKind": "statement trail_report claim",
    "Direction": "debit credit",
    "TxnType": "UPI IMPS NEFT RTGS CASH ATM AEPS POS CHEQUE OTHER",
    "ExitType": "atm aeps pos cheque crypto bank_charge",
    "Category": "victim_credit other_credit case_transfer cashout bank_charge interest reversal "
                "paid_back_to_victim already_restored",
    "TxnStatus": "ok reversed failed",
    "RowClass": "trail genuine unrelated",
    "ProvenanceMethod": "parser ocr_rules cache local_model cloud_model officer",
    "PartyClass": "victim mule genuine wallet_gateway intermediary merchant_end_use cashout_point",
    "TrailReportMatch": "matched no_statement mismatch not_in_report",
    "SeenIn": "both report_only statement_only",
    "LayerSource": "report inferred",
    "ReportRowKind": "money_transfer_to withdrawal_through_atm withdrawal_through_pos "
                     "cash_withdrawal_through_cheque aeps transaction_put_on_hold other "
                     "others_less_than_500 wrong_transaction old_transaction",
    "Rule": "sequence pro_rata",
    "HoldKind": "exact ceiling",
    "PaperNeeded": "hold_notice next_bank_notice s106_3_report",
    "CheckStage": "reading trail split system",
    "Severity": "serious warn info",
    "DecisionTargetType": "evidence_kind observation statement_reading row_class party_class genuine seed "
                          "rule_choice row_order hold draft",
    "DecisionAction": "accept reject correct approve confirm confirm_seed choose_rule reorder",
    "HoldCandidateStatus": "proposed approved rejected stale",
    "PaperType": "s106_notice seizure_report_magistrate s63_part_a s107_application s94_notice "
                 "next_bank_notice mrm_restoration_note io_report_to_court grievance_reply "
                 "chargesheet_annexure lok_adalat_list case_diary process_report hold_release_request",
    "DraftStatus": "draft provisional stale",
    "LegalBasis": "s106_seizure s107_attachment",
    "Actor": "system officer",
    "SopIllustration": "annex5_ill1 annex5_ill2",
    "ScreenLayout": "payment_app sms_alert chat_instruction transaction_list unknown",
    "ScreenStatus": "success failed reversed pending",
}


@pytest.mark.parametrize("name", sorted(ENUMS))
def test_enum_values_are_exactly_the_contract_values(name):
    assert [m.value for m in getattr(c, name)] == ENUMS[name].split()


def test_check_codes_include_the_five_named_in_contracts():
    named = {"CLAIM_NOT_FOUND", "CLAIM_MISMATCH", "TIME_GAP", "HASH_CHANGED", "BALANCE_BREAK"}
    assert named <= {m.value for m in c.CheckCode}
    assert all(m.value == m.value.upper() for m in c.CheckCode)


# CONTRACTS "Codes" line (v2.2, with the v2.4 additions), in its order (reading, trail, split, system).
CHECK_CODES = (
    "BALANCE_BREAK HASH_CHANGED FILE_KIND_UNSURE FILE_UNREADABLE PASSWORD_PENDING UNKNOWN_LAYOUT "
    "AI_VALUE_NOT_IN_SOURCE OCR_LOW_CONFIDENCE DUPLICATE_FILE STATEMENT_OVERLAP PERIOD_NOT_COVERED "
    "DATE_ONLY_ORDER OVERDRAFT OPENING_BALANCE_ASSUMED PICTURE_EDIT_SIGNS PICTURE_REUSED "
    "CLAIM_NOT_FOUND CLAIM_MISMATCH TIME_GAP REPORT_ROW_NO_STATEMENT UTR_NEAR_MISS AMOUNT_MISMATCH "
    "ACCOUNT_MISMATCH SOURCES_DISAGREE MASKED_ACCOUNT_PARTIAL REVERSED_OR_FAILED REVERSAL_UNPAIRED "
    "AMBIGUOUS_MATCH LOOP_DETECTED NOT_IN_REPORT LAYER_INFERRED SEED_PROPOSED SEED_TOTAL_MISMATCH "
    "PAID_BACK_TO_VICTIM UTR_CLAIMED_TWICE "
    "CONSERVATION_BREAK HOLD_ABOVE_BALANCE SHARE_ABOVE_LOSS SHARES_ABOVE_FROZEN BALANCE_GAP SHARE_CAPPED "
    "OTHER_MONEY VICTIM_PAYMENT_NOT_SEED TIE_ORDER_CHANGES_SHARE REPORT_HOLD_DIFFERS DISPUTED_VS_COMPUTED "
    "ACCOUNT_IN_OTHER_CASE "
    "MODULE_ERROR"
)


def test_check_codes_are_exactly_the_contract_catalogue_in_its_order():
    assert [m.value for m in c.CheckCode] == CHECK_CODES.split()


# ---------------------------------------------------------------- JSON round trip

def test_every_model_has_a_sample_and_every_sample_round_trips_through_json():
    samples = c.sample_instances()
    assert {type(s).__name__ for s in samples} == set(c.ALL_MODELS)
    for s in samples:
        text = s.model_dump_json()
        again = type(s).model_validate_json(text)
        assert again == s, type(s).__name__
        assert again.model_dump_json() == text, type(s).__name__


def test_keyword_named_fields_serialise_under_their_contract_names():
    counts = c.Counts.model_validate({"in": 14, "kept": 12, "dropped": 2, "unsure": 0})
    assert json.loads(counts.model_dump_json()) == {"in": 14, "kept": 12, "dropped": 2, "unsure": 0}
    t = c.TruthTransfer.model_validate({"utr": "412700000870", "from": "ACC_SBI_1234",
                                        "to": "mule1@okaxis", "amount_paise": 2000000})
    assert json.loads(t.model_dump_json())["from"] == "ACC_SBI_1234"
    rc = c.TruthRowClass.model_validate({"file": "AXIS-02.csv", "row": 7, "class": "genuine"})
    assert json.loads(rc.model_dump_json())["class"] == "genuine"


def test_contract_example_observation_and_transfer_validate_and_keep_their_values():
    o = c.Observation.model_validate(observation())
    assert o.amount_paise == 5000000 and o.ts.utcoffset() == timedelta(hours=5, minutes=30)
    assert o.value_date == date(2026, 11, 14)
    t = c.Transfer.model_validate(transfer())
    assert t.order_key[1] == 22 and t.layer == 1


# ---------------------------------------------------------------- amounts are int paise, never float

@pytest.mark.parametrize("bad", [5000000.0, 50000.5, "5000000", True])
def test_amount_rejects_float_text_and_bool_from_python(bad):
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(amount_paise=bad))


@pytest.mark.parametrize("bad", ["5000000.0", "50000.5", '"5000000"', "true"])
def test_amount_rejects_float_text_and_bool_from_json(bad):
    text = json.dumps(observation()).replace('"amount_paise": 5000000', f'"amount_paise": {bad}')
    assert f'"amount_paise": {bad}' in text
    with pytest.raises(ValidationError):
        c.Observation.model_validate_json(text)


def test_amount_assignment_after_creation_is_validated():
    o = c.Observation.model_validate(observation())
    with pytest.raises(ValidationError):
        o.amount_paise = 1.5


def test_amounts_that_are_not_balances_cannot_be_negative():
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(amount_paise=-100))
    with pytest.raises(ValidationError):
        c.Transfer.model_validate(transfer(amount_paise=-1))


def test_balances_may_be_negative_for_overdraft():
    o = c.Observation.model_validate(observation(balance_after_paise=-50000))
    assert o.balance_after_paise == -50000


def test_revision_and_row_numbers_reject_float():
    with pytest.raises(ValidationError):
        c.Transfer.model_validate(transfer(order_key=["2026-11-14T10:32:05+05:30", 22.0]))
    with pytest.raises(ValidationError):
        c.Source.model_validate(source(row=22.0))


# ---------------------------------------------------------------- times carry +05:30

def test_naive_time_is_rejected_from_python_and_json():
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(ts=datetime(2026, 11, 14, 10, 32, 5)))
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(ts="2026-11-14T10:32:05"))


@pytest.mark.parametrize("bad", ["2026-11-14T05:02:05Z", "2026-11-14T10:32:05+05:00",
                                 "2026-11-14T05:02:05+00:00"])
def test_time_with_another_offset_is_rejected_even_if_same_instant(bad):
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(ts=bad))


def test_ist_times_are_accepted_from_text_fixed_offset_and_zoneinfo():
    for ts in ["2026-11-14T10:32:05+05:30",
               datetime(2026, 11, 14, 10, 32, 5, tzinfo=timezone(timedelta(hours=5, minutes=30))),
               datetime(2026, 11, 14, 10, 32, 5, tzinfo=ZoneInfo("Asia/Kolkata"))]:
        o = c.Observation.model_validate(observation(ts=ts))
        assert json.loads(o.model_dump_json())["ts"] == "2026-11-14T10:32:05+05:30"


def test_every_time_field_checks_the_offset():
    with pytest.raises(ValidationError):
        c.Transfer.model_validate(transfer(order_key=["2026-11-14T10:32:05Z", 22]))
    sample = next(s for s in c.sample_instances() if isinstance(s, c.ProcessLogEntry))
    with pytest.raises(ValidationError):
        sample.ts = datetime(2026, 12, 17, 23, 0, tzinfo=UTC)


# ---------------------------------------------------------------- shapes and formats

def test_unknown_field_is_rejected():
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(amount=5000000))


def test_sha256_must_be_64_lowercase_hex():
    for bad in ["9f2c...e81", SHA.upper(), SHA[:-1]]:
        with pytest.raises(ValidationError):
            c.Source.model_validate(source(sha256=bad))


def test_ncrp_acknowledgement_is_14_digits_and_cnr_16_characters():
    sample = next(s for s in c.sample_instances() if isinstance(s, c.CaseMeta))
    data = sample.model_dump(mode="json")
    for bad in ["3141124001234", "3141124001234X"]:
        with pytest.raises(ValidationError):
            c.CaseMeta.model_validate({**data, "ncrp_ack_nos": [bad]})
    with pytest.raises(ValidationError):
        c.CaseMeta.model_validate({**data, "cnr": "UKDD01000123202"})
    assert c.CaseMeta.model_validate({**data, "cnr": None}).cnr is None


def test_case_meta_legal_basis_defaults_to_s106_seizure():
    sample = next(s for s in c.sample_instances() if isinstance(s, c.CaseMeta))
    data = sample.model_dump(mode="json")
    data.pop("legal_basis")
    assert c.CaseMeta.model_validate(data).legal_basis == c.LegalBasis.s106_seizure


def test_bbox_is_four_pixels_with_corners_in_order():
    assert c.Source.model_validate(source(row=None, page=None, bbox=[10, 20, 110, 40])).bbox == (10, 20, 110, 40)
    with pytest.raises(ValidationError):
        c.Source.model_validate(source(bbox=[110, 20, 10, 40]))


def test_line_end_needs_line_start_before_it():
    with pytest.raises(ValidationError):
        c.Source.model_validate(source(line_start=9, line_end=4))
    with pytest.raises(ValidationError):
        c.Source.model_validate(source(line_start=None, line_end=4))


def test_ai_provenance_must_name_model_and_prompt_version_and_cache_its_key():
    with pytest.raises(ValidationError):
        c.Provenance.model_validate({"method": "local_model", "model": None, "prompt_version": "p1",
                                     "cache_key": None})
    with pytest.raises(ValidationError):
        c.Provenance.model_validate({"method": "cache", "model": "qwen2.5:3b", "prompt_version": "p1",
                                     "cache_key": None})
    ok = c.Provenance.model_validate({"method": "cache", "model": "qwen2.5:3b", "prompt_version": "p1",
                                      "cache_key": "abc"})
    assert ok.method == c.ProvenanceMethod.cache


def test_victim_entity_is_never_placed_in_a_layer():
    with pytest.raises(ValidationError):
        c.Entity.model_validate(entity(party_class="victim", layer=1))
    assert c.Entity.model_validate(entity(party_class="victim", layer=None)).layer is None


def test_victim_id_cannot_be_a_reserved_lot_tag():
    for tag in ["genuine", "other"]:
        with pytest.raises(ValidationError):
            c.Victim.model_validate(victim(victim_id=tag))


def test_transfer_layer_and_layer_source_come_together():
    with pytest.raises(ValidationError):
        c.Transfer.model_validate(transfer(layer=1, layer_source=None))
    with pytest.raises(ValidationError):
        c.Transfer.model_validate(transfer(layer=None, layer_source="report"))
    assert c.Transfer.model_validate(transfer(layer=None, layer_source=None)).layer is None


def test_field_sources_and_confidences_only_name_observation_fields():
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(field_sources={"amount": source()}))
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(fields_conf={"utrr": 1.0}))


def test_claims_and_report_rows_have_no_statement_owner_and_report_fields_only_on_report_rows():
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(kind="claim"))
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(report_layer=2))
    claim = c.Observation.model_validate(observation(
        kind="claim", statement_owner=None, statement_id=None, row_index=None,
        claim_payer_upi="victim@oksbi", block_id="B1"))
    assert claim.claim_payer_upi == "victim@oksbi"
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(claim_payer_acct="ACC_X"))


def test_confidence_is_between_0_and_1():
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(row_class_conf=1.2))


# ---------------------------------------------------------------- largest remainder

def test_largest_remainder_reproduces_sop_annexure_v_illustration_2_to_the_paisa():
    # Balance 2,06,543 split over credits V 85,326 W 38,443 X 50,000 Y 50,000 Z 30,000 (paise).
    shares = c.largest_remainder(20654300, [8532600, 3844300, 5000000, 5000000, 3000000])
    assert shares == [6944697, 3128882, 4069508, 4069508, 2441705]   # 69,446.97 31,288.82 40,695.08 x2 24,417.05


def test_largest_remainder_ties_go_to_the_earlier_position():
    assert c.largest_remainder(1, [1, 1]) == [1, 0]
    assert c.largest_remainder(2, [1, 1, 1]) == [1, 1, 0]


def test_largest_remainder_gives_zero_weight_nothing():
    assert c.largest_remainder(3, [0, 5]) == [0, 3]
    assert c.largest_remainder(7, [5, 0, 5]) == [4, 0, 3]


def test_largest_remainder_sum_is_exact_and_each_share_within_one_paisa_of_its_exact_value():
    rnd = random.Random(20261217)
    for _ in range(2000):
        n = rnd.randint(1, 9)
        weights = [rnd.choice([0, rnd.randint(1, 10**9)]) for _ in range(n)]
        if sum(weights) == 0:
            weights[0] = 1
        total = rnd.randint(0, 10**10)
        shares = c.largest_remainder(total, weights)
        assert sum(shares) == total
        s = sum(weights)
        for w, got in zip(weights, shares, strict=True):
            floor = total * w // s
            assert floor <= got <= floor + 1


@pytest.mark.parametrize("total, weights", [(100.0, [1, 2]), (100, [1.0, 2]), (True, [1]),
                                            (100, [True, 1]), (-1, [1]), (100, [-1, 2])])
def test_largest_remainder_rejects_floats_bools_and_negatives(total, weights):
    with pytest.raises((TypeError, ValueError)):
        c.largest_remainder(total, weights)


def test_largest_remainder_cannot_split_money_over_no_weight():
    assert c.largest_remainder(0, [0, 0]) == [0, 0]
    assert c.largest_remainder(0, []) == []
    with pytest.raises(ValueError):
        c.largest_remainder(5, [0, 0])
    with pytest.raises(ValueError):
        c.largest_remainder(5, [])


# ---------------------------------------------------------------- review fixes (GPT 6.3 Astra review, 17 Dec)

def sample(model):
    return next(s for s in c.sample_instances() if isinstance(s, model))


@pytest.mark.parametrize("bad", [1.0, Decimal("1"), "1", True])
def test_amount_rules_hold_even_if_a_caller_switches_strict_mode_off(bad):
    with pytest.raises(ValidationError):
        c.Lot.model_validate({"source": "V1", "amount_paise": bad}, strict=False)


def test_amount_rejects_decimal():
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(amount_paise=Decimal("5000000")))


def test_an_unchecked_copy_is_checked_again_when_validated_or_nested():
    tf = sample(c.TruthField)
    bad = tf.model_copy(update={"amount_paise": 1.5})        # pydantic does not check model_copy updates
    with pytest.raises(ValidationError):
        c.TruthField.model_validate(bad)
    truth = sample(c.TruthFile)
    with pytest.raises(ValidationError):
        c.TruthFile.model_validate({**truth.model_dump(), "fields": [bad]})


def test_a_rejected_assignment_leaves_the_object_unchanged():
    t = c.Transfer.model_validate(transfer())
    with pytest.raises(ValidationError):
        t.layer_source = None                                # layer=1 stays, so this breaks "both or none"
    assert t.layer == 1 and t.layer_source == c.LayerSource.report
    assert c.Transfer.model_validate(t.model_dump()) == t


@pytest.mark.parametrize("field, bad", [("confirmed_by_officer", "yes"), ("ai_read", 1), ("ai_read", "false")])
def test_booleans_are_not_coerced(field, bad):
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(**{field: bad}))


@pytest.mark.parametrize("bad", [0, "2026-11-14T00:00:00+06:00", "14/11/2026",
                                 datetime(2026, 11, 14, tzinfo=timezone(timedelta(hours=5, minutes=30)))])
def test_dates_are_plain_calendar_dates(bad):
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(value_date=bad))
    cm = sample(c.CaseMeta).model_dump(mode="json")
    with pytest.raises(ValidationError):
        c.CaseMeta.model_validate({**cm, "fir_date": bad})


def test_dates_accept_yyyy_mm_dd_from_python_and_json():
    assert c.Observation.model_validate(observation(value_date=date(2026, 11, 14))).value_date == date(2026, 11, 14)
    text = json.dumps(observation(value_date="2026-11-14"))
    assert c.Observation.model_validate_json(text).value_date == date(2026, 11, 14)


def test_zero_fir_object_needs_its_original_number_and_transferring_station():
    with pytest.raises(ValidationError):
        c.ZeroFir(is_zero_fir=True)


@pytest.mark.parametrize("make", [
    lambda: c.VictimAmount(victim_id="genuine", amount_paise=100),
    lambda: c.TruthShare(victim_id="other", total_paise=100),
    lambda: c.TruthVictim(victim_id="genuine", loss_gross_paise=1, loss_net_paise=1, seed_utrs=[]),
    lambda: c.VictimShare(case_id="C01", revision=0, rule="sequence", victim_id="other", per_account=[],
                          total_paise=0, cashed_out_paise=0, ceiling_paise=0),
])
def test_reserved_lot_tags_are_never_victim_ids_anywhere(make):
    with pytest.raises(ValidationError):
        make()


@pytest.mark.parametrize("payload", [{"balance_paise": 1.5}, {"amount_paise": True}, {"x": {"hold_paise": "100"}},
                                     {"ts": "2026-01-01T00:00:00Z"}, {"decided_ts": "2026-01-01T10:00:00"},
                                     {"rows": [{"added_at": "2026-11-14T10:32:05+05:00"}]}])
def test_json_payloads_follow_the_paise_and_time_rules(payload):
    with pytest.raises(ValidationError):
        c.Check.model_validate({**sample(c.Check).model_dump(), "observed": payload})
    with pytest.raises(ValidationError):
        c.Decision.model_validate({**sample(c.Decision).model_dump(), "new_value_json": payload})


def test_json_payloads_accept_paise_lists_ist_times_and_free_text():
    ok = {"shares_paise": [1, 2], "ts": "2026-11-14T10:32:05+05:30", "note": "1.5 lakh", "conf": 0.9}
    assert c.Check.model_validate({**sample(c.Check).model_dump(), "expected": ok}).expected == ok


def test_truth_victim_is_never_placed_in_a_layer():
    with pytest.raises(ValidationError):
        c.TruthPartyClass.model_validate({"account_or_upi": "ACC_SBI_1234", "class": "victim", "layer": 1})


def test_cnr_is_stored_in_capitals():
    cm = sample(c.CaseMeta).model_dump(mode="json")
    assert c.CaseMeta.model_validate({**cm, "cnr": "ukdd010001232026"}).cnr == "UKDD010001232026"


def test_an_observation_time_always_says_where_it_came_from():
    with pytest.raises(ValidationError):
        c.Observation.model_validate(observation(ts_ref=None))
    assert c.Observation.model_validate(observation(ts=None, ts_ref=None)).ts is None


def test_self_checks_still_catch_a_broken_split_under_python_dash_o():
    code = ("import sakshya_trail.contracts as c\n"
            "c.largest_remainder = lambda total, weights: []\n"
            "print(sorted(name for name, ok, _ in c.self_check() if not ok))")
    r = subprocess.run([sys.executable, "-O", "-c", code], cwd=CODE_DIR, capture_output=True, text=True,
                       timeout=120)
    assert "largest_remainder" in r.stdout, r.stdout + r.stderr


# ---------------------------------------------------------------- v2.4 additions (build brief of 23 Dec, section 1)

V23_EVIDENCE = {"evidence_id": "E07", "case_id": "C01", "file": "UPI-02.png",
                "stored_path": "runs/C01/evidence/E07_UPI-02.png", "sha256": SHA, "size_bytes": 48213,
                "added_at": "2026-11-14T10:32:05+05:30", "kind": "screenshot", "kind_conf": 1.0,
                "kind_by": "structure", "status": "ok", "exif_json": None}       # a v2.3 record: no dhash


def test_version_is_2_4():
    assert c.CONTRACTS_VERSION == "2.4"


def test_the_three_new_check_codes_exist_with_their_contract_names():
    assert c.CheckCode.PICTURE_EDIT_SIGNS == "PICTURE_EDIT_SIGNS"
    assert c.CheckCode.PICTURE_REUSED == "PICTURE_REUSED"
    assert c.CheckCode.UTR_CLAIMED_TWICE == "UTR_CLAIMED_TWICE"


@pytest.mark.parametrize("code", ["PICTURE_EDIT_SIGNS", "PICTURE_REUSED", "UTR_CLAIMED_TWICE"])
def test_a_warn_check_with_a_new_code_validates_and_round_trips(code):
    k = c.Check.model_validate({**sample(c.Check).model_dump(), "code": code, "severity": "warn"})
    assert k.code == c.CheckCode(code) and k.severity == c.Severity.warn
    assert c.Check.model_validate_json(k.model_dump_json()) == k


def test_hold_release_request_is_a_paper_type():
    assert c.PaperType.hold_release_request == "hold_release_request"
    d = c.Draft.model_validate({**sample(c.Draft).model_dump(), "paper_type": "hold_release_request"})
    assert d.paper_type == c.PaperType.hold_release_request


def test_evidence_dhash_defaults_to_null():
    assert sample(c.Evidence).dhash is None
    assert c.Evidence.model_validate(V23_EVIDENCE).dhash is None


def test_evidence_dhash_is_16_lowercase_hex_and_round_trips():
    e = c.Evidence.model_validate({**V23_EVIDENCE, "dhash": "0f1e2d3c4b5a6978"})
    assert e.dhash == "0f1e2d3c4b5a6978"
    assert c.Evidence.model_validate_json(e.model_dump_json()) == e


@pytest.mark.parametrize("bad", ["", "0F1E2D3C4B5A6978", "0f1e2d3c4b5a697", "0f1e2d3c4b5a69780", "0f1e2d3c4b5a697g",
                                 1234567890123456])
def test_evidence_dhash_rejects_anything_else(bad):
    with pytest.raises(ValidationError):
        c.Evidence.model_validate({**V23_EVIDENCE, "dhash": bad})


def test_a_v23_evidence_record_still_loads_from_json():
    e = c.Evidence.model_validate_json(json.dumps(V23_EVIDENCE))
    assert e.dhash is None and e.file == "UPI-02.png"


def test_an_older_sqlite_store_with_evidence_without_dhash_still_loads(tmp_path):
    from sakshya_trail.store import Store
    with Store("C01", tmp_path) as db:                    # written the way a v2.3 store wrote it: no dhash key
        with db.con:
            db.con.execute("INSERT INTO records VALUES (?, ?, ?, ?)",
                           ("evidence", "", "E07", json.dumps(V23_EVIDENCE)))
    with Store("C01", tmp_path) as db:
        [e] = db.all("evidence")
        assert e.dhash is None and e.evidence_id == "E07"
        assert db.get("evidence", "E07") == e
        db.put("evidence", "E07", e.model_copy(update={"dhash": "0f1e2d3c4b5a6978"}))
        assert db.get("evidence", "E07").dhash == "0f1e2d3c4b5a6978"


# ---------------------------------------------------------------- the module's own self-checks

def test_module_self_checks_pass_when_run_as_a_script():
    r = subprocess.run([sys.executable, "-m", "sakshya_trail.contracts"], cwd=CODE_DIR,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "FAIL" not in r.stdout
    assert "largest_remainder" in r.stdout and "round trip" in r.stdout
