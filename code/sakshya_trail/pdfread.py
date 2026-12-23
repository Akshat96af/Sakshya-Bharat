"""PDF files of a case as printed lines and table rows, by fixed rules (no language model): bank statements and
NCRP complaints.

    doc = pdfread.load(data, sha256)            every page as words with their boxes (text layer, else OCR)
    rows, places, header = pdfread.table(doc, find_header, date_role="date", value_roles=(...), parse_date=...)
    rows = pdfread.line_rows(doc)               each printed line split into cells (to tell what the file is)
    ack = pdfread.ack_no(doc)                   the 14-digit NCRP acknowledgement number, if printed
    ack, place = pdfread.ack_found(doc)         the same with the place of its line (page, box, OCR confidence)
    page = pdfread.ocr_picture(png, no, w, h, scale)   one picture read by OCR as a page of words (a scanned page,
                                                and anyfile's photos of a statement, complaint or report)

Text layer: pdfplumber's words, in PDF points with the origin at the top left. A page with almost no text is a
scanned page: it is drawn at OCR_DPI (pypdfium2) and read by OCR (claims.ocr_reading: PaddleOCR in its own
process, then Tesseract; the reading is cached by the picture's sha256). Each box keeps its confidence and is
turned back into PDF points, so the source viewer marks the same place on the page. With no OCR engine the page
has no words and a note says why: the officer then types the rows (the officer form).

Words are grouped into printed lines, top to bottom; a line's cells are runs of words split at wide gaps. An OCR
box is a run of words (PaddleOCR boxes text segments, and runs two close columns into one box): each word gets the
part of the box its characters take. A cell that is two or more header names run together ("Transaction Date
Cheque/Ref No") is cut into those names (the caller gives the names). The table's header line is found by the
caller's rule (read.statement_header for statements); its cells set the columns, and each run of words below goes
to the column it lies in (a run over two columns, or with a word wholly inside another column, is cut word by word,
by each word's centre). A date whose time was glued to the next column ("10:40435100000003"), cut from it at the
column's edge (a date and time printed wider than its column) or pushed into a reference column gets its time back;
a narration that starts with a time of its own (its own run of words) keeps it. A line just below a row with no
date and no amount continues that row (a wrapped narration, a time printed under the date). A header printed again
(a new page, or a second account's section) is kept as a row, for the reader to skip or to start the next account's
columns with; the "Label : value" lines just above it are split at their colons. "Page n of m" lines are dropped. If no
header is found, a run that reads as one name but is also two names ("Debit Credit") is cut and the header looked
for again; an "Opening/Closing balance" line puts its amount in the balance column. Lines
above the header (account number, holder, period) are split at their colons.

Rows are numbered through the whole file (the running line number), so a row number names one row; each row's
place is its page, its line on that page (counted from the top) and the box around it in PDF points.
Limits: MAX_PAGES pages, MAX_OCR_PAGES scanned pages read by OCR, MAX_WORDS words a page (text layer or OCR);
more is a note. A page is drawn (for OCR, and for the source viewer) at its dpi or less, so its picture has at most
MAX_OCR_PIXELS (PREVIEW_PIXELS) pixels: a huge page in a small file cannot take the PC's memory. A run of words is
cut into header names only when it is short enough to be header names (NAME_RUN_MAX words).
"""

from __future__ import annotations

import bisect
import functools
import hashlib
import io
import math
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

from sakshya_trail import progress
from sakshya_trail.common import norm, norm_label

MAX_PAGES = 1000           # text pages; a mule's statement runs to hundreds (the judges' sample: 249)
MAX_OCR_PAGES = 20
MAX_WORDS = 20_000
MIN_TEXT_WORDS = 5          # a page with fewer words in its text layer is treated as a scanned page
OCR_DPI = 200
MAX_OCR_PIXELS = 20_000_000  # a page is drawn for OCR at OCR_DPI, or less so its picture has at most this many pixels
PREVIEW_PIXELS = 6_000_000   # the same for the source viewer's picture of a page
NAME_RUN_MAX = 40            # words; a longer run of words is never a run of header names
LOW_CONF = 0.80             # as ocr.LOW_CONF: below this a value is marked for the officer to compare
MIN_GAP = 4.0               # points; a gap wider than this and than GAP_RATIO x the line height splits cells
GAP_RATIO = 0.6
_MEMO_SIZE = 32

