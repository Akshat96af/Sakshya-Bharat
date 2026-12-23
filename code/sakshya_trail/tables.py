"""Rows of a table file (CSV, TSV, XLSX, XLSM, old Excel XLS, OpenDocument ODS), numbered as a person sees them when
opening the file (first row = 1).

Cells keep their type (text, number, date, date-time) so each reader decides how to parse them; empty cells are
None. Used by sort (file kind by structure) and read (column mapping). A CSV whose values are split by semicolons,
tabs or bars instead of commas is read with that separator (only when commas split no line). An XLS that is really
an XLSX, or a tab-separated text saved under the .xls name (some banks' "Excel" downloads), is read as what it is.
XLS cells keep their shown format as XLSX cells do (xlrd, formatting_info): a date without a time part is a date, a
number shown with leading zeros keeps them. ODS is read from its content.xml (zipfile and the standard XML parser):
repeated rows and cells are expanded only up to the last value.

Limits (a damaged or hostile file must not hang the tool): a table file is at most MAX_BYTES; a sheet is at
most MAX_CELLS cells counted over its used range (one stray cell far down and to the right makes a huge
range), and an XLSX may not unpack to more than MAX_UNPACKED bytes. A file over a limit raises TooLarge,
which the caller turns into a check naming the file.
"""

import csv
import io
import re
import zipfile
from datetime import date, datetime, time
from pathlib import Path
from xml.etree import ElementTree

from openpyxl import load_workbook

from sakshya_trail import formats

TABLE_SUFFIXES = formats.SHEETS                 # csv tsv xlsx xlsm xls ods: one list for every stage
MAX_BYTES = 50 * 1024 * 1024
MAX_CELLS = 2_000_000
MAX_UNPACKED = 512 * 1024 * 1024
MAX_XML = 64 * 1024 * 1024                      # one XML part of an ODS/ODT/DOCX, unpacked
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"     # the header of an old Office file (XLS, DOC, MSG)

Row = tuple[int, list]                      # (row number in the file, cells)
Sheet = tuple[str | None, list[Row]]        # (sheet name, or None for CSV; rows)


class TooLarge(ValueError):
    """The file is over a reading limit; the message says which one, in plain words."""


def load(path: Path) -> list[Sheet]:
    """Every sheet of the file; [] for a file that is not a table."""
    path = Path(path)
    if path.suffix.lower() not in TABLE_SUFFIXES:
        return []
    if path.stat().st_size > MAX_BYTES:
        raise TooLarge(f"the file is {path.stat().st_size / 1024 / 1024:,.0f} MB, too large to read "
                       f"(limit {MAX_BYTES // 1024 // 1024} MB)")
    return load_bytes(path.read_bytes(), path.suffix)


def load_bytes(data: bytes, suffix: str) -> list[Sheet]:
    """The same, from bytes already read (and hashed) by the caller: what is parsed is what was checked."""
    suffix = suffix.lower()
    if suffix not in TABLE_SUFFIXES:
        return []
    if len(data) > MAX_BYTES:
        raise TooLarge(f"the file is {len(data) / 1024 / 1024:,.0f} MB, too large to read "
                       f"(limit {MAX_BYTES // 1024 // 1024} MB)")
    if suffix == ".xls" and data[:2] == b"PK":
        suffix = ".xlsx"                              # an XLSX saved under the old name
    elif suffix == ".xls" and not data.startswith(OLE):
        return [(None, _csv_rows(data, None, prefer="\t"))]   # a bank's tab-separated text named .xls
    if suffix in (".csv", ".tsv"):
        return [(None, _csv_rows(data, "\t" if suffix == ".tsv" else None))]
    if suffix == ".xls":
        return _xls_sheets(data)
    if suffix == ".ods":
        return _ods_sheets(data)
    return _xlsx_sheets(data)


def _clean(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):      # UTF-16 with its byte-order mark (Excel's "Unicode" saves)
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def delimiter(text: str, prefer: str = ",") -> str:
    """The separator of a delimited text: prefer (a comma), unless a semicolon, tab or bar splits more lines into
    three or more values ("1.500,00;..." from a European Excel)."""
    lines = [ln for ln in text.splitlines()[:200] if ln.strip()]
    counts = {d: sum(ln.count(d) >= 2 for ln in lines) for d in (prefer, "\t", ";", "|", ",")}
    best = max(counts, key=lambda d: counts[d])                 # a tie keeps prefer (it comes first)
    return best if counts[best] > counts[prefer] else prefer


