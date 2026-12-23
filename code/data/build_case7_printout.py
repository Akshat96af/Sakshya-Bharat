"""Builds case 7_printout_mule into data/incoming/ and its truth files (synthetic data only).

    python data/build_case7_printout.py      (from code/)

Why this case: on 23 Dec 2026 the judges handed out one mule account's Bank of India "SWEEP FACILITY ACCOUNTS
STATEMENTS" print (it names a real person and is not in the repo) and said a different statement will be given for
the on-spot results. Case 7 puts that layout into a small trail: the layer-1 mule's statement is a made-up print in
the same layout, drawn by data/build_onspot_statement.py (its Builder rows and its page renderer, imported, not
changed): the victims' three payments and the two onward payments are 5 of its 439 rows.

The case is not written to data/cases/: it goes to data/incoming/7_printout_mule/ (complaints/, statements/,
trail_report/) with no case_meta.json, as case 6 does. What the officer types in "Open a new case" is kept in
data/truth/7_printout_mule.case_meta.json (a valid CaseMeta). M1's print has its own row-by-row answer key,
data/truth/7_printout_mule.m1_rows.json (date, particulars, kind, amount, balance, page and printed line of every
row): the case truth file cannot hold it (the scorer names a statement row by file and line only, and a 17-page
print repeats every line number).

The trail drawing has 8 boxes (3 victims, 4 mule accounts, 1 exit):
  V1, V2, V3 --UPI--> M1 (Bank of India, layer 1, the print) --IMPS--> M2 (Bank of Baroda, layer 2, CSV) --> ATM
                                                              --IMPS--> M3 (Kotak, layer 2, XLSX) --IMPS--> M4
  M4 (Punjab National Bank, layer 3) has no statement: its hold is a ceiling with a next-bank notice.

The story (a part-time "task" job on Telegram and WhatsApp; every name, account, UTR and amount is invented):
  15 Dec 2026: V1 (SBI 999100000508) pays M1 Rs 60,000 by UPI at 10:12; V2 (HDFC 999100000509) Rs 40,000 at 13:47.
               M1 sends M2 Rs 50,000 by IMPS (the report: 15:02). M2 takes Rs 30,000 from an ATM at 17:25.
  16 Dec 2026: V3 (ICICI 999100000510) pays M1 Rs 50,000 at 11:05. M1 sends M3 Rs 60,000 by IMPS (13:15).
               M3 sends M4 Rs 45,000 by IMPS at 15:05. The bank marks a debit freeze on M1 that evening.
M1's print (Bank of India 999200000901, period 10 Aug to 21 Dec 2026, opening Rs 0, dates only, no times):
  - 10 Aug to 14 Dec, before any victim money: four test pings of Rs 10-11 and three tiny payouts; three bursts of
    small UPI credits from many senders, paid out by IMPS and NEFT whenever the balance passes a threshold; one
    payout in the second burst overdraws the account (a stretch of Dr balances until credits bring it back); an
    IMPS payout of the first burst comes back the next day (REV/IMPSUAIB, same UTR) and an A01IMPSREV credit
    follows; two UPI returns (E01UPI); the quarter's interest (SBInt.Pd) on 3 Nov.
  - 15 and 16 Dec: small UPI credits keep arriving; among them the three victims' payments and the two IMPS payouts
    to M2 and M3, each with its UTR in the narration. No other debit. A trail row never sits next to another trail
    row, so the order of one day's rows (the print gives no times) decides nothing about whose money moved.
  - 17 to 21 Dec: credits only (the debit freeze): small UPI credits, two UPI returns, Re 1 pings.
M2 (Bank of Baroda 999200000902, own 1,800, CSV): from M1 50,000; ATM 30,000 at BARB0712 Haridwar.
M3 (Kotak Mahindra Bank 999200000903, own 950, XLSX): from M1 60,000; to M4 45,000.
M4 (Punjab National Bank 999200000904): from M3 45,000; no statement.

Worked by hand (the split's rules, split/engine.py: every debit takes victim money first, then other money, then the
holder's own money last; sequence takes the most recent victim money first; pro-rata shares each debit among the
victims in proportion to what each has in the account, by largest remainder). Before 15 Dec M1 holds only its own
money (the overdraft is repaid by 14 Dec); credits from unknown senders after V1's payment are other money and are
never given to a victim; no debit leaves M1 after 16 Dec. So only these six payments move victim money:
  Sequence: M1 holds V1 60,000, V2 40,000. To M2 50,000 = V2 40,000 + V1 10,000; M1 keeps V1 50,000. V3 50,000
     arrives. To M3 60,000 = V3 50,000 + V1 10,000; M1 keeps V1 40,000.
     M2 holds V1 10,000, V2 40,000 (V2 the most recent): ATM 30,000 = V2 30,000; keeps V1 10,000 + V2 10,000.
     M3 holds V1 10,000, V3 50,000 (V3 the most recent): to M4 45,000 = V3 45,000; keeps V1 10,000 + V3 5,000.
     M4: V3 45,000, up to (ceiling).
     Shares (exact holds only): V1 40,000 + 10,000 + 10,000 = 60,000 (all of V1's loss); V2 10,000; V3 5,000.
     Cashed out: V2 30,000. Ceiling: V3 45,000.
  Pro-rata: to M2 50,000 of V1 60,000 + V2 40,000 = V1 30,000 + V2 20,000; M1 keeps V1 30,000, V2 20,000. With
     V3 50,000 M1 holds 1,00,000; to M3 60,000 = V1 18,000 + V2 12,000 + V3 30,000; M1 keeps V1 12,000, V2 8,000,
     V3 20,000. M2 (V1 30,000, V2 20,000): ATM 30,000 = V1 18,000 + V2 12,000; keeps V1 12,000, V2 8,000.
     M3 (V1 18,000, V2 12,000, V3 30,000): to M4 45,000 = V1 13,500 + V2 9,000 + V3 22,500; keeps V1 4,500,
     V2 3,000, V3 7,500. M4: V1 13,500, V2 9,000, V3 22,500 (ceiling).
     Shares: V1 12,000 + 12,000 + 4,500 = 28,500; V2 8,000 + 8,000 + 3,000 = 19,000; V3 20,000 + 7,500 = 27,500.
     Cashed out: V1 18,000, V2 12,000.
  Holds (both rules): M1 40,000, M2 20,000, M3 15,000 exact; M4 up to 45,000; next-bank notice for M4: the 45,000
     that arrived. Where to act first (amount first, ceilings too): M4, M1, M2, M3.
  Money kept whole: 1,50,000 paid in = 30,000 cashed out + 75,000 exact holds + 45,000 ceiling (no money paid back).
tests/test_case7_printout.py checks these figures by feeding every row of the three statements to the split engine,
and by running the pipeline on the case (sakshya_trail/printout.py reads the print). A second person must still
check this working (PLAN section 8).
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # run as a script from anywhere
from data import build_onspot_statement as onspot  # noqa: E402
from data import pdfmake as pm  # noqa: E402
from data.build_handmade_cases import (  # noqa: E402
    COMPLAINT_COLUMNS,
    COMPLAINT_TITLE,
    HERE,
    SHOWN_TRUTH,
    SYNTHETIC,
    _exit,
    _meta,
    _money,
    _save_xlsx,
    _trail_report,
    _write_csv,
)
from data.build_test_sets import _plain, _row_of  # noqa: E402
from sakshya_trail.contracts import CaseMeta, TruthFile  # noqa: E402

CASE_ID = "7_printout_mule"
FIR = "0309"
FIR_DATE = "2026-12-19"
SEED = 7
INCOMING = HERE / "incoming"
H = {"v1": "999100000508", "v2": "999100000509", "v3": "999100000510",
     "m1": "999200000901", "m2": "999200000902", "m3": "999200000903", "m4": "999200000904",
     "ack1": "31511260000508", "ack2": "31511260000509", "ack3": "31511260000510",
     "u1": "635015100508", "u2": "635015130509", "u3": "635016110510",     # the victims' UPI payments to M1
     "u12": "635015150912", "u13": "635016130913", "u34": "635016150934"}
BANKS = {"m1": ("Bank of India", "SYNTHETIC HOLDER THIRTY ONE"),
         "m2": ("Bank of Baroda", "SYNTHETIC HOLDER THIRTY TWO"),
         "m3": ("Kotak Mahindra Bank", "SYNTHETIC HOLDER THIRTY THREE"),
         "m4": ("Punjab National Bank", "SYNTHETIC HOLDER THIRTY FOUR")}
VICTIMS = {"v1": ("Victim 1", "State Bank of India", "SBIN"), "v2": ("Victim 2", "HDFC Bank", "HDFC"),
           "v3": ("Victim 3", "ICICI Bank", "ICIC")}
SUB_CATEGORY = "Online Job Fraud / Task Scam"
M1_FILE, M2_FILE, M3_FILE = "statements/M1_bankofindia.pdf", "statements/M2_baroda.csv", "statements/M3_kotak.xlsx"
OPENED, PRINTED = date(2026, 8, 10), date(2026, 12, 21)
D15, D16 = date(2026, 12, 15), date(2026, 12, 16)
ATM_PLACE = "BARB0712 / Haridwar"

# The trail rows in M1's print: (key, day, position among that day's rows, particulars, rupees, debit)
M1_TRAIL = [("u1", D15, 7, f"UPI/{H['u1']}/CR/VICTIM/SBIN/victim1sy/task", 60000, False),
            ("u2", D15, 24, f"UPI/{H['u2']}/CR/VICTIM/HDFC/victim2sy/prepay", 40000, False),
            ("u12", D15, 33, f"IMPSUAIB/{H['u12']}/UAIBpayment", 50000, True),
            ("u3", D16, 9, f"UPI/{H['u3']}/CR/VICTIM/ICIC/victim3sy/VIP", 50000, False),
            ("u13", D16, 30, f"IMPSUAIB/{H['u13']}/UAIBsettle", 60000, True)]
TRAIL_LABEL = {"u1": "V1 pays M1", "u2": "V2 pays M1", "u3": "V3 pays M1", "u12": "M1 to M2", "u13": "M1 to M3"}
ROWS_ON = {D15: 44, D16: 44}                         # rows printed on each fraud day, trail rows included
BURSTS = (((date(2026, 10, 27), date(2026, 10, 28)), 92, False),
          ((date(2026, 11, 18), date(2026, 11, 19)), 96, True),       # this one overdraws the account
          ((date(2026, 12, 9), date(2026, 12, 10)), 88, False))
AFTER = ((date(2026, 12, 17), 32), (date(2026, 12, 18), 27))          # credits only after the debit freeze

# Layer-2 statements: (time, narration, ref, debit, credit, balance), amounts in rupees
M2_TX = [("15-12-2026 15:02:40", f"IMPS/CR/{H['u12']}/{H['m1']}/BKID", H["u12"], None, 50000, 51800),
         ("15-12-2026 17:25:08", "ATM-WDL/BARB0712/HARIDWAR", "", 30000, None, 21800)]
M2_OPENING = 1800
M3_TX = [("16-12-2026 13:15:22", f"IMPS/CR/{H['u13']}/{H['m1']}/BKID", H["u13"], None, 60000, 60950),
         ("16-12-2026 15:05:47", f"IMPS/DR/{H['u34']}/{H['m4']}/PUNB", H["u34"], 45000, None, 15950)]
M3_OPENING = 950
PERIOD = "14-12-2026 to 20-12-2026"
STD_HEADER = ["Txn Date", "Value Date", "Narration", "Ref No", "Debit", "Credit", "Balance"]

# Worked by hand (module docstring); the tests check the split engine gives the same, to the paisa.
HOLDS = {"m1": (40000, "exact"), "m2": (20000, "exact"), "m3": (15000, "exact"), "m4": (45000, "ceiling")}
COMPOSITION = {"sequence": {"m1": {"V1": 40000}, "m2": {"V1": 10000, "V2": 10000}, "m3": {"V1": 10000, "V3": 5000},
                            "m4": {"V3": 45000}},
               "pro_rata": {"m1": {"V1": 12000, "V2": 8000, "V3": 20000}, "m2": {"V1": 12000, "V2": 8000},
                            "m3": {"V1": 4500, "V2": 3000, "V3": 7500},
                            "m4": {"V1": 13500, "V2": 9000, "V3": 22500}}}
SHARES = {"sequence": {"V1": 60000, "V2": 10000, "V3": 5000},
          "pro_rata": {"V1": 28500, "V2": 19000, "V3": 27500}}
CASHED = {"sequence": {"V2": 30000}, "pro_rata": {"V1": 18000, "V2": 12000}}
PAID_IN = {"V1": 60000, "V2": 40000, "V3": 50000}
NOTICE = ("m4", 45000)
ACTION_ORDER = ["m4", "m1", "m2", "m3"]           # amount first (CONTRACTS ActionItem), ceilings too


def _rs(rupees) -> int:
    return round(rupees * 100)


# ---------------------------------------------------------------- M1's print (the judges' layout)

def _burst(b: onspot.Builder, days: tuple[date, date], n: int, overdraw: bool) -> list[tuple[str, int, date]]:
    """n rows over two days: small UPI credits from many senders, paid out by IMPS or NEFT (RTGS from Rs 2 lakh)
    whenever the balance passes a threshold, as build_onspot_statement.Builder.build does; with overdraw, the payout
    at 55% takes Rs 15,000-30,000 more than the balance (the Dr stretch). Returns the IMPS payouts (UTR, paise, day)."""
    r = b.r
    threshold = r.randint(25, 60) * 100_000
    at = int(n * 0.55) if overdraw else -1
    paid = []
    for i in range(n):
        day = days[0] if i < n // 2 else days[1]
        if i == at:
            b.neft_debit(day, b.bal + r.randint(15_000, 30_000) * 100)
        elif b.bal >= threshold and b.bal > 0:
            pay = (b.bal * r.randint(80, 97) // 100) // 100 * 100 + r.choice((0, 0, 6, 95))
            kind = r.choice(("imps", "imps", "neft", "rtgs") if pay >= 200_000 * 100 else ("imps", "imps", "neft"))
            if kind == "imps":
                paid.append((b.imps_debit(day, pay, str(r.randint(1, 30))), pay, day))
            elif kind == "neft":
                b.neft_debit(day, pay)
            else:
                b.rtgs_n += r.randint(5, 400)
                b.rtgs_debit(day, pay, b.rtgs_n)
            threshold = r.randint(25, 60) * 100_000
        else:
            b.upi_credit(day)
    return paid


def m1_builder() -> onspot.Builder:
    """M1's rows in the judges' layout, with the trail rows placed among them (same seed, same rows)."""
    b = onspot.Builder(SEED, 0)
    r = b.r
    b.acct, b.cust, b.name = H["m1"], "731900907", BANKS["m1"][1]
    b.branch, b.pin = "NAYAGAON", "247001"
    b.opened, b.burst, b.report = OPENED, D15, PRINTED
    b.rtgs_n = r.randint(100, 900)
    b.used.update(H[k] for k in ("u1", "u2", "u3", "u12", "u13", "u34"))
    for k in range(4):                                       # test pings before anything else
        b.upi_credit(OPENED + timedelta(days=2 + 3 * k), paise=r.choice((1000, 1100)), note="UPI")
    first = OPENED + timedelta(days=11)
    b.imps_debit(first, 1100, "Transfer to family")
    b.neft_debit(first, 1000)
    b.imps_debit(first, 1800, "1")
    for k, (days, n, overdraw) in enumerate(BURSTS):
        paid = _burst(b, days, n, overdraw)
        if k == 0:                                           # an IMPS payout comes back the next day
            u, pay, day = paid[0]
            back = days[1] + timedelta(days=1)
            b.add(back, f"REV/IMPSUAIB/{u}/{day:%d-%m-%Y} {r.randint(10, 17)}:{r.randint(10, 59)}:"
                        f"{r.randint(10, 59)}", "imps_reversal", pay, False, u)
            u2 = b.utr("6")
            b.add(back, f"A01IMPSREV/{u2}/{day:%d%m%y}", "imps_reversal", r.randint(20_000, 45_000) * 100, False, u2)
            b.add(date(2026, 11, 3), f"{b.acct}:SBInt.Pd:{OPENED:%d-%m-%Y} to 31-10-2026", "interest",
                  r.randint(80, 200) * 100, False, "")
        if k == 1:                                           # chargeback-style returns after the Dr stretch
            for _ in range(2):
                u3 = b.utr()
                b.add(days[1] + timedelta(days=1), f"E01UPI/{u3}/{days[1]:%d%m%y}/TC", "upi_return",
                      r.randint(9_000, 40_000), False, u3)
    assert b.bal > 0, "M1 must hold only its own money, in credit, when the first victim pays"
    trail = {(day, pos): (key, text, rupees, debit) for key, day, pos, text, rupees, debit in M1_TRAIL}
    for day, n in ROWS_ON.items():
        for i in range(n):
            if (day, i) in trail:
                key, text, rupees, debit = trail[(day, i)]
                party = {} if debit else {"name": "VICTIM", "bank": text.split("/")[4], "handle": text.split("/")[5]}
                b.add(day, text, "imps" if debit else "upi", _rs(rupees), debit, H[key], party)
                b.rows[-1]["trail"] = key
            else:
                b.upi_credit(day)
    for day, n in AFTER:
        for _ in range(n):
            b.upi_credit(day)
        if day == AFTER[-1][0]:
            for _ in range(2):
                u3 = b.utr()
                b.add(day, f"E01UPI/{u3}/{day - timedelta(days=1):%d%m%y}/TC", "upi_return", r.randint(9_000, 40_000),
                      False, u3)
    b.upi_credit(date(2026, 12, 19), paise=100, note="Sent using Payt")
    b.upi_credit(date(2026, 12, 20), paise=100, note="Hi")
    for row in b.rows:
        row["class"] = ("trail" if row.get("trail") else "unrelated" if row["kind"] == "interest" else "genuine")
    return b


def m1_statement() -> tuple[bytes, dict]:
    """M1's print as PDF bytes, and its row-by-row answer key."""
    b = m1_builder()
    pages = b.lines()
    data = onspot.pdf(pages, f"Synthetic test statement {CASE_ID} M1 - made-up data, not a real account")
    rows = []
    for i, (row, first) in enumerate(zip(b.rows, b.first_line, strict=True)):
        page, line = 2 + first // onspot.LINES, first % onspot.LINES + 1
        assert pages[page - 1][line - 1].startswith(f"|{date.fromisoformat(row['date']):%d-%m-%Y}|")
        rows.append({"n": i + 1, **{k: v for k, v in row.items() if k not in ("trail", "class")},
                     "page": page, "line": line, "class": row["class"],
                     **({"trail": TRAIL_LABEL[row["trail"]]} if row.get("trail") else {})})
    first_victim = next(i for i, x in enumerate(rows) if x.get("trail"))
    key = {"_how": (f"data/build_case7_printout.py (seed {SEED}): M1's statement in the judges' Bank of India sweep-"
                    "account layout, rows and pages drawn by data/build_onspot_statement.py; every name, account, "
                    "UTR and amount is invented. page: the PDF page a row starts on; line: its printed line on that "
                    "page, counted from the top (the first line of the row: date, particulars, amounts). class: "
                    "trail (this case's money), genuine (the holder's own or other senders' money), unrelated "
                    "(interest)."),
           "file": M1_FILE, "pages": len(pages), "bank": "Bank of India", "layout": "boi_sweep_statement",
           "account": b.acct, "customer_id": b.cust, "holder": f"MR {b.name}",
           "period": [OPENED.isoformat(), PRINTED.isoformat()], "opening_balance_paise": 0,
           "closing_balance_paise": b.bal,
           "counts": {"rows": len(rows), "debits": sum(x["direction"] == "debit" for x in rows),
                      "credits": sum(x["direction"] == "credit" for x in rows),
                      "dr_balances": sum(x["balance_paise"] < 0 for x in rows),
                      "wrapped": sum(len(x["particulars"]) > 33 for x in rows),
                      "trail": sum(x["class"] == "trail" for x in rows),
                      "before_first_victim": first_victim},
           "rows": rows}
    return data, key


