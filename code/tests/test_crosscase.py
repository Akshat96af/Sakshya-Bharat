"""sakshya_trail/crosscase.py: the cross-case index (WP5) and its links.

Every case writes its identifiers (full account numbers, bank + last 4 digits, UPI IDs, UTRs) into one shared
index.sqlite in the runs folder. A full identifier found in another case is ACCOUNT_IN_OTHER_CASE (warn) in both, unless
the two cases share an NCRP acknowledgement number: then they hold the same complaints and get one info line instead.
A match on bank + last 4 digits only, where one side is a masked number, is info ("possible, a masked number"). A check
only flags: no money figure changes. Re-indexing (Reset, start-up) leaves no stale link, and runs/_earlier is skipped.

Run: pytest -q tests/test_crosscase.py
"""

import json
import shutil
from pathlib import Path

import pytest

from app import case as cs
from sakshya_trail import crosscase, pipeline
from sakshya_trail.contracts import (
    CaseMeta,
    CheckCode,
    Entity,
    PartyClass,
    Severity,
    Transfer,
    Victim,
    sample_instances,
)
from sakshya_trail.store import Store
from web import check_place
from web import server as web

DATA = Path(__file__).resolve().parents[1] / "data"
CASES, TRUTH = DATA / "cases", DATA / "truth"
DEMO = ["1_simple", "2_mistakes_in_xl", "3_distorted_image", "4_messy_files"]
FIVE = "5_holds_and_links"
S = "999200000603"                                 # case 5's account S, case 1's M3

_SAMPLES = sample_instances()
_META = next(x for x in _SAMPLES if type(x) is CaseMeta)
_VICTIM = next(x for x in _SAMPLES if type(x) is Victim)
_ENTITY = next(x for x in _SAMPLES if type(x) is Entity)
_TRANSFER = next(x for x in _SAMPLES if type(x) is Transfer)


def make_case(runs, case_id, acks, accounts=(), upis=(), utrs=(), fir="0001"):
    """A small stored case: case_meta, one victim per acknowledgement number, the given accounts
    ((account, bank, class)), UPI IDs ((upi, class)) and UTRs (each a payment into the first account)."""
    st = Store(case_id, runs)
    st.put("case_meta", case_id, _META.model_copy(update={"case_id": case_id, "ncrp_ack_nos": list(acks),
                                                          "fir_no": fir, "zero_fir": None}))
    st.replace("victims", [(f"V{i}", _VICTIM.model_copy(update={"victim_id": f"V{i}", "case_id": case_id,
                                                                "ncrp_ack_no": a, "complaint_evidence_id": None}))
                           for i, a in enumerate(acks, 1)], group="trail")
    ents = [_ENTITY.model_copy(update={"entity_id": a if "X" not in a else f"{a} ({bank})", "accounts": [a],
                                       "upi_ids": [], "bank": bank, "party_class": cls,
                                       "layer": 1 if cls == PartyClass.mule else None, "linked_by_utrs": []})
            for a, bank, cls in accounts]
    ents += [_ENTITY.model_copy(update={"entity_id": u, "accounts": [], "upi_ids": [u], "bank": None,
                                        "party_class": cls, "layer": 1 if cls == PartyClass.mule else None,
                                        "linked_by_utrs": []}) for u, cls in upis]
    st.replace("entities", [(e.entity_id, e) for e in ents], group="trail")
    to = ents[0].entity_id if ents else "N04"
    st.replace("transfers", [(f"T{i}", _TRANSFER.model_copy(update={"transfer_id": f"T{i}", "case_id": case_id,
                                                                    "utr": u, "to_entity": to}))
                             for i, u in enumerate(utrs, 1)], group="trail")
    return st


def links(st, runs=None):
    crosscase.index_case(st, runs)
    return crosscase.find_links(st, runs)


def warns(checks):
    return [k for k in checks if k.code == CheckCode.ACCOUNT_IN_OTHER_CASE and k.severity == Severity.warn]


def infos(checks):
    return [k for k in checks if k.code == CheckCode.ACCOUNT_IN_OTHER_CASE and k.severity == Severity.info]


MULE = PartyClass.mule


# ------------------------------------------------------------------ the rules, on small stored cases

def test_two_cases_sharing_a_full_account_each_get_a_warning_naming_the_other(tmp_path):
    a = make_case(tmp_path, "A", ["31511260000901"], [("999200000603", "Yes Bank", MULE)], fir="0101")
    b = make_case(tmp_path, "B", ["31511260000902"], [("9992-0000-0603", "YES BANK LTD", MULE)], fir="0202")
    with a, b:
        crosscase.index_case(a)
        got_b = warns(links(b))
        got_a = warns(crosscase.find_links(a))
    assert len(got_a) == len(got_b) == 1
    assert "B" in got_a[0].message and "0202/2026" in got_a[0].message and "999200000603" in got_a[0].message
    assert "A" in got_b[0].message and "0101/2026" in got_b[0].message
    assert got_a[0].observed["other"][0]["case_id"] == "B" and got_a[0].observed["other"][0]["role"] == "mule"
    assert got_a[0].entity_ids == ["999200000603"] and got_b[0].entity_ids == ["9992-0000-0603"]
    assert (tmp_path / "index.sqlite").is_file(), "the index lives in the runs folder of the case stores"


