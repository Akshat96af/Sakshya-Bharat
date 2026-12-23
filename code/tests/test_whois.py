"""Who is the victim (whois.py, approve.name_victim_payment, graph.grouped): a bank statement alone, with no complaint
and no trail report, as the mentors may hand over. Built on a look-alike of their statement
(data/onspot/onspot_small.pdf: 160 rows, senders printed by name only)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from app import case as cs
from app import graph as gr
from sakshya_trail import approve, pipeline, whois
from sakshya_trail.contracts import PartyClass
from sakshya_trail.store import Store

DATA = Path(__file__).resolve().parents[1] / "data"
ONSPOT = DATA / "onspot" / "onspot_small.pdf"
STAND_IN_ACK = "00001234567890"         # what the website's new-case form fills in when no NCRP number is given


def statement_alone(root: Path, name: str = "alone") -> Store:
    folder = root / name / "case"
    (folder / "statements").mkdir(parents=True)
    shutil.copy(ONSPOT, folder / "statements" / ONSPOT.name)
    meta = json.loads((DATA / "cases" / "1_simple" / "case_meta.json").read_text(encoding="utf-8"))
    meta.update(case_id="case", ncrp_ack_nos=[STAND_IN_ACK])
    (folder / "case_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    store, _ = pipeline.run_folder(folder, runs_dir=root / name / "runs")
    return store


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("whois")
    store = statement_alone(root)
    yield root, store
    store.close()


def view(store):
    return cs.load(store, store.get("case_meta", store.case_id))


def holds(store) -> dict[str, int]:
    return {a.entity_id: a.hold_paise for a in store.all("account_splits", group="sequence") if a.hold_paise}


def test_a_statement_alone_says_no_victim_is_known(built):
    _, store = built
    rows = whois.rows(store)
    sit = whois.situation(store, rows)
    assert len(rows) == 159 and sit["state"] == "none"
    assert "No victim is known" in sit["words"] and "no complaint and no trail report" in sit["words"]
    assert not holds(store)
    assert {r.side for r in rows} == {"in", "out"}
    v = view(store)
    assert not gr.victim_known(v)


def test_the_search_finds_a_payment_by_utr_amount_name_and_date(built):
    _, store = built
    rows = whois.rows(store)
    r = max(rows, key=lambda r: r.amount_paise)
    assert whois.search(rows, r.utr) == [r]
    rupees = r.amount_paise // 100
    assert r in whois.search(rows, str(rupees)) and r in whois.search(rows, f"{rupees:,}")
    assert r in whois.search(rows, r.ts.strftime("%d-%m-%Y")) and r in whois.search(rows, r.ts.strftime("%Y-%m-%d"))
    name = next(x for x in rows if x.side == "in" and re.fullmatch(r"[A-Z]+", x.other))
    found = whois.search(rows, name.other.lower())
    assert name in found and all(name.other.lower() in x.text for x in found)
    assert all(x.side == "out" for x in whois.search(rows, "", "out"))
    assert whois.search(rows, "no such words 99999999") == []


def test_suggestions_give_their_reasons_and_are_never_a_verdict(built):
    _, store = built
    rows = whois.rows(store)
    for side in ("in", "out"):
        got = whois.suggest(rows, side)
        assert got and len(got) <= whois.SUGGEST_MAX
        assert all(len(s.reasons) >= whois.MIN_REASONS and s.row.side == side for s in got)
        assert [len(s.reasons) for s in got] == sorted((len(s.reasons) for s in got), reverse=True)
    facts = whois.holder_facts(rows)
    assert len(facts) == 1 and facts[0]["facts"]
    words = " ".join(f["pattern"] + " ".join(f["facts"]) for f in facts).lower()
    assert "mule" not in words and "guilt" not in words


def test_the_drawing_with_no_victim_groups_senders_by_printed_name(built):
    _, store = built
    v = view(store)
    g = gr.grouped(v)
    holder = next(iter({r.holder for r in whois.rows(store)}))
    ids = [n["id"] for n in g["nodes"]]
    assert holder in ids
    ins = [n for n in g["nodes"] if n["col"] == 1]
    outs = [n for n in g["nodes"] if n["col"] == 3]
    assert len(ins) == gr.TOP_PARTIES + 1 and len(outs) <= gr.TOP_PARTIES + 1
    assert any("name only, may be more than one person" in n["lines"] for n in ins)
    assert any(n["name"].startswith("+ ") and "more senders" in n["name"] for n in ins)
    assert all(e["from"] in ids and e["to"] in ids for e in g["edges"])
    assert g["heads"] == {"1": "Paid in by", "2": "Statement account", "3": "Paid out to"}


def test_naming_a_payment_in_makes_a_victim_and_the_hold_follows_it(tmp_path):
    store = statement_alone(tmp_path)
    with store:
        rows = whois.rows(store)
        r = max((x for x in rows if x.side == "in"), key=lambda x: x.amount_paise)
        approve.name_victim_payment(store, r.transfer_id, "Test IO")
        pipeline.recompute(store)
        victims = {v.ncrp_ack_no: v for v in store.all("victims")}
        assert STAND_IN_ACK in victims                       # the case's own stand-in victim is still there
        new = next(v for a, v in victims.items() if a != STAND_IN_ACK)
        assert re.fullmatch(r"0000[0-9]{10}", new.ncrp_ack_no)
        assert new.ncrp_ack_no == approve.stand_in_ack(store.case_id, r.transfer_id)   # the same every time
        assert new.name_label == r.other                     # the sender's printed name
        assert new.seed_transfer_ids == [r.transfer_id] and new.loss_gross_paise == r.amount_paise
        assert store.get("entities", r.other_id).party_class == PartyClass.victim
        assert holds(store) == {r.holder: r.amount_paise}
        v = view(store)
        assert gr.victim_known(v)
        shown = gr._shown(v, None, False)
        assert [t.transfer_id for t in shown] == [r.transfer_id]   # the named sender is drawn, the others are not
        assert v.entity_name(r.other_id) == r.other
        assert whois.situation(store)["state"] == "known"

        # a second payment by the same victim: the loss adds up; the hold is what is left of the victim's money in
        # the account (money that already went out is not held), so it lies between the two
        r2 = sorted((x for x in rows if x.side == "in" and x.transfer_id != r.transfer_id),
                    key=lambda x: -x.amount_paise)[0]
        approve.name_victim_payment(store, r2.transfer_id, "Test IO", victim_id=new.victim_id)
        pipeline.recompute(store)
        again = next(v for v in store.all("victims") if v.ncrp_ack_no == new.ncrp_ack_no)
        assert sorted(again.seed_transfer_ids) == sorted([r.transfer_id, r2.transfer_id])
        assert again.loss_gross_paise == r.amount_paise + r2.amount_paise
        assert r.amount_paise <= holds(store)[r.holder] <= r.amount_paise + r2.amount_paise

        # naming it twice is refused; withdrawing both takes the victim and the hold away
        with pytest.raises(ValueError, match="already"):
            approve.name_victim_payment(store, r.transfer_id, "Test IO")
        approve.withdraw_payment(store, r.transfer_id, "Test IO", "not the victim's")
        approve.withdraw_payment(store, r2.transfer_id, "Test IO", "not the victim's")
        pipeline.recompute(store)
        assert {v.ncrp_ack_no for v in store.all("victims")} == {STAND_IN_ACK}
        assert not holds(store)
        assert whois.situation(store)["state"] == "none"


def test_a_payment_given_to_the_case_stand_in_victim(tmp_path):
    """The website's case details give a stand-in NCRP number when none is known: that victim takes the payment."""
    store = statement_alone(tmp_path)
    with store:
        r = max((x for x in whois.rows(store) if x.side == "in"), key=lambda x: x.amount_paise)
        v1 = next(v for v in store.all("victims") if v.ncrp_ack_no == STAND_IN_ACK)
        approve.name_victim_payment(store, r.transfer_id, "Test IO", victim_id=v1.victim_id)
        pipeline.recompute(store)
        (v,) = store.all("victims")
        assert v.seed_transfer_ids == [r.transfer_id] and v.loss_gross_paise == r.amount_paise
        assert store.get("entities", r.other_id).party_class == PartyClass.victim
        assert holds(store) == {r.holder: r.amount_paise}


