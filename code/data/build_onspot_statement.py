"""Made-up look-alikes of the on-spot bank statement the judges handed out on 23 Dec 2026, with answer keys.

The judges' file is a Bank of India "SWEEP FACILITY ACCOUNTS STATEMENTS" print: a 130-column text report poured into
an A4 Word page in Courier New Bold 6.3 pt, so every transaction wraps onto 2 or 3 printed lines:

    |03-04-2026|UPI/300070882142/CR/MOHAN /IPOS/7|      |               |              |       299.74|
    |         303.74 Cr|
                  771962668/Kdb

(date, the first 33 characters of the particulars, cheque no., debit normal / sweep out, credit normal; then the
balance with Cr or Dr; then the particulars again from character 33, 16 characters at most). Amounts are printed
without commas, balances in Indian grouping (2,01,967.24). The real file is 249 pages and 4,898 rows of one mule
account: a burst of small UPI credits over two days, paid out by IMPS, NEFT and RTGS, a payout that overdraws the
account (Dr balances), reversals, and interest lines. This script writes the same layout and the same kinds of rows
with values drawn from a seed: names, accounts, UTRs, phone-like handles and amounts are all made up. The real file
is never read here and never goes into the repo (it names a real person).

    python data/build_onspot_statement.py                       the two committed sets in data/onspot/
    python data/build_onspot_statement.py --rows 5000 --seed 9 --name big   a full-size one (not committed)

Each statement is <name>.pdf with <name>.truth.json: every row's date, full particulars, kind, debit or credit,
amount and balance in paise (a Dr balance is negative), the UTR or reference, and the other party as printed.
No library beyond the standard one: the PDF uses Courier-Bold, one of the PDF's own fonts, with 0.42 pt character
spacing so each character takes 4.2 pt as in the judges' file. Same seed, same bytes.
"""

from __future__ import annotations

import argparse
import json
import random
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent / "onspot"
SETS = (("onspot_small", 7, 160), ("onspot_medium", 11, 420))     # name, seed, rows: about 6 and 15 pages

# page geometry measured on the judges' file (pypdfium2 character boxes)
FONT_SIZE, CHAR_SPACE, PITCH = 6.3, 0.42, 4.2                    # 6.3 x 0.6 + 0.42 = 4.2 pt a character
LEFT, TOP, LINE, LINES = 72.63, 763.0, 7.85, 88                 # first baseline, line step, lines a page
WRAP = 107                                                       # printed characters a line before it wraps

FIRST = ("AMIT", "ANKIT", "ANIL", "ARJUN", "ASHA", "BABLU", "DEEPAK", "DINESH", "GAURAV", "GEETA", "HARISH", "IRFAN",
         "JAVED", "KAMAL", "KAVITA", "LALIT", "MANOJ", "MEENA", "MOHAN", "NAVEEN", "NEHA", "NITIN", "PANKAJ", "POOJA",
         "PRAMOD", "RAHUL", "RAJESH", "RAKESH", "RAVI", "REKHA", "ROHIT", "SACHIN", "SALMAN", "SANJAY", "SAPNA",
         "SHIVAM", "SONU", "SUNIL", "SURESH", "TARUN", "USHA", "VIKAS", "VINOD", "VIVEK", "YOGESH", "ZAHID")
TITLE = ("", "", "", "", "Mr ", "Mrs ", "Ms ")
BANKS = ("SBIN", "HDFC", "ICIC", "UTIB", "BKID", "CNRB", "BARB", "PUNB", "UBIN", "IDIB", "IOBA", "KKBK", "INDB", "YESB",
         "IPOS", "FINO", "JIOP", "PPIW", "AUBL", "CBIN", "DBSS")
NOTES = ("UPI", "UPI", "UPI", "Payment from Ph", "Sent using Payt", "Paid via app", "Hi", "ok", "fees", "task")
AMOUNTS = ((99, 10), (199, 10), (299, 14), (499, 22), (999, 15), (1999, 12), (2999, 7), (4999, 5), (9999, 5))
FIRMS = ("K R TRADERS", "S K FRUITS", "M B ENTERPRISES", "A ONE MOBILES", "SHREE GANESH STORE", "R J AGRO")
HELPLINE = "Bank of India Helpline No: 022-40919191, Email id of the Complaint Cell: Headoffice.GOD@bankofindia.co.in"
DASH = "-" * WRAP + "\n" + "-" * 23


