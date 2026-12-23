"""Builds the hand-made case folders and their truth files (synthetic data only).

    python data/build_handmade_cases.py        (from code/)

- C01: design v3 section 6.5.1 + Part B6 (Victim 1's Rs 20,000 spreads through M1 to an ATM, M2 and M3;
  Victim 2 pays M2; M2 loses Rs 6,000 by AePS).
- SOP_ILL1, SOP_ILL2: SOP on NCRP-CFCFRMS (MHA, 2 Jan 2026), Annexure V Illustrations 1 and 2.
- C02: money moved the common ways (UPI, NEFT, IMPS, ATM cash-outs): M1's statement is a text PDF, M2's a scanned
  page, M3's is missing; the NCRP complaints as PDFs; the victims' screenshots (a failed attempt and a payment not
  in the trail among them); worked by hand (see c02). Its scanned page and pictures need an OCR engine.

Each folder follows CONTRACTS ("Case folder"): statements/ (CSV and XLSX, two different column layouts),
trail_report/ (one synthetic trail report per complaint, "modelled on published descriptions": sheet
"Fraudulent Transaction Details" + sheet "Action Taken by Bank" grouped by "Layer : n"; a Money Transfer
row under Layer n is money arriving into that row's account, with the sender in "Transferred From"),
case_meta.json. Truth files go to data/extra_reference/truth/<case_id>.json and are never read by the pipeline.
Expected answers are copied from the design and the SOP (Illustration 2 under sequence is worked by hand,
see tests/SOP_NOTES.md); a second person must still check every truth file (PLAN section 8).
"""

import csv
import io
import json
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # run as a script from anywhere
from sakshya_trail.contracts import CaseMeta, TruthFile  # noqa: E402

HERE = Path(__file__).resolve().parent
SHOWN, SHOWN_TRUTH = HERE / "cases", HERE / "truth"            # the cases the app lists (1_simple ... 4_messy_files)
CASES, TRUTH = HERE / "extra_reference" / "cases", HERE / "extra_reference" / "truth"  # older ones: tests, reference
SYNTHETIC = "SYNTHETIC DATA - NOT A REAL DOCUMENT"
REPORT_TITLE = "SYNTHETIC TRAIL REPORT - modelled on published descriptions, not an official format"
FIXED_TIME = datetime(2026, 12, 18, 0, 0, 0)
ACTION_HEADER = ["S No.", "Account No./Wallet ID", "Transaction ID/UTR", "Action Taken", "Bank", "Transferred From",
                 "Txn Date", "Transaction Amount", "Disputed Amount", "ATM ID / Place", "Reference No./Remarks",
                 "Action Taken By", "Date of Action"]
VICTIM_HEADER = ["S No.", "Complainant", "Account No./Wallet ID", "Transaction ID/UTR", "Transaction Date & Time",
                 "Amount", "Bank", "Sub Category"]


