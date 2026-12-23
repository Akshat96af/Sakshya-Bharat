"""Sakshya-Trail shared data shapes: CONTRACTS v2.4 as Pydantic v2 models and enums.

Readable version: docs/features/data-contracts.md. Field and enum names here are exactly the names
written there. If the two ever disagree, raise it with the leader; do not quietly change one side.

What the models enforce (shapes and formats only):
- amounts are integer paise: float, Decimal, bool and numeric text are rejected, even when a caller
  passes strict=False; only balances may be negative
- times are timezone-aware with the +05:30 offset (IST); naive times and other offsets are rejected
- dates are plain YYYY-MM-DD calendar dates; booleans are real booleans
- enum values exactly as in CONTRACTS; unknown fields are rejected; every field without `|null` in
  CONTRACTS must be given (lists and dicts too, even when empty)
- assignments are validated and a rejected assignment leaves the object unchanged; a model instance
  passed in again (nested or to model_validate) is checked again
Money rules (conservation, hold <= balance, share <= net loss, ...) are checks and tests, not model
validation: a validation error inside the engine would stop a run, and the engine never stops (D-23).
Limit: appending to a list inside a model is not checked until the model is validated again (the
store re-validates every record it writes).

Self-checks:  python -m sakshya_trail.contracts      (run from code/)
"""

import random
import re
import sys
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    Strict,
    StringConstraints,
    ValidationError,
    model_validator,
)

CONTRACTS_VERSION = "2.4"

IST = timezone(timedelta(hours=5, minutes=30), "IST")
_IST_OFFSET = timedelta(hours=5, minutes=30)

# Lot source tags that are not victims (CONTRACTS "Split engine output"; L6 for `other`).
GENUINE = "genuine"
OTHER = "other"
RESERVED_SOURCES = frozenset({GENUINE, OTHER})


# ============================================================== basic types

def _ist_only(value: datetime) -> datetime:
    if value.utcoffset() != _IST_OFFSET:
        raise ValueError(f"time must carry the +05:30 offset (IST); got {value.isoformat()}")
    return value


def _whole_number(value):
    """Ints only, checked on the raw input so a caller's strict=False cannot let 1.0, "1" or True in."""
    if type(value) is not int:
        raise ValueError(f"must be a whole number (int), not {type(value).__name__}: {value!r}")
    return value


def _real_number(value):
    if type(value) not in (int, float):
        raise ValueError(f"must be a number, not {type(value).__name__}: {value!r}")
    return value


def _real_bool(value):
    if type(value) is not bool:
        raise ValueError(f"must be true or false, not {type(value).__name__}: {value!r}")
    return value


_DATE_TEXT = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _calendar_date(value):
    """A date, or YYYY-MM-DD text; never a date-time, a number or another layout."""
    if isinstance(value, datetime) or not (isinstance(value, date) or
                                           (isinstance(value, str) and _DATE_TEXT.fullmatch(value))):
        raise ValueError(f"must be a calendar date YYYY-MM-DD, not {value!r}")
    return value


def _capitals(value):
    return value.upper() if isinstance(value, str) else value


def _not_a_reserved_tag(value: str) -> str:
    if value in RESERVED_SOURCES:
        raise ValueError(f"a victim_id cannot be a reserved lot tag {sorted(RESERVED_SOURCES)}")
    return value


def _paise_value(v) -> bool:
    if v is None or type(v) is int:
        return True
    if isinstance(v, list):
        return all(_paise_value(x) for x in v)
    if isinstance(v, dict):
        return all(_paise_value(x) for x in v.values())
    return False


def _json_payload(value, path: str = "$"):
    """Free JSON (check details, decision values) still follows the money and time rules: a key ending
    in _paise holds whole paise (or lists/dicts of them); "ts" or a key ending in _ts or _at holds
    ISO 8601 text with +05:30."""
    if isinstance(value, dict):
        for key, v in value.items():
            where = f"{path}.{key}"
            if key.endswith("_paise") and not _paise_value(v):
                raise ValueError(f"{where}: amounts are whole paise (int), got {v!r}")
            if (key == "ts" or key.endswith("_ts") or key.endswith("_at")) and v is not None:
                try:
                    t = datetime.fromisoformat(v) if isinstance(v, str) else None
                except ValueError:
                    t = None
                if t is None or t.utcoffset() != _IST_OFFSET:
                    raise ValueError(f"{where}: times are ISO 8601 text with +05:30, got {v!r}")
            _json_payload(v, where)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _json_payload(v, f"{path}[{i}]")
    return value


IstDatetime = Annotated[AwareDatetime, AfterValidator(_ist_only)]
NonNegInt = Annotated[int, BeforeValidator(_whole_number), Strict(), Field(ge=0)]
PosInt = Annotated[int, BeforeValidator(_whole_number), Strict(), Field(ge=1)]
Paise = Annotated[int, BeforeValidator(_whole_number), Strict()]  # balances only: may be negative (D-19)
NonNegPaise = Annotated[int, BeforeValidator(_whole_number), Strict(), Field(ge=0)]  # every other amount
RowOrder = Annotated[int, BeforeValidator(_whole_number), Strict()]
Year = Annotated[int, BeforeValidator(_whole_number), Strict(), Field(ge=1900, le=2100)]
Confidence = Annotated[float, BeforeValidator(_real_number), Strict(), Field(ge=0.0, le=1.0)]
Bool = Annotated[bool, BeforeValidator(_real_bool), Strict()]
IsoDate = Annotated[date, BeforeValidator(_calendar_date)]
Text = Annotated[str, StringConstraints(min_length=1)]  # ids, names, labels: never empty
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]  # shown text: never blank
VictimId = Annotated[str, StringConstraints(min_length=1), AfterValidator(_not_a_reserved_tag)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
DHash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]  # 64-bit picture difference hash (v2.4)
NcrpAckNo = Annotated[str, StringConstraints(pattern=r"^[0-9]{14}$")]
Cnr = Annotated[str, BeforeValidator(_capitals), StringConstraints(pattern=r"^[A-Z0-9]{16}$")]
Pixel = Annotated[int, BeforeValidator(_whole_number), Strict(), Field(ge=0)]
Bbox = tuple[Pixel, Pixel, Pixel, Pixel]               # [x0, y0, x1, y1], image pixels, origin top-left
Layout = Annotated[str, StringConstraints(pattern=r"^(known:[A-Za-z0-9_.-]+|unknown)$")]  # name = parser id
JsonPayload = Annotated[dict[str, JsonValue], AfterValidator(_json_payload)]
JsonAny = Annotated[JsonValue, AfterValidator(_json_payload)]


# ============================================================== enums (values exactly as in CONTRACTS)

