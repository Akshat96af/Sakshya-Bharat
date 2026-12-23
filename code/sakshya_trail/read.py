"""Reading: bank statements (columns mapped to standard names), the synthetic trail report, NCRP complaints and
screenshots, one Observation per row with its source (file, sheet or page, row, sha256), plus the balance chain
of every statement.

    read.run(case_id, db) -> list[Observation]

Any file type, any category (uv, 23 Dec): the category the file was sorted into, or the one the officer set, decides
which reader is used; the file's type (formats, anyfile) only decides how its rows or printed lines are taken out.
A statement, complaint or trail report is read from rows (a CSV, TSV, XLSX, XLSM, XLS or ODS sheet; the lines and
tables of a Word, web, RTF or text file) when they hold its columns, else from printed lines (a PDF, a picture read
by OCR, a text file laid out): the same column rules either way. A screenshot is a picture (an iPhone HEIC photo is
made PNG for OCR) or the pages of a PDF, each drawn as a picture and read as one (its claims' sources name the page,
boxes in PDF points); a file of another type kept as a screenshot gives UNKNOWN_LAYOUT with the reason. Layouts:
known:text_columns (a Word, web or text file's printed lines), known:picture_ocr_columns (a photo read by OCR).
A trail report printed (PDF, picture, text) has its victims' table and its actions table found anywhere in its lines
(doc_trail_report); a complaint whose payments are a table of a sheet or a Word file is read from its rows
(sheet_complaint).

Only files sorted as statement, trail report, complaint or screenshot are read. Every value comes from a cell of the
file (method parser, ai_read false). Which column is which is decided by the header words, so banks that name their
columns differently ("Withdrawal Amount (INR)", "Debit", "Withdrawal") are read by the same code (layout
known:std_columns). A file whose columns are not recognised gives UNKNOWN_LAYOUT and no rows; nothing is guessed.
A case copy whose sha256 is no longer the one taken at intake is not read (HASH_CHANGED, serious).

PDF statements (pdfread) go through the same column rules and balance chain: the text layer (layout
known:pdf_columns) or OCR of a scanned page (known:pdf_ocr_columns, each row's lowest OCR confidence kept, rows
below pdfread.LOW_CONF flagged OCR_LOW_CONFIDENCE). A row's source is its page, its line on the page and the box
around it. A PDF from which no text could be read asks the officer to type the rows (FILE_UNREADABLE); a statement
the officer typed (review.type_statement) is read from that form (known:officer_typed, confirmed by the officer).
NCRP complaint PDFs: the acknowledgement number and the transaction table give one claim per payment (claims are
compared with the trail, never used as payments); no table asks for the officer's form (review.type_payment).

Opening balance (D-19): the printed opening line, else the first row's balance - credit + debit, else none (the
split then assumes Rs 0 and says so). Every row is checked: previous balance + credit - debit = printed balance;
a row that does not continue is a serious BALANCE_BREAK naming the row (the chain goes on from the printed
balance, so one misread gives at most two breaks). Overdrafts are allowed (the split reports them).

Trail report (synthetic layout "modelled on published descriptions", design B3.5): sheet "Fraudulent Transaction
Details" (the complainant's own payments) and sheet "Action Taken by Bank" grouped by "Layer : n" rows. A
"Money Transfer to" row is money arriving into that row's account from "Transferred From"; withdrawal and hold
rows are actions on the row's account. Date-only times are kept at 00:00 with raw["ts_precision"] = "date".
"""

import hashlib
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from time import perf_counter

from sakshya_trail import anyfile, formats, log, pdfread, printout, progress, tables
from sakshya_trail.common import cut_handle, make_check, norm, norm_label, plural, snake, source_of
from sakshya_trail.contracts import (
    IST,
    CheckCode,
    CheckStage,
    Direction,
    Evidence,
    EvidenceKind,
    EvidenceStatus,
    ExitType,
    Observation,
    ObservationKind,
    Provenance,
    ProvenanceMethod,
    ReportRowKind,
    Severity,
    Source,
    Statement,
    TimeRef,
    TxnStatus,
    TxnType,
)
from sakshya_trail.fmt import fmt_rs
from sakshya_trail.intake import integrity_check, verify_copies

LAYOUT = "known:std_columns"
PDF_LAYOUT, PDF_OCR_LAYOUT, TYPED_LAYOUT = "known:pdf_columns", "known:pdf_ocr_columns", "known:officer_typed"
PRINTOUT_LAYOUT = "known:pdf_printout"        # a line-printer print: | bars, wrapped rows (printout.py)
TEXT_LAYOUT, PICTURE_LAYOUT = "known:text_columns", "known:picture_ocr_columns"   # a Word/text file; a photo
MONEY_ROLES = ("debit", "credit", "amount", "balance", "drcr")
HEADER_SCAN_ROWS = 60

# ---------------------------------------------------------------- header words (after common.norm)

STATEMENT_ROLES: dict[str, frozenset[str]] = {
    "date": frozenset({"tran date", "txn date", "transaction date", "date", "posting date", "trans date",
                       "txn date time", "transaction date time", "date time", "post date", "tran date time"}),
    "value_date": frozenset({"value date", "value dt"}),
    "narration": frozenset({"particulars", "description", "narration", "transaction remarks", "remarks", "details",
                            "transaction details", "transaction particulars", "transaction description"}),
    "time": frozenset({"time", "txn time", "transaction time", "tran time", "posting time"}),
    "utr": frozenset({"utr", "utr no", "utr number", "rrn", "utr rrn", "rrn no", "utr ref no"}),   # wins over ref
    "ref": frozenset({"ref no", "chq ref no", "cheque ref no", "ref no cheque no", "reference no",
                      "reference number", "cheque no", "chq no", "ref cheque no", "chq no ref no",
                      "cheque no ref no", "ref number", "ref"}),
    "status": frozenset({"status", "txn status", "transaction status"}),
    "debit": frozenset({"debit", "withdrawal", "withdrawals", "withdrawal amount", "debit amount", "dr",
                        "dr amount", "withdrawal amt", "debits"}),
    "credit": frozenset({"credit", "deposit", "deposits", "deposit amount", "credit amount", "cr", "cr amount",
                         "deposit amt", "credits"}),
    "balance": frozenset({"balance", "closing balance", "running balance", "available balance", "balance amount"}),
    "serial": frozenset({"s no", "sl no", "sr no", "sno", "serial no"}),
    "amount": frozenset({"amount", "transaction amount", "txn amount", "tran amount", "amt"}),   # with a Dr/Cr column
    "drcr": frozenset({"dr cr", "cr dr", "debit credit", "credit debit", "d c", "c d", "dr cr indicator",
                       "debit credit indicator"}),
}
_DR_MARKS = frozenset({"dr", "d", "debit", "withdrawal"})
_CR_MARKS = frozenset({"cr", "c", "credit", "deposit"})
_STATUS = {"failed": TxnStatus.failed, "failure": TxnStatus.failed, "fail": TxnStatus.failed,
           "declined": TxnStatus.failed, "rejected": TxnStatus.failed, "reversed": TxnStatus.reversed,
           "reversal": TxnStatus.reversed, "returned": TxnStatus.reversed}
_BLANKS = frozenset({"", "-", "--", "nil", "na", "n a"})
_REVERSAL = re.compile(r"\b(REV|REVERSAL|REVERSED|RVSL|REVSL|REVERSE)\b|(?:UPI|IMPS|NEFT|RTGS)REV\b", re.I)
_ACCOUNT_LIKE = re.compile(r"(?=(?:.*\d){4})[0-9A-Za-z*@._/-]{4,40}")
_MASK = re.compile(r"[Xx*]{2,}")


def is_masked(acct: str | None) -> bool:
    """An account number printed with hidden digits (XXXXXXXX1234, ****1234): it names no single account."""
    return bool(acct and "@" not in acct and _MASK.search(acct))
_ACCOUNT_WORDS = frozenset({"account no wallet id", "account no", "account number", "wallet id",
                            "account wallet id", "account no wallet id upi id"})
_UTR_WORDS = frozenset({"transaction id utr", "utr", "transaction id", "utr no", "rrn", "utr rrn"})
_BANK_WORDS = frozenset({"bank", "bank name", "bank wallet", "bank wallet name"})
VICTIM_ROLES: dict[str, frozenset[str]] = {
    "serial": STATEMENT_ROLES["serial"],
    "complainant": frozenset({"complainant", "complainant name", "victim name", "name of complainant"}),
    "account": _ACCOUNT_WORDS, "utr": _UTR_WORDS,
    "ts": frozenset({"transaction date time", "transaction date", "txn date", "date time", "txn date time"}),
    "amount": frozenset({"amount", "transaction amount"}),
    "bank": _BANK_WORDS,
    "sub_category": frozenset({"sub category", "category"}),
}
HEADER_NAMES = frozenset().union(*STATEMENT_ROLES.values(), *VICTIM_ROLES.values())   # to cut PDF header names
ACTION_ROLES: dict[str, frozenset[str]] = {
    "serial": STATEMENT_ROLES["serial"], "account": _ACCOUNT_WORDS, "utr": _UTR_WORDS,
    "action": frozenset({"action taken", "action", "action type"}),
    "bank": _BANK_WORDS,
    "from": frozenset({"transferred from", "from account", "sender account"}),
    "ts": frozenset({"txn date", "transaction date", "transaction date time", "txn date time"}),
    "amount": frozenset({"transaction amount", "amount", "txn amount"}),
    "disputed": frozenset({"disputed amount", "dispute amount"}),
    "place": frozenset({"atm id place", "atm id", "atm place", "place"}),
    "ref": frozenset({"reference no remarks", "remarks", "reference no"}),
    "by": frozenset({"action taken by"}),
    "action_date": frozenset({"date of action", "action date"}),
}
ACTION_KINDS: dict[str, ReportRowKind] = {
    "money transfer to": ReportRowKind.money_transfer_to,
    "withdrawal through atm": ReportRowKind.withdrawal_through_atm,
    "withdrawal through pos": ReportRowKind.withdrawal_through_pos,
    "cash withdrawal through cheque": ReportRowKind.cash_withdrawal_through_cheque,
    "aeps": ReportRowKind.aeps,
    "transaction put on hold": ReportRowKind.transaction_put_on_hold,
    "other": ReportRowKind.other, "others": ReportRowKind.other,
    "others less than 500": ReportRowKind.others_less_than_500,
    "other less than 500": ReportRowKind.others_less_than_500,
    "wrong transaction": ReportRowKind.wrong_transaction,
    "old transaction": ReportRowKind.old_transaction,
}
EXIT_OF_KIND: dict[ReportRowKind, ExitType] = {
    ReportRowKind.withdrawal_through_atm: ExitType.atm,
    ReportRowKind.withdrawal_through_pos: ExitType.pos,
    ReportRowKind.cash_withdrawal_through_cheque: ExitType.cheque,
    ReportRowKind.aeps: ExitType.aeps,
}
TXN_OF_EXIT: dict[ExitType, TxnType] = {ExitType.atm: TxnType.ATM, ExitType.aeps: TxnType.AEPS,
                                        ExitType.pos: TxnType.POS, ExitType.cheque: TxnType.CHEQUE,
                                        ExitType.crypto: TxnType.OTHER, ExitType.bank_charge: TxnType.OTHER}
