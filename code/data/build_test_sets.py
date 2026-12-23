"""Builds three test cases from case D1_CLEAN's facts, and their truth files (synthetic data only).

    python data/build_test_sets.py            (from code/, after data/build_demo_cases.py): all three cases
    python data/build_test_sets.py --tune     also reads 2_mistakes_in_xl's pictures at every blur level (OCR needed)
    python data/build_test_sets.py --tune3    also reads 3_distorted_image's pictures at every distortion level

Every payment, account, UTR, amount, holder name and bank comes from D1_CLEAN (data/build_demo_cases.py and
data/extra_reference/truth/D1_CLEAN.json). Only the files change: formats, layouts, dates and amounts as printed.
The money answer (transfers, holds and shares under both SOP rules, action order) is D1_CLEAN's, unchanged. New
here: the case ids, the FIR numbers (0304, 0305, 0306), the display names, the branch addresses printed above some
statements (each marked synthetic) and the picture degradations. Which source file and which transactions each file
uses is written to data/truth/<case>.sources.json. 1_simple and 2_mistakes_in_xl were first built as SET1_CLEAN and
SET2_MESSY (22 Dec 2026) and renamed; their files did not change.

1_simple (11 files): every format the app reads, clean. One header row with standard names under the account
lines, the same date and amount style in every table. M1 text PDF (D1's own page), M2 CSV, M3 XLSX, M4 CSV; the
two trail reports (XLSX) and the two NCRP complaints (PDF) byte for byte from D1_CLEAN; D1's three sharp PNGs.
Expected: read with no checks raised; holds and shares equal D1_CLEAN's.

2_mistakes_in_xl (12 files): the same facts as banks really send them.
  M1 Bank of Baroda, CSV split across two files: title and branch address rows, 'Page 1 of 2' and blank rows,
     part 2 starts with a 'BALANCE B/F' row and ends with a totals footer; Tran Date / Value Dt / Narration /
     Chq/Ref No / Withdrawal / Deposit / Balance; dates 09-12-2026 10:12:44; amounts 45,000.00.
  M2 Canara Bank, XLSX with two sheets: 'Account Summary' (account, holder, period, opening and closing, totals)
     and 'Transactions' (no account line; header in row 1); Txn Date / Value Dt / Particulars / Cheque No /
     Debit / Credit / Closing Bal; dates '8 Dec 2026 18:22'; amounts '₹35,000'.
  M3 Yes Bank, text PDF over two pages: bank name and address above, the header repeated on page 2, a totals
     footer; Date / Description / Ref No / Dr / Cr / Running Balance; dates 09/12/26 11:20; amounts 25,000.00.
  M4 ICICI Bank, CSV with one Amount column and a Dr/Cr column, columns in another order (balance before the
     value date, reference last), title rows and a one-cell summary footer; dates 09/12/2026 11:35; amounts 20000.
  Trail reports and complaints: as 1_simple (they come from the portal, not from a bank).
  Pictures: D1's three PNGs, degraded (blur, low resolution, JPEG compression) at the levels in SET2_SHOTS, chosen
     by reading every level of LADDERS with the real reader and with Tesseract alone (`--tune`; the table goes to
     local/runs/set2_screens_tune.md). Measured on 22 Dec 2026: PaddleOCR 3.4.1 (paddlepaddle 3.2.2), Tesseract 5.4.0.
Expected: the same answers as 1_simple; where 2_mistakes_in_xl is not read right, that is a finding about the
reader, not the data.

3_distorted_image (6 files): the four statements in one workbook (one sheet per account, the standard layout), the
two trail reports, Victim 1's complaint, and two payment pictures distorted as phone pictures really arrive: a photo
of the phone screen (tilted, glare, screen lines, soft focus) and a photographed printout (skewed, shadowed, dark,
grainy, shaken, small). Levels in DISTORTED, chosen with `--tune3` (local/runs/distorted_tune.md).
A second person must still check the three truth files (PLAN section 8).
"""

import csv
import io
import json
import shutil
import sys
from pathlib import Path

from openpyxl import Workbook
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # run as a script from anywhere
from data import build_hindi_screens as hindi  # noqa: E402
from data import pdfmake as pm  # noqa: E402
from data.build_demo_cases import D, pages  # noqa: E402
from data.build_handmade_cases import (  # noqa: E402
    CASES,
    SHOWN,
    SHOWN_TRUTH,
    SYNTHETIC,
    TRUTH,
    _printed_line,
    _save_xlsx,
)
from sakshya_trail.contracts import CaseMeta, TruthFile  # noqa: E402

CODE = Path(__file__).resolve().parents[1]
SRC = "D1_CLEAN"
d = D

# What the truth file of D1_CLEAN calls each statement row, by a text printed on that row (D1's own working).
ROWS = {
    "M1": [("INT.PD:01-09-2026", "unrelated"), (f"UPI/CR/{d['utr1']}/", "trail"), (f"NEFT/CR/{d['utr2']}/", "trail"),
           (f"IMPS/DR/{d['utr_m2']}/", "trail"), (f"IMPS/DR/{d['utr_m3']}/", "trail"), ("ATM-WDL/BOBH0533/", "trail")],
    "M2": [(f"UPI/CR/{d['utr_genuine']}/", "genuine"), (f"IMPS/CR/{d['utr_m2']}/", "trail"),
           (f"UPI/DR/{d['utr_m4']}/", "trail"), ("ATM WDL/CNRB0712/", "trail")],
    "M3": [(f"IMPS/CR/{d['utr_m3']}/", "trail"), ("ATM-WDL/YESB0091/", "trail")],
    "M4": [(f"UPI/CR/{d['utr_m4']}/", "trail"), ("ATM-WDL/S1CN000441/", "trail")],
}
UTRS = {"M1": [d["utr1"], d["utr2"], d["utr_m2"], d["utr_m3"]], "M2": [d["utr_genuine"], d["utr_m2"], d["utr_m4"]],
        "M3": [d["utr_m3"]], "M4": [d["utr_m4"]]}
NOTE_ROWS = {"M1": "interest Rs 23, ATM Rs 5,000", "M2": "ATM Rs 6,000", "M3": "ATM Rs 7,000", "M4": "ATM Rs 4,500"}