_PAGE_LINE = re.compile(r"^\s*page\s*(no\.?)?\s*\d+\s*((of|/)\s*\d+)?\s*$", re.I)
_TIME_ONLY = re.compile(r"^\d{1,2}[:.]\d{2}([:.]\d{2})?\s*([ap]\.?m\.?)?$", re.I)
_BALANCE_LINE = re.compile(r"^\s*((?:opening|closing)\s+bal(?:ance)?|balance\s+(?:brought|carried)\s+forward)"
                           r"[^0-9-]*?(-?[\d,]+(?:\.\d{1,2})?\s*(?:cr|dr)?)\s*$", re.I)
_ACK = re.compile(r"\backnowledge?ment\s*(?:no\.?|number|num\.?)?\s*[:.\-]?\s*(\d{14})\b", re.I)
_DETAIL = re.compile(r"^[^\d:]{2,40}:")           # "Account Number : ...": a details line, label first
_NO_MERGE = ("opening balance", "closing balance", "brought forward", "carried forward", "total",
             "layer")                                          # a trail report's "Layer : 2" starts the next layer


class Locked(ValueError):
    """The PDF is protected by a password: nothing can be read until the bank gives it or an open copy."""


@dataclass(frozen=True)
class Word:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float
    conf: float = 1.0                      # 1.0 for the text layer; OCR's confidence for a scanned page


@dataclass
class Page:
    no: int                                # 1-based
    width: float
    height: float
    words: list[Word]
    how: str = "text"                      # text | ocr | unread (scanned, no OCR) | skipped (over a limit)
    engine: str | None = None
    note: str = ""


@dataclass
class Doc:
    pages: list[Page]
    page_count: int
    notes: list[str] = field(default_factory=list)
    origin: str = "pdf"                    # pdf | picture | text (anyfile: a Word, web, text or table file laid out)

    @property
    def ocr_pages(self) -> list[Page]:
        return [p for p in self.pages if p.how == "ocr"]

    @property
    def unread(self) -> list[Page]:
        return [p for p in self.pages if p.how in ("unread", "skipped")]


@dataclass
class Line:
    page: int
    no: int                                # line number on the page, from the top
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def top(self) -> float:
        return min(w.top for w in self.words)

    @property
    def bottom(self) -> float:
        return max(w.bottom for w in self.words)

    @property
    def height(self) -> float:
        return median(w.bottom - w.top for w in self.words)


@dataclass
class Cell:
    text: str
    x0: float
    x1: float
    conf: float
    words: list[Word] = field(default_factory=list)


@dataclass
class Place:
    """Where a row is printed: page, first and last line on that page, the box around it (PDF points)."""
    page: int
    line: int
    last: int
    box: tuple[float, float, float, float]
    conf: float
    ocr: bool

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        x0, top, x1, bottom = self.box
        return (max(0, math.floor(x0)), max(0, math.floor(top)), math.ceil(x1), math.ceil(bottom))

    def grow(self, line: Line) -> None:
        x0, top, x1, bottom = self.box
        self.box = (min(x0, min(w.x0 for w in line.words)), min(top, line.top),
                    max(x1, max(w.x1 for w in line.words)), max(bottom, line.bottom))
        self.last = line.no
        self.conf = min(self.conf, min(w.conf for w in line.words))


# ---------------------------------------------------------------- reading the pages

_memo: OrderedDict[tuple, Doc] = OrderedDict()


def load(data: bytes, sha256: str | None = None, *, pages: int | None = None, ocr: bool = True) -> Doc:
    """The pages of a PDF as words. pages: read only the first n (sorting); ocr: read scanned pages by OCR.
    Raises Locked for a PDF that needs a password; any other damage raises the parser's error (a check upstream).
    The same bytes are read once per process (the reading is kept for the next call)."""
    sha256 = sha256 or hashlib.sha256(data).hexdigest()
    limit = min(pages or MAX_PAGES, MAX_PAGES)
    for key in ((sha256, limit, ocr), (sha256, MAX_PAGES, ocr)):     # a full reading serves a shorter one
        hit = _memo.get(key)
        if hit is not None and hit.pages:
            _memo.move_to_end(key)
            return _first(hit, limit)
    doc = _load(data, sha256, limit, ocr)
    if not any(p.how == "unread" for p in doc.pages):                # a page no engine read is tried again later
        _memo[(sha256, limit, ocr)] = doc
        while len(_memo) > _MEMO_SIZE:
            _memo.popitem(last=False)
    return doc


