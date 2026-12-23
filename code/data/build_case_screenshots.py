"""Builds case C01_SCREENS: case C01's own files plus the victims' phone screenshots, and its truth files.

    python data/build_case_screenshots.py          (from code/, after data/build_handmade_cases.py)

Synthetic data only. C01_SCREENS holds C01's statements and trail reports byte for byte, its own case_meta.json
(case id C01_SCREENS, its own FIR number and display name), and screenshots/ with:
  - one picture per victim payment in the trail (its UTR, amount, time and accounts from the case files), in a
    layout picked by a fixed seed (payment app receipt light or dark, bank SMS, Hindi SMS, a receipt forwarded on
    WhatsApp, a photo of a screen, a cropped receipt, a passbook list; NEFT gets a fund-transfer receipt or an
    NEFT SMS). Expected: each supports its payment;
  - one failed attempt (expected: REVERSED_OR_FAILED, no money moved);
  - one paid amount the trail does not show (expected: CLAIM_NOT_FOUND, ask for the statement);
  - one chat message naming the mule account or UPI ID (expected: kept as evidence, never a payment).
Truth: data/extra_reference/truth/C01_SCREENS.json (C01's answers + file kinds, screenshot fields and planted
checks) and data/extra_reference/truth/screens/C01_SCREENS.json (what each picture shows, in the OCR scorer's format:
`python data/ocr/ocr_eval.py --case C01_SCREENS`). The pipeline never reads either.

Taken from uv's build_case_screenshots.py (branch uv, commit 42d40d3: the payment list, the Drawer and its layouts)
and changed by the leader (19 Dec): the pictures go into their own case folder, so C01 and its tests stay free of
OCR; the case truth file gets the screenshot fields; a function for other cases' screenshots (new cases).
Pictures are drawn with data/ocr/synth/make_synth.py (Windows fonts; DejaVu where they are missing).
"""

import importlib.util
import json
import random
import shutil
import sys
from pathlib import Path

from PIL import ImageFont

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from sakshya_trail.contracts import CaseMeta, TruthFile  # noqa: E402

CASES = CODE / "data" / "extra_reference" / "cases"     # C01_SCREENS and C02 are kept here for reference
TRUTH = CODE / "data" / "extra_reference" / "truth"

_spec = importlib.util.spec_from_file_location("make_synth", CODE / "data" / "ocr" / "synth" / "make_synth.py")
ms = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ms)

_FALLBACK = {"segoeuib.ttf": "DejaVuSans-Bold.ttf"}


def _font(name, size):
    """Windows fonts when present (as make_synth expects), else DejaVu."""
    try:
        return ImageFont.truetype(ms.F + name, size)
    except OSError:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/" + _FALLBACK.get(name, "DejaVuSans.ttf"), size)


ms.font = _font
MON, inr, iso, ampm = ms.MON, ms._inr, ms._iso, ms._ampm


class P:
    """One payment as the case files record it (amount in paise, time as y, mo, d, h, mi)."""

    def __init__(self, who, utr, rupees, when, payer_acct, payee_acct, payee_name, mode="UPI", payee_bank=None,
                 payee_ifsc=None):
        self.who, self.utr, self.amt, self.when = who, utr, rupees * 100, when
        self.payer, self.payee, self.name, self.mode = payer_acct, payee_acct, payee_name, mode
        self.payee_bank, self.payee_ifsc = payee_bank, payee_ifsc


D14 = (2026, 11, 14)
C01_PICTURES = {
    "payments": [
        P("V1", "435100000001", 20000, (*D14, 10, 0), "999100000101", "999200000201", "SYNTHETIC HOLDER ONE",
          payee_bank="Axis Bank"),
        P("V2", "435100000005", 15000, (*D14, 11, 30), "999100000102", "999200000202", "SYNTHETIC HOLDER TWO",
          mode="NEFT", payee_bank="ICICI Bank"),
    ],
    "failed": P("V1", "435100000090", 5000, (*D14, 9, 52), "999100000101", "999200000201", "SYNTHETIC HOLDER ONE"),
    "extra": P("V2", "435100000077", 7500, (*D14, 12, 40), "999100000102", None, "SYNTHETIC HOLDER FOUR"),
    "mule": ("999200000201", "UTIB0000100", "SYNTHETIC HOLDER ONE", "Axis Bank"),
}


