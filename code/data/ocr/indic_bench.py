"""Indic OCR bench (scratch, synthetic only): 12 languages x Latin/native digits x 6 variants, 4 readers each.

Usage: python bench.py OUTDIR [langs...]
Readers: P0 = PaddleOCR multilingual (today), P1 = PaddleOCR script model (if any),
         T1 = Tesseract eng+<lang> (today's order), T2 = Tesseract <lang>+eng.
Scores on the OCR text after converting every Unicode digit to 0-9 (the planned step 1).
"""
import io, json, os, random, re, sys, time, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # repo root (code/data/ocr/indic_bench.py)
# needs: models/ocr/official_models/<script models> and models/tessdata/<lang>.traineddata (see the research note)
sys.path.insert(0, str(ROOT / "code"))
os.environ["TESSDATA_PREFIX"] = str(ROOT / "models" / "tessdata")
from PIL import Image, ImageDraw, ImageFont, features  # noqa: E402
from sakshya_trail import ocr  # noqa: E402

assert features.check("raqm"), "Pillow without raqm draws Indic text wrongly"
F = "C:/Windows/Fonts/"
LANGS = {  # tess code, paddle script model, zero digit, fonts, line 1 (account/from/amount/debit), balance word
    "hi": ("hin", "devanagari_PP-OCRv5_mobile_rec", 0x966, ["Nirmala.ttc", "mangal.ttf", "kokila.ttf"],
           "प्रिय ग्राहक, आपके खाते XX{a4} से {cur}{amt} डेबिट किए गए", "शेष राशि {cur}{bal}", "UPI संदर्भ संख्या"),
    "mr": ("mar", "devanagari_PP-OCRv5_mobile_rec", 0x966, ["Nirmala.ttc", "mangal.ttf", "aparaj.ttf"],
           "तुमच्या खात्यातून XX{a4} {cur}{amt} डेबिट", "शिल्लक {cur}{bal}", "UPI Ref"),
    "gu": ("guj", None, 0xAE6, ["Nirmala.ttc", "shruti.ttf"], "ખાતામાંથી XX{a4} {cur}{amt} ડેબિટ", "બેલેન્સ {cur}{bal}", "UPI Ref"),
    "pa": ("pan", None, 0xA66, ["Nirmala.ttc", "raavi.ttf"], "ਖਾਤੇ XX{a4} ਵਿੱਚੋਂ {cur}{amt} ਡੈਬਿਟ", "ਬੈਲੇਂਸ {cur}{bal}", "UPI Ref"),
    "bn": ("ben", None, 0x9E6, ["Nirmala.ttc", "vrinda.ttf", "Shonar.ttf"],
           "অ্যাকাউন্ট XX{a4} থেকে {cur}{amt} ডেবিট", "ব্যালেন্স {cur}{bal}", "UPI Ref"),
    "as": ("asm", None, 0x9E6, ["Nirmala.ttc", "vrinda.ttf"], "একাউণ্ট XX{a4} ৰ পৰা {cur}{amt} ডেবিট", "বেলেঞ্চ {cur}{bal}", "UPI Ref"),
    "or": ("ori", None, 0xB66, ["Nirmala.ttc", "kalinga.ttf"], "ଖାତା XX{a4} ରୁ {cur}{amt} ଡେବିଟ୍", "ବାଲାନ୍ସ {cur}{bal}", "UPI Ref"),
    "ur": ("urd", "arabic_PP-OCRv5_mobile_rec", 0x6F0, ["segoeui.ttf", "arial.ttf"],
           "اکاؤنٹ XX{a4} سے {cur}{amt} ڈیبٹ", "بیلنس {cur}{bal}", "UPI Ref"),
    "ta": ("tam", "ta_PP-OCRv5_mobile_rec", 0xBE6, ["Nirmala.ttc", "latha.ttf", "vijaya.ttf"],
           "கணக்கு XX{a4} இலிருந்து {cur}{amt} டெபிட் செய்யப்பட்டது", "கணக்கு இருப்பு {cur}{bal}", "UPI Ref"),
    "te": ("tel", "te_PP-OCRv5_mobile_rec", 0xC66, ["Nirmala.ttc", "gautami.ttf", "Vani.ttf"],
           "ఖాతా XX{a4} నుండి {cur}{amt} డెబిట్ అయింది", "బ్యాలెన్స్ {cur}{bal}", "UPI Ref"),
    "kn": ("kan", "ka_PP-OCRv3_mobile_rec", 0xCE6, ["Nirmala.ttc", "tunga.ttf"],
           "ಖಾತೆ XX{a4} ಯಿಂದ {cur}{amt} ಡೆಬಿಟ್ ಮಾಡಲಾಗಿದೆ", "ಬ್ಯಾಲೆನ್ಸ್ {cur}{bal}", "UPI Ref"),
    "ml": ("mal", None, 0xD66, ["Nirmala.ttc", "kartika.ttf"],
           "അക്കൗണ്ട് XX{a4} ൽ നിന്ന് {cur}{amt} ഡെബിറ്റ് ചെയ്തു", "ബാലൻസ് {cur}{bal}", "UPI Ref"),
}


