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

# contrast on white: ink 16.5:1, body 11.5:1, muted 5.8:1 (5.4:1 on the panel), accent 6.4:1, serious 6.6:1
LIGHT = {"page": "#FFFFFF", "surface": "#F5F6F5", "rail": "#ECEEEC", "hair": "#E1E4E1", "hair2": "#C9CEC9",
         "ink": "#1C1F23",
         "body": "#343A40", "muted": "#5F6670", "accent": "#1E6B4F", "on_accent": "#FFFFFF", "tint": "#E8F2ED",
         "serious": "#B42318", "warning": "#8F5A00"}
DARK = {"page": "#17191A", "surface": "#1F2221", "rail": "#232624", "hair": "#343836", "hair2": "#464B48",
        "ink": "#ECEDEC",
        "body": "#D3D6D4", "muted": "#B2B7B4", "accent": "#5BBF93", "on_accent": "#17191A", "tint": "#1F3A2E",
        "serious": "#F97066", "warning": "#E0B04A"}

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


def ending(account: str | None) -> str:
    """The last four characters of an account, for prose (the full number goes in the hover text)."""
    a = (account or "").strip()
    return a if len(a) <= 6 else f"…{a[-4:]}"


def word(label: str, hover: str | None = None, tone: str | None = None) -> str:
    """A status word: small capitals, muted unless serious, warning or strong, with its meaning on hover."""
    tone = tone or TONE.get(label, "quiet")
    tip = hover or WORDS.get(label, "")
    return f'<span class="w w-{tone}" title="{esc(tip)}">{esc(label)}</span>'


def breakable(name: str) -> str:
    """A file name that may break only after "/", "." or "_" (a zero-width space there), never inside a number
    ("315112600001 / 01.xlsx", feedback A9)."""
    return "".join(c + "\u200b" if c in "/._" else c for c in name)


def tip(text: str, hover: str, cls: str = "") -> str:
    return f'<span class="{cls}" title="{esc(hover)}">{esc(text)}</span>'


def mono(text) -> str:
    return f'<span class="mono">{esc(text)}</span>'