class EvidenceKind(StrEnum):
    statement = "statement"
    trail_report = "trail_report"
    ncrp_complaint = "ncrp_complaint"
    screenshot = "screenshot"
    chat = "chat"
    kyc = "kyc"
    cdr = "cdr"
    ip_log = "ip_log"
    other = "other"


class KindBy(StrEnum):
    structure = "structure"
    ai = "ai"
    officer = "officer"


class EvidenceStatus(StrEnum):
    ok = "ok"
    password_pending = "password_pending"
    unreadable = "unreadable"


class ObservationKind(StrEnum):
    statement = "statement"
    trail_report = "trail_report"
    claim = "claim"


class Direction(StrEnum):
    debit = "debit"
    credit = "credit"


class TxnType(StrEnum):
    UPI = "UPI"
    IMPS = "IMPS"
    NEFT = "NEFT"
    RTGS = "RTGS"
    CASH = "CASH"
    ATM = "ATM"
    AEPS = "AEPS"
    POS = "POS"
    CHEQUE = "CHEQUE"
    OTHER = "OTHER"


class ExitType(StrEnum):
    """A non-null exit ends that branch: the money left the system and is not recoverable."""
    atm = "atm"
    aeps = "aeps"
    pos = "pos"
    cheque = "cheque"
    crypto = "crypto"
    bank_charge = "bank_charge"


class Category(StrEnum):
    """Every row gets exactly one (D-20): no row ignored, no minimum amount, no netting."""
    victim_credit = "victim_credit"
    other_credit = "other_credit"
    case_transfer = "case_transfer"
    cashout = "cashout"
    bank_charge = "bank_charge"
    interest = "interest"
    reversal = "reversal"
    paid_back_to_victim = "paid_back_to_victim"
    already_restored = "already_restored"


class TxnStatus(StrEnum):
    """Reversed and failed rows are kept and shown but never counted as money moving."""
    ok = "ok"
    reversed = "reversed"
    failed = "failed"


class RowClass(StrEnum):
    trail = "trail"
    genuine = "genuine"
    unrelated = "unrelated"


class ProvenanceMethod(StrEnum):
    parser = "parser"
    ocr_rules = "ocr_rules"
    cache = "cache"
    local_model = "local_model"
    cloud_model = "cloud_model"
    officer = "officer"


class PartyClass(StrEnum):
    victim = "victim"
    mule = "mule"
    genuine = "genuine"
    wallet_gateway = "wallet_gateway"
    intermediary = "intermediary"
    merchant_end_use = "merchant_end_use"
    cashout_point = "cashout_point"


class TrailReportMatch(StrEnum):
    matched = "matched"
    no_statement = "no_statement"
    mismatch = "mismatch"
    not_in_report = "not_in_report"


class SeenIn(StrEnum):
    both = "both"
    report_only = "report_only"
    statement_only = "statement_only"


class LayerSource(StrEnum):
    report = "report"
    inferred = "inferred"


class ReportRowKind(StrEnum):
    """Row kinds of the CFCFRMS trail report (design B3.5), as snake_case of the printed labels (v2.2)."""
    money_transfer_to = "money_transfer_to"
    withdrawal_through_atm = "withdrawal_through_atm"
    withdrawal_through_pos = "withdrawal_through_pos"
    cash_withdrawal_through_cheque = "cash_withdrawal_through_cheque"
    aeps = "aeps"
    transaction_put_on_hold = "transaction_put_on_hold"
    other = "other"
    others_less_than_500 = "others_less_than_500"
    wrong_transaction = "wrong_transaction"
    old_transaction = "old_transaction"


class Rule(StrEnum):
    sequence = "sequence"
    pro_rata = "pro_rata"


class HoldKind(StrEnum):
    exact = "exact"
    ceiling = "ceiling"


class PaperNeeded(StrEnum):
    hold_notice = "hold_notice"
    next_bank_notice = "next_bank_notice"
    s106_3_report = "s106_3_report"


class CheckStage(StrEnum):
    reading = "reading"
    trail = "trail"
    split = "split"
    system = "system"


class Severity(StrEnum):
    serious = "serious"
    warn = "warn"
    info = "info"


class CheckCode(StrEnum):
    """Check codes in the CONTRACTS catalogue order (reading, trail, split, system; v2.2, with the v2.4 additions
    at the end of reading and trail). The old rules
    R1, R2, R3, R4, R6 are CLAIM_NOT_FOUND, CLAIM_MISMATCH, TIME_GAP, HASH_CHANGED, BALANCE_BREAK.
    A failed check never stops the run."""
    # reading
    BALANCE_BREAK = "BALANCE_BREAK"
    HASH_CHANGED = "HASH_CHANGED"
    FILE_KIND_UNSURE = "FILE_KIND_UNSURE"
    FILE_UNREADABLE = "FILE_UNREADABLE"
    PASSWORD_PENDING = "PASSWORD_PENDING"
    UNKNOWN_LAYOUT = "UNKNOWN_LAYOUT"
    AI_VALUE_NOT_IN_SOURCE = "AI_VALUE_NOT_IN_SOURCE"
    OCR_LOW_CONFIDENCE = "OCR_LOW_CONFIDENCE"
    DUPLICATE_FILE = "DUPLICATE_FILE"
    STATEMENT_OVERLAP = "STATEMENT_OVERLAP"
    PERIOD_NOT_COVERED = "PERIOD_NOT_COVERED"
    DATE_ONLY_ORDER = "DATE_ONLY_ORDER"
    OVERDRAFT = "OVERDRAFT"
    OPENING_BALANCE_ASSUMED = "OPENING_BALANCE_ASSUMED"
    PICTURE_EDIT_SIGNS = "PICTURE_EDIT_SIGNS"        # v2.4 (warn): signs of editing on a screenshot, not proof
    PICTURE_REUSED = "PICTURE_REUSED"                # v2.4 (warn): the same picture, or a near copy, sent twice
    # trail
    CLAIM_NOT_FOUND = "CLAIM_NOT_FOUND"
    CLAIM_MISMATCH = "CLAIM_MISMATCH"
    TIME_GAP = "TIME_GAP"
    REPORT_ROW_NO_STATEMENT = "REPORT_ROW_NO_STATEMENT"
    UTR_NEAR_MISS = "UTR_NEAR_MISS"
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"
    ACCOUNT_MISMATCH = "ACCOUNT_MISMATCH"
    SOURCES_DISAGREE = "SOURCES_DISAGREE"
    MASKED_ACCOUNT_PARTIAL = "MASKED_ACCOUNT_PARTIAL"
    REVERSED_OR_FAILED = "REVERSED_OR_FAILED"
    REVERSAL_UNPAIRED = "REVERSAL_UNPAIRED"
    AMBIGUOUS_MATCH = "AMBIGUOUS_MATCH"
    LOOP_DETECTED = "LOOP_DETECTED"
    NOT_IN_REPORT = "NOT_IN_REPORT"
    LAYER_INFERRED = "LAYER_INFERRED"
    SEED_PROPOSED = "SEED_PROPOSED"
    SEED_TOTAL_MISMATCH = "SEED_TOTAL_MISMATCH"
    PAID_BACK_TO_VICTIM = "PAID_BACK_TO_VICTIM"
    UTR_CLAIMED_TWICE = "UTR_CLAIMED_TWICE"          # v2.4 (warn): one UTR claimed for different payers or amounts
    # split
    CONSERVATION_BREAK = "CONSERVATION_BREAK"
    HOLD_ABOVE_BALANCE = "HOLD_ABOVE_BALANCE"
    SHARE_ABOVE_LOSS = "SHARE_ABOVE_LOSS"
    SHARES_ABOVE_FROZEN = "SHARES_ABOVE_FROZEN"
    BALANCE_GAP = "BALANCE_GAP"
    SHARE_CAPPED = "SHARE_CAPPED"
    OTHER_MONEY = "OTHER_MONEY"
    VICTIM_PAYMENT_NOT_SEED = "VICTIM_PAYMENT_NOT_SEED"
    TIE_ORDER_CHANGES_SHARE = "TIE_ORDER_CHANGES_SHARE"
    REPORT_HOLD_DIFFERS = "REPORT_HOLD_DIFFERS"
    DISPUTED_VS_COMPUTED = "DISPUTED_VS_COMPUTED"
    ACCOUNT_IN_OTHER_CASE = "ACCOUNT_IN_OTHER_CASE"
    # system (D-23: an error inside a module becomes a check naming the file and step)
    MODULE_ERROR = "MODULE_ERROR"