_META_BANK = frozenset({"bank name", "bank", "name of bank"})
_META_ACCOUNT = frozenset({"account number", "account no", "a c no", "ac no", "a c number", "account", "acct no",
                           "account num"})
_META_HOLDER = frozenset({"account holder", "name", "customer name", "account name", "holder name",
                          "account holder name"})
_META_PERIOD = frozenset({"statement period", "period", "from", "statement from"})
_META_OPENING = frozenset({"opening balance", "opening bal"})
_META_LABELS = _META_BANK | _META_ACCOUNT | _META_HOLDER | _META_PERIOD | _META_OPENING
_META_SQUASHED = {k.replace(" ", ""): k for k in sorted(_META_LABELS)}   # 'accountno' -> 'account no'

# ---------------------------------------------------------------- values


def paise(value) -> int | None:
    """Rupees as printed -> whole paise. 20000 -> 2000000; "1,23,456.78" -> 12345678; "500.00 Dr" -> -50000."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value * 100
    if isinstance(value, float):
        number = Decimal(repr(value))
    else:
        text = str(value).strip().replace(",", "").replace("₹", "")
        text = re.sub(r"^(rs\.?|inr)\s*", "", text, flags=re.I)
        mark = re.search(r"(?<![A-Za-z])(dr|cr)\.?$", text, flags=re.I)
        if mark:
            text = text[:mark.start()].strip()
        paren = text.startswith("(") and text.endswith(")")
        if paren:
            text = text[1:-1].strip()
        if not text:
            return None
        try:
            number = Decimal(text)
        except InvalidOperation:
            return None
        negative = paren or number < 0
        if mark and mark.group(1).lower() == "cr" and negative:
            return None                                    # a minus sign with a credit mark: not readable
        number = -abs(number) if negative or (mark and mark.group(1).lower() == "dr") else abs(number)
    if not number.is_finite():
        return None
    return int((number * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


_TS_FORMATS = [
    ("%d-%m-%Y %H:%M:%S", "second"), ("%d-%m-%Y %H:%M", "minute"), ("%d/%m/%Y %H:%M:%S", "second"),
    ("%d/%m/%Y %H:%M", "minute"), ("%d/%m/%Y %I:%M %p", "minute"), ("%d/%m/%Y %I:%M:%S %p", "second"),
    ("%d-%m-%Y %I:%M %p", "minute"), ("%d-%m-%Y %I:%M:%S %p", "second"), ("%Y-%m-%d %H:%M:%S", "second"),
    ("%Y-%m-%dT%H:%M:%S", "second"), ("%Y-%m-%d %H:%M", "minute"), ("%d-%b-%Y %H:%M:%S", "second"),
    ("%d-%b-%Y %H:%M", "minute"), ("%d %b %Y %H:%M:%S", "second"), ("%d %b %Y %H:%M", "minute"),
    ("%d-%m-%Y", "date"), ("%d/%m/%Y", "date"), ("%d.%m.%Y", "date"), ("%Y-%m-%d", "date"), ("%d-%b-%Y", "date"),
    ("%d %b %Y", "date"), ("%d-%m-%y", "date"), ("%d/%m/%y", "date"), ("%d %B %Y", "date"), ("%d-%B-%Y", "date"),
    ("%d/%m/%y %H:%M:%S", "second"), ("%d/%m/%y %H:%M", "minute"), ("%d/%m/%y %I:%M %p", "minute"),
    ("%d/%m/%y %I:%M:%S %p", "second"), ("%d-%m-%y %H:%M:%S", "second"), ("%d-%m-%y %H:%M", "minute"),
    ("%d-%m-%y %I:%M %p", "minute"), ("%d-%m-%y %I:%M:%S %p", "second"),
]
_TIME_FORMATS = ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p")


def parse_ts(value) -> tuple[datetime, str] | None:
    """A printed date or date-time (day first, as Indian banks print them) -> (IST time, precision)."""
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(IST).replace(tzinfo=None)
        value = value.replace(microsecond=0)
        return value.replace(tzinfo=IST), "second" if value.second else "minute"
    if isinstance(value, date):
        return datetime.combine(value, time(0), IST), "date"
    if value is None:
        return None
    text = " ".join(str(value).split())
    for fmt, precision in _TS_FORMATS:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=IST), precision
        except ValueError:
            continue
    return None


def with_time(day, clock):
    """A date cell and a separate time cell as one printed date-time (the date cell alone when no time)."""
    if clock is None:
        return day
    got = parse_ts(day)
    if got is None:
        return day
    if isinstance(clock, datetime):
        clock = clock.time()
    if not isinstance(clock, time):
        for fmt in _TIME_FORMATS:
            try:
                clock = datetime.strptime(" ".join(str(clock).split()), fmt).time()
                break
            except ValueError:
                continue
        else:
            return day
    return f"{got[0]:%d-%m-%Y} {clock:%H:%M:%S}" if clock.second else f"{got[0]:%d-%m-%Y} {clock:%H:%M}"


def parse_date(value) -> date | None:
    got = parse_ts(value)
    return got[0].date() if got else None


_DATE_IN_TEXT = re.compile(r"\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[ -][A-Za-z]{3,9}[ -]\d{4}")


def dates_in(cells) -> list[date]:
    out = []
    for cell in cells:
        if isinstance(cell, (datetime, date)):
            out.append(cell.date() if isinstance(cell, datetime) else cell)
            continue
        for text in _DATE_IN_TEXT.findall(str(cell)):
            d = parse_date(text)
            if d:
                out.append(d)
    return out


_TEXT_MARK = re.compile(r'^(?:\'|="(.*)"$)')              # Excel's text markers: '123 and ="123"
_REF_LABEL = re.compile(r"^(?:utr|rrn|ref(?:erence)?)(?:\s*(?:no\.?|number))?(?:\s*[:#-]\s*|\s+)", re.I)


def account_text(value) -> str | None:
    """An account number or UPI id as text (numbers from spreadsheets lose no digits, spaces and Excel's text
    markers dropped)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    mark = _TEXT_MARK.match(text)
    if mark:
        text = mark.group(1) if mark.group(1) is not None else text[1:]
    text = re.sub(r"\s+", "", text)
    return text or None


_AMOUNT_SHAPED = re.compile(r"^\s*(?=[^\s]*\d)(?:rs\.?|inr|\u20b9)?\s*[\dOoIlSs][\dOoIlSs,]*(?:\.[\dOoIlSs]{1,2})?\s*$",
                            re.I)
_DATE_SHAPED = re.compile(r"^\s*(?=\S*\d)[\dOoIl]{1,2}[/.-](?:[\dOoIl]{1,2}|[A-Za-z]{3})[/.-][\dOoIl]{2,4}(?:\s|$)")


def _row_key(cells) -> list[str]:
    """A row's cells as compared with its header's: words only, so a repeated header is known."""
    return [norm(str(c)) if c is not None else "" for c in cells]


def _unreadable(value) -> bool:
    """A cell that holds something, but not an amount (an empty cell, a dash or 'NA' is not unreadable)."""
    return value is not None and norm(value) not in _BLANKS and paise(value) is None


def utr_text(value) -> str | None:
    """A UTR or reference: letters and digits, 6 to 35 long; a printed label ("UTR:", "UTR No.", "RRN-") is
    dropped, a reference that only starts with such letters is kept."""
    if isinstance(value, str):
        value = _REF_LABEL.sub("", value.strip().lstrip("'"))
    text = account_text(value)
    ok = text and re.fullmatch(r"[A-Za-z0-9]{6,35}", text) and sum(ch.isdigit() for ch in text) >= 4
    return text if ok else None


def cell_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return str(value)


_ACCT = re.compile(r"^[0-9]{9,18}$")
_VPA = re.compile(r"^[A-Za-z0-9.\-_]{2,}@[A-Za-z0-9.\-_]{2,}$")
_CHARGE = re.compile(r"\b(CHG|CHGS|CHRG|CHARGE|CHARGES|SMS|GST|FEE|FEES|AMC)\b", re.I)
_SKIP_WORDS = frozenset({"WDL", "CW", "DR", "CR", "WITHDRAWAL", "CASH"})
# a rail named with a bank's prefix or suffix: IMPSUAIB, UNAWBNEFT, E01UPI, A01IMPSREV (Bank of India prints)
_RAIL = re.compile(r"^[A-Z0-9]{0,6}?(UPI|IMPS|NEFT|RTGS)[A-Z]{0,8}$")


@dataclass
class Narration:
    """What a bank's narration says: payment type, exit, UTR, the other party, the cash-out place."""
    txn_type: TxnType = TxnType.OTHER
    exit_type: ExitType | None = None
    utr: str | None = None
    party: str | None = None
    acct: str | None = None
    upi: str | None = None
    place: str | None = None


def parse_narration(text: str | None, direction: Direction) -> Narration:
    """'UPI/CR/435100000001/999100000101/SBI' -> UPI, UTR, account; 'ATM-WDL/S1AW000123/DEHRADUN' -> ATM exit.
    Only a debit can be a cash-out: a credit naming an ATM (a reversal) is money coming in."""
    n = _narration(text, direction)
    if direction != Direction.debit:
        n.exit_type = None
    return n


_IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")


