"""Case 7_printout_mule (data/build_case7_printout.py): a mule's line-printer statement hides three victims' money.

The layer-1 mule's statement is a made-up print in the judges' Bank of India sweep-account layout (17 pages, 439 rows,
dates only, each row on 2-3 printed lines); the victims' payments and the two onward payments are 5 of its rows.
The case waits in data/incoming/7_printout_mule/ with no case_meta.json; what the officer types is kept in
data/truth/7_printout_mule.case_meta.json. M1's row-by-row answer key is data/truth/7_printout_mule.m1_rows.json.

What is checked:
  - the builder rebuilds the case and its truth files byte for byte;
  - the case keeps its own FIR, acknowledgement numbers, accounts and UTRs (none from cases 1 to 6);
  - the print has the judges' layout, every balance in it follows from the amounts, and the hand-worked split
    holds for it (victim money is only ever in the account between the trail rows);
  - the split engine, fed every row of the three statements, gives the holds, composition, shares and notice
    worked by hand under both rules (no reader needed);
  - the pipeline, run on the case as the website will, reads the print row for row (sakshya_trail/printout.py)
    and gives the same figures, with the planted checks and no other warning.

Run: pytest -q tests/test_case7_printout.py
"""

import json
import re
import shutil
from collections import Counter
from datetime import date, datetime, time
from pathlib import Path

import pdfplumber
import pytest

from data import build_case7_printout as b
from sakshya_trail import pipeline
from sakshya_trail.contracts import (
    IST,
    CaseMeta,
    Entity,
    PartyClass,
    Severity,
    Source,
    Statement,
    Transfer,
    TruthFile,
    Victim,
)
from sakshya_trail.split import engine

DATA = Path(__file__).resolve().parents[1] / "data"
CASES, TRUTH, INCOMING = DATA / "cases", DATA / "truth", DATA / "incoming"
CASE = INCOMING / b.CASE_ID
TRUTH_FILES = [f"{b.CASE_ID}.json", f"{b.CASE_ID}.sources.json", f"{b.CASE_ID}.expected_checks.json",
               f"{b.CASE_ID}.case_meta.json", f"{b.CASE_ID}.m1_rows.json"]
OTHERS = ["1_simple", "2_mistakes_in_xl", "3_distorted_image", "4_messy_files", "5_holds_and_links"]
RULES = ("sequence", "pro_rata")


def _truth(name=f"{b.CASE_ID}.json"):
    return json.loads((TRUTH / name).read_text(encoding="utf-8"))


def _key() -> dict:
    return _truth(f"{b.CASE_ID}.m1_rows.json")


def _files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def _paise(rupees) -> int:
    return round(rupees * 100)


# ---------------------------------------------------------------- the files

def test_the_builder_rebuilds_the_committed_case_byte_for_byte(tmp_path):
    for k in ("one", "two"):
        b.build(tmp_path / k / "incoming", tmp_path / k / "truth")
    one, two = _files(tmp_path / "one"), _files(tmp_path / "two")
    assert one == two, "two builds differ"
    assert _files(tmp_path / "one" / "incoming" / b.CASE_ID) == _files(CASE), "the committed case differs from a build"
    for name in TRUTH_FILES:      # truth files are text to git: a Windows checkout may give them CRLF line ends
        built, kept = ((p / name).read_bytes().replace(b"\r\n", b"\n") for p in (tmp_path / "one" / "truth", TRUTH))
        assert built == kept, name


