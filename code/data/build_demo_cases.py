"""Builds the judges' demo cases and their truth files (synthetic data only).

    python data/build_demo_cases.py        (from code/)

D1_CLEAN: a part-time "task" job fraud (the story follows a commonly reported pattern; every name, account,
UTR and amount is invented). Two victims pay one mule; the money is layered through three more mule accounts
and partly cashed out at ATMs. Every file type the app reads is here and everything agrees, so the run raises
no checks: M1's statement is a text PDF, M2's a scanned page, M3's a CSV, M4's an XLSX; two NCRP complaints as
PDFs; one trail report per complaint; the victims' payment screenshots and the chat that named the account.

Worked by hand (rupees; holder's own money goes out last; sequence takes the most recent victim money first):
  M1 opening 1,227 + interest 23 = 1,250 own. In: V1 45,000 (UPI 10:12), V2 30,000 (NEFT 10:41).
     Out: 35,000 to M2 (11:02), 25,000 to M3 (11:20), ATM 5,000 (11:48). Left 10,000 victim + 1,250 own.
  M2 opening 800 + genuine UPI 1,500 (8 Dec) = 2,300 own. In: 35,000 from M1. Out: 20,000 to M4, ATM 6,000.
     Left 9,000 victim + 2,300 own.
  M3 opening 3,400 own. In: 25,000 from M1. Out: ATM 7,000. Left 18,000 victim + 3,400 own.
  M4 opening 600 own. In: 20,000 from M2. Out: ATM 4,500. Left 15,500 victim + 600 own.
  Holds (both rules, all exact): M3 18,000, M4 15,500, M1 10,000, M2 9,000 = 52,500 (the action order).
  Sequence: M1 out to M2 = V2 30,000 + V1 5,000; to M3 = V1 25,000; ATM = V1 5,000; M1 keeps V1 10,000.
     M2 (V1 5,000, V2 30,000): to M4 = V2 20,000, ATM = V2 6,000; keeps V1 5,000 + V2 4,000.
     M3 keeps V1 18,000. M4 keeps V2 15,500.  Shares: V1 33,000, V2 19,500.
  Pro-rata (V1:V2 = 3:2 at M1, carried on): M1 keeps V1 6,000 V2 4,000; M2 gets 21,000/14,000, sends M4
     12,000/8,000, keeps 5,400/3,600; M3 gets 15,000/10,000, keeps 10,800/7,200; M4 keeps 9,300/6,200.
     Shares: V1 31,500, V2 21,000.
A second person must still check this working (PLAN section 8).
"""

import csv
import io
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
    C02_M2_COLUMNS,
    CASES,
    COMPLAINT_COLUMNS,
    COMPLAINT_TITLE,
    SYNTHETIC,
    TRUTH,
    _exit,
    _meta,
    _money,
    _printed_line,
    _rs,
    _save_xlsx,
    _trail_report,
    _write_case,
    _write_csv,
)

D = {"v1": "999100000501", "v2": "999100000502", "m1": "999200000601", "m2": "999200000602",
     "m3": "999200000603", "m4": "999200000604", "genuine": "payer.0888@okicici",
     "ack1": "31511260000501", "ack2": "31511260000502",
     "utr1": "634310120501", "utr2": "HDFCN26343000502", "utr_m2": "434311000601", "utr_m3": "434311000602",
     "utr_m4": "634311000603", "utr_genuine": "634218000888"}


