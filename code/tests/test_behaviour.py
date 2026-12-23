"""behaviour.py: how each account behaved around the victims' money, as facts with their rows, by fixed rules.

The facts are measured from what the trail and the split already know (which payments carried victim money, when,
and to where) and from the account's own statement rows before the first victim credit. The pattern line names
the rules that fired; it is a summary of the facts, never a verdict. Expected values are worked by hand from the
case files (code/data/build_test_sets.py M1_TX..M4_TX for cases 1-4).

Run: pytest -q tests/test_behaviour.py
"""

import copy
import re
import shutil
from pathlib import Path

import pytest

from app import case as cs
from sakshya_trail import behaviour, pipeline, review
from sakshya_trail.behaviour import Pattern
from web import server as web

DATA = Path(__file__).resolve().parents[1] / "data"
CASES, EXTRA = DATA / "cases", DATA / "extra_reference" / "cases"
BY = "SI Synthetic"
M1, M2, M3, M4 = "999200000601", "999200000602", "999200000603", "999200000604"
BANNED = re.compile(r"\b(mule|fraudster|guilty|criminal|culprit|accused)\b", re.I)


def _run(folder: Path, tmp: Path):
    store, _ = pipeline.run_folder(folder, runs_dir=tmp)
    pipeline.confirm_proposed_seeds(store, BY)
    res = pipeline.recompute(store)
    return store, res


@pytest.fixture(scope="module")
def case1(tmp_path_factory):
    store, res = _run(CASES / "1_simple", tmp_path_factory.mktemp("c1"))
    yield store, res, {b.entity_id: b for b in res.behaviour}
    store.close()


def _by(res):
    return {b.entity_id: b for b in res.behaviour}


# ---------------------------------------------------------------- the demo story, worked by hand

def test_m1_left_quickly_to_two_accounts_and_an_atm(case1):
    _, _, by = case1
    b = by[M1]
    m = b.metrics
    assert m.victim_in_paise == 7500000                     # V1 Rs 45,000 at 10:12:44 + V2 Rs 30,000 at 10:41:09
    assert m.victim_out_24h_paise == 6500000                # Rs 35,000 + Rs 25,000 onward, Rs 5,000 ATM
    assert round(m.share_out_24h * 100, 1) == 86.7
    assert m.first_move_min == 50                           # 10:12:44 -> 11:02:31
    assert m.first_cash_min == 96                           # 10:12:44 -> 11:48:52 (ATM)
    assert m.onward_accounts == 2
    assert m.complaints == ["31511260000501", "31511260000502"]
    assert {f.key for f in b.flags} == {"QUICK_ONWARD", "FAST_FIRST_MOVE", "QUICK_CASH", "SPREAD"}
    assert b.pattern == Pattern.pass_through


def test_m2_misses_the_onward_rule_by_a_little_and_shows_some_signs_only(case1):
    m = case1[2][M2].metrics
    assert m.victim_in_paise == 3500000
    assert m.victim_out_24h_paise == 2600000                # Rs 20,000 to M4 + Rs 6,000 ATM
    assert round(m.share_out_24h * 100, 1) == 74.3          # below 75%: the rule does not fire (no tuning to the demo)
    # the trail takes a payment's time from the sender's statement first: M1 printed 11:02:31 (M2 printed 11:02:00)
    assert (m.first_move_min, m.first_cash_min) == (32, 67)  # 11:02:31 -> 11:35:00 and -> 12:10:00
    b = case1[2][M2]
    assert "QUICK_ONWARD" not in {f.key for f in b.flags}
    assert b.pattern == Pattern.some_signs


def test_m3_and_m4_kept_most_of_it_and_cashed_part(case1):
    by = case1[2]
    assert (by[M3].metrics.victim_in_paise, by[M3].metrics.victim_out_24h_paise) == (2500000, 700000)
    assert (by[M3].metrics.first_move_min, by[M3].metrics.first_cash_min) == (105, 105)
    assert (by[M4].metrics.victim_in_paise, by[M4].metrics.victim_out_24h_paise) == (2000000, 450000)
    assert (by[M4].metrics.first_move_min, by[M4].metrics.first_cash_min) == (165, 165)
    assert "FAST_FIRST_MOVE" not in {f.key for f in by[M4].flags}     # 165 min is past the 120 min line
    for eid in (M3, M4):
        assert by[eid].pattern == Pattern.some_signs


def test_the_money_still_there_and_the_holders_own_money_are_stated(case1):
    _, res, by = case1
    split = {a.entity_id: a for a in res.splits["sequence"]}
    for eid in (M1, M2, M3, M4):
        m = by[eid].metrics
        assert m.victim_left_paise == split[eid].hold_paise                  # the same figure the hold uses
        own = sum(c.amount_paise for c in split[eid].composition if c.source == "genuine")
        assert m.own_money_paise == own