def test_it_waits_in_incoming_with_its_meta_in_the_truth_folder():
    assert not (CASE / "case_meta.json").exists(), "the website writes case_meta.json, not the builder"
    assert not (CASES / b.CASE_ID).exists(), "the case is opened from data/incoming, not built into data/cases"
    assert sorted(p.name for p in CASE.iterdir()) == ["complaints", "statements", "trail_report"]
    meta = CaseMeta.model_validate(_truth(f"{b.CASE_ID}.case_meta.json"))
    assert (meta.case_id, meta.fir_no, meta.fir_year, str(meta.fir_date)) == (b.CASE_ID, "0309", 2026, "2026-12-19")
    assert sorted(meta.ncrp_ack_nos) == sorted(p.stem for p in (CASE / "trail_report").iterdir())
    assert sorted(meta.ncrp_ack_nos) == sorted(p.stem for p in (CASE / "complaints").iterdir())
    others = [CaseMeta.model_validate_json((CASES / c / "case_meta.json").read_text(encoding="utf-8"))
              for c in OTHERS] + [CaseMeta.model_validate(_truth("6_deep_layers.case_meta.json"))]
    six = others[-1]
    assert (meta.police_station, meta.district, meta.state, meta.io_name, meta.io_rank) == (
        six.police_station, six.district, six.state, six.io_name, six.io_rank)
    assert meta.fir_no not in {m.fir_no for m in others}
    assert not set(meta.ncrp_ack_nos) & {a for m in others for a in m.ncrp_ack_nos}
    mine = {p["account_or_upi"] for p in _truth()["party_classes"]}
    theirs = {p["account_or_upi"] for c in [*OTHERS, "6_deep_layers"] for p in _truth(f"{c}.json")["party_classes"]}
    assert not mine & theirs, "no account is shared with cases 1 to 6"
    utrs = {t["utr"] for t in _truth()["transfers"]}
    assert not utrs & {t["utr"] for c in [*OTHERS, "6_deep_layers"] for t in _truth(f"{c}.json")["transfers"]}
    assert not utrs & {x["ref"] for x in _key()["rows"] if x["class"] != "trail"}, "a noise row reuses a trail UTR"


def test_the_truth_files_are_valid():
    truth = TruthFile.model_validate(_truth())
    files = {p.relative_to(CASE).as_posix() for p in CASE.rglob("*") if p.is_file()}
    assert {f.file for f in truth.file_kinds} == files
    assert set(_truth(f"{b.CASE_ID}.sources.json")["files"]) == files
    ex = _truth(f"{b.CASE_ID}.expected_checks.json")
    assert ex["boxes"]["total"] == 8 <= 10
    assert {c["code"] for c in ex["planted"]} == {p.expect_check.value for p in truth.planted} == {
        "OVERDRAFT", "OTHER_MONEY", "NOT_IN_REPORT", "REVERSAL_UNPAIRED"}
    assert [h.hold_paise for h in truth.splits.sequence.holds] == [h.hold_paise for h in truth.splits.pro_rata.holds]


# ---------------------------------------------------------------- the print and the hand-worked numbers

def test_the_print_has_the_judges_layout():
    key = _key()
    rows = key["rows"]
    assert 15 <= key["pages"] <= 40 and 300 <= len(rows) <= 600
    assert key["account"] == b.H["m1"] and key["layout"] == "boi_sweep_statement"
    pages = b.m1_builder().lines()
    assert len(pages) == key["pages"]
    for x in rows:
        first = pages[x["page"] - 1][x["line"] - 1]
        day = date.fromisoformat(x["date"]).strftime("%d-%m-%Y")
        amount = f"{x['amount_paise'] // 100}.{x['amount_paise'] % 100:02d}"        # no commas
        assert first.startswith(f"|{day}|{x['particulars'][:33]}"), x["n"]
        assert first.rstrip("|").split("|")[4 if x["direction"] == "debit" else 6].strip() == amount, x["n"]
        bal = b.onspot.indian(x["balance_paise"]) + (" Cr" if x["balance_paise"] >= 0 else " Dr")
        nxt = pages[x["page"] - 1][x["line"]] if x["line"] < len(pages[x["page"] - 1]) else pages[x["page"]][0]
        assert nxt.strip() == f"|{bal:>18}|".strip(), x["n"]                   # the balance on the next line
    assert key["counts"]["wrapped"] > 0.9 * len(rows), "most rows print on three lines"
    assert key["counts"]["dr_balances"] > 0
    kinds = Counter(x["kind"] for x in rows)
    assert {"upi", "imps", "neft", "imps_reversal", "upi_return", "interest"} <= set(kinds)
    trail = [x for x in rows if x["class"] == "trail"]
    assert [(x["trail"], x["ref"], x["amount_paise"]) for x in trail] == [
        ("V1 pays M1", b.H["u1"], 6_000_000), ("V2 pays M1", b.H["u2"], 4_000_000), ("M1 to M2", b.H["u12"], 5_000_000),
        ("V3 pays M1", b.H["u3"], 5_000_000), ("M1 to M3", b.H["u13"], 6_000_000)]
    assert all(len(x["particulars"]) <= 48 for x in trail), "a trail row's particulars print whole"
    # the PDF's own text layer carries each trail row (pdfplumber squeezes runs of spaces)
    with pdfplumber.open(CASE / b.M1_FILE) as pdf:
        assert len(pdf.pages) == key["pages"]
        for x in trail:
            text = {re.sub(r" +", " ", ln) for ln in pdf.pages[x["page"] - 1].extract_text().splitlines()}
            assert re.sub(r" +", " ", pages[x["page"] - 1][x["line"] - 1]) in text, x["trail"]
        assert "Fisb (Smart Car" in pdf.pages[0].extract_text()