def test_a_shared_upi_id_or_utr_is_a_warning_too(tmp_path):
    a = make_case(tmp_path, "A", ["31511260000901"], [("999200000611", "Axis Bank", MULE)],
                  upis=[("Mule.One@YBL", MULE)], utrs=["434911200799"])
    b = make_case(tmp_path, "B", ["31511260000902"], [("999200000612", "Axis Bank", MULE)],
                  upis=[("mule.one@ybl", MULE)], utrs=["434911200799"])
    with a, b:
        crosscase.index_case(a)
        got = warns(links(b))
    kinds = sorted(k.observed["kind"] for k in got)
    assert kinds == ["upi", "utr"]
    assert next(k for k in got if k.observed["kind"] == "upi").observed["value"] == "mule.one@ybl"


def test_cases_that_share_an_acknowledgement_number_get_one_info_line_not_a_warning_per_account(tmp_path):
    acct = [("999200000603", "Yes Bank", MULE), ("999200000604", "ICICI Bank", MULE)]
    a = make_case(tmp_path, "A", ["31511260000501", "31511260000502"], acct, utrs=["434311000602"])
    b = make_case(tmp_path, "B", ["31511260000502"], acct, utrs=["434311000602"])
    with a, b:
        crosscase.index_case(a)
        got = links(b)
    assert warns(got) == []
    same = infos(got)
    assert len(same) == 1 and "holds the same complaints" in same[0].message and "31511260000502" in same[0].message
    assert same[0].observed["match"] == "same_complaints"


def test_a_masked_number_matching_bank_and_last_4_digits_is_info_only(tmp_path):
    a = make_case(tmp_path, "A", ["31511260000901"], [("999200000603", "Yes Bank", MULE)])
    b = make_case(tmp_path, "B", ["31511260000902"], [("XXXXXXXX0603", "YES BANK", MULE)])
    with a, b:
        crosscase.index_case(a)
        got_b = links(b)
        got_a = crosscase.find_links(a)
    for got in (got_a, got_b):
        assert warns(got) == []
        assert len(infos(got)) == 1 and "possible, a masked number" in infos(got)[0].message
        assert infos(got)[0].observed["match"] == "masked"


def test_two_different_full_numbers_with_the_same_bank_and_last_4_digits_are_no_link(tmp_path):
    a = make_case(tmp_path, "A", ["31511260000901"], [("999200000603", "Yes Bank", MULE)])
    b = make_case(tmp_path, "B", ["31511260000902"], [("111100000603", "Yes Bank", MULE)])
    with a, b:
        crosscase.index_case(a)
        assert links(b) == []


def test_a_wallet_or_merchant_account_used_by_many_cases_is_not_a_link(tmp_path):
    a = make_case(tmp_path, "A", ["31511260000901"], [("999200000650", "Paytm", PartyClass.wallet_gateway)])
    b = make_case(tmp_path, "B", ["31511260000902"], [("999200000650", "Paytm", PartyClass.wallet_gateway)])
    with a, b:
        crosscase.index_case(a)
        assert links(b) == []


def test_reindexing_a_case_drops_its_old_identifiers(tmp_path):
    a = make_case(tmp_path, "A", ["31511260000901"], [("999200000603", "Yes Bank", MULE)])
    b = make_case(tmp_path, "B", ["31511260000902"], [("999200000603", "Yes Bank", MULE)])
    with a, b:
        crosscase.index_case(a)
        assert len(warns(links(b))) == 1
        a.replace("entities", [], group="trail")          # the account is gone from case A (a file removed)
        crosscase.index_case(a)
        assert crosscase.find_links(b) == []


def test_rebuild_indexes_only_the_cases_that_remain_and_skips_earlier_work(tmp_path):
    runs = tmp_path / "runs"
    for cid, ack in (("A", "31511260000901"), ("B", "31511260000902")):
        make_case(runs, cid, [ack], [("999200000603", "Yes Bank", MULE)]).close()
    assert crosscase.rebuild(runs) == ["A", "B"]
    earlier = runs / "_earlier" / "20261223-120000"
    earlier.mkdir(parents=True)
    for p in [runs / "B", *runs.glob("B.sqlite*")]:      # as the website's Reset sets work aside
        shutil.move(str(p), str(earlier / p.name))
    assert crosscase.rebuild(runs) == ["A"]
    with Store("A", runs) as a:
        assert crosscase.find_links(a) == [], "no stale link to the case set aside"


