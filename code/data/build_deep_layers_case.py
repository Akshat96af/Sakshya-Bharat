"""Builds case 6_deep_layers into data/incoming/ and its truth files (synthetic data only).

    python data/build_deep_layers_case.py      (from code/)

The case is not written to data/cases/: it goes to data/incoming/6_deep_layers/ (complaints/, statements/,
trail_report/, screenshots/) with no case_meta.json. On the website, "Open a new case" opens the browser's folder
picker; the officer picks this folder, types the FIR details, and the site writes case_meta.json and copies the files
into data/cases/ (web/incoming.py).
What the officer should type is kept in data/truth/6_deep_layers.case_meta.json (a valid CaseMeta).

What the case carries, on a trail drawing of 10 boxes (3 victims, 5 mule accounts, 2 exits; the website draws a trail
whole only up to 12):
  - four layers of mule accounts: M1 (layer 1) takes all three victims' money, fans out to M2 and M3 (layer 2), both
    send to M4 (layer 3, fan-in), M4 sends to M5 (layer 4);
  - two exits that are not ATM: M5 cashes out by AePS at an agent, M3 pays a merchant by POS (end use);
  - a loop: M4 sends Rs 4,000 back to M2;
  - money paid back to a victim: M1 sends Rs 5,000 "profit" back to V1 (the lure), so V1's net loss is Rs 40,000;
  - M5 has no statement: its hold is a ceiling with a next-bank notice;
  - statements as a text PDF (M1), XLSX (M2), CSV (M3, M4); one trail report per complaint; three complaint PDFs;
    three payment pictures, one of them (V2's SMS) with a UTR one digit off the bank's;
  - a three-day gap between documents on one hop: M4's statement debits the payment to M5 on 12 Dec, the trail
    report prints it on 15 Dec.
The checks this should raise, and the three it cannot raise today, are in data/truth/6_deep_layers.expected_checks.json.

The story (a fake stock-trading group: a WhatsApp "investment club" with a trading app; every name, account, UTR and
amount is invented), 12 Dec 2026:
  V1 (SBI 999100000505) pays M1 Rs 45,000 by UPI at 10:05; M1 sends V1 Rs 5,000 back at 10:30 ("profit withdrawn",
     the lure); V2 (HDFC 999100000506) pays M1 Rs 30,000 at 11:10; V3 (ICICI 999100000507) Rs 10,000 at 11:40.
  M1 (Indian Bank 999200000801, own 2,150): to M2 32,000 (12:05), to M3 24,000 (12:30). Keeps 24,000 victim.
  M2 (IndusInd Bank 999200000802, own 1,200): from M1 32,000; to M4 24,000 (13:10); from M4 4,000 (14:30, the loop).
     Keeps 12,000 victim.
  M3 (Canara Bank 999200000803, own 650): from M1 24,000; POS at a jeweller 6,000 (13:30); to M4 12,000 (14:00).
     Keeps 6,000 victim.
  M4 (Federal Bank 999200000804, own 300): from M2 24,000, from M3 12,000; to M2 4,000 (14:30); to M5 30,000 (15:10
     in its statement; the trail report prints 15 Dec 11:20). Keeps 2,000 victim.
  M5 (Bandhan Bank 999200000805, no statement): from M4 30,000; AePS cash 17,000 on 15 Dec 12:05 as the trail report
     shows. Up to 13,000 (a ceiling); its next-bank notice names the 30,000 that arrived.
Worked by hand (victim money goes out first, the holder's own last; the refund leaves before V2 and V3 pay, so under
both rules it is V1's money; sequence takes the most recent victim money first):
  Holds (both rules): M1 24,000, M2 12,000, M3 6,000, M4 2,000 exact; M5 up to 13,000. Amount first: M1, M5, M2,
     M3, M4.
  Sequence: M1 holds V1 40,000, V2 30,000, V3 10,000; to M2 = V3 10,000 + V2 22,000; to M3 = V2 8,000 + V1 16,000;
     keeps V1 24,000. M2 to M4 = V3 10,000 + V2 14,000, keeps V2 8,000. M3 POS = V2 6,000, to M4 = V2 2,000 +
     V1 10,000, keeps V1 6,000. M4 holds V2 14,000, V3 10,000, V1 10,000, V2 2,000 (in arrival order); loop to M2 =
     V2 2,000 + V1 2,000 (M2 now V2 10,000, V1 2,000); to M5 = V1 8,000 + V3 10,000 + V2 12,000, keeps V2 2,000.
     M5 AePS = V1 8,000 + V3 9,000, keeps V2 12,000 + V3 1,000.
     Shares (exact holds only): V1 24,000 + 2,000 + 6,000 = 32,000; V2 10,000 + 2,000 = 12,000; V3 0.
     Ceiling (M5): V2 12,000, V3 1,000. Cashed out: V2 6,000 (POS); V1 8,000 + V3 9,000 (AePS).
  Pro-rata (V1:V2:V3 = 40:30:10 = 4:3:1 at M1 after the refund, carried on everywhere): M1 keeps 12,000/9,000/3,000;
     M2 keeps 4,000/3,000/1,000 + the loop's 2,000/1,500/500 = 6,000/4,500/1,500; M3 keeps 3,000/2,250/750; M4 keeps
     1,000/750/250; M5 keeps 6,500/4,875/1,625 (ceiling).
     Shares: V1 22,000, V2 16,500, V3 5,500. Cashed out: POS 3,000/2,250/750, AePS 8,500/6,375/2,125.
  Money kept whole: 85,000 paid in = 5,000 paid back + 23,000 cashed out + 44,000 exact holds + 13,000 ceiling.
The engine's holds and shares were checked by running the pipeline (tests/test_case6_deep_layers.py).
A second person must still check this working (PLAN section 8).
"""