def test_every_balance_in_the_print_follows_from_the_amounts():
    key = _key()
    bal = key["opening_balance_paise"]
    for x in key["rows"]:
        bal += x["amount_paise"] if x["direction"] == "credit" else -x["amount_paise"]
        assert bal == x["balance_paise"], x["n"]
        assert x["date"] >= key["period"][0] and x["date"] <= key["period"][1]
    assert bal == key["closing_balance_paise"]
    assert [x["date"] for x in key["rows"]] == sorted(x["date"] for x in key["rows"])


def test_the_print_keeps_victim_money_between_the_trail_rows_only():
    """What the hand-working assumes: before V1's payment M1 holds only its own money, in credit (the overdraft
    repaid); from then on the only debits are the two onward payments, each smaller than the victim money in the
    account; no trail row sits next to another (one day's rows share a date, so their order decides nothing)."""
    rows = _key()["rows"]
    first = next(i for i, x in enumerate(rows) if x["class"] == "trail")
    assert rows[first]["ref"] == b.H["u1"]
    assert min(x["balance_paise"] for x in rows[:first]) < 0 < rows[first - 1]["balance_paise"]
    later = [x for x in rows[first:] if x["direction"] == "debit"]
    assert [x["ref"] for x in later] == [b.H["u12"], b.H["u13"]]
    assert all(x["balance_paise"] > 0 for x in rows[first:])
    trail = [i for i, x in enumerate(rows) if x["class"] == "trail"]
    assert all(j - i > 1 for i, j in zip(trail, trail[1:], strict=False))


def test_the_hand_worked_numbers_add_up():
    """1,50,000 paid in = 30,000 cashed out + 75,000 exact holds + 45,000 ceiling, under both rules and per victim."""
    holds = {k: r for k, (r, _) in b.HOLDS.items()}
    exact = [k for k, (_, kind) in b.HOLDS.items() if kind == "exact"]
    assert sum(b.PAID_IN.values()) == 150000 == 30000 + sum(holds.values())
    for rule, comp in b.COMPOSITION.items():
        assert {k: sum(v.values()) for k, v in comp.items()} == holds, rule
        shares = {v: sum(comp[k].get(v, 0) for k in exact) for v in b.PAID_IN}
        assert shares == b.SHARES[rule], rule
        for v, paid in b.PAID_IN.items():                 # every victim's rupee is held, up to, or cashed out
            assert paid == shares[v] + comp["m4"].get(v, 0) + b.CASHED[rule].get(v, 0), (rule, v)
        assert all(b.SHARES[rule][v] <= b.PAID_IN[v] for v in b.PAID_IN), "no share above the loss"
    assert b.NOTICE == ("m4", sum(b.COMPOSITION["sequence"]["m4"].values()))
    assert b.SHARES["sequence"] != b.SHARES["pro_rata"]
    assert b.ACTION_ORDER == sorted(b.HOLDS, key=lambda k: -b.HOLDS[k][0])


# ---------------------------------------------------------------- the split engine on every row (no reader)