def test_the_victims_own_statement_a_payment_out_is_named(tmp_path):
    """The statement is the victim's own: the fraud payment is among its payments out. The holder becomes the
    victim's account (never in a layer) and the money is followed to the receiver."""
    store = statement_alone(tmp_path)
    with store:
        r = max((x for x in whois.rows(store) if x.side == "out"), key=lambda x: x.amount_paise)
        approve.name_victim_payment(store, r.transfer_id, "Test IO", label="Victim, own statement")
        pipeline.recompute(store)
        new = next(v for v in store.all("victims") if v.seed_transfer_ids)
        assert new.name_label == "Victim, own statement" and new.seed_transfer_ids == [r.transfer_id]
        holder = store.get("entities", r.holder)
        assert holder.party_class == PartyClass.victim and holder.layer is None


def test_the_website_shows_the_box_and_names_a_payment(tmp_path):
    from web import server as web

    store = statement_alone(tmp_path)
    with store:
        v = view(store)
        plain = web.whois_body(store, v, {"q": "", "side": "in"})
        assert plain["situation"]["state"] == "none" and plain["rows"]      # the search is there at once
        assert not plain["guessed"] and plain["suggest"] == [] and plain["holders"] == []   # no guess unasked
        body = web.whois_body(store, v, {"q": "", "side": "in", "guess": "1"})   # "Guess for me"
        assert body["guessed"] and body["suggest"] and body["holders"]
        assert body["total"] == sum(r.side == "in" for r in whois.rows(store)) and len(body["rows"]) == web.WHOIS_PAGE
        assert all("Rs " not in x for s in body["suggest"] for x in s["reasons"])     # rupee sign on the website
        trail = web.trail_body(v, None)
        assert trail["no_victim"] and "No victim is known" in trail["no_victim"] and trail["graph"]["heads"]
        r = body["suggest"][0]

        class OpenCase:                              # the website's open case, as act() uses it
            pass
        o = OpenCase()
        o.store, o.v = store, v
        out = web.act(o, {"action": "name_victim", "by": "Test IO", "transfer_id": r["id"], "label": "Asha"})
        assert "Asha" in out["message"]
        v = view(store)
        assert web.trail_body(v, None)["no_victim"] is None
        assert any(x.name_label == "Asha" and x.seed_transfer_ids == [r["id"]] for x in v.victims)
        again = web.whois_body(store, v, {"q": r["utr"]})
        assert again["rows"][0]["confirmed"] and "Asha's payment" in again["rows"][0]["state"]


