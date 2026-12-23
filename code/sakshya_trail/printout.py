"""Bank statements printed like a line printer's report: columns drawn with | bars and rows of dashes, one fixed
character width, a row that wraps onto the next line(s), a narration that overflows onto a line of its own (uv, 23 Dec;
the judges' sample is a Bank of India "SWEEP FACILITY ACCOUNTS STATEMENTS" print, 249 pages).

    found = printout.table(doc, parse_date=read.parse_ts, paise=read.paise)
    rows, places = found          # rows as read.statement takes them, places as pdfread.table gives them

None when the PDF is not such a print: the ordinary column reader (pdfread.table) is used instead.

How a print is read, by fixed rules (no model), so another bank's print reads the same way:
1. Each printed line is put back on its character grid (one fixed width: a monospace font), so a | keeps its column.
2. A row starts at a line "|<date>|" (or "|B/F|", the balance brought forward). The lines after it that start with |
   continue the same row past the wrap width (the longest line of dashes); a line that does not start with | is the
   narration running on. A dashed line, a repeated header or the end of the rows ends the row; a row may run on over
   a page break.
3. The columns are where the rows' bars are (bars in most rows), not where the header's words are: a print's header is
   often out of line with its own rows.
4. Which column is what is decided from the values: the date column holds dates; the balance column holds amounts with
   Cr/Dr (else the rightmost amount column); each other amount column is a debit or a credit by what it does to the
   balance (previous balance less the amount, or plus it, gives the printed balance): arithmetic, checked on every
   row, not a guess. A column the balance cannot decide takes its name from the header's words (Debit/Withdrawal,
   Credit/Deposit) in left-to-right order; if still undecided the print is not read this way. A second debit or credit
   column (Sweep Out, Sweep In) is merged into the first and marked in the row.
5. A narration whose overflow line starts with the character its first line ended with, in most rows, is a print that
   repeats that character: it is joined once.
6. The account number, holder, bank and period come from the lines above the rows ("OPERATIVE ACCOUNT : n",
   "Account No : n", "For the period d to d").

A value that cannot be read stays as printed and the reader reports the row; nothing is filled in. Each row keeps its
page, its first and last line on that page and the box around them.
"""

from __future__ import annotations

import re
from collections import Counter
from statistics import median

from sakshya_trail import pdfread

MIN_ROWS = 3                     # fewer dated rows than this: not a printed statement
BAR_SHARE = 0.6                  # a column bar is a bar printed in at least this share of rows
ROLE_SHARE = 0.8                 # a date or balance column: values of that kind in at least this share of rows
AGREE = 0.9                      # a money column's direction: at least this share of balance checks agree
REPEAT_SHARE = 0.8               # overflow lines starting with the repeated character, for the rule to hold
MONO_SPREAD = 0.04               # character widths within 4% of the median: one fixed width (a monospace print)

_DATE = r"\d{1,2}[-/.](?:\d{1,2}|[A-Za-z]{3})[-/.]\d{2,4}"
_START = re.compile(rf"^\|\s*({_DATE}|B/?F|C/?F)\s*\|", re.I)
_DATE_LIKE = re.compile(rf"^\s*{_DATE}(?:[ T]+\d{{1,2}}:\d{{2}}(?::\d{{2}})?(?:\s*[AaPp]\.?[Mm]\.?)?)?\s*$")
_DASHES = re.compile(r"^[\s|+=-]*-{10,}[\s|+=-]*$")
_MARK = re.compile(r"(?<![A-Za-z])(cr|dr)\.?\s*$", re.I)
_LETTERS = re.compile(r"[A-Za-z]")
_ACCOUNT = re.compile(r"(?:operative\s+account|account\s*(?:no\.?|number|num)|a/c\s*(?:no\.?|number)?)\s*[:.\-]?\s*"
                      r"([0-9][0-9 -]{7,24}[0-9])\b", re.I)
_PERIOD = re.compile(rf"(?:for\s+the\s+period|statement\s+period|period|from)\s*[:.\-]?\s*({_DATE})\s*(?:to|-)\s*"
                     rf"({_DATE})", re.I)
_HOLDER = re.compile(r"^\|?\s*((?:MR|MRS|MS|M/S|SHRI|SMT|KUMARI)\.?\s+[A-Z][A-Z .]+?)\s*,?\s*\|?\s*$")
_BANK = re.compile(r"^\s*([A-Z][A-Za-z&. ]*\bBANK\b[A-Za-z&. ]*?)\s*$|^\s*(BANK\s+OF\s+[A-Z][A-Z ]+?)\s*$")
_DEBIT_WORDS = ("debit", "withdrawal", "withdrawals", "dr")
_CREDIT_WORDS = ("credit", "deposit", "deposits", "cr")


