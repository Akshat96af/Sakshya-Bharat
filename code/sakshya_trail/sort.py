"""Sorting: the kind of each file, told by its folder or its structure first (D-02: structure, then AI, then the
officer).

    sort.classify(evidence, db) -> list[Evidence]          (same order; stored as well)
    sort.kind_of(path, rel) -> (kind, confidence, why)     rel: the file's path inside the case folder

- The case sub-folder decides first (uv, 23 Dec): a readable file (formats.READABLE) under statements/,
  complaints/, trail_report/ or screenshots/ (formats.kind_of_folder, any folder level) is of that kind, whatever
  its type (a photo in statements/ is a statement), confidence FOLDER_CONF. A file that cannot be read at all
  keeps what its content says: empty, damaged (it cannot be opened) or locked with a password.
- A table (CSV, TSV, XLSX, XLSM, XLS, ODS; or the lines and tables of a Word, web, RTF or text file) whose header
  names a date, debit, credit and narration/reference column is a statement.
- A table with the trail report's action columns (account, action taken, amount) is a trail report.
- A table with a complaint's transaction columns and an NCRP acknowledgement number is an NCRP complaint.
- A picture is a screenshot (payment screenshots are the usual pictures in a case; confidence 0.6 says the
  officer may change it).
- A PDF is read as printed lines (pdfread: the text layer, or OCR for a scanned page): a 14-digit NCRP
  acknowledgement number with the portal's name or a complaint's transaction table is an NCRP complaint; statement
  columns are a statement; the column names of call records, KYC or a login log (as in a table) make it one of
  those. A PDF locked with a password gets PASSWORD_PENDING; a scanned PDF that no OCR engine
  could read stays "other" and says so.
- A Word, web, RTF or text file without such a table is read as printed lines, as a PDF is.
- Anything else is "other" with a FILE_KIND_UNSURE check for the officer. The AI step (design B4) is not run
  here: this module is offline and needs no model.
A kind set by the officer (kind_by "officer") is never changed. Each file is sorted from its stored record
(never from an older copy passed in) and only when its case copy is still the file as received; a missing or
changed copy keeps its kind and gets the HASH_CHANGED check instead.
"""

import zipfile
from pathlib import Path
from time import perf_counter

from sakshya_trail import anyfile, formats, log, pdfread, printout, read, tables
from sakshya_trail.common import make_check, norm, plural, source_of
from sakshya_trail.contracts import CheckCode, CheckStage, Evidence, EvidenceKind, KindBy, Severity
from sakshya_trail.intake import verify_copies

LOCKED = "a PDF locked with a password"
EMPTY = "the file is empty (0 bytes), so there is nothing in it to read"
FOLDER = "from its folder"
FOLDER_CONF = 0.95
_PORTAL = ("cyber crime reporting portal", "cybercrime reporting portal", "cybercrime gov in", "ncrp")


# Other records a case folder often holds, told by their column names (at least three, one of them a key word):
# call records from a telecom operator, a bank's KYC sheet, a platform's login (IP) log. They are kept as
# evidence and listed; nothing in them is read as money.
_RECORD_COLUMNS = {
    EvidenceKind.cdr: (("calling number", "called number", "a party", "b party", "msisdn", "call date", "call time",
                        "duration", "call type", "cell id", "first cell id", "last cell id", "imei", "imsi"),
                       ("calling number", "called number", "a party", "b party", "imei", "cell id")),
    EvidenceKind.kyc: (("customer id", "customer name", "pan", "aadhaar", "mobile", "address", "account open date",
                        "date of birth", "kyc", "ckyc", "email", "account no"),
                       ("customer id", "pan", "aadhaar", "kyc", "ckyc")),
    EvidenceKind.ip_log: (("ip address", "ip", "login time", "logout time", "port", "user agent", "session id",
                           "device id"),
                          ("ip address", "ip")),
}
RECORD_NAMES = frozenset(c for columns, _ in _RECORD_COLUMNS.values() for c in columns)   # to cut printed names
_RECORD_WORDS = {EvidenceKind.cdr: "call record (CDR)", EvidenceKind.kyc: "KYC",
                 EvidenceKind.ip_log: "login (IP) log"}