def test_with_no_victim_each_file_has_its_own_trail(tmp_path):
    """Two statements and no victim: the Trail step offers one trail per file (File 1, File 2, by short name);
    picking one draws only that file's account (uv, 23 Dec)."""
    from web import server as web

    folder = tmp_path / "two" / "case"
    (folder / "statements").mkdir(parents=True)
    for name in ("onspot_small.pdf", "onspot_medium.pdf"):
        shutil.copy(DATA / "onspot" / name, folder / "statements" / name)
    meta = json.loads((DATA / "cases" / "1_simple" / "case_meta.json").read_text(encoding="utf-8"))
    meta.update(case_id="case", ncrp_ack_nos=[STAND_IN_ACK])
    (folder / "case_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    store, _ = pipeline.run_folder(folder, runs_dir=tmp_path / "two" / "runs")
    with store:
        v = view(store)
        files = gr.file_trails(v)
        assert [f["name"].split(":")[0] for f in files] == ["File 1", "File 2"]
        assert {f["full"].rsplit("/", 1)[-1] for f in files} == {"onspot_small.pdf", "onspot_medium.pdf"}
        assert all(len(f["holders"]) == 1 for f in files) and files[0]["holders"] != files[1]["holders"]
        every = web.trail_body(v, None)
        assert every["of"] == "file" and [x["id"] for x in every["victims"]] == [f["id"] for f in files]
        holders = {n["id"] for n in every["graph"]["nodes"] if n["col"] == 2}
        assert holders == files[0]["holders"] | files[1]["holders"]
        one = web.trail_body(v, files[1]["id"])
        assert one["victim"] == files[1]["id"]
        assert {n["id"] for n in one["graph"]["nodes"] if n["col"] == 2} == files[1]["holders"]
        assert all(e["from"] in {n["id"] for n in one["graph"]["nodes"]} for e in one["graph"]["edges"])