def pages() -> dict[str, list[list[tuple]]]:
    """M1 (text PDF) and M2 (scanned page) as printed: a time under the date, narrations wrapped as banks do."""
    d = D
    m1 = pm.statement_pages(
        ["Bank of Baroda", SYNTHETIC],
        ["Bank Name : Bank of Baroda", f"Account Number : {d['m1']}", "Account Name : SYNTHETIC HOLDER ELEVEN",
         "Statement Period : 01-12-2026 to 10-12-2026", "Opening Balance : 1,227.00"],
        C02_M1_COLUMNS,
        [["01-12-2026\n00:15:07", "01-12-2026", "INT.PD:01-09-2026 TO\n30-11-2026", "", "", "23.00", "1,250.00"],
         ["09-12-2026\n10:12:44", "09-12-2026", f"UPI/CR/{d['utr1']}/\n{d['v1']}/SBI", "", "", "45,000.00",
          "46,250.00"],
         ["09-12-2026\n10:41:09", "09-12-2026", f"NEFT/CR/{d['utr2']}/\n{d['v2']}/HDFC", d["utr2"], "",
          "30,000.00", "76,250.00"],
         ["09-12-2026\n11:02:31", "09-12-2026", f"IMPS/DR/{d['utr_m2']}/\n{d['m2']}/CANARA", d["utr_m2"],
          "35,000.00", "", "41,250.00"],
         ["09-12-2026\n11:20:15", "09-12-2026", f"IMPS/DR/{d['utr_m3']}/\n{d['m3']}/YESB", d["utr_m3"],
          "25,000.00", "", "16,250.00"],
         ["09-12-2026\n11:48:52", "09-12-2026", "ATM-WDL/BOBH0533/\nRISHIKESH", "", "5,000.00", "", "11,250.00"]],
        after=["Closing Balance : 11,250.00"], size=7.5)
    m2 = pm.statement_pages(
        ["Canara Bank", SYNTHETIC],
        ["Bank Name : Canara Bank", f"Account No : {d['m2']}", "Name : SYNTHETIC HOLDER TWELVE",
         "Statement Period : 01-12-2026 to 10-12-2026"],
        C02_M2_COLUMNS,
        [["", "Opening Balance", "", "", "", "800.00"],
         ["08-12-2026 18:22", f"UPI/CR/{d['utr_genuine']}/\n{d['genuine']}/ICICI", d["utr_genuine"], "",
          "1,500.00", "2,300.00"],
         ["09-12-2026 11:02", f"IMPS/CR/{d['utr_m2']}/\n{d['m1']}/BOB", d["utr_m2"], "", "35,000.00",
          "37,300.00"],
         ["09-12-2026 11:35", f"UPI/DR/{d['utr_m4']}/\n{d['m4']}/ICICI", d["utr_m4"], "20,000.00", "",
          "17,300.00"],
         ["09-12-2026 12:10", "ATM WDL/CNRB0712/\nDEHRADUN", "", "6,000.00", "", "11,300.00"]],
        after=["Closing Balance : 11,300.00"])
    return {"M1": m1, "M2": m2}


