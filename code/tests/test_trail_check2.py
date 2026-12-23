"""trail: the trail after app check 2 (22 Dec, research 2026-12-22_app-check2-d1-d3.md, bugs 10, 11 and 12).

A reversed or failed payment never makes its payee a mule or gives it a layer (D3: 999200000699 got only the
Rs 15,000 that came back, yet was drawn at layer 2 and counted as a fifth mule). The trail's checks and its process
log line name a payment by its UTR or its cash-out kind and place, never by an internal id. A reversed payment
cites both statement rows: the debit and the credit that gave it back.

Run: pytest -q tests/test_trail_check2.py
"""

import re
import shutil
from pathlib import Path

import pytest

from sakshya_trail import log, pipeline
from sakshya_trail.contracts import CheckCode, PartyClass

DATA = Path(__file__).resolve().parents[1] / "data"
CASES = {"D1": DATA / "extra_reference" / "cases" / "D1_CLEAN", "D2": DATA / "extra_reference" / "cases" / "D2_GAP",
         "D3": DATA / "cases" / "4_messy_files"}
REVERSED_TO = "999200000699"


def _run(name: str, tmp: Path) -> dict:
    """The case run as the officer would: read, the proposed victims' payments confirmed, split. The trail's checks
    are kept from before and after the confirmation (the proposals are open only before)."""
    shutil.copytree(CASES[name], tmp / name)
    store, _ = pipeline.run_folder(tmp / name, runs_dir=tmp / "runs")
    with store:
        before = [k for k in store.all("checks") if k.check_id.startswith("trail-")]
        pipeline.confirm_proposed_seeds(store, "SI Test")
        pipeline.recompute(store)
        after = [k for k in store.all("checks") if k.check_id.startswith("trail-")]
        return {"checks": before + after, "transfers": store.all("transfers"), "entities": store.all("entities"),
                "log": log.read(store.case_id, store.runs_dir)}


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    cache: dict[str, dict] = {}

    def get(name: str) -> dict:
        if name not in cache:
            cache[name] = _run(name, tmp_path_factory.mktemp(name))
        return cache[name]
    return get


def test_a_reversed_payment_never_makes_its_payee_a_mule_layer(runs):
    """Bug 10: 999200000699 only received the payment that came back."""
    r = runs("D3")
    ent = next(e for e in r["entities"] if e.entity_id == REVERSED_TO)
    assert ent.party_class != PartyClass.mule and ent.layer is None
    pay = next(t for t in r["transfers"] if t.to_entity == REVERSED_TO)
    assert pay.status.value == "reversed" and pay.layer is None and pay.layer_source is None
    assert not [k for k in r["checks"] if k.code == CheckCode.LAYER_INFERRED and REVERSED_TO in k.message]
    mules = sorted(e.entity_id for e in r["entities"] if e.party_class == PartyClass.mule)
    assert mules == ["999200000601", "999200000602", "999200000603", "999200000604"]
    trail_lines = [x.plain_en for x in r["log"] if x.step == "trail"]
    assert trail_lines and all("4 mules" in x for x in trail_lines)
    split = [x.plain_en for x in r["log"] if x.step == "split"][-1]        # the money stays as it was
    held = "hold Rs 43,500 exactly and up to Rs 9,000 where no statement is in yet; "
    assert f"sequence: {held}shares V1 Rs 28,000, V2 Rs 15,500" in split
    assert f"pro-rata: {held}shares V1 Rs 26,100, V2 Rs 17,400" in split


@pytest.mark.parametrize("name", ["D1", "D2", "D3"])
def test_the_trail_names_payments_and_accounts_in_words(runs, name):
    """Bug 11: "to atm:CNRB0712 ... (X-999200000602-atm-20261209121000)", "is T634310120501"."""
    r = runs(name)
    texts = [k.message for k in r["checks"]]
    texts += [w for x in r["log"] if x.step == "trail" for w in [x.plain_en, *x.warnings]]
    ids = {t.transfer_id for t in r["transfers"]} | {e.entity_id for e in r["entities"] if ":" in e.entity_id}
    pattern = re.compile("|".join(re.escape(i) for i in sorted(ids, key=len, reverse=True)))
    bad = [x for x in texts if pattern.search(x) or re.search(r"\b(?:atm|aeps|pos|unknown):", x)]
    assert not bad, bad[:3]


def test_a_cash_out_seen_only_in_the_report_is_named_by_kind_and_place(runs):
    r = runs("D3")
    shown = [k.message for k in r["checks"] if k.code == CheckCode.REPORT_ROW_NO_STATEMENT]
    assert any("Rs 6,000 taken out of 999200000602 as ATM cash at CNRB0712 / Dehradun" in x for x in shown), shown


def test_a_reversed_payment_cites_the_row_that_gave_it_back(runs):
    """Bug 12 (small part): the reversed payment cited statement line 15 only, not the reversal on line 17."""
    r = runs("D3")
    pay = next(t for t in r["transfers"] if t.to_entity == REVERSED_TO)
    assert {(s.file, s.row) for s in pay.sources} == {("statements/M1_bob.pdf", 15), ("statements/M1_bob.pdf", 17)}
    assert [x.split(":")[1] for x in pay.obs_ids] == ["r15", "r17"]   # the file's id moves when files change