# Each transaction once, in D1_CLEAN's words: (time, narration, ref, debit, credit, balance), amounts in rupees.
M1_TX = [("01-12-2026 00:15:07", "INT.PD:01-09-2026 TO 30-11-2026", "", None, 23, 1250),
         ("09-12-2026 10:12:44", f"UPI/CR/{d['utr1']}/{d['v1']}/SBI", "", None, 45000, 46250),
         ("09-12-2026 10:41:09", f"NEFT/CR/{d['utr2']}/{d['v2']}/HDFC", d["utr2"], None, 30000, 76250),
         ("09-12-2026 11:02:31", f"IMPS/DR/{d['utr_m2']}/{d['m2']}/CANARA", d["utr_m2"], 35000, None, 41250),
         ("09-12-2026 11:20:15", f"IMPS/DR/{d['utr_m3']}/{d['m3']}/YESB", d["utr_m3"], 25000, None, 16250),
         ("09-12-2026 11:48:52", "ATM-WDL/BOBH0533/RISHIKESH", "", 5000, None, 11250)]
M2_TX = [("08-12-2026 18:22:00", f"UPI/CR/{d['utr_genuine']}/{d['genuine']}/ICICI", d["utr_genuine"], None, 1500,
          2300),
         ("09-12-2026 11:02:00", f"IMPS/CR/{d['utr_m2']}/{d['m1']}/BOB", d["utr_m2"], None, 35000, 37300),
         ("09-12-2026 11:35:00", f"UPI/DR/{d['utr_m4']}/{d['m4']}/ICICI", d["utr_m4"], 20000, None, 17300),
         ("09-12-2026 12:10:00", "ATM WDL/CNRB0712/DEHRADUN", "", 6000, None, 11300)]
M3_TX = [("09-12-2026 11:20:15", f"IMPS/CR/{d['utr_m3']}/{d['m1']}/BOB", d["utr_m3"], None, 25000, 28400),
         ("09-12-2026 13:05:00", "ATM-WDL/YESB0091/MUZAFFARNAGAR", "", 7000, None, 21400)]
M4_TX = [("09-12-2026 11:35:00", f"UPI/CR/{d['utr_m4']}/{d['m2']}/CANARA", d["utr_m4"], None, 20000, 20600),
         ("09-12-2026 14:20:00", "ATM-WDL/S1CN000441/MEERUT", "", 4500, None, 16100)]
HOLDERS = {"M1": ("Bank of Baroda", d["m1"], "SYNTHETIC HOLDER ELEVEN", 1227),
           "M2": ("Canara Bank", d["m2"], "SYNTHETIC HOLDER TWELVE", 800),
           "M3": ("Yes Bank", d["m3"], "SYNTHETIC HOLDER THIRTEEN", 3400),
           "M4": ("ICICI Bank", d["m4"], "SYNTHETIC HOLDER FOURTEEN", 600)}
PERIOD = "01-12-2026 to 10-12-2026"
COMMON = [f"trail_report/{d['ack1']}.xlsx", f"trail_report/{d['ack2']}.xlsx", f"complaints/{d['ack1']}.pdf",
          f"complaints/{d['ack2']}.pdf"]
SCREENS = ["V1_receipt.png", "V2_fund_transfer.png", "chat_instruction.png"]

# 2_mistakes_in_xl's pictures: (D1 picture, new name, how). Each level is the strongest one in LADDERS at which the
# app's reader (PaddleOCR first) still reads the key fields right and neither engine alone gives a wrong value
# (`--tune`):
#   V1 blur 1.6: PaddleOCR reads every key field up to blur 2.4, but Tesseract alone gives a wrong UPI ID from 2.0.
#   V2 scale 0.42: PaddleOCR keeps UTR, amount and payee down to 0.42 (0.35 loses the payee; Tesseract alone gives a
#      wrong UTR at 0.35). Its time is unread at every JPEG level, even full size at quality 30: PaddleOCR prints
#      '09-Dec-202610:41:00' (no space) and the date rule does not take it. Kept, and reported as a reader finding.
#   chat quality 15: PaddleOCR is right down to quality 6; Tesseract alone takes the account number as a UTR at 10.
SET2_SHOTS = [("V1_receipt.png", "V1_receipt_blurred.jpg", {"blur": 1.6, "quality": 60}),
              ("V2_fund_transfer.png", "V2_fund_transfer_lowres.jpg", {"scale": 0.42, "quality": 60}),
              ("chat_instruction.png", "chat_instruction_forwarded.jpg", {"scale": 0.6, "quality": 15})]
LADDERS = {"V1_receipt.png": [{"blur": b, "quality": 60} for b in (0.8, 1.2, 1.6, 2.0, 2.4, 2.8, 3.2)],
           "V2_fund_transfer.png": [{"scale": s, "quality": 60} for s in (0.9, 0.8, 0.7, 0.6, 0.5, 0.42, 0.35, 0.3,
                                                                             0.25)]
           + [{"scale": s, "enlarge": True, "quality": 60} for s in (0.6, 0.5, 0.42, 0.35, 0.3)]
           + [{"quality": q} for q in (30, 15)],
           "chat_instruction.png": [{"scale": 0.6, "quality": q} for q in (40, 25, 15, 10, 6)]}


# ---------------------------------------------------------------- small helpers

def _rs(rupees) -> int:
    return round(rupees * 100)


def _plain(v) -> str:
    return "" if v is None else f"{v:.2f}"


def _indian(v, decimals=True) -> str:
    """45000 -> '45,000.00' (Indian grouping: 1,20,000)."""
    if v is None:
        return ""
    whole, frac = divmod(round(v * 100), 100)
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        s = ",".join([head, *groups, tail]) if head else ",".join([*groups, tail])
    return f"{s}.{frac:02d}" if decimals else s


def _write_csv(path: Path, rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)


def _row_of(rows: list[list], text: str) -> int:
    """1-based row number (as the reader counts CSV and sheet rows) of the first row with a cell holding text."""
    return next(i for i, r in enumerate(rows, 1) if any(text in str(c) for c in r))


def _pdf_line(pages_: list[list[tuple]], text: str) -> int:
    """The printed line (on its page) of the first item that starts with text."""
    page = next(p for p in pages_ if any(it[3].startswith(text) for it in p))
    return _printed_line(page, next(it[3] for it in page if it[3].startswith(text)))


