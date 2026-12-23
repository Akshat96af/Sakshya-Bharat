"""Indian-language screenshots (Hindi, Marathi, Bengali, Telugu): digits, words and which script a picture is in.

Used by ocr.py before its rules run. Three jobs:
1. Digits. Native digits (०-९, ০-৯, ౦-౯ ...) are turned into 0-9 so the rules can read them. The line keeps the
   text as read, and any value taken from converted digits is flagged for the officer (measured 23 Dec: native
   digits are often misread, e.g. ₹१५,५०० read as ₹94,400 by a reader without that script).
2. Words. Balance, debit, credit, amount, reference and status words in the four languages, taken only from the
   rows of context/research/2026-12-23_indic-payment-words-*.md that were seen in bank, app or news text
   (dictionary-only words are left out). A balance is never taken as the payment amount.
3. Script. Which of the three scripts a reading holds (letters counted per Unicode block).

Stdlib only.
"""

from __future__ import annotations

import re
import unicodedata

# script -> (first, last) code point of its Unicode block, and the languages that write it
SCRIPTS = {
    "deva": (0x0900, 0x097F),  # Hindi, Marathi
    "beng": (0x0980, 0x09FF),  # Bengali (and Assamese)
    "telu": (0x0C00, 0x0C7F),  # Telugu
}
SCRIPT_NAME = {"deva": "Devanagari (Hindi / Marathi)", "beng": "Bengali", "telu": "Telugu"}
MIN_LETTERS = 6  # a reading holds a script when it has at least this many of its letters (measured, see journal)

_JOINERS = dict.fromkeys(map(ord, "\u200c\u200d"))  # ZWNJ / ZWJ: invisible, change no meaning, break matching


def clean(text: str) -> str:
    """NFC, without zero-width joiners: the same word always has the same code points."""
    return unicodedata.normalize("NFC", text).translate(_JOINERS)


def ascii_digits(text: str) -> tuple[str, str | None]:
    """Every decimal digit of any script as 0-9. Returns the text and the name of the first non-Latin digit script
    converted (None when there was none)."""
    out, found = [], None
    for c in text:
        d = unicodedata.decimal(c, None) if not c.isascii() else None
        if d is None:
            out.append(c)
        else:
            out.append(str(d))
            if found is None:
                found = unicodedata.name(c, "native").split(" DIGIT")[0].title()
    return "".join(out), found


def letters(text: str, script: str) -> int:
    a, b = SCRIPTS[script]
    return sum(1 for c in text if a <= ord(c) <= b and unicodedata.category(c)[0] in "LM")


def script_of(text: str) -> str | None:
    """The Indian script with the most letters in this text, if it has at least MIN_LETTERS of them."""
    counts = {s: letters(text, s) for s in SCRIPTS}
    best = max(counts, key=counts.get)
    return best if counts[best] >= MIN_LETTERS else None


def _any(*words: str) -> re.Pattern:
    """Indian words are matched as plain substrings: a word boundary (\\b) breaks at vowel signs, and Telugu and
    Bengali endings attach to the word (ఖాతాకు, অ্যাকাউন্টে)."""
    return re.compile("|".join(re.escape(clean(w)) for w in sorted(words, key=len, reverse=True)))