UPI_LAYOUTS = ["receipt", "receipt_dark", "debit_sms", "hindi_sms", "forwarded", "photo", "cropped", "history"]
NEFT_LAYOUTS = ["fund_transfer", "neft_sms"]


class Drawer:
    """Draws one case's pictures; g picks fonts, colours, wording and names, so a seed gives the same set."""

    def __init__(self, seed, case_id):
        self.g = random.Random(f"{seed}-{case_id}")
        self.case_id = case_id
        self.mule_name = self.g.choice(ms.NAMES)
        self.mule_vpa = self.vpa(self.mule_name)
        self.mule_bank = self.g.choice(ms.BANKS)[1]
        self.banks: dict[str, str] = {}

    def pick(self, xs):
        return self.g.choice(xs)

    def vpa(self, name):
        base = name.split()[-1 if "SYNTHETIC" in name else 0].lower()
        return f"{base}.{self.g.randint(1, 99)}@{self.pick(ms.HANDLES)}"

    def bank_of(self, acct):
        """Each victim keeps one made-up bank across their pictures."""
        return self.banks.setdefault(acct, self.pick(ms.BANKS)[1])

    def payee(self, p):
        """(name, UPI ID) the victim saw: the case's holder name when it has one, else the made-up mule name."""
        name = p.name or self.mule_name
        vpa = self.mule_vpa if p.payee and not p.name else self.vpa(name)
        return name, vpa

    def amount_text(self, amt):
        return "₹" + inr(amt, amt % 100 != 0)

    # ------------------------------------------------------------------ layouts (copied from make_synth's families)

    def receipt(self, p, file, *, status=("success", "Payment successful"), dark=False, degrade=None, top=True):
        y, mo, d, h, mi = p.when
        name, vpa = self.payee(p)
        a4 = p.payer[-4:]
        rows = [
            (self.pick(["To", "Paid to", "Sent to"]), vpa),
            (self.pick(["From", "Debited from"]), f"{self.bank_of(p.payer)} •••• {a4}"),
            (self.pick(["UPI transaction ID", "UPI Ref No", "UTR No"]), p.utr),
        ]
        if status[0] == "failed":
            rows.append(("Any amount debited will be refunded to your account within 5 working days.", None))
        im = ms.app(
            self.pick(["Payment details", "Transaction Details"]),
            self.amount_text(p.amt),
            status,
            rows,
            top_rows=[name.title()] if top else (),
            date=self.pick([f"{MON[mo - 1]} {d}, {y} • {ampm(h, mi)}", f"{d:02d} {MON[mo - 1]} {y}, {ampm(h, mi)}"]),
            dark=dark,
            fnt=self.pick(ms.FONTS),
            accent=self.pick(["#1A73E8", "#5F259F", "#00BAF2", "#22409A"]),
        )
        return ms.S(
            file,
            "payment_app",
            status[0],
            p.utr,
            p.amt,
            f"acct:{a4}",
            vpa,
            iso(y, mo, d, h, mi),
            im,
            degrade_as=degrade,
        )

    def cropped(self, p, file):
        y, mo, d, h, mi = p.when
        _, vpa = self.payee(p)
        a4 = p.payer[-4:]
        im = ms.app(
            "Transaction Details",
            self.amount_text(p.amt),
            ("success", "Transaction Successful"),
            [
                ("Paid to", vpa),
                ("Debited from", f"{self.bank_of(p.payer)} - XX{a4}"),
                ("Transaction ID", f"T{y % 100}{mo:02d}{d:02d}{self.g.randint(10**9, 10**10 - 1)}"),
                ("UTR No", p.utr),
                ("", ""),
                ("", ""),
                ("", ""),
            ],
            date=f"{d:02d} {MON[mo - 1]} {y}, {ampm(h, mi)}",
            fnt=self.pick(ms.FONTS),
            accent="#5F259F",
        )
        return ms.S(
            file,
            "payment_app",
            "success",
            p.utr,
            None,
            f"acct:{a4}",
            None,
            None,
            im,
            degrade_as="crop_bottom",
            note="amount, date and the Paid to row are cut off",
        )

    def debit_sms(self, p, file):
        y, mo, d, h, mi = p.when
        a4, code = p.payer[-4:], self.pick(ms.BANKS)[0]
        name, _ = self.payee(p)
        body = (
            f"Dear Customer, your A/c XX{a4} is debited by Rs.{inr(p.amt)} on {d:02d}-{MON[mo - 1]}-{y % 100:02d} "
            f"{h:02d}:{mi:02d} trf to {name} UPI Ref No {p.utr}. Not you? Call 1930. "
            f"Avl Bal Rs.{inr(self.g.randint(500, 90000) * 100)}"
        )
        im = ms.sms(body, f"AD-{code}SM", "Today " + ampm(h, mi), fnt=self.pick(ms.FONTS))
        return ms.S(file, "sms_alert", "success", p.utr, p.amt, f"acct:{a4}", None, iso(y, mo, d, h, mi), im)

    def hindi_sms(self, p, file):
        y, mo, d, h, mi = p.when
        a4 = p.payer[-4:]
        body = (
            f"प्रिय ग्राहक, आपके खाते XX{a4} से ₹{inr(p.amt)} डेबिट किए गए, {d:02d}-{mo:02d}-{y} {h:02d}:{mi:02d} "
            f"UPI संदर्भ संख्या {p.utr}. शेष राशि ₹{inr(self.g.randint(500, 90000) * 100)}"
        )
        im = ms.sms(body, "AD-" + self.pick(ms.BANKS)[0] + "IN", "आज " + ampm(h, mi), fnt="Nirmala.ttc")
        return ms.S(file, "sms_alert", "success", p.utr, p.amt, f"acct:{a4}", None, iso(y, mo, d, h, mi), im)

    def history(self, p, file, other):
        """The victim's passbook: this payment and one unrelated small one (its UTR is not in the trail)."""
        rows, truth = [], []
        name, _ = self.payee(p)
        for q, nm in ((other, self.pick(["FRESH MART", "CITY PHARMACY", "METRO RECHARGE"])), (p, name)):
            y, mo, d, h, mi = q.when
            if self.g.random() < 0.5:
                desc, shown = f"UPI/DR/{q.utr}/{nm}", f"-{inr(q.amt)}"
            else:
                desc, shown = f"Paid to {nm.title()} · UPI Ref {q.utr}", f"-₹{inr(q.amt, q.amt % 100 != 0)}"
            rows.append((f"{d:02d} {MON[mo - 1]} {y}", desc, shown))
            truth.append({"utr": q.utr, "amount_paise": q.amt})
        im = ms.history(
            self.pick(["Account Statement", "Transaction History", "Passbook"]), rows, fnt=self.pick(ms.FONTS)
        )
        return ms.S(file, "transaction_list", "success", None, None, None, None, None, im, rows=truth)

    def fund_transfer(self, p, file):
        y, mo, d, h, mi = p.when
        a4, b6 = p.payer[-4:], p.payee[-6:]
        ifsc = p.payee_ifsc or f"{self.pick(ms.BANKS)[0]}0{self.g.randint(0, 999999):06d}"
        im = ms.app(
            "Fund Transfer",
            "Rs " + inr(p.amt),
            ("success", f"{p.mode} Transfer Successful"),
            [
                ("Beneficiary", p.name or self.mule_name),
                ("Beneficiary A/c", f"XXXXXX{b6}"),
                ("IFSC", ifsc),
                ("From A/c", f"XXXXXXX{a4}"),
                ("UTR No", p.utr),
                ("Date", f"{d:02d}-{MON[mo - 1]}-{y} {h:02d}:{mi:02d}:00"),
            ],
            fnt=self.pick(ms.FONTS),
            accent="#22409A",
        )
        return ms.S(
            file,
            "payment_app",
            "success",
            p.utr,
            p.amt,
            f"acct:{a4}",
            f"acct:{b6}",
            iso(y, mo, d, h, mi),
            im,
            extras={"ifsc": ifsc},
        )

    def neft_sms(self, p, file):
        y, mo, d, h, mi = p.when
        a4, b4 = p.payer[-4:], p.payee[-4:]
        code = self.pick(ms.BANKS)[0]
        body = (
            f"Rs.{inr(p.amt)} debited from A/c XX{a4} on {d:02d}-{mo:02d}-{y % 100:02d} {h:02d}:{mi:02d} "
            f"to A/c XX{b4} by NEFT. Ref No {p.utr}. Not you? Call 1930. -{code}"
        )
        im = ms.sms(body, f"AD-{code}SMS", f"{d} {MON[mo - 1]} {y}, {h:02d}:{mi:02d}", fnt=self.pick(ms.FONTS))
        return ms.S(file, "sms_alert", "success", p.utr, p.amt, f"acct:{a4}", f"acct:{b4}", iso(y, mo, d, h, mi), im)

    def chat(self, mule, file, when):
        acct, ifsc, name, bank = mule
        ifsc = ifsc or f"{self.pick(ms.BANKS)[0]}0{self.g.randint(0, 999999):06d}"
        name, bank = name or self.mule_name, bank or self.mule_bank
        phone = "+91 9" + str(self.g.randint(10**8, 10**9 - 1))
        sender = self.pick(["Task Manager (WhatsApp)", "Task Group Admin", phone])
        if self.g.random() < 0.5:
            text = (
                f"Sir your task bonus is ready. Send the joining fee to this account only. Name: {name}  "
                f"Account No: {acct}  IFSC: {ifsc}  {bank}"
            )
            payee, extras = f"acct:{acct}", {"payee_account": acct, "ifsc": ifsc}
        else:
            text = f"Madam pay the release charge to UPI ID {self.mule_vpa} today and send the screenshot here."
            payee, extras = self.mule_vpa, {}
        im = ms.sms(
            text,
            sender,
            f"{when[2]} {MON[when[1] - 1]} {when[0]}, {when[3]:02d}:{when[4]:02d}",
            fnt=self.pick(ms.FONTS),
        )
        return ms.S(file, "chat_instruction", None, None, None, None, payee, None, im, extras=extras)