def _sheet(ws, rows: list[list]) -> None:
    for r in rows:
        ws.append(r)


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _dmy(ts: str, style: str) -> str:
    """'09-12-2026 10:12:44' printed the way a bank prints it."""
    day, mon, year = ts[:10].split("-")
    hm = ts[11:16]
    if style == "slash_yy":
        return f"{day}/{mon}/{year[2:]} {hm}"
    if style == "slash":
        return f"{day}/{mon}/{year} {hm}"
    if style == "words":
        return f"{int(day)} {MONTHS[int(mon) - 1]} {year} {hm}"
    return ts



def degrade(im: Image.Image, blur: float = 0.0, scale: float = 1.0, quality: int | None = None,
            enlarge: bool = False) -> Image.Image:
    """A sharper picture made worse the way phones and chat apps do: shrunk (and, with enlarge, blown back up to
    its first size, as a thumbnail shown full screen), blurred, saved as a JPEG."""
    im = im.convert("RGB")
    if scale != 1.0:
        size = im.size
        im = im.resize((round(im.width * scale), round(im.height * scale)), Image.Resampling.BILINEAR)
        if enlarge:
            im = im.resize(size, Image.Resampling.BILINEAR)
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    if quality:
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
        im = Image.open(io.BytesIO(buf.getvalue()))
        im.load()
    return im