def _dash_narration(s: str, n: Narration) -> Narration:
    """Dash-separated narrations some banks print: 'UPI-REKHA S-rekha.63@axl-PUNB0421400-400425341646-PAYMENT',
    'IMPS-412345678901-999200000201-AXIS', 'NEFT-SBINN26307209457-RAHUL-999200000201'. The UTR is the reference
    after the IFSC (else the first UTR-like token); the other party is the UPI ID, else an account number that
    is not the UTR. Nothing is guessed when neither is printed."""
    parts = [t.strip() for t in s.split("-") if t.strip()]
    utr = None
    for i, t in enumerate(parts):
        if _IFSC.match(t.upper()) and i + 1 < len(parts) and utr_text(parts[i + 1]):
            utr = utr_text(parts[i + 1])
            break
    if utr is None:
        utr = next((utr_text(t) for t in parts[1:] if utr_text(t) and sum(ch.isdigit() for ch in t) >= 10), None)
    n.utr = utr
    upi = next((t for t in parts if _VPA.match(t) and not cut_handle(t)), None)
    if upi:
        n.party, n.upi = upi, upi.lower()
        return n
    acct = next((t for t in parts[1:] if _ACCT.match(t) and t != utr), None)
    if acct:
        n.party = n.acct = acct
    return n


def _narration(text: str | None, direction: Direction) -> Narration:
    n = Narration()
    s = (text or "").strip()
    up = s.upper()
    tokens = [t.strip() for t in re.split(r"[/|]", s) if t.strip()]
    if len(tokens) > 1 and tokens[0].upper() in ("REV", "REVERSAL", "RVSL"):
        tokens = tokens[1:]                         # 'REV/IMPSUAIB/<utr>/...': the reversed payment's rail and UTR
    head = tokens[0].upper() if tokens else ""
    rail = _RAIL.match(head)
    places = [t for t in tokens[1:] if t.upper() not in _SKIP_WORDS]
    if (direction == Direction.debit and head.startswith(("ATM", "NFS", "POS")) and _CHARGE.search(up)
            and not re.search(r"\bWDL\b|WITHDRAW|\bCASH\b|\bCW\b", up)):
        n.exit_type = ExitType.bank_charge          # 'ATM AMC CHG INCL GST': the card's fee, not cash taken out
        return n
    if head.startswith(("ATM", "NFS")):
        n.txn_type, n.exit_type = TxnType.ATM, ExitType.atm
    elif head.startswith("AEPS"):
        n.txn_type, n.exit_type = TxnType.AEPS, ExitType.aeps
    elif head.startswith("POS"):
        n.txn_type, n.exit_type = TxnType.POS, ExitType.pos
    elif head.startswith(("UPI", "IMPS", "NEFT", "RTGS")) or rail:
        n.txn_type = TxnType(next((k for k in ("UPI", "IMPS", "NEFT", "RTGS") if head.startswith(k)), None)
                             or rail.group(1))
        if len(tokens) == 1 and "-" in s:
            return _dash_narration(s, n)
        rest = tokens[1:]
        if rest and rest[0].upper() in ("CR", "DR"):
            rest = rest[1:]
        if rest and utr_text(rest[0]):
            n.utr, rest = utr_text(rest[0]), rest[1:]
        if rest and rest[0].upper() in ("CR", "DR"):
            rest = rest[1:]                         # 'UPI/<utr>/CR/<name>/...': the direction after the UTR
        if rest:
            n.party = rest[0]
            party = account_text(rest[0]) or ""
            if _ACCT.match(party):
                n.acct = party
            elif _VPA.match(party) and not cut_handle(party):     # 'x@yb' is OCR's cut-off 'x@ybl': not used
                n.upi = party.lower()
        return n
    elif head.startswith(("CHQ", "CHEQUE", "CLG")) or " CHQ" in up:
        n.txn_type = TxnType.CHEQUE
        if direction == Direction.debit and ("CASH" in up or "SELF" in up):
            n.exit_type = ExitType.cheque
        return n
    elif "CASH" in up and direction == Direction.debit:
        n.txn_type, n.exit_type = TxnType.CASH, ExitType.cheque       # cash at the branch counter: money left
        return n
    elif "CASH" in up:
        n.txn_type = TxnType.CASH
        return n
    elif direction == Direction.debit and _CHARGE.search(up):
        n.exit_type = ExitType.bank_charge
        return n
    else:
        return n
    n.place = places[0] if places else None
    return n


# ---------------------------------------------------------------- headers


def find_header(rows: list[tables.Row], roles: dict[str, frozenset[str]], required) -> tuple | None:
    """First row (within the first rows) whose cells name the required columns: (row number, role -> column
    index, column index -> printed header)."""
    for row_no, cells in rows[:HEADER_SCAN_ROWS]:
        found: dict[str, int] = {}
        printed: dict[int, str] = {}
        for i, cell in enumerate(cells):
            if cell is None or not isinstance(cell, str):
                continue
            words = norm_label(cell)                    # OCR's "Particu1ars" read as particulars
            bare = " ".join(w for w in words.split() if w not in ("dr", "cr")) or words   # 'Debit (Dr)' -> debit
            printed[i] = cell
            for role, names in roles.items():
                if (words in names or bare in names) and role not in found:
                    found[role] = i
                    break
        if required(found):
            return row_no, found, printed
    return None


def statement_header(rows):
    """Date, the money columns (debit and credit, or one amount and a Dr/Cr column) and a narration or reference."""
    return find_header(rows, STATEMENT_ROLES,
                       lambda f: "date" in f and ({"debit", "credit"} <= f.keys() or {"amount", "drcr"} <= f.keys())
                       and ("narration" in f or "ref" in f or "utr" in f))


def _sections(rows: list[tables.Row]) -> list[list[tables.Row]]:
    """A sheet holding several accounts: a new section starts at an account line printed after a header."""
    header = statement_header(rows)
    if not header:
        return [rows]
    starts, last_header = [0], header[0]
    for i, (row_no, cells) in enumerate(rows):
        values = [c for c in cells if c is not None]
        if row_no <= last_header or not values or not isinstance(values[0], str):
            continue
        label = values[0].partition(":")[0]
        if norm(label) in _META_ACCOUNT and (len(values) > 1 or values[0].partition(":")[2].strip()):
            starts.append(i)
            again = statement_header(rows[i:])
            last_header = again[0] if again else row_no
    return [rows[a:b] for a, b in zip(starts, [*starts[1:], len(rows)], strict=True)]


def action_header(rows):
    return find_header(rows, ACTION_ROLES, lambda f: {"account", "action", "amount"} <= f.keys())


def victim_header(rows):
    return find_header(rows, VICTIM_ROLES,
                       lambda f: {"account", "amount", "ts"} <= f.keys() and ("complainant" in f or "utr" in f))


def anywhere(finder):
    """finder (statement_header, victim_header, action_header) looking at every row, not only the first
    HEADER_SCAN_ROWS: a printed trail report's actions table can start on page 2."""
    def find(rows):
        for start in range(0, max(len(rows), 1), HEADER_SCAN_ROWS):
            found = finder(rows[start:])
            if found:
                return found
        return None
    return find


def has_header(sheets: list[tables.Sheet], finder) -> bool:
    return any(anywhere(finder)(rows) for _, rows in sheets)


def _parts(rows: list[tables.Row], finders) -> list[list[tables.Row]]:
    """A sheet cut at each header row (a document or CSV holding the victims' table and the banks' actions one below
    the other): each part runs from one header to the next; the lines above the first header stay with it."""
    heads = [i for i, row in enumerate(rows) if sum(isinstance(c, str) for c in row[1]) >= 3
             and any(f([row]) for f in finders)]
    if len(heads) <= 1:
        return [rows]
    cuts = [0, *heads[1:], len(rows)]
    return [rows[a:b] for a, b in zip(cuts, cuts[1:], strict=False)]


def sheet_ack(sheets: list[tables.Sheet]) -> str | None:
    """The 14-digit NCRP acknowledgement number printed in the first rows of a sheet ("Acknowledgement No. | ...")."""
    for _, rows in sheets:
        for _, cells in rows[:HEADER_SCAN_ROWS]:
            m = pdfread._ACK.search(" ".join(cell_text(c) or "" for c in cells))
            if m:
                return m.group(1)
    return None


def is_trail_report(sheets: list[tables.Sheet]) -> bool:
    return any(action_header(rows) for _, rows in sheets)


def is_statement(sheets: list[tables.Sheet]) -> bool:
    return any(statement_header(rows) for _, rows in sheets)


# ---------------------------------------------------------------- statements


def _first_value(cells, after: int = 0):
    for c in cells[after:]:
        if c is not None:
            return c
    return None


def _meta_label(text) -> str:
    """norm_label, and a label OCR printed without its spaces ('Acc0untNo' -> 'account no'; a scanned statement in
    test case UV01 was dropped whole because of it)."""
    label = norm_label(text)
    if label in _META_LABELS:
        return label
    return _META_SQUASHED.get(label.replace(" ", ""), label)


def _meta(rows) -> dict:
    """Account details printed above the columns: bank, account, holder, period, opening balance."""
    m: dict = {"bank": None, "account": None, "holder": None, "period": None, "opening": None, "opening_row": None}
    for row_no, cells in rows:
        values = [c for c in cells if c is not None]
        if values and isinstance(values[0], str) and ":" in values[0]:      # "Account No : 1234" in one cell
            label, _, rest = values[0].partition(":")
            if _meta_label(label) in _META_LABELS:                          # OCR's "Acc0unt No" too
                values = [label, *([rest.strip()] if rest.strip() else []), *values[1:]]
        if len(values) < 2:
            continue
        label, rest = _meta_label(values[0]), values[1:]
        if label in _META_BANK and m["bank"] is None:
            m["bank"] = str(rest[0]).strip()
        elif label in _META_ACCOUNT and m["account"] is None:
            m["account"] = account_text(rest[0])
        elif label in _META_HOLDER and m["holder"] is None:
            m["holder"] = str(rest[0]).strip()
        elif label in _META_PERIOD and m["period"] is None:
            found = dates_in(rest)
            if len(found) >= 2:
                m["period"] = (found[0], found[1])
        elif label in _META_OPENING and m["opening"] is None:
            m["opening"], m["opening_row"] = paise(rest[0]), row_no
    return m