def inr(paise: int) -> str:
    r, p = divmod(paise, 100)
    s = str(r)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        s = head + "," + tail
    return f"{s}.{p:02d}"


def to_ascii_digits(s: str) -> str:
    return "".join(str(unicodedata.decimal(c)) if unicodedata.decimal(c, None) is not None else c for c in s)


def has_glyph(font, ch: str) -> bool:
    return font.getmask(ch).getbbox() is not None and font.getmask(ch).getbbox() != font.getmask("\uffff").getbbox()


def make(lang: str, digits: str, k: int, rnd: random.Random):
    tess, _, zero, fonts, l1, l3, reflabel = LANGS[lang]
    amt = rnd.randint(500, 300000) * 100 + rnd.choice([0, 0, 50])
    bal = rnd.randint(1000, 900000) * 100
    utr = str(rnd.randint(10**11, 10**12 - 1))
    a4 = f"{rnd.randint(0, 9999):04d}"
    phone = str(rnd.choice([6, 7, 8, 9])) + "".join(str(rnd.randint(0, 9)) for _ in range(9))
    d, mo, h, mi = rnd.randint(1, 28), rnd.randint(1, 12), rnd.randint(0, 23), rnd.randint(0, 59)
    when = f"{d:02d}-{mo:02d}-2026 {h:02d}:{mi:02d}"
    size = [26, 30, 34][k % 3]
    font = ImageFont.truetype(F + fonts[k % len(fonts)], size, layout_engine=ImageFont.Layout.RAQM)
    cur = "₹" if has_glyph(font, "₹") else "Rs."
    lines = [l1.format(a4=a4, amt=inr(amt), cur=cur), f"{when} {reflabel} {utr}", l3.format(bal=inr(bal), cur=cur),
             f"Mob {phone}"]
    if digits == "native":
        tr = {ord(str(i)): chr(zero + i) for i in range(10)}
        lines = [ln.translate(tr) for ln in lines]
    dark = k % 3 == 2
    bg, fg = ((18, 18, 18), (235, 235, 235)) if dark else ([(255, 255, 255), (240, 242, 245)][k % 2], (30, 30, 30))
    im = Image.new("RGB", (1000, 60 + len(lines) * int(size * 1.9)), bg)
    dr = ImageDraw.Draw(im)
    rtl = lang == "ur"
    for i, ln in enumerate(lines):
        y = 24 + i * int(size * 1.9)
        if rtl:
            w = dr.textlength(ln, font=font)
            dr.text((1000 - 24 - w, y), ln, font=font, fill=fg, direction="rtl" if i in (0, 2) else None)
        else:
            dr.text((24, y), ln, font=font, fill=fg)
    buf = io.BytesIO()
    if k % 2:  # forwarded-like: JPEG
        im.save(buf, "JPEG", quality=68)
    else:
        im.save(buf, "PNG")
    truth = dict(lang=lang, digits=digits, k=k, font=fonts[k % len(fonts)], size=size, dark=dark, cur=cur,
                 jpeg=bool(k % 2), amt=amt, bal=bal, utr=utr, a4=a4, phone=phone, when=when, text="\n".join(lines))
    return buf.getvalue(), truth


_paddle = {}


