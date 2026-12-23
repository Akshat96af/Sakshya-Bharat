"""Builds case 5_holds_and_links and its truth files (synthetic data only).

    python data/build_holds_case.py            (from code/)

The four demo cases (1_simple ... 4_messy_files) are one fraud read at four quality levels: they share every mule
account and both acknowledgement numbers, and no trail report has a "Transaction put on hold" row. This case
carries what they lack, on one small screen:
  - bank holds ("Transaction put on hold" rows) that differ from the victim money the engine holds: account A
    over-held, account B under-held, account S held exactly, and account C (no statement) held above its ceiling;
  - its own acknowledgement numbers (31511260000503, 31511260000504), with one mule account, S, that is also in
    1_simple (the same full number: Yes Bank 999200000603, there called M3);
  - a receipt (V1_receipt.png), the same receipt sent again as a JPEG (V1_receipt_resent.jpg), a near copy of it
    with only the amount edited (V2_receipt_edited.png), and an SMS with the same UTR for another payer
    (V2_sms.png).
The checks the features built on 23 Dec (WP1 to WP5) should raise are written to
data/truth/5_holds_and_links.expected_checks.json: the case truth file (TruthFile, CONTRACTS) has no field for them,
and the check codes PICTURE_REUSED, UTR_CLAIMED_TWICE and PICTURE_EDIT_SIGNS are added by CONTRACTS v2.4.

The story (a fake courier parcel "customs fee" fraud; every name, account, UTR and amount is invented), 15 Dec 2026:
  V1 (SBI 999100000503) pays A Rs 40,000 by UPI at 10:05; V2 (HDFC 999100000504) pays A Rs 24,000 by UPI at 10:40.
  A (Punjab National Bank 999200000701, own money 38,250): to B 30,000 (11:02), to S 20,000 (11:20), ATM 6,000
     (11:48). Keeps 8,000 victim + 38,250 own = 46,250.
  B (Kotak Mahindra Bank 999200000702, own 900): from A 30,000; to C 12,000 (11:35), ATM 6,000 (12:10). Keeps
     12,000 victim + 900 own.
  S (Yes Bank 999200000603, the account of 1_simple's M3; opening 21,400 = its closing balance in 1_simple, which
     is other money here): from A 20,000; ATM 5,500 (13:05). Keeps 14,500 victim.
  C (Axis Bank 999200000703, no statement yet): from B 12,000; ATM 3,000 (14:20) as the trail report shows. Up to
     9,000 (a ceiling); its next-bank notice names the 12,000 that arrived.
Worked by hand (holder's own money goes out last; sequence takes the most recent victim money first):
  Holds (both rules): S 14,500, B 12,000, A 8,000 exact; C up to 9,000. Where to act first (amount first): S, B, C, A.
  Sequence: A out to B = V2 24,000 + V1 6,000; to S = V1 20,000; ATM = V1 6,000; A keeps V1 8,000. B (V1 6,000,
     V2 24,000): to C = V2 12,000, ATM = V2 6,000; keeps V1 6,000 + V2 6,000. S keeps V1 14,500.
     Shares (exact holds only): V1 8,000 + 6,000 + 14,500 = 28,500; V2 6,000.
  Pro-rata (V1:V2 = 40:24 = 5:3 at A, carried on): A keeps 5,000/3,000; B gets 18,750/11,250, keeps 7,500/4,500;
     S gets 12,500/7,500, keeps 9,062.50/5,437.50. Shares: V1 21,562.50, V2 12,937.50.
  Bank holds (the hold rows of both trail reports added up): A 28,000 + 17,000 = 45,000, so 37,000 above the victim
     money; B 8,000, so 4,000 of victim money not held; S 14,500, equal; C 11,000, 2,000 above its ceiling of 9,000.
The engine's holds and shares were also checked by running the pipeline (tests/test_case5_holds_and_links.py).
A second person must still check this working (PLAN section 8).
"""

import io
import json
import shutil
import sys
from pathlib import Path