def pictures(data: dict, case_id: str, seed: int) -> list[dict]:
    dr = Drawer(seed, case_id)
    dr.banks.update(data.get("banks", {}))     # a victim's own bank, as the case files name it
    upi = UPI_LAYOUTS[:]
    dr.g.shuffle(upi)
    out = []
    for p in data["payments"]:
        layout = dr.pick(NEFT_LAYOUTS) if p.mode == "NEFT" else (upi.pop() if upi else dr.pick(UPI_LAYOUTS))
        stem = f"{p.who}_{layout}"
        if layout in ("receipt", "receipt_dark"):
            out.append(dr.receipt(p, stem + ".png", dark=layout == "receipt_dark"))
        elif layout in ("forwarded", "photo"):
            out.append(dr.receipt(p, stem + ".jpg", dark=dr.g.random() < 0.4,
                                  degrade="whatsapp" if layout == "forwarded" else "photo"))
        elif layout == "history":
            y, mo, d, h, mi = p.when
            other = P(p.who, f"{p.utr[:8]}00{dr.g.randint(50, 69)}", dr.g.randint(120, 950), (y, mo, d, 8, 15),
                      p.payer, None, None)
            out.append(dr.history(p, stem + ".png", other))
        else:
            out.append(getattr(dr, layout)(p, stem + ".png"))
    f, x = data.get("failed"), data.get("extra")       # a clean case has neither
    if f:
        out.append(dr.receipt(f, f"{f.who}_failed_attempt.png", status=("failed", "Payment failed"),
                              dark=dr.g.random() < 0.5))
    if x:
        out.append(dr.receipt(x, f"{x.who}_payment_not_in_trail.png", dark=dr.g.random() < 0.3))
    first = data["payments"][0].when
    out.append(dr.chat(data["mule"], "chat_instruction.png", (*first[:3], first[3] - 1 if first[3] else 0, 40)))
    for s in out:
        s["expected"] = ("REVERSED_OR_FAILED" if s["status"] == "failed"
                         else "CLAIM_NOT_FOUND" if s["file"].endswith("_not_in_trail.png")
                         else "evidence only" if s["kind"] == "chat_instruction"
                         else "rows marked for checking; list rows are not compared" if s["kind"] == "transaction_list"
                         else "supports its payment")
    return out