class _Reading:
    """Observations, statements, checks and notes of one read run."""

    def __init__(self, case_id: str, revision: int):
        self.case_id, self.revision = case_id, revision
        self.obs: list[Observation] = []
        self.statements: list[Statement] = []
        self.screens: list = []                           # ScreenReading per screenshot (v2.3)
        self.checks = []
        self.notes: list[str] = []
        self._places: dict[int, pdfread.Place] = {}       # the PDF being read: each row's page, line and box
        self._layout, self._ocr_label, self._typed = LAYOUT, None, False
        self.first_check = 0                              # reading some files only: number checks after the kept ones

    def _src(self, ev: Evidence, sheet=None, row_no=None) -> Source:
        """A row's source: sheet and row of a table; page, line and box of a PDF."""
        p = self._places.get(row_no) if row_no is not None else None
        if p is None:
            return source_of(ev, sheet, None if self._typed else row_no)
        return Source(evidence_id=ev.evidence_id, file=ev.file, sha256=ev.sha256, page=p.page, row=p.line,
                      bbox=p.bbox)

    def _at(self, row_no) -> str:
        """Where a row is, in the officer's words: "row 12", "page 2, line 14", "typed row 3"."""
        p = self._places.get(row_no)
        if p is not None:
            return f"page {p.page}, line {p.line}"
        return f"typed row {row_no}" if self._typed else f"row {row_no}"

    def check(self, code, severity, message, likely_cause, what_to_do, **kw):
        n = self.first_check + len(self.checks) + 1
        self.checks.append(make_check(f"read-{n:03d}", self.case_id, self.revision, CheckStage.reading, code,
                                      severity, message, likely_cause, what_to_do, **kw))

    def unknown_layout(self, ev: Evidence, why: str) -> None:
        self.check(CheckCode.UNKNOWN_LAYOUT, Severity.warn, f"{ev.file}: {why}; no rows were taken from it.",
                   "a bank or report layout the tool does not know yet, or not a statement",
                   "Open the file; enter its rows, or ask for the bank's standard statement (CSV/XLSX).",
                   sources=[source_of(ev)], confidence=1.0)

    # ------------------------------------------------------------ screenshots (claims, never payments)

    def screenshot(self, ev: Evidence, data: bytes, suffix: str = "") -> None:
        """A picture of the case: what OCR read, and the payment it shows as a claim (claims.py). A picture the OCR
        worker does not open itself (HEIC) is read as an upright PNG; a PDF is read page by page, each page drawn as
        a picture; any other type is no screenshot (UNKNOWN_LAYOUT, with the reason)."""
        real = anyfile.real_suffix(data, suffix)
        fam = formats.family(f"x{real}")
        if fam == "pdf":
            self._pdf_screenshot(ev, data)
            return
        if fam != "image":
            what = {"sheet": "a table", "text": "a text or Word file"}.get(fam or "", f"a {real or 'typeless'} file")
            self.unknown_layout(ev, f"a screenshot is read from a picture or the pages of a PDF, and this is {what}; "
                                    "set its kind to what it holds (statement, complaint, trail report) or add the "
                                    "picture itself")
            return
        picture = None
        if real and real not in anyfile.NATIVE:                 # HEIC/HEIF: made PNG for the OCR worker
            try:
                png = anyfile.picture_png(data)
            except Exception:  # noqa: BLE001 - claims says the picture cannot be opened, with the reason
                png = None
            if png is not None:
                sha = hashlib.sha256(png).hexdigest()
                picture = (pdfread.picture_file(png, sha), png, sha)
        self._screen(ev, data, picture)

    def _screen(self, ev: Evidence, data: bytes, picture=None, *, page: int | None = None, scale: float = 1.0,
                pages: int = 1) -> None:
        from sakshya_trail import claims  # OCR is loaded only when a case has pictures

        screen, obs, checks = claims.read_screenshot(ev, data, self.case_id, picture=picture,
                                                     tag="" if not page or page == 1 else f":p{page}")
        if page is not None:                                    # a PDF page: its sources name the page, in points
            screen = screen.model_copy(update={"extras": {**screen.extras, "page": str(page)}})
            obs = [o.model_copy(update={"source": _on_page(o.source, ev, page, scale),
                                        "field_sources": {k: _on_page(v, ev, page, scale)
                                                          for k, v in o.field_sources.items()}}) for o in obs]
            for c in checks:
                c["sources"] = [_on_page(x, ev, page, scale) for x in c.get("sources") or []]
                if pages > 1:
                    c["message"] = c["message"].replace(ev.file, f"{ev.file}, page {page}", 1)
        self.screens.append(screen)
        self.obs += obs
        for c in checks:
            self.check(c.pop("code"), c.pop("severity"), c.pop("message"), c.pop("likely_cause"),
                       c.pop("what_to_do"), **c)

    def _pdf_screenshot(self, ev: Evidence, data: bytes) -> None:
        """A screenshot kept as a PDF: each of its first anyfile.MAX_SCREEN_PAGES pages drawn as a picture
        (pdfread.OCR_DPI) and read as a screenshot."""
        drawn, count = anyfile.page_pictures(data)
        for no, png, dpi in drawn:
            sha = hashlib.sha256(png).hexdigest()
            self._screen(ev, png, (pdfread.picture_file(png, sha), png, sha), page=no, scale=72 / dpi,
                         pages=len(drawn))
        if count > len(drawn):
            self.notes.append(f"{ev.file}: a PDF of {count} pages kept as a screenshot; only the first "
                              f"{len(drawn)} were read")

    # ------------------------------------------------------------ statements

    def statement(self, ev: Evidence, sheets: list[tables.Sheet]) -> None:
        found = [(name, part, statement_header(part)) for name, rows in sheets for part in _sections(rows)]
        found = [(name, rows, h) for name, rows, h in found if h]
        if not found:
            self.unknown_layout(ev, "the statement's columns (date, debit, credit, narration) were not found")
            return
        for n, (sheet, rows, header) in enumerate(found, 1):
            tag = "" if len(found) == 1 else f"-{n}"
            self._statement_sheet(ev, f"S-{ev.evidence_id}{tag}", tag, sheet, rows, header)

    def _statement_sheet(self, ev, sid, tag, sheet, rows, header) -> None:
        header_row, col, printed = header
        meta = _meta([r for r in rows if r[0] < header_row])
        owner = meta["account"]
        if not owner or not _ACCOUNT_LIKE.fullmatch(owner):
            self.unknown_layout(ev, "the account number of the statement was not found above its columns"
                                + (f" ('{owner}' is not an account number)" if owner else ""))
            return
        if is_masked(owner):                          # kept apart from other accounts with the same last digits
            owner = f"{owner} ({meta['bank'] or ev.file})"
        opening, closing, closing_row = meta["opening"], None, None
        opening_row = meta["opening_row"]

        def cell(cells, role):
            i = col.get(role)
            return cells[i] if i is not None and i < len(cells) else None

        def printed_balance(cells):
            """The balance on a brought-forward or closing line: its balance cell, else the first amount after
            the label."""
            value = paise(cell(cells, "balance"))
            if value is None:
                values = [paise(c) for c in cells if c is not None and not isinstance(c, (datetime, date))]
                value = next((v for v in values if v is not None), None)
            return value

        out: list[Observation] = []
        skipped: list[int] = []
        head_key = _row_key(next((c for r, c in rows if r == header_row), []))
        for row_no, cells in rows:
            if row_no <= header_row or all(c is None for c in cells) or _row_key(cells) == head_key:
                continue                                    # the header printed again (a new page) is no row
            debit_cell, credit_cell = cell(cells, "debit"), cell(cells, "credit")
            debit, credit = paise(debit_cell), paise(credit_cell)
            unread = [v for v in (debit_cell, credit_cell, cell(cells, "amount")) if _unreadable(v)]
            unread_mark = False
            if "debit" not in col:                                  # one amount column and a Dr/Cr column
                amount, mark = paise(cell(cells, "amount")), norm(cell(cells, "drcr") or "")
                debit = abs(amount) if amount is not None and mark in _DR_MARKS else None
                credit = abs(amount) if amount is not None and mark in _CR_MARKS else None
                unread_mark = amount is not None and debit is None and credit is None
            if debit is None and credit is None and not unread_mark and not unread:
                words = f" {norm(' '.join(str(c) for c in cells if c is not None))} "
                if any(w in words for w in (" closing balance ", " closing bal ", " carried forward ", " c f ")):
                    closing, closing_row = printed_balance(cells), row_no
                elif any(w in words for w in (" opening balance ", " brought forward ", " b f ", " opening bal ")):
                    value = printed_balance(cells)
                    if opening is None:
                        opening, opening_row = value, row_no
                    elif value is not None and value != opening:
                        self.check(CheckCode.BALANCE_BREAK, Severity.serious,
                                   f"{ev.file}, {self._at(row_no)}: the brought-forward balance {fmt_rs(value)} is "
                                   f"not the opening balance {fmt_rs(opening)} printed above the columns.",
                                   "two statements joined, or a misread balance",
                                   "Compare both figures with the original statement.",
                                   expected={"balance_paise": opening}, observed={"balance_paise": value},
                                   sources=[self._src(ev, sheet, row_no)])
                else:
                    skipped.append(row_no)
                continue
            got = parse_ts(with_time(cell(cells, "date"), cell(cells, "time")))
            if got is None or (debit and credit) or unread_mark or unread:
                why = ("its amount " + ", ".join(repr(str(v)) for v in unread) + " could not be read" if unread
                       else "its date could not be read" if got is None else "its Dr/Cr mark could not be read"
                       if unread_mark else "it has both a debit and a credit")
                self.check(CheckCode.UNKNOWN_LAYOUT, Severity.warn,
                           f"{ev.file}, {self._at(row_no)}: {why}; the row is not used.",
                           "an unusual row in the statement", "Open the row and enter it by hand.",
                           sources=[self._src(ev, sheet, row_no)])
                continue
            ts, precision = got
            direction = Direction.debit if debit else (Direction.credit if credit else
                                                       (Direction.debit if debit is not None else Direction.credit))
            amount = abs(debit if direction == Direction.debit else credit)
            narration = cell_text(cell(cells, "narration"))
            narr = parse_narration(narration, direction)
            status = _STATUS.get(norm(cell_text(cell(cells, "status")) or ""), TxnStatus.ok)
            raw = {snake(printed[i]): cell_text(cells[i]) if i < len(cells) else None for i in sorted(printed)}
            raw["ts_precision"] = precision
            raw["narration"] = narration
            if narr.place:
                raw["exit_place"] = narr.place
            src, place = self._src(ev, sheet, row_no), self._places.get(row_no)
            ocr = place is not None and place.ocr
            out.append(Observation(
                obs_id=f"{ev.evidence_id}{tag}:r{row_no}", case_id=self.case_id, kind=ObservationKind.statement,
                statement_owner=owner, direction=direction,
                utr=utr_text(cell(cells, "utr")) or narr.utr or utr_text(cell(cells, "ref")),
                amount_paise=amount, ts=ts, counterparty_raw=narr.party, counterparty_upi=narr.upi,
                counterparty_acct=narr.acct, ts_ref=TimeRef(evidence_id=ev.evidence_id, column=printed[col["date"]],
                                                            row=None if place else row_no),
                value_date=parse_date(cell(cells, "value_date")), balance_after_paise=paise(cell(cells, "balance")),
                txn_type=narr.txn_type, exit_type=narr.exit_type, status=status, ai_read=False,
                confirmed_by_officer=False, statement_id=sid, row_index=row_no, raw=raw,
                field_sources={"ts": src} if place else {},
                fields_conf={k: place.conf for k in ("ts", "amount_paise", "utr", "balance_after_paise")}
                if ocr else {},
                source=src, provenance=Provenance(method=ProvenanceMethod.ocr_rules, model=self._ocr_label) if ocr
                else Provenance(method=ProvenanceMethod.parser)))
        if not out:
            if not any(k.code == CheckCode.UNKNOWN_LAYOUT and k.sources and k.sources[0].file == ev.file
                       and k.sources[0].row for k in self.checks):
                self.unknown_layout(ev, "the statement has columns but no rows with an amount")
            return
        out = self._pair_reversals(ev, out)
        if opening is None and out[0].balance_after_paise is not None:      # D-19: from the first row
            first = out[0]
            opening = first.balance_after_paise + (first.amount_paise if first.direction == Direction.debit
                                                   else -first.amount_paise)
        last = self._balance_chain(ev, sheet, out, opening, opening_row)
        if closing is not None and last is not None and closing != last:
            self.check(CheckCode.BALANCE_BREAK, Severity.serious,
                       f"{ev.file}: the printed closing balance {fmt_rs(closing)} is not the last row's balance "
                       f"{fmt_rs(last)}.", "a row was missed or misread, or the closing line belongs to another "
                       "period", "Compare the rows with the original statement.",
                       expected={"balance_paise": last}, observed={"balance_paise": closing},
                       sources=[self._src(ev, sheet, closing_row)])
        if closing is None:
            closing = last
        period = meta["period"] or (min(o.ts.date() for o in out), max(o.ts.date() for o in out))
        self.statements.append(Statement(
            statement_id=sid, evidence_id=ev.evidence_id, owner_acct=owner, bank=meta["bank"] or "bank not printed",
            period_start=period[0], period_end=period[1], opening_balance_paise=opening,
            closing_balance_paise=closing, row_count=len(out), layout=self._layout))
        self.obs.extend(out)
        if skipped:
            self.notes.append(f"{ev.file}: {len(skipped)} line(s) without an amount were not payments "
                              f"({'; '.join(self._at(n) for n in skipped[:10])})")

    def _pair_reversals(self, ev, out: list[Observation]) -> list[Observation]:
        """A credit marked as a reversal gives back the nearest earlier debit of the same amount in the same
        statement (same UTR when both print one, within 7 days): both rows are kept, marked reversed, and move
        no money (D-20). A reversal with no such debit is counted as money coming in (REVERSAL_UNPAIRED)."""
        used: set[int] = set()
        for i, o in enumerate(out):
            if o.direction != Direction.credit or not _REVERSAL.search(o.raw.get("narration") or ""):
                continue
            cands = [j for j in range(i) if j not in used and out[j].direction == Direction.debit
                     and out[j].amount_paise == o.amount_paise and out[j].status == TxnStatus.ok
                     and timedelta(0) <= o.ts - out[j].ts <= timedelta(days=7)
                     and (not (out[j].utr and o.utr) or out[j].utr.upper() == o.utr.upper())]
            if not cands:
                self.check(CheckCode.REVERSAL_UNPAIRED, Severity.warn,
                           f"{ev.file}, {self._at(o.row_index)}: a reversal of {o.amount_paise / 100:,.2f} with no "
                           "earlier debit of that amount in this statement; it is counted as money coming in.",
                           "the reversed payment is in an earlier statement, or the row is not a reversal",
                           "Find the payment it gives back, or confirm it is ordinary money coming in.",
                           obs_ids=[o.obs_id], sources=[o.source])
                continue
            j = cands[-1]
            used.add(j)
            pair = f"RV-{out[j].obs_id}"
            out[j] = out[j].model_copy(update={"status": TxnStatus.reversed, "reversal_pair_id": pair})
            out[i] = o.model_copy(update={"status": TxnStatus.reversed, "reversal_pair_id": pair})
            self.check(CheckCode.REVERSED_OR_FAILED, Severity.info,
                       f"{ev.file}: {self._at(o.row_index)} gives back the {o.amount_paise / 100:,.2f} of "
                       f"{self._at(out[j].row_index)}; both are kept and neither moves money.",
                       "a failed or reversed payment", "Nothing to do.", obs_ids=[out[j].obs_id, o.obs_id],
                       sources=[out[j].source, o.source])
        return out

    def _balance_chain(self, ev, sheet, out, opening, opening_row) -> int | None:
        """previous balance + credit - debit = printed balance, row by row; returns the last balance."""
        prev = opening
        for o in out:
            delta = o.amount_paise if o.direction == Direction.credit else -o.amount_paise
            if o.balance_after_paise is None:
                prev = None if prev is None else prev + delta
                continue
            if prev is not None and prev + delta != o.balance_after_paise:
                self.check(CheckCode.BALANCE_BREAK, Severity.serious,
                           f"{ev.file}, {self._at(o.row_index)}: the balance shown, {fmt_rs(o.balance_after_paise)}, "
                           f"does not follow from the row before ({fmt_rs(prev)} {'plus' if delta >= 0 else 'less'} "
                           f"{fmt_rs(abs(delta))} gives {fmt_rs(prev + delta)}).",
                           "a misread amount or balance, a missed row, or a page out of order",
                           "Open the source row and correct the value, or add the missing row.",
                           expected={"balance_paise": prev + delta}, observed={"balance_paise": o.balance_after_paise},
                           obs_ids=[o.obs_id], sources=[o.source])
            prev = o.balance_after_paise
        return prev

    # ------------------------------------------------------------ PDF statements and complaints

    def pdf_statement(self, ev: Evidence, data: bytes, doc: pdfread.Doc | None = None) -> None:
        """A statement PDF: its table cut into the header's columns, then read as any statement. Each row keeps its
        page, line and box; rows from scanned pages keep their lowest OCR confidence. doc: the printed lines of
        another file (anyfile.doc: a picture read by OCR, a Word or text file laid out), read the same way."""
        doc = doc or pdfread.load(data, ev.sha256)
        self.notes += [f"{ev.file}: {n}" for n in doc.notes]
        if not any(p.words for p in doc.pages):
            self._cannot_read(ev, doc, "Type the statement's rows in the form (Readings step), or add the bank's "
                                       "statement as CSV or XLSX.")
            return
        printed = printout.table(doc, parse_date=parse_ts, paise=paise)       # a line-printer print, else columns
        if printed:
            rows, places = printed
        else:
            rows, places, _ = pdfread.table(doc, statement_header, date_role="date", value_roles=MONEY_ROLES,
                                            parse_date=parse_ts, names=HEADER_NAMES)
        engines = sorted({p.engine for p in doc.ocr_pages if p.engine})
        self._places, self._ocr_label = places, ", ".join(engines) or None
        self._layout = PRINTOUT_LAYOUT if printed else _doc_layout(doc)
        before = len(self.obs)
        try:
            self.statement(ev, [(None, rows)])
            self._low_confidence(ev, self.obs[before:], "the statement")
        finally:
            self._places, self._layout, self._ocr_label = {}, LAYOUT, None
        if doc.ocr_pages:
            self.notes.append(f"{ev.file}: {plural(len(doc.ocr_pages), 'scanned page')} read by OCR "
                              f"({', '.join(engines) or 'an OCR engine'})")
        self._pages_missed(ev, doc)

    def _cannot_read(self, ev: Evidence, doc: pdfread.Doc, what_to_do: str) -> None:
        why = "; ".join(sorted({p.note for p in doc.pages if p.note})) or "no text in the file"
        self.check(CheckCode.FILE_UNREADABLE, Severity.warn,
                   f"{ev.file}: no text could be read from its {plural(len(doc.pages), 'page')} ({why}); nothing "
                   "was taken from it.", "a scanned file and no OCR engine on this computer, or a damaged scan",
                   what_to_do, sources=[source_of(ev)])

    def _pages_missed(self, ev: Evidence, doc: pdfread.Doc) -> None:
        """Some pages read, some not (over a limit, or scanned with no OCR engine): their rows are missing."""
        missed = doc.unread
        if missed and any(p.words for p in doc.pages):
            self.check(CheckCode.FILE_UNREADABLE, Severity.warn,
                       f"{ev.file}: {plural(len(missed), 'page')} could not be read (pages "
                       f"{', '.join(str(p.no) for p in missed[:12])}: {missed[0].note}); their rows are missing.",
                       "scanned pages and no OCR engine, or a file over the page limits",
                       "Open those pages and type their rows, or ask the bank for the statement as CSV or XLSX.",
                       sources=[source_of(ev)])

    def _low_confidence(self, ev: Evidence, obs: list[Observation], what: str) -> None:
        """Rows read by OCR with a value below pdfread.LOW_CONF: one check naming each row, for the officer."""
        low = [o for o in obs if o.fields_conf and min(o.fields_conf.values()) < pdfread.LOW_CONF]
        if not low:
            return
        named = "; ".join(self._at(o.row_index) if o.row_index else str(o.source.page) for o in low[:8])
        self.check(CheckCode.OCR_LOW_CONFIDENCE, Severity.warn,
                   f"{ev.file}: {plural(len(low), 'row')} of {what} read by OCR with low confidence ({named}"
                   + (f" and {len(low) - 8} more" if len(low) > 8 else "") + "); compare each with the page.",
                   "a faint or blurred scan, small print, or a stamp over the text",
                   "Open each row's source; correct a misread value, then confirm.",
                   obs_ids=[o.obs_id for o in low], sources=[o.source for o in low], confidence=min(
                       min(o.fields_conf.values()) for o in low))

    def complaint(self, ev: Evidence, data: bytes, doc: pdfread.Doc | None = None) -> None:
        """An NCRP complaint PDF: its acknowledgement number and one claim per row of its transaction table (the
        complainant's account, UTR, date and time, amount). No table: the officer types the payment. doc: the
        printed lines of another file (anyfile.doc), read the same way."""
        doc = doc or pdfread.load(data, ev.sha256)
        self.notes += [f"{ev.file}: {n}" for n in doc.notes]
        found = pdfread.ack_found(doc)
        ack = found[0] if found else None
        if found and found[1].ocr and found[1].conf < pdfread.LOW_CONF:
            place = found[1]
            self.check(CheckCode.OCR_LOW_CONFIDENCE, Severity.warn,
                       f"{ev.file}: the acknowledgement number {ack} was read by OCR with low confidence "
                       f"({place.conf:.2f}, page {place.page}); compare it with the page.",
                       "a faint or blurred scan, small print, or a stamp over the text",
                       "Open its source and compare the number with the page before the complaint is relied on.",
                       sources=[Source(evidence_id=ev.evidence_id, file=ev.file, sha256=ev.sha256, page=place.page,
                                       line_start=place.line, line_end=place.last, bbox=place.bbox)],
                       confidence=place.conf)
        form = ("Type the payment(s) from the complaint in the form: acknowledgement no., UTR, amount, date and "
                "time, from, to.")
        if not any(p.words for p in doc.pages):
            self._cannot_read(ev, doc, form)
            return
        rows, places, header = pdfread.table(doc, victim_header, date_role="ts", value_roles=("amount",),
                                             parse_date=parse_ts, names=HEADER_NAMES)
        engines = sorted({p.engine for p in doc.ocr_pages if p.engine})
        self._places = places
        made: list[Observation] = []
        try:
            if header is not None:
                made = self._complaint_rows(ev, rows, places, header, ack, ", ".join(engines) or None)
            self._low_confidence(ev, made, "the complaint's table")
        finally:
            self._places = {}
        self.obs += made
        if not made:
            self.check(CheckCode.UNKNOWN_LAYOUT, Severity.warn,
                       f"{ev.file}: NCRP complaint {ack or '(acknowledgement number not found)'}: no transaction "
                       "table could be read, so no payment was taken from it.",
                       "a complaint printed as free text, or a layout the tool does not know", form,
                       sources=[source_of(ev)])
        self._pages_missed(ev, doc)

    def sheet_complaint(self, ev: Evidence, sheets: list[tables.Sheet]) -> None:
        """A complaint whose payments are rows of a table (a sheet, or a table in a Word or web page): the same
        claims as from a PDF, each row's source its sheet and row."""
        ack = sheet_ack(sheets)
        made: list[Observation] = []
        for name, rows in sheets:
            for part in _parts(rows, (victim_header,)):
                header = anywhere(victim_header)(part)
                if header is not None:
                    made += self._complaint_rows(ev, part, {}, header, ack, None, sheet=name)
        self.obs += made
        if not made:
            self.check(CheckCode.UNKNOWN_LAYOUT, Severity.warn,
                       f"{ev.file}: NCRP complaint {ack or '(acknowledgement number not found)'}: no transaction "
                       "table could be read, so no payment was taken from it.",
                       "a complaint written as free text, or a layout the tool does not know",
                       "Type the payment(s) from the complaint in the form: acknowledgement no., UTR, amount, date and "
                       "time, from, to.", sources=[source_of(ev)])

    def _complaint_rows(self, ev, rows, places, header, ack, engines, sheet=None) -> list[Observation]:
        head_no, col, printed = header
        head_key = _row_key(next((c for r, c in rows if r == head_no), []))
        out = []
        for row_no, cells in rows:
            if row_no <= head_no or not any(cells) or _row_key(cells) == head_key:
                continue

            def cell(role, cells=cells):
                i = col.get(role)
                return cells[i] if i is not None and i < len(cells) else None

            amount, got, place = paise(cell("amount")), parse_ts(cell("ts")), places.get(row_no)
            named_acct = _ACCOUNT_LIKE.fullmatch(account_text(cell("account")) or "")
            shaped = (_VPA.match(str(cell("account") or "").strip()) or _AMOUNT_SHAPED.match(str(cell("amount") or ""))
                      or _DATE_SHAPED.match(str(cell("ts") or "")))   # a payment OCR misread ("5,OOO.OO", "2O26")
            if amount is None and got is None and not (utr_text(cell("utr")) or named_acct or shaped):
                continue                                   # a note under the table (the incident, in words)
            if amount is None or got is None:
                self.check(CheckCode.UNKNOWN_LAYOUT, Severity.warn,
                           f"{ev.file}, {self._at(row_no)}: the payment's "
                           + ("amount" if amount is None else "date and time") + " could not be read; the row is not "
                           "used.", "an unusual row in the complaint", "Type the payment in the form.",
                           sources=[self._src(ev, sheet, row_no)])
                continue
            src = source_of(ev, sheet, row_no) if place is None else Source(
                evidence_id=ev.evidence_id, file=ev.file, sha256=ev.sha256, page=place.page, line_start=place.line,
                line_end=place.last, bbox=place.bbox)
            ocr = place is not None and place.ocr
            payer = account_text(cell("account"))
            payer_upi = payer if payer and "@" in payer else None
            payer_acct = None if payer_upi else payer
            utr = utr_text(cell("utr"))
            named = [k for k, v in (("utr", utr), ("amount_paise", amount), ("ts", got),
                                    ("claim_payer_upi", payer_upi), ("claim_payer_acct", payer_acct)) if v]
            out.append(Observation(
                obs_id=f"{ev.evidence_id}:c{row_no}", case_id=self.case_id, kind=ObservationKind.claim,
                claim_payer_upi=payer_upi, claim_payer_acct=payer_acct, utr=utr, amount_paise=abs(amount),
                ts=got[0], ts_ref=TimeRef(evidence_id=ev.evidence_id, column=printed[col["ts"]]),
                status=TxnStatus.ok, ai_read=False, confirmed_by_officer=False, block_id=ev.evidence_id,
                raw={"ack": ack, "bank": cell_text(cell("bank")), "complaint_row": cell_text(cell("serial")),
                     "ts_precision": got[1]},
                field_sources={k: src for k in named}, fields_conf={k: place.conf for k in named} if ocr else {},
                source=src, provenance=Provenance(method=ProvenanceMethod.ocr_rules, model=engines) if ocr
                else Provenance(method=ProvenanceMethod.parser)))
        return out

    def typed_statement(self, ev: Evidence, d) -> None:
        """A statement the officer typed from the file (review.type_statement): read as any statement, its rows
        confirmed by the officer, the balance chain checked."""
        v = d.new_value_json
        owner = account_text(v["account"])
        sid = f"S-{ev.evidence_id}"
        out: list[Observation] = []
        for n, row in enumerate(v["rows"], 1):
            debit, credit = row.get("debit_paise"), row.get("credit_paise")
            direction = Direction.debit if debit else Direction.credit
            narration = row.get("narration") or None
            narr = parse_narration(narration, direction)
            when = datetime.fromisoformat(row["ts"])
            src = Source(evidence_id=ev.evidence_id, file=ev.file, sha256=ev.sha256, page=row.get("page") or None)
            out.append(Observation(
                obs_id=f"{ev.evidence_id}:t{n}", case_id=self.case_id, kind=ObservationKind.statement,
                statement_owner=owner, direction=direction, utr=utr_text(row.get("utr")) or narr.utr,
                amount_paise=debit or credit, ts=when, counterparty_raw=narr.party, counterparty_upi=narr.upi,
                counterparty_acct=narr.acct, ts_ref=TimeRef(evidence_id=ev.evidence_id),
                balance_after_paise=row.get("balance_paise"), txn_type=narr.txn_type, exit_type=narr.exit_type,
                status=TxnStatus.ok, ai_read=False, confirmed_by_officer=True, statement_id=sid, row_index=n,
                raw={"narration": narration, "typed_by": d.decided_by,
                     "ts_precision": "second" if when.second else "minute"},
                field_sources={"ts": src}, fields_conf={}, source=src,
                provenance=Provenance(method=ProvenanceMethod.officer)))
        self._typed = True
        try:
            out = self._pair_reversals(ev, out)
            opening = v.get("opening_balance_paise")
            if opening is None and out[0].balance_after_paise is not None:
                first = out[0]
                opening = first.balance_after_paise + (first.amount_paise if first.direction == Direction.debit
                                                       else -first.amount_paise)
            last = self._balance_chain(ev, None, out, opening, None)
        finally:
            self._typed = False
        days = [o.ts.date() for o in out]
        self.statements.append(Statement(
            statement_id=sid, evidence_id=ev.evidence_id, owner_acct=owner, bank=v.get("bank") or "bank not typed",
            period_start=min(days), period_end=max(days), opening_balance_paise=opening, closing_balance_paise=last,
            row_count=len(out), layout=TYPED_LAYOUT))
        self.obs.extend(out)
        self.notes.append(f"{ev.file}: {plural(len(out), 'row')} typed by {d.decided_by}")

    # ------------------------------------------------------------ trail report

    def trail_report(self, ev: Evidence, sheets: list[tables.Sheet], ack: str | None = None) -> None:
        """The trail report's rows: each sheet (or each table of one sheet: a CSV or a document holding both tables)
        read as the victims' table or the banks' actions. ack: the acknowledgement number when already found."""
        for _, rows in ([] if ack else sheets):
            for _, cells in rows[:HEADER_SCAN_ROWS]:
                values = [c for c in cells if c is not None]
                if len(values) >= 2 and norm(values[0]).startswith("acknowledgement no"):
                    ack = account_text(values[1])
                    break
            if ack:
                break
        ack = ack or sheet_ack(sheets)
        if not ack:
            digits = re.findall(r"\d{14}", Path(ev.file).name)
            ack = digits[0] if digits else None
        before = len(self.obs)
        for si, (sheet, rows) in enumerate(sheets, 1):
            for part in _parts(rows, (action_header, victim_header)):
                action = action_header(part)
                if action:
                    self._report_rows(ev, si, sheet, part, action, ack, victim=False)
                    continue
                victim = victim_header(part)
                if victim:
                    self._report_rows(ev, si, sheet, part, victim, ack, victim=True)
        if len(self.obs) == before:
            self.unknown_layout(ev, "no trail-report rows were found (columns Account No., Action Taken, Amount)")

    def doc_trail_report(self, ev: Evidence, doc: pdfread.Doc) -> None:
        """A trail report printed (a PDF, a picture of it, a Word or text file): its victims' table and its actions
        table found anywhere in the lines, each cut into its own columns, then read as the sheets are. Each row
        keeps its page, line and box, and OCR's confidence on a scan."""
        self.notes += [f"{ev.file}: {n}" for n in doc.notes]
        if not any(p.words for p in doc.pages):
            self._cannot_read(ev, doc, "Add the trail report as XLSX or CSV, or enter its rows by hand.")
            return
        found = []
        for finder, values in ((victim_header, ("amount",)), (action_header, ("amount", "disputed"))):
            rows, places, header = pdfread.table(doc, anywhere(finder), date_role="ts", value_roles=values,
                                                 parse_date=parse_ts, names=REPORT_NAMES)
            if header is not None:
                found.append((header[0], rows, places))
        found.sort(key=lambda f: f[0])
        sheets: list[tables.Sheet] = []
        places: dict[int, pdfread.Place] = {}
        for k, (head, rows, at) in enumerate(found):
            low = 0 if k == 0 else head                         # the title and acknowledgement stay with the first
            high = found[k + 1][0] if k + 1 < len(found) else len(at) + 1
            sheets.append((None, [r for r in rows if low <= r[0] < high]))
            places.update(at)
        engines = sorted({p.engine for p in doc.ocr_pages if p.engine})
        self._places, self._ocr_label = places, ", ".join(engines) or None
        before = len(self.obs)
        try:
            self.trail_report(ev, sheets, ack=pdfread.ack_no(doc))
            self._low_confidence(ev, self.obs[before:], "the trail report")
        finally:
            self._places, self._ocr_label = {}, None
        self._pages_missed(ev, doc)

    def _report_rows(self, ev, si, sheet, rows, header, ack, *, victim: bool) -> None:
        header_row, col, printed = header
        layer = None

        def at(n) -> str:
            return self._at(n) if n in self._places else f"sheet {sheet}, row {n}" if sheet else f"row {n}"

        for row_no, cells in rows:
            if row_no <= header_row or all(c is None for c in cells):
                continue
            first = _first_value(cells)
            # "Layer : 1" in one cell, or cut over two by a printed page's columns ("Layer :" | "1")
            m = re.fullmatch(r"\s*layer\s*[:\-]?\s*(\d+)\s*", " ".join(str(c) for c in cells if c is not None),
                             flags=re.I)
            if m:
                layer = int(m.group(1)) or None
                if layer is None:
                    self.check(CheckCode.UNKNOWN_LAYOUT, Severity.warn,
                               f"{ev.file}, {at(row_no)}: the line '{first}' names no layer (layers "
                               "start at 1); the rows after it are read without a layer.",
                               "a typing error in the report", "Check the layer of these rows in the report.",
                               sources=[self._src(ev, sheet, row_no)])
                continue

            def cell(role, cells=cells):
                i = col.get(role)
                return cells[i] if i is not None and i < len(cells) else None

            kind = None if victim else ACTION_KINDS.get(norm(cell_text(cell("action")) or ""), ReportRowKind.other)
            amount = paise(cell("amount"))
            if amount is None:
                moves = victim or kind == ReportRowKind.money_transfer_to or kind in EXIT_OF_KIND
                # a victims' row is a payment when it names an account or a UTR, or its date reads: a title line
                # printed between a document's two tables is not one
                looks = ((_ACCOUNT_LIKE.fullmatch(account_text(cell("account")) or "") or utr_text(cell("utr"))
                          or parse_ts(cell("ts"))) if victim else (cell("account") or cell("utr")))
                if (_unreadable(cell("amount")) and (looks or not victim)) or (moves and looks):
                    self.check(CheckCode.UNKNOWN_LAYOUT, Severity.warn,
                               f"{ev.file}, {at(row_no)}: its amount "
                               + (f"'{cell('amount')}' could not be read" if cell("amount") is not None else
                                  "is empty") + "; the row is not used.",
                               "an unusual amount in the trail report", "Open the row and enter the amount by hand.",
                               sources=[self._src(ev, sheet, row_no)])
                    continue
                if moves or not looks:
                    continue                               # a footer or an empty line
            got = parse_ts(cell("ts"))
            if got is None:
                self.check(CheckCode.UNKNOWN_LAYOUT, Severity.warn,
                           f"{ev.file}, {at(row_no)}: its date could not be read; the row is not used.",
                           "an unusual date in the trail report", "Open the row and enter the date by hand.",
                           sources=[self._src(ev, sheet, row_no)])
                continue
            ts, precision = got
            raw = {snake(printed[i]): cell_text(cells[i]) if i < len(cells) else None for i in sorted(printed)}
            raw.update({"acknowledgement_no": ack, "ts_precision": precision})
            account = account_text(cell("account"))
            exit_type, payer, payee, disputed = None, account, None, None
            if not victim:
                exit_type = EXIT_OF_KIND.get(kind)
                disputed = paise(cell("disputed"))
                if disputed is not None:
                    disputed = abs(disputed)
                if kind == ReportRowKind.money_transfer_to:
                    payer, payee = account_text(cell("from")), account
            payer_upi = payer if payer and "@" in payer else None
            payee_upi = payee if payee and "@" in payee else None
            src, place = self._src(ev, sheet, row_no), self._places.get(row_no)
            ocr = place is not None and place.ocr
            self.obs.append(Observation(
                obs_id=f"{ev.evidence_id}:s{si}:r{row_no}", case_id=self.case_id, kind=ObservationKind.trail_report,
                claim_payer_upi=payer_upi, claim_payer_acct=None if payer_upi else payer, direction=None,
                utr=utr_text(cell("utr")), amount_paise=None if amount is None else abs(amount), ts=ts,
                counterparty_raw=None,
                counterparty_upi=payee_upi, counterparty_acct=None if payee_upi else payee,
                ts_ref=TimeRef(evidence_id=ev.evidence_id, column=printed[col["ts"]],
                               row=None if place else row_no),
                txn_type=TXN_OF_EXIT[exit_type] if exit_type else None, exit_type=exit_type, status=TxnStatus.ok,
                ai_read=False, confirmed_by_officer=False, row_index=row_no,
                report_layer=None if victim else layer, report_row_kind=kind, report_disputed_paise=disputed,
                raw=raw, field_sources={"ts": src} if place else {},
                fields_conf={k: place.conf for k in ("ts", "amount_paise", "utr")} if ocr else {}, source=src,
                provenance=Provenance(method=ProvenanceMethod.ocr_rules, model=self._ocr_label) if ocr
                else Provenance(method=ProvenanceMethod.parser)))


    # ------------------------------------------------------------ any file, by its category

    def by_kind(self, ev: Evidence, data: bytes, suffix: str) -> None:
        """One file read as the category it was sorted into (the officer's, when the officer set it), whatever its
        type: rows when they hold the category's columns, else printed lines (anyfile)."""
        if ev.kind == EvidenceKind.screenshot:
            self.screenshot(ev, data, suffix)
            return
        real = anyfile.real_suffix(data, suffix)
        if real not in formats.READABLE:
            self.unknown_layout(ev, formats.refusal(f"x{real}") or f"a {real} file is not read")
            return
        fam = formats.family(f"x{real}")
        rows = anyfile.sheets(data, real) if fam in ("sheet", "text") else None
        if ev.kind == EvidenceKind.statement:
            doc = anyfile.doc(data, real, ev.sha256) if fam == "text" else None
            if doc is not None and printout.table(doc, parse_date=parse_ts, paise=paise):
                self.pdf_statement(ev, data, doc)               # a line-printer print saved as text
                return
            if rows is not None and (fam == "sheet" or is_statement(rows)):
                kept = (len(self.obs), len(self.statements), len(self.checks), len(self.notes))
                self.statement(ev, rows)
                if fam == "sheet" or len(self.statements) > kept[1]:
                    return
                del self.obs[kept[0]:], self.statements[kept[1]:], self.checks[kept[2]:], self.notes[kept[3]:]
            self.pdf_statement(ev, data, doc or anyfile.doc(data, real, ev.sha256))   # its printed lines
        elif ev.kind == EvidenceKind.ncrp_complaint:
            if rows is not None and (fam == "sheet" or has_header(rows, victim_header)):
                self.sheet_complaint(ev, rows)
            else:
                self.complaint(ev, data, anyfile.doc(data, real, ev.sha256))
        elif rows is not None and (fam == "sheet" or has_header(rows, action_header)
                                   or has_header(rows, victim_header)):
            self.trail_report(ev, rows)
        else:
            self.doc_trail_report(ev, anyfile.doc(data, real, ev.sha256))