def d1_clean(case_id: str = "D1_CLEAN", seed: int = 3) -> None:
    d = D
    folder = CASES / case_id
    pg = pages()
    st = folder / "statements"
    st.mkdir(parents=True, exist_ok=True)
    (st / "M1_bob.pdf").write_bytes(pm.text_pdf(pg["M1"]))
    (st / "M2_canara_scan.pdf").write_bytes(pm.image_pdf([pm.render(p, noise=20) for p in pg["M2"]]))
    _write_csv(st / "M3_yes.csv", [
        [SYNTHETIC],
        ["Bank Name", "Yes Bank"],
        ["Account Number", d["m3"]],
        ["Account Holder", "SYNTHETIC HOLDER THIRTEEN"],
        ["Statement Period", "01-12-2026 to 10-12-2026"],
        ["Opening Balance", "3400.00"],
        [],
        ["Tran Date", "Value Date", "Particulars", "Ref No", "Debit", "Credit", "Balance"],
        ["09-12-2026 11:20:15", "09-12-2026", f"IMPS/CR/{d['utr_m3']}/{d['m1']}/BOB", d["utr_m3"], "",
         "25000.00", "28400.00"],
        ["09-12-2026 13:05:00", "09-12-2026", "ATM-WDL/YESB0091/MUZAFFARNAGAR", "", "7000.00", "", "21400.00"],
        ["Closing Balance", "21400.00"],
    ])
    wb = Workbook()
    ws = wb.active
    ws.title = "Statement"
    for r in [[SYNTHETIC], ["Bank", "ICICI Bank"], ["A/C No", d["m4"]], ["Name", "SYNTHETIC HOLDER FOURTEEN"],
              ["From", "01/12/2026", "To", "10/12/2026"], [],
              ["S No.", "Transaction Date", "Cheque/Ref No", "Transaction Remarks", "Withdrawal Amount (INR)",
               "Deposit Amount (INR)", "Balance (INR)"],
              [1, "01/12/2026", "", "OPENING BALANCE", None, None, 600],
              [2, "09/12/2026 11:35", d["utr_m4"], f"UPI/CR/{d['utr_m4']}/{d['m2']}/CANARA", None, 20000, 20600],
              [3, "09/12/2026 14:20", "", "ATM-WDL/S1CN000441/MEERUT", 4500, None, 16100]]:
        ws.append(r)
    _save_xlsx(wb, st / "M4_icici.xlsx")

    (folder / "complaints").mkdir(parents=True, exist_ok=True)
    for ack, who, bank, acct, utr, when, amount, sub, story in [
            (d["ack1"], "Victim 1", "State Bank of India", d["v1"], d["utr1"], "09-12-2026 10:12", "45,000.00",
             "UPI Related Frauds", ("a Telegram contact offered paid work rating hotels online; after two small "
                                    "payouts I was told to pay to unlock a premium task; Rs 45,000 went by UPI.")),
            (d["ack2"], "Victim 2", "HDFC Bank", d["v2"], d["utr2"], "09-12-2026 10:41", "30,000.00",
             "Internet Banking Related Fraud", ("a WhatsApp message offered part-time work; to withdraw my "
                                                "earnings I was told to pay a fee; Rs 30,000 went by NEFT."))]:
        details = [f"Acknowledgement Number : {ack}", f"Complainant : {who}", "Category : Online Financial Fraud",
                   f"Sub Category : {sub}"]
        complaint = pm.statement_pages([*COMPLAINT_TITLE, SYNTHETIC], details, COMPLAINT_COLUMNS,
                                       [["1", bank, acct, utr, when, amount]], after=[f"Incident: {story}"])
        (folder / "complaints" / f"{ack}.pdf").write_bytes(pm.text_pdf(complaint))

    _trail_report(folder / "trail_report" / f"{d['ack1']}.xlsx", d["ack1"],
                  [["Victim 1", d["v1"], d["utr1"], "09/12/2026 10:12 AM", 45000, "State Bank of India",
                    "UPI Related Frauds"]],
                  {1: [_money(d["m1"], d["utr1"], "Bank of Baroda", d["v1"], "09/12/2026 10:12 AM", 45000, 45000),
                       _exit(d["m1"], "Withdrawal through ATM", "Bank of Baroda", "09/12/2026 11:48 AM", 5000, 5000,
                             "BOBH0533 / Rishikesh")],
                   2: [_money(d["m3"], d["utr_m3"], "Yes Bank", d["m1"], "09/12/2026 11:20 AM", 25000, 25000),
                       _exit(d["m3"], "Withdrawal through ATM", "Yes Bank", "09/12/2026 01:05 PM", 7000, 7000,
                             "YESB0091 / Muzaffarnagar")]})
    _trail_report(folder / "trail_report" / f"{d['ack2']}.xlsx", d["ack2"],
                  [["Victim 2", d["v2"], d["utr2"], "09/12/2026 10:41 AM", 30000, "HDFC Bank",
                    "Internet Banking Related Fraud"]],
                  {1: [_money(d["m1"], d["utr2"], "Bank of Baroda", d["v2"], "09/12/2026 10:41 AM", 30000, 30000)],
                   2: [_money(d["m2"], d["utr_m2"], "Canara Bank", d["m1"], "09/12/2026 11:02 AM", 35000, 35000),
                       _exit(d["m2"], "Withdrawal through ATM", "Canara Bank", "09/12/2026 12:10 PM", 6000, 6000,
                             "CNRB0712 / Dehradun")],
                   3: [_money(d["m4"], d["utr_m4"], "ICICI Bank", d["m2"], "09/12/2026 11:35 AM", 20000, 20000),
                       _exit(d["m4"], "Withdrawal through ATM", "ICICI Bank", "09/12/2026 02:20 PM", 4500, 4500,
                             "S1CN000441 / Meerut")]})

    day = (2026, 12, 9)
    items = shots.write_pictures(case_id, {
        "payments": [
            shots.P("V1", d["utr1"], 45000, (*day, 10, 12), d["v1"], d["m1"], "SYNTHETIC HOLDER ELEVEN",
                    payee_bank="Bank of Baroda"),
            shots.P("V2", d["utr2"], 30000, (*day, 10, 41), d["v2"], d["m1"], "SYNTHETIC HOLDER ELEVEN",
                    mode="NEFT", payee_bank="Bank of Baroda", payee_ifsc="BARB0RISHIK")],
        "mule": (d["m1"], "BARB0RISHIK", "SYNTHETIC HOLDER ELEVEN", "Bank of Baroda"),
        "banks": {d["v1"]: "SBI", d["v2"]: "HDFC Bank"},
    }, seed)
    kinds, fields, planted = shots.truth_parts(items)

    m1_rows = [("INT.PD:01-09-2026 TO", "unrelated"), (f"UPI/CR/{d['utr1']}/", "trail"),
               (f"NEFT/CR/{d['utr2']}/", "trail"), (f"IMPS/DR/{d['utr_m2']}/", "trail"),
               (f"IMPS/DR/{d['utr_m3']}/", "trail"), ("ATM-WDL/BOBH0533/", "trail")]
    m2_rows = [(f"UPI/CR/{d['utr_genuine']}/", "genuine"), (f"IMPS/CR/{d['utr_m2']}/", "trail"),
               (f"UPI/DR/{d['utr_m4']}/", "trail"), ("ATM WDL/CNRB0712/", "trail")]
    holds = [{"account_or_upi": d[m], "hold_paise": _rs(r), "hold_kind": "exact"}
             for m, r in (("m1", 10000), ("m2", 9000), ("m3", 18000), ("m4", 15500))]
    truth = {
        "case_id": case_id,
        "victims": [{"victim_id": "V1", "loss_gross_paise": _rs(45000), "loss_net_paise": _rs(45000),
                     "seed_utrs": [d["utr1"]]},
                    {"victim_id": "V2", "loss_gross_paise": _rs(30000), "loss_net_paise": _rs(30000),
                     "seed_utrs": [d["utr2"]]}],
        "file_kinds": [{"file": "statements/M1_bob.pdf", "kind": "statement"},
                       {"file": "statements/M2_canara_scan.pdf", "kind": "statement"},
                       {"file": "statements/M3_yes.csv", "kind": "statement"},
                       {"file": "statements/M4_icici.xlsx", "kind": "statement"},
                       {"file": f"trail_report/{d['ack1']}.xlsx", "kind": "trail_report"},
                       {"file": f"trail_report/{d['ack2']}.xlsx", "kind": "trail_report"},
                       {"file": f"complaints/{d['ack1']}.pdf", "kind": "ncrp_complaint"},
                       {"file": f"complaints/{d['ack2']}.pdf", "kind": "ncrp_complaint"}, *kinds],
        "transfers": [{"utr": d["utr1"], "from": d["v1"], "to": d["m1"], "amount_paise": _rs(45000)},
                      {"utr": d["utr2"], "from": d["v2"], "to": d["m1"], "amount_paise": _rs(30000)},
                      {"utr": d["utr_m2"], "from": d["m1"], "to": d["m2"], "amount_paise": _rs(35000)},
                      {"utr": d["utr_m3"], "from": d["m1"], "to": d["m3"], "amount_paise": _rs(25000)},
                      {"utr": d["utr_m4"], "from": d["m2"], "to": d["m4"], "amount_paise": _rs(20000)},
                      {"utr": d["utr_genuine"], "from": d["genuine"], "to": d["m2"], "amount_paise": _rs(1500)}],
        "row_classes": [{"file": "statements/M1_bob.pdf", "row": _printed_line(pg["M1"][0], t), "class": k}
                        for t, k in m1_rows]
        + [{"file": "statements/M2_canara_scan.pdf", "row": _printed_line(pg["M2"][0], t), "class": k}
           for t, k in m2_rows]
        + [{"file": "statements/M3_yes.csv", "row": r, "class": "trail"} for r in (9, 10)]
        + [{"file": "statements/M4_icici.xlsx", "row": r, "class": "trail"} for r in (9, 10)],
        "party_classes": [{"account_or_upi": d["v1"], "class": "victim", "layer": None},
                          {"account_or_upi": d["v2"], "class": "victim", "layer": None},
                          {"account_or_upi": d["m1"], "class": "mule", "layer": 1},
                          {"account_or_upi": d["m2"], "class": "mule", "layer": 2},
                          {"account_or_upi": d["m3"], "class": "mule", "layer": 2},
                          {"account_or_upi": d["m4"], "class": "mule", "layer": 3},
                          {"account_or_upi": d["genuine"], "class": "genuine", "layer": None}],
        "splits": {"sequence": {"holds": holds, "shares": [{"victim_id": "V1", "total_paise": _rs(33000)},
                                                           {"victim_id": "V2", "total_paise": _rs(19500)}]},
                   "pro_rata": {"holds": holds, "shares": [{"victim_id": "V1", "total_paise": _rs(31500)},
                                                           {"victim_id": "V2", "total_paise": _rs(21000)}]}},
        "next_notices": [],
        "action_order": [d["m3"], d["m4"], d["m1"], d["m2"]],
        "planted": planted,
        "fields": fields,
        "sop_illustration": None,
    }
    _write_case(case_id, _meta(case_id, "0301", "2026-12-10", [d["ack1"], d["ack2"]],
                               "Part-time task job fraud, two victims, four mule accounts, FIR 0301/2026"), truth)