def test_a_week_of_statement_says_not_enough_history_never_a_guess(case1):
    for b in case1[2].values():
        if b.has_statement:
            assert b.metrics.history_days < behaviour.HISTORY_DAYS_FOR_ORDINARY
            assert any(f.key == "SHORT_HISTORY" for f in b.facts)
            assert not any(f.direction == "for" and f.key == "LONG_ORDINARY_HISTORY" for f in b.flags)


def test_the_paragraph_gives_amounts_complaints_and_the_caution(case1):
    b = case1[2][M1]
    p = b.paragraph
    for words in ("Rs 75,000", "Rs 65,000", "31511260000501", "31511260000502", "50 minutes"):
        assert words in p, words
    assert behaviour.CAUTION in b.caution


def test_every_flag_rests_on_facts_with_rows_and_hashes(case1):
    for b in case1[2].values():
        keys = {f.key for f in b.facts}
        for flag in b.flags:
            assert flag.fact_keys and set(flag.fact_keys) <= keys
        for f in b.facts:
            if f.direction in ("against", "for"):
                assert f.sources, f.key
                assert all(len(s.sha256) == 64 for s in f.sources)


# ---------------------------------------------------------------- every dataset in the repo

ALL = [CASES / c for c in ("1_simple", "2_mistakes_in_xl", "3_distorted_image", "4_messy_files",
                           "5_holds_and_links")] + [EXTRA / c for c in ("C01", "C01_SCREENS", "C02", "D1_CLEAN",
                                                                        "D2_GAP", "SOP_ILL1", "SOP_ILL2")]


@pytest.fixture(scope="module")
def every_case(tmp_path_factory):
    out = {}
    for folder in ALL:
        store, res = _run(folder, tmp_path_factory.mktemp(folder.name))
        out[folder.name] = (store, res)
    yield out
    for store, _ in out.values():
        store.close()


def test_no_output_ever_uses_a_label_of_guilt(every_case):
    """Only the engine's own words are checked: a bank name printed in a file (the SOP illustrations' "Mule's
    Bank") is the file's text, quoted as read."""
    for name, (_, res) in every_case.items():
        names = sorted({behaviour.account_words(e, e.entity_id) for e in res.entities} | {"Mule's Bank"}, key=len,
                       reverse=True)
        for b in res.behaviour:
            words = [b.paragraph, b.pattern_words, b.caution] + [f.text for f in b.facts] + [f.words for f in b.flags]
            for w in words:
                for n in names:
                    w = w.replace(n, "")
                assert not BANNED.search(w), (name, b.entity_id, w)


def test_every_account_that_got_victim_money_gets_a_behaviour_view(every_case):
    for name, (_, res) in every_case.items():
        got = {b.entity_id for b in res.behaviour}
        split_accounts = {a.entity_id for a in res.splits["sequence"]}
        assert got, name
        assert {b.entity_id for b in res.behaviour if b.has_statement} <= split_accounts, name


def test_the_same_story_read_from_other_files_gives_the_same_facts(every_case):
    one = _by(every_case["1_simple"][1])
    three = _by(every_case["3_distorted_image"][1])
    for eid in (M1, M2, M3, M4):
        assert one[eid].metrics == three[eid].metrics
        assert one[eid].pattern == three[eid].pattern


def test_an_account_with_no_statement_says_so_and_judges_nothing(every_case):
    by = _by(every_case["2_mistakes_in_xl"][1])         # case 2 has no Canara statement for M2
    b = by[M2]
    assert not b.has_statement
    assert b.pattern == Pattern.not_enough
    assert "statement" in b.paragraph.lower()
    assert b.metrics.victim_in_paise == 3500000         # what arrived is still known from the trail


def test_case5_account_a_passed_money_on_but_most_of_its_balance_is_the_holders_own(every_case):
    by = _by(every_case["5_holds_and_links"][1])
    b = by["999200000701"]
    m = b.metrics
    assert m.victim_in_paise == 6400000                 # V1 Rs 40,000 + V2 Rs 24,000
    assert m.victim_out_24h_paise == 5600000            # Rs 30,000 + Rs 20,000 onward, Rs 6,000 ATM
    assert m.first_move_min == 57                       # 10:05 -> 11:02
    assert b.pattern == Pattern.pass_through
    assert m.victim_left_paise == 800000
    assert m.own_money_paise == 3825000                 # the holder's own Rs 38,250: the case for releasing it
    own = next(f for f in b.facts if f.key == "OWN_MONEY")
    assert own.direction == "for"
    assert "Rs 38,250" in own.text


def test_aeps_is_counted_as_cash(every_case):
    by = _by(every_case["C01"][1])
    b = by["999200000202"]
    assert b.metrics.first_cash_min is not None
    assert "AePS" in next(f for f in b.facts if f.key == "CASH_OUT").text