def _first(doc: Doc, n: int) -> Doc:
    return doc if len(doc.pages) <= n else Doc(doc.pages[:n], doc.page_count, list(doc.notes))


def _open(data: bytes):
    import pdfplumber
    from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect

    try:
        return pdfplumber.open(io.BytesIO(data))
    except Exception as exc:
        chain, e = [], exc
        while e is not None and len(chain) < 5:
            chain.append(e)
            e = e.__cause__ or e.__context__
        if any(isinstance(x, (PDFPasswordIncorrect, PDFEncryptionError)) for x in chain) or \
                "password" in str(exc).lower():
            raise Locked("the PDF is protected by a password") from exc
        raise


def _load(data: bytes, sha256: str, limit: int, ocr: bool) -> Doc:
    out: list[Page] = []
    notes: list[str] = []
    ocr_done = 0
    with _open(data) as pdf:
        count = len(pdf.pages)
        for i, page in enumerate(pdf.pages[:limit]):
            no, w, h = i + 1, float(page.width), float(page.height)
            raw = page.extract_words(keep_blank_chars=False, use_text_flow=False, x_tolerance=3,
                                     y_tolerance=3) if page.chars else []
            if len(raw) > MAX_WORDS:
                out.append(Page(no, w, h, [], "skipped", note=f"more than {MAX_WORDS:,} words"))
                notes.append(f"page {no} has more than {MAX_WORDS:,} words and was not read")
                continue
            words = [Word(str(x["text"]), float(x["x0"]), float(x["top"]), float(x["x1"]), float(x["bottom"]))
                     for x in raw if str(x["text"]).strip()]
            if len(words) >= MIN_TEXT_WORDS or not ocr:
                out.append(Page(no, w, h, words, "text" if words else "unread",
                                note="" if words else "no text layer (a scanned page)"))
                continue
            if ocr_done >= MAX_OCR_PAGES:
                out.append(Page(no, w, h, [], "skipped", note=f"over {MAX_OCR_PAGES} scanned pages"))
                continue
            ocr_done += 1
            progress.note(f"scanned page {no} of {count}")   # the loading bar's note only; nothing is logged
            read_page = _ocr_page(data, sha256, i, w, h)
            if read_page.how == "skipped":
                notes.append(f"page {no} has more than {MAX_WORDS:,} words and was not read")
            out.append(read_page)
    if count > limit and limit == MAX_PAGES:
        notes.append(f"the file has {count} pages; only the first {MAX_PAGES} were read")
    skipped = [p.no for p in out if p.how == "skipped" and "scanned" in p.note]
    if skipped:
        notes.append(f"{len(skipped)} scanned page(s) after the first {MAX_OCR_PAGES} were not read by OCR "
                     f"(pages {', '.join(map(str, skipped[:10]))})")
    return Doc(out, count, notes)


def _ocr_page(data: bytes, sha256: str, index: int, w: float, h: float) -> Page:
    """One scanned page: drawn as a picture, read by OCR (cached), boxes back in PDF points."""
    no = index + 1
    try:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(data)
        try:
            page = doc[index]
            dpi = fit_dpi(*page.get_size(), OCR_DPI, MAX_OCR_PIXELS)
            image = page.render(scale=dpi / 72).to_pil().convert("L")
        finally:
            doc.close()
        buf = io.BytesIO()
        image.save(buf, format="PNG", optimize=False)
        png = buf.getvalue()
    except Exception as exc:  # noqa: BLE001 - a page that cannot be drawn is a note, never a stop
        return Page(no, w, h, [], "unread", note=f"the page could not be drawn for OCR ({type(exc).__name__})")
    read_page = ocr_picture(png, no, w, h, image.width / w if w else OCR_DPI / 72)
    if read_page.how == "ocr" and dpi < OCR_DPI:
        read_page.note = f"a very large page, drawn at {dpi:.0f} dpi for OCR"
    return read_page