# ---------------------------------------------------------------- the other files

def _std_rows(key: str, opening, tx, numbers: bool) -> list[list]:
    """The standard layout of 1_simple: account lines, one header row, the same date and amount style."""
    bank, holder = BANKS[key]
    rows = [[SYNTHETIC], ["Bank Name", bank], ["Account Number", H[key]], ["Account Holder", holder],
            ["Statement Period", PERIOD], ["Opening Balance", opening if numbers else _plain(opening)], [],
            STD_HEADER]
    for t, n, r, dr, cr, bal in tx:
        rows.append([t, t[:10], n, r, dr, cr, bal] if numbers else
                    [t, t[:10], n, r, _plain(dr), _plain(cr), _plain(bal)])
    rows.append(["Closing Balance", tx[-1][5] if numbers else _plain(tx[-1][5])])
    return rows


def _layers() -> dict[str, dict[int, list[list]]]:
    """What each acknowledgement's trail report lists under "Action Taken by Bank", layer by layer. A Money Transfer
    row under layer n is money arriving into that row's account; an exit row sits under its account's layer."""
    b = {k: BANKS[k][0] for k in BANKS}
    to_m2 = _money(H["m2"], H["u12"], b["m2"], H["m1"], "15/12/2026 03:02 PM", 50000, 50000)
    atm = _exit(H["m2"], "Withdrawal through ATM", b["m2"], "15/12/2026 05:25 PM", 30000, 30000, ATM_PLACE)
    to_m3 = _money(H["m3"], H["u13"], b["m3"], H["m1"], "16/12/2026 01:15 PM", 60000, 60000)
    to_m4 = _money(H["m4"], H["u34"], b["m4"], H["m3"], "16/12/2026 03:05 PM", 45000, 45000)
    return {"ack1": {1: [_money(H["m1"], H["u1"], b["m1"], H["v1"], "15/12/2026 10:12 AM", 60000, 60000)],
                     2: [to_m2, atm, to_m3], 3: [to_m4]},
            "ack2": {1: [_money(H["m1"], H["u2"], b["m1"], H["v2"], "15/12/2026 01:47 PM", 40000, 40000)],
                     2: [to_m2, atm]},
            "ack3": {1: [_money(H["m1"], H["u3"], b["m1"], H["v3"], "16/12/2026 11:05 AM", 50000, 50000)],
                     2: [to_m3], 3: [to_m4]}}


