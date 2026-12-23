"""Old-Excel (.xls) copies of two synthetic statements, for tests/test_any_format.py (uv, 23 Dec).

Every other format of the any-format tests is made at test time from the case files; an XLS needs a writer this
project does not install (xlwt, BIFF8), so the two XLS files are made once and kept in tests/fixtures/any_format/:

    pip install --target <scratch folder> xlwt==1.3.0
    PYTHONPATH=<scratch folder> python data/build_any_format_fixtures.py      (from code/)

Cells are typed as a bank's Excel export has them: the date-time a date with a time format, the value date a date,
amounts and the reference numbers numbers, the account number text. Same input, same values (the bytes may differ
between xlwt versions; the tests compare values, never bytes).
"""

import csv
from datetime import datetime
from pathlib import Path

import xlwt

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "tests" / "fixtures" / "any_format"
SOURCES = {"M2_canara.xls": HERE / "cases" / "1_simple" / "statements" / "M2_canara.csv",
           "M4_federal.xls": HERE / "incoming" / "6_deep_layers" / "statements" / "M4_federal.csv"}


def build(name: str, source: Path) -> Path:
    rows = list(csv.reader(source.read_text(encoding="utf-8").splitlines()))
    when = xlwt.easyxf(num_format_str="dd-mm-yyyy hh:mm:ss")
    day = xlwt.easyxf(num_format_str="dd-mm-yyyy")
    money = xlwt.easyxf(num_format_str="0.00")
    whole = xlwt.easyxf(num_format_str="0")
    book = xlwt.Workbook()
    sheet = book.add_sheet("Statement")
    header = None
    for r, cells in enumerate(rows):
        if cells[:1] == ["Txn Date"]:
            header = r
        for c, value in enumerate(cells):
            if value == "":
                continue
            if header is not None and r > header and len(cells) == 7:
                if c == 0:
                    sheet.write(r, c, datetime.strptime(value, "%d-%m-%Y %H:%M:%S"), when)
                    continue
                if c == 1:
                    sheet.write(r, c, datetime.strptime(value, "%d-%m-%Y"), day)
                    continue
                if c == 3:
                    sheet.write(r, c, int(value), whole)
                    continue
                if c >= 4:
                    sheet.write(r, c, float(value), money)
                    continue
            sheet.write(r, c, value)
    path = OUT / name
    OUT.mkdir(parents=True, exist_ok=True)
    book.save(str(path))
    return path


if __name__ == "__main__":
    for name, source in SOURCES.items():
        print(build(name, source))