def _split_inputs():
    """Every row of the three statements as the trail step would hand them to the split: M1's rows at 00:00 of their
    date (the print gives dates only) in printed order, M2's and M3's at their times, M3 -> M4 and M2's ATM cash."""
    key = _key()
    case = b.CASE_ID
    acct = {k: b.H[k] for k in ("m1", "m2", "m3", "m4")}
    names = {b.H["u1"]: "v1", b.H["u2"]: "v2", b.H["u3"]: "v3", b.H["u12"]: "m2", b.H["u13"]: "m3"}

    def src(file, row, page=None):
        return Source(evidence_id=f"E-{file}", file=file, sha256="0" * 64, page=page, row=row)

    def tr(tid, utr, frm, to, paise, ts, row, source, exit_type=None):
        return Transfer(transfer_id=tid, case_id=case, utr=utr, from_entity=frm, to_entity=to, amount_paise=paise,
                        ts=ts, ts_ref=None, txn_type="ATM" if exit_type else "IMPS", exit_type=exit_type, status="ok",
                        order_key=(ts, row), obs_ids=[], sources=[source], layer=None, layer_source=None,
                        report_row_kind=None, report_disputed_paise=None, trail_report_match="not_in_report",
                        seen_in="statement_only")

    out = []
    for x in key["rows"]:
        ts = datetime.combine(date.fromisoformat(x["date"]), time.min, IST)
        other = names.get(x["ref"])
        other = b.H[other] if other else f"unknown:r{x['n']}"
        frm, to = (acct["m1"], other) if x["direction"] == "debit" else (other, acct["m1"])
        tid = f"T{x['ref']}" if other != f"unknown:r{x['n']}" else f"S-r{x['n']}"
        out.append(tr(tid, x["ref"] or None, frm, to, x["amount_paise"], ts, x["n"], src(b.M1_FILE, x["line"],
                                                                                         x["page"])))
    for file, tx, rows in ((b.M2_FILE, b.M2_TX, b._std_rows("m2", b.M2_OPENING, b.M2_TX, False)),
                           (b.M3_FILE, b.M3_TX, b._std_rows("m3", b.M3_OPENING, b.M3_TX, True))):
        for t, narration, ref, dr, _cr, _ in tx:
            ts = datetime.strptime(t, "%d-%m-%Y %H:%M:%S").replace(tzinfo=IST)
            row = b._row_of(rows, narration)
            if narration.startswith("ATM"):
                out.append(tr(f"X-{acct['m2']}-atm", None, acct["m2"], "atm:BARB0712", _paise(dr), ts, row,
                              src(file, row), exit_type="atm"))
            elif ref == b.H["u34"]:
                out.append(tr(f"T{ref}", ref, acct["m3"], acct["m4"], _paise(dr), ts, row, src(file, row)))
    victims = [Victim(victim_id=f"V{i}", case_id=case, name_label=f"Victim {i}", complaint_evidence_id=None,
                      ncrp_ack_no=b.H[f"ack{i}"], state="Uttarakhand", loss_gross_paise=_paise(b.PAID_IN[f"V{i}"]),
                      loss_net_paise=_paise(b.PAID_IN[f"V{i}"]), loss_reasons=[], already_restored_paise=0,
                      seed_transfer_ids=[f"T{b.H[f'u{i}']}"]) for i in (1, 2, 3)]
    entities = [Entity(entity_id=b.H[k], accounts=[b.H[k]], upi_ids=[], names=[],
                       bank=(b.VICTIMS[k][1] if k in b.VICTIMS else b.BANKS[k][0]),
                       party_class="victim" if k in b.VICTIMS else "mule", layer=None, party_class_conf=1.0,
                       linked_by_utrs=[]) for k in ("v1", "v2", "v3", "m1", "m2", "m3", "m4")]
    statements = [Statement(statement_id="S-m1", evidence_id=f"E-{b.M1_FILE}", owner_acct=acct["m1"],
                            bank="Bank of India", period_start=key["period"][0], period_end=key["period"][1],
                            opening_balance_paise=0, closing_balance_paise=key["closing_balance_paise"],
                            row_count=len(key["rows"]), layout="unknown")]
    for k, opening, tx in (("m2", b.M2_OPENING, b.M2_TX), ("m3", b.M3_OPENING, b.M3_TX)):
        statements.append(Statement(statement_id=f"S-{k}", evidence_id=f"E-{k}", owner_acct=acct[k],
                                    bank=b.BANKS[k][0], period_start="2026-12-14", period_end="2026-12-20",
                                    opening_balance_paise=_paise(opening), closing_balance_paise=_paise(tx[-1][5]),
                                    row_count=len(tx), layout="unknown"))
    return out, victims, entities, statements