def _complaint(ack, who, bank, acct, utr, when, amount, story) -> bytes:
    details = [f"Acknowledgement Number : {ack}", f"Complainant : {who}", "Category : Online Financial Fraud",
               f"Sub Category : {SUB_CATEGORY}"]
    page = pm.statement_pages([*COMPLAINT_TITLE, SYNTHETIC], details, COMPLAINT_COLUMNS,
                              [["1", bank, acct, utr, when, amount]], after=[f"Incident: {story}"])
    return pm.text_pdf(page)


def case_meta() -> dict:
    """What the officer types in "Open a new case" (kept in the truth folder, not in the incoming folder)."""
    meta = _meta(CASE_ID, FIR, FIR_DATE, [H["ack1"], H["ack2"], H["ack3"]],
                 f"7th printout mule: a bank's line-printer statement hides three victims' money, FIR {FIR}/2026")
    CaseMeta.model_validate(meta)
    return meta


def _expected_checks(key: dict) -> dict:
    """What the engine should raise on this case (a target, not a measured result)."""
    rows = key["rows"]
    payouts = [x for x in rows if x["direction"] == "debit" and x["class"] != "trail"]
    over = next(x for x in rows if x["balance_paise"] < 0)
    back = next(x for x in rows if x["particulars"].startswith("REV/"))
    a01 = next(x for x in rows if x["particulars"].startswith("A01IMPSREV/"))
    paid_back = next(x for x in rows if x["direction"] == "debit" and x["ref"] == back["ref"])
    after_v1 = [x for x in rows[key["counts"]["before_first_victim"]:] if x["direction"] == "credit"
                and x["class"] != "trail"]
    return {
        "case_id": CASE_ID,
        "_how": ("data/build_case7_printout.py: what this case should raise. A target, not a measured result: "
                 "tests/test_case7_printout.py checks what the pipeline raises once the printout reader is on main."),
        "boxes": {"victims": 3, "mule_accounts": 4, "exits": 1, "total": 8,
                  "why": ("the website draws a trail whole only up to 12 boxes. The print's other rows name no "
                          "account of the case (UPI senders by a 9-character handle, payees not named): the trail "
                          "drawing leaves out rows that name no other party, and folds away parties with ordinary "
                          "traffic only.")},
        "m1_print": {"file": M1_FILE, "pages": key["pages"], "rows": key["counts"]["rows"],
                     "trail_rows": [{"n": x["n"], "page": x["page"], "line": x["line"], "what": x["trail"]}
                                    for x in rows if x["class"] == "trail"],
                     "why": "the reader must find these 5 rows among the others, with their UTRs, amounts and dates"},
        "planted": [
            {"code": "OVERDRAFT", "severity": "info", "fires": True, "file": M1_FILE,
             "row": {"n": over["n"] - 1, "page": rows[over["n"] - 2]["page"], "line": rows[over["n"] - 2]["line"]},
             "why": (f"a payout on {over['date']} takes more than M1 holds; {key['counts']['dr_balances']} balances "
                     "print Dr until credits repay the bank. The split notes the overdraft once (info); it is "
                     "repaid before any victim money arrives, so no victim money repays the bank.")},
            {"code": "OTHER_MONEY", "severity": "warn", "fires": True, "file": M1_FILE, "entity": H["m1"],
             "credits": len(after_v1), "paise": sum(x["amount_paise"] for x in after_v1),
             "why": ("credits from senders outside the case after V1's payment: kept as other money (another "
                     "complaint's or the holder's), never given to this case's victims.")},
            {"code": "NOT_IN_REPORT", "severity": "warn", "fires": True, "file": M1_FILE,
             "payouts": len(payouts), "checks": len(payouts) - 1,
             "why": ("M1's own payouts before the fraud (IMPS, NEFT, RTGS) are in its statement but in no trail report;"
                     " each is followed and carries no victim money (all are before 15 Dec). The reversed IMPS "
                     f"payout (UTR {back['ref']}) moved no money: paired with its REV row it raises no such check.")},
            {"code": "REVERSAL_UNPAIRED", "severity": "warn", "fires": True, "file": M1_FILE,
             "row": {"n": a01["n"], "page": a01["page"], "line": a01["line"]},
             "why": (f"the A01IMPSREV credit of {a01['date']} gives back no payout printed in the statement; it is "
                     "counted as money coming in (the holder's own: it is before any victim money).")}],
        "info_expected": [
            {"code": "REVERSED_OR_FAILED", "rows": [{"n": paid_back["n"], "page": paid_back["page"],
                                                    "line": paid_back["line"]},
                                                   {"n": back["n"], "page": back["page"], "line": back["line"]}],
             "why": "the REV/IMPSUAIB credit gives back the IMPS payout with the same UTR and amount"},
            {"code": "LAYER_INFERRED", "count": len(payouts) - 1,
             "why": "each payout's receiver is not named in the print, so it is placed one layer after M1"},
            {"code": "TIE_ORDER_CHANGES_SHARE",
             "why": ("one line saying how many same-date pairs were not tried in the other order; none of those "
                     "tried changes a share")}],
        "not_expected": [
            {"code": "BALANCE_GAP", "why": "every row read gives M1's closing balance; a gap means rows were missed"},
            {"code": "TIE_ORDER_CHANGES_SHARE", "severity": "warn",
             "why": ("the print gives dates only, so one day's rows share a time; no trail row sits next to another, "
                     "so taking them in the other order changes no share (an info line may say how many pairs were "
                     "not tried)")},
            {"code": "REPORT_ROW_NO_STATEMENT",
             "why": "the payment into M4 is in M3's statement and M4 does nothing else in the reports"}],
    }


