"""Small helpers shared by intake, sort, read and trail: checks, sources, header words, the wall clock, the picture
fingerprint."""

import io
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


# ------------------------------------------------------------------ the picture fingerprint (CONTRACTS v2.4, WP3)

PICTURE_FORMATS = ("PNG", "JPEG", "WEBP", "BMP", "GIF", "TIFF")   # the only openers tried (claims.FORMATS)
MAX_PIXELS = 40_000_000                                          # larger pictures are refused before decoding


def dhash(data: bytes) -> str:
    """The picture's 64-bit difference hash as 16 lowercase hex characters (Evidence.dhash).

    The picture is first turned upright by its EXIF orientation, then made grey and shrunk to 9 x 8 pixels; each bit
    says whether a pixel is brighter than its right-hand neighbour (8 rows of 8). A re-saved, re-compressed or
    lightly edited copy keeps nearly the same bits; another picture of the same app layout can too, so a near
    fingerprint alone never says two pictures are one (claims.reused compares the values read as well).
    Raises ValueError for bytes that are not a picture of an allowed format, or too large to decode safely."""
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data), formats=PICTURE_FORMATS) as im:
            if im.size[0] * im.size[1] > MAX_PIXELS:
                raise ValueError(f"{im.size[0]} x {im.size[1]} pixels is too large to fingerprint")
            grey = ImageOps.exif_transpose(im).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    except ValueError:
        raise
    except Exception as exc:                          # not a picture, truncated, a decompression bomb, ...
        raise ValueError(f"not a picture that can be fingerprinted ({type(exc).__name__})") from exc
    px = grey.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = bits << 1 | (px[row * 9 + col] > px[row * 9 + col + 1])
    return f"{bits:016x}"


def hamming(a: str, b: str) -> int:
    """How many of the 64 bits differ between two fingerprints (0: the same picture to the fingerprint)."""
    return (int(a, 16) ^ int(b, 16)).bit_count()
