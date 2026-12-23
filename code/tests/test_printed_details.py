"""What a statement prints above its columns, shown to the officer at the readings check (D-05).

Run: pytest -q tests/test_printed_details.py
"""

from datetime import date
from pathlib import Path

from sakshya_trail import read

C01 = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases" / "C01"


def test_a_csv_statement_gives_its_holder_bank_account_period_and_opening_balance():
    (d,) = read.printed_details(C01 / "statements" / "M1_axis.csv")
    assert (d["holder"], d["bank"], d["account"]) == ("SYNTHETIC HOLDER ONE", "Axis Bank", "999200000201")
    assert d["period"] == (date(2026, 11, 1), date(2026, 11, 30))
    assert d["opening"] == 500000


def test_an_xlsx_statement_gives_its_holder():
    (d,) = read.printed_details(C01 / "statements" / "M2_icici.xlsx")
    assert d["account"] == "999200000202" and d["holder"]


def test_files_that_are_not_statements_give_nothing(tmp_path):
    assert read.printed_details(C01 / "case_meta.json") == []
    broken = tmp_path / "broken.xlsx"
    broken.write_bytes(b"not a zip file")
    assert read.printed_details(broken) == []
    assert read.printed_details(tmp_path / "missing.csv") == []