class DecisionTargetType(StrEnum):
    evidence_kind = "evidence_kind"
    observation = "observation"
    statement_reading = "statement_reading"
    row_class = "row_class"
    party_class = "party_class"
    genuine = "genuine"
    seed = "seed"
    rule_choice = "rule_choice"
    row_order = "row_order"
    hold = "hold"
    draft = "draft"


class DecisionAction(StrEnum):
    accept = "accept"
    reject = "reject"
    correct = "correct"
    approve = "approve"
    confirm = "confirm"
    confirm_seed = "confirm_seed"
    choose_rule = "choose_rule"
    reorder = "reorder"


class HoldCandidateStatus(StrEnum):
    proposed = "proposed"
    approved = "approved"
    rejected = "rejected"
    stale = "stale"


class PaperType(StrEnum):
    # core
    s106_notice = "s106_notice"
    seizure_report_magistrate = "seizure_report_magistrate"
    s63_part_a = "s63_part_a"
    # extras
    s107_application = "s107_application"
    s94_notice = "s94_notice"
    next_bank_notice = "next_bank_notice"
    mrm_restoration_note = "mrm_restoration_note"
    io_report_to_court = "io_report_to_court"
    grievance_reply = "grievance_reply"
    chargesheet_annexure = "chargesheet_annexure"
    lok_adalat_list = "lok_adalat_list"
    case_diary = "case_diary"
    process_report = "process_report"
    hold_release_request = "hold_release_request"    # v2.4: release money frozen above the victim money


class DraftStatus(StrEnum):
    draft = "draft"
    provisional = "provisional"
    stale = "stale"


class LegalBasis(StrEnum):
    s106_seizure = "s106_seizure"
    s107_attachment = "s107_attachment"


class Actor(StrEnum):
    system = "system"
    officer = "officer"


class SopIllustration(StrEnum):
    annex5_ill1 = "annex5_ill1"
    annex5_ill2 = "annex5_ill2"


# ============================================================== models

class Contract(BaseModel):
    """Base of every contract shape: unknown fields rejected, assignments validated, JSON names as written.
    Instances are checked again whenever they are passed in again (nested or to model_validate)."""
    model_config = ConfigDict(extra="forbid", validate_assignment=True, validate_by_name=True,
                              validate_by_alias=True, serialize_by_alias=True, revalidate_instances="always")

    def __setattr__(self, name, value):
        # pydantic keeps the new value when a whole-model rule fails after the field itself passed;
        # put the old state back so a rejected assignment changes nothing
        before, fields_set = dict(self.__dict__), set(self.__pydantic_fields_set__)
        try:
            super().__setattr__(name, value)
        except ValidationError:
            self.__dict__.clear()
            self.__dict__.update(before)
            self.__pydantic_fields_set__.clear()
            self.__pydantic_fields_set__.update(fields_set)
            raise


# ---------------------------------------------------------------- case

class ZeroFir(Contract):
    is_zero_fir: Bool
    original_no: Text
    transferring_ps: Text


class CaseMeta(Contract):
    """case_meta.json in the case folder, as typed by the IO (synthetic). case_id stays the folder name (a plain
    name, #38); display_name is what the app and papers show, e.g. "UPI fraud, Dehradun, FIR 123/2026" (v2.3)."""
    case_id: Text
    display_name: Label | None = None
    fir_no: Text
    fir_year: Year
    fir_date: IsoDate
    ncrp_ack_nos: list[NcrpAckNo]                     # one per victim
    zero_fir: ZeroFir | None = None
    e_zero_fir: Bool
    cnr: Cnr | None = None                            # 16-character court case number, once in court
    police_station: Text
    district: Text
    state: Text
    io_name: Text
    io_rank: Text
    offence_sections: list[str]
    legal_basis: LegalBasis = LegalBasis.s106_seizure  # decides which freeze papers are drafted
    revision: NonNegInt


class CaseRevision(Contract):
    """Row of the `cases` table: revision +1 on every new file or correction."""
    case_id: Text
    revision: NonNegInt


# ---------------------------------------------------------------- where values come from

class Source(Contract):
    """Statement/trail-report cell: page or sheet + row. Complaint/chat: line_start/line_end. Screenshot: bbox."""
    evidence_id: Text
    file: Text
    sha256: Sha256
    page: PosInt | None = None
    sheet: str | None = None
    row: PosInt | None = None
    line_start: PosInt | None = None
    line_end: PosInt | None = None
    bbox: Bbox | None = None

    @model_validator(mode="after")
    def _locators_in_order(self):
        if self.line_end is not None and (self.line_start is None or self.line_end < self.line_start):
            raise ValueError("line_end needs a line_start at or before it")
        if self.bbox is not None:
            x0, y0, x1, y1 = self.bbox
            if x1 < x0 or y1 < y0:
                raise ValueError("bbox must be [x0, y0, x1, y1] with x0 <= x1 and y0 <= y1")
        return self


class TimeRef(Contract):
    """Where a time came from (D-16). column/row may be null for times read from complaint text or images;
    the exact place is then in the observation's field_sources["ts"]."""
    evidence_id: Text
    column: str | None = None
    row: PosInt | None = None