def indian(paise: int) -> str:
    """2,01,967.24 (Indian grouping), as the balance column prints it."""
    rupees, p = divmod(abs(paise), 100)
    s = str(rupees)
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join([*groups, tail]) + f".{p:02d}"


def right(prefix: str, text: str) -> str:
    """text right-aligned so the printed line ends where the page wraps (as the summary's amounts do)."""
    return prefix + text.rjust(WRAP - len(prefix))


def plain(paise: int) -> str:
    return f"{paise // 100}.{paise % 100:02d}"


class Builder:
    def __init__(self, seed: int, rows: int):
        self.r = random.Random(seed)
        self.target = rows
        r = self.r
        self.acct = f"{r.randint(1, 9)}{r.randint(10**13, 10**14 - 1)}"
        self.cust = str(r.randint(10**8, 10**9 - 1))
        self.name = f"{r.choice(FIRST)} {r.choice(('KUMAR', 'SINGH', 'YADAV', 'VERMA', 'KHAN', 'SAINI'))}"
        self.branch = r.choice(("RAMPUR KHAS", "NAYAGAON", "BHAGWANPUR", "KISHANGARH", "SULTANPUR"))
        self.pin = str(r.randint(201000, 285000))
        self.opened = date(2026, r.randint(1, 3), r.randint(1, 25))
        self.burst = self.opened + timedelta(days=r.randint(20, 40))
        self.rows: list[dict] = []
        self.bal = 0
        self.used: set[str] = set()

    def utr(self, prefix: str = "") -> str:
        while True:
            u = prefix + "".join(self.r.choice("0123456789") for _ in range(12 - len(prefix)))
            if u not in self.used:
                self.used.add(u)
                return u

    def add(self, day: date, particulars: str, kind: str, paise: int, debit: bool, ref: str, party: dict | None = None):
        self.bal += -paise if debit else paise
        self.rows.append({"date": day.isoformat(), "particulars": particulars, "kind": kind,
                          "direction": "debit" if debit else "credit", "amount_paise": paise,
                          "balance_paise": self.bal, "ref": ref, "party": party or {}})

    def upi_credit(self, day: date, paise: int | None = None, note: str | None = None):
        r = self.r
        if paise is None:
            rupees = r.choices([a for a, _ in AMOUNTS], [w for _, w in AMOUNTS])[0]
            paise = (rupees + 1) * 100 if r.random() < 0.25 else rupees * 100 + r.randint(1, 99)   # 500.00, 499.94
        first = r.choice(FIRST)
        shown = (r.choice(TITLE) + (first if r.random() < 0.7 else first.title())).ljust(6)[:6]
        bank = r.choice(BANKS)
        handle = (f"{r.randint(6, 9)}{r.randint(10**8, 10**9 - 1)}" if r.random() < 0.6     # the bank prints 9
                  else f"{first.lower()}{r.choice(('', 'kumar', '.', '_'))}{r.randint(1, 999)}")[:9]  # characters
        tail = note or r.choice(NOTES)
        if tail == "UPI" and r.random() < 0.6:
            tail = "".join(r.choice("abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ0123456789") for _ in range(3))
        u = self.utr()
        self.add(day, f"UPI/{u}/CR/{shown}/{bank}/{handle}/{tail}", "upi", paise, False, u,
                 {"name": shown.strip(), "bank": bank, "handle": handle})

    def imps_debit(self, day: date, paise: int, remark: str):
        u = self.utr("6")
        self.add(day, f"IMPSUAIB/{u}/UAIB{remark}", "imps", paise, True, u)
        return u

    def neft_debit(self, day: date, paise: int):
        ref = f"BKID{self.utr('6')}"
        firm = self.r.choice(FIRMS)
        self.add(day, f"UNAWBNEFT/{ref}/KSBK/{firm}", "neft", paise, True, ref, {"name": firm, "bank": "KKBK"})

    def rtgs_debit(self, day: date, paise: int, n: int):
        ref = f"BKIDR1{day:%Y%m%d}{n:08d}"
        firm = self.r.choice(FIRMS)
        self.add(day, f"UNAWBRTGS/{ref}//KSBK/{firm}", "rtgs", paise, True, ref, {"name": firm, "bank": "KKBK"})

    def build(self) -> None:
        r = self.r
        for k in range(4):                                       # test pings of Rs 10-11 before the burst
            self.upi_credit(self.burst - timedelta(days=12 - 3 * k), paise=r.choice((1000, 1100)), note="UPI")
        self.imps_debit(self.burst, 1100, "Transfer to family")
        self.neft_debit(self.burst, 1000)
        self.imps_debit(self.burst, 1800, "1")
        fixed_tail = 9
        n = max(self.target - len(self.rows) - fixed_tail, 20)
        overdraw_at = int(n * r.uniform(0.55, 0.7))
        threshold = r.randint(25, 60) * 100_000
        imps_paid: list[tuple[str, int]] = []
        rtgs_n = r.randint(100, 900)
        for i in range(n):
            day = self.burst + timedelta(days=0 if i < n * 0.45 else 1)
            if i == overdraw_at:                                 # the payout that overdraws the account
                pay = self.bal + r.randint(15_000, 30_000) * 100
                if pay >= 200_000 * 100:
                    rtgs_n += r.randint(5, 400)
                    self.rtgs_debit(day, pay, rtgs_n)
                else:
                    self.neft_debit(day, pay)
            elif self.bal >= threshold and self.bal > 0:
                pay = (self.bal * r.randint(80, 97) // 100) // 100 * 100 + r.choice((0, 0, 6, 95))
                kind = r.choice(("imps", "imps", "neft", "rtgs") if pay >= 200_000 * 100 else ("imps", "imps", "neft"))
                if kind == "imps":
                    imps_paid.append((self.imps_debit(day, pay, str(r.randint(1, 30))), pay))
                elif kind == "neft":
                    self.neft_debit(day, pay)
                else:
                    rtgs_n += r.randint(5, 400)
                    self.rtgs_debit(day, pay, rtgs_n)
                threshold = r.randint(25, 60) * 100_000
            else:
                self.upi_credit(day)
        last = self.burst + timedelta(days=1)
        if imps_paid:                                            # an IMPS payout comes back (REV, A01IMPSREV)
            u, pay = imps_paid[0]
            t = datetime(last.year, last.month, last.day, r.randint(10, 17), r.randint(0, 59), r.randint(0, 59))
            self.add(last, f"REV/IMPSUAIB/{u}/{self.burst:%d-%m-%Y} {t:%H:%M:%S}", "imps_reversal", pay, False, u)
        u2 = self.utr("6")
        self.add(last, f"A01IMPSREV/{u2}/{self.burst:%d%m%y}", "imps_reversal", r.randint(20_000, 45_000) * 100,
                 False, u2)
        nxt = last + timedelta(days=1)
        for _ in range(2):
            self.upi_credit(nxt, paise=100, note=r.choice(("Sent using Payt", "Hi")))
        for _ in range(2):                                       # chargeback-style credits
            u3 = self.utr()
            self.add(nxt, f"E01UPI/{u3}/{last:%d%m%y}/TC", "upi_return", r.randint(9_000, 40_000), False, u3)
        self.upi_credit(nxt + timedelta(days=2), paise=100, note="UPI")
        q1_end = date(2026, 4, 30) if self.burst <= date(2026, 4, 30) else date(2026, 7, 31)
        q1_start = self.opened
        self.add(q1_end + timedelta(days=3), f"{self.acct}:SBInt.Pd:{q1_start:%d-%m-%Y} to {q1_end:%d-%m-%Y}",
                 "interest", r.randint(80, 200) * 100, False, "")
        q2_end = date(2026, 7, 31) if q1_end.month == 4 else date(2026, 10, 31)
        self.add(q2_end + timedelta(days=4), f"{self.acct}:SBInt.Pd:{q1_end + timedelta(days=1):%d-%m-%Y} to "
                 f"{q2_end:%d-%m-%Y}", "interest", r.randint(250, 600) * 100, False, "")
        self.report = q2_end + timedelta(days=r.randint(30, 70))

    # ------------------------------------------------------------------ printed lines
    def lines(self) -> list[list[str]]:
        """Pages of printed lines (page 1 is the summary; the rows flow over the next pages)."""
        rep = f"{self.report:%d-%m-%Y}"
        bal = f"{indian(self.bal)} {'Cr' if self.bal >= 0 else 'Dr'}"
        email = f"{self.name.split()[0].lower()}{self.r.randint(10, 999)}@exa"
        p1 = [" " * 59 + "BANK OF INDIA", " " * 59 + self.branch, " " * 59 + f"{self.branch}-{self.pin}",
              " " * 59 + f"Phone Number-0{self.r.randint(1100, 9999)} -{self.r.randint(200000, 299999)}",
              " " * 52 + "SWEEP FACILITY ACCOUNTS STATEMENTS", DASH,
              f"| Report Date:{rep}", "|", "|" + " " * 62 + f"Email Id:{email}", "|",
              f"| Customer Id : {self.cust}".ljust(62) + f"CKYC No:XXXXXXXXXX{self.r.randint(1000, 9999)}", "|",
              f"| MR {self.name},", "|", "| SYNTHETIC TEST DATA, MADE-UP ADDRESS,", "|",
              f"| {self.branch} TEST VILLAGE", "|", "|", "|", "|", "|", "| Telephone number - ,", "|", DASH, "", "", "",
              " " * 19 + f"Combined accounts statement for Customer ID {self.cust}  As On :{rep}",
              " " * 39 + f"I. OPERATIVE ACCOUNT    :   {self.acct}", DASH,
              "|         TYPE OF ACCOUNT                   |           ACCOUNT NUMBER              |",
              "BALANCE(Rs)                    |", DASH,
              right(f"|        Fisb (Smart Car                    |        {self.acct}                |", bal[:-3]),
              f"{bal[-2:]}                   |", DASH,
              right("|                                           |              TOTAL                    |", bal[:-3]),
              f"{bal[-2:]}                   |", DASH, "", "", "", "", "",
              " " * 39 + "II. TERM DEPOSIT", DASH,
              ("|      A/c Number      |  Open Date  |   Dep. Amt   | ROI |    Dep. Period    |    Mat. Amt   "
              "|   Mat Date"), "|       Balance       |", DASH, DASH,
              f"|Total Deposit Balance as on {rep}".ljust(88) + "Rs.", "0.00    |",
              f"|Operative A/c Balance as on {rep}".ljust(88) + "Rs.", f"{bal} |", DASH,
              "**   Maturity value may change due to TDS (wherever applicable) **",
              *[""] * 17, " " * 9 + f"Statement of operative account {self.acct}",
              " " * 9 + f"For the period {self.opened:%d-%m-%Y} to {rep}"]
        flow = [DASH, ("|   DATE   |             PARTICULARS         |CHQ-NO|           Debit              |"
                      "           Credit"), "| Available Bal.   |",
                "|" + " " * 51 + "-" * 55, "----                  |",
                "|" + " " * 51 + "|  Normal       |  Sweep Out   |  Normal     |  Sweep",
                "In  |                  |", DASH,
                "|B/F       |                                 |      |               |              |             |",
                "|          0.00 Cr |"]
        self.first_line = []                                     # each row's first line, counted in `flow` below
        flow = [ln for item in flow for ln in item.split("\n")]
        for row in self.rows:
            self.first_line.append(len(flow))
            s = row["particulars"]
            day = datetime.fromisoformat(row["date"]).strftime("%d-%m-%Y")
            amount = plain(row["amount_paise"])
            debit, credit = (amount, "") if row["direction"] == "debit" else ("", amount)
            flow.append(f"|{day}|{s[:33]:<33}|      |{debit:>15}|              |{credit:>13}|")
            b = row["balance_paise"]
            flow.append(f"|{indian(b) + (' Cr' if b >= 0 else ' Dr'):>18}|")
            if len(s) > 33:
                flow.append(" " * 14 + s[32:48])                 # the bank's print repeats character 33
        flow += [DASH,
                 " " * 19 + f"Summary of TDS/Interest on Term Deposit for Customer {self.cust}",
                 " " * 19 + f"TDS Details During The period {self.opened:%d-%m-%Y} To {rep}",
                 "|" + "-" * 78 + "|",
                 "|      A/c Number       |  Date of Payment  |  Interest Paid |   Tax Deducted  |",
                 "|                       |    / Credit       |    Credited    |                 |",
                 "|" + "-" * 78 + "|", "|" + "-" * 78 + "|",
                 "|    Total                                               0.00|          0.00   |",
                 "|" + "-" * 78 + "|", "",
                 ("*** Any discrepancy in this Statement of account should be notified to the Bank within a period of"
                 " 30 days"), "of receipt of this",
                 ("    statement. If no such complaint is made within the period stated above it will be treated "
                 "that the"), "entries / contents of",
                 "    thi statement are checked and found correct. ***",
                 " " * 25 + "MAKE USE OF RTGS/NEFT FOR REMITANCE", " " + HELPLINE,
                 " " * 15 + "**** Update your MOBILE NUMBER & EMAIL ID for getting SMS & EMAIL from BOI ****",
                 " " * 15 + "*" * 20 + " RELATIONSHIP BEYOND BANKING " + "*" * 20,
                 f"Printed On {rep} {self.r.randint(10, 17)}:{self.r.randint(10, 59)}:{self.r.randint(10, 59)}"]
        out = [ln for item in flow for ln in item.split("\n")]
        pages = [[ln for item in p1 for ln in item.split("\n")]]
        for i in range(0, len(out), LINES):
            pages.append(out[i:i + LINES])
        return pages


def pdf(pages: list[list[str]], title: str) -> bytes:
    """A4 text pages in Courier-Bold 6.3 pt with 0.42 pt character spacing, one line every LINE points."""
    objs: list[bytes] = []

    def add(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>")
    kids = []
    pages_id = len(objs) + 1 + 2 * len(pages)                   # written after every page and its content
    for lines in pages:
        ops = [f"BT /F1 {FONT_SIZE} Tf {CHAR_SPACE} Tc"]
        for i, ln in enumerate(lines):
            if not ln.strip():
                continue
            esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"1 0 0 1 {LEFT:.2f} {TOP - i * LINE:.2f} Tm ({esc}) Tj")
        ops.append("ET")
        data = zlib.compress("\n".join(ops).encode("cp1252"), 9)
        content = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream")
        kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 595.2 842] /Contents {content} 0 R "
                        f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()))
    assert add(f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()) \
        == pages_id
    cat = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    info = add(f"<< /Title ({title}) /Author (Sakshya-Trail synthetic test data) /Producer (build_onspot_statement.py)"
               " >>".encode())
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, cat, info,
                                                                                         xref)
    return bytes(out)