import json
import shutil
import sys
from pathlib import Path

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # run as a script from anywhere
from data import build_case_screenshots as shots  # noqa: E402
from data import pdfmake as pm  # noqa: E402
from data.build_handmade_cases import (  # noqa: E402
    C02_M1_COLUMNS,
    COMPLAINT_COLUMNS,
    COMPLAINT_TITLE,
    HERE,
    SHOWN_TRUTH,
    SYNTHETIC,
    _exit,
    _meta,
    _money,
    _printed_line,
    _save_xlsx,
    _trail_report,
    _write_csv,
)
from data.build_test_sets import _indian, _plain, _row_of  # noqa: E402
from sakshya_trail.contracts import CaseMeta, TruthFile  # noqa: E402

CASE_ID = "6_deep_layers"
FIR = "0308"
FIR_DATE = "2026-12-18"
SEED = 6
INCOMING = HERE / "incoming"
H = {"v1": "999100000505", "v2": "999100000506", "v3": "999100000507",
     "m1": "999200000801", "m2": "999200000802", "m3": "999200000803", "m4": "999200000804", "m5": "999200000805",
     "ack1": "31511260000505", "ack2": "31511260000506", "ack3": "31511260000507",
     "u1": "634912050505", "u2": "634912100506", "u3": "634912400507",      # the victims' UPI payments to M1
     "back": "434912300801",                                              # M1 pays V1 back (the lure)
     "u12": "434912050812", "u13": "434912300813", "u24": "434913100824", "u34": "434914000834",
     "u42": "434914300842",                                               # the loop: M4 back to M2
     "u45": "434915100845"}
NEAR_UTR = "634912100536"                    # V2's SMS: the bank's UTR 634912100506 with one digit changed (0 -> 3)
BANKS = {"m1": ("Indian Bank", "IDIB000D021", "SYNTHETIC HOLDER TWENTY ONE", "IDIB"),
         "m2": ("IndusInd Bank", "INDB0000415", "SYNTHETIC HOLDER TWENTY TWO", "INDB"),
         "m3": ("Canara Bank", "CNRB0003317", "SYNTHETIC HOLDER TWENTY THREE", "CNRB"),
         "m4": ("Federal Bank", "FDRL0001209", "SYNTHETIC HOLDER TWENTY FOUR", "FDRL"),
         "m5": ("Bandhan Bank", "BDBL0001630", "SYNTHETIC HOLDER TWENTY FIVE", "BDBL")}
VICTIMS = {"v1": ("Victim 1", "State Bank of India", "SBI"), "v2": ("Victim 2", "HDFC Bank", "HDFC"),
           "v3": ("Victim 3", "ICICI Bank", "ICIC")}
DAY = "12-12-2026"
PERIOD = "10-12-2026 to 16-12-2026"
POS_PLACE = "TID81230045 / Synthetic Jewellers, Roorkee"
AEPS_PLACE = "AEPS55021 / Saharanpur"
GAP_REPORT_WHEN = "15/12/2026 11:20 AM"      # the trail report's time of M4 -> M5 (the statement: 12 Dec 15:10)

