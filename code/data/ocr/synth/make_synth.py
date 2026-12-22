"""Synthetic payment screenshots for testing the OCR rules (made-up names, numbers and banks' wording).

    .venv\\Scripts\\python.exe code\\data\\ocr\\synth\\make_synth.py                          # dev/ + heldout/
    .venv\\Scripts\\python.exe code\\data\\ocr\\synth\\make_synth.py --seed 2412 --out heldout2  # a random set

Every layout has two variants with different wording, fonts, colours and numbers:
  dev/      variant A: the rules may be tuned while looking at these
  heldout/  variant B: scored only at the end, never looked at while tuning (since tuned on: no longer unseen)
  --seed N  every value, label wording, font, theme and degradation drawn from N: a fresh unseen set
Formats follow public descriptions (UPI/IMPS RRN 12 digits; NEFT UTR 16 chars = bank code + N + YY + day of
year + sequence; RTGS UTR 22 chars = bank code + R + C/date + sequence) and the mock-up samples in ../samples.
"""

import io
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
F = "C:/Windows/Fonts/"
W, H = 720, 1440


def font(name, size):
    return ImageFont.truetype(F + name, size)


def wrap(text, fnt, width, d):
    words, lines, cur = text.split(" "), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=fnt) <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + [cur]


def status_bar(d, dark, clock="10:02"):
    c = "#E8EAED" if dark else "#202124"
    d.text((28, 18), clock, font=font("segoeui.ttf", 26), fill=c)
    d.text((W - 150, 18), "4G  ▮ 61%", font=font("segoeui.ttf", 24), fill=c)