def _save_xlsx(wb: Workbook, path: Path) -> None:
    """Save with fixed document times, so the same input gives the same bytes."""
    wb.properties.creator = "Sakshya-Trail synthetic case builder"
    wb.properties.created = FIXED_TIME
    wb.properties.modified = FIXED_TIME
    buf = io.BytesIO()
    wb.save(buf)
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in sorted(src.infolist(), key=lambda i: i.filename):
            data = src.read(info.filename)
            if info.filename == "docProps/core.xml":   # openpyxl stamps the save time here; keep it fixed
                text = data.decode("utf-8")
                start = text.find("<dcterms:modified")
                end = text.find("</dcterms:modified>")
                if start != -1 and end != -1:          # replace the text only: the tag declares its namespaces
                    inner = text.index(">", start) + 1
                    text = text[:inner] + "2026-12-18T00:00:00Z" + text[end:]
                data = text.encode("utf-8")
            zi = zipfile.ZipInfo(info.filename, date_time=(2026, 12, 18, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out.getvalue())


def _write_csv(path: Path, rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)


def _trail_report(path: Path, ack: str, victim_rows: list[list], layers: dict[int, list[list]]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Fraudulent Transaction Details"
    ws.append([REPORT_TITLE])
    ws.append(["Acknowledgement No.", ack])
    ws.append([])
    ws.append(VICTIM_HEADER)
    for i, r in enumerate(victim_rows, 1):
        ws.append([i, *r])
    ws2 = wb.create_sheet("Action Taken by Bank")
    ws2.append([REPORT_TITLE])
    ws2.append(ACTION_HEADER)
    n = 0
    for layer in sorted(layers):
        ws2.append([f"Layer : {layer}"])
        for r in layers[layer]:
            n += 1
            ws2.append([n, *r])
    _save_xlsx(wb, path)


def _money(acct, utr, bank, frm, when, amount, disputed):
    return [acct, utr, "Money Transfer to", bank, frm, when, amount, disputed, "", "", f"{bank} Nodal Officer",
            "Next day"]


def _exit(acct, kind, bank, when, amount, disputed, place):
    return [acct, "", kind, bank, "", when, amount, disputed, place, "", f"{bank} Nodal Officer", "Next day"]


def _write_case(case_id: str, meta: dict, truth: dict, cases: Path | None = None, truths: Path | None = None) -> None:
    cases, truths = cases or CASES, truths or TRUTH
    folder = cases / case_id
    CaseMeta.model_validate(meta)
    (folder / "case_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    truths.mkdir(parents=True, exist_ok=True)
    TruthFile.model_validate(truth)
    (truths / f"{case_id}.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8", newline="\n")


def _meta(case_id: str, fir_no: str, fir_date: str, acks: list[str], display_name: str) -> dict:
    return {"case_id": case_id, "display_name": display_name, "fir_no": fir_no, "fir_year": int(fir_date[:4]),
            "fir_date": fir_date,
            "ncrp_ack_nos": acks, "zero_fir": None, "e_zero_fir": False, "cnr": None,
            "police_station": "Cyber Crime Police Station (synthetic)", "district": "Dehradun",
            "state": "Uttarakhand", "io_name": "Synthetic IO", "io_rank": "Inspector",
            "offence_sections": ["318(4) BNS", "66D IT Act"], "legal_basis": "s106_seizure", "revision": 0}


def _rs(rupees: int) -> int:
    return rupees * 100


# ---------------------------------------------------------------- C01 (design 6.5.1 + B6)

def c01() -> None:
    v1, v2, m1, m2, m3 = "999100000101", "999100000102", "999200000201", "999200000202", "999200000203"
    folder = CASES / "C01"
    _write_csv(folder / "statements" / "M1_axis.csv", [
        [SYNTHETIC],
        ["Bank Name", "Axis Bank"],
        ["Account Number", m1],
        ["Account Holder", "SYNTHETIC HOLDER ONE"],
        ["Statement Period", "01-11-2026 to 30-11-2026"],
        ["Opening Balance", "5000.00"],
        [],
        ["Tran Date", "Value Date", "Particulars", "Ref No", "Debit", "Credit", "Balance"],
        ["14-11-2026 10:00:00", "14-11-2026", f"UPI/CR/435100000001/{v1}/SBI", "435100000001", "", "20000.00",
         "25000.00"],
        ["14-11-2026 10:20:00", "14-11-2026", "ATM-WDL/S1AW000123/DEHRADUN", "", "8000.00", "", "17000.00"],
        ["14-11-2026 10:40:00", "14-11-2026", f"UPI/DR/435100000003/{m2}/ICICI", "435100000003", "10000.00", "",
         "7000.00"],
        ["14-11-2026 11:00:00", "14-11-2026", f"IMPS/DR/435100000004/{m3}/HDFC", "435100000004", "4000.00", "",
         "3000.00"],
        ["Closing Balance", "3000.00"],
    ])
    wb = Workbook()
    ws = wb.active
    ws.title = "Statement"
    for r in [[SYNTHETIC], ["Bank", "ICICI Bank"], ["A/C No", m2], ["Name", "SYNTHETIC HOLDER TWO"],
              ["From", "01/11/2026", "To", "30/11/2026"], [],
              ["S No.", "Transaction Date", "Cheque/Ref No", "Transaction Remarks", "Withdrawal Amount (INR)",
               "Deposit Amount (INR)", "Balance (INR)"],
              [1, "01/11/2026", "", "OPENING BALANCE", None, None, 1000],
              [2, "14/11/2026 10:40", "435100000003", f"UPI/CR/435100000003/{m1}/AXIS", None, 10000, 11000],
              [3, "14/11/2026 11:30", "435100000005", f"NEFT/CR/435100000005/{v2}/PNB", None, 15000, 26000],
              [4, "14/11/2026 12:00", "", "AEPS/WDL/AEPS77001/HARIDWAR", 6000, None, 20000]]:
        ws.append(r)
    _save_xlsx(wb, folder / "statements" / "M2_icici.xlsx")
    _trail_report(folder / "trail_report" / "31511260000101.xlsx", "31511260000101",
                  [["Victim 1", v1, "435100000001", "14/11/2026 10:00 AM", 20000, "State Bank of India",
                    "UPI Related Frauds"]],
                  {1: [_money(m1, "435100000001", "Axis Bank", v1, "14/11/2026 10:00 AM", 20000, 20000),
                       _exit(m1, "Withdrawal through ATM", "Axis Bank", "14/11/2026 10:20 AM", 8000, 8000,
                             "S1AW000123 / Dehradun")],
                   2: [_money(m2, "435100000003", "ICICI Bank", m1, "14/11/2026 10:40 AM", 10000, 10000),
                       _money(m3, "435100000004", "HDFC Bank", m1, "14/11/2026 11:00 AM", 4000, 4000),
                       _exit(m2, "AEPS", "ICICI Bank", "14/11/2026 12:00 PM", 6000, 6000, "AEPS77001 / Haridwar")]})
    _trail_report(folder / "trail_report" / "31511260000102.xlsx", "31511260000102",
                  [["Victim 2", v2, "435100000005", "14/11/2026 11:30 AM", 15000, "Punjab National Bank",
                    "Internet Banking Related Fraud"]],
                  {1: [_money(m2, "435100000005", "ICICI Bank", v2, "14/11/2026 11:30 AM", 15000, 15000),
                       _exit(m2, "AEPS", "ICICI Bank", "14/11/2026 12:00 PM", 6000, 6000, "AEPS77001 / Haridwar")]})
    holds = [{"account_or_upi": m1, "hold_paise": 0, "hold_kind": "exact"},
             {"account_or_upi": m2, "hold_paise": _rs(19000), "hold_kind": "exact"},
             {"account_or_upi": m3, "hold_paise": _rs(2000), "hold_kind": "ceiling"}]
    truth = {
        "case_id": "C01",
        "victims": [{"victim_id": "V1", "loss_gross_paise": _rs(20000), "loss_net_paise": _rs(20000),
                     "seed_utrs": ["435100000001"]},
                    {"victim_id": "V2", "loss_gross_paise": _rs(15000), "loss_net_paise": _rs(15000),
                     "seed_utrs": ["435100000005"]}],
        "file_kinds": [{"file": "statements/M1_axis.csv", "kind": "statement"},
                       {"file": "statements/M2_icici.xlsx", "kind": "statement"},
                       {"file": "trail_report/31511260000101.xlsx", "kind": "trail_report"},
                       {"file": "trail_report/31511260000102.xlsx", "kind": "trail_report"}],
        "transfers": [{"utr": "435100000001", "from": v1, "to": m1, "amount_paise": _rs(20000)},
                      {"utr": "435100000003", "from": m1, "to": m2, "amount_paise": _rs(10000)},
                      {"utr": "435100000004", "from": m1, "to": m3, "amount_paise": _rs(4000)},
                      {"utr": "435100000005", "from": v2, "to": m2, "amount_paise": _rs(15000)}],
        "row_classes": [{"file": "statements/M1_axis.csv", "row": r, "class": "trail"} for r in (9, 10, 11, 12)]
        + [{"file": "statements/M2_icici.xlsx", "row": r, "class": "trail"} for r in (9, 10, 11)],
        "party_classes": [{"account_or_upi": v1, "class": "victim", "layer": None},
                          {"account_or_upi": v2, "class": "victim", "layer": None},
                          {"account_or_upi": m1, "class": "mule", "layer": 1},
                          {"account_or_upi": m2, "class": "mule", "layer": 1},
                          {"account_or_upi": m3, "class": "mule", "layer": 2}],
        "splits": {"sequence": {"holds": holds, "shares": [{"victim_id": "V1", "total_paise": _rs(10000)},
                                                           {"victim_id": "V2", "total_paise": _rs(9000)}]},
                   "pro_rata": {"holds": holds, "shares": [{"victim_id": "V1", "total_paise": _rs(7600)},
                                                           {"victim_id": "V2", "total_paise": _rs(11400)}]}},
        "next_notices": [{"account_or_upi": m3, "ceiling_paise": _rs(2000)}],
        "action_order": [m2, m3],
        "planted": [{"id": "P1", "kind": "disputed_amount_differs", "file": "trail_report/31511260000101.xlsx",
                     "expect_check": "DISPUTED_VS_COMPUTED", "is_decoy": False}],
        "fields": [],
        "sop_illustration": None,
    }
    _write_case("C01", _meta("C01", "0101", "2026-11-16", ["31511260000101", "31511260000102"],
                             "UPI fraud, two victims, three mule accounts, Dehradun, FIR 0101/2026"), truth)


# ---------------------------------------------------------------- SOP Annexure V Illustration 1 (sequence)

def sop_ill1() -> None:
    a, b, c, m, n1, n2 = ("999100001001", "999100001002", "999100001003", "999200001100", "999200001201",
                          "999200001202")
    folder = CASES / "SOP_ILL1"
    _write_csv(folder / "statements" / "M_statement.csv", [
        [SYNTHETIC + " - rebuilt from SOP Annexure V Illustration 1"],
        ["Bank Name", "Mule's Bank"],
        ["Account Number", m],
        ["Statement Period", "14-12-2024 to 15-12-2024"],
        [],
        ["Txn Date", "Description", "Ref No./Cheque No.", "Withdrawal", "Deposit", "Balance"],
        ["14-12-2024", "Opening Balance", "", "", "", "873.00"],
        ["15-12-2024 13:02", f"UPI/CR/435200000001/{a}", "435200000001", "", "97000.00", "97873.00"],
        ["15-12-2024 13:09", f"UPI/DR/435200000002/{n1}", "435200000002", "97000.00", "", "873.00"],
        ["15-12-2024 14:17", f"UPI/CR/435200000003/{b}", "435200000003", "", "58000.00", "58873.00"],
        ["15-12-2024 14:22", f"UPI/DR/435200000004/{n2}", "435200000004", "50000.00", "", "8873.00"],
        ["15-12-2024 15:11", f"UPI/CR/435200000005/{c}", "435200000005", "", "150000.00", "158873.00"],
    ])
    for ack, label, acct, utr, hm, amt, onward in [
            ("31512240000001", "Victim A", a, "435200000001", "01:02 PM", 97000,
             (n1, "435200000002", "01:09 PM", 97000)),
            ("31512240000002", "Victim B", b, "435200000003", "02:17 PM", 58000,
             (n2, "435200000004", "02:22 PM", 50000)),
            ("31512240000003", "Victim C", c, "435200000005", "03:11 PM", 150000, None)]:
        layers = {1: [_money(m, utr, "Mule's Bank", acct, f"15/12/2024 {hm}", amt, amt)]}
        if onward:
            to, outr, ohm, oamt = onward
            layers[2] = [_money(to, outr, "Next Bank", m, f"15/12/2024 {ohm}", oamt, oamt)]
        _trail_report(folder / "trail_report" / f"{ack}.xlsx", ack,
                      [[label, acct, utr, f"15/12/2024 {hm}", amt, "Victim's Bank", "UPI Related Frauds"]], layers)
    holds = [{"account_or_upi": m, "hold_paise": _rs(158000), "hold_kind": "exact"},
             {"account_or_upi": n1, "hold_paise": _rs(97000), "hold_kind": "ceiling"},
             {"account_or_upi": n2, "hold_paise": _rs(50000), "hold_kind": "ceiling"}]
    shares = [{"victim_id": "V1", "total_paise": 0}, {"victim_id": "V2", "total_paise": _rs(8000)},
              {"victim_id": "V3", "total_paise": _rs(150000)}]
    truth = {
        "case_id": "SOP_ILL1",
        "victims": [{"victim_id": f"V{i}", "loss_gross_paise": _rs(x), "loss_net_paise": _rs(x), "seed_utrs": [u]}
                    for i, (x, u) in enumerate([(97000, "435200000001"), (58000, "435200000003"),
                                                (150000, "435200000005")], 1)],
        "file_kinds": [{"file": "statements/M_statement.csv", "kind": "statement"}]
        + [{"file": f"trail_report/3151224000000{i}.xlsx", "kind": "trail_report"} for i in (1, 2, 3)],
        "transfers": [{"utr": "435200000001", "from": a, "to": m, "amount_paise": _rs(97000)},
                      {"utr": "435200000002", "from": m, "to": n1, "amount_paise": _rs(97000)},
                      {"utr": "435200000003", "from": b, "to": m, "amount_paise": _rs(58000)},
                      {"utr": "435200000004", "from": m, "to": n2, "amount_paise": _rs(50000)},
                      {"utr": "435200000005", "from": c, "to": m, "amount_paise": _rs(150000)}],
        "row_classes": [{"file": "statements/M_statement.csv", "row": r, "class": "trail"} for r in range(8, 13)],
        "party_classes": [{"account_or_upi": x, "class": "victim", "layer": None} for x in (a, b, c)]
        + [{"account_or_upi": m, "class": "mule", "layer": 1}, {"account_or_upi": n1, "class": "mule", "layer": 2},
           {"account_or_upi": n2, "class": "mule", "layer": 2}],
        "splits": {"sequence": {"holds": holds, "shares": shares}, "pro_rata": {"holds": holds, "shares": shares}},
        "next_notices": [{"account_or_upi": n1, "ceiling_paise": _rs(97000)},
                         {"account_or_upi": n2, "ceiling_paise": _rs(50000)}],
        "action_order": [m, n1, n2],
        "planted": [],
        "fields": [],
        "sop_illustration": "annex5_ill1",
    }
    _write_case("SOP_ILL1", _meta("SOP_ILL1", "0201", "2024-12-16",
                                  ["31512240000001", "31512240000002", "31512240000003"],
                                  "SOP Annexure V, Illustration 1 (sequence rule), FIR 0201/2024"), truth)


# ---------------------------------------------------------------- SOP Annexure V Illustration 2 (pro-rata)

def sop_ill2() -> None:
    credits = [("V", 85326, "12:20"), ("W", 38443, "12:51"), ("X", 50000, "13:23"), ("Y", 50000, "13:55"),
               ("Z", 30000, "14:30")]
    accts = {v: f"99910000200{i}" for i, (v, _, _) in enumerate(credits, 1)}
    m, n1 = "999200002100", "999200002201"
    folder = CASES / "SOP_ILL2"
    rows = [[SYNTHETIC + " - rebuilt from SOP Annexure V Illustration 2"], ["Bank Name", "Mule's Bank"],
            ["Account Number", m], ["Statement Period", "15-12-2024 to 15-12-2024"], [],
            ["Txn Date", "Description", "Ref No./Cheque No.", "Withdrawal", "Deposit", "Balance"]]
    bal = 0
    for i, (v, amt, hm) in enumerate(credits, 1):
        bal += amt
        rows.append([f"15-12-2024 {hm}", f"UPI/CR/43530000000{i}/{accts[v]}", f"43530000000{i}", "", f"{amt}.00",
                     f"{bal}.00"])
    bal -= 47226
    rows.append(["15-12-2024 15:06", f"UPI/DR/435300000006/{n1}", "435300000006", "47226.00", "", f"{bal}.00"])
    _write_csv(folder / "statements" / "M_statement.csv", rows)
    for i, (v, amt, _) in enumerate(credits, 1):
        ack = f"3151224000001{i}"
        # this report prints dates only (no times): the statement's times and row order decide the order
        _trail_report(folder / "trail_report" / f"{ack}.xlsx", ack,
                      [[f"Victim {v}", accts[v], f"43530000000{i}", "15/12/2024", amt, "Victim's Bank",
                        "UPI Related Frauds"]],
                      {1: [_money(m, f"43530000000{i}", "Mule's Bank", accts[v], "15/12/2024", amt, amt)],
                       2: [_money(n1, "435300000006", "Next Bank", m, "15/12/2024", 47226, 47226)]})
    seq = {"V": 85326, "W": 38443, "X": 50000, "Y": 32774, "Z": 0}         # worked by hand, not printed in the SOP
    pro = {"V": 6944697, "W": 3128882, "X": 4069508, "Y": 4069508, "Z": 2441705}   # SOP Ill. 2, in paise
    vid = {v: f"V{i}" for i, (v, _, _) in enumerate(credits, 1)}
    holds = [{"account_or_upi": m, "hold_paise": _rs(206543), "hold_kind": "exact"},
             {"account_or_upi": n1, "hold_paise": _rs(47226), "hold_kind": "ceiling"}]
    truth = {
        "case_id": "SOP_ILL2",
        "victims": [{"victim_id": vid[v], "loss_gross_paise": _rs(a), "loss_net_paise": _rs(a),
                     "seed_utrs": [f"43530000000{i}"]} for i, (v, a, _) in enumerate(credits, 1)],
        "file_kinds": [{"file": "statements/M_statement.csv", "kind": "statement"}]
        + [{"file": f"trail_report/3151224000001{i}.xlsx", "kind": "trail_report"} for i in range(1, 6)],
        "transfers": [{"utr": f"43530000000{i}", "from": accts[v], "to": m, "amount_paise": _rs(a)}
                      for i, (v, a, _) in enumerate(credits, 1)]
        + [{"utr": "435300000006", "from": m, "to": n1, "amount_paise": _rs(47226)}],
        "row_classes": [{"file": "statements/M_statement.csv", "row": r, "class": "trail"} for r in range(7, 13)],
        "party_classes": [{"account_or_upi": accts[v], "class": "victim", "layer": None} for v, _, _ in credits]
        + [{"account_or_upi": m, "class": "mule", "layer": 1}, {"account_or_upi": n1, "class": "mule", "layer": 2}],
        "splits": {"sequence": {"holds": holds, "shares": [{"victim_id": vid[v], "total_paise": _rs(x)}
                                                          for v, x in seq.items()]},
                   "pro_rata": {"holds": holds, "shares": [{"victim_id": vid[v], "total_paise": x}
                                                          for v, x in pro.items()]}},
        "next_notices": [{"account_or_upi": n1, "ceiling_paise": _rs(47226)}],
        "action_order": [m, n1],
        "planted": [],
        "fields": [],
        "sop_illustration": "annex5_ill2",
    }
    _write_case("SOP_ILL2", _meta("SOP_ILL2", "0202", "2024-12-17", [f"3151224000001{i}" for i in range(1, 6)],
                                  "SOP Annexure V, Illustration 2 (pro-rata rule), FIR 0202/2024"), truth)


# ---------------------------------------------------------------- C02 (UPI, NEFT, IMPS and ATM; PDFs, a scan, pictures)
# Worked by hand (03-12-2026). M1 (text PDF): own 2,000 + interest 23; V1 60,000 UPI 09:15, V2 20,000 NEFT 09:40;
# out: IMPS 20,000 to M2 10:05, IMPS 40,000 to M3 10:20, ATM 8,000 10:45; closing 14,023.
#   sequence (latest victim money out first): to M2 V2 20,000; to M3 V1 40,000; ATM V1 8,000; left V1 12,000.
#   pro-rata (3:1 at every debit): to M2 V1 15,000 + V2 5,000; to M3 V1 30,000 + V2 10,000; ATM V1 6,000 +
#   V2 2,000; left V1 9,000 + V2 3,000. Either way M1 holds 12,000 and the holder's own 2,023 stays.
# M2 (scanned PDF): own 500 + 1,500 from a genuine payer the day before; 20,000 from M1 10:05; ATM 12,000 10:30.
#   sequence: V2 20,000 in, 12,000 out, 8,000 left. pro-rata: V1 15,000 + V2 5,000 in, 3:1 out, V1 6,000 +
#   V2 2,000 left. M2 holds 8,000.
# M3 (Yes Bank): no statement. 40,000 of victim money reached it: a notice up to 40,000 (V1 40,000 under sequence;
#   V1 30,000 + V2 10,000 pro-rata). Shares are of the exact holds: sequence V1 12,000, V2 8,000; pro-rata
#   V1 9,000 + 6,000 = 15,000, V2 3,000 + 2,000 = 5,000. Where to act first: M3 40,000, M1 12,000, M2 8,000.

C02 = {"v1": "999100000301", "v2": "999100000302", "m1": "999200000401", "m2": "999200000402", "m3": "999200000403",
       "genuine": "payer.0777@okaxis", "ack1": "31511260000301", "ack2": "31511260000302", "utr1": "433700000101",
       "utr2": "PUNBN26337000102", "utr_m2": "433710000201", "utr_m3": "433710000202", "utr_genuine": "433600000777"}
C02_M1_COLUMNS = [("TRAN DATE", 40, "l"), ("VALUE DATE", 96, "l"), ("NARRATION", 158, "l"), ("CHQ.NO.", 290, "l"),
                  ("WITHDRAWAL(DR)", 446, "r"), ("DEPOSIT(CR)", 506, "r"), ("BALANCE(INR)", 575, "r")]   # 7.5 pt
C02_M2_COLUMNS = [("Date", 40, "l"), ("Particulars", 125, "l"), ("Ref No", 318, "l"), ("Debit", 432, "r"),
                  ("Credit", 496, "r"), ("Balance", 560, "r")]
COMPLAINT_COLUMNS = [("S No.", 40, "l"), ("Bank/Wallet", 70, "l"), ("Account No./Wallet ID", 170, "l"),
                     ("Transaction ID/UTR", 290, "l"), ("Transaction Date & Time", 385, "l"), ("Amount", 555, "r")]
COMPLAINT_TITLE = ["NATIONAL CYBER CRIME REPORTING PORTAL",
                   "Complaint (synthetic layout, modelled on published descriptions)"]


def c02_pages() -> dict[str, list[list[tuple]]]:
    """C02's two statements as printed (data/pdfmake items, one page each): M1 is saved as a text PDF, M2 as a
    scanned page. A time printed under the date and a narration wrapped onto a second line, as banks print them."""
    from data import pdfmake as pm

    c = C02
    m1 = pm.statement_pages(
        ["Bank of Baroda", SYNTHETIC],
        ["Bank Name : Bank of Baroda", f"Account Number : {c['m1']}", "Account Name : SYNTHETIC HOLDER FOUR",
         "Statement Period : 01-12-2026 to 04-12-2026", "Opening Balance : 2,000.00"],
        C02_M1_COLUMNS,
        [["01-12-2026\n00:15:07", "01-12-2026", "INT.PD:01-09-2026 TO\n30-11-2026", "", "", "23.00", "2,023.00"],
         ["03-12-2026\n09:15:32", "03-12-2026", f"UPI/CR/{c['utr1']}/\n{c['v1']}/SBI", "", "", "60,000.00",
          "62,023.00"],
         ["03-12-2026\n09:40:05", "03-12-2026", f"NEFT/CR/{c['utr2']}/\n{c['v2']}/PNB", c["utr2"], "", "20,000.00",
          "82,023.00"],
         ["03-12-2026\n10:05:41", "03-12-2026", f"IMPS/DR/{c['utr_m2']}/\n{c['m2']}/CANARA", c["utr_m2"],
          "20,000.00", "", "62,023.00"],
         ["03-12-2026\n10:20:18", "03-12-2026", f"IMPS/DR/{c['utr_m3']}/\n{c['m3']}/YESB", c["utr_m3"],
          "40,000.00", "", "22,023.00"],
         ["03-12-2026\n10:45:50", "03-12-2026", "ATM-WDL/BOBH0421/\nHARIDWAR", "", "8,000.00", "", "14,023.00"]],
        after=["Closing Balance : 14,023.00"], size=7.5)
    m2 = pm.statement_pages(
        ["Canara Bank", SYNTHETIC],
        ["Bank Name : Canara Bank", f"Account No : {c['m2']}", "Name : SYNTHETIC HOLDER FIVE",
         "Statement Period : 01-12-2026 to 04-12-2026"],
        C02_M2_COLUMNS,
        [["", "Opening Balance", "", "", "", "500.00"],
         ["02-12-2026 18:22", f"UPI/CR/{c['utr_genuine']}/\n{c['genuine']}/AXIS", c["utr_genuine"], "",
          "1,500.00", "2,000.00"],
         ["03-12-2026 10:05", f"IMPS/CR/{c['utr_m2']}/\n{c['m1']}/BOB", c["utr_m2"], "", "20,000.00", "22,000.00"],
         ["03-12-2026 10:30", "ATM WDL/CNRB0710/\nROORKEE", "", "12,000.00", "", "10,000.00"]],
        after=["Closing Balance : 10,000.00"])
    return {"M1": m1, "M2": m2}


def _printed_line(page: list[tuple], text: str) -> int:
    """The line (counted from the top of the page) on which the item with this text is printed."""
    tops = sorted({it[1] for it in page})
    return tops.index(next(it[1] for it in page if it[3] == text)) + 1


def c02(seed: int = 11) -> None:
    from data import build_case_screenshots as shots
    from data import pdfmake as pm

    c = C02
    folder = CASES / "C02"
    pages = c02_pages()
    (folder / "statements").mkdir(parents=True, exist_ok=True)
    (folder / "statements" / "M1_bob.pdf").write_bytes(pm.text_pdf(pages["M1"]))
    (folder / "statements" / "M2_canara_scan.pdf").write_bytes(
        pm.image_pdf([pm.render(p, noise=20) for p in pages["M2"]]))
    (folder / "complaints").mkdir(parents=True, exist_ok=True)
    for ack, who, bank, acct, utr, when, amount, sub, story in [
            (c["ack1"], "Victim 1", "State Bank of India", c["v1"], c["utr1"], "03-12-2026 09:15", "60,000.00",
             "UPI Related Frauds", "a caller offering a refund asked me to approve a UPI request; Rs 60,000 went."),
            (c["ack2"], "Victim 2", "Punjab National Bank", c["v2"], c["utr2"], "03-12-2026 09:40", "20,000.00",
             "Internet Banking Related Fraud", ("a caller said to be from my bank had me add a payee; Rs 20,000 "
                                                "went by NEFT."))]:
        details = [f"Acknowledgement Number : {ack}", f"Complainant : {who}", "Category : Online Financial Fraud",
                   f"Sub Category : {sub}"]
        complaint = pm.statement_pages([*COMPLAINT_TITLE, SYNTHETIC], details, COMPLAINT_COLUMNS,
                                       [["1", bank, acct, utr, when, amount]], after=[f"Incident: {story}"])
        (folder / "complaints" / f"{ack}.pdf").write_bytes(pm.text_pdf(complaint))
    _trail_report(folder / "trail_report" / f"{c['ack1']}.xlsx", c["ack1"],
                  [["Victim 1", c["v1"], c["utr1"], "03/12/2026 09:15 AM", 60000, "State Bank of India",
                    "UPI Related Frauds"]],
                  {1: [_money(c["m1"], c["utr1"], "Bank of Baroda", c["v1"], "03/12/2026 09:15 AM", 60000, 60000),
                       _exit(c["m1"], "Withdrawal through ATM", "Bank of Baroda", "03/12/2026 10:45 AM", 8000, 8000,
                             "BOBH0421 / Haridwar")],
                   # planted (P1): the bank marks 30,000 of the 40,000 to M3 as disputed; all 40,000 is victim money
                   2: [_money(c["m3"], c["utr_m3"], "Yes Bank", c["m1"], "03/12/2026 10:20 AM", 40000, 30000)]})
    _trail_report(folder / "trail_report" / f"{c['ack2']}.xlsx", c["ack2"],
                  [["Victim 2", c["v2"], c["utr2"], "03/12/2026 09:40 AM", 20000, "Punjab National Bank",
                    "Internet Banking Related Fraud"]],
                  {1: [_money(c["m1"], c["utr2"], "Bank of Baroda", c["v2"], "03/12/2026 09:40 AM", 20000, 20000)],
                   # decoy (D1): 20,000 disputed though two victims' money is mixed in it; all of it is victim money
                   2: [_money(c["m2"], c["utr_m2"], "Canara Bank", c["m1"], "03/12/2026 10:05 AM", 20000, 20000),
                       _exit(c["m2"], "Withdrawal through ATM", "Canara Bank", "03/12/2026 10:30 AM", 12000, 12000,
                             "CNRB0710 / Roorkee")]})
    day = (2026, 12, 3)
    pictures = {
        "payments": [
            shots.P("V1", c["utr1"], 60000, (*day, 9, 15), c["v1"], c["m1"], "SYNTHETIC HOLDER FOUR",
                    payee_bank="Bank of Baroda"),
            shots.P("V2", c["utr2"], 20000, (*day, 9, 40), c["v2"], c["m1"], "SYNTHETIC HOLDER FOUR", mode="NEFT",
                    payee_bank="Bank of Baroda")],
        "failed": shots.P("V1", "433700000099", 25000, (*day, 9, 5), c["v1"], c["m1"], "SYNTHETIC HOLDER FOUR"),
        "extra": shots.P("V2", "433700000188", 9000, (*day, 11, 10), c["v2"], None, "SYNTHETIC HOLDER SIX"),
        "mule": (c["m1"], "BARB0HARIDW", "SYNTHETIC HOLDER FOUR", "Bank of Baroda"),
    }
    kinds, fields, planted = shots.truth_parts(shots.write_pictures("C02", pictures, seed))
    m1_rows = [("INT.PD:01-09-2026 TO", "unrelated"), (f"UPI/CR/{c['utr1']}/", "trail"),
               (f"NEFT/CR/{c['utr2']}/", "trail"), (f"IMPS/DR/{c['utr_m2']}/", "trail"),
               (f"IMPS/DR/{c['utr_m3']}/", "trail"), ("ATM-WDL/BOBH0421/", "trail")]
    m2_rows = [(f"UPI/CR/{c['utr_genuine']}/", "genuine"), (f"IMPS/CR/{c['utr_m2']}/", "trail"),
               ("ATM WDL/CNRB0710/", "trail")]
    seq = [{"account_or_upi": c["m1"], "hold_paise": _rs(12000), "hold_kind": "exact"},
           {"account_or_upi": c["m2"], "hold_paise": _rs(8000), "hold_kind": "exact"},
           {"account_or_upi": c["m3"], "hold_paise": _rs(40000), "hold_kind": "ceiling"}]
    truth = {
        "case_id": "C02",
        "victims": [{"victim_id": "V1", "loss_gross_paise": _rs(60000), "loss_net_paise": _rs(60000),
                     "seed_utrs": [c["utr1"]]},
                    {"victim_id": "V2", "loss_gross_paise": _rs(20000), "loss_net_paise": _rs(20000),
                     "seed_utrs": [c["utr2"]]}],
        "file_kinds": [{"file": "statements/M1_bob.pdf", "kind": "statement"},
                       {"file": "statements/M2_canara_scan.pdf", "kind": "statement"},
                       {"file": f"trail_report/{c['ack1']}.xlsx", "kind": "trail_report"},
                       {"file": f"trail_report/{c['ack2']}.xlsx", "kind": "trail_report"},
                       {"file": f"complaints/{c['ack1']}.pdf", "kind": "ncrp_complaint"},
                       {"file": f"complaints/{c['ack2']}.pdf", "kind": "ncrp_complaint"}, *kinds],
        "transfers": [{"utr": c["utr1"], "from": c["v1"], "to": c["m1"], "amount_paise": _rs(60000)},
                      {"utr": c["utr2"], "from": c["v2"], "to": c["m1"], "amount_paise": _rs(20000)},
                      {"utr": c["utr_m2"], "from": c["m1"], "to": c["m2"], "amount_paise": _rs(20000)},
                      {"utr": c["utr_m3"], "from": c["m1"], "to": c["m3"], "amount_paise": _rs(40000)},
                      {"utr": c["utr_genuine"], "from": c["genuine"], "to": c["m2"], "amount_paise": _rs(1500)}],
        "row_classes": [{"file": "statements/M1_bob.pdf", "row": _printed_line(pages["M1"][0], t), "class": k}
                        for t, k in m1_rows]
        + [{"file": "statements/M2_canara_scan.pdf", "row": _printed_line(pages["M2"][0], t), "class": k}
           for t, k in m2_rows],
        "party_classes": [{"account_or_upi": c["v1"], "class": "victim", "layer": None},
                          {"account_or_upi": c["v2"], "class": "victim", "layer": None},
                          {"account_or_upi": c["m1"], "class": "mule", "layer": 1},
                          {"account_or_upi": c["m2"], "class": "mule", "layer": 2},
                          {"account_or_upi": c["m3"], "class": "mule", "layer": 2},
                          {"account_or_upi": c["genuine"], "class": "genuine", "layer": None}],
        "splits": {"sequence": {"holds": seq, "shares": [{"victim_id": "V1", "total_paise": _rs(12000)},
                                                         {"victim_id": "V2", "total_paise": _rs(8000)}]},
                   "pro_rata": {"holds": seq, "shares": [{"victim_id": "V1", "total_paise": _rs(15000)},
                                                         {"victim_id": "V2", "total_paise": _rs(5000)}]}},
        "next_notices": [{"account_or_upi": c["m3"], "ceiling_paise": _rs(40000)}],
        "action_order": [c["m3"], c["m1"], c["m2"]],
        "planted": [{"id": "P1", "kind": "disputed_amount_differs", "file": f"trail_report/{c['ack1']}.xlsx",
                     "expect_check": "DISPUTED_VS_COMPUTED", "is_decoy": False},
                    {"id": "D1", "kind": "disputed_amount_of_mixed_money", "file": f"trail_report/{c['ack2']}.xlsx",
                     "expect_check": "DISPUTED_VS_COMPUTED", "is_decoy": True}, *planted],
        "fields": fields,
        "sop_illustration": None,
    }
    _write_case("C02", _meta("C02", "0103", "2026-12-05", [c["ack1"], c["ack2"]],
                             "UPI, NEFT and IMPS fraud with ATM cash-outs, two victims, FIR 0103/2026"), truth)


if __name__ == "__main__":
    c01()
    sop_ill1()
    sop_ill2()
    c02()
    for p in sorted([*CASES.rglob("*.*"), *TRUTH.glob("*.json")]):
        if p.is_file() and p.name != ".gitkeep":
            print(p.relative_to(HERE))
