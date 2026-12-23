"""Edited ("tampered") copies of the synthetic screenshots, with labels, to measure the signs-of-editing checks.

    .venv\\Scripts\\python.exe code\\data\\ocr\\synth\\make_tampered.py      # makes tampered/dev and tampered/unseen

    tampered/dev     from heldout2 (seed 2412): tune thresholds on this set only
    tampered/unseen  from heldout3 (seed 1912): score once

How: make_synth.build_random(seed) draws the heldout pictures again (they must come out identical to the files on
disk; the script stops if not) while every text call is recorded, so the font, size, colour and position of each
amount and UTR are known exactly: no OCR is needed. Each picture that shows an amount or a UTR gets three edits.
Each edit changes one value and keeps its length (so the rest of the line does not move):
  same_font   the value is covered with the background colour and typed again in the same font, size and colour
  other_font  the same, but typed in a visibly different serif font (Times, Courier or Georgia), sized to the
              same digit height (made smaller if it would not fit the old width)
  copy_paste  1-2 digit cells are copied from elsewhere in the same picture (same font and size) over the digits
Edits are made on the screenshot before make_synth's degradation, so forwarded.jpg and photo.jpg are "edited,
then forwarded on WhatsApp" and "edited, then photographed".

Neither heldout set has a dark-mode picture, so each set also has dark twins: the same seed drawn again with the
dark theme forced (same values, same layout), each with one edit. All pictures are synthetic.

Per picture: the clean copy (byte copy of the source; a dark twin is saved as make_synth saves), the same picture in
the other format (PNG <-> JPEG q90), and a WhatsApp-style copy (JPEG quality 70 at the picture's own size: WhatsApp
shrinks only pictures longer than about 1600 px and never enlarges one); per edit:
PNG, JPEG q90 and a WhatsApp-style copy.
truth.json: one entry per file, with the fields the picture now shows in the format of ../heldout2/truth.json, plus
edited, edit (field, old, new, method, box), format and recompressed. The boxes are in the file's own pixels.
"""

import io
import json
import random
import re
import shutil
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from math import ceil, cos, floor, radians, sin
from pathlib import Path

import make_synth as ms
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
SETS = (("dev", "heldout2", 2412), ("unseen", "heldout3", 1912))
METHODS = ("same_font", "other_font", "copy_paste")
# serif fonts: clearly unlike the sans-serif fonts make_synth draws with (Segoe UI, Arial, Verdana, Tahoma, Calibri)
ALT_FONTS = (("times.ttf", "timesbd.ttf"), ("cour.ttf", "courbd.ttf"), ("georgia.ttf", "georgiab.ttf"))
WA_MAX_SIDE, WA_QUALITY, JPEG_QUALITY = 1600, 70, 90
SHORT = {"amount_paise": "amount", "utr": "utr"}


@dataclass
class Rec:
    """One recorded ImageDraw.text call."""

    x: float
    y: float
    text: str
    path: str
    size: int
    fill: object
    anchor: str


@contextmanager
def recording(dark):
    """Record every text call per image and skip make_synth's degradation (applied later, after the edit)."""
    calls, kinds, keep = {}, {}, []
    real_text, real_degrade = ImageDraw.ImageDraw.text, ms.degrade
    real_layouts = {n: getattr(ms, n) for n in ("app", "sms", "history")}

    def text(self, xy, text, fill=None, font=None, anchor=None, *a, **k):
        keep.append(self._image)
        calls.setdefault(id(self._image), []).append(
            Rec(xy[0], xy[1], text, font.path, font.size, fill, anchor or "la")
        )
        return real_text(self, xy, text, fill, font, anchor, *a, **k)

    def degrade(im, kind):
        kinds[id(im)] = kind
        return im

    def forced(fn):
        def draw(*a, **k):
            k["dark"] = True
            return fn(*a, **k)

        return draw

    ImageDraw.ImageDraw.text, ms.degrade = text, degrade
    if dark:
        for n, fn in real_layouts.items():
            setattr(ms, n, forced(fn))
    try:
        yield calls, kinds
    finally:
        ImageDraw.ImageDraw.text, ms.degrade = real_text, real_degrade
        for n, fn in real_layouts.items():
            setattr(ms, n, fn)


def draw_set(seed, dark):
    """[(truth entry, picture before degradation, degradation kind, text records)] for one seed."""
    with recording(dark) as (calls, kinds):
        items = ms.build_random(seed)
        out = []
        for s in items:
            im = s.pop("_im")
            out.append((s, im, kinds.get(id(im)), calls[id(im)]))
    return out


