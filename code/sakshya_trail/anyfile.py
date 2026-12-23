"""Any readable file of a case, in the two shapes the readers take (uv, 23 Dec): rows of a table, or printed lines of
positioned words. The category the file was sorted into (statement, complaint, trail report, screenshot) decides how
it is read; the file's type only decides how its text and tables are taken out.

    anyfile.sheets(data, suffix) -> [tables.Sheet] | None   rows: a table file's sheets, or a document's lines and
                                                            table rows in one sheet; None for a PDF or a picture
    anyfile.doc(data, suffix, sha256) -> pdfread.Doc         printed lines of positioned words: a PDF (pdfread), a
                                                            picture read by OCR, any other file laid out as text
    anyfile.real_suffix(data, suffix) -> str                what the bytes are (a bank's "statement.xls" that is a
                                                            web page, an XLSX named .xls, a PDF without its name)
    anyfile.picture_png(data) -> bytes                      a picture the OCR worker does not open itself (an
                                                            iPhone HEIC photo) as an upright PNG
    anyfile.page_pictures(data, limit) -> [(page, png, dpi)]   pages of a PDF drawn as pictures (a screenshot PDF)

Sheets: CSV, TSV, XLSX, XLSM, XLS, ODS through tables.load_bytes (cells keep their types). A Word (DOCX, ODT), web
(HTML), RTF or text file becomes one sheet: each line of text a row (split at tabs, or "Label : value" into two
cells), each table row a row of its cells, numbered from the top of the document (the row of a source). A text file
whose lines are split by tabs, bars, semicolons or commas has those lines split into cells. Web pages: the innermost
tables are the data tables; an outer table used for layout gives its cells as tab-split lines.

Doc: a PDF as pdfread reads it (text layer, else OCR). A picture (PNG, JPEG, WebP, BMP, GIF, TIFF, HEIC/HEIF) is
read by the same OCR path as a scanned PDF page (pdfread.ocr_picture: PaddleOCR, then Tesseract, cached by sha256),
each word with its box in the picture's own pixels and its confidence; a picture the worker opens itself is read
as it is (its OCR reading is the one a screenshot of the same bytes gets), any other (HEIC, a picture over the
pixel limit, the pages of a multi-page TIFF) is made an upright PNG first. Any other file is laid out as fixed-width
text, CHAR_W points a character and LINE_H points a line, PAGE_LINES lines to a page, so pdfread's lines, cells and
tables work on it unchanged: a text file keeps its own lines and spacing (a tab is four spaces; its delimited table,
if any, is read from the sheet), a table is laid out in columns wide enough that each value lies under its header.
Words of a text layout have confidence 1.0.

Limits: tables.MAX_BYTES a file (TooLarge), tables.MAX_UNPACKED and tables.MAX_XML for a zipped document, pdfread's
MAX_PAGES and MAX_WORDS a page, pdfread.MAX_OCR_PAGES frames of a picture, claims.MAX_PIXELS a picture (larger is a
page not read, with the reason), pdfread.MAX_OCR_PIXELS a picture given to OCR (larger is scaled down for it, its
boxes scaled back). A PDF locked with a password raises pdfread.Locked, as pdfread.load does.
"""

from __future__ import annotations

import csv
import functools
import hashlib
import io
import math
import re
import warnings
import zipfile
from datetime import date, datetime

from sakshya_trail import formats, pdfread, tables

CHAR_W, LINE_H, WORD_H = 6.0, 12.0, 10.0       # a text layout: one space is a gap of CHAR_W, two split a cell
PAGE_LINES = 200                               # lines of a text layout on one page
MAX_SCREEN_PAGES = 10                          # pages of a PDF read as screenshots
NATIVE = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"})   # the OCR worker opens these
PICTURE_FORMATS = ("PNG", "JPEG", "WEBP", "BMP", "GIF", "TIFF", "HEIF")     # the only openers tried (no EPS, no PDF)
_LABEL = re.compile(r"^\s*([^:\d\s][^:]{1,40}?)\s*:\s*(.*?)\s*$")         # "Account Number : 9992..." -> 2 cells
_WIDE_GAP = re.compile(r"\S {3,}\S")
_PLACE = "\ue000"                                                          # marks where a web page's table was