def build(incoming: Path = INCOMING, truths: Path = SHOWN_TRUTH) -> Path:
    """Write the incoming case folder and its truth files (the same bytes on every build)."""
    folder = incoming / CASE_ID
    if folder.exists():
        shutil.rmtree(folder)
    st = folder / "statements"
    st.mkdir(parents=True)
    m1_pdf, key = m1_statement()
    (folder / M1_FILE).write_bytes(m1_pdf)
    m2_rows = _std_rows("m2", M2_OPENING, M2_TX, numbers=False)
    _write_csv(folder / M2_FILE, m2_rows)
    m3_rows = _std_rows("m3", M3_OPENING, M3_TX, numbers=True)
    wb = Workbook()
    wb.active.title = "Statement"
    for r in m3_rows:
        wb.active.append(r)
    _save_xlsx(wb, folder / M3_FILE)

    layers = _layers()
    stories = {"ack1": ("a Telegram 'part-time job' paid me small amounts for rating hotels, then asked me to prepay "
                        "Rs 60,000 for a 'merchant task'; nothing was paid back."),
               "ack2": ("after paid 'like and review' tasks on Telegram I was told to buy a Rs 40,000 'prepaid task' "
                        "to unlock my earnings."),
               "ack3": ("a WhatsApp recruiter for an online task job made me pay Rs 50,000 as a 'VIP level' deposit; "
                        "the group then blocked me.")}
    pays = {"ack1": ("v1", H["u1"], "15/12/2026 10:12 AM", 60000, "15-12-2026 10:12", "60,000.00"),
            "ack2": ("v2", H["u2"], "15/12/2026 01:47 PM", 40000, "15-12-2026 13:47", "40,000.00"),
            "ack3": ("v3", H["u3"], "16/12/2026 11:05 AM", 50000, "16-12-2026 11:05", "50,000.00")}
    (folder / "complaints").mkdir()
    for ack, (v, utr, when, amount, day_time, shown) in pays.items():
        who, bank, _ = VICTIMS[v]
        _trail_report(folder / "trail_report" / f"{H[ack]}.xlsx", H[ack],
                      [[who, H[v], utr, when, amount, bank, SUB_CATEGORY]], layers[ack])
        (folder / "complaints" / f"{H[ack]}.pdf").write_bytes(
            _complaint(H[ack], who, bank, H[v], utr, day_time, shown, stories[ack]))

    truths.mkdir(parents=True, exist_ok=True)

    def write(name: str, obj: dict, indent: int = 2) -> None:
        (truths / name).write_text(json.dumps(obj, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8",
                                   newline="\n")

    write(f"{CASE_ID}.case_meta.json", case_meta())
    write(f"{CASE_ID}.m1_rows.json", key, indent=1)
    statements = [M1_FILE, M2_FILE, M3_FILE]
    row_classes = [{"file": f, "row": _row_of(rows, n), "class": "trail"}
                   for f, rows, tx in ((M2_FILE, m2_rows, M2_TX), (M3_FILE, m3_rows, M3_TX)) for _, n, *_ in tx]
    split_holds = [{"account_or_upi": H[k], "hold_paise": _rs(r), "hold_kind": kind} for k, (r, kind) in HOLDS.items()]
    transfers = [(H["u1"], "v1", "m1", 60000), (H["u2"], "v2", "m1", 40000), (H["u3"], "v3", "m1", 50000),
                 (H["u12"], "m1", "m2", 50000), (H["u13"], "m1", "m3", 60000), (H["u34"], "m3", "m4", 45000)]
    acks = ("ack1", "ack2", "ack3")
    truth = {
        "case_id": CASE_ID,
        "victims": [{"victim_id": f"V{i}", "loss_gross_paise": _rs(PAID_IN[f"V{i}"]),
                     "loss_net_paise": _rs(PAID_IN[f"V{i}"]), "seed_utrs": [H[f"u{i}"]]} for i in (1, 2, 3)],
        "file_kinds": [{"file": f, "kind": "statement"} for f in statements]
        + [{"file": f"trail_report/{H[a]}.xlsx", "kind": "trail_report"} for a in acks]
        + [{"file": f"complaints/{H[a]}.pdf", "kind": "ncrp_complaint"} for a in acks],
        "transfers": [{"utr": u, "from": H[a], "to": H[b], "amount_paise": _rs(r)} for u, a, b, r in transfers],
        "row_classes": row_classes,
        "party_classes": [*({"account_or_upi": H[v], "class": "victim", "layer": None} for v in ("v1", "v2", "v3")),
                          {"account_or_upi": H["m1"], "class": "mule", "layer": 1},
                          {"account_or_upi": H["m2"], "class": "mule", "layer": 2},
                          {"account_or_upi": H["m3"], "class": "mule", "layer": 2},
                          {"account_or_upi": H["m4"], "class": "mule", "layer": 3}],
        "splits": {rule: {"holds": split_holds,
                          "shares": [{"victim_id": v, "total_paise": _rs(x)} for v, x in s.items()]}
                   for rule, s in SHARES.items()},
        "next_notices": [{"account_or_upi": H[NOTICE[0]], "ceiling_paise": _rs(NOTICE[1])}],
        "action_order": [H[k] for k in ACTION_ORDER],
        "planted": [{"id": "P1", "kind": "overdrawn_stretch_in_print", "file": M1_FILE, "expect_check": "OVERDRAFT",
                     "is_decoy": False},
                    {"id": "P2", "kind": "other_senders_after_victim_money", "file": M1_FILE,
                     "expect_check": "OTHER_MONEY", "is_decoy": False},
                    {"id": "P3", "kind": "own_payouts_not_in_report", "file": M1_FILE,
                     "expect_check": "NOT_IN_REPORT", "is_decoy": False},
                    {"id": "P4", "kind": "reversal_credit_without_its_payout", "file": M1_FILE,
                     "expect_check": "REVERSAL_UNPAIRED", "is_decoy": False}],
        "fields": [],
        "sop_illustration": None,
    }
    TruthFile.model_validate(truth)
    write(f"{CASE_ID}.json", truth)
    trail_rows = [x for x in key["rows"] if x["class"] == "trail"]
    sources = {"case_id": CASE_ID, "source_case": None, "source_builder": "data/build_case7_printout.py",
               "built_by": "data/build_case7_printout.py", "files": {
                   M1_FILE: {"how": (f"the judges' Bank of India sweep-account print (data/build_onspot_statement.py "
                                     f"layout): {key['pages']} pages, {key['counts']['rows']} rows, dates only, each "
                                     "row on 2-3 printed lines"),
                             "utrs": [H[k] for k in ("u1", "u2", "u12", "u3", "u13")],
                             "trail_rows": [f"row {x['n']}, page {x['page']} line {x['line']}: {x['trail']}"
                                            for x in trail_rows],
                             "other_rows": (f"{key['counts']['rows'] - len(trail_rows)} rows of the holder's own and "
                                            "other senders' money; answer key "
                                            "data/truth/7_printout_mule.m1_rows.json")},
                   M2_FILE: {"how": "CSV, the standard layout of 1_simple", "utrs": [H["u12"]],
                             "other_rows": "ATM Rs 30,000 at BARB0712 Haridwar"},
                   M3_FILE: {"how": "XLSX, the standard layout", "utrs": [H["u13"], H["u34"]]},
                   f"trail_report/{H['ack1']}.xlsx": {"how": ("trail report: V1 to M1, M1 to M2, M2's ATM, M1 to "
                                                              "M3, M3 to M4"),
                                                      "utrs": [H["u1"], H["u12"], H["u13"], H["u34"]]},
                   f"trail_report/{H['ack2']}.xlsx": {"how": "trail report: V2 to M1, M1 to M2, M2's ATM",
                                                      "utrs": [H["u2"], H["u12"]]},
                   f"trail_report/{H['ack3']}.xlsx": {"how": "trail report: V3 to M1, M1 to M3, M3 to M4",
                                                      "utrs": [H["u3"], H["u13"], H["u34"]]},
                   **{f"complaints/{H[a]}.pdf": {"how": "NCRP complaint, text PDF", "utrs": [pays[a][1]]}
                      for a in acks}}}
    write(f"{CASE_ID}.sources.json", sources)
    write(f"{CASE_ID}.expected_checks.json", _expected_checks(key))
    return folder


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    out = build()
    for p in sorted(out.rglob("*")):
        if p.is_file():
            print(p.relative_to(out.parent), p.stat().st_size)
    k = json.loads((SHOWN_TRUTH / f"{CASE_ID}.m1_rows.json").read_text(encoding="utf-8"))
    print(f"M1 print: {k['pages']} pages, {k['counts']}, closing {onspot.indian(k['closing_balance_paise'])}")