REPORT_NAMES = HEADER_NAMES | frozenset().union(*ACTION_ROLES.values())   # to cut a printed trail report's names


def _doc_layout(doc: pdfread.Doc) -> str:
    if doc.origin == "picture":
        return PICTURE_LAYOUT
    if doc.origin == "text":
        return TEXT_LAYOUT
    return PDF_OCR_LAYOUT if doc.ocr_pages else PDF_LAYOUT


def _on_page(src: Source, ev: Evidence, page: int, scale: float) -> Source:
    """A source on a PDF page drawn as a picture: the page named, the box from the picture's pixels to points."""
    if src.evidence_id != ev.evidence_id:
        return src
    box = src.bbox and (math.floor(src.bbox[0] * scale), math.floor(src.bbox[1] * scale),
                        math.ceil(src.bbox[2] * scale), math.ceil(src.bbox[3] * scale))
    return src.model_copy(update={"page": page, "bbox": box or None})


def _kept_readings(db, only: set[str]) -> dict[str, list]:
    """The stored readings of every file not in only: kept as they are when only those files are read again."""
    def other(eid) -> bool:
        return eid not in only
    return {
        "observations": [o for o in db.all("observations", group="read") if other(o.source.evidence_id)],
        "statements": [s for s in db.all("statements", group="read") if other(s.evidence_id)],
        "checks": [k for k in db.all("checks", group="read")
                   if not any(s.evidence_id in only for s in k.sources)],
        "screen_readings": [x for x in db.all("screen_readings", group="read") if other(x.evidence_id)],
    }


