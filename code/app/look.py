"""The look: colour tokens, the app's CSS, and small text helpers (status words, rupees, times, hashes).

The rules are in context/research/2026-12-19_app-design.md, section 2: white pages and a light grey panel, graphite
text in three shades (no blue), forest green only for the main action, the current step and money to hold, red for
a button that takes something out (reject, leave out, remove) and for the word of a serious item, ochre for the word
of a warning, status as small-capital words with hover text, 3 px corners, hairline borders, no shadows
(uv, 21 Dec: graphite and forest green replaces navy and saffron).
"""

from __future__ import annotations

import html
import re
from datetime import date, datetime

from sakshya_trail.fmt import fmt_date, fmt_rs

# Every status word the app shows, with what it means (the hover text and the "Words used" list).
WORDS = {
    "Done": "This step is complete for the current revision.",
    "To do": "Nothing has been done here yet.",
    "Waiting": "An earlier step must be finished first.",
    "Needs review": "The tool found something the officer must look at.",
    "Serious": "Results stay provisional until this is resolved.",
    "Warning": "Worth a look; the results are not affected.",
    "Note": "Information only.",
    "Provisional": "A serious check is open: holds and papers are drafts until it is resolved.",
    "Recommended": "The officer's recommendation to the court; the court decides how the money is shared.",
    "Same": "Hashed again just now: the same as when the file was added.",
    "Hash changed": "The case copy hashes differently from when it was added: it is not the file as received.",
    "Missing": "The case copy is not there any more.",
    "Exact": "A statement for this account is in the case; this much can be held.",
    "Up to": "No statement for this account yet: an upper limit, to be confirmed with the bank.",
    "OCR": "Read from a picture by OCR; check it against the picture.",
    "To check": "The officer has not checked this reading yet.",
    "Confirmed": "The officer confirmed this value.",
    "Corrected": "The officer changed this value; the old value is kept in the decision record.",
    "Left out": "The officer left this out of the trail; the reading is kept on record.",
    "Changed": "The file reads differently since the officer's decision; decide again.",
    "Proposed": "Worked out by the tool; not yet approved by the officer.",
    "Approved": "The officer approved this hold; papers can be drafted from it.",
    "Rejected": "The officer did not approve this.",
    "Stale": "A later file or correction changed the numbers since the approval; approve again.",
    "Excluded": "The officer decided this is not a victim's payment; it is left out of the split.",
    "In use": "The rule the officer chose for holds and papers.",
    "Read": "The file was read and its rows are in the case.",
    "Not read": "The file is in the case but gave no rows (see the checks).",
    "Kept": "In the case with its hash; nothing is read from this kind of file.",
    "Unsure": "What this file is could not be told from what it holds: open it and set what it is.",
    "Removed": "Taken out of the case by the officer; the copy and its hash stay on record.",
    "New": "Added to the case folder but not read yet.",
    "Saved": "The papers are saved in the case folder papers/, each with its sha256 in the process log.",
}
# The trail report's row kinds in the report's own wording, and payment types as banks print them (feedback A7).
REPORT_KIND = {"money_transfer_to": "Money transfer to", "withdrawal_through_atm": "Withdrawal through ATM",
               "withdrawal_through_pos": "Withdrawal through POS",
               "cash_withdrawal_through_cheque": "Cash withdrawal through cheque", "aeps": "AePS",
               "transaction_put_on_hold": "Transaction put on hold", "other": "Other",
               "others_less_than_500": "Others (less than ₹500)", "wrong_transaction": "Wrong transaction",
               "old_transaction": "Old transaction"}
TXN_TYPE = {"AEPS": "AePS", "CASH": "Cash", "CHEQUE": "Cheque", "OTHER": "Other"}


def txn_type(value: str | None) -> str:
    return TXN_TYPE.get(value or "", value or "")


TONE = {"Serious": "serious", "Warning": "warn", "Needs review": "warn", "Unsure": "warn", "Stale": "warn",
        "Changed": "warn",
        "Provisional": "serious", "To do": "strong", "To check": "strong", "Proposed": "strong", "New": "strong",
        "In use": "strong", "Recommended": "strong", "Hash changed": "serious", "Missing": "serious"}

_RS = re.compile(r"\bRs (?=[0-9])")
_WHEN = re.compile(r"\b(\d{1,2}:\d{2}) on (\d{1,2} [A-Z][a-z]{2} \d{4})\b")


def esc(text) -> str:
    return html.escape("" if text is None else str(text), quote=True)


def rs(paise: int | None) -> str:
    """₹2,06,543 (Indian grouping; paise shown only when there are any)."""
    return "" if paise is None else fmt_rs(int(paise)).replace("Rs ", "₹")


def prose(text: str | None) -> str:
    """Engine wording for the screen: rupees as ₹, and "10:32 on 14 Nov 2026" as "14 Nov 2026, 10:32"."""
    return _WHEN.sub(r"\2, \1", _RS.sub("₹", text or ""))


def when(ts: datetime | None) -> str:
    return "" if ts is None else f"{fmt_date(ts)}, {ts:%H:%M}"


def day(d: date | None) -> str:
    return "" if d is None else fmt_date(d)


def short(sha256: str | None) -> str:
    return (sha256 or "")[:12]


def word(label: str, hover: str | None = None, tone: str | None = None) -> str:
    """A status word: small capitals, muted unless serious, warning or strong, with its meaning on hover."""
    tone = tone or TONE.get(label, "quiet")
    tip = hover or WORDS.get(label, "")
    return f'<span class="w w-{tone}" title="{esc(tip)}">{esc(label)}</span>'


def tip(text: str, hover: str, cls: str = "") -> str:
    return f'<span class="{cls}" title="{esc(hover)}">{esc(text)}</span>'