class _Line:
    """One printed line on its character grid, with where it is."""
    __slots__ = ("g", "page", "line", "text")

    def __init__(self, g: int, page: int, line: pdfread.Line, text: str):
        self.g, self.page, self.line, self.text = g, page, line, text


def _pitch(pages: list[list[pdfread.Line]]) -> float | None:
    """The print's one character width, measured over the whole file (a page may hold a single row); None when the
    print is not one fixed width."""
    words = [w for lines in pages for ln in lines for w in ln.words if len(w.text) >= 4]
    if len(words) < 20:
        return None
    widths = [(w.x1 - w.x0) / len(w.text) for w in words]
    long = [(w.x1 - w.x0) / len(w.text) for w in words if len(w.text) >= 20]
    cw = median(long or widths)        # long words: letter spacing between characters hardly changes their pitch
    if cw <= 0 or sum(abs(x - cw) <= 2 * MONO_SPREAD * cw for x in widths) < 0.9 * len(widths):
        return None
    return cw


def _edge(lines: list[pdfread.Line]) -> float | None:
    starts = [ln.words[0].x0 for ln in lines if ln.words and ln.words[0].text[:1] in "|-"]
    return min(starts) if starts else None


def _grid(lines: list[pdfread.Line], cw: float, origin: float) -> list[str]:
    """The page's lines as text on the print's character grid."""
    out = []
    for ln in lines:
        chars: list[str] = []
        for w in ln.words:
            col = max(0, round((w.x0 - origin) / cw))
            if col < len(chars):                       # two words closer than the grid: keep both, in order
                col = len(chars) + (1 if chars and chars[-1] != " " else 0)
            chars.extend(" " * (col - len(chars)))
            chars.extend(w.text)
        out.append("".join(chars))
    return out


def _lines(doc: pdfread.Doc) -> list[_Line] | None:
    text_pages = [(page, pdfread.lines(page)) for page in doc.pages if page.how == "text"]   # a scan has no grid
    cw = _pitch([lines for _, lines in text_pages])
    if cw is None:
        return None
    edges = [e for _, lines in text_pages if (e := _edge(lines)) is not None]
    if not edges:
        return None
    usual_edge = median(edges)
    out: list[_Line] = []
    g = 0
    texts = {page.no: (page, lines) for page, lines in text_pages}
    for page in doc.pages:
        if page.no not in texts:
            g += len(pdfread.lines(page)) if page.words else 0
            continue
        _, found = texts[page.no]
        edge = _edge(found)
        origin = edge if edge is not None and abs(edge - usual_edge) <= cw else usual_edge
        for ln, t in zip(found, _grid(found, cw, origin), strict=True):
            g += 1
            out.append(_Line(g, page.no, ln, t))
    return out


def _record_lines(lines: list[_Line]) -> list[tuple[int, list[_Line], list[_Line]]]:
    """Each row: (index of its first line, its lines that start with |, its narration overflow lines). A row cut by a
    page break (its | lines fewer than the rows before it) takes its next | line after the page's footer and a header
    printed again."""
    first_row = next((i for i, ln in enumerate(lines) if _START.match(ln.text)), len(lines))
    k, header = first_row - 1, set()
    while k >= 0 and (lines[k].text.lstrip().startswith("|") or _DASHES.match(lines[k].text)):
        header.add(lines[k].text.strip())
        k -= 1

    def between(t: str) -> bool:                       # what a page break puts between two parts of a row
        return not t.strip() or bool(_DASHES.match(t)) or t.strip() in header or bool(pdfread._PAGE_LINE.match(t))

    out = []
    usual: Counter = Counter()                         # how many | lines a row takes
    spill: Counter = Counter()                         # the column a narration's overflow line starts at
    i = 0
    while i < len(lines):
        if not _START.match(lines[i].text):
            i += 1
            continue
        first, table, extra = i, [lines[i]], []
        j = i + 1
        while j < len(lines):
            t = lines[j].text
            if _START.match(t):
                break
            if between(t):
                k = j
                while k < len(lines) and between(lines[k].text):
                    k += 1
                nxt = lines[k].text if k < len(lines) else ""
                new_page = k < len(lines) and lines[k].page != (extra or table)[-1].page
                cut_table = (usual and len(table) < usual.most_common(1)[0][0] and nxt.lstrip().startswith("|")
                             and not _START.match(nxt) and not extra)
                cut_text = (spill and not nxt.lstrip().startswith("|") and len(nxt.strip()) <= 30
                            and abs(_indent(nxt) - spill.most_common(1)[0][0]) <= 1)
                cut = new_page and (cut_table or cut_text)
                if not cut:
                    break
                j = k
                continue
            if t.lstrip().startswith("|"):
                if extra:                              # a | line after the overflow: something else (a footer table)
                    break
                table.append(lines[j])
            elif len(t.strip()) <= 60 and not pdfread._PAGE_LINE.match(t):
                extra.append(lines[j])
                spill[_indent(t)] += 1
            else:
                break
            j += 1
        usual[len(table)] += 1
        out.append((first, table, extra))
        i = j
    return out


