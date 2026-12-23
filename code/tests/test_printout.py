"""Line-printer bank statements (sakshya_trail/printout.py), scored on the on-spot look-alikes' answer keys.

The judges' sample statement is a Bank of India print: columns drawn with | bars, each row wrapped onto 2-3 lines,
Debit and Credit split into Normal / Sweep columns, Cr/Dr balances. data/onspot/ holds two made-up look-alikes with
answer keys (data/build_onspot_statement.py). Every row must come out with its date, direction, amount, balance,
UTR and page; the account, period, opening and closing balance from the print; no balance break; the IMPS payout
that came back paired with its reversal. The same rows printed in two layouts the reader was not built on (one line
a row with Credit before Debit and / dates; wrapped rows whose overflow does not repeat a character) read the same,
and an ordinary column PDF is left to the column reader.

Run: pytest -q tests/test_printout.py
"""

import json
from datetime import date
from pathlib import Path

import pytest

from data import build_onspot_statement as b
from sakshya_trail import pdfread, pipeline, printout, read
from sakshya_trail.contracts import CheckCode, Direction, EvidenceKind, TxnStatus

DATA = Path(__file__).resolve().parents[1] / "data"
ONSPOT = DATA / "onspot"


def _truth(name):
    return json.loads((ONSPOT / f"{name}.truth.json").read_text(encoding="utf-8"))