# --- words (evidence in context/research/2026-12-23_indic-payment-words-*.md) ---
BALANCE = _any(
    "शेष राशि", "शेषराशि", "उपलब्ध शेष", "शेष", "बैलेंस",  # hi
    "शिल्लक", "बॅलन्स",  # mr (शेष above: YONO Marathi)
    "ব্যালেন্স",  # bn
    "బ్యాలెన్స్",  # te
)
DEBIT = _any(
    "डेबिट", "कटे", "निकासी", "उड़ाए",  # hi
    "काढले", "वळते",  # mr
    "ডেবিট", "কেটে",  # bn
    "డెబిట్", "పంపిన",  # te
)
CREDIT = _any(
    "क्रेडिट", "जमा किए", "जमा हो", "जमा केले",  # hi, mr ("जमा" alone also names deposit products)
    "ক্রেডিট", "জমা হ",  # bn
    "జమ అ", "జమ చే",  # te (జమ అవుతుంది / అయింది, జమ చేయబడింది)
)
AMOUNT = _any("राशि", "रकम", "रक्कम", "পরিমাণ", "পরিমান", "మొత్తం", "అమౌంట్")
ACCOUNT = _any("खाता", "खाते", "खात्या", "अकाउंट", "অ্যাকাউন্ট", "খাতা", "ఖాతా", "అకౌంట్")
REFERENCE = _any("संदर्भ", "రిఫరెన్స్", "సూచన")
RUPEE_BEFORE = r"रु\.?|रू\.?|రూ\.?"  # written before the number, like ₹
RUPEE_AFTER = _any("रुपये", "रुपए", "টাকা")  # written after it: 500 টাকা
STATUS = [  # checked in this order (असफल holds सफल)
    ("failed", _any("असफल", "विफल", "अस्वीकार", "విఫల")),
    ("reversed", _any("रिफंड", "রিফান্ড", "రీఫండ్", "రివర్స్", "తిరిగి జమ")),
    ("pending", _any("लंबित", "పెండింగ్")),
    ("success", _any("सफल", "पूर्ण")),
]
OTP = _any("ओटीपी")

# --- parties: row labels on a receipt (an SMS names its account through the debit / credit word instead)
PAYEE = _any("प्राप्तकर्ता", "लाभार्थी", "গ্রহণকারী", "গ্রহীতা", "రిసీవర్")
PAYER = _any("खाते से", "खात्यातून")

# --- month names (CLDR gregorian, format wide and abbreviated, fetched 23 Dec 2026; plus common spellings)
_MONTHS = {
    "Jan": ["जनवरी", "जन॰", "जानेवारी", "जाने", "জানুয়ারি", "জানুয়ারী", "জানু", "జనవరి", "జన"],
    "Feb": ["फ़रवरी", "फरवरी", "फ़र॰", "फेब्रुवारी", "फेब्रु", "ফেব্রুয়ারি", "ফেব্রুয়ারী", "ফেব", "ఫిబ్రవరి", "ఫిబ్ర"],
    "Mar": ["मार्च", "মার্চ", "మార్చి"],
    "Apr": ["अप्रैल", "एप्रिल", "एप्रि", "এপ্রিল", "এপ্রি", "ఏప్రిల్", "ఏప్రి"],
    "May": ["मई", "मे", "মে", "మే"],
    "Jun": ["जून", "জুন", "జూన్"],
    "Jul": ["जुलाई", "जुल॰", "जुलै", "জুলাই", "জুল", "జులై", "జూలై"],
    "Aug": ["अगस्त", "अग॰", "ऑगस्ट", "ऑग", "আগস্ট", "আগ", "ఆగస్టు", "ఆగ"],
    "Sep": ["सितंबर", "सितम्बर", "सित॰", "सप्टेंबर", "सप्टें", "সেপ্টেম্বর", "সেপ", "సెప్టెంబర్", "సెప్టెం"],
    "Oct": ["अक्टूबर", "अक्तूबर", "अक्टू॰", "ऑक्टोबर", "ऑक्टो", "অক্টোবর", "অক্টো", "అక్టోబర్", "అక్టో"],
    "Nov": ["नवंबर", "नवम्बर", "नव॰", "नोव्हेंबर", "नोव्हें", "নভেম্বর", "নভে", "నవంబర్", "నవం"],
    "Dec": ["दिसंबर", "दिसम्बर", "दिस॰", "डिसेंबर", "डिसें", "ডিসেম্বর", "ডিসে", "డిసెంబర్", "డిసెం"],
}
_MONTH_OF = {clean(w): en for en, ws in _MONTHS.items() for w in ws}
# only between a day and a year: "9 दिसंबर 2026" (मई / मे are also ordinary words)
_DATE_MONTH = re.compile(r"(?<=\d)(\s*)(" + "|".join(re.escape(w) for w in sorted(_MONTH_OF, key=len, reverse=True))
                         + r")(?=\s*,?\s*\d{2,4})")


def months_to_english(text: str) -> str:
    """'9 दिसंबर 2026' -> '9 Dec 2026', so the date rules read it. Text must be clean() and in 0-9 already."""
    return _DATE_MONTH.sub(lambda m: m.group(1) + _MONTH_OF[m.group(2)], text)