def _indent(text: str) -> int:
    return len(text) - len(text.lstrip())


def _cells(text: str, bars: list[int]) -> list[str]:
    return [text[a + 1:b].strip() if a + 1 < len(text) else "" for a, b in zip(bars, bars[1:], strict=False)]


def table(doc: pdfread.Doc, *, parse_date, paise):
    """(rows, places) of a printed statement, or None (not such a print, or its columns cannot be told apart)."""
    lines = _lines(doc)
    if not lines:
        return None
    records = _record_lines(lines)
    dated = [r for r in records if not re.match(r"^\|\s*[BC]/?F", lines[r[0]].text, re.I)]
    if len(dated) < MIN_ROWS:
        return None
    wrap = max((len(ln.text.rstrip()) for ln in lines if _DASHES.match(ln.text)), default=0) or \
        max(len(ln.text.rstrip()) for ln in lines)

    def logical(table_lines: list[_Line]) -> str:
        parts = [table_lines[0].text.rstrip().ljust(wrap)]
        for ln in table_lines[1:]:
            parts.append(ln.text.rstrip().ljust(wrap))
        return "".join(parts).rstrip()

    texts = [logical(t) for _, t, _ in records]
    counts = Counter(i for t in texts for i, ch in enumerate(t) if ch == "|")
    bars = sorted(i for i, n in counts.items() if n >= BAR_SHARE * len(texts))
    if len(bars) < 4:
        return None
    cols = len(bars) - 1
    cells = [_cells(t, bars) for t in texts]
    seen_date: dict[str, bool] = {}
    seen_amount: dict[str, bool] = {}

    def is_date(v: str) -> bool:                       # the date formats are tried only on text shaped like a date
        if v not in seen_date:
            seen_date[v] = bool(_DATE_LIKE.match(v)) and parse_date(v) is not None
        return seen_date[v]

    # ---- which column is what
    def share(col, test, among=None):
        vals = [c[col] for c in (among or cells) if c[col]]
        return (sum(1 for v in vals if test(v)) / len(vals)) if vals else 0.0, len(vals)

    def is_amount(v):
        if v not in seen_amount:
            seen_amount[v] = not _DATE_LIKE.match(v) and paise(v) is not None
        return seen_amount[v]

    dated_cells = [cells[k] for k, r in enumerate(records) if r in dated]
    date_col = next((c for c in range(cols) if share(c, is_date, dated_cells)[0] >= ROLE_SHARE), None)
    if date_col is None:
        return None
    amount_share = {c: share(c, is_amount) for c in range(cols) if c != date_col}
    money = [c for c, (part, n) in amount_share.items() if n and part == 1.0]
    marked = [c for c in money if share(c, lambda v: bool(_MARK.search(v)))[0] >= 0.5]
    filled = {c: amount_share[c][1] for c in money}
    balance_col = marked[-1] if marked else next((c for c in reversed(money) if filled[c] >= ROLE_SHARE * len(cells)),
                                                  None)
    amount_cols = [c for c in money if c != balance_col]
    text_cols = [c for c in range(cols) if c not in money and c != date_col]
    narration_col = max(text_cols, key=lambda c: sum(len(_LETTERS.findall(x[c])) for x in cells), default=None)
    if narration_col is None or not amount_cols:
        return None
    votes: dict[int, Counter] = {c: Counter() for c in amount_cols}
    if balance_col is not None:
        prev = None
        for c in cells:
            bal = paise(c[balance_col]) if c[balance_col] else None
            used = [k for k in amount_cols if c[k]]
            if prev is not None and bal is not None and len(used) == 1:
                v = paise(c[used[0]])
                if v is not None and v != 0:
                    up, down = prev + abs(v) == bal, prev - abs(v) == bal
                    votes[used[0]]["credit" if up else "debit" if down else "none"] += 1
            prev = bal
    header_words = _header_words(lines, records[0][0])
    role: dict[int, str] = {}
    for c in amount_cols:
        v = votes[c]
        decided = [k for k in ("debit", "credit") if v[k] and v[k] >= AGREE * sum(v.values())]
        if decided:
            role[c] = decided[0]
    undecided = [c for c in amount_cols if c not in role and filled[c]]
    if undecided:
        named = [w for w in header_words if w in _DEBIT_WORDS + _CREDIT_WORDS]
        named = ["debit" if w in _DEBIT_WORDS else "credit" for w in named]
        if len(named) == len([c for c in amount_cols if filled[c]]):
            for c, r in zip([c for c in amount_cols if filled[c]], named, strict=True):
                role.setdefault(c, r)
        if any(c not in role for c in undecided):
            return None
    debit_cols = [c for c in amount_cols if role.get(c) == "debit"]
    credit_cols = [c for c in amount_cols if role.get(c) == "credit"]
    if not debit_cols and not credit_cols:
        return None
    ref_col = next((c for c in text_cols if c != narration_col), None)

    # ---- a narration that runs on
    overflow = [(cells[k][narration_col], extra[0].text.strip()) for k, (_, _, extra) in enumerate(records)
                if extra and cells[k][narration_col]]
    full = [(a, b) for a, b in overflow if len(a) >= max((len(x) for x, _ in overflow), default=0)]
    repeats = len(full) >= 3 and sum(a[-1] == b[:1] for a, b in full) >= REPEAT_SHARE * len(full) and \
        len({a[-1] for a, _ in full}) > 1

    # ---- rows as read.statement takes them
    head = ["Date", "Particulars", "Chq No", "Debit", "Credit", "Balance", "Amount Column"]
    rows: list[tuple[int, list]] = []
    places: dict[int, pdfread.Place] = {}
    first_g = lines[records[0][0]].g
    head_g = first_g - 1                               # the line just above the first row: the header's place
    for g, label, *values in _meta([ln for ln in lines if ln.g < head_g]):
        rows.append((g, [label, *values]))
    rows.append((head_g, head))
    for k, (i, tlines, extra) in enumerate(records):
        c = cells[k]
        narration = c[narration_col] if narration_col is not None else ""
        for ln in extra:
            more = ln.text.strip()
            if repeats and narration and more[:1] == narration[-1:]:
                more = more[1:]
            narration = f"{narration}{more}" if narration else more
        debit_vals = [c[x] for x in debit_cols if c[x]]
        credit_vals = [c[x] for x in credit_cols if c[x]]
        extra_cols = [f"debit column {n + 1}" for n, x in enumerate(debit_cols) if n and c[x]] + \
            [f"credit column {n + 1}" for n, x in enumerate(credit_cols) if n and c[x]]
        row = [c[date_col], narration or None, (c[ref_col] or None) if ref_col is not None else None,
               " ".join(debit_vals) or None, " ".join(credit_vals) or None,
               (c[balance_col] or None) if balance_col is not None else None,
               "; ".join(extra_cols) or None]
        g = lines[i].g
        rows.append((g, row))
        place = pdfread.place_of(tlines[0].line)
        for ln in [*tlines[1:], *extra]:
            if ln.page == place.page:
                place.grow(ln.line)
        places[g] = place
    return rows, places