def finish(im, kind):
    """make_synth's degradation (none, crop, WhatsApp forward or photo of the screen)."""
    return ms.degrade(im, kind) if kind else im


def jpeg_round(im):
    """What a JPEG quality 90 file of im holds once opened."""
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=JPEG_QUALITY)
    return Image.open(buf).convert("RGB")


# ------------------------------------------------------------------ geometry of the recorded text


class Line:
    """Where each character of a recorded text call sits (basic layout: advances add up)."""

    def __init__(self, rec):
        self.rec, self.f = rec, ImageFont.truetype(rec.path, rec.size)
        self.va = rec.anchor[1]
        # where the line starts, as Pillow places it (it snaps a centred or right-aligned line to a whole pixel)
        left_as_drawn = self.f.getbbox(rec.text, anchor=rec.anchor)[0]
        self.x0 = rec.x + left_as_drawn - self.f.getbbox(rec.text, anchor="l" + self.va)[0]
        self.base = rec.y + self.f.getbbox("0", anchor="l" + self.va)[3] - self.f.getbbox("0", anchor="ls")[3]

    def x(self, i):
        return self.x0 + self.f.getlength(self.rec.text[:i])

    def ink(self, i, j):
        """Ink box of characters i..j as drawn."""
        left, top, right, bottom = self.f.getbbox(self.rec.text[i:j], anchor="l" + self.va)
        return (self.x(i) + left, self.rec.y + top, self.x(i) + right, self.rec.y + bottom)

    def digit_cell(self, i):
        """Integer box of one digit: its advance across, the digits' ink height down."""
        _, top, _, bottom = self.f.getbbox("0123456789", anchor="ls")
        x0 = round(self.x(i))
        return (x0, floor(self.base + top) - 1, round(self.x(i + 1)), ceil(self.base + bottom) + 1)


def grow(box, pad, im=None):
    b = (floor(box[0]) - pad, floor(box[1]) - pad, ceil(box[2]) + pad, ceil(box[3]) + pad)
    if im is not None:
        b = (max(0, b[0]), max(0, b[1]), min(im.width, b[2]), min(im.height, b[3]))
    return b


def union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def background(im, box):
    """Most common colour in a 4 px ring around box: what a forger's colour picker would pick."""
    a = np.asarray(im.convert("RGB"))
    x0, y0, x1, y1 = grow(box, 4, im)
    ring = np.ones((y1 - y0, x1 - x0), bool)
    ring[4:-4, 4:-4] = False
    px = a[y0:y1, x0:x1][ring].reshape(-1, 3)
    vals, counts = np.unique(px, axis=0, return_counts=True)
    return tuple(int(v) for v in vals[counts.argmax()])


# ------------------------------------------------------------------ finding the value and choosing a new one


def find(recs, token, start=0):
    """(record index, char index) of the first place token is drawn as a whole value."""
    pat = re.compile(r"(?<![0-9A-Z,])" + re.escape(token) + r"(?![0-9]|[.,][0-9])")
    for i in range(start, len(recs)):
        m = pat.search(recs[i].text)
        if m:
            return i, m.start()
    return None


def amount_tokens(paise):
    return [ms._inr(paise)] + ([ms._inr(paise, False)] if paise % 100 == 0 else [])


def locate(item, recs, field, row):
    """(record index, start, token) of the field's value in the picture."""
    if row is not None:  # a transaction list: the row's UTR in its description, its amount in the next call
        ri, ci = find(recs, item["rows"][row]["utr"])
        if field == "utr":
            return ri, ci, item["rows"][row]["utr"]
        for tok in amount_tokens(item["rows"][row]["amount_paise"]):
            hit = find(recs, tok, ri + 1)
            if hit and hit[0] == ri + 1:
                return hit[0], hit[1], tok
        raise ValueError("row amount not found")
    if field == "utr":
        hit = find(recs, item["utr"])
        return hit[0], hit[1], item["utr"]
    for tok in amount_tokens(item["amount_paise"]):
        hit = find(recs, tok)
        if hit:
            return hit[0], hit[1], tok
    raise ValueError(f"amount not found in {item['file']}")


def paise(token):
    digits = int(re.sub(r"\D", "", token))
    return digits if "." in token else digits * 100


def utr_positions(tok):
    """Digit positions a forger would change in a UTR: the last 8 digits (keeps the bank code and date part)."""
    return [i for i, ch in enumerate(tok) if ch.isdigit()][-8:]