def make(name: str, seed: int, rows: int, out: Path = OUT) -> tuple[Path, dict]:
    b = Builder(seed, rows)
    b.build()
    pages = b.lines()
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.pdf"
    path.write_bytes(pdf(pages, f"Synthetic test statement {name} - made-up data, not a real account"))
    page_of = {i: 2 + first // LINES for i, first in enumerate(b.first_line)}   # the page a row starts on
    truth = {"_how": f"data/build_onspot_statement.py --seed {seed} --rows {rows}: a made-up look-alike of the judges' "
                     "on-spot Bank of India sweep-account statement (23 Dec 2026); every name, account, UTR and "
                     "amount is invented",
             "file": path.name, "pages": len(pages), "bank": "Bank of India", "layout": "boi_sweep_statement",
             "account": b.acct, "customer_id": b.cust, "holder": f"MR {b.name}",
             "period": [b.opened.isoformat(), b.report.isoformat()], "opening_balance_paise": 0,
             "closing_balance_paise": b.bal,
             "counts": {"rows": len(b.rows), "debits": sum(r["direction"] == "debit" for r in b.rows),
                        "credits": sum(r["direction"] == "credit" for r in b.rows),
                        "dr_balances": sum(r["balance_paise"] < 0 for r in b.rows),
                        "wrapped": sum(len(r["particulars"]) > 33 for r in b.rows)},
             "rows": [dict(r, n=i + 1, page=page_of[i]) for i, r in enumerate(b.rows)]}
    (out / f"{name}.truth.json").write_text(json.dumps(truth, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path, truth


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rows", type=int, help="about this many transaction rows (the judges' file has 4,898)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--name", default="onspot_custom")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    for name, seed, rows in ([(a.name, a.seed, a.rows)] if a.rows else SETS):
        path, t = make(name, seed, rows, a.out)
        print(f"{path}: {t['pages']} pages, {t['counts']}, closing {indian(t['closing_balance_paise'])}")


if __name__ == "__main__":
    main()