def _header_words(lines: list[_Line], first: int) -> list[str]:
    """The header's words in reading order (lines with | just above the first row), lower case."""
    k = first - 1
    block: list[str] = []
    while k >= 0 and len(block) < 12 and (lines[k].text.strip().startswith("|") or _DASHES.match(lines[k].text)):
        block.insert(0, lines[k].text)
        k -= 1
    return [w.lower().strip(".:") for t in block for w in re.split(r"[\s|]+", t) if w and not set(w) <= set("-")]


def _meta(lines: list[_Line]) -> list[tuple]:
    """(line, label, value...) rows for the account details printed above the rows, labels read.statement knows."""
    out: list[tuple] = []
    found: set[str] = set()
    for ln in lines:
        t = ln.text.strip()
        if "account" not in found and (m := _ACCOUNT.search(t)):
            out.append((ln.g, "Account Number", re.sub(r"[ -]", "", m.group(1))))
            found.add("account")
        if "period" not in found and (m := _PERIOD.search(t)):
            out.append((ln.g, "Statement Period", m.group(1), m.group(2)))
            found.add("period")
        if "holder" not in found and (m := _HOLDER.match(t)):
            out.append((ln.g, "Account Holder", m.group(1).strip()))
            found.add("holder")
        if "bank" not in found and len(t) <= 40 and (m := _BANK.match(t)):
            out.append((ln.g, "Bank Name", (m.group(1) or m.group(2)).strip()))
            found.add("bank")
    return sorted(out)