# Each mule's statement rows: (time, narration, ref, debit, credit, balance), amounts in rupees.
M1_TX = [(f"{DAY} 10:05:14", f"UPI/CR/{H['u1']}/{H['v1']}/SBI", "", None, 45000, 47150),
         (f"{DAY} 10:30:02", f"IMPS/DR/{H['back']}/{H['v1']}/SBI", H["back"], 5000, None, 42150),
         (f"{DAY} 11:10:41", f"UPI/CR/{H['u2']}/{H['v2']}/HDFC", "", None, 30000, 72150),
         (f"{DAY} 11:40:09", f"UPI/CR/{H['u3']}/{H['v3']}/ICIC", "", None, 10000, 82150),
         (f"{DAY} 12:05:33", f"IMPS/DR/{H['u12']}/{H['m2']}/INDB", H["u12"], 32000, None, 50150),
         (f"{DAY} 12:30:18", f"IMPS/DR/{H['u13']}/{H['m3']}/CNRB", H["u13"], 24000, None, 26150)]
M1_OPENING = 2150
M2_TX = [(f"{DAY} 12:05:33", f"IMPS/CR/{H['u12']}/{H['m1']}/IDIB", H["u12"], None, 32000, 33200),
         (f"{DAY} 13:10:05", f"IMPS/DR/{H['u24']}/{H['m4']}/FDRL", H["u24"], 24000, None, 9200),
         (f"{DAY} 14:30:27", f"IMPS/CR/{H['u42']}/{H['m4']}/FDRL", H["u42"], None, 4000, 13200)]
M2_OPENING = 1200
M3_TX = [(f"{DAY} 12:30:18", f"IMPS/CR/{H['u13']}/{H['m1']}/IDIB", H["u13"], None, 24000, 24650),
         (f"{DAY} 13:30:51", "POS/TID81230045/SYNTHETIC JEWELLERS/ROORKEE", "", 6000, None, 18650),
         (f"{DAY} 14:00:12", f"IMPS/DR/{H['u34']}/{H['m4']}/FDRL", H["u34"], 12000, None, 6650)]
M3_OPENING = 650
M4_TX = [(f"{DAY} 13:10:05", f"IMPS/CR/{H['u24']}/{H['m2']}/INDB", H["u24"], None, 24000, 24300),
         (f"{DAY} 14:00:12", f"IMPS/CR/{H['u34']}/{H['m3']}/CNRB", H["u34"], None, 12000, 36300),
         (f"{DAY} 14:30:27", f"IMPS/DR/{H['u42']}/{H['m2']}/INDB", H["u42"], 4000, None, 32300),
         (f"{DAY} 15:10:44", f"IMPS/DR/{H['u45']}/{H['m5']}/BDBL", H["u45"], 30000, None, 2300)]
M4_OPENING = 300
STD_HEADER = ["Txn Date", "Value Date", "Narration", "Ref No", "Debit", "Credit", "Balance"]

# Worked by hand (module docstring); the test checks the engine gives the same, to the paisa.
HOLDS = {"m1": (24000, "exact"), "m2": (12000, "exact"), "m3": (6000, "exact"), "m4": (2000, "exact"),
         "m5": (13000, "ceiling")}
SHARES = {"sequence": {"V1": 32000, "V2": 12000, "V3": 0},
          "pro_rata": {"V1": 22000, "V2": 16500, "V3": 5500}}
COMPOSITION = {"sequence": {"m1": {"V1": 24000}, "m2": {"V1": 2000, "V2": 10000}, "m3": {"V1": 6000},
                            "m4": {"V2": 2000}, "m5": {"V2": 12000, "V3": 1000}},
               "pro_rata": {"m1": {"V1": 12000, "V2": 9000, "V3": 3000},
                            "m2": {"V1": 6000, "V2": 4500, "V3": 1500},
                            "m3": {"V1": 3000, "V2": 2250, "V3": 750},
                            "m4": {"V1": 1000, "V2": 750, "V3": 250},
                            "m5": {"V1": 6500, "V2": 4875, "V3": 1625}}}
ACTION_ORDER = ["m1", "m5", "m2", "m3", "m4"]          # amount first (CONTRACTS ActionItem), ceilings too


def _rs(rupees) -> int:
    return round(rupees * 100)