def _jpeg_bytes(im: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _picture(name: str, how: dict) -> bytes:
    """D1_CLEAN's picture degraded as `how` says, as JPEG bytes."""
    im = degrade(Image.open(CASES / SRC / "screenshots" / name), **{k: v for k, v in how.items() if k != "quality"})
    return _jpeg_bytes(im, how["quality"])


def _fresh(case_id: str) -> Path:
    folder = SHOWN / case_id
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    return folder


def _copy_common(folder: Path) -> None:
    for rel in COMMON:
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(CASES / SRC / rel, folder / rel)


def _meta(case_id: str, fir_no: str, name: str) -> dict:
    meta = json.loads((CASES / SRC / "case_meta.json").read_text(encoding="utf-8"))
    meta.update(case_id=case_id, fir_no=fir_no, display_name=name)
    CaseMeta.model_validate(meta)
    return meta


def _write(case_id: str, meta: dict, truth: dict, screens: dict, sources: dict) -> None:
    TruthFile.model_validate(truth)
    folder = SHOWN / case_id
    (folder / "case_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    (SHOWN_TRUTH / f"{case_id}.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8", newline="\n")
    (SHOWN_TRUTH / "screens" / f"{case_id}.json").write_text(json.dumps(screens, indent=1, ensure_ascii=False) + "\n",
                                                        encoding="utf-8", newline="\n")
    (SHOWN_TRUTH / f"{case_id}.sources.json").write_text(json.dumps(sources, indent=2, ensure_ascii=False) + "\n",
                                                    encoding="utf-8", newline="\n")


def _truth(case_id: str, kinds: list[dict], row_classes: list[dict], shots: dict[str, str]) -> dict:
    """D1_CLEAN's answers with this set's files: kinds, statement rows, and the screenshot fields renamed."""
    src = json.loads((TRUTH / f"{SRC}.json").read_text(encoding="utf-8"))
    fields = []
    for f in src["fields"]:
        old = f["file"].split("/", 1)[1]
        fields.append({**f, "file": f"screenshots/{shots[old]}"})
    common = [{"file": f, "kind": "trail_report" if f.startswith("trail") else "ncrp_complaint"} for f in COMMON]
    return {**src, "case_id": case_id, "file_kinds": kinds + common
            + [{"file": f"screenshots/{n}", "kind": "screenshot"} for n in shots.values()],
            "row_classes": row_classes, "planted": [], "fields": fields}


def _screens_truth(case_id: str, shots: dict[str, str], how: str, levels: dict | None = None) -> dict:
    src = json.loads((TRUTH / "screens" / f"{SRC}.json").read_text(encoding="utf-8"))
    samples = []
    for s in src["samples"]:
        new = {**s, "file": shots[s["file"]]}
        if levels:
            new["degraded"] = levels.get(s["file"])
        samples.append(new)
    return {"_how": how, "samples": samples}


def _sources(case_id: str, files: dict[str, dict]) -> dict:
    common = {f"trail_report/{d['ack1']}.xlsx": [d["utr1"], d["utr_m3"]],
              f"trail_report/{d['ack2']}.xlsx": [d["utr2"], d["utr_m2"], d["utr_m4"]],
              f"complaints/{d['ack1']}.pdf": [d["utr1"]], f"complaints/{d['ack2']}.pdf": [d["utr2"]]}
    for rel, utrs in common.items():
        files[rel] = {"from": f"{SRC}/{rel}", "how": "copied byte for byte", "utrs": utrs}
    return {"case_id": case_id, "source_case": SRC,
            "source_builder": "data/build_demo_cases.py (d1_clean) and data/extra_reference/truth/D1_CLEAN.json",
            "built_by": "data/build_test_sets.py", "files": dict(sorted(files.items()))}


def _statement_source(m: str, how: str) -> dict:
    return {"from": f"{SRC}: statement of {m} ({HOLDERS[m][0]}, {HOLDERS[m][1]})", "how": how, "utrs": UTRS[m],
            "other_rows": NOTE_ROWS[m]}


# ---------------------------------------------------------------- 1_simple (was SET1_CLEAN)

STD_HEADER = ["Txn Date", "Value Date", "Narration", "Ref No", "Debit", "Credit", "Balance"]


def _std_block(m: str) -> list[list]:
    bank, acct, holder, opening = HOLDERS[m]
    return [[SYNTHETIC], ["Bank Name", bank], ["Account Number", acct], ["Account Holder", holder],
            ["Statement Period", PERIOD], ["Opening Balance", _plain(opening)], [], STD_HEADER]


def _std_rows(tx, numbers=False) -> list[list]:
    if numbers:
        return [[t, t[:10], n, r, dr, cr, bal] for t, n, r, dr, cr, bal in tx]
    return [[t, t[:10], n, r, _plain(dr), _plain(cr), _plain(bal)] for t, n, r, dr, cr, bal in tx]


def set1_clean(case_id: str = "1_simple") -> Path:
    folder = _fresh(case_id)
    st = folder / "statements"
    st.mkdir()
    row_classes, files = [], {}

    m1_pages = pages()["M1"]                      # D1's own text PDF page: already one header row, clean
    (st / "M1_bob.pdf").write_bytes(pm.text_pdf(m1_pages))
    row_classes += [{"file": "statements/M1_bob.pdf", "row": _pdf_line(m1_pages, t), "class": k}
                    for t, k in ROWS["M1"]]
    files["statements/M1_bob.pdf"] = _statement_source("M1", "the same text PDF page as D1_CLEAN's M1_bob.pdf")

    for m, name, kind, tx in (("M2", "M2_canara.csv", "csv", M2_TX), ("M3", "M3_yes.xlsx", "xlsx", M3_TX),
                              ("M4", "M4_icici.csv", "csv", M4_TX)):
        rows = [*_std_block(m), *_std_rows(tx, numbers=kind == "xlsx"), ["Closing Balance", _plain(tx[-1][5])]]
        if kind == "csv":
            _write_csv(st / name, rows)
        else:
            wb = Workbook()
            ws = wb.active
            ws.title = "Statement"
            _sheet(ws, rows)
            _save_xlsx(wb, st / name)
        row_classes += [{"file": f"statements/{name}", "row": _row_of(rows, t), "class": k} for t, k in ROWS[m]]
        was = {"M2": "a scanned PDF page", "M3": "a CSV", "M4": "an XLSX"}[m]
        files[f"statements/{name}"] = _statement_source(
            m, f"re-rendered as a {kind.upper()} with the standard columns (in D1_CLEAN it is {was})")

    _copy_common(folder)
    shots = {s: s for s in SCREENS}
    (folder / "screenshots").mkdir()
    for s in SCREENS:
        shutil.copyfile(CASES / SRC / "screenshots" / s, folder / "screenshots" / s)
        files[f"screenshots/{s}"] = {"from": f"{SRC}/screenshots/{s}", "how": "copied byte for byte (sharp PNG)"}
    kinds = [{"file": f"statements/{n}", "kind": "statement"}
             for n in ("M1_bob.pdf", "M2_canara.csv", "M3_yes.xlsx", "M4_icici.csv")]
    truth = _truth(case_id, kinds, row_classes, shots)
    how = (f"data/build_test_sets.py: case {SRC}'s three sharp pictures, copied, and V1 and V2 again in Hindi "
           f"(data/build_hindi_screens.py); images in data/cases/{case_id}/screenshots/")
    screens = _screens_truth(case_id, shots, how)
    # the same two payments in Hindi: a receipt with 0-9 and a bank SMS in Devanagari digits (23 Dec)
    for name, made in hindi.draw(folder / "screenshots").items():
        t = hindi.TRUTH[name]
        files[f"screenshots/{name}"] = {"from": f"{SRC}'s {'V1' if name.startswith('V1') else 'V2'} payment",
                                        "how": made}
        truth["file_kinds"].append({"file": f"screenshots/{name}", "kind": "screenshot"})
        truth["fields"].append({"file": f"screenshots/{name}", **{k: t[k] for k in
                                                                ("utr", "amount_paise", "payer", "payee", "ts")}})
        screens["samples"].append({"file": name, **t})
    _write(case_id, _meta(case_id, "0304", "1st simple: D1_CLEAN's fraud in every file format, FIR 0304/2026"),
           truth, screens, _sources(case_id, files))
    return folder


# ---------------------------------------------------------------- 2_mistakes_in_xl (was SET2_MESSY)

M3_COLUMNS = [("Date", 40, "l"), ("Description", 112, "l"), ("Ref No", 300, "l"), ("Dr", 430, "r"),
              ("Cr", 490, "r"), ("Running Balance", 560, "r")]


def _m1_parts() -> tuple[list[list], list[list]]:
    bank, acct, holder, opening = HOLDERS["M1"]
    head = [["BANK OF BARODA"], ["Rishikesh Branch, Haridwar Road, Rishikesh, Uttarakhand (synthetic address)"],
            [SYNTHETIC], []]
    cols = ["Tran Date", "Value Dt", "Narration", "Chq/Ref No", "Withdrawal", "Deposit", "Balance"]

    def line(t, n, r, dr, cr, bal):
        return [t, t[:10], n, r, _indian(dr), _indian(cr), _indian(bal)]

    p1 = [*head, ["Account Number", acct], ["Account Name", holder], ["Statement Period", PERIOD],
          ["Opening Balance", _indian(opening)], [], cols, *[line(*t) for t in M1_TX[:3]], [], ["Page 1 of 2"], [], []]
    p2 = [*head, ["Account Number", acct], ["Statement Period", PERIOD], [], cols,
          ["", "", "BALANCE B/F", "", "", "", _indian(M1_TX[2][5])], *[line(*t) for t in M1_TX[3:]], [],
          ["Total Withdrawal", _indian(65000)], ["Total Deposit", _indian(75023)],
          ["Closing Balance", _indian(M1_TX[-1][5])], ["Page 2 of 2"]]
    return p1, p2


def _m2_workbook() -> tuple[Workbook, list[list]]:
    bank, acct, holder, opening = HOLDERS["M2"]
    wb = Workbook()
    ws = wb.active
    ws.title = "Account Summary"
    _sheet(ws, [["CANARA BANK"], ["Dehradun Main Branch, Rajpur Road, Dehradun (synthetic address)"], [SYNTHETIC], [],
                ["Account No", acct], ["Customer Name", holder], ["Statement From", "1 Dec 2026"],
                ["Statement To", "10 Dec 2026"], ["Opening Balance", f"₹{_indian(opening)}"],
                ["Total Debits", f"₹{_indian(26000)}"], ["Total Credits", f"₹{_indian(36500)}"],
                ["Closing Balance", f"₹{_indian(M2_TX[-1][5])}"]])
    tx = wb.create_sheet("Transactions")
    rows = [["Txn Date", "Value Dt", "Particulars", "Cheque No", "Debit", "Credit", "Closing Bal"]]
    for t, n, r, dr, cr, bal in M2_TX:
        rows.append([_dmy(t, "words"), _dmy(t, "words")[:-6], n, r, f"₹{_indian(dr, False)}" if dr else "",
                     f"₹{_indian(cr, False)}" if cr else "", f"₹{_indian(bal, False)}"])
    _sheet(tx, rows)
    return wb, rows


def _m3_pages() -> list[list[tuple]]:
    bank, acct, holder, opening = HOLDERS["M3"]
    rows = [["01/12/26", "OPENING BALANCE", "", "", "", _indian(opening)]]
    for t, n, r, dr, cr, bal in M3_TX:
        parts = n.split("/")                              # wrapped as D1's banks print it: 'IMPS/CR/<utr>/' + rest
        keep = 3 if len(parts) > 3 else 2
        wrapped = "/".join(parts[:keep]) + "/\n" + "/".join(parts[keep:])
        rows.append([_dmy(t, "slash_yy"), wrapped, r, _indian(dr), _indian(cr), _indian(bal)])
    return pm.statement_pages(
        ["YES BANK LIMITED", "Station Road Branch, Muzaffarnagar, Uttar Pradesh (synthetic address)", SYNTHETIC],
        [f"Customer Name : {holder}", f"Account No : {acct}", "Period : 01/12/26 - 10/12/26", "Currency : INR"],
        M3_COLUMNS, rows, rows_per_page=2,
        after=["Total Dr : 7,000.00    Total Cr : 25,000.00", f"Closing Balance : {_indian(M3_TX[-1][5])}"])


def _m4_rows() -> list[list]:
    bank, acct, holder, opening = HOLDERS["M4"]
    cols = ["S No.", "Transaction Date", "Transaction Remarks", "Amount", "Dr/Cr", "Balance", "Value Date",
            "Cheque Number"]
    rows = [["ICICI Bank Limited"], ["Detailed Statement"],
            ["Delhi Road Branch, Meerut, Uttar Pradesh (synthetic address)"], [SYNTHETIC], [], ["A/C No", acct],
            ["Name", holder], ["Transaction Period", "01/12/2026 to 10/12/2026"], [], cols,
            [1, "01/12/2026", "OPENING BALANCE", "", "", f"{opening}", "01/12/2026", ""]]
    for i, (t, n, r, dr, cr, bal) in enumerate(M4_TX, 2):
        rows.append([i, _dmy(t, "slash"), n, f"{dr or cr}", "Dr" if dr else "Cr", f"{bal}", _dmy(t, "slash")[:10], r])
    rows += [[], ["Opening Balance: 600 | Total Debits: 4500 | Total Credits: 20000 | Closing Balance: 16100"]]
    return rows


def set2_messy(case_id: str = "2_mistakes_in_xl") -> Path:
    folder = _fresh(case_id)
    st = folder / "statements"
    st.mkdir()
    row_classes, files = [], {}

    p1, p2 = _m1_parts()
    _write_csv(st / "M1_bob_part1.csv", p1)
    _write_csv(st / "M1_bob_part2.csv", p2)
    for text, k in ROWS["M1"]:
        in_p1 = any(text in str(c) for r in p1 for c in r)
        part, rows = ("M1_bob_part1.csv", p1) if in_p1 else ("M1_bob_part2.csv", p2)
        row_classes.append({"file": f"statements/{part}", "row": _row_of(rows, text), "class": k})
    files["statements/M1_bob_part1.csv"] = {**_statement_source("M1", "CSV part 1 of 2: title and address rows, "
                                                                "'Page 1 of 2' and blank rows; first 3 rows"),
                                            "utrs": [d["utr1"], d["utr2"]], "other_rows": "interest Rs 23"}
    files["statements/M1_bob_part2.csv"] = {**_statement_source("M1", "CSV part 2 of 2: 'BALANCE B/F' row, "
                                                                "last 3 rows, totals footer"),
                                            "utrs": [d["utr_m2"], d["utr_m3"]], "other_rows": "ATM Rs 5,000"}

    wb, m2_rows = _m2_workbook()
    _save_xlsx(wb, st / "M2_canara.xlsx")
    row_classes += [{"file": "statements/M2_canara.xlsx", "row": _row_of(m2_rows, t), "class": k}
                    for t, k in ROWS["M2"]]
    files["statements/M2_canara.xlsx"] = _statement_source(
        "M2", "XLSX, two sheets: 'Account Summary' holds the account; 'Transactions' the rows "
              "('8 Dec 2026', '₹35,000')")

    m3 = _m3_pages()
    (st / "M3_yes.pdf").write_bytes(pm.text_pdf(m3))
    row_classes += [{"file": "statements/M3_yes.pdf", "row": _pdf_line(m3, t), "class": k} for t, k in ROWS["M3"]]
    files["statements/M3_yes.pdf"] = _statement_source(
        "M3", "text PDF over two pages (header repeated), Dr/Cr columns, dates 09/12/26, totals footer")

    m4 = _m4_rows()
    _write_csv(st / "M4_icici.csv", m4)
    row_classes += [{"file": "statements/M4_icici.csv", "row": _row_of(m4, t), "class": k} for t, k in ROWS["M4"]]
    files["statements/M4_icici.csv"] = _statement_source(
        "M4", "CSV with one Amount column and a Dr/Cr column, columns reordered, title rows, one-cell footer")

    _copy_common(folder)
    (folder / "screenshots").mkdir()
    shots, levels = {}, {}
    for old, new, how in SET2_SHOTS:
        (folder / "screenshots" / new).write_bytes(_picture(old, how))
        shots[old], levels[old] = new, how
        files[f"screenshots/{new}"] = {"from": f"{SRC}/screenshots/{old}",
                                       "how": "degraded: " + ", ".join(f"{k} {v}" for k, v in how.items())}
    kinds = [{"file": f"statements/{n}", "kind": "statement"}
             for n in ("M1_bob_part1.csv", "M1_bob_part2.csv", "M2_canara.xlsx", "M3_yes.pdf", "M4_icici.csv")]
    truth = _truth(case_id, kinds, row_classes, shots)
    how = (f"data/build_test_sets.py: case {SRC}'s pictures, degraded (blur = Gaussian radius in pixels, scale = "
           f"share of the 720 x 1440 size, quality = JPEG quality); images in data/cases/{case_id}/screenshots/")
    _write(case_id, _meta(case_id, "0305", "2nd mistakes in xl: D1_CLEAN's fraud as each bank structures "
                                           "its files, FIR 0305/2026"),
           truth, _screens_truth(case_id, shots, how, levels), _sources(case_id, files))
    return folder


# ---------------------------------------------------------------- 3_distorted_image

# Two of D1_CLEAN's pictures, distorted the way phone pictures of payments really arrive. Each level is a set of
# effects applied together, in this order: perspective (keystone: the top edge pulled in by this share of the width,
# as when the phone is tilted back), rotate (degrees), glare (strength of a white light spot), moire (strength of
# screen lines), shadow (strength of a dark side), dark (brightness factor), motion (shake, pixels), blur (Gaussian
# radius), noise (strength of grain), scale (share of the size), quality (JPEG). The level used is the strongest at
# which the app's reader (PaddleOCR first) keeps the key fields right and neither engine alone gives a wrong value
# (`--tune3`; table in local/runs/distorted_tune.md):
#   V1 level 5: PaddleOCR keeps UTR, amount, payee and time (the payer is unread on the clean picture too); at level 6
#     it reads a wrong account.
#   V2 level 3: PaddleOCR keeps UTR, amount, payer and payee (the time is unread under any JPEG: the space between date
#     and time is lost); at level 4 Tesseract reads a wrong UTR.
DISTORT_LADDERS = {
    "V1_receipt.png": [  # a photo of the phone screen taken with another phone: tilted, glare, screen lines
        {"perspective": p, "rotate": r, "glare": g, "moire": m, "blur": bl, "quality": q}
        for p, r, g, m, bl, q in ((0.03, 1, 0.15, 0.04, 0.3, 80), (0.05, 2, 0.25, 0.06, 0.5, 70),
                                  (0.07, 3, 0.35, 0.08, 0.7, 60), (0.09, 4, 0.45, 0.10, 0.9, 50),
                                  (0.12, 5, 0.55, 0.12, 1.1, 45), (0.15, 6, 0.65, 0.15, 1.4, 40))],
    "V2_fund_transfer.png": [  # a printout photographed in poor light: skewed, shadowed, grainy, shaken
        {"rotate": r, "shadow": sh, "dark": dk, "noise": n, "motion": mo, "scale": sc, "quality": q}
        for r, sh, dk, n, mo, sc, q in ((-2, 0.2, 0.95, 0.04, 0, 0.9, 75), (-4, 0.3, 0.9, 0.07, 0, 0.85, 70),
                                        (-6, 0.4, 0.85, 0.10, 3, 0.8, 65), (-8, 0.5, 0.8, 0.13, 3, 0.75, 60),
                                        (-10, 0.6, 0.75, 0.16, 5, 0.7, 55), (-12, 0.7, 0.7, 0.20, 5, 0.65, 50))],
}
DISTORTED = [("V1_receipt.png", "V1_receipt_photo_of_screen.jpg", 5),       # (D1 picture, new name, ladder level)
             ("V2_fund_transfer.png", "V2_fund_transfer_shadow_skew.jpg", 3)]
GREY = (96, 96, 96)
# A third copy of a payment picture, pixelated so far that no reader can read it (a screenshot shared and shrunk
# many times): each block x block square becomes one colour, then a little blur and a low JPEG quality. PaddleOCR
# finds only "L" and "145,000", Tesseract nothing (23 Dec). It tests that the app says the picture cannot be read and
# asks for it again, and that any value it then suggests is marked as a suggestion for the officer to verify.
PIXELATED = ("V1_receipt.png", "V1_receipt_pixelated.jpg", {"block": 11, "blur": 1.2, "quality": 55})

# A picture uv made by hand (23 Dec): another pixelated copy of V1's receipt, as a PNG, that no reader can read. It
# replaces the unreadable photo 4_messy_files had. Its original is kept in data/hand_added/<case>/ (never wiped), and
# distorted_image() copies it into the case, so a rebuild keeps it.
HAND = CODE / "data" / "hand_added"
HAND_ADDED = ("V1_receipt.png", "unreadable image.png",
              "added by hand (uv, 23 Dec): a pixelated copy of V1's receipt, PNG; no reader can read it",
              ("added by hand (uv, 23 Dec): pixelated beyond reading, PNG; moved here from 4_messy_files, whose "
              "unreadable photo was removed"))


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination for the 8 perspective coefficients (no numpy needed)."""
    n = len(b)
    m = [row[:] + [v] for row, v in zip(a, b, strict=True)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        for r in range(n):
            if r != i:
                f = m[r][i] / m[i][i]
                m[r] = [x - f * y for x, y in zip(m[r], m[i], strict=True)]
    return [m[i][n] / m[i][i] for i in range(n)]


def _keystone(im: Image.Image, share: float) -> Image.Image:
    """The picture as seen by a camera tilted back: the top edge narrower than the bottom."""
    w, h = im.size
    k = share * w
    dst = [(k, 0), (w - k, 0), (w, h), (0, h)]          # where the picture's corners land
    src = [(0, 0), (w, 0), (w, h), (0, h)]
    a, b = [], []
    for (x, y), (u, v) in zip(dst, src, strict=True):   # output point (x, y) shows input point (u, v)
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        b.append(u)
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b.append(v)
    return im.transform(im.size, Image.Transform.PERSPECTIVE, _solve(a, b), Image.Resampling.BICUBIC, fillcolor=GREY)


def distort(im: Image.Image, how: dict, seed: int = 0) -> Image.Image:
    """Apply one ladder level (see DISTORT_LADDERS); a fixed seed keeps the grain the same on every build."""
    import random

    from PIL import ImageDraw, ImageEnhance

    im = im.convert("RGB")
    if how.get("perspective"):
        im = _keystone(im, how["perspective"])
    if how.get("rotate"):
        im = im.rotate(how["rotate"], Image.Resampling.BICUBIC, expand=True, fillcolor=GREY)
    w, h = im.size
    if how.get("glare"):                                 # a white light spot, upper right
        spot = Image.radial_gradient("L").resize((int(w * 0.9), int(h * 0.55)))
        mask = Image.new("L", (w, h), 255)
        mask.paste(spot, (int(w * 0.25), int(h * 0.08)))
        mask = mask.point(lambda v: int((255 - v) * how["glare"]))
        im = Image.composite(Image.new("RGB", (w, h), (255, 255, 255)), im, mask)
    if how.get("moire"):                                 # fine diagonal screen lines
        lines = Image.new("L", (w, h), 0)
        dr = ImageDraw.Draw(lines)
        for x in range(-h, w, 4):
            dr.line([(x, 0), (x + h, h)], fill=255)
        im = Image.composite(Image.new("RGB", (w, h), (40, 40, 60)), im,
                             lines.point(lambda v: int(v * how["moire"])))
    if how.get("shadow"):                                # dark towards the left edge
        grad = Image.linear_gradient("L").rotate(90).resize((w, h))
        im = Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), im, grad.point(lambda v: int(v * how["shadow"])))
    if how.get("dark"):
        im = ImageEnhance.Brightness(im).enhance(how["dark"])
    if how.get("motion"):                                # a sideways shake of 3 or 5 pixels
        n = how["motion"]
        im = im.filter(ImageFilter.Kernel((n, n), [1 if r == n // 2 else 0 for r in range(n) for _ in range(n)], n))
    if how.get("blur"):
        im = im.filter(ImageFilter.GaussianBlur(how["blur"]))
    if how.get("noise"):
        grain = Image.frombytes("L", (w, h), random.Random(seed).randbytes(w * h)).convert("RGB")
        im = Image.blend(im, grain, how["noise"])
    if how.get("scale"):
        im = im.resize((round(w * how["scale"]), round(h * how["scale"])), Image.Resampling.BILINEAR)
    return im


def pixelate(im: Image.Image, block: int, blur: float) -> Image.Image:
    """Each block x block square of the picture becomes one colour (its mean), then a Gaussian blur."""
    w, h = im.size
    small = im.convert("RGB").resize((w // block, h // block), Image.Resampling.BOX)
    return small.resize((w, h), Image.Resampling.NEAREST).filter(ImageFilter.GaussianBlur(blur))


def _distorted_bytes(name: str, level: int) -> bytes:
    how = DISTORT_LADDERS[name][level - 1]
    im = distort(Image.open(CASES / SRC / "screenshots" / name), how, seed=level)
    return _jpeg_bytes(im, how["quality"])


def _std_workbook(path: Path) -> None:
    """The four statements in one workbook, one sheet per account, in the standard layout of 1_simple."""
    wb = Workbook()
    wb.remove(wb.active)
    for m, tx in (("M1", M1_TX), ("M2", M2_TX), ("M3", M3_TX), ("M4", M4_TX)):
        ws = wb.create_sheet(f"{HOLDERS[m][0]} {HOLDERS[m][1][-4:]}")
        _sheet(ws, [*_std_block(m), *_std_rows(tx, numbers=True), ["Closing Balance", tx[-1][5]]])
    _save_xlsx(wb, path)


def distorted_image(case_id: str = "3_distorted_image") -> Path:
    """8 files: the four statements in one workbook, the two trail reports, Victim 1's complaint, Victim 1's and Victim
    2's payment pictures distorted, a third copy of Victim 1's picture pixelated beyond reading (PIXELATED), and a
    fourth, made by hand, that no reader can read either (HAND_ADDED, copied from data/hand_added/).
    The four statements and both trail reports carry the whole trail, so the answers are D1_CLEAN's (checked
    with the scorer); Victim 2's complaint is left out to keep the case small."""
    folder = _fresh(case_id)
    (folder / "statements").mkdir()
    _std_workbook(folder / "statements" / "mule_statements.xlsx")
    for rel in (f"trail_report/{d['ack1']}.xlsx", f"trail_report/{d['ack2']}.xlsx", f"complaints/{d['ack1']}.pdf"):
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(CASES / SRC / rel, folder / rel)
    (folder / "screenshots").mkdir()
    files, shots, levels = {}, {}, {}
    for old, new, level in DISTORTED:
        (folder / "screenshots" / new).write_bytes(_distorted_bytes(old, level))
        shots[old], levels[old] = new, {"level": level, **DISTORT_LADDERS[old][level - 1]}
        files[f"screenshots/{new}"] = {"from": f"{SRC}/screenshots/{old}", "how": f"distorted, level {level}: "
                                       + ", ".join(f"{k} {v}" for k, v in DISTORT_LADDERS[old][level - 1].items())}
    old, new, how_px = PIXELATED
    im = pixelate(Image.open(CASES / SRC / "screenshots" / old), how_px["block"], how_px["blur"])
    (folder / "screenshots" / new).write_bytes(_jpeg_bytes(im, how_px["quality"]))
    files[f"screenshots/{new}"] = {"from": f"{SRC}/screenshots/{old}", "how": "pixelated beyond reading: "
                                   + ", ".join(f"{k} {v}" for k, v in how_px.items())}
    h_old, h_new, h_screen, h_source = HAND_ADDED
    shutil.copyfile(HAND / case_id / "screenshots" / h_new, folder / "screenshots" / h_new)
    files["statements/mule_statements.xlsx"] = {
        "from": f"{SRC}: the statements of M1 to M4 (Bank of Baroda, Canara Bank, Yes Bank, ICICI Bank)",
        "how": "one workbook, one sheet per account, standard layout",
        "utrs": sorted({u for m in UTRS.values() for u in m}), "other_rows": "; ".join(NOTE_ROWS.values())}
    src = json.loads((TRUTH / f"{SRC}.json").read_text(encoding="utf-8"))
    keep = (f"trail_report/{d['ack1']}.xlsx", f"trail_report/{d['ack2']}.xlsx", f"complaints/{d['ack1']}.pdf")
    truth = {**src, "case_id": case_id,
             "file_kinds": [{"file": "statements/mule_statements.xlsx", "kind": "statement"}]
             + [k for k in src["file_kinds"] if k["file"] in keep]
             + [{"file": f"screenshots/{n}", "kind": "screenshot"} for n in [*shots.values(), new, h_new]],
             "row_classes": [],   # every sheet prints its rows from row 9: a truth row names no sheet, so not scored
             "planted": [],
             "fields": [{**f, "file": f"screenshots/{shots[f['file'].split('/', 1)[1]]}"} for f in src["fields"]
                        if f["file"].split("/", 1)[1] in shots]
             + [{**f, "file": f"screenshots/{new}"} for f in src["fields"] if f["file"] == f"screenshots/{old}"]
             + [{**f, "file": f"screenshots/{h_new}"} for f in src["fields"] if f["file"] == f"screenshots/{h_old}"]}
    how = (f"data/build_test_sets.py: case {SRC}'s pictures, distorted (see DISTORT_LADDERS); images in "
           f"data/cases/{case_id}/screenshots/")
    screens = _screens_truth(case_id, {**shots, "chat_instruction.png": None}, how, levels)
    seen = json.loads((TRUTH / "screens" / f"{SRC}.json").read_text(encoding="utf-8"))["samples"]
    screens["samples"] = [s for s in screens["samples"] if s["file"]] + [
        {**s, "file": new, "degraded": {"pixelated": how_px}} for s in seen if s["file"] == old] + [
        {**s, "file": h_new, "degraded": {"pixelated": h_screen}} for s in seen if s["file"] == h_old]
    sources = _sources(case_id, files)
    sources["files"] = {k: v for k, v in sources["files"].items() if k != f"complaints/{d['ack2']}.pdf"}
    sources["files"][f"screenshots/{h_new}"] = {"from": f"{SRC}/screenshots/{h_old}", "how": h_source}
    _write(case_id, _meta(case_id, "0306", "3rd distorted image: D1_CLEAN's fraud with distorted payment pictures, "
                                           "FIR 0306/2026"), truth, screens, sources)
    return folder


def tune3() -> str:
    """Read every level of DISTORT_LADDERS with the app's reader and with Tesseract alone."""
    import tempfile

    from data.ocr.ocr_eval import FIELDS, norm
    from sakshya_trail import ocr

    truth = {s["file"]: s for s in json.loads((TRUTH / "screens" / f"{SRC}.json").read_text(encoding="utf-8"))
             ["samples"]}
    lines = ["| picture | level | bytes | engine | " + " | ".join(FIELDS) + " | right / unread / WRONG |",
             "|---" * (len(FIELDS) + 5) + "|"]
    with tempfile.TemporaryDirectory() as tmp:
        for pic, ladder in DISTORT_LADDERS.items():
            for level in range(1, len(ladder) + 1):
                data = _distorted_bytes(pic, level)
                path = Path(tmp) / f"{Path(pic).stem}_L{level}.jpg"
                path.write_bytes(data)
                for engines in (ocr.ENGINES, ("tesseract",)):
                    res = ocr.read_and_analyse(path, engines)
                    cells, tally = [], {"right": 0, "unread": 0, "WRONG": 0}
                    for f in FIELDS:
                        want = norm(f, truth[pic][f])
                        have = norm(f, res["fields"][f]["value"] if res["fields"][f] else None)
                        k = "right" if want == have else "unread" if have is None else "WRONG"
                        tally[k] += 1
                        cells.append({"right": "ok", "unread": "-", "WRONG": f"WRONG {have}"}[k])
                    lines.append(f"| {pic} | {level} | {len(data)} | {res['engine']} | " + " | ".join(cells)
                                 + f" | {tally['right']} / {tally['unread']} / {tally['WRONG']} |")
                    print(lines[-1], flush=True)
    out = "\n".join(lines) + "\n"
    (CODE.parent / "local" / "runs").mkdir(parents=True, exist_ok=True)
    (CODE.parent / "local" / "runs" / "distorted_tune.md").write_text(out, encoding="utf-8")
    return out


# ---------------------------------------------------------------- blur tuning (needs the OCR engines)

def tune(only: str = "") -> str:
    """Read every level of LADDERS with the app's reader (PaddleOCR, Tesseract as fallback) and with Tesseract
    alone; each key field is right, unread or WRONG against D1_CLEAN's screenshot truth. only: pictures whose name
    holds this text."""
    import tempfile

    from data.ocr.ocr_eval import FIELDS, norm
    from sakshya_trail import ocr

    truth = {s["file"]: s for s in json.loads((TRUTH / "screens" / f"{SRC}.json").read_text(encoding="utf-8"))
             ["samples"]}
    lines = ["| picture | level | bytes | engine | " + " | ".join(FIELDS) + " | right / unread / WRONG |",
             "|---" * (len(FIELDS) + 5) + "|"]
    with tempfile.TemporaryDirectory() as tmp:
        for pic, ladder in LADDERS.items():
            if only not in pic:
                continue
            for how in ladder:
                data = _picture(pic, how)
                path = Path(tmp) / "level.jpg"
                path.write_bytes(data)
                for engines in (ocr.ENGINES, ("tesseract",)):
                    res = ocr.read_and_analyse(path, engines)
                    cells, tally = [], {"right": 0, "unread": 0, "WRONG": 0}
                    for f in FIELDS:
                        want = norm(f, truth[pic][f])
                        have = norm(f, res["fields"][f]["value"] if res["fields"][f] else None)
                        k = "right" if want == have else "unread" if have is None else "WRONG"
                        tally[k] += 1
                        cells.append({"right": "ok", "unread": "-", "WRONG": f"WRONG {have}"}[k])
                    level = ", ".join(f"{k} {v}" for k, v in how.items())
                    lines.append(f"| {pic} | {level} | {len(data)} | {res['engine']} | " + " | ".join(cells)
                                 + f" | {tally['right']} / {tally['unread']} / {tally['WRONG']} |")
                    print(lines[-1], flush=True)
    out = "\n".join(lines) + "\n"
    root = CODE.parent
    (root / "local" / "runs").mkdir(parents=True, exist_ok=True)
    (root / "local" / "runs" / f"set2_screens_tune{'_' + only if only else ''}.md").write_text(out, encoding="utf-8")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--tune" in sys.argv:
        i = sys.argv.index("--tune")
        tune(sys.argv[i + 1] if len(sys.argv) > i + 1 else "")
    if "--tune3" in sys.argv:
        tune3()
    for folder in (set1_clean(), set2_messy(), distorted_image()):
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                print(p.relative_to(SHOWN), p.stat().st_size)