@pytest.mark.parametrize("rule", RULES)
def test_the_split_engine_gives_the_hand_worked_numbers_from_every_row(rule):
    transfers, victims, entities, statements = _split_inputs()
    splits, shares, notices, checks = engine.run_with_checks(transfers, victims, entities, statements, rule,
                                                             case_id=b.CASE_ID)
    key = {b.H[k]: k for k in b.HOLDS}
    assert {key.get(a.entity_id, a.entity_id): (a.hold_paise, a.hold_kind.value) for a in splits if a.hold_paise} \
        == {k: (_paise(r), kind) for k, (r, kind) in b.HOLDS.items()}
    comp = {key[a.entity_id]: {c.source: c.amount_paise for c in a.composition if c.source.startswith("V")}
            for a in splits if a.entity_id in key}
    assert comp == {k: {v: _paise(x) for v, x in c.items()} for k, c in b.COMPOSITION[rule].items()}
    assert {s.victim_id: s.total_paise for s in shares} == {v: _paise(x) for v, x in b.SHARES[rule].items()}
    assert {s.victim_id: s.cashed_out_paise for s in shares if s.cashed_out_paise} == {
        v: _paise(x) for v, x in b.CASHED[rule].items()}
    assert [(n.entity_id, n.ceiling_paise) for n in notices] == [(b.H[b.NOTICE[0]], _paise(b.NOTICE[1]))]
    assert not [k.message for k in checks if k.severity == Severity.serious]
    codes = Counter(k.code.value for k in checks if k.severity != Severity.info)
    assert codes == Counter({"OTHER_MONEY": 1}), codes
    assert [k.entity_ids for k in checks if k.code.value == "OVERDRAFT"] == [[b.H["m1"]]]
    m1 = next(a for a in splits if a.entity_id == b.H["m1"])
    assert m1.observed_balance_paise == _key()["closing_balance_paise"]


# ---------------------------------------------------------------- the pipeline on the case (needs the reader)

@pytest.fixture(scope="module")
def read_case(tmp_path_factory):
    """The case opened as the website will (folder + the officer's case_meta.json), read by the pipeline, its
    proposed victim payments confirmed (as the officer does at Approve)."""
    case = tmp_path_factory.mktemp("cases") / b.CASE_ID
    shutil.copytree(CASE, case)
    shutil.copy(TRUTH / f"{b.CASE_ID}.case_meta.json", case / "case_meta.json")
    store, _ = pipeline.run_folder(case, tmp_path_factory.mktemp("runs"))
    pipeline.confirm_proposed_seeds(store, "Inspector Test Officer")
    res = pipeline.recompute(store)
    yield store, res
    store.close()


def test_the_pipeline_reads_the_print_row_for_row(read_case):
    store, _ = read_case
    key = _key()
    st = [s for s in store.all("statements") if s.owner_acct == b.H["m1"]]
    assert [(s.opening_balance_paise, s.closing_balance_paise) for s in st] == [(0, key["closing_balance_paise"])]
    rows = sorted((o for o in store.all("observations") if o.kind.value == "statement"
                   and o.statement_owner == b.H["m1"]), key=lambda o: (o.ts, o.row_index or 0))
    assert len(rows) == len(key["rows"])
    got = [(o.ts.date().isoformat(), o.direction.value, o.amount_paise, o.balance_after_paise) for o in rows]
    assert got == [(x["date"], x["direction"], x["amount_paise"], x["balance_paise"]) for x in key["rows"]]
    utrs = {o.utr for o in rows if o.utr}
    assert {b.H[k] for k in ("u1", "u2", "u3", "u12", "u13")} <= utrs