def _layers() -> dict[str, dict[int, list[list]]]:
    """What each acknowledgement's trail report lists under "Action Taken by Bank", layer by layer. A Money Transfer
    row under layer n is money arriving into that row's account; an exit row sits under its account's layer."""
    b = {k: BANKS[k][0] for k in BANKS}
    return {
        "ack1": {1: [_money(H["m1"], H["u1"], b["m1"], H["v1"], "12/12/2026 10:05 AM", 45000, 45000)],
                 2: [_money(H["v1"], H["back"], VICTIMS["v1"][1], H["m1"], "12/12/2026 10:30 AM", 5000, 5000),
                     _money(H["m2"], H["u12"], b["m2"], H["m1"], "12/12/2026 12:05 PM", 32000, 32000)],
                 3: [_money(H["m4"], H["u24"], b["m4"], H["m2"], "12/12/2026 01:10 PM", 24000, 24000)],
                 4: [_money(H["m2"], H["u42"], b["m2"], H["m4"], "12/12/2026 02:30 PM", 4000, 4000),
                     _money(H["m5"], H["u45"], b["m5"], H["m4"], GAP_REPORT_WHEN, 30000, 30000),
                     _exit(H["m5"], "AEPS", b["m5"], "15/12/2026 12:05 PM", 17000, 17000, AEPS_PLACE)]},
        "ack2": {1: [_money(H["m1"], H["u2"], b["m1"], H["v2"], "12/12/2026 11:10 AM", 30000, 30000)],
                 2: [_money(H["m3"], H["u13"], b["m3"], H["m1"], "12/12/2026 12:30 PM", 24000, 24000),
                     _exit(H["m3"], "Withdrawal through POS", b["m3"], "12/12/2026 01:30 PM", 6000, 6000, POS_PLACE)],
                 3: [_money(H["m4"], H["u34"], b["m4"], H["m3"], "12/12/2026 02:00 PM", 12000, 12000)]},
        "ack3": {1: [_money(H["m1"], H["u3"], b["m1"], H["v3"], "12/12/2026 11:40 AM", 10000, 10000)],
                 2: [_money(H["m2"], H["u12"], b["m2"], H["m1"], "12/12/2026 12:05 PM", 32000, 32000)]}}


def _report_rows(layers: dict[int, list[list]]) -> list[tuple[int, list]]:
    """(sheet row number, row) of each action row, as _trail_report writes them: a title row, the header, then a
    'Layer : n' line before each layer's rows."""
    out, row = [], 2
    for layer in sorted(layers):
        row += 1
        for r in layers[layer]:
            row += 1
            out.append((row, r))
    return out


# ---------------------------------------------------------------- statements

def _wrapped(narration: str) -> tuple[str, str]:
    """A narration on two printed lines, as the bank wraps it: 'IMPS/DR/<utr>/' + the rest."""
    parts = narration.split("/")
    keep = 3 if len(parts) > 3 else 2
    return "/".join(parts[:keep]) + "/", "/".join(parts[keep:])


def _m1_pages() -> list[list[tuple]]:
    """M1's statement as a text PDF (Indian Bank), the time printed under the date, narrations wrapped."""
    bank, _, holder, _ = BANKS["m1"]
    rows = [[f"{t[:10]}\n{t[11:]}", t[:10], "\n".join(_wrapped(n)), r, _indian(dr), _indian(cr), _indian(bal)]
            for t, n, r, dr, cr, bal in M1_TX]
    return pm.statement_pages(
        [bank, SYNTHETIC],
        [f"Bank Name : {bank}", f"Account Number : {H['m1']}", f"Account Name : {holder}",
         f"Statement Period : {PERIOD}", f"Opening Balance : {_indian(M1_OPENING)}"],
        C02_M1_COLUMNS, rows, after=[f"Closing Balance : {_indian(M1_TX[-1][5])}"], size=7.5)


def _std_rows(key: str, opening, tx, numbers: bool) -> list[list]:
    """The standard layout of 1_simple: account lines, one header row, the same date and amount style."""
    bank, _, holder, _ = BANKS[key]
    rows = [[SYNTHETIC], ["Bank Name", bank], ["Account Number", H[key]], ["Account Holder", holder],
            ["Statement Period", PERIOD], ["Opening Balance", opening if numbers else _plain(opening)], [],
            STD_HEADER]
    for t, n, r, dr, cr, bal in tx:
        rows.append([t, t[:10], n, r, dr, cr, bal] if numbers else
                    [t, t[:10], n, r, _plain(dr), _plain(cr), _plain(bal)])
    rows.append(["Closing Balance", tx[-1][5] if numbers else _plain(tx[-1][5])])
    return rows


# ---------------------------------------------------------------- pictures

