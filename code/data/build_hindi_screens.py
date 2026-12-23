"""Two Hindi screenshots for case 1_simple, drawn from its own payments (synthetic, no real person's data).

- V1_receipt_hindi.png: the V1 payment (Rs 45,000, UTR 634310120501) as a payment-app receipt in Hindi, with 0-9
  digits (what a phone set to Hindi shows: CLDR's default for hi is Latin digits).
- V2_sms_hindi.png: the V2 payment (Rs 30,000, NEFT UTR HDFCN26343000502) as the victim's bank debit SMS in Hindi,
  written with Devanagari digits (०-९), to test the digit conversion. It also has a balance (शेष राशि), which must
  never be read as the amount.

Called by build_test_sets.set1_clean; run on its own to redraw the two pictures:
    python data/build_hindi_screens.py
Words are from context/research/2026-12-23_indic-payment-words-north.md (bank or app evidence).
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run as a script from anywhere
from data.build_demo_cases import D  # noqa: E402

W, H = 720, 1440
NIRMALA = "C:/Windows/Fonts/Nirmala.ttc"  # Nirmala UI: Devanagari and Latin in one font (index 0 regular, 1 bold)
DEVANAGARI_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")
FILES = ["V1_receipt_hindi.png", "V2_sms_hindi.png"]

# What each picture shows (the screens truth entry; same payments as V1_receipt.png and V2_fund_transfer.png)
TRUTH = {
    "V1_receipt_hindi.png": {"kind": "payment_app", "status": "success", "utr": D["utr1"], "amount_paise": 4500000,
                             "payer": "acct:0501", "payee": "eleven.99@okicici", "ts": "2026-12-09T10:12:00+05:30",
                             "note": "Hindi payment-app receipt of V1, digits 0-9", "extras": {}, "rows": None,
                             "expected": "supports its payment"},
    "V2_sms_hindi.png": {"kind": "sms_alert", "status": "success", "utr": D["utr2"], "amount_paise": 3000000,
                         "payer": "acct:0502", "payee": "acct:000601", "ts": "2026-12-09T10:41:00+05:30",
                         "note": "Hindi bank debit SMS of V2 in Devanagari digits, with a balance that is not the "
                                 "amount; every value from converted digits is flagged for the officer",
                         "extras": {"ifsc": "BARB0RISHIK"}, "rows": None, "expected": "supports its payment"},
}


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(NIRMALA, size, index=1 if bold else 0, layout_engine=ImageFont.Layout.RAQM)


def _wrap(d: ImageDraw.ImageDraw, text: str, f, width: int) -> list[str]:
    lines, cur = [], ""
    for w in text.split(" "):
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + [cur]


def _arrow(d: ImageDraw.ImageDraw, xy: tuple[int, int], fill: str) -> None:
    """The back arrow: Nirmala UI has no "←", Segoe UI has."""
    d.text(xy, "←", font=ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 34), fill=fill)


def _status_bar(d: ImageDraw.ImageDraw, clock: str) -> None:
    d.text((28, 18), clock, font=_font(26), fill="#202124")
    d.text((W - 150, 18), "4G  61%", font=_font(24), fill="#202124")


def v1_receipt_hindi() -> Image.Image:
    im = Image.new("RGB", (W, H), "#F4F6FB")
    d = ImageDraw.Draw(im)
    _status_bar(d, "10:13")
    d.rectangle((0, 60, W, 150), fill="#00B9F1")
    _arrow(d, (40, 85), "white")
    d.text((96, 82), "भुगतान का विवरण", font=_font(34, True), fill="white")
    d.rounded_rectangle((30, 180, W - 30, H - 120), radius=24, fill="white")
    d.text((W // 2, 250), "भुगतान सफल", font=_font(36, True), fill="#188038", anchor="mm")
    d.text((W // 2, 355), "₹45,000", font=_font(84, True), fill="#202124", anchor="mm")
    d.text((W // 2, 440), "Synthetic Holder Eleven", font=_font(30), fill="#202124", anchor="mm")
    d.text((W // 2, 492), "9 दिसंबर 2026 • 10:12 am", font=_font(28), fill="#5F6368", anchor="mm")
    d.line((60, 556, W - 60, 556), fill="#5F6368", width=1)
    y = 590
    for label, value in (("प्राप्तकर्ता", "eleven.99@okicici"), ("खाते से", "SBI •••• 0501"),
                         ("UPI संदर्भ संख्या", D["utr1"])):
        d.text((70, y), label, font=_font(27), fill="#5F6368")
        d.text((W - 70, y), value, font=_font(29), fill="#202124", anchor="ra")
        y += 64
    return im


def v2_sms_hindi() -> Image.Image:
    body = (f"प्रिय ग्राहक, आपके खाते XX0502 से ₹30,000.00 डेबिट किए गए। NEFT UTR {D['utr2']}, "
            "लाभार्थी खाता XX000601 (IFSC BARB0RISHIK), 09-12-2026 10:41. शेष राशि ₹84,210.00. "
            "यदि यह लेनदेन आपने नहीं किया है, तो तुरंत बैंक को सूचित करें।")
    # every digit in Devanagari, except the IFSC (a bank code, written as the bank gives it)
    body = body.translate(DEVANAGARI_DIGITS).replace("BARB०RISHIK", "BARB0RISHIK")
    im = Image.new("RGB", (W, H), "#FFFFFF")
    d = ImageDraw.Draw(im)
    _status_bar(d, "१०:४२")
    _arrow(d, (80, 92), "#202124")
    d.text((130, 90), "AD-HDFCBK", font=_font(34, True), fill="#202124")
    d.line((0, 160, W, 160), fill="#5F6368", width=1)
    d.text((W // 2, 230), "आज १०:४१ am", font=_font(26), fill="#5F6368", anchor="mm")
    f, size = _font(32), 32
    lines = _wrap(d, body, f, W - 160)
    top = 270
    d.rounded_rectangle((30, top, W - 80, top + len(lines) * int(size * 1.5) + 40), radius=30, fill="#ECEFF1")
    for i, ln in enumerate(lines):
        d.text((60, top + 20 + i * int(size * 1.5)), ln, font=f, fill="#202124")
    return im


def draw(folder: Path) -> dict[str, str]:
    """Write both pictures into folder (a case's screenshots/). Returns {file: how it was made}."""
    if not features.check("raqm"):
        raise RuntimeError("Pillow without raqm draws Hindi letters wrongly; install a Pillow wheel with raqm")
    folder.mkdir(parents=True, exist_ok=True)
    v1_receipt_hindi().save(folder / FILES[0])
    v2_sms_hindi().save(folder / FILES[1])
    return {FILES[0]: "drawn by data/build_hindi_screens.py: V1 as a Hindi payment-app receipt (digits 0-9)",
            FILES[1]: "drawn by data/build_hindi_screens.py: V2 as a Hindi bank debit SMS (Devanagari digits)"}


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "cases" / "1_simple" / "screenshots"
    for name, how in draw(out).items():
        print(out / name, "-", how)