class Unreadable(ValueError):
    """The file's type is not one a case reads (formats.READABLE); the message says why, in plain words."""


# ---------------------------------------------------------------- what the bytes are

def real_suffix(data: bytes, suffix: str) -> str:
    """The type the bytes are, when the name says another readable type: a web page or tab-separated text saved as
    .xls, an XLSX named .xls, a PDF or a picture under another name. A name the bytes agree with is kept."""
    s = suffix.lower()
    head = data[:16]
    if data[:1024].lstrip().startswith(b"%PDF-"):
        return ".pdf"
    if head.startswith(b"PK"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = set(z.namelist())
                kind = z.read("mimetype")[:120] if "mimetype" in names else b""
        except (zipfile.BadZipFile, KeyError, OSError):
            return s
        if "word/document.xml" in names:
            return ".docx"
        if "xl/workbook.xml" in names:
            return s if s in (".xlsx", ".xlsm") else ".xlsx"
        if b"opendocument.spreadsheet" in kind:
            return ".ods"
        if b"opendocument.text" in kind:
            return ".odt"
        return s
    if data.startswith(tables.OLE):
        return ".xls" if s in formats.SHEETS else s
    picture = _picture_suffix(head)
    if picture:
        return s if s in formats.IMAGES else picture
    start = data[:4096].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if start.startswith(b"{\\rtf"):
        return ".rtf"
    if start.startswith((b"<!doctype html", b"<html", b"<table")) or (start.startswith(b"<?xml") and b"<html" in start):
        return s if s in (".html", ".htm") else ".html"
    return s


def _picture_suffix(head: bytes) -> str | None:
    if head.startswith(b"\x89PNG"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return ".tif"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return ".webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1", b"heim", b"heis"):
        return ".heic"
    if head.startswith(b"BM"):
        return ".bmp"
    return None


def _check_size(data: bytes) -> None:
    if len(data) > tables.MAX_BYTES:
        raise tables.TooLarge(f"the file is {len(data) / 1024 / 1024:,.0f} MB, too large to read "
                              f"(limit {tables.MAX_BYTES // 1024 // 1024} MB)")


def _readable(suffix: str) -> None:
    if suffix not in formats.READABLE:
        raise Unreadable(formats.refusal(f"x{suffix}") or f"a {suffix} file is not read here")


# ---------------------------------------------------------------- rows

def sheets(data: bytes, suffix: str) -> list[tables.Sheet] | None:
    """The file's rows (see the module notes); None for a PDF or a picture, which have printed lines only."""
    _check_size(data)
    suffix = real_suffix(data, suffix)
    _readable(suffix)
    fam = formats.family(f"x{suffix}")
    if fam == "sheet":
        return tables.load_bytes(data, suffix)
    if fam == "text":
        return [(None, _rows_of(_blocks(data, suffix)))]
    return None


def _rows_of(blocks: list) -> list[tables.Row]:
    rows: list[tables.Row] = []
    n = cells = 0
    for block in blocks:
        for cells_of in ([_text_row(block)] if isinstance(block, str) else block):
            n += 1
            cells += max(1, len(cells_of))
            if cells > tables.MAX_CELLS:
                raise tables.TooLarge(f"the file has more than {tables.MAX_CELLS:,} cells, too large to read")
            rows.append((n, [tables._clean(c) for c in cells_of]))
    return rows


def _text_row(line: str) -> list:
    """A line of a document as cells: split at tabs, else at gaps of three spaces or more, else "Label : value"
    into its label and value, else the line as one cell."""
    if "\t" in line:
        cells = [c.strip() or None for c in line.split("\t")]
    elif _WIDE_GAP.search(line):
        cells = [c.strip() for c in re.split(r" {3,}", line.strip())]
    else:
        m = _LABEL.match(line)
        cells = [m.group(1), m.group(2) or None] if m else [line.strip()]
    while cells and cells[-1] is None:
        cells.pop()
    return cells


# ---------------------------------------------------------------- documents as blocks (a line of text, or a table)

def _blocks(data: bytes, suffix: str) -> list:
    """[str | [[cell, ...], ...]]: the document's lines of text and tables, top to bottom."""
    if suffix == ".docx":
        return _docx_blocks(data)
    if suffix == ".odt":
        return _odt_blocks(data)
    if suffix in (".html", ".htm"):
        return _html_blocks(data)
    if suffix == ".rtf":
        return _rtf_blocks(data)
    return _txt_blocks(data)


def _zip_limits(data: bytes, main: str) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > tables.MAX_UNPACKED:
            raise tables.TooLarge(f"the file unpacks to more than {tables.MAX_UNPACKED // 1024 // 1024} MB, too "
                                  "large to read")
        if z.getinfo(main).file_size > tables.MAX_XML:
            raise tables.TooLarge("its text is more than "
                                  f"{tables.MAX_XML // 1024 // 1024} MB of XML, too large to read")


def _docx_blocks(data: bytes) -> list:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    _zip_limits(data, "word/document.xml")
    d = docx.Document(io.BytesIO(data))
    out: list = []
    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            out += Paragraph(child, d).text.split("\n")
        elif tag == "tbl":
            rows = []
            for row in Table(child, d).rows:
                cells, prev = [], None
                for cell in row.cells:                    # a merged cell comes once per grid column it covers
                    cells.append(None if cell._tc is prev else " ".join(cell.text.split()) or None)
                    prev = cell._tc
                rows.append(cells)
            out.append(rows)
    return out


def _odt_blocks(data: bytes) -> list:
    root = tables.odf_content(data)
    t, x = (f"{{{tables.ODF[k]}}}" for k in ("table", "text"))
    out: list = []

    def walk(el) -> None:
        for child in el:
            if child.tag == t + "table":
                out.append([cells for _, cells in tables.odf_rows(child)])
            elif child.tag in (x + "p", x + "h"):
                out.extend(tables.odf_text(child).split("\n"))
            else:
                walk(child)                              # lists, sections, frames: their paragraphs in order

    body = root.find(f"{{{tables.ODF['office']}}}body")
    walk(body if body is not None else root)
    return out


def _html_blocks(data: bytes) -> list:
    from bs4 import BeautifulSoup, NavigableString

    soup = BeautifulSoup(tables._decode(data), "html.parser")
    for junk in soup(["script", "style", "noscript", "template"]):
        junk.decompose()
    for s in soup.find_all(string=True):              # the page's own line breaks are only spaces
        if type(s) is NavigableString and s.parent is not None and s.parent.name != "pre":
            s.replace_with(re.sub(r"\s+", " ", str(s)))
    found: list = []
    for table in [t for t in soup.find_all("table") if not t.find("table")]:   # the innermost tables hold the data
        rows = []
        for tr in table.find_all("tr"):
            cells: list = []
            for td in tr.find_all(["td", "th"]):
                cells.append(td.get_text(" ", strip=True) or None)
                try:
                    span = max(1, min(50, int(td.get("colspan", 1))))
                except (TypeError, ValueError):
                    span = 1
                cells += [None] * (span - 1)
            rows.append(cells)
        table.replace_with(soup.new_string(f"\n{_PLACE}{len(found)}{_PLACE}\n"))
        found.append(rows)
    for br in soup.find_all("br"):
        br.replace_with(soup.new_string("\n"))
    for tag in soup.find_all(["td", "th"]):           # an outer layout table: its cells on one line, tab-split
        tag.insert_after(soup.new_string("\t"))
    for tag in soup.find_all(["p", "div", "li", "tr", "table", "h1", "h2", "h3", "h4", "h5", "h6", "section",
                              "article", "header", "footer", "pre", "blockquote", "dt", "dd", "caption", "title",
                              "address", "form", "ul", "ol", "dl", "hr"]):
        tag.insert_after(soup.new_string("\n"))
    out: list = []
    for line in soup.get_text().split("\n"):
        m = re.fullmatch(rf"\s*{_PLACE}(\d+){_PLACE}\s*", line)
        if m:
            out.append(found[int(m.group(1))])
            continue
        line = line.replace("\xa0", " ").strip(" ").rstrip("\t")
        if line.strip("\t "):
            out.append(line)
    return out


def _rtf_blocks(data: bytes) -> list:
    """RTF as text (striprtf); a table row comes out as its cells split by bars ("a|b|c|")."""
    from striprtf.striprtf import rtf_to_text

    text = rtf_to_text(data.decode("latin-1"), errors="ignore")
    out: list = []
    for line in text.splitlines():
        if line.count("|") >= 2:
            cells = [c.strip() or None for c in line.split("|")]
            if cells and cells[-1] is None:
                cells.pop()
            if out and isinstance(out[-1], list):
                out[-1].append(cells)
            else:
                out.append([cells])
        else:
            out.append(line)
    return out


_DIGIT_COMMA = re.compile(r"(?<=\d),(?=\d)")             # 1,23,456.78: a comma inside a number splits nothing


def table_sep(lines: list[str]) -> str | None:
    """The separator of a text file's table lines (tab, bar, semicolon, comma): the one that splits the most lines
    into three or more values, at least two lines; None for a text without one (a fixed-width layout). Commas
    inside numbers (1,23,456.78) are not counted."""
    lines = [ln for ln in lines[:500] if ln.strip()]
    counts = {d: sum((_DIGIT_COMMA.sub("", ln) if d == "," else ln).count(d) >= 2 for ln in lines)
              for d in ("\t", "|", ";", ",")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] >= 2 else None


def _txt_blocks(data: bytes) -> list:
    lines = tables._decode(data).splitlines()
    sep = table_sep(lines)
    out: list = []
    for line in lines:
        if sep and sep in line:
            cells = [c.strip() or None for c in next(csv.reader([line], delimiter=sep), [])]
            while cells and cells[-1] is None:
                cells.pop()
            if sep == "|" and cells and cells[0] is None:
                cells.pop(0)                              # "| a | b |": the bar that opens the line
            if out and isinstance(out[-1], list):
                out[-1].append(cells)
            else:
                out.append([cells])
        else:
            out.append(line)
    return out


# ---------------------------------------------------------------- printed lines

def doc(data: bytes, suffix: str, sha256: str | None = None, *, pages: int | None = None,
        ocr: bool = True) -> pdfread.Doc:
    """The file as printed lines of positioned words (see the module notes). pages: only the first n (sorting);
    ocr: read pictures and scanned pages by OCR. Raises tables.TooLarge, pdfread.Locked, Unreadable."""
    _check_size(data)
    suffix = real_suffix(data, suffix)
    _readable(suffix)
    fam = formats.family(f"x{suffix}")
    sha256 = sha256 or hashlib.sha256(data).hexdigest()
    if fam == "pdf":
        return pdfread.load(data, sha256, pages=pages, ocr=ocr)
    if fam == "image":
        return _picture_doc(data, suffix, sha256, pages, ocr)
    if suffix == ".txt":
        lines = tables._decode(data).replace("\t", "    ").splitlines()   # a text keeps its own spacing
    elif fam == "sheet":
        lines = []
        for name, rows in tables.load_bytes(data, suffix):
            if lines:
                lines += ["", f"Sheet : {name}" if name else ""]
            lines += _laid_out([cells for _, cells in rows])
    else:
        lines = []
        for block in _blocks(data, suffix):
            lines += [block] if isinstance(block, str) else _laid_out(block)
    return text_doc(lines, pages)


def _shown(value) -> str:
    """A cell as printed text: dates day first, as Indian banks print them (read.parse_ts reads them back)."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d-%m-%Y %H:%M:%S" if value.second else "%d-%m-%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d-%m-%Y")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return " ".join(str(value).split())


def _laid_out(rows: list[list]) -> list[str]:
    """A table as fixed-width lines: each column starts past the half-way point between its widest value's end
    and the next column, so every value lies under its own header however short the header is."""
    shown = [[_shown(c) for c in cells] for cells in rows]
    ncols = max((len(r) for r in shown), default=0)
    widths = [max((len(r[j]) for r in shown if j < len(r)), default=0) for j in range(ncols)]
    starts, x = [], 0
    for w in widths:
        starts.append(x)
        x += 2 * w + 3 if w else 0
    out = []
    for r in shown:
        line = ""
        for j, text in enumerate(r):
            if text:
                line = line.ljust(starts[j]) + text
        out.append(line)
    return out


def text_doc(lines: list[str], pages: int | None = None) -> pdfread.Doc:
    """Lines of text as pages of positioned words: CHAR_W a character, LINE_H a line, PAGE_LINES lines a page."""
    chunks = [lines[i:i + PAGE_LINES] for i in range(0, len(lines), PAGE_LINES)] or [[]]
    limit = min(pages or pdfread.MAX_PAGES, pdfread.MAX_PAGES)
    out: list[pdfread.Page] = []
    notes: list[str] = []
    for k, chunk in enumerate(chunks[:limit], 1):
        words = [pdfread.Word(m.group(), m.start() * CHAR_W, i * LINE_H, m.end() * CHAR_W, i * LINE_H + WORD_H)
                 for i, line in enumerate(chunk) for m in re.finditer(r"\S+", line)]
        width = max(1.0, max((len(ln) for ln in chunk), default=0) * CHAR_W)
        height = max(1.0, len(chunk) * LINE_H)
        if len(words) > pdfread.MAX_WORDS:
            out.append(pdfread.Page(k, width, height, [], "skipped", note=f"more than {pdfread.MAX_WORDS:,} words"))
            notes.append(f"page {k} has more than {pdfread.MAX_WORDS:,} words and was not read")
            continue
        out.append(pdfread.Page(k, width, height, words, "text" if words else "unread",
                                note="" if words else "no text in the file"))
    if len(chunks) > limit and limit == pdfread.MAX_PAGES:
        notes.append(f"the file has {len(chunks)} pages of {PAGE_LINES} lines; only the first "
                     f"{pdfread.MAX_PAGES} were read")
    return pdfread.Doc(out, len(chunks), notes, origin="text")


# ---------------------------------------------------------------- pictures

@functools.cache
def heif_ready() -> bool:
    """pillow-heif registered with Pillow (iPhone HEIC/HEIF photos); False when the library is missing."""
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
        return True
    except Exception:  # noqa: BLE001 - without it a HEIC photo is a picture that cannot be opened, said so
        return False


def _open(data: bytes):
    from PIL import Image

    heif_ready()
    return Image.open(io.BytesIO(data), formats=PICTURE_FORMATS)


def _upright_size(im) -> tuple[int, int]:
    """The picture's size as shown (EXIF orientation 5-8 turns it a quarter)."""
    try:
        turned = im.getexif().get(0x0112) in (5, 6, 7, 8)
    except Exception:  # noqa: BLE001 - a picture without readable EXIF is shown as stored
        turned = False
    w, h = im.size
    return (h, w) if turned else (w, h)


def _png(im, max_pixels: int = pdfread.MAX_OCR_PIXELS) -> tuple[bytes, float]:
    """One frame as an upright PNG within max_pixels: (png bytes, scale of the PNG to the upright picture)."""
    from PIL import ImageOps

    frame = ImageOps.exif_transpose(im)
    frame = frame.convert("RGB") if frame.mode not in ("RGB", "L") else frame
    scale = min(1.0, math.sqrt(max_pixels / max(1, frame.width * frame.height)))
    if scale < 1.0:
        frame = frame.resize((max(1, round(frame.width * scale)), max(1, round(frame.height * scale))))
        scale = frame.width / max(1, _upright_size(im)[0])
    buf = io.BytesIO()
    frame.save(buf, format="PNG", optimize=False)
    return buf.getvalue(), scale


def picture_png(data: bytes) -> bytes:
    """The picture's first frame as an upright PNG (for a picture the OCR worker does not open, such as HEIC)."""
    with _open(data) as im:
        return _png(im, max_pixels=10 ** 12)[0]


def _picture_doc(data: bytes, suffix: str, sha256: str, pages: int | None, ocr: bool) -> pdfread.Doc:
    from PIL import Image

    from sakshya_trail import claims

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            im = _open(data)
    except Exception as exc:  # noqa: BLE001 - a picture that cannot be opened is a page not read, with the reason
        why = ("a HEIC/HEIF photo, and pillow-heif is not installed" if suffix in (".heic", ".heif")
               and not heif_ready() else f"it is damaged or not the picture its name says ({type(exc).__name__})")
        return pdfread.Doc([pdfread.Page(1, 1.0, 1.0, [], "unread", note=f"the picture cannot be opened: {why}")],
                           1, [], origin="picture")
    with im:
        w, h = _upright_size(im)
        if w * h > claims.MAX_PIXELS:
            note = f"the picture is {w:,} x {h:,} pixels, over the {claims.MAX_PIXELS:,}-pixel limit"
            return pdfread.Doc([pdfread.Page(1, w, h, [], "skipped", note=note)], 1, [note], origin="picture")
        frames = getattr(im, "n_frames", 1) if im.format == "TIFF" else 1     # a multi-page scan: a page each
        limit = min(frames, pages or frames, pdfread.MAX_OCR_PAGES)
        out: list[pdfread.Page] = []
        notes = [] if frames <= pdfread.MAX_OCR_PAGES else [
            f"the picture has {frames} pages; only the first {pdfread.MAX_OCR_PAGES} were read by OCR"]
        if getattr(im, "is_animated", False) and im.format != "TIFF":
            notes.append("the picture has more than one frame; the first is read")
        for i in range(limit):
            im.seek(i)
            pw, ph = _upright_size(im)
            if not ocr:
                out.append(pdfread.Page(i + 1, pw, ph, [], "skipped", note="a picture: read by OCR when read"))
                continue
            if frames == 1 and suffix in NATIVE and pw * ph <= pdfread.MAX_OCR_PIXELS:
                out.append(pdfread.ocr_picture(data, i + 1, pw, ph, 1.0, sha256, ext=suffix))
                continue
            png, scale = _png(im)
            out.append(pdfread.ocr_picture(png, i + 1, pw, ph, scale))
    return pdfread.Doc(out, frames, notes, origin="picture")


def page_pictures(data: bytes, limit: int = MAX_SCREEN_PAGES) -> tuple[list[tuple[int, bytes, float]], int]:
    """([(page number, PNG, dpi)], page count): the first pages of a PDF drawn as pictures, at pdfread.OCR_DPI or
    less (pdfread.MAX_OCR_PIXELS). Raises pdfread.Locked for a PDF that needs a password."""
    import pypdfium2 as pdfium

    pdfread.load(data, pages=1, ocr=False)                # a locked or damaged PDF says so here, as for any PDF
    pdf = pdfium.PdfDocument(data)
    try:
        count = len(pdf)
        out = []
        for i in range(min(count, limit)):
            page = pdf[i]
            dpi = pdfread.fit_dpi(*page.get_size(), pdfread.OCR_DPI, pdfread.MAX_OCR_PIXELS)
            image = page.render(scale=dpi / 72).to_pil().convert("RGB")
            buf = io.BytesIO()
            image.save(buf, format="PNG", optimize=False)
            out.append((i + 1, buf.getvalue(), dpi))
        return out, count
    finally:
        pdf.close()


if __name__ == "__main__":
    import sys

    from sakshya_trail.read import is_statement

    csv_text = (b"Account Number,999200000602\nTxn Date,Narration,Debit,Credit,Balance\n"
                b"08-12-2026 18:22:00,UPI/CR/634218000888/x@okicici/ICICI,,1500.00,2300.00\n")
    html = (b"<html><body><p>Account Number : 999200000602</p><table><tr><th>Txn Date</th><th>Narration</th>"
            b"<th>Debit</th><th>Credit</th><th>Balance</th></tr><tr><td>08-12-2026 18:22:00</td>"
            b"<td>UPI/CR/634218000888/x@okicici/ICICI</td><td></td><td>1500.00</td><td>2300.00</td></tr>"
            b"</table></body></html>")
    assert real_suffix(html, ".xls") == ".html" and real_suffix(b"%PDF-1.4", ".txt") == ".pdf"
    for name, data, suffix in (("csv", csv_text, ".csv"), ("html", html, ".html"),
                               ("tab text", csv_text.replace(b",", b"\t"), ".txt")):
        got = sheets(data, suffix)
        assert got and is_statement(got), (name, got)
        d = doc(data, suffix)
        assert d.origin == "text" and any(p.words for p in d.pages), name
    print("anyfile: ok,", len(formats.READABLE), "readable types;", "HEIC", "ready" if heif_ready() else "NOT ready",
          file=sys.stdout)
