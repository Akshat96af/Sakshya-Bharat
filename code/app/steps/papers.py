"""Step 5, Report (was Papers; uv, 22 Dec, from the IO's feedback), in two parts:
  Report for the court: what was traced, the holds and who approved them, where to act first, what is still open, the
    sharing among victims as a recommendation only (app/report.py), and the papers to send: drafted from the approved
    holds only (drafts.compose), read on screen, downloaded for Word (to edit), and saved into the case folder with
    their hashes (drafts.save).
  Files, hashes and log: every file with its full SHA-256, when and by whom it was added, the officer's decisions with
    reasons, the log's hash chain, and the process report.
The whole report downloads as one HTML file. While anything stands in the way of
issuing them (a serious check, an unchecked reading, an undecided payment, a stale approval, a file not read yet),
every paper says PROVISIONAL and this step lists why."""

from __future__ import annotations

import re
from collections.abc import Callable

from sakshya_trail.drafts import word as wordfile

# Papers are downloaded for Word, not printed from the app (uv, 21 Dec: the officer edits them, filling each
# [fill: ...] and checking each [verify]). With python-docx installed (requirements-extras.txt) each paper is a real
# .docx (drafts.word, uv 22 Dec). Without it, the fallback below: an HTML document saved with Word's own page settings,
# which Word opens as an editable document in Print Layout, A4.
_WORD_CSS = """
@page WordSection1 { size: 595.3pt 841.9pt; margin: 51pt 48pt 51pt 48pt; }
div.WordSection1 { page: WordSection1; }
body { background: #FFFFFF; }
.sheet { width: auto; min-height: 0; margin: 0; padding: 0; border: none; }
.noprint { display: none; }
"""


def word_doc(html: str) -> bytes:
    """A paper (drafts' print-ready HTML) as a Word document: the same text, tables and styles, A4, Print Layout."""
    css = re.search(r"<style>(.*?)</style>", html, re.S)
    body = re.search(r"<body>(.*)</body>", html, re.S)
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    return ("\ufeff<html xmlns:o=\"urn:schemas-microsoft-com:office:office\" "
            "xmlns:w=\"urn:schemas-microsoft-com:office:word\" xmlns=\"http://www.w3.org/TR/REC-html40\">"
            "<head><meta charset=\"utf-8\"><title>" + (title.group(1) if title else "Paper") + "</title>"
            "<!--[if gte mso 9]><xml><w:WordDocument><w:View>Print</w:View><w:Zoom>100</w:Zoom>"
            "<w:DoNotOptimizeForBrowser/></w:WordDocument></xml><![endif]-->"
            "<style>" + (css.group(1) if css else "") + _WORD_CSS + "</style></head><body>"
            "<div class=\"WordSection1\">" + (body.group(1) if body else html) + "</div></body></html>"
            ).encode("utf-8")


def word_file(case_id: str, n: int, p) -> tuple[str, str, Callable[[], bytes]]:
    """(file name, mime type, bytes made on click) of a paper for Word: .docx, or .doc without python-docx."""
    stem = f"{case_id}_{n + 1:02d}_{p.key}"
    if wordfile.available():
        return f"{stem}.docx", wordfile.MIME, lambda: wordfile.docx(p.html)
    return f"{stem}.doc", "application/msword", lambda: word_doc(p.html)


_PAISE_00 = re.compile(r"(₹[0-9,]+)\.00(?![0-9])")


def screen_money(text: str) -> str:
    """Paper titles on screen in the app's one money format, ₹19,000 (the papers themselves keep ₹19,000.00, the
    form a notice uses; feedback A11)."""
    return _PAISE_00.sub(r"\1", text)