def _screen_key(x) -> str:
    page = x.extras.get("page", "1")
    return x.evidence_id if page == "1" else f"{x.evidence_id}:p{page}"


READ_KINDS = (EvidenceKind.statement, EvidenceKind.trail_report, EvidenceKind.screenshot, EvidenceKind.ncrp_complaint)


def removed_files(db) -> set[str]:
    """Evidence the officer took out of the case (Decision evidence_kind + reject); its copy stays on record."""
    return {tid for (tt, tid), d in db.latest_decisions().items()
            if tt == "evidence_kind" and d.action.value == "reject"}


def typed_statements(db) -> dict:
    """{evidence_id: Decision}: statements the officer typed (review.type_statement), the latest per file."""
    return {tid.removesuffix(":form"): d for (tt, tid), d in db.latest_decisions().items()
            if tt == "statement_reading" and tid.endswith(":form") and d.action.value == "correct"
            and isinstance(d.new_value_json, dict)}


def printed_details(path, data: bytes | None = None) -> list[dict]:
    """What each statement in a file prints above its columns: bank, account, holder, period and opening balance
    (paise), for the officer's check of the readings (D-05) and the papers. Shown, not stored: the trail does not use
    the holder's name. data: the file's bytes, already read and hashed by the caller (path then gives only the
    file type). A file that is not a readable statement gives []."""
    try:
        suffix = Path(path).suffix.lower()
        data = Path(path).read_bytes() if data is None else data
        real = anyfile.real_suffix(data, suffix)
        sheets = anyfile.sheets(data, real)
        if sheets is None or (formats.family(f"x{real}") == "text" and not is_statement(sheets)):
            doc = anyfile.doc(data, real)
            sheets = [(None, pdfread.table(doc, statement_header, date_role="date", value_roles=MONEY_ROLES,
                                           parse_date=parse_ts, names=HEADER_NAMES)[0])]
    except Exception:                                     # shown only: a file that cannot be read shows nothing
        return []
    out = []
    for _name, rows in sheets:
        for part in _sections(rows):
            header = statement_header(part)
            if header:
                out.append({k: v for k, v in _meta([r for r in part if r[0] < header[0]]).items()
                            if k != "opening_row"})
    return out