def d2_gap(case_id: str = "D2_GAP") -> None:
    """D1_CLEAN's files byte for byte, but M4's statement (ICICI, layer 3) has not come from the bank yet. The trail
    report still shows Rs 20,000 going to M4 and Rs 4,500 leaving it at an ATM, so the app can only say "up to
    Rs 15,500" there and asks ICICI for the statement. By hand: holds M3 18,000, M1 10,000, M2 9,000 exact; M4 up
    to 15,500. The next-bank notice names the victim money that arrived, Rs 20,000 (UTR and per victim), so ICICI
    knows which credit to trace; the hold is what may still be there after the ATM departure. Shares count exact
    holds only, so each victim loses M4's part (D1_CLEAN's working): sequence V1 33,000 - 0 = 33,000,
    V2 19,500 - 15,500 = 4,000; pro-rata V1 31,500 - 9,300 = 22,200, V2 21,000 - 6,200 = 14,800.
    Planted: the trail report row about M4 that no statement backs."""
    src, folder, gone = CASES / "D1_CLEAN", CASES / case_id, "statements/M4_icici.xlsx"
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(src, folder)
    (folder / gone).unlink()
    meta = json.loads((src / "case_meta.json").read_text(encoding="utf-8"))
    meta.update(case_id=case_id, fir_no="0302",
                display_name="Part-time task job fraud, one bank statement still awaited, FIR 0302/2026")
    truth = json.loads((TRUTH / "D1_CLEAN.json").read_text(encoding="utf-8"))
    truth["case_id"] = case_id
    truth["file_kinds"] = [k for k in truth["file_kinds"] if k["file"] != gone]
    truth["row_classes"] = [r for r in truth["row_classes"] if r["file"] != gone]
    for rule, shares in (("sequence", (33000, 4000)), ("pro_rata", (22200, 14800))):
        part = truth["splits"][rule]
        for h in part["holds"]:
            if h["account_or_upi"] == D["m4"]:
                h["hold_kind"] = "ceiling"
        part["shares"] = [{"victim_id": v, "total_paise": _rs(r)} for v, r in zip(("V1", "V2"), shares, strict=True)]
    truth["next_notices"] = [{"account_or_upi": D["m4"], "ceiling_paise": _rs(20000)}]
    truth["planted"].append({"id": "P1", "kind": "statement_not_received", "file": f"trail_report/{D['ack2']}.xlsx",
                             "expect_check": "REPORT_ROW_NO_STATEMENT", "is_decoy": False})
    _write_case(case_id, meta, truth)
    screens = (TRUTH / "screens" / "D1_CLEAN.json").read_text(encoding="utf-8")
    (TRUTH / "screens" / f"{case_id}.json").write_text(screens.replace("cases/D1_CLEAN/", f"cases/{case_id}/"),
                                                       encoding="utf-8", newline="\n")