def _csv_rows(data: bytes, sep: str | None = ",", prefer: str = ",") -> list[Row]:
    """Rows numbered as a spreadsheet shows them: a quoted value spread over two lines is still one row.
    sep None: told from the text (delimiter)."""
    text = _decode(data)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=sep or delimiter(text, prefer))
    rows, cells_seen = [], 0
    for n, cells in enumerate(reader, 1):
        cells_seen += max(len(cells), 1)
        if cells_seen > MAX_CELLS:
            raise TooLarge(f"the file has more than {MAX_CELLS:,} cells, too large to read")
        rows.append((n, [_clean(c) for c in cells]))
    return rows


def _has_time(number_format: str | None) -> bool:
    shown = re.sub(r'"[^"]*"|\[[^\]]*\]', "", number_format or "")
    return bool(re.search(r"[hHsS]", shown))


def _cell(c):
    """A cell as its format shows it: a date without a time part is a date; a whole number shown with leading
    zeros (format 000000000000) keeps them, as account numbers do."""
    v = c.value
    if isinstance(v, datetime) and not _has_time(c.number_format):
        return v.date()
    if isinstance(v, (int, float)) and not isinstance(v, bool) and float(v).is_integer():
        fmt = c.number_format or ""
        if re.fullmatch(r"0{2,}", fmt):
            return str(int(v)).zfill(len(fmt))
    return _clean(v)


def _xlsx_sheets(data: bytes) -> list[Sheet]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            unpacked = sum(i.file_size for i in z.infolist())
    except zipfile.BadZipFile:
        unpacked = 0                                  # not a zip: openpyxl says what is wrong
    if unpacked > MAX_UNPACKED:
        raise TooLarge(f"the workbook unpacks to {unpacked / 1024 / 1024:,.0f} MB, too large to read")
    # not read-only: every row keeps its number, empty rows included (cells are made only for the used range)
    wb = load_workbook(io.BytesIO(data), data_only=True)
    try:
        for ws in wb.worksheets:
            if ws.max_row * ws.max_column > MAX_CELLS:
                raise TooLarge(f"sheet '{ws.title}' uses {ws.max_row:,} rows by {ws.max_column:,} columns, too "
                               "large to read; copy the table alone into a new file")
        return [(ws.title, [(row[0].row, [_cell(c) for c in row]) for row in ws.iter_rows()])
                for ws in wb.worksheets]
    finally:
        wb.close()


# ---------------------------------------------------------------- old Excel (XLS) and OpenDocument (ODS)

def _xls_cell(book, sheet, r: int, c: int):
    """An XLS cell as its format shows it, the same rules as an XLSX cell (_cell)."""
    import xlrd

    cell = sheet.cell(r, c)
    kind, value = cell.ctype, cell.value
    if kind in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR):
        return None
    if kind == xlrd.XL_CELL_TEXT:
        return _clean(value)
    if kind == xlrd.XL_CELL_BOOLEAN:
        return bool(value)
    fmt = ""
    try:
        fmt = book.format_map[book.xf_list[cell.xf_index].format_key].format_str or ""
    except (AttributeError, IndexError, KeyError, TypeError):
        pass                                              # read without formatting: the plain value
    if kind == xlrd.XL_CELL_DATE:
        try:
            when = xlrd.xldate_as_datetime(value, book.datemode)
        except (ValueError, OverflowError, xlrd.xldate.XLDateError):
            return None
        return when if _has_time(fmt) else when.date()
    if isinstance(value, float) and value.is_integer():
        if re.fullmatch(r"0{2,}", fmt):
            return str(int(value)).zfill(len(fmt))
        return int(value)
    return value


def _xls_sheets(data: bytes) -> list[Sheet]:
    import xlrd

    try:
        book = xlrd.open_workbook(file_contents=data, formatting_info=True, on_demand=True)
    except NotImplementedError:                           # formatting not readable in this file: values only
        book = xlrd.open_workbook(file_contents=data, on_demand=True)
    try:
        out: list[Sheet] = []
        for i in range(book.nsheets):
            sh = book.sheet_by_index(i)
            if sh.nrows * sh.ncols > MAX_CELLS:
                raise TooLarge(f"sheet '{sh.name}' uses {sh.nrows:,} rows by {sh.ncols:,} columns, too large to "
                               "read; copy the table alone into a new file")
            out.append((sh.name, [(r + 1, [_xls_cell(book, sh, r, c) for c in range(sh.ncols)])
                                  for r in range(sh.nrows)]))
            book.unload_sheet(i)
        return out
    finally:
        book.release_resources()