def pictures() -> tuple[dict[str, bytes], list[dict]]:
    """The three pictures (file name -> bytes) and what each shows, in the OCR scorer's format."""
    import io

    dr = shots.Drawer(SEED, CASE_ID)
    dr.banks.update({H["v1"]: "SBI", H["v2"]: "HDFC Bank", H["v3"]: "ICICI Bank"})
    name, bank = BANKS["m1"][2], BANKS["m1"][0]
    v1 = dr.receipt(shots.P("V1", H["u1"], 45000, (2026, 12, 12, 10, 5), H["v1"], H["m1"], name, payee_bank=bank),
                    "V1_receipt.png", dark=False)
    v2 = dr.debit_sms(shots.P("V2", NEAR_UTR, 30000, (2026, 12, 12, 11, 10), H["v2"], H["m1"], name), "V2_sms.png")
    v3 = dr.receipt(shots.P("V3", H["u3"], 10000, (2026, 12, 12, 11, 40), H["v3"], H["m1"], name, payee_bank=bank),
                    "V3_receipt.png", dark=True)
    files = {}
    for s in (v1, v2, v3):
        buf = io.BytesIO()
        s.pop("_im").save(buf, "PNG")
        files[s["file"]] = buf.getvalue()
    samples = [{**v1, "expected": "supports its payment"},
               {**v2, "note": f"the UTR printed one digit off the bank's ({H['u2']}): {NEAR_UTR}",
                "expected": "CLAIM_NOT_FOUND: its UTR is not in the trail (one digit off the bank's UTR)"},
               {**v3, "expected": "supports its payment"}]
    return files, samples


# ---------------------------------------------------------------- the case

def _complaint(ack, who, bank, acct, utr, when, amount, story) -> bytes:
    details = [f"Acknowledgement Number : {ack}", f"Complainant : {who}", "Category : Online Financial Fraud",
               "Sub Category : Investment Scam / Trading App Fraud"]
    page = pm.statement_pages([*COMPLAINT_TITLE, SYNTHETIC], details, COMPLAINT_COLUMNS,
                              [["1", bank, acct, utr, when, amount]], after=[f"Incident: {story}"])
    return pm.text_pdf(page)


def case_meta() -> dict:
    """What the officer types in "Open a new case" (kept in the truth folder, not in the incoming folder)."""
    meta = _meta(CASE_ID, FIR, FIR_DATE, [H["ack1"], H["ack2"], H["ack3"]],
                 f"6th deep layers: four layers of mule accounts, a loop, a refund and two exits, FIR {FIR}/2026")
    CaseMeta.model_validate(meta)
    return meta