REVERSED_UTR, OTHER_UTR, OTHER_PAYER = "434310000699", "634312000555", "payer.0555@ybl"


def d3_m1_page() -> list[list[tuple]]:
    """D1's M1 statement with a payment that failed and came back (two rows), and one balance printed wrong."""
    d = D
    return pm.statement_pages(
        ["Bank of Baroda", SYNTHETIC],
        ["Bank Name : Bank of Baroda", f"Account Number : {d['m1']}", "Account Name : SYNTHETIC HOLDER ELEVEN",
         "Statement Period : 01-12-2026 to 10-12-2026", "Opening Balance : 1,227.00"],
        C02_M1_COLUMNS,
        [["01-12-2026\n00:15:07", "01-12-2026", "INT.PD:01-09-2026 TO\n30-11-2026", "", "", "23.00", "1,250.00"],
         ["09-12-2026\n10:12:44", "09-12-2026", f"UPI/CR/{d['utr1']}/\n{d['v1']}/SBI", "", "", "45,000.00",
          "46,250.00"],
         ["09-12-2026\n10:41:09", "09-12-2026", f"NEFT/CR/{d['utr2']}/\n{d['v2']}/HDFC", d["utr2"], "",
          "30,000.00", "76,250.00"],
         ["09-12-2026\n10:55:02", "09-12-2026", f"IMPS/DR/{REVERSED_UTR}/\n999200000699/PNB", REVERSED_UTR,
          "15,000.00", "", "61,250.00"],
         ["09-12-2026\n10:58:40", "09-12-2026", f"IMPS/RVSL/{REVERSED_UTR}/\n999200000699/PNB", REVERSED_UTR, "",
          "15,000.00", "76,250.00"],
         ["09-12-2026\n11:02:31", "09-12-2026", f"IMPS/DR/{d['utr_m2']}/\n{d['m2']}/CANARA", d["utr_m2"],
          "35,000.00", "", "41,250.00"],
         # planted: printed 16,520.00 where 41,250.00 - 25,000.00 = 16,250.00 (two digits swapped)
         ["09-12-2026\n11:20:15", "09-12-2026", f"IMPS/DR/{d['utr_m3']}/\n{d['m3']}/YESB", d["utr_m3"],
          "25,000.00", "", "16,520.00"],
         ["09-12-2026\n11:48:52", "09-12-2026", "ATM-WDL/BOBH0533/\nRISHIKESH", "", "5,000.00", "", "11,250.00"]],
        after=["Closing Balance : 11,250.00"], size=7.5)[0]