def test_many_complaints_into_one_account_fire_the_rule(every_case):
    for name, n in (("SOP_ILL1", 3), ("SOP_ILL2", 5)):
        b = next(x for x in every_case[name][1].behaviour if x.metrics.victim_in_paise and x.has_statement
                 and len(x.metrics.complaints) == n)
        assert "MANY_COMPLAINTS" in {f.key for f in b.flags}, name


def test_a_statement_that_ends_within_a_day_says_how_much_was_seen(every_case):
    b = next(x for x in every_case["SOP_ILL1"][1].behaviour if x.entity_id == "999200001100")
    assert b.metrics.first_move_min == 7                # Rs 97,000 in at 13:02, out at 13:09
    assert b.metrics.hours_seen < 24
    window = next(f for f in b.facts if f.key == "ONWARD_24H")
    assert "only" in window.text and "seen" in window.text


def test_the_rules_never_touch_the_money(every_case):
    for name, (store, res) in every_case.items():
        statements = review.statements_in_use(store)
        args = (res.transfers, res.entities, res.victims, statements, store.all("observations"))
        before = [copy.deepcopy([x.model_dump() for x in a]) for a in args]
        behaviour.run(*args)
        assert [[x.model_dump() for x in a] for a in args] == before, name


def test_the_store_and_the_pipeline_give_the_same_views(every_case):
    store, res = every_case["5_holds_and_links"]
    assert [b.to_json() for b in behaviour.from_store(store)] == [b.to_json() for b in res.behaviour]


# ---------------------------------------------------------------- the website and the papers

def test_the_trail_step_carries_a_behaviour_panel_per_account(every_case):
    store, _ = every_case["1_simple"]
    v = cs.load(store, store.get("case_meta", store.case_id))
    body = web.trail_body(v, None)
    panel = {p["entity_id"]: p for p in body["behaviour"]}
    assert panel[M1]["pattern"]["key"] == "pass_through"
    assert panel[M1]["facts"][0]["sources"]
    assert panel[M1]["account"] == v.entity_name(M1)
    assert all(not BANNED.search(p["paragraph"]) for p in panel.values())


def test_the_magistrate_paper_carries_the_behaviour_of_each_held_account(tmp_path):
    from sakshya_trail import approve, drafts
    from sakshya_trail.contracts import PaperType, Rule
    store, _ = pipeline.run_folder(CASES / "1_simple", runs_dir=tmp_path)
    review.confirm_statements(store, BY)
    pipeline.confirm_proposed_seeds(store, BY)
    pipeline.recompute(store)
    approve.choose_rule(store, Rule.sequence, BY)
    for h in approve.hold_candidates(store):
        approve.approve_hold(store, h.rule, h.entity_id, BY)
    papers = drafts.compose(store)
    report = next(p for p in papers if p.paper_type in (PaperType.seizure_report_magistrate,
                                                        PaperType.s107_application))
    words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", report.html))
    assert "How the money moved through each account" in words
    assert "Rs 65,000" in words and "86.7%" in words
    assert behaviour.CAUTION in words
    assert not BANNED.search(words.split("How the money moved through each account", 1)[1])
    store.close()


# ---------------------------------------------------------------- statements with months of history

def _csv(bank, acct, holder, start, end, opening, rows) -> str:
    lines = ["SYNTHETIC DATA - NOT A REAL DOCUMENT", f"Bank Name,{bank}", f"Account Number,{acct}",
             f"Account Holder,{holder}", f"Statement Period,{start} to {end}", f"Opening Balance,{opening:.2f}", "",
             "Txn Date,Value Date,Narration,Ref No,Debit,Credit,Balance"]
    bal = opening
    for ts, narr, ref, dr, cr in rows:
        bal = round(bal - (dr or 0) + (cr or 0), 2)
        assert bal >= 0, (ts, narr)
        lines.append(f"{ts},{ts[:10]},{narr},{ref},{'' if dr is None else f'{dr:.2f}'},"
                     f"{'' if cr is None else f'{cr:.2f}'},{bal:.2f}")
    lines.append(f"Closing Balance,{bal:.2f}")
    return "\n".join(lines) + "\n"


def _case1_rows(name):
    """The case-1 statement's own rows, unchanged (time, narration, ref, debit, credit)."""
    path = CASES / "1_simple" / "statements" / name
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = line.split(",")
        if len(cells) == 7 and re.match(r"\d\d-\d\d-\d{4} ", cells[0]):
            out.append((cells[0], cells[2], cells[3], float(cells[4]) if cells[4] else None,
                        float(cells[5]) if cells[5] else None))
    return out