def record_kind(sheets) -> list[tuple[EvidenceKind, list[str]]]:
    """[(kind, the column names that told it)] for a table of call records, KYC or a login log; else []."""
    for _, rows in sheets:
        for _, cells in rows[:30]:
            names = [norm(c) for c in cells if isinstance(c, str) and c.strip()]
            for kind, (columns, keys) in _RECORD_COLUMNS.items():
                hits = [c for c in columns if any(n == c or n.startswith(c + " ") for n in names)]
                if len(hits) >= 3 and any(k in hits for k in keys):
                    return [(kind, hits[:4])]
    return []


def kind_of(path: Path, rel: str | None = None) -> tuple[EvidenceKind, float, str]:
    """(kind, confidence, why): the case sub-folder of rel (the file's path inside the case folder) first, else the
    file's structure. Raises for a file that cannot be opened (classify says it is damaged)."""
    if path.stat().st_size == 0:                      # app check 2: not "a table without statement columns"
        return EvidenceKind.other, 0.0, EMPTY
    kind, conf, why = _by_content(path)
    folder = formats.kind_of_folder(rel) if rel else None
    if folder is not None and why != LOCKED and formats.family(path.name) in _READ_FAMILIES:
        place = next(p for p in reversed(Path(rel.replace("\\", "/")).parts[:-1])
                     if formats.FOLDER_KINDS.get(p.lower().strip()) == folder)
        return folder, FOLDER_CONF, f"{FOLDER} ({place}/)"
    return kind, conf, why


_READ_FAMILIES = ("image", "pdf", "sheet", "text")


def _by_content(path: Path) -> tuple[EvidenceKind, float, str]:
    """(kind, confidence, why) from the file's structure alone."""
    data = path.read_bytes() if path.stat().st_size <= tables.MAX_BYTES else None
    suffix = anyfile.real_suffix(data, path.suffix.lower()) if data is not None else path.suffix.lower()
    fam = formats.family(f"x{suffix}")
    if fam == "image":
        return EvidenceKind.screenshot, 0.6, "a picture"
    if fam == "pdf":
        return pdf_kind(data) if data is not None else (
            EvidenceKind.other, 0.0, f"a PDF over {tables.MAX_BYTES // 1024 // 1024} MB, too large to read")
    if fam in ("sheet", "text"):
        if data is None:
            return EvidenceKind.other, 0.0, (f"the file is {path.stat().st_size / 1024 / 1024:,.0f} MB, too large to "
                                             f"read (limit {tables.MAX_BYTES // 1024 // 1024} MB)")
        try:
            sheets = anyfile.sheets(data, suffix)
        except tables.TooLarge as exc:
            return EvidenceKind.other, 0.0, str(exc)
        found = sheet_kind(sheets or [], text=fam == "text")
        if found:
            return found
        if fam == "text":
            found = doc_kind(anyfile.doc(data, suffix, pages=2, ocr=False))
            if found:
                return found
            return EvidenceKind.other, 0.0, "a document without statement, complaint or trail-report columns"
        return EvidenceKind.other, 0.0, "a table without statement or trail-report columns"
    if fam in ("email", "archive"):
        return EvidenceKind.other, 0.0, "an email or archive: the files in it are added to the case one by one"
    return EvidenceKind.other, 0.0, "not a table, a PDF, a document or a picture"


def sheet_kind(sheets, text: bool = False) -> tuple[EvidenceKind, float, str] | None:
    """A table's kind by its columns (text: a document's lines and tables, whose headers may come further down)."""
    has = (lambda finder: read.has_header(sheets, finder)) if text else \
        (lambda finder: any(finder(rows) for _, rows in sheets))
    if has(read.action_header):
        return EvidenceKind.trail_report, 0.95, "trail-report columns (account, action taken, amount)"
    if has(read.statement_header):
        return EvidenceKind.statement, 0.95, "statement columns (date, debit, credit, narration)"
    if has(read.victim_header) and read.sheet_ack(sheets):
        return EvidenceKind.ncrp_complaint, 0.85, "an NCRP complaint: acknowledgement number and payment columns"
    for kind, words in record_kind(sheets):
        return kind, 0.8, f"{_RECORD_WORDS[kind]} columns ({', '.join(words)})"
    return None