def _locked_pdf(lines: list[str], password: str) -> bytes:
    """A statement PDF the bank sent locked with a password (same bytes on every build)."""
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, encrypt=password, invariant=1)
    for i, text in enumerate(lines):
        c.drawString(50, 790 - 16 * i, text)
    c.save()
    return buf.getvalue()


def _sheet(path: Path, rows: list[list]) -> None:
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    _save_xlsx(wb, path)


def d3_messy(case_id: str = "D3_MESSY", seed: int = 1) -> None:
    """The same fraud as D1_CLEAN, with the files as they often really arrive. Each problem is planted on purpose
    and named in the truth with the check it must raise; the money answer must stay right wherever the files
    allow, and be "up to" where they do not.
    Files: M2's statement is a PDF locked with a password; M3's CSV is saved in UTF-16 (must still be read: a
    decoy); a second M3 file is empty; ICICI's resent M4 file is cut off (damaged); V1's complaint is there twice;
    a call-record sheet, a KYC sheet and the IO's note sit in other/ (kept, never read as money); one picture is
    too blurred to read.
    Money: M1 prints one balance wrong (16,520.00 for 16,250.00); a 15,000 IMPS from M1 failed and came back
    (moves no money); an unknown sender paid M3 Rs 2,000 after the victim money arrived (other money, never the
    victims'); the bank marks only 20,000 of the 25,000 to M3 as disputed; V1's failed first attempt and V2's
    later Rs 5,000 "fee" to an account outside the trail are among the screenshots.
    By hand (D1_CLEAN's working, M2 now without a statement): the trail reports still list M2's money in
    (35,000), to M4 (20,000) and the ATM (6,000), so M2 is "up to 9,000" and its next-bank notice names the
    35,000 that arrived. M3 keeps victim 18,000 (the 2,000 other money and 3,400 own stay apart). Holds: M3 18,000,
    M4 15,500, M1 10,000 exact; M2 up to 9,000. Shares count exact holds only: sequence V1 10,000 + 18,000 =
    28,000, V2 15,500; pro-rata V1 6,000 + 10,800 + 9,300 = 26,100, V2 4,000 + 7,200 + 6,200 = 17,400."""
    d, src, folder = D, CASES / "D1_CLEAN", CASES / case_id
    if folder.exists():
        shutil.rmtree(folder)
    st, comp, other = folder / "statements", folder / "complaints", folder / "other"
    for f in (st, comp, other, folder / "trail_report"):
        f.mkdir(parents=True)
    m1 = d3_m1_page()
    (st / "M1_bob.pdf").write_bytes(pm.text_pdf([m1]))
    (st / "M2_canara_locked.pdf").write_bytes(_locked_pdf(
        ["Canara Bank", SYNTHETIC, f"Account No : {d['m2']}", "Statement Period : 01-12-2026 to 10-12-2026"],
        "0602"))
    m3 = [[SYNTHETIC], ["Bank Name", "Yes Bank"], ["Account Number", d["m3"]],
          ["Account Holder", "SYNTHETIC HOLDER THIRTEEN"], ["Statement Period", "01-12-2026 to 10-12-2026"],
          ["Opening Balance", "3400.00"], [],
          ["Tran Date", "Value Date", "Particulars", "Ref No", "Debit", "Credit", "Balance"],
          ["09-12-2026 11:20:15", "09-12-2026", f"IMPS/CR/{d['utr_m3']}/{d['m1']}/BOB", d["utr_m3"], "", "25000.00",
           "28400.00"],
          ["09-12-2026 12:30:00", "09-12-2026", f"UPI/CR/{OTHER_UTR}/{OTHER_PAYER}/YESB", OTHER_UTR, "", "2000.00",
           "30400.00"],
          ["09-12-2026 13:05:00", "09-12-2026", "ATM-WDL/YESB0091/MUZAFFARNAGAR", "", "7000.00", "", "23400.00"],
          ["Closing Balance", "23400.00"]]
    text = io.StringIO()
    csv.writer(text, lineterminator="\r\n").writerows(m3)
    (st / "M3_yes.csv").write_bytes(text.getvalue().encode("utf-16"))       # Excel's "Unicode text" save
    (st / "M3_yes_part2.csv").write_bytes(b"")
    shutil.copyfile(src / "statements" / "M4_icici.xlsx", st / "M4_icici.xlsx")
    (st / "M4_icici_resent.xlsx").write_bytes((src / "statements" / "M4_icici.xlsx").read_bytes()[:1500])
    for f in (src / "complaints").iterdir():
        shutil.copyfile(f, comp / f.name)
    shutil.copyfile(src / "complaints" / f"{d['ack1']}.pdf", comp / f"{d['ack1']} (1).pdf")
    shutil.copyfile(src / "trail_report" / f"{d['ack2']}.xlsx", folder / "trail_report" / f"{d['ack2']}.xlsx")
    _trail_report(folder / "trail_report" / f"{d['ack1']}.xlsx", d["ack1"],
                  [["Victim 1", d["v1"], d["utr1"], "09/12/2026 10:12 AM", 45000, "State Bank of India",
                    "UPI Related Frauds"]],
                  {1: [_money(d["m1"], d["utr1"], "Bank of Baroda", d["v1"], "09/12/2026 10:12 AM", 45000, 45000),
                       _exit(d["m1"], "Withdrawal through ATM", "Bank of Baroda", "09/12/2026 11:48 AM", 5000, 5000,
                             "BOBH0533 / Rishikesh")],
                   # planted: the bank marks 20,000 of the 25,000 to M3 as disputed; all 25,000 is victim money
                   2: [_money(d["m3"], d["utr_m3"], "Yes Bank", d["m1"], "09/12/2026 11:20 AM", 25000, 20000),
                       _exit(d["m3"], "Withdrawal through ATM", "Yes Bank", "09/12/2026 01:05 PM", 7000, 7000,
                             "YESB0091 / Muzaffarnagar")]})
    _sheet(other / "CDR_9300731695.xlsx", [
        [SYNTHETIC], ["Calling Number", "Called Number", "Call Date", "Call Time", "Duration (s)", "Cell ID", "IMEI"],
        ["919300731695", "919100000501", "08/12/2026", "19:42:10", 312, "404-45-1021-33071", "350000000000011"],
        ["919300731695", "919100000501", "09/12/2026", "09:58:02", 95, "404-45-1021-33071", "350000000000011"]])
    _sheet(other / "KYC_M1_bank_of_baroda.xlsx", [
        [SYNTHETIC], ["Customer ID", "Customer Name", "Account No", "PAN", "Mobile", "Address", "Account Open Date"],
        ["CUST0000601", "SYNTHETIC HOLDER ELEVEN", d["m1"], "AAAAA0000A", "9300731695", "Synthetic address",
         "02/11/2026"]])
    (other / "IO_note.txt").write_text(
        "SYNTHETIC DATA\nCanara Bank says the M2 statement password is the holder's customer id; asked for an "
        "unlocked copy. ICICI resent M4's statement but the file will not open.\n", encoding="utf-8", newline="\n")

    day = (2026, 12, 9)
    items = shots.write_pictures(case_id, {
        "payments": [
            shots.P("V1", d["utr1"], 45000, (*day, 10, 12), d["v1"], d["m1"], "SYNTHETIC HOLDER ELEVEN",
                    payee_bank="Bank of Baroda"),
            shots.P("V2", d["utr2"], 30000, (*day, 10, 41), d["v2"], d["m1"], "SYNTHETIC HOLDER ELEVEN",
                    mode="NEFT", payee_bank="Bank of Baroda", payee_ifsc="BARB0RISHIK")],
        "failed": shots.P("V1", "634310050499", 45000, (*day, 10, 5), d["v1"], d["m1"], "SYNTHETIC HOLDER ELEVEN"),
        "extra": shots.P("V2", "634312300777", 5000, (*day, 12, 30), d["v2"], None, "SYNTHETIC HOLDER FIFTEEN"),
        "mule": (d["m1"], "BARB0RISHIK", "SYNTHETIC HOLDER ELEVEN", "Bank of Baroda"),
        "banks": {d["v1"]: "SBI", d["v2"]: "HDFC Bank"},
    }, seed)
    shots_dir = folder / "screenshots"
    first = next(s["file"] for s in items if s["file"].startswith("V2_") and "not_in_trail" not in s["file"])
    from PIL import Image, ImageEnhance, ImageFilter
    im = Image.open(shots_dir / first).convert("RGB").filter(ImageFilter.GaussianBlur(9))
    ImageEnhance.Brightness(im).enhance(0.35).save(shots_dir / "V2_photo_unreadable.jpg", quality=60)
    kinds, fields, planted = shots.truth_parts(items)

    holds = [{"account_or_upi": d[m], "hold_paise": _rs(r), "hold_kind": k}
             for m, r, k in (("m1", 10000, "exact"), ("m2", 9000, "ceiling"), ("m3", 18000, "exact"),
                             ("m4", 15500, "exact"))]
    truth = json.loads((TRUTH / "D1_CLEAN.json").read_text(encoding="utf-8"))
    keep = {f"statements/{n}" for n in ("M1_bob.pdf", "M3_yes.csv", "M4_icici.xlsx")}
    truth.update(
        case_id=case_id,
        # of two copies with the same bytes the app keeps the first by name: "... (1).pdf" sorts before ".pdf"
        file_kinds=[k for k in truth["file_kinds"] if k["file"] in keep or k["file"].startswith(("trail", "compl"))
                    and k["file"] != f"complaints/{d['ack1']}.pdf"]
        + [{"file": f"complaints/{d['ack1']} (1).pdf", "kind": "ncrp_complaint"},
           {"file": "screenshots/V2_photo_unreadable.jpg", "kind": "screenshot"}, *kinds],
        row_classes=[{"file": "statements/M1_bob.pdf", "row": _printed_line(m1, t), "class": k} for t, k in (
            ("INT.PD:01-09-2026 TO", "unrelated"), (f"UPI/CR/{d['utr1']}/", "trail"),
            (f"NEFT/CR/{d['utr2']}/", "trail"), (f"IMPS/DR/{d['utr_m2']}/", "trail"),
            (f"IMPS/DR/{d['utr_m3']}/", "trail"), ("ATM-WDL/BOBH0533/", "trail"))]
        + [{"file": "statements/M3_yes.csv", "row": r, "class": "trail"} for r in (9, 11)]
        + [{"file": "statements/M4_icici.xlsx", "row": r, "class": "trail"} for r in (9, 10)],
        transfers=[t for t in truth["transfers"] if t["utr"] != d["utr_genuine"]]
        + [{"utr": OTHER_UTR, "from": OTHER_PAYER, "to": d["m3"], "amount_paise": _rs(2000)}],
        party_classes=[p for p in truth["party_classes"] if p["account_or_upi"] != d["genuine"]],
        splits={"sequence": {"holds": holds, "shares": [{"victim_id": "V1", "total_paise": _rs(28000)},
                                                        {"victim_id": "V2", "total_paise": _rs(15500)}]},
                "pro_rata": {"holds": holds, "shares": [{"victim_id": "V1", "total_paise": _rs(26100)},
                                                        {"victim_id": "V2", "total_paise": _rs(17400)}]}},
        next_notices=[{"account_or_upi": d["m2"], "ceiling_paise": _rs(35000)}],
        fields=fields,
        planted=[*planted, *[
            {"id": f"P{i}", "kind": kind, "file": file, "expect_check": code, "is_decoy": decoy}
            for i, (kind, file, code, decoy) in enumerate([
                ("statement_locked_with_password", "statements/M2_canara_locked.pdf", "PASSWORD_PENDING", False),
                ("same_file_twice", f"complaints/{d['ack1']} (1).pdf", "DUPLICATE_FILE", False),
                ("printed_balance_does_not_follow", "statements/M1_bob.pdf", "BALANCE_BREAK", False),
                ("payment_failed_and_came_back", "statements/M1_bob.pdf", "REVERSED_OR_FAILED", False),
                ("disputed_amount_differs", f"trail_report/{d['ack1']}.xlsx", "DISPUTED_VS_COMPUTED", False),
                ("statement_not_readable_yet", f"trail_report/{d['ack2']}.xlsx", "REPORT_ROW_NO_STATEMENT", False),
                ("file_cut_off", "statements/M4_icici_resent.xlsx", "FILE_KIND_UNSURE", False),
                ("empty_file", "statements/M3_yes_part2.csv", "FILE_KIND_UNSURE", False),
                ("note_not_a_record", "other/IO_note.txt", "FILE_KIND_UNSURE", False),
                ("money_from_unknown_sender", "statements/M3_yes.csv", "OTHER_MONEY", False),
                ("picture_too_blurred", "screenshots/V2_photo_unreadable.jpg", "OCR_LOW_CONFIDENCE", False),
                ("csv_saved_in_utf16", "statements/M3_yes.csv", "UNKNOWN_LAYOUT", True),
                ("call_record_sheet", "other/CDR_9300731695.xlsx", "FILE_KIND_UNSURE", True),
                ("kyc_sheet", "other/KYC_M1_bank_of_baroda.xlsx", "FILE_KIND_UNSURE", True),
            ], 1)]],
    )
    _write_case(case_id, _meta(case_id, "0303", "2026-12-10", [d["ack1"], d["ack2"]],
                               "Part-time task job fraud, files as they arrived (locked, damaged, doubled), "
                               "FIR 0303/2026"), truth)


if __name__ == "__main__":
    d1_clean()
    d2_gap()
    d3_messy()
    for case in ("D1_CLEAN", "D2_GAP", "D3_MESSY"):
        for p in sorted((CASES / case).rglob("*")):
            if p.is_file():
                print(p.relative_to(CASES))
