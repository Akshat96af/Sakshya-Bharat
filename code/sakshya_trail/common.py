"""Small helpers shared by intake, sort, read and trail: checks, sources, header words, the wall clock."""

import re
from datetime import datetime

from sakshya_trail.contracts import IST, Check, CheckCode, CheckStage, Evidence, Severity, Source

_CURRENCY_WORDS = frozenset({"inr", "rs", "rupees"})


def norm(text) -> str:
    """Lower-case words only, currency words dropped: 'Withdrawal Amount (INR)' -> 'withdrawal amount'."""
    words = re.findall(r"[a-z0-9]+", str(text).lower())
    return " ".join(w for w in words if w not in _CURRENCY_WORDS)


_LOOKALIKE = str.maketrans("015", "ols")


def norm_label(text) -> str:
    """norm for printed labels and column headers: inside a word that has letters, the digits OCR reads in place of
    look-alike letters are read as those letters ("Acc0unt No" -> "account no", "Ba1ance" -> "balance"); a word of
    digits only stays as it is."""
    return " ".join(w.translate(_LOOKALIKE) if any(c.isalpha() for c in w) else w for w in norm(text).split())


def snake(text) -> str:
    """'ATM ID / Place' -> 'atm_id_place' (keys of Observation.raw)."""
    return "_".join(re.findall(r"[a-z0-9]+", str(text).lower())) or "column"


def plural(n: int, word: str) -> str:
    """2, 'trail report' -> '2 trail reports'."""
    return f"{n} {word}{'' if n == 1 else 's'}"


def officer(by) -> str:
    """The name recorded with a decision: required, spaces trimmed. A blank name records nothing."""
    name = " ".join(str(by or "").split())
    if not name:
        raise ValueError("an officer's name is needed to record a decision")
    return name


def now_ist() -> datetime:
    """Wall-clock time for records about the work itself (added_at, decided_at); never for money order."""
    return datetime.now(IST).replace(microsecond=0)


def source_of(ev: Evidence, sheet: str | None = None, row: int | None = None) -> Source:
    return Source(evidence_id=ev.evidence_id, file=ev.file, sha256=ev.sha256, sheet=sheet, row=row)


def make_check(check_id: str, case_id: str, revision: int, stage: CheckStage, code: CheckCode, severity: Severity,
               message: str, likely_cause: str, what_to_do: str, *, expected=None, observed=None, obs_ids=(),
               transfer_ids=(), entity_ids=(), sources=(), confidence: float = 1.0) -> Check:
    unique: dict[str, Source] = {}
    for s in sources:
        unique.setdefault(s.model_dump_json(), s)
    return Check(check_id=check_id, case_id=case_id, revision=revision, stage=stage, code=code, severity=severity,
                 message=message, likely_cause=likely_cause, what_to_do=what_to_do, expected=expected or {},
                 observed=observed or {}, obs_ids=list(dict.fromkeys(obs_ids)),
                 transfer_ids=list(dict.fromkeys(transfer_ids)), entity_ids=list(dict.fromkeys(entity_ids)),
                 sources=list(unique.values()), confidence=confidence)


# UPI handles of the common apps and banks (NPCI's published list has more; a handle missing here is still read).
UPI_HANDLES = frozenset({
    "ybl", "ibl", "axl", "okaxis", "oksbi", "okhdfcbank", "okicici", "paytm", "ptyes", "ptaxis", "pthdfc", "ptsbi",
    "upi", "apl", "yapl", "rapl", "abfspay", "airtel", "freecharge", "jupiteraxis", "kotak", "kmbl", "sbi", "icici",
    "hdfcbank", "axisbank", "pnb", "barodampay", "unionbankofindia", "uboi", "cnrb", "indus", "federal",
    "idfcbank", "yesbank", "yesbankltd", "aubank", "rbl", "dbs", "citi", "hsbc", "sc", "postbank", "jio", "naviaxis",
    "superyes", "waicici", "waaxis", "wahdfcbank", "wasbi", "fam", "slice", "timecosmos", "dlb", "boi", "mahb",
    "centralbank", "iob", "indianbank", "ucobank", "psb", "kvb", "tjsb", "equitas", "ikwik", "okbizaxis",
})


def cut_handle(vpa: str) -> bool:
    """True for a UPI ID whose handle is the start of a known handle but not one itself ('x@okicic' for
    'x@okicici'): the picture cut the end off, so the ID is not used (noisy case N02: a tilted photo read
    'alpha.81@okicic' with confidence above the flag line; scanned case UV01 read 'deepak.52@yb')."""
    if "@" not in vpa:
        return False
    handle = vpa.rsplit("@", 1)[1].lower()
    return handle not in UPI_HANDLES and any(h.startswith(handle) and h != handle for h in UPI_HANDLES)