def test_the_trail_draws_eight_boxes_in_three_mule_layers(read_case):
    store, _ = read_case
    ents = {e.entity_id: e for e in store.all("entities")}
    assert sorted(e for e, x in ents.items() if x.party_class == PartyClass.victim) == [b.H["v1"], b.H["v2"],
                                                                                        b.H["v3"]]
    assert {b.H[k]: ents[b.H[k]].layer for k in ("m1", "m2", "m3", "m4")} == {
        b.H["m1"]: 1, b.H["m2"]: 2, b.H["m3"]: 2, b.H["m4"]: 3}
    assert all(ents[b.H[k]].party_class == PartyClass.mule for k in ("m1", "m2", "m3", "m4"))
    assert ents["atm:BARB0712"].party_class == PartyClass.cashout_point
    pays = {t.utr: (t.from_entity, t.to_entity, t.amount_paise) for t in store.all("transfers") if t.utr}
    for t in _truth()["transfers"]:
        assert pays[t["utr"]] == (t["from"], t["to"], t["amount_paise"]), t["utr"]


def test_the_pipeline_gives_the_holds_and_shares_worked_by_hand(read_case):
    _, res = read_case
    truth = _truth()
    names = {b.H[k]: k for k in b.HOLDS}
    for rule, want in truth["splits"].items():
        got = {(a.entity_id, a.hold_paise, a.hold_kind.value) for a in res.splits[rule] if a.hold_paise}
        assert got == {(h["account_or_upi"], h["hold_paise"], h["hold_kind"]) for h in want["holds"]}, rule
        comp = {names[a.entity_id]: {c.source: c.amount_paise for c in a.composition if c.source.startswith("V")}
                for a in res.splits[rule] if a.entity_id in names}
        assert comp == {k: {v: _paise(x) for v, x in c.items()} for k, c in b.COMPOSITION[rule].items()}, rule
        assert {(s.victim_id, s.total_paise) for s in res.shares[rule]} == {
            (s["victim_id"], s["total_paise"]) for s in want["shares"]}, rule
        assert {(n.entity_id, n.ceiling_paise) for n in res.notices[rule]} == {
            (n["account_or_upi"], n["ceiling_paise"]) for n in truth["next_notices"]}, rule
    assert not [k.message for k in res.checks if k.severity == Severity.serious]


def test_the_planted_checks_fire(read_case):
    store, res = read_case
    ex = {c["code"]: c for c in _truth(f"{b.CASE_ID}.expected_checks.json")["planted"]}
    by_code: dict[str, list] = {}
    for k in res.checks:
        by_code.setdefault(k.code.value, []).append(k)
    for code in ex:
        assert code in by_code, code
        assert any(s.file == b.M1_FILE for k in by_code[code] for s in k.sources), code
    assert {k.code.value for k in res.checks if k.severity != Severity.info} == set(ex) - {"OVERDRAFT"}
    assert len(by_code["NOT_IN_REPORT"]) == ex["NOT_IN_REPORT"]["checks"]
    trail_utrs = {t["utr"] for t in _truth()["transfers"]}
    assert not [k for k in by_code["NOT_IN_REPORT"] if any(f"T{u}" in k.transfer_ids for u in trail_utrs)]
    assert {(k.observed["other_paise"], len(k.transfer_ids)) for k in by_code["OTHER_MONEY"]} == {
        (ex["OTHER_MONEY"]["paise"], ex["OTHER_MONEY"]["credits"])}
    paired = [k for k in store.all("checks") if k.code.value == "REVERSED_OR_FAILED"]
    assert [sorted(s.row for s in k.sources) for k in paired] == [
        sorted(r["line"] for r in _truth(f"{b.CASE_ID}.expected_checks.json")["info_expected"][0]["rows"])]


def test_the_whole_trail_is_drawn_at_once(read_case):
    """The print's hundreds of UPI senders name no account and are never boxes, so they do not make the 8-box trail
    'too large' (it was drawn one victim at a time)."""
    from app import case as cs
    from app import graph

    store, _ = read_case
    v = cs.load(store, store.get("case_meta", store.case_id))
    assert not graph.too_large(v)
    assert graph.dot(v).count("->") >= 6
