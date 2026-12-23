"""Which files a case can hold, by family, and which are refused with a plain reason (uv, 23 Dec).

One list for every stage: the website's uploads (Open a new case, Add files), intake, sorting and reading. A file of
any readable family can be any category (statement, complaint, trail report, screenshot): the category decides how
it is read, the family only how its text and tables are taken out. Archives and emails are containers: their files
are taken out and added one by one, the container kept with its sha256. Anything else is refused at upload with
the reason, never stored silently.

    formats.family(name)      'image' | 'pdf' | 'sheet' | 'text' | 'email' | 'archive' | None
    formats.refusal(name)     the reason a file is not taken, or None
    formats.kind_of_folder(rel)   the category a case sub-folder gives its files (statements/ -> statement), or None
"""

from __future__ import annotations

from pathlib import PurePosixPath

from sakshya_trail.contracts import EvidenceKind

IMAGES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif", ".heic", ".heif"})
PDFS = frozenset({".pdf"})
SHEETS = frozenset({".csv", ".tsv", ".xlsx", ".xlsm", ".xls", ".ods"})
TEXTS = frozenset({".txt", ".docx", ".odt", ".rtf", ".html", ".htm"})
EMAILS = frozenset({".eml", ".msg"})
ARCHIVES = frozenset({".zip", ".7z"})
READABLE = IMAGES | PDFS | SHEETS | TEXTS
ACCEPTED = READABLE | EMAILS | ARCHIVES

_VIDEO = (".mp4", ".mov", ".avi", ".mkv", ".wmv", ".flv", ".webm", ".3gp", ".m4v", ".mpg", ".mpeg")
_AUDIO = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".amr", ".flac", ".wma")
REFUSED: dict[str, str] = {
    **{s: "a video cannot be used as evidence of a payment here; add screenshots of the payment instead"
       for s in _VIDEO},
    **{s: "a voice recording cannot be read here; add the complaint or the payment screenshots instead"
       for s in _AUDIO},
    ".rar": "RAR archives need a separate unrar program that is not on this PC; send the files as a ZIP",
    ".doc": "old Word (.doc) files cannot be read on this PC; save the file as DOCX or PDF and add that",
    ".xlsb": "binary Excel (.xlsb) cannot be read; save the sheet as XLSX or CSV and add that",
    ".exe": "a program is never case evidence", ".dll": "a program is never case evidence",
    ".bat": "a program is never case evidence", ".ps1": "a program is never case evidence",
    ".js": "a program is never case evidence", ".apk": "a phone app is never read as case evidence",
}

FOLDER_KINDS: dict[str, EvidenceKind] = {
    "statements": EvidenceKind.statement, "statement": EvidenceKind.statement,
    "complaints": EvidenceKind.ncrp_complaint, "complaint": EvidenceKind.ncrp_complaint,
    "trail_report": EvidenceKind.trail_report, "trail_reports": EvidenceKind.trail_report,
    "screenshots": EvidenceKind.screenshot, "screenshot": EvidenceKind.screenshot,
}


def suffix(name: str) -> str:
    return PurePosixPath(str(name).replace("\\", "/")).suffix.lower()


def family(name: str) -> str | None:
    s = suffix(name)
    for fam, group in (("image", IMAGES), ("pdf", PDFS), ("sheet", SHEETS), ("text", TEXTS), ("email", EMAILS),
                       ("archive", ARCHIVES)):
        if s in group:
            return fam
    return None


def refusal(name: str) -> str | None:
    """Why a file is not taken into a case, or None when it is taken."""
    s = suffix(name)
    if s in ACCEPTED:
        return None
    if s in REFUSED:
        return REFUSED[s]
    return (f"{s or 'a file without a type'} is not a file type a case uses (pictures, PDF, Excel, CSV, Word, "
            "text, emails, ZIP or 7Z)")


def kind_of_folder(rel: str) -> EvidenceKind | None:
    """The category the case sub-folder gives a file (statements/M1.png -> statement); None outside those folders.
    Any folder level counts, nearest first (case/statements/bank/M1.pdf is a statement)."""
    for part in reversed(PurePosixPath(str(rel).replace("\\", "/")).parts[:-1]):
        kind = FOLDER_KINDS.get(part.lower().strip())
        if kind is not None:
            return kind
    return None


if __name__ == "__main__":
    assert family("a/b/STATEMENT.HEIC") == "image" and family("x.xls") == "sheet" and family("y.msg") == "email"
    assert refusal("clip.mp4") and refusal("a.rar") and refusal("a.zip") is None and refusal("noext")
    assert kind_of_folder("statements/M1.png") == EvidenceKind.statement and kind_of_folder("M1.png") is None
    print("formats: ok,", len(ACCEPTED), "types taken,", len(REFUSED), "refused with a reason")