class Provenance(Contract):
    """How a value or file result was obtained. Cache key = sha256(file) + prompt_version + model id."""
    method: ProvenanceMethod
    model: str | None = None
    prompt_version: str | None = None
    cache_key: str | None = None

    @model_validator(mode="after")
    def _ai_results_are_traceable(self):
        ai = (ProvenanceMethod.cache, ProvenanceMethod.local_model, ProvenanceMethod.cloud_model)
        if self.method in ai and not (self.model and self.prompt_version):
            raise ValueError(f"method {self.method} needs model and prompt_version")
        if self.method == ProvenanceMethod.cache and not self.cache_key:
            raise ValueError("cached results need their cache_key")
        return self


# ---------------------------------------------------------------- files and readings

class Evidence(Contract):
    """One file of a case. kind, kind_conf and kind_by stay null until sorting has run. dhash (v2.4) is the
    picture's fingerprint: 16 lowercase hex characters, null for a file that is not a picture."""
    evidence_id: Text
    case_id: Text
    file: Text
    stored_path: Text
    sha256: Sha256
    size_bytes: NonNegInt
    added_at: IstDatetime
    kind: EvidenceKind | None = None
    kind_conf: Confidence | None = None
    kind_by: KindBy | None = None
    status: EvidenceStatus
    exif_json: dict[str, JsonValue] | None = None
    dhash: DHash | None = None                        # v2.4: pictures only, kept at intake; null in older stores


class Statement(Contract):
    statement_id: Text
    evidence_id: Text
    owner_acct: Text
    bank: Text
    period_start: IsoDate
    period_end: IsoDate
    opening_balance_paise: Paise | None = None
    closing_balance_paise: Paise | None = None
    row_count: NonNegInt
    layout: Layout                                    # "known:<name>" | "unknown"


class Observation(Contract):
    """One statement row, one trail-report row, or one claim.

    Values read from a file may be null: a field rejected by the source guard is null with fields_conf 0.
    Claims (complaint/screenshot/chat) and trail-report rows have statement_owner null, the payer in
    claim_payer_upi/acct and the payee in counterparty_*. report_* fields are for trail-report rows only.
    category and row_class stay null until the trail stage gives every row exactly one.
    """
    obs_id: Text
    case_id: Text
    kind: ObservationKind
    statement_owner: str | None = None
    claim_payer_upi: str | None = None
    claim_payer_acct: str | None = None
    direction: Direction | None = None
    utr: str | None = None
    amount_paise: NonNegPaise | None = None
    ts: IstDatetime | None = None
    counterparty_raw: str | None = None
    counterparty_upi: str | None = None
    counterparty_acct: str | None = None
    ts_ref: TimeRef | None = None
    value_date: IsoDate | None = None                 # stored and shown, never used for ordering
    balance_after_paise: Paise | None = None
    txn_type: TxnType | None = None
    exit_type: ExitType | None = None
    status: TxnStatus
    category: Category | None = None
    reversal_pair_id: str | None = None
    row_class: RowClass | None = None
    row_class_conf: Confidence | None = None
    ai_read: Bool
    confirmed_by_officer: Bool
    statement_id: str | None = None
    row_index: PosInt | None = None
    block_id: str | None = None
    report_layer: PosInt | None = None
    report_row_kind: ReportRowKind | None = None
    report_disputed_paise: NonNegPaise | None = None
    raw: dict[str, str | None]
    field_sources: dict[str, Source]
    fields_conf: dict[str, Confidence]
    source: Source
    provenance: Provenance

    @model_validator(mode="after")
    def _shape_by_kind(self):
        unknown = (set(self.field_sources) | set(self.fields_conf)) - set(type(self).model_fields)
        if unknown:
            raise ValueError(f"field_sources/fields_conf name fields that do not exist: {sorted(unknown)}")
        if self.ts is not None and self.ts_ref is None:
            raise ValueError("a time needs its ts_ref: every stored time says where it came from (D-16)")
        if self.kind != ObservationKind.statement and self.statement_owner is not None:
            raise ValueError("claims and trail-report rows have statement_owner null (payer in claim_payer_*)")
        if self.kind == ObservationKind.statement and (self.claim_payer_upi or self.claim_payer_acct):
            raise ValueError("statement rows use statement_owner, not claim_payer_*")
        report = (self.report_layer, self.report_row_kind, self.report_disputed_paise)
        if self.kind != ObservationKind.trail_report and any(v is not None for v in report):
            raise ValueError("report_layer, report_row_kind and report_disputed_paise are for trail-report rows")
        return self


# ---------------------------------------------------------------- people, accounts, payments

class Victim(Contract):
    """A victim is the account the money left (L1/L4): never placed in a layer. Shares are capped at
    loss_net_paise; gross and net are both shown."""
    victim_id: VictimId
    case_id: Text
    name_label: Text
    complaint_evidence_id: str | None = None          # null until the complaint file is in the case
    ncrp_ack_no: NcrpAckNo
    state: Text
    loss_gross_paise: NonNegPaise
    loss_net_paise: NonNegPaise
    loss_reasons: list[str]
    already_restored_paise: NonNegPaise
    seed_transfer_ids: list[str]


class Entity(Contract):
    entity_id: Text
    accounts: list[str]
    upi_ids: list[str]
    names: list[str]
    bank: str | None = None
    party_class: PartyClass
    layer: PosInt | None = None                       # 1..n for mules
    party_class_conf: Confidence
    linked_by_utrs: list[str]

    @model_validator(mode="after")
    def _victim_never_in_a_layer(self):
        if self.party_class == PartyClass.victim and self.layer is not None:
            raise ValueError("a victim is never placed in a layer (L4)")
        return self


class Transfer(Contract):
    """Canonical payment. order_key = (time, statement row order): the engine's processing order."""
    transfer_id: Text
    case_id: Text
    utr: str | None = None
    from_entity: Text
    to_entity: Text
    amount_paise: NonNegPaise
    ts: IstDatetime
    ts_ref: TimeRef | None = None
    txn_type: TxnType
    exit_type: ExitType | None = None
    status: TxnStatus
    order_key: tuple[IstDatetime, RowOrder]
    obs_ids: list[str]
    sources: list[Source]
    layer: PosInt | None = None
    layer_source: LayerSource | None = None
    report_row_kind: ReportRowKind | None = None
    report_disputed_paise: NonNegPaise | None = None
    trail_report_match: TrailReportMatch
    seen_in: SeenIn

    @model_validator(mode="after")
    def _layer_has_its_source(self):
        if (self.layer is None) != (self.layer_source is None):
            raise ValueError("layer and layer_source are set together (report or inferred) or both null")
        return self


# ---------------------------------------------------------------- split engine output