def doc_kind(doc: pdfread.Doc) -> tuple[EvidenceKind, float, str] | None:
    """A Word, web, RTF or text file by what its first pages print, as pdf_kind tells a PDF."""
    rows = pdfread.line_rows(doc, read.REPORT_NAMES)
    words = f" {norm(pdfread.text(doc))} "
    if _report(doc):                                  # before the complaint: a trail report prints the victims too
        return EvidenceKind.trail_report, 0.9, "trail-report columns (account, action taken, amount)"
    if pdfread.ack_no(doc) and (read.victim_header(rows) or any(f" {w} " in words for w in _PORTAL)):
        return EvidenceKind.ncrp_complaint, 0.9, "an NCRP complaint: acknowledgement number and layout"
    if read.statement_header(rows):
        return EvidenceKind.statement, 0.9, "statement columns (date, debit, credit, narration)"
    if printout.table(doc, parse_date=read.parse_ts, paise=read.paise):
        return EvidenceKind.statement, 0.9, "a printed bank statement: dated rows between | bars, with a balance"
    return printed_record(doc)


def printed_record(doc: pdfread.Doc) -> tuple[EvidenceKind, float, str] | None:
    """Call records, KYC or a login log printed as a table (a PDF, or a document without table cells): told by
    the printed column names, as record_kind tells them in a sheet."""
    for kind, words in record_kind([(None, pdfread.line_rows(doc, RECORD_NAMES))]):
        return kind, 0.8, f"{_RECORD_WORDS[kind]} columns ({', '.join(words)}) printed in the document"
    return None


def _report(doc: pdfread.Doc) -> bool:
    """The banks' action table of a trail report (account, action taken, amount) printed in the document."""
    return bool(read.anywhere(read.action_header)(pdfread.line_rows(doc, read.REPORT_NAMES)))


def damaged(path: Path, exc: Exception) -> str:
    """Why a file could not be opened, in the officer's words: never a Python error name (app check 2)."""
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xls") or (isinstance(exc, zipfile.BadZipFile) and suffix not in
                                                (".ods", ".docx", ".odt")):
        return "the file could not be opened; it is damaged or not really an Excel file"
    if suffix == ".ods":
        return "the file could not be opened; it is damaged or not really a spreadsheet (ODS)"
    if suffix in (".docx", ".odt", ".rtf"):
        return "the file could not be opened; it is damaged or not really a Word document"
    if suffix == ".pdf":
        return "the file could not be opened; it is damaged or not really a PDF"
    return "the file could not be opened; it is damaged or not what its name says"


def pdf_kind(data: bytes) -> tuple[EvidenceKind, float, str]:
    """A PDF by what its first pages print (pdfread: text layer, else OCR of the scanned page)."""
    if len(data) > tables.MAX_BYTES:
        return EvidenceKind.other, 0.0, f"a PDF over {tables.MAX_BYTES // 1024 // 1024} MB, too large to read"
    try:
        doc = pdfread.load(data, pages=2)
    except pdfread.Locked:
        return EvidenceKind.other, 0.0, LOCKED
    rows = pdfread.line_rows(doc, read.HEADER_NAMES)
    words = f" {norm(pdfread.text(doc))} "
    how = " (read by OCR from a scanned page)" if doc.ocr_pages else ""
    if _report(doc):                                  # before the complaint: a trail report prints the victims too
        return EvidenceKind.trail_report, 0.9, "trail-report columns (account, action taken, amount) in the PDF" + how
    if pdfread.ack_no(doc) and (read.victim_header(rows) or any(f" {w} " in words for w in _PORTAL)):
        return EvidenceKind.ncrp_complaint, 0.9, "an NCRP complaint: acknowledgement number and layout" + how
    if read.statement_header(rows):
        return EvidenceKind.statement, 0.9, "statement columns (date, debit, credit, narration) in the PDF" + how
    if printout.table(doc, parse_date=read.parse_ts, paise=read.paise):
        return EvidenceKind.statement, 0.9, "a printed bank statement: dated rows between | bars, with a balance"
    found = printed_record(doc)
    if found:
        return found[0], found[1], found[2] + how
    if doc.pages and not any(p.words for p in doc.pages):
        notes = "; ".join(sorted({p.note for p in doc.pages if p.note}))
        return EvidenceKind.other, 0.0, "a scanned PDF that no OCR engine could read" + (f": {notes}" if notes else "")
    return EvidenceKind.other, 0.0, "a PDF without statement columns or an NCRP acknowledgement number"