from openpyxl import Workbook
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # run as a script from anywhere
from data import build_case_screenshots as shots  # noqa: E402
from data import pdfmake as pm  # noqa: E402
from data.build_handmade_cases import (  # noqa: E402
    C02_M1_COLUMNS,
    COMPLAINT_COLUMNS,
    COMPLAINT_TITLE,
    SHOWN,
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

CASE_ID = "5_holds_and_links"
FIR = "0307"
SEED = 5
H = {"v1": "999100000503", "v2": "999100000504",
     "a": "999200000701", "b": "999200000702", "c": "999200000703",
     "s": "999200000603",                                   # 1_simple's M3 (Yes Bank), the same full number
     "ack1": "31511260000503", "ack2": "31511260000504",
     "u1": "634910050503", "u2": "634910400504",           # the victims' UPI payments to A
     "utr_ab": "434911020701", "utr_as": "434911200702", "utr_bc": "634911350703"}
BANKS = {"a": ("Punjab National Bank", "PUNB0DDN015", "SYNTHETIC HOLDER SIXTEEN", "PNB"),
         "b": ("Kotak Mahindra Bank", "KKBK0005191", "SYNTHETIC HOLDER SEVENTEEN", "KKBK"),
         "c": ("Axis Bank", "UTIB0001502", "SYNTHETIC HOLDER EIGHTEEN", "AXIS"),
         "s": ("Yes Bank", "YESB0000091", "SYNTHETIC HOLDER THIRTEEN", "YESB")}
DAY = "15-12-2026"
PERIOD = "14-12-2026 to 18-12-2026"
EDITED_AMOUNT = 48000                                      # rupees: what the edited copy of V1's receipt shows
PATCH = "#F4F4F4"                          # the edited amount's fill patch (see edit_amount)
RESENT = {"scale": 1.0, "quality": 80}     # V1's receipt sent again, saved as a JPEG: at 1.0 every quality tried
                                           # (72, 80, 88) reads clean; shrunk to 0.85 or 0.9 the rupee sign or the
                                           # payer read unsure at most qualities (OCR_LOW_CONFIDENCE), checked 23 Dec

# Each mule's statement rows: (time, narration, ref, debit, credit, balance), amounts in rupees.
A_TX = [(f"{DAY} 10:05:12", f"UPI/CR/{H['u1']}/{H['v1']}/SBI", "", None, 40000, 78250),
        (f"{DAY} 10:40:37", f"UPI/CR/{H['u2']}/{H['v2']}/HDFC", "", None, 24000, 102250),
        (f"{DAY} 11:02:08", f"IMPS/DR/{H['utr_ab']}/{H['b']}/KKBK", H["utr_ab"], 30000, None, 72250),
        (f"{DAY} 11:20:44", f"IMPS/DR/{H['utr_as']}/{H['s']}/YESB", H["utr_as"], 20000, None, 52250),
        (f"{DAY} 11:48:20", "ATM-WDL/PUNB0412/HARIDWAR", "", 6000, None, 46250)]
A_OPENING = 38250
B_TX = [(f"{DAY} 11:02:00", f"IMPS/CR/{H['utr_ab']}/{H['a']}/PNB", H["utr_ab"], None, 30000, 30900),
        (f"{DAY} 11:35:00", f"UPI/DR/{H['utr_bc']}/{H['c']}/AXIS", H["utr_bc"], 12000, None, 18900),
        (f"{DAY} 12:10:00", "ATM WDL/KKBK0771/ROORKEE", "", 6000, None, 12900)]
B_OPENING = 900
S_TX = [(f"{DAY} 11:20:44", f"IMPS/CR/{H['utr_as']}/{H['a']}/PNB", H["utr_as"], None, 20000, 41400),
        (f"{DAY} 13:05:00", "ATM-WDL/YESB0091/MUZAFFARNAGAR", "", 5500, None, 35900)]
S_OPENING = 21400                                         # 1_simple's closing balance of the same account
STD_HEADER = ["Txn Date", "Value Date", "Narration", "Ref No", "Debit", "Credit", "Balance"]

# Trail reports: "Transaction put on hold" rows (rupees). A's lien is split across both complaints.
HOLD_WHEN = "16/12/2026 11:30 AM"
BANK_HOLDS = {"a": [("ack1", 28000), ("ack2", 17000)], "b": [("ack2", 8000)], "s": [("ack1", 14500)],
              "c": [("ack2", 11000)]}
ENGINE_HOLDS = {"a": (8000, "exact"), "b": (12000, "exact"), "s": (14500, "exact"), "c": (9000, "ceiling")}


def _rs(rupees) -> int:
    return round(rupees * 100)


def _hold(key: str, rupees: int) -> list:
    """A trail-report row: the bank marked a lien of this amount on the account (the Action Taken row)."""
    bank = BANKS[key][0]
    return [H[key], "", "Transaction put on hold", bank, "", HOLD_WHEN, rupees, rupees, "",
            "Lien marked on the account", f"{bank} Nodal Officer", "Next day"]


def _layers() -> dict[str, dict[int, list[list]]]:
    """What each acknowledgement's trail report lists under "Action Taken by Bank", layer by layer."""
    a, b, c, s = (BANKS[k][0] for k in "abcs")
    holds = {(k, ack): r for k, rows in BANK_HOLDS.items() for ack, r in rows}
    return {
        "ack1": {1: [_money(H["a"], H["u1"], a, H["v1"], "15/12/2026 10:05 AM", 40000, 40000),
                     _exit(H["a"], "Withdrawal through ATM", a, "15/12/2026 11:48 AM", 6000, 6000,
                           "PUNB0412 / Haridwar"),
                     _hold("a", holds[("a", "ack1")])],
                 2: [_money(H["s"], H["utr_as"], s, H["a"], "15/12/2026 11:20 AM", 20000, 20000),
                     _exit(H["s"], "Withdrawal through ATM", s, "15/12/2026 01:05 PM", 5500, 5500,
                           "YESB0091 / Muzaffarnagar"),
                     _hold("s", holds[("s", "ack1")])]},
        "ack2": {1: [_money(H["a"], H["u2"], a, H["v2"], "15/12/2026 10:40 AM", 24000, 24000),
                     _hold("a", holds[("a", "ack2")])],
                 2: [_money(H["b"], H["utr_ab"], b, H["a"], "15/12/2026 11:02 AM", 30000, 30000),
                     _exit(H["b"], "Withdrawal through ATM", b, "15/12/2026 12:10 PM", 6000, 6000,
                           "KKBK0771 / Roorkee"),
                     _hold("b", holds[("b", "ack2")])],
                 3: [_money(H["c"], H["utr_bc"], c, H["b"], "15/12/2026 11:35 AM", 12000, 12000),
                     _exit(H["c"], "Withdrawal through ATM", c, "15/12/2026 02:20 PM", 3000, 3000,
                           "UTIB0388 / Meerut"),
                     _hold("c", holds[("c", "ack2")])]}}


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
    """A narration on two printed lines, as D1's banks wrap it: 'IMPS/DR/<utr>/' + the rest."""
    parts = narration.split("/")
    keep = 3 if len(parts) > 3 else 2
    return "/".join(parts[:keep]) + "/", "/".join(parts[keep:])


def _a_pages() -> list[list[tuple]]:
    """A's statement as a text PDF (Punjab National Bank), the time printed under the date, narrations wrapped."""
    bank, _, holder, _ = BANKS["a"]
    rows = [[f"{t[:10]}\n{t[11:]}", t[:10], "\n".join(_wrapped(n)), r, _indian(dr), _indian(cr), _indian(bal)]
            for t, n, r, dr, cr, bal in A_TX]
    return pm.statement_pages(
        [bank, SYNTHETIC],
        [f"Bank Name : {bank}", f"Account Number : {H['a']}", f"Account Name : {holder}",
         f"Statement Period : {PERIOD}", f"Opening Balance : {_indian(A_OPENING)}"],
        C02_M1_COLUMNS, rows, after=[f"Closing Balance : {_indian(A_TX[-1][5])}"], size=7.5)


def _std_rows(key: str, opening, tx, numbers: bool) -> list[list]:
    """The standard layout of 1_simple: account lines, one header row, the same date and amount style."""
    bank, _, holder, _ = BANKS[key]
    period = "11-12-2026 to 18-12-2026" if key == "s" else PERIOD
    rows = [[SYNTHETIC], ["Bank Name", bank], ["Account Number", H[key]], ["Account Holder", holder],
            ["Statement Period", period], ["Opening Balance", opening if numbers else _plain(opening)], [],
            STD_HEADER]
    for t, n, r, dr, cr, bal in tx:
        rows.append([t, t[:10], n, r, dr, cr, bal] if numbers else
                    [t, t[:10], n, r, _plain(dr), _plain(cr), _plain(bal)])
    rows.append(["Closing Balance", tx[-1][5] if numbers else _plain(tx[-1][5])])
    return rows


# ---------------------------------------------------------------- pictures

def _amount_box(im: Image.Image, text: str) -> tuple[int, int, int, int]:
    """Where make_synth.app printed the receipt's amount (centred at x = W/2, y = 350, Segoe UI Bold 80)."""
    d = ImageDraw.Draw(im)
    return d.textbbox((shots.ms.W // 2, 350), text, font=shots.ms.font("segoeuib.ttf", 80), anchor="mm")


def edit_amount(im: Image.Image, old_text: str, new_text: str) -> Image.Image:
    """The amount painted over and typed again, as a phone editor does it: a fill patch over the old figure in a
    near-white the editor picked (#F4F4F4 on the receipt's #FFFFFF), the new one in a near font (Arial Bold 77, not
    Segoe UI Bold 80), two pixels right and one down. Measured 23 Dec with sakshya_trail/authentic.py as it stands:
    this patch gives one weak sign (box_background) and the amount still reads Rs 48,000 (conf 0.89); an exact white
    patch gives no sign at all, and digits pasted from a JPEG copy left the amount unread."""
    im = im.copy()
    x0, y0, x1, y1 = _amount_box(im, old_text)
    d = ImageDraw.Draw(im)
    d.rectangle((x0 - 6, y0 - 4, x1 + 6, y1 + 4), fill=PATCH)
    d.text((shots.ms.W // 2 + 2, 351), new_text, font=shots.ms.font("arialbd.ttf", 77), fill="#202124", anchor="mm")
    return im


def _jpeg(im: Image.Image, scale: float, quality: int) -> bytes:
    im = im.convert("RGB")
    if scale != 1.0:
        im = im.resize((round(im.width * scale), round(im.height * scale)), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def pictures() -> tuple[dict[str, bytes], list[dict]]:
    """The four pictures (file name -> bytes) and what each shows, in the OCR scorer's format."""
    dr = shots.Drawer(SEED, CASE_ID)
    dr.banks.update({H["v1"]: "SBI", H["v2"]: "HDFC Bank"})
    name = BANKS["a"][2]
    when = (2026, 12, 15, 10, 5)
    pay = shots.P("V1", H["u1"], 40000, when, H["v1"], H["a"], name, payee_bank=BANKS["a"][0])
    rec = dr.receipt(pay, "V1_receipt.png", dark=False)
    im = rec.pop("_im")
    old = dr.amount_text(pay.amt)
    new = dr.amount_text(EDITED_AMOUNT * 100)
    edited = edit_amount(im, old, new)
    sms = dr.debit_sms(shots.P("V2", H["u1"], 40000, when, H["v2"], H["a"], name), "V2_sms.png")
    sms_im = sms.pop("_im")
    files = {"V1_receipt.png": _png(im), "V1_receipt_resent.jpg": _jpeg(im, **RESENT),
             "V2_receipt_edited.png": _png(edited), "V2_sms.png": _png(sms_im)}
    samples = [
        {**rec, "expected": "supports its payment"},
        {**rec, "file": "V1_receipt_resent.jpg", "expected": "supports its payment; the same receipt sent again",
         "degraded": dict(RESENT)},
        {**rec, "file": "V2_receipt_edited.png", "amount_paise": EDITED_AMOUNT * 100,
         "note": f"V1_receipt.png with only the amount edited ({old} painted over, {new} typed in Arial Bold)",
         "expected": "a near copy of V1_receipt.png with another amount; the bank's amount differs"},
        {**sms, "note": "the UTR of V1's payment, debited from another account (XX0504, Victim 2's)",
         "expected": "the same UTR as V1_receipt.png for another payer"},
    ]
    return files, samples


# ---------------------------------------------------------------- the case

def _complaint(ack, who, bank, acct, utr, when, amount, story) -> bytes:
    details = [f"Acknowledgement Number : {ack}", f"Complainant : {who}", "Category : Online Financial Fraud",
               "Sub Category : UPI Related Frauds"]
    page = pm.statement_pages([*COMPLAINT_TITLE, SYNTHETIC], details, COMPLAINT_COLUMNS,
                              [["1", bank, acct, utr, when, amount]], after=[f"Incident: {story}"])
    return pm.text_pdf(page)


def _expected_checks(report_rows: dict[str, list[tuple[int, list]]]) -> dict:
    """What the features of 23 Dec (WP1 to WP5) should raise on this case: data/truth/<case>.expected_checks.json."""
    holds = []
    for key in ("a", "b", "s", "c"):
        rows = [{"file": f"trail_report/{H[ack]}.xlsx", "sheet": "Action Taken by Bank", "row": n,
                 "amount_paise": _rs(r[6])}
                for ack in ("ack1", "ack2") for n, r in report_rows[ack]
                if r[0] == H[key] and r[2] == "Transaction put on hold"]
        bank_holds = sum(r["amount_paise"] for r in rows)
        engine, kind = ENGINE_HOLDS[key]
        diff = bank_holds - _rs(engine)
        situation = ("above_ceiling" if kind == "ceiling" and diff > 100 else "within_ceiling" if kind == "ceiling"
                     else "over" if diff > 100 else "under" if diff < -100 else "equal")
        holds.append({"account": H[key], "bank": BANKS[key][0], "label": key.upper(),
                      "statement": key != "c", "hold_rows": rows, "bank_holds_paise": bank_holds,
                      "victim_money_paise": _rs(engine), "hold_kind": kind, "difference_paise": diff,
                      "situation": situation})
    hd = {h["label"]: h for h in holds}
    return {
        "case_id": CASE_ID,
        "_how": ("data/build_holds_case.py: the checks the features built on 23 Dec should raise on this case, per "
                 "feature (brief: WP1 bank holds, WP2 editing signs, WP3 reused picture, WP4 one UTR claimed twice, "
                 "WP5 cross-case). Money in paise. A target for the features, not a measured result: the checks of "
                 "the current code are whatever the pipeline raises. The case truth file (TruthFile) has no field for "
                 "these, so they are kept here."),
        "report_holds": holds,
        "expected_checks": {
            "WP1_hold_check": [
                {"code": "REPORT_HOLD_DIFFERS", "severity": "warn", "account": hd["A"]["account"],
                 "situation": "over", "amount_paise": hd["A"]["difference_paise"],
                 "says": "Rs 37,000 above the victim money is frozen (bank holds Rs 45,000, victim money Rs 8,000)",
                 "files": sorted({r["file"] for r in hd["A"]["hold_rows"]})},
                {"code": "REPORT_HOLD_DIFFERS", "severity": "warn", "account": hd["B"]["account"],
                 "situation": "under", "amount_paise": -hd["B"]["difference_paise"],
                 "says": "Rs 4,000 of victim money is not held (bank holds Rs 8,000, victim money Rs 12,000); "
                         "points to the s106 notice",
                 "files": sorted({r["file"] for r in hd["B"]["hold_rows"]})},
                {"code": "REPORT_HOLD_DIFFERS", "severity": "warn", "account": hd["C"]["account"],
                 "situation": "above_ceiling", "amount_paise": hd["C"]["difference_paise"],
                 "says": "no statement: the bank holds Rs 11,000, above the ceiling of Rs 9,000 by Rs 2,000",
                 "files": sorted({r["file"] for r in hd["C"]["hold_rows"]})}],
            "WP1_no_check_on": [hd["S"]["account"]],
            "WP2_editing_signs": [
                {"code": "PICTURE_EDIT_SIGNS", "severity": "warn", "file": "screenshots/V2_receipt_edited.png",
                 "expected": "possible",
                 "why": ("the amount was painted over with a near-white patch and typed again in another font; "
                         "authentic.signs gave one weak sign (box_background) on 23 Dec, but the detector flagged "
                         "only 32 of 132 edited pictures on the unseen set, so a miss here is not a failure")}],
            "WP2_no_check_on": ["screenshots/V1_receipt.png", "screenshots/V1_receipt_resent.jpg",
                                "screenshots/V2_sms.png"],
            "WP3_reused_picture": [
                {"code": "PICTURE_REUSED", "severity": "warn", "file": "screenshots/V1_receipt_resent.jpg",
                 "other_file": "screenshots/V1_receipt.png", "values": "same",
                 "says": "the same receipt was sent twice"},
                {"code": "PICTURE_REUSED", "severity": "warn", "file": "screenshots/V2_receipt_edited.png",
                 "other_file": "screenshots/V1_receipt.png", "values": "differs", "field": "amount",
                 "this_paise": _rs(EDITED_AMOUNT), "other_paise": _rs(40000),
                 "says": "a near copy of another picture with a different amount; compare both"}],
            "WP3_note": ("V1_receipt_resent.jpg and V2_receipt_edited.png are both near copies of V1_receipt.png, "
                         "so they are near copies of each other too; a check for that pair (values differ) is "
                         "also right. V2_sms.png is no copy of anything."),
            "WP4_utr_claimed_twice": [
                {"code": "UTR_CLAIMED_TWICE", "severity": "warn", "utr": H["u1"],
                 "file": "screenshots/V2_receipt_edited.png", "other_file": "screenshots/V1_receipt.png",
                 "differs": "amount", "this": _rs(EDITED_AMOUNT), "other": _rs(40000)},
                {"code": "UTR_CLAIMED_TWICE", "severity": "warn", "utr": H["u1"],
                 "file": "screenshots/V2_sms.png", "other_file": "screenshots/V1_receipt.png",
                 "differs": "payer", "this": "acct:0504", "other": "acct:0503"}],
            "WP4_note": ("V1_receipt.png and V1_receipt_resent.jpg claim the same UTR, payer and amount: they support "
                         "each other, no check. The edited receipt and the SMS differ from each other as well "
                         "(amount and payer), and from the resent copy as V1_receipt.png does: checks for those "
                         "pairs name the same difference."),
            "WP5_cross_case": [
                {"code": "ACCOUNT_IN_OTHER_CASE", "severity": "warn", "kind": "account", "value": H["s"],
                 "other_cases": ["1_simple", "2_mistakes_in_xl", "3_distorted_image", "4_messy_files"],
                 "why": ("Yes Bank 999200000603 is 1_simple's M3 (also in cases 2 to 4, the same fraud read at "
                         "other quality levels); no acknowledgement number is shared with any of them")}],
            "WP5_same_complaints": {
                "between": ["1_simple", "2_mistakes_in_xl", "3_distorted_image", "4_messy_files"],
                "ack_nos": ["31511260000501", "31511260000502"],
                "expected": "one info line per pair ('case X holds the same complaints'), no ACCOUNT_IN_OTHER_CASE",
                "this_case": "shares no acknowledgement number with them, so the account link is a warning"},
        },
    }


def build(cases: Path = SHOWN, truths: Path = SHOWN_TRUTH) -> Path:
    """Write the case folder and its truth files (the same bytes on every build)."""
    folder = cases / CASE_ID
    if folder.exists():
        shutil.rmtree(folder)
    st = folder / "statements"
    st.mkdir(parents=True)
    a_pages = _a_pages()
    (st / "A_pnb.pdf").write_bytes(pm.text_pdf(a_pages))
    b_rows = _std_rows("b", B_OPENING, B_TX, numbers=True)
    wb = Workbook()
    wb.active.title = "Statement"
    for r in b_rows:
        wb.active.append(r)
    _save_xlsx(wb, st / "B_kotak.xlsx")
    s_rows = _std_rows("s", S_OPENING, S_TX, numbers=False)
    _write_csv(st / "S_yes.csv", s_rows)

    layers = _layers()
    report_rows = {}
    for ack, victim, bank, amount, utr, when in (
            ("ack1", "Victim 1", "State Bank of India", 40000, H["u1"], "15/12/2026 10:05 AM"),
            ("ack2", "Victim 2", "HDFC Bank", 24000, H["u2"], "15/12/2026 10:40 AM")):
        acct = H["v1"] if ack == "ack1" else H["v2"]
        _trail_report(folder / "trail_report" / f"{H[ack]}.xlsx", H[ack],
                      [[victim, acct, utr, when, amount, bank, "UPI Related Frauds"]], layers[ack])
        report_rows[ack] = _report_rows(layers[ack])
    (folder / "complaints").mkdir()
    for ack, who, bank, acct, utr, when, amount, story in (
            (H["ack1"], "Victim 1", "State Bank of India", H["v1"], H["u1"], f"{DAY} 10:05", "40,000.00",
             "a caller said a parcel in my name was held at customs; to release it I paid Rs 40,000 by UPI."),
            (H["ack2"], "Victim 2", "HDFC Bank", H["v2"], H["u2"], f"{DAY} 10:40", "24,000.00",
             "a message said my parcel needed a customs fee before delivery; I paid Rs 24,000 by UPI.")):
        (folder / "complaints" / f"{ack}.pdf").write_bytes(_complaint(ack, who, bank, acct, utr, when, amount, story))

    pics, samples = pictures()
    (folder / "screenshots").mkdir()
    for name, data in pics.items():
        (folder / "screenshots" / name).write_bytes(data)

    meta = _meta(CASE_ID, FIR, "2026-12-17", [H["ack1"], H["ack2"]],
                 f"5th holds and links: bank holds that differ from the victim money, an account also in case 1, "
                 f"a receipt sent twice and edited, FIR {FIR}/2026")
    CaseMeta.model_validate(meta)
    (folder / "case_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")

    statements = [("statements/A_pnb.pdf", "a"), ("statements/B_kotak.xlsx", "b"), ("statements/S_yes.csv", "s")]
    row_classes = [{"file": "statements/A_pnb.pdf", "row": _printed_line(a_pages[0], _wrapped(n)[0]),
                    "class": "trail"} for _, n, *_ in A_TX]
    row_classes += [{"file": "statements/B_kotak.xlsx", "row": _row_of(b_rows, n), "class": "trail"}
                    for _, n, *_ in B_TX]
    row_classes += [{"file": "statements/S_yes.csv", "row": _row_of(s_rows, n), "class": "trail"}
                    for _, n, *_ in S_TX]
    holds = [{"account_or_upi": H[k], "hold_paise": _rs(r), "hold_kind": kind}
             for k, (r, kind) in ENGINE_HOLDS.items()]
    truth = {
        "case_id": CASE_ID,
        "victims": [{"victim_id": "V1", "loss_gross_paise": _rs(40000), "loss_net_paise": _rs(40000),
                     "seed_utrs": [H["u1"]]},
                    {"victim_id": "V2", "loss_gross_paise": _rs(24000), "loss_net_paise": _rs(24000),
                     "seed_utrs": [H["u2"]]}],
        "file_kinds": [{"file": f, "kind": "statement"} for f, _ in statements]
        + [{"file": f"trail_report/{H[a]}.xlsx", "kind": "trail_report"} for a in ("ack1", "ack2")]
        + [{"file": f"complaints/{H[a]}.pdf", "kind": "ncrp_complaint"} for a in ("ack1", "ack2")]
        + [{"file": f"screenshots/{n}", "kind": "screenshot"} for n in pics],
        "transfers": [{"utr": H["u1"], "from": H["v1"], "to": H["a"], "amount_paise": _rs(40000)},
                      {"utr": H["u2"], "from": H["v2"], "to": H["a"], "amount_paise": _rs(24000)},
                      {"utr": H["utr_ab"], "from": H["a"], "to": H["b"], "amount_paise": _rs(30000)},
                      {"utr": H["utr_as"], "from": H["a"], "to": H["s"], "amount_paise": _rs(20000)},
                      {"utr": H["utr_bc"], "from": H["b"], "to": H["c"], "amount_paise": _rs(12000)}],
        "row_classes": row_classes,
        "party_classes": [{"account_or_upi": H["v1"], "class": "victim", "layer": None},
                          {"account_or_upi": H["v2"], "class": "victim", "layer": None},
                          {"account_or_upi": H["a"], "class": "mule", "layer": 1},
                          {"account_or_upi": H["b"], "class": "mule", "layer": 2},
                          {"account_or_upi": H["s"], "class": "mule", "layer": 2},
                          {"account_or_upi": H["c"], "class": "mule", "layer": 3}],
        "splits": {"sequence": {"holds": holds, "shares": [{"victim_id": "V1", "total_paise": _rs(28500)},
                                                           {"victim_id": "V2", "total_paise": _rs(6000)}]},
                   "pro_rata": {"holds": holds, "shares": [{"victim_id": "V1", "total_paise": _rs(21562.50)},
                                                           {"victim_id": "V2", "total_paise": _rs(12937.50)}]}},
        "next_notices": [{"account_or_upi": H["c"], "ceiling_paise": _rs(12000)}],
        "action_order": [H["s"], H["b"], H["c"], H["a"]],    # amount first (CONTRACTS ActionItem), ceilings too
        "planted": [{"id": "P1", "kind": "statement_not_received", "file": f"trail_report/{H['ack2']}.xlsx",
                     "expect_check": "REPORT_ROW_NO_STATEMENT", "is_decoy": False}],
        "fields": [{"file": f"screenshots/{s['file']}", "utr": s["utr"], "amount_paise": s["amount_paise"],
                    "payer": s["payer"], "payee": s["payee"], "ts": s["ts"]} for s in samples],
        "sop_illustration": None,
    }
    TruthFile.model_validate(truth)
    truths.mkdir(parents=True, exist_ok=True)
    (truths / "screens").mkdir(exist_ok=True)
    (truths / f"{CASE_ID}.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8", newline="\n")
    how = (f"data/build_holds_case.py (seed {SEED}): V1's receipt drawn with data/build_case_screenshots.py, the "
           f"same receipt re-sent as a JPEG, a copy with the amount edited, and an SMS with the same UTR; images in "
           f"data/cases/{CASE_ID}/screenshots/")
    (truths / "screens" / f"{CASE_ID}.json").write_text(
        json.dumps({"_how": how, "samples": samples}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
        newline="\n")
    sources = {"case_id": CASE_ID, "source_case": None, "source_builder": "data/build_holds_case.py",
               "built_by": "data/build_holds_case.py", "files": {
                   "statements/A_pnb.pdf": {"how": "text PDF, the time under the date, narrations wrapped",
                                            "utrs": [H["u1"], H["u2"], H["utr_ab"], H["utr_as"]],
                                            "other_rows": "ATM Rs 6,000"},
                   "statements/B_kotak.xlsx": {"how": "XLSX, the standard layout of 1_simple",
                                               "utrs": [H["utr_ab"], H["utr_bc"]], "other_rows": "ATM Rs 6,000"},
                   "statements/S_yes.csv": {"how": ("CSV, the standard layout; the same Yes Bank account as "
                                                    "1_simple's M3, opening with its closing balance there"),
                                            "utrs": [H["utr_as"]], "other_rows": "ATM Rs 5,500"},
                   f"trail_report/{H['ack1']}.xlsx": {"how": "trail report with hold rows on A and S",
                                                      "utrs": [H["u1"], H["utr_as"]]},
                   f"trail_report/{H['ack2']}.xlsx": {"how": "trail report with hold rows on A, B and C",
                                                      "utrs": [H["u2"], H["utr_ab"], H["utr_bc"]]},
                   f"complaints/{H['ack1']}.pdf": {"how": "NCRP complaint, text PDF", "utrs": [H["u1"]]},
                   f"complaints/{H['ack2']}.pdf": {"how": "NCRP complaint, text PDF", "utrs": [H["u2"]]},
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