class Lot(Contract):
    """Tagged money: source = a victim_id, "genuine" or "other". ts is null for the opening balance."""
    source: Text
    amount_paise: NonNegPaise
    ts: IstDatetime | None = None
    via_transfer: str | None = None


class SourceAmount(Contract):
    source: Text
    amount_paise: NonNegPaise


class CashedOut(Contract):
    source: Text
    amount_paise: NonNegPaise
    transfer_id: Text
    exit_type: ExitType


class AccountSplit(Contract):
    """One per account per rule. hold_kind = ceiling when the account has no statement."""
    case_id: Text
    revision: NonNegInt
    rule: Rule
    entity_id: Text
    composition: list[SourceAmount]
    hold_paise: NonNegPaise
    hold_kind: HoldKind
    observed_balance_paise: Paise | None = None       # null when the account has no statement
    cashed_out: list[CashedOut]
    working: list[str]
    sources: list[Source]
    # v2.3 (#20): accounts with no statement that this account's victim split rests on (money came through them,
    # victim money first by assumption). Empty when every sender's statement was read. Defaults to [] so stores
    # written under v2.2 still load.
    assumed_via: list[str] = Field(default_factory=list)


class EntityAmount(Contract):
    entity_id: Text
    amount_paise: NonNegPaise


class VictimShare(Contract):
    case_id: Text
    revision: NonNegInt
    rule: Rule
    victim_id: VictimId
    per_account: list[EntityAmount]
    total_paise: NonNegPaise
    cashed_out_paise: NonNegPaise
    ceiling_paise: NonNegPaise


class VictimAmount(Contract):
    victim_id: VictimId
    amount_paise: NonNegPaise


class NextNotice(Contract):
    """A transfer into an account with no statement: notice to the next bank, up to the ceiling."""
    case_id: Text
    revision: NonNegInt
    rule: Rule
    entity_id: Text
    bank: str | None = None
    ceiling_paise: NonNegPaise
    per_victim: list[VictimAmount]
    utrs: list[str]
    transfer_ids: list[str]
    sources: list[Source]


class ActionItem(Contract):
    """"Where to act first": amount desc, then most recent arrival desc, then entity_id asc."""
    case_id: Text
    revision: NonNegInt
    rule: Rule
    rank: PosInt
    entity_id: Text
    bank: str | None = None
    amount_paise: NonNegPaise
    kind: HoldKind
    last_arrival_ts: IstDatetime
    paper_needed: PaperNeeded
    draft_id: str | None = None
    sources: list[Source]


# ---------------------------------------------------------------- checks, decisions, papers, log

class Check(Contract):
    """Flag, never stop. While any serious check is open, split results and papers are provisional."""
    check_id: Text
    case_id: Text
    revision: NonNegInt
    stage: CheckStage
    code: CheckCode
    severity: Severity
    message: Text
    likely_cause: Text
    what_to_do: Text
    expected: JsonPayload
    observed: JsonPayload
    obs_ids: list[str]
    transfer_ids: list[str]
    entity_ids: list[str]
    sources: list[Source]
    confidence: Confidence


SEED_KEYS = ("victim_id", "ack", "utr", "amount_paise", "from_entity", "to_entity")  # v2.3 (#34)
_ACK = re.compile(r"^[0-9]{14}$")


def _seed_value_problem(v) -> str | None:
    """Why a confirm_seed value is not the v2.3 shape, or None when it is."""
    if not isinstance(v, dict):
        return "the value must be an object"
    if tuple(sorted(v)) != tuple(sorted(SEED_KEYS)):
        return f"the keys must be exactly {', '.join(SEED_KEYS)} (got {', '.join(sorted(v)) or 'none'})"
    for key in ("victim_id", "from_entity", "to_entity"):
        if not isinstance(v[key], str) or not v[key].strip():
            return f"{key} must be a non-empty id"
    if v["victim_id"] in RESERVED_SOURCES:
        return "victim_id cannot be a reserved lot tag"
    if v["ack"] is not None and not (isinstance(v["ack"], str) and _ACK.fullmatch(v["ack"])):
        return "ack must be a 14-digit NCRP acknowledgement number or null"
    if v["utr"] is not None and not (isinstance(v["utr"], str) and v["utr"].strip()):
        return "utr must be text or null"
    if type(v["amount_paise"]) is not int or v["amount_paise"] < 0:
        return "amount_paise must be whole paise, not negative"
    return None


class Decision(Contract):
    """Append-only; the latest per target wins. A victim-payment confirmation (target seed, action confirm_seed)
    records exactly SEED_KEYS: the payment as it was when confirmed (v2.3, #34)."""
    decision_id: Text
    case_id: Text
    revision: NonNegInt
    target_type: DecisionTargetType
    target_id: Text
    action: DecisionAction
    old_value_json: JsonAny
    new_value_json: JsonAny
    note: str
    decided_at: IstDatetime
    decided_by: Text

    @model_validator(mode="after")
    def _seed_confirmation_keys(self):
        if self.target_type == DecisionTargetType.seed and self.action == DecisionAction.confirm_seed:
            problem = _seed_value_problem(self.new_value_json)
            if problem:
                raise ValueError(f"a victim-payment confirmation: {problem}")
        return self


class HoldCandidate(Contract):
    """An approval whose amount or supporting transfers changed becomes stale and blocks drafting."""
    hc_id: Text
    case_id: Text
    revision: NonNegInt
    rule: Rule
    entity_id: Text
    amount_paise: NonNegPaise
    hold_kind: HoldKind
    supporting_transfers: list[str]
    status: HoldCandidateStatus
    stale_reason: str | None = None                   # v2.3: what changed since the approval, in words


class Draft(Contract):
    """Papers, drafted only from approved numbers; gaps shown as "[fill]", unverified legal phrases as "[verify]"."""
    draft_id: Text
    case_id: Text
    revision: NonNegInt
    paper_type: PaperType
    legal_basis: LegalBasis
    language: Literal["en"]
    from_approved: list[str]
    filled: dict[str, str]
    gaps: list[str]
    verify_marks: list[str]
    status: DraftStatus
    body_path: Text


class Counts(Contract):
    in_: NonNegInt = Field(alias="in")
    kept: NonNegInt
    dropped: NonNegInt
    unsure: NonNegInt


class FileRef(Contract):
    evidence_id: Text
    sha256: Sha256


class ProcessLogEntry(Contract):
    """Append-only process log. The PC clock is used here only. prev_hash (hash chain) is an extra."""
    seq: NonNegInt
    ts: IstDatetime
    case_id: Text
    revision: NonNegInt
    step: Text
    actor: Actor
    action: Text
    counts: Counts
    files: list[FileRef]
    duration_ms: NonNegInt
    warnings: list[str]
    plain_en: Text
    provenance: Provenance
    prev_hash: Sha256 | None = None


# ---------------------------------------------------------------- OCR result (ocr.read, CONTRACTS interfaces)