def _expected_checks(report_rows: dict[str, list[tuple[int, list]]]) -> dict:
    """What the engine should raise on this case, and what it cannot raise today."""
    def where(ack: str, pred) -> list[dict]:
        return [{"file": f"trail_report/{H[ack]}.xlsx", "sheet": "Action Taken by Bank", "row": n}
                for n, r in report_rows[ack] if pred(r)]

    gap_rows = where("ack1", lambda r: r[1] == H["u45"])
    aeps_rows = where("ack1", lambda r: r[2] == "AEPS")
    loop_rows = where("ack1", lambda r: r[1] == H["u42"])
    back_rows = where("ack1", lambda r: r[1] == H["back"])
    return {
        "case_id": CASE_ID,
        "_how": ("data/build_deep_layers_case.py: the checks planted in this case, per feature. A target, not a "
                 "measured result: the checks of the current code are whatever the pipeline raises "
                 "(tests/test_case6_deep_layers.py checks the ones marked fires: true). The case truth file "
                 "(TruthFile) has no field for the checks the engine cannot raise, so they are kept here."),
        "boxes": {"victims": 3, "mule_accounts": 5, "exits": 2, "total": 10,
                  "why": "the website draws a trail whole only up to 12 boxes"},
        "planted": [
            {"code": "TIME_GAP", "severity": "warn", "fires": True, "utr": H["u45"],
             "statement": {"file": "statements/M4_federal.csv", "ts": "2026-12-12T15:10:44+05:30"},
             "report": {**gap_rows[0], "ts": "2026-12-15T11:20:00+05:30"},
             "why": ("trail.py raises TIME_GAP when two documents print one payment (same UTR and amount) more than "
                     "24 hours apart; M4's statement debits the payment to M5 on 12 Dec 15:10, the trail report "
                     "prints it on 15 Dec 11:20. The statement's time is used.")},
            {"code": "REPORT_ROW_NO_STATEMENT", "severity": "warn", "fires": True, "account": H["m5"],
             "rows": aeps_rows,
             "why": ("M5's AePS cash-out is in the trail report only and no statement covers M5; its hold is a "
                     "ceiling and a next-bank notice asks for the facts. (The payment into M5 is in M4's statement, "
                     "so it is joined and raises no such check.)")},
            {"code": "CLAIM_NOT_FOUND", "severity": "warn", "fires": True, "file": "screenshots/V2_sms.png",
             "utr_shown": NEAR_UTR, "bank_utr": H["u2"],
             "why": ("the near-miss UTR in V2's SMS: claims.match looks a picture's UTR up exactly, so a UTR one digit "
                     "off is 'not in the trail yet'. This is what the near miss raises today, not UTR_NEAR_MISS.")}],
        "not_raised_by_engine": [
            {"code": "LOOP_DETECTED", "planted": "M4 sends Rs 4,000 back to M2 (UTR " + H["u42"] + ")",
             "rows": loop_rows,
             "today": ("the code is in CONTRACTS (CheckCode) but no module raises it. The split follows the loop "
                       "(split/engine.py: 'loops keep their tags'), so M2's hold includes the money that came back; "
                       "the trail drawing shows the arrow M4 -> M2.")},
            {"code": "PAID_BACK_TO_VICTIM", "planted": "M1 sends Rs 5,000 back to V1 (UTR " + H["back"] + ")",
             "rows": back_rows,
             "today": ("no module raises the check. The money is handled: the statement row's category is "
                       "paid_back_to_victim (trail._category), and the split takes it out of M1 as money returned "
                       "to a victim (not held). V1's net loss is Rs 40,000, but the engine keeps the victim's "
                       "loss_net_paise at the gross Rs 45,000 (already_restored_paise 0): no share here reaches the "
                       "net loss, so no share is capped wrongly in this case.")},
            {"code": "UTR_NEAR_MISS", "planted": f"V2's SMS shows UTR {NEAR_UTR}; the bank's is {H['u2']}",
             "today": ("no module raises it. A near miss between a statement row and a trail-report row was not "
                       "planted instead: the two rows would not join (exact UTR), so one payment would become two "
                       "and the money would be counted twice. The picture raises CLAIM_NOT_FOUND (above).")}],
    }