# ------------------------------------------------------------------ the real cases, through the pipeline

@pytest.fixture(scope="module")
def five(tmp_path_factory):
    """The five cases read into one runs folder, in order (case 1 first, so its first run sees no other case)."""
    runs = tmp_path_factory.mktemp("crosscase_runs")
    first = {}
    for cid in [*DEMO, FIVE]:
        st, res = pipeline.run_folder(CASES / cid, runs_dir=runs)
        first[cid] = res
        st.close()
    return runs, first


def test_case_5s_account_s_links_to_cases_1_to_4_as_its_truth_says(five):
    runs, first = five
    want = json.loads((TRUTH / f"{FIVE}.expected_checks.json").read_text(encoding="utf-8"))["expected_checks"]
    (link,) = want["WP5_cross_case"]
    got = warns(first[FIVE].checks)
    assert len(got) == 1, [k.message for k in got]
    k = got[0]
    assert k.severity.value == link["severity"] and k.observed["kind"] == link["kind"]
    assert k.observed["value"] == link["value"] == S
    assert sorted(o["case_id"] for o in k.observed["other"]) == sorted(link["other_cases"])
    assert "Yes Bank" in k.message and "no ncrp acknowledgement number is shared" in k.message.lower()
    assert k.sources, "the check links to the rows where account S is seen"
    assert not infos(first[FIVE].checks), "case 5 shares no acknowledgement number with any other case"


def test_case_1_gets_the_same_link_back_and_one_info_line_per_case_with_its_complaints(five):
    runs, first = five
    assert not warns(first["1_simple"].checks), "on its first run no other case was in the index yet"
    with Store("1_simple", runs) as st:
        res = pipeline.recompute(st)
    got = warns(res.checks)
    assert [(k.observed["value"], [o["case_id"] for o in k.observed["other"]]) for k in got] == [(S, [FIVE])]
    same = infos(res.checks)
    want = json.loads((TRUTH / f"{FIVE}.expected_checks.json").read_text(encoding="utf-8"))["expected_checks"]
    assert sorted(k.observed["other"][0]["case_id"] for k in same) == sorted(
        c for c in want["WP5_same_complaints"]["between"] if c != "1_simple")
    assert all("holds the same complaints" in k.message for k in same)
    with Store("1_simple", runs) as st:                   # every line links to its source and shows on a file
        v = cs.load(st, st.get("case_meta", "1_simple"))
        kinds = {e.evidence_id: e.kind.value for e in v.evidence}
    for k in same:
        named = {kinds[s.evidence_id] for s in k.sources}
        assert {"ncrp_complaint", "trail_report"} <= named, (k.message, named)
        assert all(s.sha256 for s in k.sources)
        on = [ev for ev in kinds if k in check_place.for_file(v, ev)]
        assert on, f"{k.check_id} is shown on no file of the case"
    hold ={(a.rule.value, a.entity_id): (a.hold_paise, a.hold_kind) for r in res.splits.values() for a in r}
    before = {(a.rule.value, a.entity_id): (a.hold_paise, a.hold_kind)
              for r in first["1_simple"].splits.values() for a in r}
    assert hold == before, "a cross-case check never changes a money figure"


# ------------------------------------------------------------------ the website: start-up index and Reset

def test_the_website_links_on_first_open_and_reset_leaves_no_stale_link(tmp_path, monkeypatch):
    cases, runs = tmp_path / "cases", tmp_path / "runs"
    for cid in ("1_simple", FIVE):
        shutil.copytree(CASES / cid, cases / cid)
    monkeypatch.setenv("SAKSHYA_CASES", str(cases))
    monkeypatch.setenv("SAKSHYA_RUNS", str(runs))
    web.fresh_start(lambda *a, **k: None)
    assert (runs / "index.sqlite").is_file() and not list(runs.glob(f"{FIVE}.sqlite*"))
    with web.Open(FIVE) as o:                         # the first open in the browser
        v = o.v
        (k,) = warns(v.checks)
        assert [x["case_id"] for x in k.observed["other"]] == ["1_simple"]
        node = next(n for n in web.trail_graph(v)["nodes"] if n["id"] == S)
        assert [x["case_id"] for x in node["also"]] == ["1_simple"]
        ev = next(s.evidence_id for s in v.statements if s.owner_acct == S)
        panel = web.reading_panel(o.store, v, ev)
        assert [x["case_id"] for x in panel["statements"][0]["also"]] == ["1_simple"]
    shutil.rmtree(cases / "1_simple")                 # the case is no longer in the case folder
    web.reset_cases()
    assert not list(runs.glob(f"{FIVE}.sqlite*")), "Reset set the case's work aside"
    with web.Open(FIVE) as o:
        assert warns(o.v.checks) == [] and infos(o.v.checks) == []
    assert cs.list_cases()[0].case_id == FIVE