class OcrWord(Contract):
    text: str
    bbox: Bbox
    conf: Confidence                                  # Tesseract's 0-100 scaled to 0..1


class OcrResult(Contract):
    text: str
    words: list[OcrWord]


class ScreenLayout(StrEnum):
    """What a screenshot shows, as the OCR rules sort it (ocr.classify)."""
    payment_app = "payment_app"
    sms_alert = "sms_alert"
    chat_instruction = "chat_instruction"
    transaction_list = "transaction_list"
    unknown = "unknown"


class ScreenStatus(StrEnum):
    success = "success"
    failed = "failed"
    reversed = "reversed"
    pending = "pending"


NonNegSeconds = Annotated[float, BeforeValidator(_real_number), Strict(), Field(ge=0.0)]


class ScreenReading(Contract):
    """One screenshot of the case as OCR read it (v2.3, `screen_readings`): what the app shows beside the
    picture. The payments it shows are claim observations (claim_ids); a claim is checked against the
    statements and never used as a payment."""
    evidence_id: Text
    case_id: Text
    sha256: Sha256
    layout: ScreenLayout
    layout_why: str
    status: ScreenStatus | None = None
    engine: str | None = None                         # "paddleocr" | "tesseract" | null: nothing could read it
    engine_model: str | None = None                   # engine with its versions and models
    seconds: NonNegSeconds                            # reading time; 0 when the result came from the cache
    from_cache: Bool
    lines: list[OcrWord]
    extras: dict[str, str]                            # payee_account, ifsc, payee_name when shown
    list_rows: NonNegInt                              # rows of a payment list (transaction_list), else 0
    claim_ids: list[str]
    notes: list[str]                                  # why an engine was skipped, limits applied


# ---------------------------------------------------------------- truth file (never read by the pipeline)

class TruthVictim(Contract):
    victim_id: VictimId
    loss_gross_paise: NonNegPaise
    loss_net_paise: NonNegPaise
    seed_utrs: list[str]


class TruthFileKind(Contract):
    file: Text
    kind: EvidenceKind


class TruthTransfer(Contract):
    utr: Text
    from_: Text = Field(alias="from")
    to: Text
    amount_paise: NonNegPaise


class TruthRowClass(Contract):
    file: Text
    row: PosInt
    class_: RowClass = Field(alias="class")


class TruthPartyClass(Contract):
    account_or_upi: Text
    class_: PartyClass = Field(alias="class")
    layer: PosInt | None = None

    @model_validator(mode="after")
    def _victim_never_in_a_layer(self):
        if self.class_ == PartyClass.victim and self.layer is not None:
            raise ValueError("a victim is never placed in a layer (L4)")
        return self


class TruthHold(Contract):
    account_or_upi: Text
    hold_paise: NonNegPaise
    hold_kind: HoldKind


class TruthShare(Contract):
    victim_id: VictimId
    total_paise: NonNegPaise


class TruthRuleSplit(Contract):
    holds: list[TruthHold]
    shares: list[TruthShare]


class TruthSplits(Contract):
    sequence: TruthRuleSplit
    pro_rata: TruthRuleSplit


class TruthNextNotice(Contract):
    account_or_upi: Text
    ceiling_paise: NonNegPaise


class TruthPlanted(Contract):
    id: Text
    kind: Text
    file: Text
    expect_check: CheckCode
    is_decoy: Bool


class TruthField(Contract):
    file: Text
    utr: str | None = None
    amount_paise: NonNegPaise | None = None
    payer: str | None = None
    payee: str | None = None
    ts: IstDatetime | None = None


class TruthFile(Contract):
    """code/data/truth/<case_id>.json: the expected answers, used only by the scorer."""
    case_id: Text
    victims: list[TruthVictim]
    file_kinds: list[TruthFileKind]
    transfers: list[TruthTransfer]
    row_classes: list[TruthRowClass]
    party_classes: list[TruthPartyClass]
    splits: TruthSplits
    next_notices: list[TruthNextNotice]
    action_order: list[str]
    planted: list[TruthPlanted]
    fields: list[TruthField]
    sop_illustration: SopIllustration | None = None


def case_title(meta: CaseMeta) -> str:
    """What the app and papers call a case (#38): its display name, else "FIR <no>/<year>, <police station>"."""
    return meta.display_name or f"FIR {meta.fir_no}/{meta.fir_year}, {meta.police_station}"


ALL_MODELS = sorted(name for name, obj in list(globals().items())
                    if isinstance(obj, type) and issubclass(obj, Contract) and obj is not Contract)


# ============================================================== largest-remainder rounding