def write_pictures(case_id: str, data: dict, seed: int = 7, cases: Path | None = None,
                   truths: Path | None = None) -> list[dict]:
    """Draw the pictures into <case>/screenshots/ and the OCR truth into truth/screens/<case>.json."""
    cases, truths = cases or CASES, truths or TRUTH
    shots = cases / case_id / "screenshots"
    if shots.exists():
        shutil.rmtree(shots)
    shots.mkdir(parents=True)
    items = pictures(data, case_id, seed)
    for s in items:
        s.pop("_im").save(shots / s["file"], quality=90)
    (truths / "screens").mkdir(parents=True, exist_ok=True)
    how = (f"data/build_case_screenshots.py (seed {seed}): pictures of case {case_id}'s own payments; images in "
           f"{shots.relative_to(CODE).as_posix()}/")
    (truths / "screens" / f"{case_id}.json").write_text(
        json.dumps({"_how": how, "samples": items}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
        newline="\n")
    return items


def truth_parts(items: list[dict]) -> tuple[list, list, list]:
    """(file_kinds, fields, planted) for the case truth file, from what each picture shows."""
    kinds = [{"file": f"screenshots/{s['file']}", "kind": "screenshot"} for s in items]
    fields = [{"file": f"screenshots/{s['file']}", "utr": s["utr"], "amount_paise": s["amount_paise"],
               "payer": s["payer"], "payee": s["payee"], "ts": s["ts"]}
              for s in items if s["kind"] != "transaction_list"]
    planted = []
    for s in items:
        if s["expected"] in ("REVERSED_OR_FAILED", "CLAIM_NOT_FOUND"):
            planted.append({"id": f"S{len(planted) + 1}", "kind": "screenshot_" + s["expected"].lower(),
                            "file": f"screenshots/{s['file']}", "expect_check": s["expected"], "is_decoy": False})
    return kinds, fields, planted


def c01_screens(seed: int = 7) -> Path:
    folder, src = CASES / "C01_SCREENS", CASES / "C01"
    if folder.exists():
        shutil.rmtree(folder)
    for sub in ("statements", "trail_report"):
        shutil.copytree(src / sub, folder / sub)                  # byte for byte
    meta = json.loads((src / "case_meta.json").read_text(encoding="utf-8"))
    meta.update(case_id="C01_SCREENS", fir_no="0102",
                display_name="UPI fraud with victims' screenshots, Dehradun, FIR 0102/2026")
    CaseMeta.model_validate(meta)
    (folder / "case_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    items = write_pictures("C01_SCREENS", C01_PICTURES, seed)
    truth = json.loads((TRUTH / "C01.json").read_text(encoding="utf-8"))
    kinds, fields, planted = truth_parts(items)
    truth.update(case_id="C01_SCREENS", file_kinds=truth["file_kinds"] + kinds, fields=fields,
                 planted=truth["planted"] + planted)
    TruthFile.model_validate(truth)
    (TRUTH / "C01_SCREENS.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8", newline="\n")
    return folder


if __name__ == "__main__":
    args = sys.argv[1:]
    folder = c01_screens(int(args[args.index("--seed") + 1]) if "--seed" in args else 7)
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            print(p.relative_to(CODE))
