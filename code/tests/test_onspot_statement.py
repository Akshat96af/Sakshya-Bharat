"""The on-spot look-alike statements (data/onspot/): rebuilt byte for byte, and their answer keys add up."""

import json
from pathlib import Path

import pytest

from data import build_onspot_statement as b

ONSPOT = Path(__file__).resolve().parents[1] / "data" / "onspot"


@pytest.mark.parametrize(("name", "seed", "rows"), b.SETS)
def test_the_committed_statements_rebuild_byte_for_byte(tmp_path, name, seed, rows):
    b.make(name, seed, rows, tmp_path)
    assert (tmp_path / f"{name}.pdf").read_bytes() == (ONSPOT / f"{name}.pdf").read_bytes()
    assert (tmp_path / f"{name}.truth.json").read_text(encoding="utf-8") == \
        (ONSPOT / f"{name}.truth.json").read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.mark.parametrize("name", [s[0] for s in b.SETS])
def test_each_balance_follows_from_the_amounts_and_some_are_overdrawn(name):
    t = json.loads((ONSPOT / f"{name}.truth.json").read_text(encoding="utf-8"))
    bal = t["opening_balance_paise"]
    for r in t["rows"]:
        bal += -r["amount_paise"] if r["direction"] == "debit" else r["amount_paise"]
        assert r["balance_paise"] == bal
    assert bal == t["closing_balance_paise"]
    assert t["counts"]["dr_balances"] > 0 and t["counts"]["debits"] > 0
    assert {"upi", "imps", "neft", "imps_reversal", "upi_return", "interest"} <= {r["kind"] for r in t["rows"]}


def test_amounts_print_without_commas_and_balances_in_indian_grouping():
    assert b.plain(23018200) == "230182.00"
    assert b.indian(20196724) == "2,01,967.24" and b.indian(1100) == "11.00" and b.indian(-2821476) == "28,214.76"