def sms(body, sender, when, *, dark=False, fnt="segoeui.ttf", size=34, second=None):
    bg, bubble, fg, sub = (
        ("#121212", "#2B2B2B", "#E8EAED", "#9AA0A6") if dark else ("#FFFFFF", "#ECEFF1", "#202124", "#5F6368")
    )
    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)
    status_bar(d, dark)
    d.text((80, 90), "←   " + sender, font=font("segoeuib.ttf", 34), fill=fg)
    d.line((0, 160, W, 160), fill=sub, width=1)
    y = 210
    for msg, t in [(body, when)] + ([second] if second else []):
        d.text((W // 2, y), t, font=font("segoeui.ttf", 26), fill=sub, anchor="mm")
        y += 40
        f = font(fnt, size)
        lines = wrap(msg, f, W - 160, d)
        h = len(lines) * int(size * 1.35) + 40
        d.rounded_rectangle((30, y, W - 80, y + h), radius=30, fill=bubble)
        for i, ln in enumerate(lines):
            d.text((60, y + 20 + i * int(size * 1.35)), ln, font=f, fill=fg)
        y += h + 60
    return im


def app(
    title,
    amount,
    status,
    rows,
    *,
    dark=False,
    accent="#1A73E8",
    fnt="segoeui.ttf",
    top_rows=(),
    date=None,
    status_colour=None,
):
    bg, card, fg, sub = (
        ("#121212", "#1E1E1E", "#E8EAED", "#9AA0A6") if dark else ("#F4F6FB", "#FFFFFF", "#202124", "#5F6368")
    )
    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)
    status_bar(d, dark)
    d.rectangle((0, 60, W, 150), fill=accent)
    d.text((40, 85), "←   " + title, font=font("segoeuib.ttf", 34), fill="white")
    d.rounded_rectangle((30, 180, W - 30, H - 120), radius=24, fill=card)
    sc = status_colour or {"success": "#188038", "failed": "#D93025", "pending": "#E37400"}.get(status[0], fg)
    d.text((W // 2, 250), status[1], font=font("segoeuib.ttf", 34), fill=sc, anchor="mm")
    if amount:
        d.text((W // 2, 350), amount, font=font("segoeuib.ttf", 80), fill=fg, anchor="mm")
    y = 440
    for ln in top_rows:
        d.text((W // 2, y), ln, font=font(fnt, 30), fill=fg, anchor="mm")
        y += 46
    if date:
        d.text((W // 2, y + 6), date, font=font(fnt, 28), fill=sub, anchor="mm")
        y += 60
    d.line((60, y + 10, W - 60, y + 10), fill=sub, width=1)
    y += 40
    for label, value in rows:
        if value is None:  # free text line
            for ln in wrap(label, font(fnt, 26), W - 140, d):
                d.text((70, y), ln, font=font(fnt, 26), fill=sub)
                y += 38
            y += 14
            continue
        d.text((70, y), label, font=font(fnt, 26), fill=sub)
        d.text((W - 70, y), value, font=font(fnt, 28), fill=fg, anchor="ra")
        y += 62
    return im


def history(title, rows, *, dark=False, fnt="segoeui.ttf"):
    bg, fg, sub = ("#121212", "#E8EAED", "#9AA0A6") if dark else ("#FFFFFF", "#202124", "#5F6368")
    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)
    status_bar(d, dark)
    d.text((40, 90), "←   " + title, font=font("segoeuib.ttf", 34), fill=fg)
    y = 190
    for date, desc, amt in rows:
        d.text((40, y), date, font=font(fnt, 24), fill=sub)
        d.text((40, y + 36), desc, font=font(fnt, 24), fill=fg)
        d.text(
            (W - 40, y - 2),
            amt,
            font=font("segoeuib.ttf", 30),
            fill="#D93025" if amt.startswith("-") else "#188038",
            anchor="ra",
        )
        d.line((40, y + 92, W - 40, y + 92), fill="#DADCE0", width=1)
        y += 120
    return im


def degrade(im, kind):
    if kind == "whatsapp":  # forwarded: shrunk and heavily compressed
        im = im.resize((360, int(360 * im.height / im.width)), Image.BILINEAR)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=22)
        return Image.open(buf).convert("RGB")
    if kind == "photo":  # photo of a screen: slight tilt, blur
        im = im.rotate(3, expand=True, fillcolor="#808080").filter(ImageFilter.GaussianBlur(1.2))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=45)
        return Image.open(buf).convert("RGB")
    if kind == "crop_bottom":  # only the lower half shared
        return im.crop((0, im.height // 2 - 120, im.width, im.height))
    return im


def S(file, kind, status, utr, amount, payer, payee, ts, im, note="", extras=None, rows=None, degrade_as=None):
    return {
        "file": file,
        "kind": kind,
        "status": status,
        "utr": utr,
        "amount_paise": amount,
        "payer": payer,
        "payee": payee,
        "ts": ts,
        "note": note,
        "extras": extras or {},
        "rows": rows,
        "_im": degrade(im, degrade_as) if degrade_as else im,
    }


def build():
    dev, held = [], []
    # 1. credit SMS
    dev.append(
        S(
            "credit_sms_a.png",
            "sms_alert",
            "success",
            "435188822910",
            1500000,
            "vikas.m99@ybl",
            "acct:3321",
            "2026-12-17T00:00:00+05:30",
            sms(
                "Dear Customer, Rs.15,000.00 credited to your A/c XX3321 on 17-12-26 by UPI Ref No 435188822910 "
                "from vikas.m99@ybl. Avl Bal Rs 22,431.07 - Kotak Bank",
                "VM-KOTAKB",
                "Today 9:12 AM",
            ),
        )
    )
    held.append(
        S(
            "credit_sms_b.png",
            "sms_alert",
            "success",
            "435177001245",
            250000,
            "ramesh.k@oksbi",
            "acct:7710",
            "2026-12-16T21:05:44+05:30",
            sms(
                "ICICI Bank Acct XX7710 credited with INR 2,500.00 on 16/12/2026 21:05:44. UPI Ref no "
                "435177001245 from ramesh.k@oksbi. Avl bal INR 9,120.00",
                "JD-ICICIT",
                "Yesterday 9:05 PM",
                fnt="arial.ttf",
            ),
        )
    )
    # 2. failed / pending app payments
    dev.append(
        S(
            "failed_app_a.png",
            "payment_app",
            "failed",
            "435199004411",
            1200000,
            "acct:1188",
            "sunil.traders@ybl",
            "2026-12-15T20:14:00+05:30",
            app(
                "Transaction Details",
                "₹12,000",
                ("failed", "Payment Failed"),
                [
                    ("To", "sunil.traders@ybl"),
                    ("From", "Bank of Baroda - XX1188"),
                    ("UPI Ref No", "435199004411"),
                    ("If money was debited, it will be refunded to your account in 3-5 working days.", None),
                ],
                top_rows=["Sunil Traders"],
                date="15 Dec 2026, 08:14 PM",
            ),
        )
    )
    held.append(
        S(
            "pending_app_b.png",
            "payment_app",
            "pending",
            "435166220087",
            900000,
            "acct:6402",
            "meera.store@paytm",
            "2026-12-14T13:47:00+05:30",
            app(
                "Payment Status",
                "₹9,000",
                ("pending", "Payment Pending"),
                [
                    ("Paid to", "meera.store@paytm"),
                    ("Debited from", "Canara Bank XX6402"),
                    ("UTR", "435166220087"),
                    ("Your bank is yet to confirm this payment. Please check after 48 hours.", None),
                ],
                date="Dec 14, 2026 at 1:47 PM",
                fnt="verdana.ttf",
                accent="#5F259F",
            ),
        )
    )
    # 3. bank transfer receipts: NEFT (dev), RTGS (heldout), IMPS (dev)
    dev.append(
        S(
            "neft_receipt_a.png",
            "payment_app",
            "success",
            "SBINN26350123456",
            15000000,
            "acct:9081",
            "acct:4410",
            "2026-12-16T12:40:11+05:30",
            app(
                "Fund Transfer",
                "₹1,50,000.00",
                ("success", "Transfer Successful"),
                [
                    ("Transfer Mode", "NEFT"),
                    ("Beneficiary", "SURESH ENTERPRISES"),
                    ("Beneficiary A/c", "XXXXXXXX4410"),
                    ("IFSC", "HDFC0001234"),
                    ("From A/c", "XXXXXXX9081"),
                    ("UTR No", "SBINN26350123456"),
                    ("Date", "16-Dec-2026 12:40:11"),
                ],
                accent="#22409A",
            ),
            extras={"ifsc": "HDFC0001234"},
        )
    )
    held.append(
        S(
            "rtgs_receipt_b.png",
            "payment_app",
            "success",
            "HDFCR52026121600012345",
            60000000,
            "acct:2278",
            "acct:0093",
            "2026-12-16T11:02:00+05:30",
            app(
                "Transaction Receipt",
                "Rs 6,00,000.00",
                ("success", "RTGS Transfer Completed"),
                [
                    ("Debit Account", "XXXX2278"),
                    ("Payee Name", "NAVKAR IMPEX"),
                    ("Payee Account", "XXXXXX0093"),
                    ("Payee IFSC", "UTIB0000456"),
                    ("Transaction Reference", "HDFCR52026121600012345"),
                    ("Date & Time", "16/12/2026 11:02 AM"),
                ],
                fnt="tahoma.ttf",
                accent="#004C8F",
            ),
            extras={"ifsc": "UTIB0000456"},
        )
    )
    dev.append(
        S(
            "imps_sms_a.png",
            "sms_alert",
            "success",
            "435160012345",
            2500000,
            "acct:1234",
            None,
            "2026-12-16T18:21:00+05:30",
            sms(
                "IMPS: Rs 25,000.00 debited from A/c XX1234 on 16-Dec-26 18:21 to A/c XX5566 (IFSC PUNB0123400). "
                "IMPS Ref No 435160012345. Avl Bal Rs 4,210.55 - PNB",
                "AX-PNBSMS",
                "Today 6:21 PM",
            ),
            note="payee shown only as a masked account in an IMPS SMS: acct:5566",
            extras={"ifsc": "PUNB0123400"},
        )
    )
    dev[-1]["payee"] = "acct:5566"
    # 4. ATM withdrawal SMS
    dev.append(
        S(
            "atm_sms_a.png",
            "sms_alert",
            "success",
            "435212345678",
            1000000,
            "acct:4821",
            None,
            "2026-12-18T07:55:00+05:30",
            sms(
                "Rs.10,000.00 withdrawn at SBI ATM S1BW012345 from A/c XX4821 on 18Dec26 07:55. Txn Ref "
                "435212345678. Avl Bal Rs 2,103.40. Not you? Call 1800111109",
                "AD-SBIATM",
                "Today 7:55 AM",
            ),
        )
    )
    held.append(
        S(
            "atm_sms_b.png",
            "sms_alert",
            "success",
            "435200987611",
            2000000,
            "acct:7812",
            None,
            "2026-12-17T22:31:00+05:30",
            sms(
                "Your A/c xx7812 is debited by Rs 20,000.00 for cash withdrawal at ATM HDFC0045 on 17-DEC-2026 "
                "22:31. RRN 435200987611. Avl Bal: Rs 310.00",
                "VK-HDFCBK",
                "Yesterday 10:31 PM",
                fnt="calibri.ttf",
                size=36,
            ),
        )
    )
    # 5. dark mode
    dev.append(
        S(
            "dark_app_a.png",
            "payment_app",
            "success",
            "435230099881",
            750000,
            "acct:8810",
            "anil.v@okicici",
            "2026-12-18T09:30:00+05:30",
            app(
                "Payment details",
                "₹7,500",
                ("success", "Payment successful"),
                [("To", "anil.v@okicici"), ("From", "Axis Bank •••• 8810"), ("UPI transaction ID", "435230099881")],
                top_rows=["Anil Verma"],
                date="Dec 18, 2026 • 9:30 AM",
                dark=True,
                accent="#202124",
            ),
        )
    )
    held.append(
        S(
            "dark_app_b.png",
            "payment_app",
            "success",
            "435241100772",
            4200000,
            "acct:3005",
            "pooja.n@ybl",
            "2026-12-18T10:44:00+05:30",
            app(
                "Transaction Details",
                "₹42,000",
                ("success", "Transaction Successful"),
                [
                    ("Paid to", "pooja.n@ybl"),
                    ("Debited from", "SBI - XX3005"),
                    ("Transaction ID", "T2612181044221190"),
                    ("UTR No", "435241100772"),
                    ("Date & Time", "18 Dec 2026, 10:44 AM"),
                ],
                dark=True,
                accent="#2D1A47",
                fnt="verdana.ttf",
            ),
        )
    )
    # 6. forwarded on WhatsApp (shrunk + compressed)
    dev.append(
        S(
            "whatsapp_fwd_a.jpg",
            "payment_app",
            "success",
            "435255501234",
            3100000,
            "acct:6619",
            "dinesh.p@axl",
            "2026-12-17T16:05:00+05:30",
            app(
                "Payment details",
                "₹31,000",
                ("success", "Payment successful"),
                [("To", "dinesh.p@axl"), ("From", "HDFC Bank •••• 6619"), ("UPI transaction ID", "435255501234")],
                top_rows=["Dinesh P"],
                date="Dec 17, 2026 • 4:05 PM",
            ),
            degrade_as="whatsapp",
        )
    )
    held.append(
        S(
            "whatsapp_fwd_b.jpg",
            "sms_alert",
            "success",
            "435266612345",
            1875000,
            "acct:2210",
            None,
            "2026-12-17T14:12:09+05:30",
            sms(
                "Dear Customer, Your A/c No. XXXXXX2210 has been debited for Rs.18,750.00 on 17-Dec-2026 14:12:09 "
                "transfer via UPI to NIKHIL S (Ref No: 435266612345). Avl Bal: Rs.906.20",
                "AD-SBIALT",
                "Yesterday 2:12 PM",
            ),
            degrade_as="whatsapp",
        )
    )
    # 7. photo of a screen (tilted, blurred)
    dev.append(
        S(
            "photo_sms_a.jpg",
            "sms_alert",
            "success",
            "435277788990",
            560000,
            "acct:9048",
            None,
            "2026-12-18T11:04:00+05:30",
            sms(
                "Your Axis Bank Ac xx9048 debited for Rs 5,600.00 on 18/12/2026 11:04 via UPI/P2P to KARAN M. "
                "Ref: 435277788990. Avl Bal Rs 1,010.12",
                "AX-AXISBK",
                "Today 11:04 AM",
            ),
            degrade_as="photo",
        )
    )
    held.append(
        S(
            "photo_app_b.jpg",
            "payment_app",
            "success",
            "435288899001",
            1250000,
            "acct:5139",
            "tarun.g@paytm",
            "2026-12-18T12:20:00+05:30",
            app(
                "Paytm",
                "₹12,500",
                ("success", "Money Sent Successfully"),
                [
                    ("To", "tarun.g@paytm"),
                    ("From", "HDFC Bank - XX5139"),
                    ("UPI Ref No. / UTR", "435288899001"),
                    ("Paytm Txn ID", "PT261218122012345"),
                ],
                date="18 Dec 2026, 12:20 PM",
                accent="#00BAF2",
            ),
            degrade_as="photo",
        )
    )
    # 8. cropped: only the bottom half was shared (amount cut off)
    dev.append(
        S(
            "cropped_a.png",
            "payment_app",
            "success",
            "435290011223",
            None,
            "acct:4410",
            "zoya.k@okhdfcbank",
            None,
            app(
                "Payment details",
                "₹2,200",
                ("success", "Payment successful"),
                [
                    ("To", "zoya.k@okhdfcbank"),
                    ("From", "ICICI Bank •••• 4410"),
                    ("UPI transaction ID", "435290011223"),
                    ("Google Pay transaction ID", "CICAgOD12ab9"),
                    ("", ""),
                    ("", ""),
                    ("", ""),
                ],
                top_rows=["Zoya K"],
                date="Dec 18, 2026 • 1:15 PM",
            ),
            degrade_as="crop_bottom",
            note="amount and date are in the cut-off half",
        )
    )
    held.append(
        S(
            "cropped_b.png",
            "payment_app",
            "success",
            "435301122334",
            None,
            "acct:7744",
            None,
            None,
            app(
                "Transaction Details",
                "₹6,300",
                ("success", "Transaction Successful"),
                [
                    ("Paid to", "harsh.r@ibl"),
                    ("Debited from", "Kotak - XX7744"),
                    ("Transaction ID", "T2612181399001"),
                    ("UTR No", "435301122334"),
                    ("", ""),
                    ("", ""),
                    ("", ""),
                ],
                date="18 Dec 2026, 01:39 PM",
                accent="#5F259F",
            ),
            degrade_as="crop_bottom",
            note="amount, date and the Paid to row are cut off",
        )
    )
    # 9. transaction history lists (several payments in one screenshot)
    rows_a = [
        ("18 Dec 2026", "UPI/DR/435281902847/RAVI KUMAR", "-48,500.00"),
        ("17 Dec 2026", "UPI/CR/435188822910/VIKAS M", "+15,000.00"),
        ("16 Dec 2026", "IMPS/435160012345/SURESH", "-25,000.00"),
        ("15 Dec 2026", "UPI/DR/435199004411/SUNIL TRADERS", "-12,000.00"),
    ]
    dev.append(
        S(
            "history_a.png",
            "transaction_list",
            "success",
            None,
            None,
            None,
            None,
            None,
            history("Account Statement", rows_a),
            rows=[
                {
                    "utr": r[1].split("/")[2] if r[1].startswith("UPI") else r[1].split("/")[1],
                    "amount_paise": int(float(r[2][1:].replace(",", "")) * 100),
                }
                for r in rows_a
            ],
        )
    )
    rows_b = [
        ("Dec 18, 10:44 AM", "Paid to Pooja N · UPI Ref 435241100772", "-₹42,000"),
        ("Dec 18, 09:30 AM", "Paid to Anil Verma · UPI Ref 435230099881", "-₹7,500"),
        ("Dec 17, 04:05 PM", "Received from Dinesh P · UPI Ref 435255501234", "+₹31,000"),
    ]
    held.append(
        S(
            "history_b.png",
            "transaction_list",
            "success",
            None,
            None,
            None,
            None,
            None,
            history("Transaction History", rows_b, fnt="verdana.ttf"),
            rows=[{"utr": r[1][-12:], "amount_paise": int(r[2][2:].replace(",", "")) * 100} for r in rows_b],
        )
    )
    # 10. Hindi SMS (the multilingual model has no Devanagari: tests that the rules stay safe)
    dev.append(
        S(
            "hindi_sms_a.png",
            "sms_alert",
            "success",
            "435281900001",
            500000,
            "acct:4821",
            None,
            "2026-12-18T15:20:00+05:30",
            sms(
                "प्रिय ग्राहक, आपके खाते XX4821 से ₹5,000.00 डेबिट किए गए, 18-12-2026 15:20 UPI संदर्भ संख्या "
                "435281900001. शेष राशि ₹1,200.00 - SBI",
                "AD-SBIINB",
                "आज 3:20 PM",
                fnt="Nirmala.ttc",
            ),
            note="Hindi words; digits, ₹, XX4821 and the date are in Latin script",
        )
    )
    held.append(
        S(
            "hindi_sms_b.png",
            "sms_alert",
            "success",
            "435290000777",
            1100000,
            "acct:1188",
            None,
            "2026-12-17T10:10:00+05:30",
            sms(
                "आपके बैंक खाते XX1188 से रु 11,000.00 निकाले गए दिनांक 17/12/2026 10:10 संदर्भ 435290000777. "
                "उपलब्ध शेष रु 450.00 - BOB",
                "BZ-BOBTXN",
                "कल 10:10 AM",
                fnt="Nirmala.ttc",
            ),
        )
    )
    # 11. chat instructions (no payment in it)
    dev.append(
        S(
            "chat_upi_a.png",
            "chat_instruction",
            None,
            None,
            None,
            None,
            "kyc.update.help@axl",
            None,
            sms(
                "Sir your KYC is pending. Pay Rs 10 verification fee to UPI ID kyc.update.help@axl and send the "
                "screenshot here, account will be blocked today otherwise",
                "+91 91234 56780",
                "Today 4:02 PM",
            ),
            note="amount asked (Rs 10) is not a payment",
        )
    )
    held.append(
        S(
            "chat_bank_b.png",
            "chat_instruction",
            None,
            None,
            None,
            None,
            "acct:556677889900",
            None,
            sms(
                "Transfer the deposit to this account only. A/c No: 556677889900, IFSC: KKBK0000812, Name: "
                "SHREE GANESH TRADERS. Call me at 9812345670 after payment.",
                "Rahul (Investment)",
                "Today 2:15 PM",
                fnt="arial.ttf",
            ),
            extras={"payee_account": "556677889900", "ifsc": "KKBK0000812"},
        )
    )
    return dev, held


# ------------------------------------------------------------------ random sets (--seed N --out NAME)
# Same twelve layout families as above, but every value, label wording, font, theme and degradation is drawn
# from the seed, so a new seed gives a set the rules have never been tuned on. Truth follows the same
# conventions as dev/heldout: a field is filled only when it is shown; a name alone is no payee.

FONTS = ["segoeui.ttf", "arial.ttf", "verdana.ttf", "tahoma.ttf", "calibri.ttf"]
NAMES = ["PRAKASH JAIN", "NEHA SINGH", "IMRAN KHAN", "GEETA RAO", "MOHIT BANSAL", "LATA IYER", "ARJUN DAS"]
HANDLES = ["ybl", "okaxis", "oksbi", "okhdfcbank", "paytm", "ibl", "axl", "okicici"]
BANKS = [
    ("SBIN", "SBI"),
    ("HDFC", "HDFC Bank"),
    ("ICIC", "ICICI Bank"),
    ("UTIB", "Axis Bank"),
    ("PUNB", "PNB"),
    ("KKBK", "Kotak Bank"),
    ("BARB", "Bank of Baroda"),
    ("CNRB", "Canara Bank"),
]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _inr(paise, decimals=True):
    """Indian digit grouping: 1,50,000.00"""
    r, p = divmod(paise, 100)
    s = str(r)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        s = ",".join(([head] if head else []) + groups) + "," + tail
    return s + (f".{p:02d}" if decimals else "")


class R:
    def __init__(self, seed):
        self.r = random.Random(seed)

    def pick(self, xs):
        return self.r.choice(xs)

    def utr(self):
        return "6" + "".join(str(self.r.randint(0, 9)) for _ in range(11))

    def acct4(self):
        return f"{self.r.randint(1000, 9999)}"

    def amount(self, big=False):
        rupees = self.r.choice([1, 2, 5]) * 10 ** self.r.randint(3, 5) if big else self.r.randint(12, 980) * 100
        rupees += self.r.choice([0, 0, 0, 250, 499])
        return rupees * 100 + self.r.choice([0, 0, 50])

    def vpa(self, name=None):
        base = (name or self.pick(NAMES)).split()[0].lower()
        return f"{base}.{self.pick(['k', 'r', 's', 'v', 'm'])}{self.r.randint(1, 99)}@{self.pick(HANDLES)}"

    def when(self):
        """(datetime parts) somewhere in Dec 2026 up to the 18th."""
        return 2026, 12, self.r.randint(1, 18), self.r.randint(0, 23), self.r.randint(0, 59), self.r.randint(0, 59)


def _iso(y, mo, d, h=0, mi=0, s=0):
    return f"{y:04d}-{mo:02d}-{d:02d}T{h:02d}:{mi:02d}:{s:02d}+05:30"


def _ampm(h, mi):
    return f"{(h % 12) or 12}:{mi:02d} {'PM' if h >= 12 else 'AM'}"


def build_random(seed):
    g = R(seed)
    out = []
    # 1. credit SMS: payer = the sender's UPI ID, payee = the credited account
    y, mo, d, h, mi, s = g.when()
    a, amt, u, vp = g.acct4(), g.amount(), g.utr(), g.vpa()
    bank = g.pick(BANKS)
    if g.r.random() < 0.5:
        body = (
            f"Rs.{_inr(amt)} credited to your A/c XX{a} on {d:02d}-{mo:02d}-{y % 100:02d} by UPI Ref No {u} "
            f"from {vp}. Avl Bal Rs {_inr(g.amount())} - {bank[1]}"
        )
        ts = _iso(y, mo, d)
    else:
        body = (
            f"{bank[1]} Acct XX{a} credited with INR {_inr(amt)} on {d:02d}/{mo:02d}/{y} {h:02d}:{mi:02d}:{s:02d}. "
            f"UPI Ref no {u} from {vp}. Avl bal INR {_inr(g.amount())}"
        )
        ts = _iso(y, mo, d, h, mi, s)
    out.append(
        S(
            "credit_sms.png",
            "sms_alert",
            "success",
            u,
            amt,
            vp,
            f"acct:{a}",
            ts,
            sms(body, f"VM-{bank[0]}BK", "Today " + _ampm(h, mi), fnt=g.pick(FONTS)),
        )
    )
    # 2. debit SMS by UPI to a name only (no payee)
    y, mo, d, h, mi, s = g.when()
    a, amt, u = g.acct4(), g.amount(), g.utr()
    bank = g.pick(BANKS)
    body = (
        f"Dear Customer, your A/c XX{a} is debited by Rs.{_inr(amt)} on {d:02d}-{MON[mo - 1]}-{y % 100:02d} "
        f"{h:02d}:{mi:02d} trf to {g.pick(NAMES)} UPI Ref No {u}. Not you? Call 1930. Avl Bal Rs.{_inr(g.amount())}"
    )
    out.append(
        S(
            "debit_sms.png",
            "sms_alert",
            "success",
            u,
            amt,
            f"acct:{a}",
            None,
            _iso(y, mo, d, h, mi),
            sms(body, f"AD-{bank[0]}SM", "Today " + _ampm(h, mi), fnt=g.pick(FONTS)),
        )
    )
    # 3. app receipt with a random status and random label wording
    y, mo, d, h, mi, s = g.when()
    st = g.pick([("success", "Payment Successful"), ("failed", "Payment Failed"), ("pending", "Payment Processing")])
    a, amt, u, vp = g.acct4(), g.amount(), g.utr(), g.vpa()
    rows = [
        (g.pick(["To", "Paid to", "Sent to"]), vp),
        (g.pick(["From", "Debited from"]), f"{g.pick(BANKS)[1]} - XX{a}"),
        (g.pick(["UPI Ref No", "UTR No", "UPI transaction ID"]), u),
    ]
    if st[0] == "failed":
        rows.append(("Any amount debited will be refunded to your account within 5 working days.", None))
    out.append(
        S(
            "app_status.png",
            "payment_app",
            st[0],
            u,
            amt,
            f"acct:{a}",
            vp,
            _iso(y, mo, d, h, mi),
            app(
                "Transaction Details",
                "₹" + _inr(amt, False) if amt % 100 == 0 else "₹" + _inr(amt),
                st,
                rows,
                date=f"{d:02d} {MON[mo - 1]} {y}, {_ampm(h, mi)}",
                fnt=g.pick(FONTS),
                accent=g.pick(["#1A73E8", "#5F259F", "#00BAF2", "#22409A"]),
            ),
        )
    )
    # 4. NEFT or RTGS receipt: the UTR is the 16 / 22 character bank format
    y, mo, d, h, mi, s = g.when()
    code, bname = g.pick(BANKS)
    a, b, amt = g.acct4(), g.acct4(), g.amount(big=True) * 2
    doy = 334 + d
    if g.r.random() < 0.5:
        u, mode = f"{code}N{y % 100}{doy:03d}{g.r.randint(0, 999999):06d}", "NEFT"
    else:
        u, mode = f"{code}R5{y}{mo:02d}{d:02d}{g.r.randint(0, 99999999):08d}", "RTGS"
    ifsc = f"{g.pick(BANKS)[0]}0{g.r.randint(0, 999999):06d}"
    out.append(
        S(
            "bank_transfer.png",
            "payment_app",
            "success",
            u,
            amt,
            f"acct:{a}",
            f"acct:{b}",
            _iso(y, mo, d, h, mi, s),
            app(
                "Fund Transfer",
                "Rs " + _inr(amt),
                ("success", f"{mode} Transfer Successful"),
                [
                    ("Beneficiary", g.pick(NAMES)),
                    ("Beneficiary A/c", f"XXXXXX{b}"),
                    ("IFSC", ifsc),
                    ("From A/c", f"XXXXXXX{a}"),
                    ("UTR No", u),
                    ("Date", f"{d:02d}-{MON[mo - 1]}-{y} {h:02d}:{mi:02d}:{s:02d}"),
                ],
                fnt=g.pick(FONTS),
                accent="#22409A",
            ),
            extras={"ifsc": ifsc},
        )
    )
    # 5. IMPS SMS: account to account
    y, mo, d, h, mi, s = g.when()
    a, b, amt, u = g.acct4(), g.acct4(), g.amount(), g.utr()
    ifsc = f"{g.pick(BANKS)[0]}0{g.r.randint(0, 999999):06d}"
    body = (
        f"IMPS: Rs {_inr(amt)} debited from A/c XX{a} on {d:02d}-{MON[mo - 1]}-{y % 100:02d} {h:02d}:{mi:02d} "
        f"to A/c XX{b} (IFSC {ifsc}). IMPS Ref No {u}. Avl Bal Rs {_inr(g.amount())}"
    )
    out.append(
        S(
            "imps_sms.png",
            "sms_alert",
            "success",
            u,
            amt,
            f"acct:{a}",
            f"acct:{b}",
            _iso(y, mo, d, h, mi),
            sms(body, "AX-" + g.pick(BANKS)[0] + "SMS", "Today " + _ampm(h, mi), fnt=g.pick(FONTS)),
            extras={"ifsc": ifsc},
        )
    )
    # 6. ATM withdrawal SMS: no payee
    y, mo, d, h, mi, s = g.when()
    a, u, amt = g.acct4(), g.utr(), g.r.randint(1, 20) * 100000
    body = (
        f"Rs.{_inr(amt)} withdrawn at ATM {g.pick(BANKS)[0]}{g.r.randint(1000, 9999)} from A/c XX{a} on "
        f"{d:02d}{MON[mo - 1]}{y % 100:02d} {h:02d}:{mi:02d}. Txn Ref {u}. Avl Bal Rs {_inr(g.amount())}."
    )
    out.append(
        S(
            "atm_sms.png",
            "sms_alert",
            "success",
            u,
            amt,
            f"acct:{a}",
            None,
            _iso(y, mo, d, h, mi),
            sms(
                body,
                "AD-" + g.pick(BANKS)[0] + "ATM",
                "Today " + _ampm(h, mi),
                fnt=g.pick(FONTS),
                dark=g.r.random() < 0.5,
            ),
        )
    )
    # 7/8. a receipt forwarded on WhatsApp, and a photo of a screen
    for fname, how in (("forwarded.jpg", "whatsapp"), ("photo.jpg", "photo")):
        y, mo, d, h, mi, s = g.when()
        a, amt, u, nm = g.acct4(), g.amount(), g.utr(), g.pick(NAMES)
        vp = g.vpa(nm)
        out.append(
            S(
                fname,
                "payment_app",
                "success",
                u,
                amt,
                f"acct:{a}",
                vp,
                _iso(y, mo, d, h, mi),
                app(
                    "Payment details",
                    "₹" + _inr(amt, amt % 100 != 0),
                    ("success", "Payment successful"),
                    [("To", vp), ("From", f"{g.pick(BANKS)[1]} •••• {a}"), ("UPI transaction ID", u)],
                    top_rows=[nm.title()],
                    date=f"{MON[mo - 1]} {d}, {y} • {_ampm(h, mi)}",
                    dark=g.r.random() < 0.4,
                    fnt=g.pick(FONTS),
                ),
                degrade_as=how,
            )
        )
    # 9. cropped: only the lower half shared (amount, date and the payee row are cut off)
    y, mo, d, h, mi, s = g.when()
    a, u = g.acct4(), g.utr()
    out.append(
        S(
            "cropped.png",
            "payment_app",
            "success",
            u,
            None,
            f"acct:{a}",
            None,
            None,
            app(
                "Transaction Details",
                "₹" + _inr(g.amount(), False),
                ("success", "Transaction Successful"),
                [
                    ("Paid to", g.vpa()),
                    ("Debited from", f"{g.pick(BANKS)[1]} - XX{a}"),
                    ("Transaction ID", f"T{y % 100}{mo:02d}{d:02d}{g.r.randint(10**9, 10**10 - 1)}"),
                    ("UTR No", u),
                    ("", ""),
                    ("", ""),
                    ("", ""),
                ],
                date=f"{d:02d} {MON[mo - 1]} {y}, {_ampm(h, mi)}",
                fnt=g.pick(FONTS),
                accent="#5F259F",
            ),
            degrade_as="crop_bottom",
            note="amount, date and the Paid to row are cut off",
        )
    )
    # 10. history list
    hist, truth_rows = [], []
    for _ in range(g.r.randint(3, 4)):
        y, mo, d, h, mi, s = g.when()
        u, amt, nm, sign = g.utr(), g.amount(), g.pick(NAMES), g.pick(["-", "-", "+"])
        if g.r.random() < 0.5:
            desc = f"UPI/{'DR' if sign == '-' else 'CR'}/{u}/{nm}"
            shown = f"{sign}{_inr(amt)}"
        else:
            desc = f"{'Paid to' if sign == '-' else 'Received from'} {nm.title()} · UPI Ref {u}"
            shown = f"{sign}₹{_inr(amt, amt % 100 != 0)}"
        hist.append((f"{d:02d} {MON[mo - 1]} {y}", desc, shown))
        truth_rows.append({"utr": u, "amount_paise": amt})
    out.append(
        S(
            "history.png",
            "transaction_list",
            "success",
            None,
            None,
            None,
            None,
            None,
            history(g.pick(["Account Statement", "Transaction History", "Passbook"]), hist, fnt=g.pick(FONTS)),
            rows=truth_rows,
        )
    )
    # 11. Hindi SMS (digits, ₹, the mask and the date in Latin script)
    y, mo, d, h, mi, s = g.when()
    a, amt, u = g.acct4(), g.amount(), g.utr()
    body = (
        f"प्रिय ग्राहक, आपके खाते XX{a} से ₹{_inr(amt)} डेबिट किए गए, {d:02d}-{mo:02d}-{y} {h:02d}:{mi:02d} "
        f"UPI संदर्भ संख्या {u}. शेष राशि ₹{_inr(g.amount())}"
    )
    out.append(
        S(
            "hindi_sms.png",
            "sms_alert",
            "success",
            u,
            amt,
            f"acct:{a}",
            None,
            _iso(y, mo, d, h, mi),
            sms(body, "AD-" + g.pick(BANKS)[0] + "IN", "आज " + _ampm(h, mi), fnt="Nirmala.ttc"),
        )
    )
    # 12. chat instructions: a UPI ID or an account number, never a payment
    if g.r.random() < 0.5:
        vp = g.vpa()
        out.append(
            S(
                "chat.png",
                "chat_instruction",
                None,
                None,
                None,
                None,
                vp,
                None,
                sms(
                    f"Madam your parcel is held at customs. Pay Rs {g.r.randint(2, 9) * 100} clearance charge to "
                    f"UPI ID {vp} today and send the screenshot here.",
                    "+91 9" + str(g.r.randint(10**8, 10**9 - 1)),
                    "Today " + _ampm(*g.when()[3:5]),
                    fnt=g.pick(FONTS),
                ),
            )
        )
    else:
        full = str(g.r.randint(10**11, 10**12 - 1))
        ifsc = f"{g.pick(BANKS)[0]}0{g.r.randint(0, 999999):06d}"
        out.append(
            S(
                "chat.png",
                "chat_instruction",
                None,
                None,
                None,
                None,
                f"acct:{full}",
                None,
                sms(
                    f"Send the money to this account fast. A/c No: {full}, IFSC: {ifsc}, Name: {g.pick(NAMES)}.",
                    "Task Group Admin",
                    "Today " + _ampm(*g.when()[3:5]),
                    fnt=g.pick(FONTS),
                ),
                extras={"payee_account": full, "ifsc": ifsc},
            )
        )
    return out


def save(name, items, how):
    out = HERE / name
    out.mkdir(exist_ok=True)
    for s in items:
        s.pop("_im").save(out / s["file"], quality=90)
    (out / "truth.json").write_text(
        json.dumps({"_how": how, "samples": items}, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    print(name, len(items), "images")


def main():
    import sys

    args = sys.argv[1:]
    if "--seed" in args:
        seed = int(args[args.index("--seed") + 1])
        name = args[args.index("--out") + 1] if "--out" in args else f"seed{seed}"
        save(
            name,
            build_random(seed),
            f"make_synth.py --seed {seed}: random values on the twelve layout families; "
            "see ../../samples/truth.json for the fields",
        )
        return
    random.seed(7)
    dev, held = build()
    for name, items in (("dev", dev), ("heldout", held)):
        out = HERE / name
        out.mkdir(exist_ok=True)
        for s in items:
            s.pop("_im").save(out / s["file"], quality=90)
        (out / "truth.json").write_text(
            json.dumps(
                {
                    "_how": "see ../../samples/truth.json; plus status "
                    "(success|failed|pending|null) and rows for transaction lists",
                    "samples": items,
                },
                indent=1,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        print(name, len(items), "images")


if __name__ == "__main__":
    main()