def build(incoming: Path = INCOMING, truths: Path = SHOWN_TRUTH) -> Path:
    """Write the incoming case folder and its truth files (the same bytes on every build)."""
    folder = incoming / CASE_ID
    if folder.exists():
        shutil.rmtree(folder)
    st = folder / "statements"
    st.mkdir(parents=True)
    m1_pages = _m1_pages()
    (st / "M1_indian.pdf").write_bytes(pm.text_pdf(m1_pages))
    m2_rows = _std_rows("m2", M2_OPENING, M2_TX, numbers=True)
    wb = Workbook()
    wb.active.title = "Statement"
    for r in m2_rows:
        wb.active.append(r)
    _save_xlsx(wb, st / "M2_indusind.xlsx")
    m3_rows = _std_rows("m3", M3_OPENING, M3_TX, numbers=False)
    _write_csv(st / "M3_canara.csv", m3_rows)
    m4_rows = _std_rows("m4", M4_OPENING, M4_TX, numbers=False)
    _write_csv(st / "M4_federal.csv", m4_rows)

    layers = _layers()
    report_rows = {}
    stories = {"ack1": ("a WhatsApp 'investment club' gave stock tips and a trading app; I paid Rs 45,000 to buy IPO "
                        "shares, was allowed to withdraw Rs 5,000 'profit', then could not withdraw more."),
               "ack2": ("a member of a stock-tips group told me to deposit Rs 30,000 in a trading app for a block "
                        "deal; the app then asked for a 'tax' before any withdrawal."),
               "ack3": ("I joined a stock-trading group after an advertisement and paid Rs 10,000 as a 'VIP "
                        "membership' for its trading app; the group removed me the same day.")}
    pays = {"ack1": ("v1", H["u1"], "12/12/2026 10:05 AM", 45000, f"{DAY} 10:05", "45,000.00", stories["ack1"]),
            "ack2": ("v2", H["u2"], "12/12/2026 11:10 AM", 30000, f"{DAY} 11:10", "30,000.00", stories["ack2"]),
            "ack3": ("v3", H["u3"], "12/12/2026 11:40 AM", 10000, f"{DAY} 11:40", "10,000.00", stories["ack3"])}
    (folder / "complaints").mkdir()
    for ack, (v, utr, when, amount, day_time, shown, story) in pays.items():
        who, bank, _ = VICTIMS[v]
        _trail_report(folder / "trail_report" / f"{H[ack]}.xlsx", H[ack],
                      [[who, H[v], utr, when, amount, bank, "Investment Scam / Trading App Fraud"]], layers[ack])
        report_rows[ack] = _report_rows(layers[ack])
        (folder / "complaints" / f"{H[ack]}.pdf").write_bytes(
            _complaint(H[ack], who, bank, H[v], utr, day_time, shown, story))

    pics, samples = pictures()
    (folder / "screenshots").mkdir()
    for name, data in pics.items():
        (folder / "screenshots" / name).write_bytes(data)

    truths.mkdir(parents=True, exist_ok=True)
    (truths / "screens").mkdir(exist_ok=True)
    meta = case_meta()
    (truths / f"{CASE_ID}.case_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8",
                                                      newline="\n")

    statements = [("statements/M1_indian.pdf", "m1"), ("statements/M2_indusind.xlsx", "m2"),
                  ("statements/M3_canara.csv", "m3"), ("statements/M4_federal.csv", "m4")]
    row_classes = [{"file": "statements/M1_indian.pdf", "row": _printed_line(m1_pages[0], _wrapped(n)[0]),
                    "class": "trail"} for _, n, *_ in M1_TX]
    for file, rows, tx in (("statements/M2_indusind.xlsx", m2_rows, M2_TX), ("statements/M3_canara.csv", m3_rows,
                                                                              M3_TX),
                           ("statements/M4_federal.csv", m4_rows, M4_TX)):
        row_classes += [{"file": file, "row": _row_of(rows, n), "class": "trail"} for _, n, *_ in tx]
    holds = [{"account_or_upi": H[k], "hold_paise": _rs(r), "hold_kind": kind} for k, (r, kind) in HOLDS.items()]
    transfers = [(H["u1"], "v1", "m1", 45000), (H["back"], "m1", "v1", 5000), (H["u2"], "v2", "m1", 30000),
                 (H["u3"], "v3", "m1", 10000), (H["u12"], "m1", "m2", 32000), (H["u13"], "m1", "m3", 24000),
                 (H["u24"], "m2", "m4", 24000), (H["u34"], "m3", "m4", 12000), (H["u42"], "m4", "m2", 4000),
                 (H["u45"], "m4", "m5", 30000)]
    truth = {
        "case_id": CASE_ID,
        "victims": [{"victim_id": "V1", "loss_gross_paise": _rs(45000), "loss_net_paise": _rs(40000),
                     "seed_utrs": [H["u1"]]},
                    {"victim_id": "V2", "loss_gross_paise": _rs(30000), "loss_net_paise": _rs(30000),
                     "seed_utrs": [H["u2"]]},
                    {"victim_id": "V3", "loss_gross_paise": _rs(10000), "loss_net_paise": _rs(10000),
                     "seed_utrs": [H["u3"]]}],
        "file_kinds": [{"file": f, "kind": "statement"} for f, _ in statements]
        + [{"file": f"trail_report/{H[a]}.xlsx", "kind": "trail_report"} for a in ("ack1", "ack2", "ack3")]
        + [{"file": f"complaints/{H[a]}.pdf", "kind": "ncrp_complaint"} for a in ("ack1", "ack2", "ack3")]
        + [{"file": f"screenshots/{n}", "kind": "screenshot"} for n in pics],
        "transfers": [{"utr": u, "from": H[a], "to": H[b], "amount_paise": _rs(r)} for u, a, b, r in transfers],
        "row_classes": row_classes,
        "party_classes": [*({"account_or_upi": H[v], "class": "victim", "layer": None} for v in ("v1", "v2", "v3")),
                          {"account_or_upi": H["m1"], "class": "mule", "layer": 1},
                          {"account_or_upi": H["m2"], "class": "mule", "layer": 2},
                          {"account_or_upi": H["m3"], "class": "mule", "layer": 2},
                          {"account_or_upi": H["m4"], "class": "mule", "layer": 3},
                          {"account_or_upi": H["m5"], "class": "mule", "layer": 4}],
        "splits": {rule: {"holds": holds, "shares": [{"victim_id": v, "total_paise": _rs(x)} for v, x in s.items()]}
                   for rule, s in SHARES.items()},
        "next_notices": [{"account_or_upi": H["m5"], "ceiling_paise": _rs(30000)}],
        "action_order": [H[k] for k in ACTION_ORDER],
        "planted": [{"id": "P1", "kind": "time_gap_between_documents", "file": f"trail_report/{H['ack1']}.xlsx",
                     "expect_check": "TIME_GAP", "is_decoy": False},
                    {"id": "P2", "kind": "statement_not_received", "file": f"trail_report/{H['ack1']}.xlsx",
                     "expect_check": "REPORT_ROW_NO_STATEMENT", "is_decoy": False},
                    {"id": "P3", "kind": "screenshot_utr_one_digit_off", "file": "screenshots/V2_sms.png",
                     "expect_check": "CLAIM_NOT_FOUND", "is_decoy": False}],
        "fields": [{"file": f"screenshots/{s['file']}", "utr": s["utr"], "amount_paise": s["amount_paise"],
                    "payer": s["payer"], "payee": s["payee"], "ts": s["ts"]} for s in samples],
        "sop_illustration": None,
    }
    TruthFile.model_validate(truth)
    (truths / f"{CASE_ID}.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8", newline="\n")
    how = (f"data/build_deep_layers_case.py (seed {SEED}): V1's receipt, V2's debit SMS with the UTR one digit off and "
           f"V3's receipt (dark), drawn with data/build_case_screenshots.py; images in "
           f"data/incoming/{CASE_ID}/screenshots/")
    (truths / "screens" / f"{CASE_ID}.json").write_text(
        json.dumps({"_how": how, "samples": samples}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
        newline="\n")
    sources = {"case_id": CASE_ID, "source_case": None, "source_builder": "data/build_deep_layers_case.py",
               "built_by": "data/build_deep_layers_case.py", "files": {
                   "statements/M1_indian.pdf": {"how": "text PDF, the time under the date, narrations wrapped",
                                                "utrs": [H["u1"], H["back"], H["u2"], H["u3"], H["u12"], H["u13"]],
                                                "other_rows": "the Rs 5,000 paid back to V1"},
                   "statements/M2_indusind.xlsx": {"how": "XLSX, the standard layout of 1_simple",
                                                   "utrs": [H["u12"], H["u24"], H["u42"]],
                                                   "other_rows": "the loop: Rs 4,000 back from M4"},
                   "statements/M3_canara.csv": {"how": "CSV, the standard layout", "utrs": [H["u13"], H["u34"]],
                                                "other_rows": "POS Rs 6,000 at a jeweller"},
                   "statements/M4_federal.csv": {"how": "CSV, the standard layout",
                                                 "utrs": [H["u24"], H["u34"], H["u42"], H["u45"]],
                                                 "other_rows": "the payment to M5 on 12 Dec (the report: 15 Dec)"},
                   f"trail_report/{H['ack1']}.xlsx": {"how": ("trail report: V1 to M1, the refund to V1, M1 to M2, "
                                                              "M2 to M4, the loop M4 to M2, M4 to M5 (printed 15 "
                                                              "Dec), M5's AePS"),
                                                      "utrs": [H["u1"], H["back"], H["u12"], H["u24"], H["u42"],
                                                               H["u45"]]},
                   f"trail_report/{H['ack2']}.xlsx": {"how": "trail report: V2 to M1, M1 to M3, M3's POS, M3 to M4",
                                                      "utrs": [H["u2"], H["u13"], H["u34"]]},
                   f"trail_report/{H['ack3']}.xlsx": {"how": "trail report: V3 to M1, M1 to M2 (also in ack1's)",
                                                      "utrs": [H["u3"], H["u12"]]},
                   **{f"complaints/{H[a]}.pdf": {"how": "NCRP complaint, text PDF", "utrs": [pays[a][1]]}
                      for a in ("ack1", "ack2", "ack3")},
                   **{f"screenshots/{s['file']}": {"how": s["expected"] + (f"; {s['note']}" if s["note"] else "")}
                      for s in samples}}}
    (truths / f"{CASE_ID}.sources.json").write_text(json.dumps(sources, indent=2, ensure_ascii=False) + "\n",
                                                    encoding="utf-8", newline="\n")
    (truths / f"{CASE_ID}.expected_checks.json").write_text(
        json.dumps(_expected_checks(report_rows), indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
        newline="\n")
    return folder


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    out = build()
    for p in sorted(out.rglob("*")):
        if p.is_file():
            print(p.relative_to(out.parent), p.stat().st_size)