def _is_int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def largest_remainder(total_paise: int, weights: Sequence[int]) -> list[int]:
    """Split total_paise in proportion to weights; the parts always add up exactly to total_paise.

    Each part first gets floor(total * w / sum(w)); the paise left over go one each to the parts with
    the largest remainders. Equal remainders go to the earlier position, so callers pass parts in a
    fixed order (victims sorted by victim_id). Integer arithmetic only: exact on every machine.
    """
    if not _is_int(total_paise):
        raise TypeError(f"total_paise must be an int number of paise, not {type(total_paise).__name__}")
    ws = list(weights)
    for w in ws:
        if not _is_int(w):
            raise TypeError(f"weights must be ints, not {type(w).__name__}")
    if total_paise < 0 or any(w < 0 for w in ws):
        raise ValueError("total_paise and weights cannot be negative")
    s = sum(ws)
    if s == 0:
        if total_paise == 0:
            return [0] * len(ws)
        raise ValueError("cannot split money over a total weight of zero")
    parts = [total_paise * w // s for w in ws]
    remainders = [total_paise * w % s for w in ws]
    left = total_paise - sum(parts)
    for i in sorted(range(len(ws)), key=lambda i: (-remainders[i], i))[:left]:
        parts[i] += 1
    return parts


# ============================================================== samples and self-checks

def sample_instances() -> list[Contract]:
    """One valid instance of every model, modelled on the CONTRACTS examples (synthetic values)."""
    sha = "9f2c" + "0" * 57 + "e81"
    t = datetime(2026, 11, 14, 10, 32, 5, tzinfo=IST)
    src = Source(evidence_id="E03", file="SBI-01.pdf", sha256=sha, page=1, row=22)
    tref = TimeRef(evidence_id="E03", column="Txn Date", row=22)
    parser = Provenance(method=ProvenanceMethod.parser)
    counts = Counts.model_validate({"in": 14, "kept": 12, "dropped": 2, "unsure": 0})
    zero_fir = ZeroFir(is_zero_fir=True, original_no="0/2026", transferring_ps="PS Rajpur")
    lot = Lot(source="V1", amount_paise=400000, ts=t, via_transfer="T005")
    sa = SourceAmount(source="V1", amount_paise=400000)
    co = CashedOut(source="V1", amount_paise=800000, transfer_id="T009", exit_type=ExitType.atm)
    ea = EntityAmount(entity_id="N04", amount_paise=400000)
    va = VictimAmount(victim_id="V1", amount_paise=200000)
    fr = FileRef(evidence_id="E03", sha256=sha)
    tv = TruthVictim(victim_id="V1", loss_gross_paise=2000000, loss_net_paise=2000000, seed_utrs=["412700000870"])
    tfk = TruthFileKind(file="SBI-01.pdf", kind=EvidenceKind.statement)
    tt = TruthTransfer.model_validate({"utr": "412700000870", "from": "ACC_SBI_1234", "to": "mule1@okaxis",
                                       "amount_paise": 2000000})
    trc = TruthRowClass.model_validate({"file": "AXIS-02.csv", "row": 7, "class": "genuine"})
    tpc = TruthPartyClass.model_validate({"account_or_upi": "ACC_AXIS_7788", "class": "mule", "layer": 1})
    th = TruthHold(account_or_upi="ACC_AXIS_7788", hold_paise=400000, hold_kind=HoldKind.exact)
    ts_ = TruthShare(victim_id="V1", total_paise=400000)
    trs = TruthRuleSplit(holds=[th], shares=[ts_])
    tsp = TruthSplits(sequence=trs, pro_rata=TruthRuleSplit(holds=[], shares=[]))
    tnn = TruthNextNotice(account_or_upi="ACC_HDFC_5566", ceiling_paise=200000)
    tpl = TruthPlanted(id="P1", kind="balance_break", file="AXIS-02.csv", expect_check=CheckCode.BALANCE_BREAK,
                       is_decoy=False)
    tf = TruthField(file="UPI-02.png", utr="412700000871", amount_paise=500000, payer="victim@oksbi",
                    payee="mule1@okaxis", ts=t)
    ow = OcrWord(text="5,000", bbox=(112, 40, 168, 58), conf=0.93)
    ocr = OcrResult(text="Rs 5,000 paid to mule1@okaxis", words=[ow])
    screen = ScreenReading(evidence_id="E07", case_id="C01", sha256=sha, layout=ScreenLayout.payment_app,
                           layout_why="payment status message or a transaction-ID label",
                           status=ScreenStatus.success, engine="paddleocr",
                           engine_model="paddleocr 3.4.1 + paddlex 3.4.3 + paddlepaddle 3.2.2", seconds=2.4,
                           from_cache=False, lines=[ow], extras={"payee_name": "SYNTHETIC HOLDER ONE"},
                           list_rows=0, claim_ids=["E07:ocr"], notes=[])
    return [
        zero_fir,
        CaseMeta(case_id="C01", display_name="UPI fraud, Dehradun, FIR 0142/2026", fir_no="0142", fir_year=2026,
                 fir_date=date(2026, 11, 15),
                 ncrp_ack_nos=["31411240012345"], zero_fir=zero_fir, e_zero_fir=False, cnr="UKDD010001232026",
                 police_station="Cyber PS Dehradun", district="Dehradun", state="Uttarakhand",
                 io_name="SI A. Sharma", io_rank="Sub-Inspector", offence_sections=["318(4) BNS", "66D IT Act"],
                 revision=4),
        CaseRevision(case_id="C01", revision=4),
        src,
        tref,
        parser,
        Evidence(evidence_id="E03", case_id="C01", file="SBI-01.pdf", stored_path="runs/C01/evidence/E03_SBI-01.pdf",
                 sha256=sha, size_bytes=48213, added_at=t, kind=EvidenceKind.statement, kind_conf=1.0,
                 kind_by=KindBy.structure, status=EvidenceStatus.ok, exif_json=None),
        Statement(statement_id="S02", evidence_id="E03", owner_acct="ACC_SBI_1234", bank="SBI",
                  period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), opening_balance_paise=500000,
                  closing_balance_paise=-1200, row_count=41, layout="known:sbi_csv"),
        Observation(obs_id="O017", case_id="C01", kind=ObservationKind.statement, statement_owner="ACC_SBI_1234",
                    direction=Direction.debit, utr="412700000870", amount_paise=5000000, ts=t,
                    counterparty_raw="UPI/412700000870/mule1@okaxis/payment", counterparty_upi="mule1@okaxis",
                    ts_ref=tref, value_date=date(2026, 11, 14), balance_after_paise=12034500,
                    txn_type=TxnType.UPI, status=TxnStatus.ok, category=Category.case_transfer,
                    row_class=RowClass.trail, row_class_conf=0.9, ai_read=False, confirmed_by_officer=False,
                    statement_id="S02", row_index=22, raw={"utr": "412700000870", "amount": "50,000.00"},
                    field_sources={"utr": src, "amount_paise": src}, fields_conf={"utr": 1.0, "amount_paise": 1.0},
                    source=src, provenance=parser),
        Victim(victim_id="V1", case_id="C01", name_label="Victim 1", complaint_evidence_id="E01",
               ncrp_ack_no="31411240012345", state="Uttarakhand", loss_gross_paise=2000000,
               loss_net_paise=1800000, loss_reasons=["Rs 2,000 sent back as a lure on 14 Nov"],
               already_restored_paise=0, seed_transfer_ids=["T005"]),
        Entity(entity_id="N04", accounts=["ACC_AXIS_7788"], upi_ids=["mule1@okaxis"], names=["R. Kumar"],
               bank="Axis Bank", party_class=PartyClass.mule, layer=1, party_class_conf=0.9,
               linked_by_utrs=["412700000870"]),
        Transfer(transfer_id="T005", case_id="C01", utr="412700000870", from_entity="N01", to_entity="N04",
                 amount_paise=5000000, ts=t, ts_ref=tref, txn_type=TxnType.UPI, status=TxnStatus.ok,
                 order_key=(t, 22), obs_ids=["O017", "O042"], sources=[src], layer=1,
                 layer_source=LayerSource.report, report_row_kind=ReportRowKind.money_transfer_to,
                 report_disputed_paise=5000000, trail_report_match=TrailReportMatch.matched, seen_in=SeenIn.both),
        lot,
        sa,
        co,
        AccountSplit(case_id="C01", revision=4, rule=Rule.sequence, entity_id="N04",
                     composition=[sa, SourceAmount(source=GENUINE, amount_paise=300000)], hold_paise=400000,
                     hold_kind=HoldKind.exact, observed_balance_paise=700000, cashed_out=[co],
                     working=[("Rs 50,000 left at 14:22; taken from Victim B's Rs 58,000 credit at 14:17, "
                               "leaving Rs 8,000 for B")], sources=[src], assumed_via=[]),
        ea,
        VictimShare(case_id="C01", revision=4, rule=Rule.pro_rata, victim_id="V1", per_account=[ea],
                    total_paise=400000, cashed_out_paise=800000, ceiling_paise=200000),
        va,
        NextNotice(case_id="C01", revision=4, rule=Rule.sequence, entity_id="N07", bank=None, ceiling_paise=200000,
                   per_victim=[va], utrs=["412700000999"], transfer_ids=["T011"], sources=[src]),
        ActionItem(case_id="C01", revision=4, rule=Rule.sequence, rank=1, entity_id="N04", bank="Axis Bank",
                   amount_paise=400000, kind=HoldKind.exact, last_arrival_ts=t, paper_needed=PaperNeeded.hold_notice,
                   draft_id=None, sources=[src]),
        Check(check_id="K012", case_id="C01", revision=4, stage=CheckStage.reading, code=CheckCode.BALANCE_BREAK,
              severity=Severity.serious, message="Balance does not continue at row 22",
              likely_cause="OCR or parser misread this row", what_to_do="Open the source row and correct the value",
              expected={"balance_paise": 12034500}, observed={"balance_paise": 12043500}, obs_ids=["O017"],
              transfer_ids=[], entity_ids=[], sources=[src], confidence=0.88),
        Decision(decision_id="D001", case_id="C01", revision=4, target_type=DecisionTargetType.seed, target_id="T005",
                 action=DecisionAction.confirm_seed, old_value_json=None,
                 new_value_json={"victim_id": "V1", "ack": "31411240012345", "utr": "412700000870",
                                 "amount_paise": 5000000, "from_entity": "N01", "to_entity": "N04"},
                 note="", decided_at=t, decided_by="SI A. Sharma"),
        HoldCandidate(hc_id="H001", case_id="C01", revision=4, rule=Rule.sequence, entity_id="N04",
                      amount_paise=400000, hold_kind=HoldKind.exact, supporting_transfers=["T005"],
                      status=HoldCandidateStatus.proposed, stale_reason=None),
        Draft(draft_id="DR01", case_id="C01", revision=4, paper_type=PaperType.s106_notice,
              legal_basis=LegalBasis.s106_seizure, language="en", from_approved=["H001"],
              filled={"amount": "Rs 4,000.00"},
              gaps=["branch_address"], verify_marks=["s.106(1) BNSS"], status=DraftStatus.draft,
              body_path="runs/C01/papers/DR01.md"),
        counts,
        fr,
        ProcessLogEntry(seq=1, ts=t, case_id="C01", revision=4, step="intake", actor=Actor.system,
                        action="add_files", counts=counts, files=[fr], duration_ms=812,
                        warnings=["2 files not used: call record, IP log"],
                        plain_en="14 files received, 12 kept", provenance=parser, prev_hash=None),
        ow, ocr, screen,
        tv, tfk, tt, trc, tpc, th, ts_, trs, tsp, tnn, tpl, tf,
        TruthFile(case_id="C01", victims=[tv], file_kinds=[tfk], transfers=[tt], row_classes=[trc],
                  party_classes=[tpc], splits=tsp, next_notices=[tnn], action_order=["ACC_AXIS_7788"],
                  planted=[tpl], fields=[tf], sop_illustration=None),
    ]


