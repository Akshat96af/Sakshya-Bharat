"""Rows of a CSV or XLSX file, numbered as a person sees them when opening the file (first row = 1).

Cells keep their type (text, number, date-time) so each reader decides how to parse them; empty cells are
None. Used by sort (file kind by structure) and read (column mapping).

Limits (a damaged or hostile file must not hang the tool): a table file is at most MAX_BYTES; a sheet is at
most MAX_CELLS cells counted over its used range (one stray cell far down and to the right makes a huge
range), and an XLSX may not unpack to more than MAX_UNPACKED bytes. A file over a limit raises TooLarge,
which the caller turns into a check naming the file.
"""

import csv
import io
import re
import zipfile
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook

TABLE_SUFFIXES = frozenset({".csv", ".xlsx", ".xlsm"})
MAX_BYTES = 50 * 1024 * 1024
MAX_CELLS = 2_000_000
MAX_UNPACKED = 512 * 1024 * 1024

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
    if suffix == ".csv":
        return [(None, _csv_rows(data))]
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


def _csv_rows(data: bytes) -> list[Row]:
    """Rows numbered as a spreadsheet shows them: a quoted value spread over two lines is still one row."""
    reader = csv.reader(io.StringIO(_decode(data), newline=""))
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