def _run(tmp_path, pdf: Path | bytes, name="statement.pdf"):
    case = tmp_path / "case"
    case.mkdir()
    meta = json.loads((DATA / "cases" / "1_simple" / "case_meta.json").read_text(encoding="utf-8"))
    meta["case_id"] = "case"
    (case / "case_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (case / name).write_bytes(pdf.read_bytes() if isinstance(pdf, Path) else pdf)
    store, _ = pipeline.run_folder(case, runs_dir=tmp_path / "runs")
    return store


def _rows_match(obs, rows, *, printed, pages=True):
    assert len(obs) == len(rows)
    for o, want in zip(obs, rows, strict=True):
        where = f"row {want['n']}: {want['particulars']}"
        assert o.ts.date().isoformat() == want["date"], where
        assert o.direction == Direction(want["direction"]), where
        assert o.amount_paise == want["amount_paise"], where
        assert o.balance_after_paise == want["balance_paise"], where
        assert (o.utr or "") == want["ref"], where
        assert o.raw["narration"] == want["particulars"][:printed].rstrip(), where   # cut where the print cuts
        if want["kind"] == "upi":
            assert o.counterparty_raw == want["party"]["name"], where
        assert o.source.bbox and o.source.sha256, where
        if pages:
            assert o.source.page == want["page"], where


@pytest.mark.parametrize("name", [s[0] for s in b.SETS])
def test_every_row_of_the_look_alikes_is_read_as_its_answer_key(tmp_path, name):
    t = _truth(name)
    store = _run(tmp_path, ONSPOT / f"{name}.pdf")
    (ev,) = store.all("evidence")
    assert ev.kind == EvidenceKind.statement                          # told from its content, not its folder
    (st,) = store.all("statements")
    assert st.owner_acct == t["account"] and st.layout == read.PRINTOUT_LAYOUT
    assert (st.period_start.isoformat(), st.period_end.isoformat()) == tuple(t["period"])
    assert st.opening_balance_paise == t["opening_balance_paise"]
    assert st.closing_balance_paise == t["closing_balance_paise"]
    obs = sorted(store.all("observations"), key=lambda o: o.row_index)
    _rows_match(obs, t["rows"], printed=48)                          # 33 characters, then 16 repeating one
    assert sum(o.balance_after_paise < 0 for o in obs) == t["counts"]["dr_balances"] > 0
    codes = [c.code for c in store.all("checks")]
    for bad in (CheckCode.BALANCE_BREAK, CheckCode.UNKNOWN_LAYOUT, CheckCode.FILE_UNREADABLE, CheckCode.MODULE_ERROR):
        assert bad not in codes, bad
    rev = [o for o in obs if o.raw["narration"].startswith("REV/")]
    if rev:                                                          # the payout that came back: both move no money
        (r,) = rev
        paid = [o for o in obs if o.reversal_pair_id == r.reversal_pair_id and o is not r]
        assert r.status == TxnStatus.reversed and len(paid) == 1 and paid[0].utr == r.utr
    assert codes.count(CheckCode.REVERSAL_UNPAIRED) == 1             # A01IMPSREV gives back no payout of this print


def _variant(t, *, wrap: bool, credit_first: bool, repeat: bool) -> bytes:
    """The answer key's rows printed in another line-printer layout (made-up, like the key)."""
    rows = []
    for r in t["rows"]:
        d = date.fromisoformat(r["date"]).strftime("%d/%m/%Y")
        amt = b.indian(r["amount_paise"])
        dr, cr = (amt, "") if r["direction"] == "debit" else ("", amt)
        a, z = (cr, dr) if credit_first else (dr, cr)
        bal = b.indian(abs(r["balance_paise"])) + (" Cr" if r["balance_paise"] >= 0 else " Dr")
        s = r["particulars"]
        if wrap:
            rows += [f"|{d}|{s[:28]:<28}|{a:>14}|{z:>14}|", f"|{bal:>18}|"]
            if len(s) > 28:
                rows.append(" " * 10 + (s[27:44] if repeat else s[28:44]))
        else:
            rows.append(f"|{d}|{s[:52]:<52}|{a:>14}|{z:>14}|{bal:>18}|")
    first, second = ("Credit", "Debit") if credit_first else ("Debit", "Credit")
    head = (["-" * 62, f"|   Date   |   Narration                |{first:>14}|{second:>14}|", "| Balance          |",
             "-" * 62] if wrap else
            ["-" * 125, f"|   Date   |   Narration{' ' * 41}|{first:>14}|{second:>14}|      Balance     |", "-" * 125])
    start, end = (date.fromisoformat(x).strftime("%d-%m-%Y") for x in t["period"])
    top = ["   SYNTHETIC TEST BANK", "   Account No : 999200009901", f"   For the period {start} to {end}"]
    pages, per = [], 70
    for k in range(0, len(rows), per):
        body = rows[k:k + per]
        pages.append(([*top, ""] if not k else []) + head + body + [f"   Page {len(pages) + 1}"])
    return b.pdf(pages, "Synthetic variant statement - made-up data")


@pytest.mark.parametrize(("wrap", "credit_first", "repeat"), [(False, True, False), (True, False, False),
                                                              (True, True, True)])
def test_the_same_rows_in_layouts_it_was_not_built_on_read_the_same(tmp_path, wrap, credit_first, repeat):
    t = _truth("onspot_small")
    store = _run(tmp_path, _variant(t, wrap=wrap, credit_first=credit_first, repeat=repeat))
    (st,) = store.all("statements")
    assert st.owner_acct == "999200009901" and st.layout == read.PRINTOUT_LAYOUT
    obs = sorted(store.all("observations"), key=lambda o: o.row_index)
    _rows_match(obs, t["rows"], printed=44 if wrap else 52, pages=False)
    assert CheckCode.BALANCE_BREAK not in [c.code for c in store.all("checks")]


def test_an_ordinary_column_pdf_is_left_to_the_column_reader():
    pdf = (DATA / "incoming" / "6_deep_layers" / "statements" / "M1_indian.pdf").read_bytes()
    assert printout.table(pdfread.load(pdf), parse_date=read.parse_ts, paise=read.paise) is None


def test_a_statement_longer_than_two_hundred_pages_is_read_whole():
    assert pdfread.MAX_PAGES >= 1000          # the judges' sample has 249 pages; text pages are cheap to read


def test_the_bank_codes_before_and_after_a_rail_name_still_give_its_utr():
    cases = {"UNAWBNEFT/BKID699102374095/KSBK/M B ENTERPRISES": ("NEFT", "BKID699102374095"),
             "E01UPI/108640571233/120226/TC": ("UPI", "108640571233"),
             "REV/IMPSUAIB/656392180516/11-02-2026 16:18:37": ("IMPS", "656392180516"),
             "UPI/139099603082/CR/SALMAN/YESB/719740235/d4N": ("UPI", "139099603082")}
    for text, (rail, utr) in cases.items():
        n = read.parse_narration(text, Direction.credit)
        assert (n.txn_type.value, n.utr) == (rail, utr), text
    assert read.parse_narration("UPI/139099603082/CR/SALMAN/YESB/7", Direction.credit).party == "SALMAN"
    assert read._REVERSAL.search("A01IMPSREV/603480503550/190226") and read._REVERSAL.search("REV/IMPSUAIB/6")
    assert not read._REVERSAL.search("UPI/139099603082/CR/REVATI/YESB/7")