ODF = {"office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
       "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
       "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0"}
_T, _O, _X = (f"{{{ODF[k]}}}" for k in ("table", "office", "text"))


def odf_content(data: bytes) -> ElementTree.Element:
    """The content.xml of an OpenDocument file (ODS, ODT), within the size limits."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
            raise TooLarge("the file unpacks to more than "
                           f"{MAX_UNPACKED // 1024 // 1024} MB, too large to read")
        info = z.getinfo("content.xml")
        if info.file_size > MAX_XML:
            raise TooLarge(f"its content is {info.file_size / 1024 / 1024:,.0f} MB of XML, too large to read")
        return ElementTree.fromstring(z.read(info))


def odf_text(el: ElementTree.Element) -> str:
    """The text of an element as shown (a cell, a paragraph): spaces (text:s), tabs and line breaks kept; each
    paragraph on a line of its own."""
    parts: list[str] = []

    def walk(e) -> None:
        tag = e.tag
        if tag == _X + "s":
            parts.append(" " * int(e.get(_X + "c", "1") or 1))
        elif tag == _X + "tab":
            parts.append("\t")
        elif tag == _X + "line-break":
            parts.append("\n")
        else:
            parts.append(e.text or "")
            for child in e:
                walk(child)
                parts.append(child.tail or "")
            if tag in (_X + "p", _X + "h"):
                parts.append("\n")

    walk(el)
    return "".join(parts).strip("\n")


def _odf_value(cell: ElementTree.Element):
    """An ODS cell as its type says: a number (leading zeros kept when shown), a date, a date-time, a time, or its
    shown text."""
    kind = cell.get(_O + "value-type")
    shown = _clean(odf_text(cell))
    if kind in ("float", "currency", "percentage"):
        try:
            number = float(cell.get(_O + "value"))
        except (TypeError, ValueError):
            return shown
        if isinstance(shown, str) and shown.isdigit() and shown.startswith("0"):
            return shown                                     # an account number shown with its leading zeros
        return int(number) if number.is_integer() and abs(number) < 1e15 else number
    if kind == "date":
        raw = cell.get(_O + "date-value") or ""
        try:
            return datetime.fromisoformat(raw).replace(microsecond=0) if "T" in raw else date.fromisoformat(raw)
        except ValueError:
            return shown
    if kind == "time":
        m = re.fullmatch(r"PT(\d+)H(\d+)M(\d+)(?:\.\d+)?S", cell.get(_O + "time-value") or "")
        if m and int(m.group(1)) < 24:
            return time(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return shown
    return shown


def odf_rows(table: ElementTree.Element) -> list[Row]:
    """The rows of one table:table, numbered from 1; repeated rows and cells expanded only up to the last value
    (a sheet's 1,048,576 empty rows are never made)."""
    rows: list[Row] = []
    n = made = 0                                             # rows seen (the last one's number); cells made
    for row in table.iter(_T + "table-row"):
        repeat = max(1, int(row.get(_T + "number-rows-repeated", "1") or 1))
        cells: list = []
        pending = 0                                          # empty cells not yet known to come before a value
        for cell in row:
            if cell.tag not in (_T + "table-cell", _T + "covered-table-cell"):
                continue
            times = max(1, int(cell.get(_T + "number-columns-repeated", "1") or 1))
            value = _odf_value(cell) if cell.tag == _T + "table-cell" else None
            if value is None:
                pending += times
                continue
            if len(cells) + pending + times > MAX_CELLS:
                raise TooLarge(f"a row has more than {MAX_CELLS:,} cells, too large to read")
            cells += [None] * pending + [value] * times
            pending = 0
        if not cells:
            n += repeat                                      # empty rows: counted, made only if a value follows
            continue
        gap = n - (rows[-1][0] if rows else 0)
        made += gap + len(cells) * repeat
        if made > MAX_CELLS:
            raise TooLarge(f"the sheet has more than {MAX_CELLS:,} cells, too large to read")
        rows += [(k, []) for k in range(n - gap + 1, n + 1)]
        for _ in range(repeat):
            n += 1
            rows.append((n, list(cells)))
    return rows


def _ods_sheets(data: bytes) -> list[Sheet]:
    root = odf_content(data)
    return [(t.get(_T + "name"), odf_rows(t)) for t in root.iter(_T + "table")]