def classify(evidence: list[Evidence], db) -> list[Evidence]:
    started = perf_counter()
    out: list[Evidence] = []
    tally: dict[str, int] = {}
    unsure: list[str] = []
    blocked: list[str] = []
    by_folder = 0
    changed = verify_copies(db)
    for ev in evidence:
        ev = db.get("evidence", ev.evidence_id) or ev           # the stored record: the officer may have set it
        if ev.evidence_id in changed and ev.kind_by != KindBy.officer:
            blocked.append(ev.file)                             # its kind stays; HASH_CHANGED says why
            out.append(ev)
            continue
        if ev.kind_by == KindBy.officer:
            out.append(ev)
            kind = str(ev.kind)
            tally[kind] = tally.get(kind, 0) + 1
            continue
        try:
            kind, conf, why = kind_of(Path(ev.stored_path), ev.file)
        except Exception as exc:                      # a damaged file: unsure, never a stop
            kind, conf, why = EvidenceKind.other, 0.0, damaged(Path(ev.stored_path), exc)
        by_folder += why.startswith(FOLDER)
        ev = ev.model_copy(update={"kind": kind, "kind_conf": conf, "kind_by": KindBy.structure})
        db.put("evidence", ev.evidence_id, ev)
        check_id = f"sort-unsure-{ev.evidence_id}"
        if kind == EvidenceKind.other and why == LOCKED:
            unsure.append(ev.file)
            db.put("checks", check_id, make_check(
                check_id, ev.case_id, db.revision(), CheckStage.reading, CheckCode.PASSWORD_PENDING, Severity.warn,
                f"{ev.file} is locked with a password, so nothing could be read from it.",
                "banks often protect statement PDFs with the customer id or date of birth",
                "Ask the bank for the password or an unlocked copy, and add that copy to the case.",
                sources=[source_of(ev)], confidence=0.0), group="sort")
        elif kind == EvidenceKind.other:
            unsure.append(ev.file)
            db.put("checks", check_id, make_check(
                check_id, ev.case_id, db.revision(), CheckStage.reading, CheckCode.FILE_KIND_UNSURE, Severity.warn,
                f"{ev.file}: {why}." if why == EMPTY or why.startswith("the file could not be opened")
                else f"{ev.file}: what kind of file this is could not be told from its structure ({why}).",
                "a note, letter or picture of a document, a scanned page no OCR engine could read, or a statement "
                "layout the tool does not know",
                "Open the file and set its kind (statement, trail report, complaint, screenshot, other).",
                sources=[source_of(ev)], confidence=0.0), group="sort")
        else:
            db.delete("checks", check_id)
        tally[kind.value] = tally.get(kind.value, 0) + 1
        out.append(ev)
    parts = ", ".join(plural(n, k.replace("_", " ")) for k, n in sorted(tally.items()))
    text = (f"Sorted {len(out) - len(blocked)} file(s) by their structure" + (f": {parts}." if parts else ".")
            + (f" {by_folder} of them by the case sub-folder they are in (statements/, complaints/, trail_report/, "
               "screenshots/)." if by_folder else "")
            + (f" Not told apart, for the officer: {', '.join(unsure)}." if unsure else "")
            + (f" Not sorted again because the case copy is missing or changed: {', '.join(blocked)}." if blocked
               else ""))
    log.record(db.case_id, db.revision(), "sort", "classify", text,
               counts=(len(out), len(out) - len(unsure) - len(blocked), 0, len(unsure) + len(blocked)),
               files=[(e.evidence_id, e.sha256) for e in out], duration_ms=int((perf_counter() - started) * 1000),
               warnings=[f"kind unsure: {f}" for f in unsure] + [f"case copy changed: {f}" for f in blocked],
               runs_dir=db.runs_dir)
    return out