def plan_typed(field, tok, rng):
    """[(position, new digit)] for a typed edit: raise the leading amount digit, or change 2 UTR digits."""
    if field == "amount_paise":
        for i in [i for i, ch in enumerate(tok) if ch.isdigit()]:
            higher = [d for d in "123456789" if d > tok[i]]
            if higher:
                return [(i, rng.choice(higher))]
    positions = rng.sample(utr_positions(tok), 2)
    return [(i, rng.choice([d for d in "0123456789" if d != tok[i]])) for i in sorted(positions)]


def digit_pool(recs, ri, ci, tok):
    """Digits drawn in the same font and size as the value: (record, char index, digit, inside the value)."""
    r0 = recs[ri]
    pool = []
    for k, r in enumerate(recs):
        if (r.path, r.size) != (r0.path, r0.size):
            continue
        for c, ch in enumerate(r.text):
            if ch.isdigit():
                pool.append((k, c, ch, k == ri and ci <= c < ci + len(tok)))
    return pool


def plan_copy(field, tok, ci, ri, pool, rng):
    """[(position, digit, (record, char))]: digits copied from elsewhere, preferring cells outside the value."""

    def sources(digit, pos):
        got = [(k, c) for k, c, ch, inside in pool if ch == digit and not inside]
        return got or [(k, c) for k, c, ch, inside in pool if ch == digit and inside and c != ci + pos]

    have = sorted({ch for _, _, ch, _ in pool})
    if field == "amount_paise":
        for i in [i for i, ch in enumerate(tok) if ch.isdigit()]:
            higher = [d for d in have if d > tok[i] and d != "0" and sources(d, i)]
            if higher:
                d = rng.choice(higher)
                return [(i, d, rng.choice(sources(d, i)))]
        raise ValueError("no digit to copy")
    plan = []
    for i in sorted(rng.sample(utr_positions(tok), 2)):
        options = [d for d in have if d != tok[i] and sources(d, i)]
        d = rng.choice(options)
        plan.append((i, d, rng.choice(sources(d, i))))
    return plan


# ------------------------------------------------------------------ the three edits


def edit(base, recs, ri, ci, tok, field, method, rng):
    """(edited picture, new token, info): base is not changed."""
    im = base.copy()
    d = ImageDraw.Draw(im)
    line = Line(recs[ri])
    rec = line.rec
    if method in ("same_font", "other_font"):
        plan = plan_typed(field, tok, rng)
        new = list(tok)
        for i, digit in plan:
            new[i] = digit
        new = "".join(new)
        old_ink = line.ink(ci, ci + len(tok))
        old_box = (line.x(ci), old_ink[1], line.x(ci + len(tok)), old_ink[3])
        info = {}
        if method == "same_font":
            cover = grow(old_box, 1)
            d.rectangle(cover, fill=background(base, cover))
            d.text((line.x(ci), rec.y), new, font=line.f, fill=rec.fill, anchor="l" + line.va)
        else:
            bold = Path(rec.path).stem.lower().endswith(("b", "bd"))
            name = rng.choice(ALT_FONTS)[1 if bold else 0]

            def height(f):
                bb = f.getbbox("0123456789", anchor="ls")
                return bb[3] - bb[1]

            size = max(8, round(rec.size * height(line.f) / height(ImageFont.truetype(ms.F + name, rec.size))))
            width = old_box[2] - old_box[0]
            while size > 8 and ImageFont.truetype(ms.F + name, size).getlength(new) > width * 1.04:
                size -= 1
            fa = ImageFont.truetype(ms.F + name, size)
            w_new = fa.getlength(new)
            nx = {"l": old_box[0], "m": (old_box[0] + old_box[2] - w_new) / 2, "r": old_box[2] - w_new}[
                rec.anchor[0]
            ]
            left, top, right, bottom = fa.getbbox(new, anchor="ls")
            cover = grow(union(old_box, (nx + left, line.base + top, nx + right, line.base + bottom)), 1)
            d.rectangle(cover, fill=background(base, cover))
            d.text((nx, line.base), new, font=fa, fill=rec.fill, anchor="ls")
            info = {"font": name, "font_size": size, "original_font": Path(rec.path).name, "original_size": rec.size}
        return im, new, cover, info
    # copy_paste
    plan = plan_copy(field, tok, ci, ri, digit_pool(recs, ri, ci, tok), rng)
    new = list(tok)
    box, sources = None, []
    for i, digit, (sk, sc) in plan:
        dst = line.digit_cell(ci + i)
        src_line = Line(recs[sk])
        sx0, sy0, _, _ = src_line.digit_cell(sc)
        w, h = dst[2] - dst[0], dst[3] - dst[1]
        im.paste(base.crop((sx0, sy0, sx0 + w, sy0 + h)), (dst[0], dst[1]))
        new[i] = digit
        box = dst if box is None else union(box, dst)
        sources.append([sx0, sy0, sx0 + w, sy0 + h])
    return im, "".join(new), box, {"copied_from": sources}