def progress_plan(todo: list[Evidence]) -> list[tuple[str, float]]:
    """(file, units) for the loading bar (progress.py): a picture not in the OCR cache weighs PICTURE_NEW, the first
    of them also MODEL_START when the OCR worker is not running yet; every other file OTHER. A picture is any file
    read by OCR: a screenshot, or a statement or complaint saved as a photo (anyfile reads those by the same OCR,
    cached by the same sha256). A scanned PDF is not known here and weighs OTHER: its pages hold the bar, with the
    note "scanned page i of n"."""
    def is_picture(ev: Evidence) -> bool:
        return ev.kind == EvidenceKind.screenshot or Path(ev.stored_path).suffix.lower() in formats.IMAGES

    if not any(is_picture(ev) for ev in todo):
        return [(ev.file, progress.OTHER) for ev in todo]
    from sakshya_trail import claims  # OCR is loaded only when a case has pictures

    start = claims.paddle_ready() is None and not claims.worker_running()
    out = []
    for ev in todo:
        units = progress.OTHER
        if is_picture(ev) and claims.cached_reading(ev.sha256) is None:
            units, start = progress.PICTURE_NEW + (progress.MODEL_START if start else 0.0), False
        out.append((ev.file, units))
    return out


def run(case_id: str, db, only: set[str] | None = None) -> list[Observation]:
    """Read every statement, trail report and screenshot of the case; store observations, statements, screenshot
    readings and reading checks. Files the officer removed are left out.
    only: these files' evidence ids alone (the officer set a file's kind or typed its statement): their old readings
    go and they are read again; every other file keeps its readings and checks as stored (each file is read on its
    own: no reading depends on another file's). Returns the observations of the files read."""
    started = perf_counter()
    r = _Reading(case_id, db.revision())
    stay = _kept_readings(db, only) if only is not None else None
    if stay:
        r.first_check = max((int(k.check_id[5:]) for k in stay["checks"] if k.check_id[5:].isdigit()), default=0)
    files, gave_rows = [], 0
    changed = verify_copies(db)                           # old R4: every case copy must be the file as received
    removed = removed_files(db)
    typed = typed_statements(db)
    todo = [ev for ev in db.all("evidence")
            if ev.status == EvidenceStatus.ok and ev.kind in READ_KINDS and ev.evidence_id not in removed
            and (only is None or ev.evidence_id in only)]
    if progress.active():                                 # the website's loading bar only; nothing is logged
        progress.plan(progress_plan(todo), tail=progress.TRAIL)
    for i, ev in enumerate(todo):
        files.append(ev)
        progress.begin(i, ev.file)
        before = len(r.obs)
        if ev.evidence_id in changed:                     # HASH_CHANGED (group "integrity") says so
            continue
        if ev.size_bytes > tables.MAX_BYTES:
            r.check(CheckCode.FILE_UNREADABLE, Severity.serious,
                    f"{ev.file} is {ev.size_bytes / 1024 / 1024:,.0f} MB, too large to read; it is left out.",
                    "a very large export, or not a statement", "Export a shorter period, or split the file.",
                    sources=[source_of(ev)])
            continue
        try:
            data = Path(ev.stored_path).read_bytes()      # read once: the bytes parsed are the bytes hashed
        except OSError:
            data = None
        now = hashlib.sha256(data).hexdigest() if data is not None else None
        if now != ev.sha256:                              # changed between the check above and this reading
            db.put("checks", f"integrity-{ev.evidence_id}", integrity_check(ev, now, db.revision()),
                   group="integrity")
            continue
        kept = (len(r.obs), len(r.statements), len(r.checks), len(r.notes))
        suffix = Path(ev.stored_path).suffix.lower()
        try:
            if ev.kind == EvidenceKind.statement and ev.evidence_id in typed:
                r.typed_statement(ev, typed[ev.evidence_id])          # the officer's form is this file's reading
            else:
                r.by_kind(ev, data, suffix)                           # any file type, read as its category
        except anyfile.Unreadable as exc:
            del r.obs[kept[0]:], r.statements[kept[1]:], r.checks[kept[2]:], r.notes[kept[3]:]
            r.unknown_layout(ev, str(exc))
        except tables.TooLarge as exc:
            del r.obs[kept[0]:], r.statements[kept[1]:], r.checks[kept[2]:], r.notes[kept[3]:]
            r.check(CheckCode.FILE_UNREADABLE, Severity.serious, f"{ev.file}: {exc}; it is left out of the trail.",
                    "a very large or damaged file", "Copy the table alone into a new file and add it.",
                    sources=[source_of(ev)])
        except pdfread.Locked:
            del r.obs[kept[0]:], r.statements[kept[1]:], r.checks[kept[2]:], r.notes[kept[3]:]
            r.check(CheckCode.PASSWORD_PENDING, Severity.warn,
                    f"{ev.file} is locked with a password, so nothing could be read from it.",
                    "banks often protect statement PDFs with the customer id or date of birth",
                    "Ask the bank for the password or an unlocked copy, and add that copy to the case.",
                    sources=[source_of(ev)])
        except Exception as exc:                          # D-23: one file's error is a check, never a stop
            del r.obs[kept[0]:], r.statements[kept[1]:], r.checks[kept[2]:], r.notes[kept[3]:]   # none of it kept
            r.check(CheckCode.MODULE_ERROR, Severity.serious,
                    f"{ev.file} could not be read ({type(exc).__name__}); it is left out of the trail.",
                    "a damaged file or a layout the reader does not handle", "Open the file; replace or enter it.",
                    sources=[source_of(ev)])
        gave_rows += len(r.obs) > before
    progress.end()
    old = stay or {"observations": [], "statements": [], "checks": [], "screen_readings": []}
    db.replace("observations", [(o.obs_id, o) for o in old["observations"] + r.obs], group="read")
    db.replace("statements", [(s.statement_id, s) for s in old["statements"] + r.statements], group="read")
    db.replace("checks", [(k.check_id, k) for k in old["checks"] + r.checks], group="read")
    db.replace("screen_readings", [(_screen_key(x), x) for x in old["screen_readings"] + r.screens], group="read")
    n_stmt = sum(o.kind == ObservationKind.statement for o in r.obs)
    n_claim = sum(o.kind == ObservationKind.claim for o in r.obs)
    n_pics = len(r.screens)
    breaks = sum(k.code == CheckCode.BALANCE_BREAK for k in r.checks)
    with_balance = {o.statement_id for o in r.obs if o.balance_after_paise is not None}
    no_balance = [s for s in r.statements if s.statement_id not in with_balance]
    if breaks:
        chain = f"{breaks} balance break(s) found."
    elif r.statements and not no_balance:
        chain = "Every statement balance continues row by row."
    elif with_balance:
        chain = "Every printed balance continues row by row."
    else:
        chain = "No balances are printed, so no row could be checked against one." if r.statements else ""
    if no_balance and with_balance:
        chain += f" {len(no_balance)} statement(s) print no balances, so their rows are not checked."
    cached = sum(x.from_cache for x in r.screens)
    shown = {x.evidence_id for x in r.screens}
    n_shown = sum(o.kind == ObservationKind.claim and o.source.evidence_id in shown for o in r.obs)
    pics = (f" {n_pics} screenshot(s) read by OCR ({cached} from the cache): {n_shown} payment(s) they show are kept "
            "as claims, compared with the trail, never used as payments." if n_pics else "")
    if n_claim - n_shown:
        pics += (f" {n_claim - n_shown} payment(s) read from NCRP complaints are kept as claims the same way.")
    text = (("Read again only " + ", ".join(e.file for e in files) + f" ({len(files)} file(s)); every other file "
             "keeps its reading. " if only is not None else "")
            + f"Read {len(files)} file(s): {len(r.statements)} statement(s) with {n_stmt} rows and "
            f"{len(r.obs) - n_stmt - n_claim} trail-report rows. " + chain + pics
            + "".join(f" {n}." for n in r.notes))
    log.record(case_id, db.revision(), "read", "read_files", text,
               counts=(len(files), gave_rows, len(files) - gave_rows,
                       sum(k.severity != Severity.info for k in r.checks)),
               files=[(e.evidence_id, e.sha256) for e in files], duration_ms=int((perf_counter() - started) * 1000),
               warnings=[k.message for k in r.checks if k.severity != Severity.info], runs_dir=db.runs_dir)
    return r.obs