def paddle_reader(model: str):
    if model not in _paddle:
        _paddle[model] = ocr._new_paddle(
            text_detection_model_name=ocr.DET_MODEL, text_detection_model_dir=str(ocr.model_dir(ocr.DET_MODEL)),
            text_recognition_model_name=model, text_recognition_model_dir=str(ocr.model_dir(model)))

    def read(b):
        ocr._engine, ocr._paddle_broken = _paddle[model], None
        return ocr._paddle_read(b)
    return read


def tess_reader(langs: str):
    def read(b):
        ocr._tesseract_langs = lambda cmd: langs
        return ocr._tesseract_read(b)
    return read


def lev(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def letters(s: str) -> str:
    s = unicodedata.normalize("NFC", s).replace("\u200c", "").replace("\u200d", "")
    return "".join(c for c in s if not c.isspace() and unicodedata.decimal(c, None) is None and c not in ",.:-₹")


def score(t: dict, res) -> dict:
    raw = res.text
    norm = to_ascii_digits(unicodedata.normalize("NFC", raw))
    flat = re.sub(r"\s+", "", norm)
    amt_s, bal_s = inr(t["amt"]), inr(t["bal"])
    truths = [amt_s.replace(",", "").split(".")[0], bal_s.replace(",", "").split(".")[0], t["utr"], t["a4"], t["phone"],
              "2026"] + re.findall(r"\d+", t["when"])
    nums = re.findall(r"\d{4,}", re.sub(r"(?<=\d),(?=\d)", "", norm))
    invented = [n for n in nums if not any(n in x or x in n for x in truths if len(x) >= 4)]
    # rules, after digit conversion (planned step 1)
    from sakshya_trail.contracts import OcrResult, OcrWord
    words = [OcrWord(text=to_ascii_digits(w.text), bbox=w.bbox, conf=w.conf) for w in res.words]
    fields = ocr.analyse(OcrResult(text="\n".join(w.text for w in words), words=words))["fields"]
    a = (fields.get("amount_paise") or {}).get("value") if fields.get("amount_paise") else None
    rule_amt = "right" if a == t["amt"] else "BALANCE" if a == t["bal"] else ("none" if a is None else "WRONG")
    u = (fields.get("utr") or {}).get("value") if fields.get("utr") else None
    rule_utr = "right" if u == t["utr"] else ("none" if u is None else "WRONG")
    tl = letters(t["text"])
    return dict(amt=amt_s.replace(",", "") in flat.replace(",", ""), bal=bal_s.replace(",", "") in flat.replace(",", ""),
                utr=t["utr"] in flat, a4=("XX" + t["a4"]) in flat.upper() or t["a4"] in flat, phone=t["phone"] in flat,
                invented=len(invented), invented_ex=invented[:3], cer=round(lev(tl, letters(norm)) / max(1, len(tl)), 3),
                rule_amt=rule_amt, rule_utr=rule_utr, native_left=sum(1 for c in raw if unicodedata.decimal(c, None) is not None and not c.isascii()),
                text=raw[:300])


def main():
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    langs = sys.argv[2:] or list(LANGS)
    rows = []
    for lang in langs:
        tess, pmodel = LANGS[lang][0], LANGS[lang][1]
        readers = {"P0": paddle_reader(ocr.REC_MODEL), "T1": tess_reader(f"eng+{tess}"), "T2": tess_reader(f"{tess}+eng")}
        if pmodel:
            readers["P1"] = paddle_reader(pmodel)
        for digits in ("latin", "native"):
            rnd = random.Random(f"{lang}-{digits}-2312")
            for k in range(6):
                img, t = make(lang, digits, k, rnd)
                (out / f"{lang}_{digits}_{k}.{'jpg' if t['jpeg'] else 'png'}").write_bytes(img)
                for rname, rd in readers.items():
                    t0 = time.perf_counter()
                    try:
                        res = rd(img)
                        s = score(t, res)
                    except Exception as e:  # noqa: BLE001
                        s = dict(error=f"{type(e).__name__}: {e}"[:200])
                    rows.append(dict(lang=lang, digits=digits, k=k, reader=rname, sec=round(time.perf_counter() - t0, 2),
                                     truth={x: t[x] for x in ("amt", "bal", "utr", "a4", "phone", "font", "size", "dark", "jpeg", "cur")}, **s))
            print(lang, digits, "done", flush=True)
        (out / "bench.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
