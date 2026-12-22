"""Leader decision #20: an exact hold whose victim split rests on an assumption names the account it rests on.

An account with a statement keeps hold_kind "exact". When victim money reached it through an account with no
statement (where victim money is taken to leave first, D-14, without a statement to show it), the AccountSplit
lists that account in assumed_via, and its working says so in one line.
"""

import pytest

from sakshya_trail import split
from tests.test_split import at, c01, ent, rs, stmt, tr, vic  # noqa: F401  (builders only)

RULES = ["sequence", "pro_rata"]


def chain(with_m1_statement: bool):
    """V1 pays M1 Rs 10,000; M1 (statement or not) pays M2 Rs 6,000; M2 has a statement and keeps it."""
    entities = [ent("V1E", "victim"), ent("M1"), ent("M2")]
    statements = [stmt("M2", 0, rs(6000), "2026-11-01", "2026-11-30")]
    if with_m1_statement:
        statements.append(stmt("M1", 0, rs(4000), "2026-11-01", "2026-11-30"))
    transfers = [tr("T1", "V1E", "M1", rs(10000), "2026-11-14 10:00", 1),
                 tr("T2", "M1", "M2", rs(6000), "2026-11-14 10:30", 2)]
    victims = [vic("V1", "Victim 1", ["T1"], rs(10000))]
    return transfers, victims, entities, statements


def splits_of(case, rule):
    return {a.entity_id: a for a in split.run(*case, rule)[0]}


@pytest.mark.parametrize("rule", RULES)
def test_money_through_an_account_without_statement_is_named_on_the_exact_hold(rule):
    m2 = splits_of(chain(with_m1_statement=False), rule)["M2"]
    assert m2.hold_kind == "exact" and m2.hold_paise == rs(6000)
    assert m2.assumed_via == ["M1"]
    assert any("assumption" in line and "M1" in line for line in m2.working)


@pytest.mark.parametrize("rule", RULES)
def test_no_assumption_when_every_sender_statement_was_read(rule):
    s = splits_of(chain(with_m1_statement=True), rule)
    assert s["M2"].assumed_via == [] and s["M1"].assumed_via == []
    assert not any("assumption" in line for line in s["M2"].working)


@pytest.mark.parametrize("rule", RULES)
def test_the_assumption_travels_down_the_chain(rule):
    transfers, victims, entities, statements = chain(with_m1_statement=False)
    entities.append(ent("M3"))
    statements.append(stmt("M3", 0, rs(2000), "2026-11-01", "2026-11-30"))
    statements[0] = stmt("M2", 0, rs(4000), "2026-11-01", "2026-11-30")
    transfers.append(tr("T3", "M2", "M3", rs(2000), "2026-11-14 11:00", 3))
    s = splits_of((transfers, victims, entities, statements), rule)
    assert s["M3"].assumed_via == ["M1"]          # M2 had a statement, but its victim money came through M1


@pytest.mark.parametrize("rule", RULES)
def test_c01_holds_rest_on_no_assumption(rule):
    # C01: M1 and M2 have statements; M3 (no statement) only receives, so nothing downstream rests on it
    assert all(a.assumed_via == [] for a in split.run(*c01(), rule)[0])