def picture_file(data: bytes, sha256: str | None = None, ext: str = ".png") -> Path:
    """A picture to be read by the OCR worker, kept in the OCR cache by its sha256 (the worker reads a file and
    checks its bytes against the sha256). Raises OSError when it cannot be saved."""
    from sakshya_trail import claims

    sha256 = sha256 or hashlib.sha256(data).hexdigest()
    folder = claims.CACHE_DIR / "pages"
    path = folder / f"{sha256}{ext}"
    folder.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        tmp = folder / f"{sha256}.{id(data)}.tmp"
        tmp.write_bytes(data)
        tmp.replace(path)
    return path


def ocr_picture(picture: bytes, no: int, w: float, h: float, scale: float, sha256: str | None = None,
                ext: str = ".png") -> Page:
    """One picture of a page read by OCR, as a page of words: the picture's pixels / scale give the page's units
    (PDF points for a drawn page; 1.0 keeps a photo's own pixels). The reading is cached by the picture's sha256."""
    from sakshya_trail import claims

    sha256 = sha256 or hashlib.sha256(picture).hexdigest()
    try:
        path = picture_file(picture, sha256, ext)
    except OSError as exc:
        return Page(no, w, h, [], "unread", note=f"the page picture could not be saved for OCR ({exc})")
    reading, _, _, engine_notes = claims.ocr_reading(path, picture, sha256)
    if reading is None:
        return Page(no, w, h, [], "unread", note="; ".join(engine_notes) or "no OCR engine on this computer")
    words = []
    for item in (reading.get("result") or {}).get("words") or []:
        try:
            x0, y0, x1, y1 = (float(v) / scale for v in item["bbox"])
            text = str(item["text"]).strip()
            conf = max(0.0, min(1.0, float(item.get("conf") or 0.0)))
        except (KeyError, TypeError, ValueError):
            continue
        if text:
            words += _segment_words(text, x0, y0, x1, y1, conf)
            if len(words) > MAX_WORDS:
                return Page(no, w, h, [], "skipped", note=f"more than {MAX_WORDS:,} words")
    return Page(no, w, h, words, "ocr", engine=reading.get("engine_model") or reading.get("engine"))


def fit_dpi(width_pt: float, height_pt: float, dpi: float, max_pixels: int) -> float:
    """The dpi to draw a page at: dpi, or less so that the picture has at most max_pixels (a huge page in a small
    file would otherwise need gigabytes of memory)."""
    square_inches = max(1.0, float(width_pt)) * max(1.0, float(height_pt)) / (72 * 72)
    return min(float(dpi), math.sqrt(max_pixels / square_inches))


def _segment_words(text: str, x0: float, top: float, x1: float, bottom: float, conf: float) -> list[Word]:
    """One OCR box as its words: each word gets the part of the box its characters take (an estimate: the box's
    width shared by character count), so a box that runs over two columns can still be cut at the columns."""
    per = (x1 - x0) / max(len(text), 1)
    return [Word(m.group(), x0 + m.start() * per, top, x0 + m.end() * per, bottom, conf)
            for m in re.finditer(r"\S+", text)]


# ---------------------------------------------------------------- lines and cells