def _salaried_m2() -> str:
    rows, n = [], 0
    for month in ("08", "09", "10", "11"):
        n += 1
        rows += [(f"01-{month}-2026 09:30:00", f"NEFT/CR/N2026{month}0001/ACME TRADERS PAYROLL/SALARY", "", None,
                  18000),
                 (f"05-{month}-2026 08:10:00", f"UPI/DR/6340{month}05{n:04d}/landlord.rk@oksbi/RENT", "", 6000, None),
                 (f"10-{month}-2026 19:00:00", f"BBPS/DR/UPCL ELECTRICITY BILL/{month}", "", 900, None),
                 (f"15-{month}-2026 18:45:00", f"UPI/DR/6340{month}15{n:04d}/kirana.store@okicici/GROCERY", "",
                  4000, None),
                 (f"20-{month}-2026 12:00:00", "ATM WDL/CNRB0712/DEHRADUN", "", 7100, None)]
    rows += _case1_rows("M2_canara.csv")
    return _csv("Canara Bank", M2, "SYNTHETIC HOLDER TWELVE", "01-08-2026", "10-12-2026", 800, rows)


def _dormant_m4() -> str:
    rows = [("14-08-2026 10:00:00", "UPI/CR/634208140001/friend.a@okaxis/GIFT", "", None, 200)]
    rows += _case1_rows("M4_icici.csv")
    return _csv("ICICI Bank", M4, "SYNTHETIC HOLDER FOURTEEN", "01-08-2026", "10-12-2026", 400, rows)


def _shop_m2() -> str:
    rows = []
    for day in range(1, 31):
        total = 0
        for k in range(3):
            amt = 50 + ((day * 37 + k * 211) % 850)
            total += amt
            rows.append((f"{day:02d}-11-2026 {10 + k * 3:02d}:15:00",
                         f"UPI/CR/6341{day:02d}{k}{day:04d}/cust{day:02d}{k}@okaxis/PAY", "", None, amt))
        rows.append((f"{day:02d}-11-2026 21:00:00", f"UPI/DR/6342{day:02d}0{day:04d}/wholesale.mart@okhdfc/STOCK", "",
                     total, None))
    rows += _case1_rows("M2_canara.csv")
    return _csv("Canara Bank", M2, "SYNTHETIC HOLDER TWELVE", "01-11-2026", "10-12-2026", 800, rows)


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    """Case 1 with M2's statement covering four salaried months and M4's four dormant months."""
    root = tmp_path_factory.mktemp("hist")
    folder = root / "case" / "1_history"
    shutil.copytree(CASES / "1_simple", folder)
    meta = (folder / "case_meta.json")
    meta.write_text(meta.read_text(encoding="utf-8").replace('"1_simple"', '"1_history"'), encoding="utf-8")
    (folder / "statements" / "M2_canara.csv").write_text(_salaried_m2(), encoding="utf-8")
    (folder / "statements" / "M4_icici.csv").write_text(_dormant_m4(), encoding="utf-8")
    store, res = _run(folder, root / "runs")
    yield store, res
    store.close()


def test_history_rows_change_no_hold(history, case1):
    _, res = history
    _, base, _ = case1
    holds = {a.entity_id: a.hold_paise for a in res.splits["sequence"]}
    assert holds == {a.entity_id: a.hold_paise for a in base.splits["sequence"]}


def test_a_salaried_holder_with_a_regular_payer_is_shown_in_their_favour(history):
    b = _by(history[1])[M2]
    keys = {f.key for f in b.flags}
    assert {"REGULAR_PAYER", "LONG_ORDINARY_HISTORY"} <= keys
    assert b.metrics.history_days >= 90
    payer = next(f for f in b.facts if f.key == "REGULAR_PAYER")
    assert "ACME TRADERS PAYROLL" in payer.text and payer.direction == "for"
    assert len(payer.sources) >= 3
    assert b.pattern == Pattern.mixed                       # signs both ways: the officer weighs them
    assert "bill" in next(f for f in b.facts if f.key == "BILLS").text.lower()


def test_an_account_idle_for_months_then_busy_fires_the_dormant_rule(history):
    b = _by(history[1])[M4]
    assert "DORMANT_THEN_BUSY" in {f.key for f in b.flags}
    assert b.metrics.rows_before == 1
    assert b.pattern == Pattern.some_signs


def test_a_shop_with_many_small_payers_is_never_called_pass_through(tmp_path):
    folder = tmp_path / "case" / "1_shop"
    shutil.copytree(CASES / "1_simple", folder)
    meta = (folder / "case_meta.json")
    meta.write_text(meta.read_text(encoding="utf-8").replace('"1_simple"', '"1_shop"'), encoding="utf-8")
    (folder / "statements" / "M2_canara.csv").write_text(_shop_m2(), encoding="utf-8")
    store, res = _run(folder, tmp_path / "runs")
    b = _by(res)[M2]
    assert "MANY_SMALL_PAYERS" in {f.key for f in b.flags}
    assert b.pattern != Pattern.pass_through
    store.close()