# ------------------------------------------------------------------ boxes into the saved file's pixels


def map_box(box, kind, size, out_size):
    """box drawn on the W x H screenshot -> the same place after make_synth's degradation (out_size)."""
    w, h = size
    x0, y0, x1, y1 = box
    if kind == "crop_bottom":
        dy = h // 2 - 120
        return [x0, y0 - dy, x1, y1 - dy]
    if kind == "whatsapp":
        sx, sy = 360 / w, int(360 * h / w) / h
        return [floor(x0 * sx), floor(y0 * sy), ceil(x1 * sx), ceil(y1 * sy)]
    if kind == "photo":  # make_synth: rotate(3, expand=True) about the centre, then a 1.2 px blur
        a, (nw, nh) = radians(3), out_size
        pts = []
        for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
            dx, dy = x - w / 2, y - h / 2
            pts.append((cos(a) * dx + sin(a) * dy + nw / 2, -sin(a) * dx + cos(a) * dy + nh / 2))
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return [floor(min(xs)) - 3, floor(min(ys)) - 3, ceil(max(xs)) + 3, ceil(max(ys)) + 3]
    return list(box)


def whatsapp(im):
    """WhatsApp-style copy: JPEG quality 70; shrunk to 1600 px on the long side only if longer (never enlarged)."""
    im = im.convert("RGB")
    scale = WA_MAX_SIDE / max(im.size)
    if scale < 1:
        im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=WA_QUALITY)
    return buf.getvalue(), im.size


def scale_box(box, frm, to):
    sx, sy = to[0] / frm[0], to[1] / frm[1]
    return [floor(box[0] * sx), floor(box[1] * sy), ceil(box[2] * sx), ceil(box[3] * sy)]


# ------------------------------------------------------------------ one set


FIELDS = ("kind", "status", "utr", "amount_paise", "payer", "payee", "ts", "note", "extras", "rows")


def entry(file, item, source, dark, fmt, recompressed, edit_info=None):
    e = {"file": file, "source": source, "dark_twin": dark, "edited": edit_info is not None, "edit": edit_info,
         "format": fmt, "recompressed": recompressed,
         "recompress": f"JPEG q{WA_QUALITY}, own size (shrunk only above {WA_MAX_SIDE} px)" if recompressed else None}
    e.update({k: item[k] for k in FIELDS})
    return e


def fields_of(item):
    if item["rows"]:
        return ["amount_paise", "utr"]
    return [f for f in ("amount_paise", "utr") if item[f] is not None]