def self_check() -> list[tuple[str, bool, str]]:
    """Run the contract self-checks; returns (name, passed, detail) per check."""
    results: list[tuple[str, bool, str]] = []

    def run(name, fn):
        try:
            results.append((name, True, fn() or ""))
        except Exception as exc:  # report every failure, never stop early
            results.append((name, False, f"{type(exc).__name__}: {exc}"))

    def need(ok, what):
        if not ok:
            raise AssertionError(what)

    def must_reject(make):
        try:
            make()
        except ValidationError:
            return
        raise AssertionError("accepted a value it must reject")

    samples = sample_instances()
    obs = next(s for s in samples if isinstance(s, Observation))
    obs_json = obs.model_dump_json()

    def round_trip():
        names = {type(s).__name__ for s in samples}
        missing = set(ALL_MODELS) - names
        need(not missing, f"no sample for {sorted(missing)}")
        for s in samples:
            text = s.model_dump_json()
            again = type(s).model_validate_json(text)
            need(again == s and again.model_dump_json() == text, type(s).__name__)
        return f"{len(names)} models"

    def float_amount_json():
        bad = obs_json.replace('"amount_paise":5000000', '"amount_paise":5000000.0')
        need(bad != obs_json, "test text not changed")
        must_reject(lambda: Observation.model_validate_json(bad))

    def naive_time():
        must_reject(lambda: Observation.model_validate({**obs.model_dump(), "ts": datetime(2026, 11, 14, 10, 32, 5)}))
        bad = obs_json.replace('"ts":"2026-11-14T10:32:05+05:30"', '"ts":"2026-11-14T10:32:05"')
        need(bad != obs_json, "test text not changed")
        must_reject(lambda: Observation.model_validate_json(bad))

    def other_offset():
        bad = obs_json.replace('"ts":"2026-11-14T10:32:05+05:30"', '"ts":"2026-11-14T05:02:05Z"')
        must_reject(lambda: Observation.model_validate_json(bad))

    def sop_ill2():
        # SOP Annexure V Ill. 2: balance 2,06,543 over credits V 85,326, W 38,443, X 50,000, Y 50,000, Z 30,000.
        got = largest_remainder(20654300, [8532600, 3844300, 5000000, 5000000, 3000000])
        want = [6944697, 3128882, 4069508, 4069508, 2441705]
        need(got == want and sum(got) == 20654300, f"got {got}")
        return "V 69,446.97  W 31,288.82  X 40,695.08  Y 40,695.08  Z 24,417.05  = 2,06,543.00"

    def exact_sums():
        rnd = random.Random(17122026)
        for _ in range(1000):
            weights = [rnd.randint(0, 10**8) for _ in range(rnd.randint(1, 8))]
            weights[0] += 1
            total = rnd.randint(0, 10**9)
            parts = largest_remainder(total, weights)
            need(len(parts) == len(weights) and sum(parts) == total, f"{total} over {weights} gave {parts}")
        return "1,000 random splits"

    run("round trip: every model through JSON", round_trip)
    run("reject a float amount (Python input)",
        lambda: must_reject(lambda: Observation.model_validate({**obs.model_dump(), "amount_paise": 5000000.0})))
    run("reject a float amount (JSON input)", float_amount_json)
    run("reject a naive time (Python and JSON input)", naive_time)
    run("reject a time with another offset", other_offset)
    run("largest_remainder: SOP Annexure V Ill. 2 pro-rata shares", sop_ill2)
    run("largest_remainder: parts always add up exactly", exact_sums)
    return results


def main() -> int:
    results = self_check()
    print(f"Sakshya-Trail contracts v{CONTRACTS_VERSION}: self-checks")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    passed = sum(ok for _, ok, _ in results)
    print(f"{passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