def css() -> str:
    """The app's CSS. Colours come from light-dark(): Streamlit marks the theme on screen with the CSS
    color-scheme of .stApp, so the words stay readable in whichever theme the officer picks."""
    v = "; ".join(f"--{k.replace('_', '-')}: light-dark({LIGHT[k]}, {DARK[k]})" for k in LIGHT)
    return f"""<style>
:root, .stApp {{ {v}; }}
html, body, [data-testid="stAppViewContainer"] {{ font-variant-numeric: tabular-nums; }}
::selection {{ background: var(--tint); color: var(--ink); }}
[data-testid="stMainBlockContainer"] {{ max-width: 1320px; }}  /* top and bottom gaps: config.toml (B1) */
[data-testid="stSidebarContent"] [data-testid="stSidebarUserContent"] {{ padding-top: 1rem; }}
[data-testid="stHeaderActionElements"], .stMarkdown a.anchor-link {{ display: none !important; }}
[data-testid="stHeader"] {{ background: transparent; }}
*:focus-visible {{ outline: 2px solid var(--ink) !important; outline-offset: 1px; }}
h1, h2, h3, h4 {{ color: var(--ink); letter-spacing: 0; }}
.mono, code {{ font-family: 'Cascadia Mono', Consolas, monospace; font-size: 0.92em; }}
code {{ background: transparent; color: var(--ink); padding: 0; }}
.w {{ font-size: 13px; font-variant-caps: all-small-caps; letter-spacing: .05em; font-weight: 600;
  color: var(--muted); white-space: nowrap; cursor: help; }}
.w-strong {{ color: var(--ink); }}
.w-warn {{ color: var(--warning); }}
.w-serious {{ color: var(--serious); }}
.quiet {{ color: var(--muted); font-size: 14px; }}
.small {{ font-size: 14px; color: var(--muted); }}
p.small, p.lead, p.say {{ max-width: 75ch; }}  /* a line the eye can follow back (B6) */
.say {{ font-size: 14px; color: var(--body); margin: .1rem 0 .4rem 0; }}  /* a sentence about this case (B6) */
.lead {{ font-size: 15px; color: var(--body); margin: 0 0 .4rem 0; }}
.title {{ font-size: 24px; font-weight: 600; color: var(--ink); line-height: 1.25; margin: .2rem 0 .1rem 0; }}
.head {{ display: flex; align-items: center; gap: 9px; margin: .2rem 0 .5rem 0; }}
.head .title {{ margin: 0; }}
.sechead {{ margin: .4rem 0 .3rem 0; }} .sechead .sec {{ margin: 0; }}
/* Split (A1): the two rules side by side when there is room, one under the other when not;
   a table wider than its column scrolls inside it */
.st-key-rules [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap; row-gap: 1.6rem; }}
.st-key-rules [data-testid="stColumn"] {{ min-width: min(100%, 470px); }}
.tblwrap {{ overflow-x: auto; max-width: 100%; }}
.info {{ position: relative; display: inline-flex; align-items: center; justify-content: center; flex: none;
  width: 17px; height: 17px; border: 1px solid var(--hair2); border-radius: 50%; color: var(--muted);
  font-size: 11px; font-weight: 650; font-style: normal; line-height: 1; cursor: help; }}
.info::before {{ content: "i"; }}
.info:hover, .info:focus {{ border-color: var(--ink); color: var(--ink); }}
.info .tip {{ position: absolute; top: calc(100% + 7px); left: -5px; z-index: 50; width: max-content;
  max-width: 420px; padding: 8px 11px; background: var(--page); border: 1px solid var(--hair2); border-radius: 3px;
  font-size: 14px; font-weight: 400; line-height: 1.45; color: var(--body); cursor: auto; white-space: normal;
  visibility: hidden; opacity: 0; transition: opacity .12s ease-out; }}
.info:hover .tip, .info:focus .tip {{ visibility: visible; opacity: 1; }}
.tip-off .info .tip {{ visibility: hidden !important; opacity: 0 !important; }}
.case-name {{ font-size: 18px; font-weight: 600; color: var(--ink); line-height: 1.3; margin: 0; }}
.sec {{ font-size: 18px; font-weight: 600; color: var(--ink); margin: .2rem 0 .3rem 0; }}
.sub {{ font-size: 15px; font-weight: 600; color: var(--ink); margin: .4rem 0 .2rem 0; }}
.fig {{ font-size: 24px; font-weight: 600; color: var(--ink); line-height: 1.2; }}
.fig-l {{ font-size: 13px; color: var(--muted); }}
.facts {{ display: grid; grid-template-columns: max-content 1fr; gap: 4px 18px; font-size: 14px; margin: .3rem 0;
  padding: 0 !important; }}
.facts dt {{ color: var(--muted); }} .facts dd {{ margin: 0; color: var(--ink); }}
.rule-serious {{ box-shadow: inset 2px 0 0 var(--serious); padding-left: 12px; }}
.rule-warn {{ box-shadow: inset 2px 0 0 var(--hair2); padding-left: 12px; }}
.line {{ padding: 7px 0 7px 12px; border-bottom: 1px solid var(--hair); }}
.tbl {{ width: 100%; border-collapse: collapse; font-size: 14px; margin: .2rem 0 .6rem 0; }}
.tbl th {{ background: var(--surface); color: var(--muted); font-weight: 600; font-size: 12.5px; text-align: left;
  padding: 6px 10px; border-bottom: 1px solid var(--hair2); }}
.tbl td {{ padding: 6px 10px; border-bottom: 1px solid var(--hair); color: var(--ink); vertical-align: top; }}
.tbl td:first-child {{ white-space: nowrap; }}
[class*="st-key-row-"] {{ border-bottom: 1px solid var(--hair); padding: 8px 0 12px 0; }}
.tbl td.num, .tbl th.num {{ text-align: right; white-space: nowrap; }}
.tbl tr.hit td {{ background: var(--tint); }}
.tbl tr.hit td:first-child {{ box-shadow: inset 2px 0 0 var(--ink); }}
.tbl tr.serious td:first-child {{ box-shadow: inset 2px 0 0 var(--serious); }}
.case-facts {{ font-size: 13px; color: var(--muted); margin-top: 2px; }}
.reasons {{ margin: .2rem 0 .4rem 1.1rem; padding: 0; font-size: 14px; color: var(--body); }}
.strip {{ font-size: 14px; color: var(--body); padding: 6px 0 6px 12px; box-shadow: inset 2px 0 0 var(--hair2);
  margin: .2rem 0 .6rem 0; }}
.st-key-stepbar {{ border-bottom: 1px solid var(--hair); padding-bottom: 0; margin-bottom: .6rem; gap: 0 !important; }}
.st-key-stepbar [data-testid="stColumn"] {{ padding: 0 2px 6px 2px; }}
.st-key-stepbar button {{ justify-content: flex-start; padding: 0; min-height: 1.6rem; color: var(--ink); }}
.st-key-stepbar button p {{ font-size: 14px; font-weight: 500; white-space: nowrap; }}  /* one line (A9) */
.st-key-stepbar .stepcur {{ box-shadow: inset 0 -2px 0 var(--accent); margin-bottom: -7px; padding-bottom: 7px; }}
[class*="st-key-stepcur"] button p {{ font-weight: 650; }}
[class*="st-key-stepcur"] {{ box-shadow: inset 0 -2px 0 var(--accent); }}
/* the steps down the sidebar, the case tools in one bar at the top (uv, 22 Dec) */
.navhead {{ font-size: 12px; font-weight: 600; color: var(--muted); margin: 16px 0 4px 2px; }}
.st-key-stepnav [class*="st-key-step"] {{ padding: 6px 10px 6px 12px; border-radius: 3px; }}
.st-key-stepnav [class*="st-key-stepcur"] {{ background: var(--page); box-shadow: inset 3px 0 0 var(--accent);
  outline: 1px solid var(--hair); outline-offset: -1px; }}
.st-key-stepnav button {{ justify-content: flex-start; padding: 0; min-height: 1.6rem; }}
.st-key-stepnav button > div {{ justify-content: flex-start; width: 100%; }}
.st-key-stepnav button p {{ font-size: 15px; font-weight: 500; color: var(--ink); text-align: left; }}
.st-key-stepnav [class*="st-key-stepcur"] button p {{ font-weight: 650; }}
.st-key-topbar {{ border-bottom: 1px solid var(--hair); padding-bottom: 12px; margin-bottom: 2px; }}
.st-key-sidefoot {{ margin-top: 20px; }}
.rphead {{ margin: 1.1rem 0 .35rem 0; }} .rphead .sec {{ font-size: 21px; }}  /* Report headings, bigger */
/* Report: figures in a row, full hashes that wrap anywhere (uv, 22 Dec) */
.figs {{ display: flex; flex-wrap: wrap; gap: 8px 32px; margin: 6px 0 10px; }}
.hash {{ word-break: break-all; font-size: 12px; }}
/* Readings: the file list on a grey rail, the open file's reading on white, so the two never blur (uv, 22 Dec) */
.st-key-readlist {{ background: var(--rail); border: 1px solid var(--hair); border-radius: 3px; padding: 8px; }}
.st-key-readpanel {{ background: var(--page); border: 1px solid var(--hair); border-radius: 3px;
  padding: 4px 18px 14px; }}
[class*="st-key-pick-"], [class*="st-key-picked-"] {{ border-radius: 3px; padding: 2px 0; }}
[class*="st-key-picked-"] {{ background: var(--page); box-shadow: inset 3px 0 0 var(--accent);
  outline: 1px solid var(--accent); outline-offset: -1px; }}
[class*="st-key-pick"] button {{ width: 100%; justify-content: flex-start; padding: 4px 10px 0 10px; min-height: 0; }}
[class*="st-key-pick"] button > div {{ justify-content: flex-start; width: 100%; }}
[class*="st-key-pick"] button p {{ font-size: 14px; text-align: left; color: var(--ink); overflow-wrap: normal;
  word-break: normal; }}
.st-key-casefacts {{ row-gap: 2px !important; column-gap: 18px !important; margin-top: 2px; }}
.st-key-casefacts button {{ min-height: 1.7rem; padding: 0; }}
.st-key-casefacts button p {{ font-size: 13px; color: var(--muted); }}
div[data-testid="stDialog"] div[role="dialog"] {{ box-shadow: none; border: 1px solid var(--hair2);
  border-radius: 3px; }}
div[data-testid="stPopoverBody"] {{ box-shadow: none; border: 1px solid var(--hair2); }}
div[data-testid="stExpander"] details {{ border-color: var(--hair); }}
div[data-testid="stExpander"] summary p {{ font-size: 14px; }}
[data-testid="stCaptionContainer"] {{ color: var(--muted); }}
/* buttons are white: only the border and the words carry colour (uv, 21 Dec). The main action is green, the rest
   graphite; a light green wash only while the pointer is on the main action */
[data-testid="stBaseButton-primary"] {{ background: var(--page) !important; color: var(--accent) !important;
  border: 1.5px solid var(--accent) !important; }}
[data-testid="stBaseButton-primary"] p {{ color: var(--accent) !important; font-weight: 600; }}
[data-testid="stBaseButton-primary"]:hover {{ background: var(--tint) !important; }}
[data-testid="stBaseButton-secondary"], [data-testid="stPopoverButton"] {{ background: var(--page) !important; }}
/* a button that takes something out (reject, leave out, remove): red outline and red words (uv, 21 Dec) */
[class*="st-key-danger-"] button, [class*="st-key-rm-"] button, [class*="st-key-out-"] button,
[class*="st-key-cr-"] button {{ color: var(--serious) !important; border-color: var(--serious) !important; }}
[class*="st-key-danger-"] button p, [class*="st-key-rm-"] button p, [class*="st-key-out-"] button p,
[class*="st-key-cr-"] button p {{ color: var(--serious) !important; }}
/* source places: a link colour and an underline, so they read as places to open (A12) */
[class*="-src-"] button p {{ color: var(--accent); text-decoration: underline; text-underline-offset: 3px;
  text-decoration-color: var(--hair2); }}
[class*="-src-"] button:hover p {{ text-decoration-color: currentColor; }}
/* the trail graph: Streamlit sets SVG text to 0.6rem, which shrinks every label; give each its own size back
   (Graphviz writes the size on each text, in the graph's own units) (A12) */
[data-testid="stGraphVizChart"] text[font-size="12.50"] {{ font-size: 12.5px; }}
[data-testid="stGraphVizChart"] text[font-size="12.00"] {{ font-size: 12px; }}
[data-testid="stGraphVizChart"] text[font-size="11.00"] {{ font-size: 11px; }}
[data-testid="stGraphVizChart"] text[font-size="10.50"] {{ font-size: 10.5px; }}
[data-testid="stGraphVizChart"] text[font-size="10.00"] {{ font-size: 10px; }}
/* the drawing fits the column (it is a vector, so it stays sharp); full size: the fullscreen button or the saved
   file (drawing.py) (uv, 21 Dec) */
.st-key-graph {{ max-width: 100%; border: 1px solid var(--hair); padding-bottom: .5rem; }}
.st-key-graph svg:has(g.graph) {{ max-width: 100%; height: auto; }}
.synthetic {{ font-size: 12px; color: var(--muted); text-align: right; font-variant-caps: all-small-caps;
  letter-spacing: .05em; }}
/* while the page works (a save, a file or case switch): one calm line at the top in the app's own colours instead
   of Streamlit's running figure and Stop, and no clicks on the buttons still shown from before, so a click can
   never land on the previous file (uv's test, 21 Dec) */
[data-testid="stStatusWidget"] {{ display: none !important; }}
[data-testid="stApp"][data-test-script-state="running"] [data-testid="stMain"] button,
[data-testid="stApp"][data-test-script-state="running"] [data-testid="stMain"] [data-testid="stDataFrame"],
[data-testid="stApp"][data-test-script-state="running"] [data-testid="stSidebar"] button {{ pointer-events: none; }}
[data-testid="stApp"][data-test-script-state="running"]::after {{ content: "Working on it…"; position: fixed;
  top: 0; left: 0; right: 0; z-index: 1000000; padding: 3px 16px 4px; font-size: 13px; color: var(--ink);
  background: var(--surface); border-top: 3px solid var(--accent); border-bottom: 1px solid var(--hair); }}
/* the sidebar's close button always in view, not only while the pointer is over the sidebar (U2-07) */
[data-testid="stSidebarCollapseButton"] {{ display: inline !important; visibility: visible !important; }}
/* a picture still on its way from the server says so, instead of an empty grey box */
.st-key-picture [data-testid="stImage"] {{ position: relative; min-height: 160px; background: var(--surface); }}
.st-key-picture [data-testid="stImage"]::before {{ content: "Loading the picture…"; position: absolute; top: 70px;
  left: 0; right: 0; text-align: center; font-size: 14px; color: var(--muted); }}
.st-key-picture [data-testid="stImage"] img {{ position: relative; z-index: 1; }}
</style>"""