def make_set(name, source, seed):
    out = HERE / "tampered" / name
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.suffix in (".png", ".jpg") or old.name == "truth.json":
            old.unlink()
    src_dir = HERE / source
    truth, counts = [], {"edited": 0, "clean": 0, "recompressed": 0}

    def save(file, im_or_bytes, e):
        if isinstance(im_or_bytes, bytes):
            (out / file).write_bytes(im_or_bytes)
        elif file.endswith(".png"):
            im_or_bytes.save(out / file)
        else:
            im_or_bytes.convert("RGB").save(out / file, "JPEG", quality=JPEG_QUALITY)
        truth.append(e)
        counts["edited" if e["edited"] else "clean"] += 1
        counts["recompressed"] += e["recompressed"]

    for dark in (False, True):
        for n, (item, base, kind, recs) in enumerate(draw_set(seed, dark)):
            stem, ext = item["file"].rsplit(".", 1)
            stem += "_dark" if dark else ""
            src = f"{source}/{item['file']}" + (" (dark theme twin: same seed and values, dark=True)" if dark else "")
            if dark:
                item["note"] = (item["note"] + "; " if item["note"] else "") + "dark theme twin"
            other = "png" if ext == "jpg" else "jpg"
            clean = finish(base, kind)
            pixels = jpeg_round(clean) if ext == "jpg" else clean  # what the source file holds once opened
            if not dark:  # the redraw must be the file on disk, pixel for pixel
                disk = np.asarray(Image.open(src_dir / item["file"]).convert("RGB"))
                if disk.shape != np.asarray(pixels).shape or (disk != np.asarray(pixels)).any():
                    sys.exit(f"{source}/{item['file']} is not reproduced exactly (different fonts or Pillow?)")
                shutil.copyfile(src_dir / item["file"], out / f"{stem}__clean.{ext}")
                truth.append(entry(f"{stem}__clean.{ext}", item, src, dark, fmt(ext), False))
                counts["clean"] += 1
            else:
                save(f"{stem}__clean.{ext}", clean, entry(f"{stem}__clean.{ext}", item, src, dark, fmt(ext), False))
            save(f"{stem}__clean.{other}", pixels, entry(f"{stem}__clean.{other}", item, src, dark, fmt(other), False))
            save(f"{stem}__clean_wa.jpg", whatsapp(pixels)[0],
                 entry(f"{stem}__clean_wa.jpg", item, src, dark, "jpeg", True))

            fields = fields_of(item)
            if not fields:
                continue
            methods = [METHODS[n % 3]] if dark else METHODS
            for m, method in enumerate(methods):
                field = fields[(n + m + (1 if dark else 0)) % len(fields)]
                rng = random.Random(f"{name}|{item['file']}|{dark}|{method}|{field}")
                row = rng.randrange(len(item["rows"])) if item["rows"] else None
                ri, ci, tok = locate(item, recs, field, row)
                edited, new_tok, box, extra = edit(base, recs, ri, ci, tok, field, method, rng)
                final = finish(edited, kind)
                pixels = jpeg_round(final) if ext == "jpg" else final
                box = map_box(box, kind, base.size, final.size)
                if not (0 <= box[0] and box[2] <= final.width and 0 <= box[1] and box[3] <= final.height):
                    sys.exit(f"edit box {box} outside {item['file']} ({final.size})")
                shown = json.loads(json.dumps(item))
                old_val = paise(tok) if field == "amount_paise" else tok
                new_val = paise(new_tok) if field == "amount_paise" else new_tok
                if row is None:
                    assert shown[field] == old_val, (item["file"], shown[field], old_val)
                    shown[field] = new_val
                else:
                    assert shown["rows"][row][field] == old_val
                    shown["rows"][row][field] = new_val
                if "copied_from" in extra:
                    extra["copied_from"] = [map_box(b, kind, base.size, final.size) for b in extra["copied_from"]]
                info = {"field": field, "row": row, "old": old_val, "new": new_val, "old_text": tok,
                        "new_text": new_tok, "method": method, "box": box, **extra}
                tag = f"{stem}__{SHORT[field]}_{method}"
                for e in ("png", "jpg"):  # .jpg: one JPEG q90 save of the edit, like make_synth's own .jpg files
                    im_e = final if e == "jpg" else pixels
                    save(f"{tag}.{e}", im_e, entry(f"{tag}.{e}", shown, src, dark, fmt(e), False, info))
                data, wa_size = whatsapp(pixels)
                wa_info = dict(info, box=scale_box(box, final.size, wa_size))
                if "copied_from" in info:
                    wa_info["copied_from"] = [scale_box(b, final.size, wa_size) for b in info["copied_from"]]
                save(f"{tag}_wa.jpg", data, entry(f"{tag}_wa.jpg", shown, src, dark, "jpeg", True, wa_info))
    how = (
        f"make_tampered.py from {source} (make_synth.py --seed {seed}): clean copies and copies with ONE value "
        "edited (amount or UTR), see the module docstring. Per file: edited true/false; edit = field, row (for a "
        "transaction list), old and new value, old_text/new_text as drawn, method (same_font | other_font | "
        "copy_paste) and box [x0, y0, x1, y1] = the edited area in this file's pixels (other_font also gives the "
        "font; copy_paste gives copied_from, the boxes the digits were taken from); format png | jpeg; recompressed "
        f"= a WhatsApp-style copy (JPEG q{WA_QUALITY}, own size, never enlarged); dark_twin = drawn again with the "
        "dark theme (the source sets have no dark-mode picture). The other fields are what the picture now shows, "
        "same format as ../../heldout2/truth.json. forwarded and photo pictures were edited before make_synth's "
        "WhatsApp and photo degradation."
    )
    (out / "truth.json").write_text(
        json.dumps({"_how": how, "counts": counts, "samples": truth}, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    print(f"tampered/{name}: {len(truth)} files, {counts}")


def fmt(ext):
    return "png" if ext == "png" else "jpeg"


def main():
    for name, source, seed in SETS:
        make_set(name, source, seed)


if __name__ == "__main__":
    main()