def lines(page: Page) -> list[Line]:
    """Words grouped into printed lines (vertical centres within half a line height), left to right."""
    out: list[list[Word]] = []
    mids: list[float] = []
    sums: list[float] = []                   # each line's running sum of centres, for its mean centre
    heights: list[list[float]] = []          # each line's word heights, kept sorted, for its median height
    for w in sorted(page.words, key=lambda w: ((w.top + w.bottom) / 2, w.x0)):
        mid, h = (w.top + w.bottom) / 2, max(1.0, w.bottom - w.top)
        if out:
            hs = heights[-1]
            last_h = (hs[(len(hs) - 1) // 2] + hs[len(hs) // 2]) / 2
            if abs(mid - mids[-1]) <= 0.5 * max(h, last_h):
                out[-1].append(w)
                sums[-1] += mid
                mids[-1] = sums[-1] / len(out[-1])
                bisect.insort(hs, w.bottom - w.top)
                continue
        out.append([w])
        mids.append(mid)
        sums.append(mid)
        heights.append([w.bottom - w.top])
    return [Line(page.no, n, sorted(ws, key=lambda w: w.x0)) for n, ws in enumerate(out, 1)]


def cells(line: Line, names: frozenset[str] = frozenset(), split_names: bool = False) -> list[Cell]:
    """A line's runs of words, split where the gap is wider than a space; a run that is two or more of the given
    header names run together is cut into those names (split_names: also a run that is itself one name, such as
    "Debit Credit", when it is two names as well)."""
    limit = max(MIN_GAP, GAP_RATIO * line.height)
    runs: list[list[Word]] = []
    for w in line.words:
        if runs and w.x0 - runs[-1][-1].x1 <= limit:
            runs[-1].append(w)
        else:
            runs.append([w])
    out: list[Cell] = []
    for run in runs:
        out += _names_split(run, names, split_names) or [_cell(run)]
    return out


def _is_name(text: str, names: frozenset[str]) -> bool:
    """As read.find_header matches a header cell: its words, or its words without Dr/Cr."""
    words = norm_label(text)
    bare = " ".join(w for w in words.split() if w not in ("dr", "cr")) or words
    return bool(words) and (words in names or bare in names)


def _names_split(run: list[Word], names: frozenset[str], split_names: bool = False) -> list[Cell] | None:
    """Header names printed too close to split by their gap ("Transaction Date Cheque/Ref No", or one OCR box): the
    run cut into the fewest names that cover all its words, or None (a run that is one name, or not all names)."""
    if not names or len(run) < 2 or len(run) > NAME_RUN_MAX:
        return None
    if not split_names and _is_name(" ".join(w.text for w in run), names):
        return None
    n, longest = len(run), _longest(names)
    cuts: list[list[int] | None] = [None] * n + [[]]       # cuts[i]: the fewest names covering run[i:], as end indexes
    for i in range(n - 1, -1, -1):
        if not norm(run[i].text):
            continue                                       # a name does not start with "(INR)"
        for j in range(i + 1, min(n, i + longest) + 1):
            if split_names and i == 0 and j == n:
                continue                                   # the whole run as one name: what is being cut
            rest = cuts[j]
            if rest is not None and _is_name(" ".join(w.text for w in run[i:j]), names):
                if cuts[i] is None or 1 + len(rest) < len(cuts[i]):
                    cuts[i] = [j, *rest]
    if not cuts[0] or len(cuts[0]) < 2:
        return None
    starts = [0, *cuts[0][:-1]]
    return [_cell(run[a:b]) for a, b in zip(starts, cuts[0], strict=True)]


@functools.lru_cache(maxsize=8)
def _longest(names: frozenset[str]) -> int:
    """The most words a header name can take in a run: its own words, plus Dr/Cr and a stray mark."""
    return max((len(x.split()) for x in names), default=1) + 2


def _cell(run: list[Word]) -> Cell:
    return Cell(" ".join(w.text for w in run), run[0].x0, max(w.x1 for w in run), min(w.conf for w in run), run)


def all_lines(doc: Doc) -> list[Line]:
    return [ln for p in doc.pages for ln in lines(p)]


def line_rows(doc: Doc, names: frozenset[str] = frozenset()) -> list[tuple[int, list[str]]]:
    """Every printed line as (running line number, cell texts): what a header rule looks at."""
    return [(g, [c.text for c in cells(ln, names)]) for g, ln in enumerate(all_lines(doc), 1)]


def text(doc: Doc) -> str:
    return "\n".join(ln.text for ln in all_lines(doc))


def ack_no(doc: Doc) -> str | None:
    """The 14-digit NCRP acknowledgement number printed on the first pages ("Acknowledgement Number: ...")."""
    found = ack_found(doc)
    return found[0] if found else None


def ack_found(doc: Doc) -> tuple[str, Place] | None:
    """The acknowledgement number and the place of its line (page, line, box, and OCR's confidence on a scan)."""
    ocr_pages = {p.no for p in doc.pages if p.how == "ocr"}
    for ln in all_lines(_first(doc, 2)):
        m = _ACK.search(ln.text)
        if m:
            place = place_of(ln)
            place.ocr = ln.page in ocr_pages
            return m.group(1), place
    return None


def place_of(line: Line) -> Place:
    return Place(line.page, line.no, line.no, (min(w.x0 for w in line.words), line.top,
                                               max(w.x1 for w in line.words), line.bottom),
                 min(w.conf for w in line.words), False)


# ---------------------------------------------------------------- tables

def table(doc: Doc, find_header, *, date_role: str, value_roles: tuple[str, ...], parse_date,
          names: frozenset[str] = frozenset()):
    """(rows, places, header | None). rows: (row number, cells) as a table reader takes them: the lines
    above the header split at their colons, the header's own cells, then each line below cut into the header's
    columns. find_header(rows) -> header = (row number, role -> column, column -> printed) | None (read's rules).
    names: the header names find_header knows, to cut header names printed too close together."""
    found_lines = all_lines(doc)
    ocr_pages = {p.no for p in doc.pages if p.how == "ocr"}
    split = [cells(ln, names) for ln in found_lines]
    header = find_header([(g, [c.text for c in cs]) for g, cs in enumerate(split, 1)])
    if header is None and names:            # names printed so close they read as one ("Debit Credit"): cut, try again
        again = [cells(ln, names, split_names=True) for ln in found_lines]
        header = find_header([(g, [c.text for c in cs]) for g, cs in enumerate(again, 1)])
        if header is not None:
            split = again
    places: dict[int, Place] = {}
    for g, ln in enumerate(found_lines, 1):
        places[g] = place_of(ln)
        places[g].ocr = ln.page in ocr_pages
    if header is None:
        return [(g, [c.text for c in cs]) for g, cs in enumerate(split, 1)], places, None
    head_no, roles, _ = header
    head_cells = split[head_no - 1]
    head_words = [norm(c.text) for c in head_cells]
    edges = _edges(head_cells)
    details: set[int] = set()        # "Label : value" lines just above a repeated header: the next account's details
    for i in range(head_no, len(split)):
        if [norm(c.text) for c in split[i]] == head_words:
            k = i - 1
            while k >= head_no and split[k] and _DETAIL.match(split[k][0].text):
                details.add(k)
                k -= 1
    rows: list[tuple[int, list]] = []
    for g in range(1, head_no):
        rows += [(g, group) for group in _label_groups(split[g - 1])]
    rows.append((head_no, [c.text for c in head_cells]))
    width = len(head_cells)
    value_cols = [roles[r] for r in value_roles if r in roles]
    date_col = roles.get(date_role)
    balance_col, text_col = roles.get("balance"), roles.get("narration", roles.get("ref", 0))
    keep_apart = {*value_cols, roles.get("time")}           # never filled by moving a date's time
    open_row: tuple[int, list, Line] | None = None              # the last row that may take a continuation
    for g in range(head_no + 1, len(found_lines) + 1):
        ln, cs = found_lines[g - 1], split[g - 1]
        if [norm(c.text) for c in cs] == head_words:            # the header again: a new page, or a new account
            edges = _edges(cs)
            open_row = None
            rows.append((g, [c.text for c in cs]))              # kept: a second account's section needs its header
            continue
        if _PAGE_LINE.match(ln.text):
            continue
        balance = _BALANCE_LINE.match(ln.text)
        if balance and balance_col is not None:
            row = [None] * width
            row[text_col] = balance.group(1)
            row[balance_col] = balance.group(2)
            rows.append((g, row))
            open_row = None
            continue
        if g - 1 in details:                                    # split at its colons, as above the first header
            rows += [(g, group) for group in _label_groups(cs)]
            open_row = None
            continue
        row = [None] * width
        cut_from_date = False                                   # a run cut at the date column's edge
        for c in cs:
            pieces = _assign(edges, c)
            cut_from_date |= date_col is not None and {date_col, date_col + 1} <= {col for col, _ in pieces}
            for col, value in pieces:
                row[col] = value if row[col] is None else f"{row[col]} {value}"
        if date_col is not None and date_col + 1 < width and date_col + 1 not in keep_apart:
            _date_back(row, date_col, parse_date,
                       pushed=cut_from_date or date_col + 1 != roles.get("narration"))
        date_text = row[date_col] if date_col is not None else None
        starts = bool(date_text) and parse_date(date_text) is not None
        if (open_row is not None and not starts and not any(row[c] for c in value_cols)
                and ln.page == open_row[2].page
                and ln.top - places[open_row[0]].box[3] <= max(MIN_GAP, 0.9 * ln.height)
                and (not date_text or _TIME_ONLY.match(date_text))
                and not any(w in f" {norm(ln.text)} " for w in (f" {x} " for x in _NO_MERGE))):
            target = open_row[1]
            for i, value in enumerate(row):
                if value:
                    target[i] = value if not target[i] else _join(target[i], value)
            places[open_row[0]].grow(ln)
            continue
        rows.append((g, row))
        open_row = (g, row, ln) if starts else None
    return rows, places, header


_DATE_TIME = re.compile(r"^\s*(\d{1,2}[/.-](?:\d{1,2}|[A-Za-z]{3})[/.-]\d{2,4})"
                        r"(?:[ T]*(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp]\.?[Mm]\.?)?))?\s*(.*?)\s*$")
_TIME_START = re.compile(r"^\s*\d{1,2}:\d{2}")
_TIME_WORD = re.compile(r"^\s*\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp]\.?[Mm]\.?)?(?:\s|$)")   # a time, then a space


def _date_back(row: list, date_col: int, parse_date, pushed: bool = True) -> None:
    """A scanned line can glue a date's time to the next column ("14/11/2026" | "10:40435100000003") or leave the
    date, its time and the next value in one ("14/11/202611:30435100000005"): the date and its time go back to the
    date column, the rest to the next column. A date that reads as it is, with no time starting the next column,
    stays. pushed: a time that starts the next column as a word of its own ("10:40 435100000003") also goes back;
    False when the next column is a narration whose own run of words starts with a time ("10:05 ATM WDL")."""
    here, there = row[date_col] or "", row[date_col + 1] or ""
    if not here or (parse_date(here) is not None and not _TIME_START.match(there)):
        return
    if not pushed and parse_date(here) is not None and _TIME_WORD.match(there):
        return
    m = _DATE_TIME.match(f"{here} {there}")
    when = m and (f"{m.group(1)} {m.group(2)}" if m.group(2) else m.group(1))     # "14/11/202611:30": a space back
    if when and parse_date(when) is not None:
        row[date_col], row[date_col + 1] = when, m.group(3) or None


def _edges(head: list[Cell]) -> list[float]:
    """Column boundaries: half-way between one header cell's end and the next one's start."""
    return [(a.x1 + b.x0) / 2 for a, b in zip(head, head[1:], strict=False)]


def _column(edges: list[float], x: float) -> int:
    return sum(x >= e for e in edges)


def _assign(edges: list[float], cell: Cell) -> list[tuple[int, str]]:
    """A run of words goes to the column it mostly lies in (a date and time wider than its header stays one
    value); a run spread over two columns (columns printed too close), or with a word wholly inside another column
    ("12,000.00" and a "5" printed just past the edge), is cut word by word, by each word's centre."""
    bounds = [-math.inf, *edges, math.inf]
    span = max(cell.x1 - cell.x0, 0.01)
    overlap = [max(0.0, min(cell.x1, hi) - max(cell.x0, lo)) for lo, hi in zip(bounds, bounds[1:], strict=False)]
    best = max(range(len(overlap)), key=overlap.__getitem__)
    stray = any(lo <= w.x0 and w.x1 <= hi for i, (lo, hi) in enumerate(zip(bounds, bounds[1:], strict=False))
                if i != best for w in cell.words)              # a word wholly inside another column: a value of its own
    if len(cell.words) < 2 or (overlap[best] >= 0.8 * span and not stray):
        return [(best if overlap[best] > 0 else _column(edges, (cell.x0 + cell.x1) / 2), cell.text)]
    out: list[tuple[int, str]] = []
    for w in cell.words:
        col = _column(edges, (w.x0 + w.x1) / 2)
        if out and out[-1][0] == col:
            out[-1] = (col, f"{out[-1][1]} {w.text}")
        else:
            out.append((col, w.text))
    return out


def _join(before: str, more: str) -> str:
    """A wrapped value: no space after a separator ("UPI/CR/4351/" + "999.../AXIS"), else one space."""
    return before + more if before.endswith(("/", "-", "_", "|")) else f"{before} {more}"


def _label_groups(cs: list[Cell]) -> list[list[str]]:
    """A line above the table as label/value groups: "Account No : 1234   Period : 1-11 to 30-11" is two."""
    groups: list[list[str]] = []
    for c in cs:
        t = c.text.strip()
        if not t.strip(":-. "):
            continue                                            # a lone colon between label and value
        if ":" in t and groups and any(":" in x for x in groups[-1]):
            groups.append([t])
        elif groups:
            groups[-1].append(t)
        else:
            groups.append([t])
    return groups or [[]]


def page_count(path: Path) -> int | None:
    """How many pages the PDF has (the source viewer's page buttons); None when it cannot be opened."""
    try:
        with _open(Path(path).read_bytes()) as pdf:
            return len(pdf.pages)
    except Exception:  # noqa: BLE001 - shown only
        return None
