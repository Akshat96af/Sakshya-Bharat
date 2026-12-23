"""Signs that a screenshot was edited or made by AI: reasons for the officer to look closer, never a verdict.

    signs(data, words, fields=None) -> list[Sign]   every sign found; each has its layer, a plain reason, a strength
                                                    ("strong" | "weak") and, when it is about one place, a box
    ela_picture(data) -> PIL.Image                  L3c: an error level picture for the officer to look at

In the app (WP2, CONTRACTS v2.4): claims.read_screenshot() calls signs() on every picture it reads, keeps them in the
reading's extras ("edit_signs") and raises one PICTURE_EDIT_SIGNS check (always warn) per picture with signs, listing
each reason with its box; the website draws the boxes and shows ela_picture() on "Compare (ELA)". This module never
changes a payment, never removes one and never blocks a case: money is decided only from bank rows.

L1, the main defence, is already built in claims.py: every screenshot is a claim checked against the bank's own rows
(CLAIM_MISMATCH: the same UTR with another amount; CLAIM_NOT_FOUND). A pixel edit cannot change the bank statement.
The layers here only add reasons, cheapest first:

  L3a metadata     a C2PA Content Credentials manifest saying the picture was made by AI (strong, the generator
                   named); EXIF Software, PNG text or XMP naming a photo editor (weak); a PNG holding JPEG compression
                   traces (weak). NO METADATA IS NEUTRAL, NEVER A SIGN: most screenshots carry none, and any re-save
                   (WhatsApp, a plain JPEG save) strips it, C2PA included.
  L2  consistency  from the OCR lines: status-bar clock earlier than a payment shown as "today"; a weekday that does
                   not fit its date; amount in words vs figures; UTR shape vs the rail named (UPI/IMPS 12 digits, NEFT
                   16, RTGS 22); SMS "Avl bal" arithmetic between two messages of one account. Each rule fires only
                   when its lines were read with good confidence and every reading is unambiguous.
  L3b pixels       around the OCR boxes of the amount and UTR only, weak, with the box: background colour or noise
                   inside the box against strips left and right on its own line and just above and below it (noise
                   measured away from the letters, so JPEG ringing does not count); the value's digits against each
                   other (one height, one straight line: catches mixed fonts) and against the capitals and digits of
                   the text of the same style (its own line after any "Label:", and the values in its column) for
                   height, and against the other words of its own line for stroke width. A bold label beside a
                   regular value is a normal design, so labels are never the reference.
  L3c ELA          ela_picture(): a picture for the officer only, never a score and never a sign. It says little on
                   a native PNG, and its reliability is disputed.

Not used on purpose: TruFor (non-commercial licence, heavy, untested on app screenshots) and DocTamper (dataset behind
a password, no public weights). Thresholds (THRESHOLDS) are tuned only on synth/tampered/dev and the clean sets;
code/data/ocr/authentic_eval.py scores them. Standard library + Pillow + numpy only. Nothing here reads a file name.

What it cannot see: an edit typed in the same font, size and colour, or digits copied from the same picture, is
pixel-identical to a genuine screen; a value that is consistent with everything else on the screen passes L2. Those
are left to L1 (the bank's rows).
"""

from __future__ import annotations

import io
import re
import struct
import zlib
from dataclasses import asdict, dataclass
from datetime import date

import numpy as np
from PIL import Image, ImageChops, ImageOps

from sakshya_trail import ocr
from sakshya_trail.contracts import OcrResult, OcrWord
from sakshya_trail.fmt import fmt_rs

STRONG, WEAK = "strong", "weak"

# Every tuned number in one place (frozen before the unseen sets are scored).
THRESHOLDS = {
    "min_line_conf": 0.85,       # L2: a line read below this is not used (an OCR slip is not a contradiction)
    "clock_slack_min": 2,        # L2: minutes the phone clock may lag a payment time
    "status_bar_band": 0.06,     # L2: the status bar is in this top fraction of the picture
    "jpeg_grid_score": 0.90,     # L3a: DCT lattice score above which a PNG holds JPEG traces
    "jpeg_min_coefs": 300,       # L3a: fewest DCT coefficients needed per frequency to judge
    "bg_colour_delta": 12.0,     # L3b: RGB distance between the box background and every strip around it
    "bg_noise_ratio": 3.0,       # L3b: noise inside vs around the box
    "bg_noise_floor": 2.5,       # L3b: ... and at least this many grey levels apart
    "glyph_height_ratio": 0.18,  # L3b: value digits taller/shorter than the reference glyphs by this fraction
    "glyph_stroke_thin": 0.86,   # L3b: value strokes below this share of the same-line text's are too thin
    "glyph_stroke_thick": 1.30,  # L3b: ... above this, too thick (blur alone reached 1.15 on clean pictures)
    "glyph_off_line": 0.20,      # L3b: a value digit off the fitted top line/baseline by this fraction of a digit
    "glyph_odd_min": 2,          # L3b: at least this many odd digits (wrong height or off the line) in the value
    "glyph_odd_share": 0.25,     # L3b: ... and at least this share of its digits
    "glyph_min_px": 14,          # L3b: digits smaller than this (pixels) are not measured
    "glyph_min": 3,              # L3b: fewest glyphs on each side of a comparison
}


@dataclass(frozen=True)
class Sign:
    layer: str                                   # "L2" consistency | "L3a" metadata | "L3b" pixels
    rule: str                                    # short rule name, e.g. "c2pa_ai"
    reason: str                                  # one plain sentence for the officer
    strength: str                                # "strong" | "weak"
    bbox: tuple[int, int, int, int] | None = None  # where on the picture, when the sign is about one place

    def as_dict(self) -> dict:
        d = asdict(self)
        d["bbox"] = list(self.bbox) if self.bbox else None
        return d


def signs(data: bytes, words: list[OcrWord], fields: dict | None = None) -> list[Sign]:
    """All signs for one picture. data: the file's bytes; words: the OCR lines (OcrResult.words, picture
    coordinates after EXIF rotation); fields: ocr.analyse(...)["fields"] (the whole analyse() output is accepted
    too), or None to run the field rules here. A layer that cannot run (an unreadable picture) adds nothing."""
    words = list(words or [])
    if fields is None:
        fields = ocr.analyse(OcrResult(text="\n".join(w.text for w in words), words=words))["fields"]
    elif "fields" in fields and isinstance(fields["fields"], dict):
        fields = fields["fields"]
    rgb = _rgb(data)
    out = metadata_signs(data, rgb)
    out += consistency_signs(words, fields, rgb.shape[0] if rgb is not None else None)
    if rgb is not None:
        out += pixel_signs(rgb, words, fields, lossless=data.startswith(b"\x89PNG"))
    return out


def _rgb(data: bytes) -> np.ndarray | None:
    """The picture upright (EXIF orientation applied, as OCR saw it) as an RGB array; None if unreadable."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            return np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
    except Exception:  # noqa: BLE001 - an unreadable picture gives no pixel signs, it never stops the case
        return None


# ================================================================== L3a metadata


def _png_chunks(data: bytes):
    """(type, payload) of each PNG chunk, in order; stops quietly at a broken one."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return
    i = 8
    while i + 8 <= len(data):
        (n,) = struct.unpack(">I", data[i : i + 4])
        kind = data[i + 4 : i + 8].decode("latin-1")
        yield kind, data[i + 8 : i + 8 + n]
        if kind == "IEND":
            return
        i += 12 + n


def _jpeg_segments(data: bytes):
    """(marker, payload) of each JPEG segment before the image data (metadata lives there)."""
    if not data.startswith(b"\xff\xd8"):
        return
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return
        marker = data[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker in (0xDA, 0xD9):  # start of scan / end of image
            return
        (n,) = struct.unpack(">H", data[i + 2 : i + 4])
        yield marker, data[i + 4 : i + 2 + n]
        i += 2 + n


def _riff_chunks(data: bytes):
    """(type, payload) of each WebP chunk."""
    if not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        return
    i = 12
    while i + 8 <= len(data):
        kind = data[i : i + 4].decode("latin-1")
        (n,) = struct.unpack("<I", data[i + 4 : i + 8])
        yield kind, data[i + 8 : i + 8 + n]
        i += 8 + n + (n & 1)


def c2pa_manifest(data: bytes) -> bytes | None:
    """The C2PA (Content Credentials) JUMBF store: PNG chunk caBX, JPEG APP11 segments, WebP chunk C2PA."""
    parts = [p for k, p in _png_chunks(data) if k == "caBX"]
    parts += [p for m, p in _jpeg_segments(data) if m == 0xEB and p[:2] == b"JP"]
    parts += [p for k, p in _riff_chunks(data) if k == "C2PA"]
    blob = b"".join(parts)
    return blob if b"c2pa" in blob else None


# IPTC digital source types that mean "made by a trained AI model" (cv.iptc.org/newscodes/digitalsourcetype)
AI_SOURCE_TYPES = ("trainedAlgorithmicMedia", "compositeWithTrainedAlgorithmicMedia")
# known types first: the CBOR byte after the text may itself be a letter
_SOURCE_TYPE = re.compile(
    rb"digitalsourcetype/(compositeWithTrainedAlgorithmicMedia|trainedAlgorithmicMedia|[A-Za-z]+)")
AI_GENERATORS = re.compile(
    r"openai|chatgpt|dall[\s\-·]?e|gpt[\s\-]?image|\bsora\b|firefly|midjourney|stable[\s\-]?diffusion|stability\s*ai|"
    r"imagen|gemini|nano[\s\-]?banana|bing\s*image|microsoft\s*designer|copilot|meta\s*ai|ideogram|leonardo|"
    r"\bflux\b|runway|\bgrok\b|qwen[\s\-]?image|seedream|recraft",
    re.I,
)
EDITORS = re.compile(
    r"photoshop|\bgimp\b|snapseed|picsart|\bcanva\b|lightroom|pixlr|paint\.net|affinity\s*photo|photopea|fotor|"
    r"polarr|\bvsco\b|facetune|picmonkey|\bkrita\b|photodirector|photoscape|inshot|meitu|befunky|adobe\s*express|"
    r"photo\s*editor|image\s*editor",
    re.I,
)


def _cbor_text(blob: bytes, i: int) -> str | None:
    """The CBOR text string starting at blob[i], or None if there is none."""
    if not 0 <= i < len(blob):
        return None
    b = blob[i]
    if 0x60 <= b <= 0x77:
        n, j = b - 0x60, i + 1
    elif b == 0x78 and i + 1 < len(blob):
        n, j = blob[i + 1], i + 2
    elif b == 0x79 and i + 2 < len(blob):
        n, j = int.from_bytes(blob[i + 1 : i + 3], "big"), i + 3
    else:
        return None
    try:
        return blob[j : j + n].decode("utf-8")
    except UnicodeDecodeError:
        return None


def c2pa_generators(blob: bytes) -> list[str]:
    """Names in the manifest's softwareAgent, claim_generator_info and claim_generator entries (CBOR)."""
    names: list[str] = []
    for key in (b"softwareAgent", b"claim_generator_info", b"claim_generator"):
        for m in re.finditer(re.escape(key), blob):
            text = _cbor_text(blob, m.end())  # C2PA 1.x: a plain text value
            if text is None:  # 2.x: a map {name, version}
                k = blob.find(b"dname", m.end(), m.end() + 48)
                text = _cbor_text(blob, k + 5) if k >= 0 else None
            if text and text.strip() and text not in names:
                names.append(text.strip())
    return names


def _c2pa_signs(blob: bytes) -> list[Sign]:
    sources = sorted({m.group(1).decode("ascii", "replace") for m in _SOURCE_TYPE.finditer(blob)})
    gens = c2pa_generators(blob)
    ai_src = [s for s in sources if s in AI_SOURCE_TYPES]
    ai_gen = [g for g in gens if AI_GENERATORS.search(g)]
    if ai_src or ai_gen:
        named = ", ".join(ai_gen or gens) or "the generator is not named"
        how = f"; source type {', '.join(ai_src)}" if ai_src else ""
        return [Sign("L3a", "c2pa_ai",
                     f"The file's Content Credentials (C2PA) say it was made by an AI image generator ({named}{how}).",
                     STRONG)]
    editors = [g for g in gens if EDITORS.search(g)]
    if editors:
        return [Sign("L3a", "c2pa_editor", "The file's Content Credentials (C2PA) say it was saved by a photo "
                     f"editor ({', '.join(editors)}).", WEAK)]
    if b"c2pa.edited" in blob:
        return [Sign("L3a", "c2pa_edited", "The file's Content Credentials (C2PA) record an edit.", WEAK)]
    return []  # a manifest that says neither (e.g. a camera's signature) is neutral


_XMP_TOOL = re.compile(r"(CreatorTool|softwareAgent|Software)\s*(?:=\s*\"([^\"]*)\"|>([^<]*)<)")


def _text_chunks(data: bytes) -> list[tuple[str, str]]:
    """(where, text) of every text-like metadata entry: PNG tEXt/zTXt/iTXt, JPEG COM and XMP, WebP XMP."""
    out: list[tuple[str, str]] = []
    for kind, p in _png_chunks(data):
        try:
            if kind == "tEXt":
                key, _, val = p.partition(b"\0")
                out.append((f"PNG text '{key.decode('latin-1')}'", val.decode("latin-1")))
            elif kind == "zTXt":
                key, _, rest = p.partition(b"\0")
                out.append((f"PNG text '{key.decode('latin-1')}'", zlib.decompress(rest[1:]).decode("latin-1")))
            elif kind == "iTXt":
                key, _, rest = p.partition(b"\0")
                compressed, rest = rest[0], rest[2:]
                _lang, _, rest = rest.partition(b"\0")
                _tkey, _, val = rest.partition(b"\0")
                val = zlib.decompress(val) if compressed else val
                name = key.decode("latin-1")
                out.append(("XMP" if name == "XML:com.adobe.xmp" else f"PNG text '{name}'", val.decode("utf-8")))
        except (zlib.error, UnicodeDecodeError, IndexError):
            continue
    for marker, p in _jpeg_segments(data):
        if marker == 0xE1 and p.startswith(b"http://ns.adobe.com/xap/1.0/\0"):
            out.append(("XMP", p.split(b"\0", 1)[1].decode("utf-8", "replace")))
        elif marker == 0xFE:
            out.append(("JPEG comment", p.decode("latin-1")))
    for kind, p in _riff_chunks(data):
        if kind == "XMP ":
            out.append(("XMP", p.decode("utf-8", "replace")))
    return out


def _editor_signs(data: bytes) -> list[Sign]:
    found: list[tuple[str, str]] = []  # (tool, where)
    try:
        with Image.open(io.BytesIO(data)) as im:
            exif = im.getexif()
            for tag, name in ((0x0131, "EXIF Software"), (0x000B, "EXIF ProcessingSoftware")):
                if isinstance(exif.get(tag), str):
                    found.append((exif[tag], name))
    except Exception:  # noqa: BLE001 - unreadable EXIF is neutral
        pass
    for where, text in _text_chunks(data):
        if where == "XMP":
            for m in _XMP_TOOL.finditer(text):
                found.append(((m.group(2) or m.group(3) or "").strip(), f"XMP {m.group(1)}"))
        else:
            found.append((text.strip(), where))
    out, seen = [], set()
    for tool, where in found:
        m = EDITORS.search(tool)
        if not m or m.group(0).lower() in seen:
            continue
        seen.add(m.group(0).lower())
        out.append(Sign("L3a", "editor_software",
                        f"The file's metadata names a photo editor: '{tool[:60]}' ({where}). A picture straight "
                        "from a phone does not carry this; it can also come from an innocent re-save.", WEAK))
    return out


_DCT = np.array([[np.sqrt((1 if u == 0 else 2) / 8) * np.cos((2 * x + 1) * u * np.pi / 16) for x in range(8)]
                 for u in range(8)])
_LATTICE_AT = ((0, 1), (1, 0), (1, 1), (0, 2), (2, 0), (1, 2), (2, 1))


def _lattice_score(y: np.ndarray, dy: int, dx: int) -> tuple[float, int]:
    """How strongly the 8x8 DCT coefficients (grid starting at dy, dx) sit on multiples of one step, as JPEG
    quantisation leaves them: median over a few low frequencies of max_q |mean(exp(2 pi i c / q))|."""
    h, w = (y.shape[0] - dy) // 8 * 8, (y.shape[1] - dx) // 8 * 8
    if h < 64 or w < 64:
        return 0.0, 0
    b = y[dy : dy + h, dx : dx + w].reshape(h // 8, 8, w // 8, 8).transpose(0, 2, 1, 3).reshape(-1, 8, 8)
    c = _DCT @ b @ _DCT.T
    scores, least = [], None
    qs = np.arange(2, 41)[:, None]
    for u, v in _LATTICE_AT:
        vals = c[:, u, v]
        vals = vals[np.abs(vals) > 1.5]  # the zero spike says nothing
        least = len(vals) if least is None else min(least, len(vals))
        if len(vals) < 20:
            scores.append(0.0)
            continue
        vals = vals[:: max(1, len(vals) // 4000)]
        s = np.abs(np.exp(2j * np.pi * vals[None, :] / qs).mean(axis=1))
        scores.append(float(s.max()))
    return float(np.median(scores)), int(least or 0)


def _grid_phase(y: np.ndarray) -> tuple[int, int]:
    """Where an 8x8 block grid would start: the column and row phase with the largest jumps between neighbours."""
    def phase(d: np.ndarray) -> int:
        e = np.abs(d).mean(axis=0)
        k = np.array([e[(p + 7) % 8 :: 8].mean() if len(e[(p + 7) % 8 :: 8]) else 0 for p in range(8)])
        return int(k.argmax())
    return phase(np.diff(y, axis=0).T), phase(np.diff(y, axis=1))


def jpeg_traces(rgb: np.ndarray) -> tuple[float, int]:
    """Lattice score and coefficient count of the most JPEG-like grid (offset 0,0 and the estimated phase).
    A never-compressed screenshot scores near 0; a decoded JPEG with quality below ~95 scores near 1."""
    y = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114 - 128.0
    best = _lattice_score(y, 0, 0)
    dy, dx = _grid_phase(y)
    if (dy, dx) != (0, 0):
        other = _lattice_score(y, dy, dx)
        best = max(best, other)
    return best


def metadata_signs(data: bytes, rgb: np.ndarray | None = None) -> list[Sign]:
    """L3a. No metadata at all gives no sign."""
    out: list[Sign] = []
    blob = c2pa_manifest(data)
    if blob:
        out += _c2pa_signs(blob)
    out += _editor_signs(data)
    if data.startswith(b"\x89PNG") and rgb is not None:
        score, n = jpeg_traces(rgb.astype(np.float64))
        if n >= THRESHOLDS["jpeg_min_coefs"] and score >= THRESHOLDS["jpeg_grid_score"]:
            out.append(Sign("L3a", "png_jpeg_traces",
                            "This PNG holds JPEG compression traces: it was a JPEG before it was saved as PNG. A phone "
                            "saves its own screenshots straight to PNG; a converted or re-edited picture looks like "
                            f"this (lattice score {score:.2f}).", WEAK))
    return out


# ================================================================== L2 consistency


def _ok(w: OcrWord) -> bool:
    return w.conf >= THRESHOLDS["min_line_conf"]


def _box(w: OcrWord) -> tuple[int, int, int, int]:
    return tuple(int(v) for v in w.bbox)


def _minutes(h: int, m: int, ampm: str | None) -> list[int]:
    """Possible minutes after midnight; a 12-hour reading without am/pm may be either half of the day."""
    ap = (ampm or "").lower().replace(".", "").replace(" ", "")
    if ap in ("am", "pm"):
        if not 1 <= h <= 12:
            return []
        return [(h % 12 + (12 if ap == "pm" else 0)) * 60 + m]
    if 1 <= h <= 12:
        return sorted({h * 60 + m, (h % 12 + 12) * 60 + m})
    return [h * 60 + m] if 0 <= h <= 23 else []


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


CLOCK = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])\s*([ap]\.?\s?m\b\.?)?", re.I)
TODAY_TIME = re.compile(r"\btoday\b[\s,·•\-]*(?:at\s*)?(\d{1,2}):([0-5]\d)(?!\d)\s*([ap]\.?\s?m\b\.?)?", re.I)
TIME_ONLY = re.compile(r"^\s*(\d{1,2}):([0-5]\d)\s*([ap]\.?\s?m\b\.?)?\s*$", re.I)
_STATUS_WORDS = {"lte", "volte", "wifi"}


def _status_clock(words: list[OcrWord], height: int | None) -> tuple[OcrWord, list[int]] | None:
    """The phone's clock: a time on a line in the top band holding nothing but status-bar text."""
    if not words:
        return None
    band = THRESHOLDS["status_bar_band"] * (height or max(w.bbox[3] for w in words))
    for w in words:
        if w.bbox[3] > band or not _ok(w):
            continue
        m = CLOCK.search(w.text)
        rest = CLOCK.sub(" ", w.text)
        if m and all(t.lower() in _STATUS_WORDS for t in re.findall(r"[A-Za-z]{3,}", rest)):
            mins = _minutes(int(m.group(1)), int(m.group(2)), m.group(3))
            if mins:
                return w, mins
    return None


def _today_times(words: list[OcrWord]) -> list[tuple[OcrWord, list[int], str]]:
    """Payment or message times the screen itself places on today: "Today 6:21 PM", or a time alone on the line
    right after a "Today" heading."""
    out = []
    for i, w in enumerate(words):
        if not _ok(w):
            continue
        if m := TODAY_TIME.search(w.text):
            out.append((w, _minutes(int(m.group(1)), int(m.group(2)), m.group(3)), m.group(0).strip()))
        elif re.fullmatch(r"\s*today\s*", w.text, re.I) and i + 1 < len(words) and _ok(words[i + 1]):
            if m := TIME_ONLY.match(words[i + 1].text):
                out.append((words[i + 1], _minutes(int(m.group(1)), int(m.group(2)), m.group(3)),
                            "today " + m.group(0).strip()))
    return out


def _clock_signs(words: list[OcrWord], height: int | None) -> list[Sign]:
    clock = _status_clock(words, height)
    if clock is None:
        return []
    cw, cmins = clock
    latest_clock = max(cmins) + THRESHOLDS["clock_slack_min"]
    out = []
    for w, mins, shown in _today_times(words):
        if w is cw or not mins:
            continue
        if min(mins) > latest_clock:
            out.append(Sign("L2", "clock_before_payment",
                            f"The phone's clock in the status bar shows {cw.text.strip()}, earlier than the time this "
                            f"screen gives for today's payment or message ('{shown}', {_hhmm(min(mins))} at the "
                            "earliest).", WEAK, _box(w)))
    return out


WEEKDAYS = {"mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1, "wed": 2, "wednesday": 2, "thu": 3, "thur": 3,
            "thurs": 3, "thursday": 3, "fri": 4, "friday": 4, "sat": 5, "saturday": 5, "sun": 6, "sunday": 6}
_WD = r"(mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)"
WD_BEFORE = re.compile(r"(?<![A-Za-z])" + _WD + r"\.?[\s,·•|(\-]*$", re.I)
WD_AFTER = re.compile(r"^[\s,·•|()\-]*" + _WD + r"(?![A-Za-z])", re.I)
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _dates(text: str):
    """(match, [possible dates]) for each date with a year on the line (a d/m/y date may also be m/d/y)."""
    for n, pat in enumerate(ocr.DATE_PATTERNS):
        for m in pat.finditer(text):
            try:
                if n == 0:
                    tries = [(int(m.group(3)), ocr.MONTH_NO[m.group(2)[:3].lower()], int(m.group(1)))]
                elif n == 1:
                    tries = [(int(m.group(3)), ocr.MONTH_NO[m.group(1)[:3].lower()], int(m.group(2)))]
                else:
                    a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
                    tries = [(y, b, a), (y, a, b)]
            except (KeyError, ValueError):
                continue
            found = []
            for y, mo, d in tries:
                y += 2000 if y < 100 else 0
                try:
                    found.append(date(y, mo, d))
                except ValueError:
                    continue
            if found:
                yield m, found


def _weekday_signs(words: list[OcrWord]) -> list[Sign]:
    out = []
    for w in words:
        if not _ok(w):
            continue
        for m, found in _dates(w.text):
            wd = WD_BEFORE.search(w.text[: m.start()]) or WD_AFTER.search(w.text[m.end() :])
            if not wd:
                continue
            want = WEEKDAYS[wd.group(1).lower()]
            if all(d.weekday() != want for d in found):
                d = found[0]
                out.append(Sign("L2", "weekday_mismatch",
                                f"'{w.text.strip()}': {d:%d %b %Y} was a {DAY_NAMES[d.weekday()]}, not a "
                                f"{DAY_NAMES[want]}.", STRONG, _box(w)))
    return out


ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                   "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
SCALES = {"thousand": 10**3, "lakh": 10**5, "lakhs": 10**5, "lac": 10**5, "lacs": 10**5, "million": 10**6,
          "crore": 10**7, "crores": 10**7}
NUMBER_WORDS = set(ONES) | set(TENS) | set(SCALES) | {"hundred", "and"}


def words_to_number(tokens: list[str]) -> int | None:
    """'twelve thousand four hundred and fifty' -> 12450; None for anything that is not a well-formed number."""
    total, group, last, last_scale = 0, 0, None, None
    for t in tokens:
        if t == "and":
            if last not in ("hundred", "scale"):
                return None
            last = "and"
            continue
        if t in ONES:
            v = ONES[t]
            if (v >= 10 or v == 0) and last not in (None, "hundred", "scale", "and"):
                return None
            if v < 10 and last not in (None, "tens", "hundred", "scale", "and"):
                return None
            group += v
            last = "ones" if 0 < v < 10 else "teens"
        elif t in TENS:
            if last not in (None, "hundred", "scale", "and"):
                return None
            group += TENS[t]
            last = "tens"
        elif t == "hundred":
            if last not in ("ones", "teens") or group % 100 == 0 or group >= 100:
                return None
            group *= 100
            last = "hundred"
        elif t in SCALES:
            s = SCALES[t]
            if last not in ("ones", "teens", "tens", "hundred") or (last_scale is not None and s >= last_scale):
                return None
            total += group * s
            group, last, last_scale = 0, "scale", s
        else:
            return None
    if last in (None, "and"):
        return None
    return total + group


def _amount_in_words(text: str) -> tuple[int, str] | None:
    """(paise, the words) for one 'Rupees ... only' / '... rupees only' phrase in the text, else None."""
    low = re.sub(r"[^a-z]+", " ", text.lower().replace("-", " "))
    toks = low.split()
    for i, t in enumerate(toks):
        if t not in ("rupees", "rupee", "rs", "inr"):
            continue
        # words after the currency word: "rupees twelve thousand ... [and fifty paise] only"
        j = i + 1
        while j < len(toks) and toks[j] in NUMBER_WORDS:
            j += 1
        run = toks[i + 1 : j]
        paise = 0
        if j < len(toks) and toks[j] == "paise" and "and" in run:  # "... and fifty paise"
            k = len(run) - 1 - run[::-1].index("and")
            p = words_to_number(run[k + 1 :])
            if p is None or p >= 100:
                continue
            paise, run, j = p, run[:k], j + 1
        if run and (t.startswith("rupee") or (j < len(toks) and toks[j] == "only")):
            v = words_to_number(run)
            if v is not None:
                return v * 100 + paise, " ".join(toks[i : j + (1 if j < len(toks) and toks[j] == "only" else 0)])
        # words before it: "twelve thousand four hundred fifty rupees only"
        if t.startswith("rupee"):
            k = i
            while k > 0 and toks[k - 1] in NUMBER_WORDS:
                k -= 1
            v = words_to_number(toks[k:i]) if k < i else None
            if v is not None:
                return v * 100, " ".join(toks[k : i + 1])
    return None


def _figures(words: list[OcrWord]) -> set[int]:
    """Every amount in figures on the screen, in paise."""
    out = set()
    for w in words:
        for pat, g in ((ocr.AMOUNT_WITH_CURRENCY, 1), (ocr.AMOUNT_BARE, 1)):
            for m in pat.finditer(w.text):
                p = ocr._paise(m.group(g))
                if p:
                    out.add(p)
    return out


def _words_amount_signs(words: list[OcrWord], fields: dict) -> list[Sign]:
    out = []
    for i, w in enumerate(words):
        if not re.search(r"\brupees?\b|\bonly\b", w.text, re.I):
            continue
        # the phrase may wrap: this line with up to two lines before and after it
        span = [v for v in words[max(0, i - 2) : i + 3] if _ok(v)]
        if w not in span:
            continue
        got = _amount_in_words(" ".join(v.text for v in span))
        if got is None:
            continue
        paise, phrase = got
        figures = _figures(words)
        amount = (fields.get("amount_paise") or {}).get("value")
        if amount is not None:
            figures.add(int(amount))
        if figures and paise not in figures:
            shown = fmt_rs(int(amount)) if amount is not None else ", ".join(fmt_rs(p) for p in sorted(figures))
            out.append(Sign("L2", "amount_words_mismatch",
                            f"The amount in words ('{phrase}', {fmt_rs(paise)}) does not match the amount in "
                            f"figures ({shown}).", STRONG, _box(w)))
        break  # one phrase per screen
    return out


RAIL = re.compile(r"(?<![A-Za-z0-9@./])(UPI|IMPS|NEFT|RTGS)(?![A-Za-z])", re.I)
RAIL_SHAPE = {"UPI": "12 digits", "IMPS": "12 digits", "NEFT": "16 characters", "RTGS": "22 characters"}
_REF_LABEL = re.compile(r"\b(utr|upi\s*ref|ref(?:erence)?\.?\s*(?:no|number|id)?|rrn)\b", re.I)


def utr_shape(value: str) -> str | None:
    if re.fullmatch(r"\d{12}", value):
        return "12 digits"
    if re.fullmatch(r"[A-Z]{4}N[A-Z0-9]{11}", value):
        return "16 characters"
    if re.fullmatch(r"[A-Z]{4}R[A-Z0-9]{17}", value):
        return "22 characters"
    return None


def _utr_signs(words: list[OcrWord], fields: dict) -> list[Sign]:
    rails = {m.group(1).upper() for w in words if _ok(w) for m in RAIL.finditer(w.text)}
    shapes = {RAIL_SHAPE[r] for r in rails}
    if len(shapes) != 1:
        return []  # no rail named, or two rails with different shapes: nothing to compare against
    (want,) = shapes
    named = "/".join(sorted(rails))
    out = []
    f = fields.get("utr") or {}
    utr = str(f.get("value") or "")
    shape = utr_shape(utr)
    if shape and shape != want and not (shape == "12 digits" and want != "12 digits"):
        # (a 12-digit number on a NEFT/RTGS screen is often the bank's own reference: not used)
        out.append(Sign("L2", "utr_shape_rail",
                        f"The screen names {named}, whose reference has {want}, but the UTR '{utr}' has the shape of "
                        f"{shape}.", WEAK, tuple(f["bbox"]) if f.get("bbox") else None))
    if want == "12 digits" and not out:
        # a reference of 11 or 13 digits beside a UTR / UPI Ref / RRN label: one digit dropped or added
        for i, w in enumerate(words):
            if not (_ok(w) and (lm := _REF_LABEL.search(w.text))):
                continue
            for v in words[i : i + 2]:
                text = w.text[lm.end() :] if v is w else v.text
                if not _ok(v):
                    continue
                for m in re.finditer(r"(?<![\d+])(\d{11}|\d{13})(?!\d)", ocr._no_phones(text)):
                    out.append(Sign("L2", "utr_length",
                                    f"The reference '{m.group(1)}' beside '{lm.group(0)}' has {len(m.group(1))} "
                                    f"digits; a {named} reference has 12.", WEAK, _box(v)))
                    return out
    return out


BALANCE = re.compile(r"(?:avl|avail(?:able)?)\.?\s*bal(?:ance)?\.?\s*(?:is\s*)?[:\-]?\s*(?:" + ocr.CURRENCY
                     + r")?\s*\.?\s*([0-9][0-9,]*(?:\.\d{1,2})?)", re.I)
DEBIT = re.compile(r"\b(debited|withdrawn|spent|sent|paid|transferred|dr)\b", re.I)
CREDIT = re.compile(r"\b(credited|received|deposited|cr)\b", re.I)


def _messages(words: list[OcrWord]) -> list[dict]:
    """Split the screen's text into messages, each ending at its 'Avl Bal' figure."""
    text, owners = "", []
    for w in words:
        start = len(text)
        text += w.text + " "
        owners.append((start, len(text), w))
    out, pos = [], 0
    for m in BALANCE.finditer(text):
        body = text[pos : m.start()]
        lines = [w for s, e, w in owners if e > pos and s < m.end()]
        acct = ocr.ACCOUNT.search(body)
        amt = ocr.AMOUNT_WITH_CURRENCY.search(body)
        debit, credit = DEBIT.search(body), CREDIT.search(body)
        direction = "debit" if debit and not credit else "credit" if credit and not debit else None
        out.append({
            "account": re.sub(r"\D", "", acct.group(1))[-4:] if acct else None,
            "amount": ocr._paise(amt.group(1)) if amt else None,
            "direction": direction,
            "balance": ocr._paise(m.group(1)),
            "lines": lines,
            "bal_line": next((w for s, e, w in owners if s <= m.start(1) < e), None),
        })
        pos = m.end()
    return out


def _balance_signs(words: list[OcrWord]) -> list[Sign]:
    msgs = [m for m in _messages(words) if all(_ok(w) for w in m["lines"])]
    out = []
    for a, b in zip(msgs, msgs[1:], strict=False):
        if not (a["account"] and a["account"] == b["account"]):
            continue
        if None in (a["balance"], b["balance"], a["amount"], b["amount"], a["direction"], b["direction"]):
            continue

        def after(before, msg):
            return before - msg["amount"] if msg["direction"] == "debit" else before + msg["amount"]

        if after(a["balance"], b) == b["balance"] or after(b["balance"], a) == a["balance"]:
            continue  # older first or newest first: either order adds up
        out.append(Sign("L2", "balance_arithmetic",
                        f"Two messages for account ..{a['account']}: balance {fmt_rs(a['balance'])}, then "
                        f"{fmt_rs(b['amount'])} {b['direction']}ed and balance {fmt_rs(b['balance'])}; that does "
                        "not add up in either order (an unshown transaction in between can also cause this).",
                        WEAK, _box(b["bal_line"]) if b["bal_line"] is not None else None))
    return out


def consistency_signs(words: list[OcrWord], fields: dict | None, height: int | None = None) -> list[Sign]:
    """L2: contradictions inside what the screen itself says. height: the picture's height in pixels."""
    fields = fields or {}
    return (_clock_signs(words, height) + _weekday_signs(words) + _words_amount_signs(words, fields)
            + _utr_signs(words, fields) + _balance_signs(words))


# ================================================================== L3b pixels around the amount and UTR


def _lum(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114


def _dilate(mask: np.ndarray, r: int) -> np.ndarray:
    """Grow a True area by r pixels (a square neighbourhood), numpy only."""
    out = mask.copy()
    for d in range(1, r + 1):
        out[d:, :] |= mask[:-d, :]
        out[:-d, :] |= mask[d:, :]
    rows = out.copy()
    for d in range(1, r + 1):
        out[:, d:] |= rows[:, :-d]
        out[:, :-d] |= rows[:, d:]
    return out


def _background(region: np.ndarray, keep: np.ndarray, far: int):
    """(colour, noise) of a region's background: the pixels near its most common grey level. The noise is measured
    only on background pixels at least `far` pixels from any ink, so the fringe and JPEG ringing of the letters do
    not count as noise (None when too few such pixels are left). None when there is no clear background."""
    lum = _lum(region.astype(np.float64))
    if keep.sum() < 30:
        return None
    hist = np.bincount((lum[keep] // 4).astype(int), minlength=64)
    mode = hist.argmax() * 4 + 2
    near = keep & (np.abs(lum - mode) <= 12)
    if near.sum() < max(30, 0.25 * keep.sum()):
        return None
    clear = near & ~_dilate(keep & (np.abs(lum - mode) > 8), far)
    noise = float(lum[clear].std()) if clear.sum() >= 40 else None
    return region[near].mean(axis=0), noise


def _others_mask(shape, words: list[OcrWord], me: tuple, x0: int, y0: int) -> np.ndarray:
    """True where a region (top-left x0, y0) is not covered by another OCR box."""
    keep = np.ones(shape[:2], bool)
    for w in words:
        b = _box(w)
        if b == tuple(me):
            continue
        ax0, ay0, ax1, ay1 = b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0
        if ax1 <= 0 or ay1 <= 0 or ax0 >= shape[1] or ay0 >= shape[0]:
            continue
        keep[max(0, ay0) : max(0, ay1), max(0, ax0) : max(0, ax1)] = False
    return keep


def background_measure(rgb: np.ndarray, words: list[OcrWord], box: tuple) -> dict | None:
    """Background inside an OCR box and in four strips around it (left and right on its own line, just above and
    below it), each strip without other OCR boxes. None when the box is too small or fewer than 3 strips are clean."""
    h_img, w_img = rgb.shape[:2]
    x0, y0, x1, y1 = (max(0, int(v)) for v in box)
    x1, y1 = min(x1, w_img), min(y1, h_img)
    h = y1 - y0
    if h < 8 or x1 - x0 < 8:
        return None
    inner = _background(rgb[y0:y1, x0:x1], np.ones((h, x1 - x0), bool), far=3)
    if inner is None:
        return None
    gap, sw, sh = max(3, h // 8), max(6, min(h // 2, 24)), max(4, min(h // 3, 12))
    strips = {"left": (y0, y1, x0 - gap - sw, x0 - gap), "right": (y0, y1, x1 + gap, x1 + gap + sw),
              "above": (y0 - gap - sh, y0 - gap, x0, x1), "below": (y1 + gap, y1 + gap + sh, x0, x1)}
    refs = {}
    for name, (ya, yb, xa, xb) in strips.items():
        ya, yb, xa, xb = max(0, ya), min(h_img, yb), max(0, xa), min(w_img, xb)
        if yb - ya < 3 or xb - xa < 3:
            continue
        reg = rgb[ya:yb, xa:xb]
        keep = _others_mask(reg.shape, words, box, xa, ya)
        if keep.mean() < 0.6:
            continue  # mostly another text box
        st = _background(reg, keep, far=2)
        if st is not None:
            refs[name] = st
    if len(refs) < 3:
        return None
    return {"inner": inner, "refs": refs, "box": (x0, y0, x1, y1)}


def _background_signs(m: dict, what: str, lossless: bool) -> list[Sign]:
    t = THRESHOLDS
    (ic, inoise), refs = m["inner"], m["refs"]
    out = []
    delta = min(float(np.linalg.norm(ic - c)) for c, _ in refs.values())
    if delta > t["bg_colour_delta"]:
        out.append(Sign("L3b", "box_background",
                        f"The background inside the {what} box differs in colour from the background all around it "
                        f"(RGB distance at least {delta:.0f}): a patch may have been pasted over it.", WEAK, m["box"]))
    noises = [n for _, n in refs.values() if n is not None]
    if inoise is not None and len(noises) >= 3:
        if min(noises) >= t["bg_noise_floor"] and inoise * t["bg_noise_ratio"] < min(noises):
            out.append(Sign("L3b", "box_noise",
                            f"The background inside the {what} box is smoother than all around it (noise {inoise:.1f} "
                            f"vs at least {min(noises):.1f}): a patch may have been repainted.", WEAK, m["box"]))
        elif lossless and max(noises) < 0.5 and inoise >= t["bg_noise_floor"]:
            # only on a lossless file: in a JPEG the letters' ringing reaches into any box
            out.append(Sign("L3b", "box_noise",
                            f"The background inside the {what} box is noisy (noise {inoise:.1f}) while all around "
                            "it is flat: a patch from another, compressed picture may have been pasted.", WEAK,
                            m["box"]))
    return out


def _ink(gray: np.ndarray):
    """(distance from the background, ink mask) of a text-line crop, or None when it holds no clear text."""
    if gray.size == 0 or min(gray.shape) < 4:
        return None
    hist = np.bincount(np.clip(gray, 0, 255).astype(int).ravel() // 4, minlength=64)
    bg = hist.argmax() * 4 + 2
    diff = np.abs(gray - bg)
    peak = float(np.percentile(diff, 99.5))
    if peak < 40:
        return None
    return diff, diff > max(30.0, 0.5 * peak)


def glyphs(ink: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Ink blobs left to right in a text-line ink mask: (x0, x1, top, bottom), one per run of inked columns."""
    cols = ink.any(axis=0)
    out, x = [], 0
    while x < len(cols):
        if not cols[x]:
            x += 1
            continue
        a = x
        while x < len(cols) and cols[x]:
            x += 1
        rows = np.flatnonzero(ink[:, a:x].any(axis=1))
        out.append((a, x, int(rows[0]), int(rows[-1])))
    return out


def _words_on(text: str, blobs: list) -> list[tuple[str, list, bool]] | None:
    """Split a line's blobs into its words: (word, blobs, one blob per character?). With one blob per character the
    cut is exact; otherwise the words are cut at the len(words) - 1 widest gaps between blobs, so a word whose
    letters touch is still placed. None if the line has fewer blobs than words."""
    words = text.split()
    if not words or len(blobs) < len(words):
        return None
    if len(blobs) == sum(len(w) for w in words):
        cuts, k = [], 0
        for w in words[:-1]:
            k += len(w)
            cuts.append(k)
    else:
        gaps = [blobs[i + 1][0] - blobs[i][1] for i in range(len(blobs) - 1)]
        cuts = sorted(int(i) + 1 for i in np.argsort(gaps)[::-1][: len(words) - 1])
    groups, start = [], 0
    for c in [*cuts, len(blobs)]:
        groups.append(blobs[start:c])
        start = c
    return [(w, g, len(g) == len(w)) for w, g in zip(words, groups, strict=True)]


def _stroke(diff: np.ndarray, cols: list[tuple[int, int]]) -> tuple[float, float]:
    """(ink pixels, stroke crossings) of one word's glyphs (column ranges): pixels / crossings is the mean stroke
    width. Ink is cut at half the word's own contrast, so a grey label and a black value compare fairly."""
    if not cols:
        return 0.0, 0.0
    peak = float(np.percentile(np.concatenate([diff[:, a:b].ravel() for a, b in cols]), 99))
    mass = runs = 0.0
    for a, b in cols:
        part = diff[:, a:b] > 0.5 * peak
        mass += float(part.sum())
        runs += float(np.count_nonzero(part[:, 1:] & ~part[:, :-1]) + np.count_nonzero(part[:, 0]))
        runs += float(np.count_nonzero(part[1:, :] & ~part[:-1, :]) + np.count_nonzero(part[0, :]))
    return mass, runs


_TALL = set("0123456789ABCDEFGHIKLMNOPRSTUVWXYZ")  # digits and capitals without descenders


def _value_span(chars: str, field: str, value) -> tuple[int, int] | None:
    """Where the field's value sits in a word."""
    if field == "utr":
        i = chars.find(str(value))
        return (i, i + len(str(value))) if i >= 0 else None
    for m in re.finditer(r"\d[\d,]*(?:\.\d{1,2})?", chars):
        if ocr._paise(m.group(0)) == value:
            return m.span()
    return None


def _line_glyphs(rgb: np.ndarray, w: OcrWord):
    """(soft, ink, words, top-left) of one OCR line, words as _words_on gives them; None if unreadable."""
    x0, y0, x1, y1 = (max(0, int(v)) for v in w.bbox)
    crop = _lum(rgb[y0 : y1 + 1, x0 : x1 + 1].astype(np.float64))
    got = _ink(crop)
    if got is None:
        return None
    diff, ink = got
    words = _words_on(w.text, glyphs(ink))
    if words is None:
        return None
    return diff, words, (x0, y0)


def _clear(g: tuple, d: np.ndarray) -> bool:
    """A glyph whose ink does not reach the top or bottom of its box (else a neighbouring line or a tilt cuts in)."""
    return g[2] > 0 and g[3] < d.shape[0] - 1


def _after_label(ws: list) -> int:
    """Index of the first word after a "Label:" prefix (0 if none): labels are often bold beside a regular value."""
    return max((k + 1 for k, (wd, _, _) in enumerate(ws) if wd.endswith(":")), default=0)


def glyph_measure(rgb: np.ndarray, words: list[OcrWord], line: OcrWord, field: str, value) -> dict | None:
    """Height, alignment and stroke width of the value's digits. Heights are compared with the capitals and digits
    of its own line after any "Label:" and of the other value boxes in its column (left or right edges aligned, about
    the same height); stroke width only with the other words of its own line after any label: a label is often bold,
    and values on other rows can be bold too (a name above a UTR). None when the digits cannot be told apart."""
    me = _line_glyphs(rgb, line)
    if me is None:
        return None
    diff, ws, (_, oy) = me
    hit = next(((i, sp) for i, (word, _, _) in enumerate(ws) if (sp := _value_span(word, field, value))), None)
    if hit is None or not ws[hit[0]][2]:
        return None  # the value's word has touching glyphs: its digits cannot be measured one by one
    i, (a, b) = hit
    word, blobs, _ = ws[i]
    val = [(blobs[k], word[k]) for k in range(a, b) if word[k].isdigit()]
    if not all(c in "0123456789" for _, c in val):
        return None  # Indian-script digits (०-९ ...): another shape and height than the Latin capitals compared with
    if not all(_clear(g, diff) for g, _ in val):
        return None  # the value's own ink reaches the box edge: its heights cannot be trusted
    ref_tall, ref_mass, ref_runs = [], 0.0, 0.0

    def take(d, wlist, dy, skip=None, strokes=False):
        nonlocal ref_mass, ref_runs
        for j, (wd, bl, one) in enumerate(wlist):
            if j == skip:
                continue
            if one:
                ref_tall.extend(((g[0], g[1], g[2] + dy, g[3] + dy), c) for g, c in zip(bl, wd, strict=True)
                                if c in _TALL and _clear(g, d))
            if strokes and sum(c.isalnum() for c in wd) >= 2 and all(_clear(g, d) for g in bl):
                m_, r_ = _stroke(d, [(g[0], g[1]) for g in bl])
                ref_mass, ref_runs = ref_mass + m_, ref_runs + r_

    start = _after_label(ws[:i]) if i else 0
    take(diff, ws[start:], 0, skip=i - start, strokes=True)
    ref_tall.extend((blobs[k], word[k]) for k in range(len(word))
                    if not a <= k < b and word[k] in _TALL and _clear(blobs[k], diff))
    lx0, ly0, lx1, ly1 = line.bbox
    lh = ly1 - ly0
    for other in words:
        if other is line or not _ok(other):
            continue
        ox0, oy0, ox1, oy1 = other.bbox
        same_row = min(oy1, ly1) - max(oy0, ly0) >= 0.6 * min(lh, oy1 - oy0)
        column = (abs(ox1 - lx1) <= 6 or abs(ox0 - lx0) <= 6) and 0.85 <= (oy1 - oy0) / max(1, lh) <= 1.18
        if same_row or not column:
            continue  # a box beside it on its row is usually its label (another size or weight)
        got = _line_glyphs(rgb, other)
        if got is None:
            continue
        d2, ws2, (_, oy2) = got
        take(d2, ws2[_after_label(ws2):], oy2 - oy)
    out = {"n_val": len(val), "n_ref": len(ref_tall), "box": tuple(int(v) for v in line.bbox)}
    if len(val) < THRESHOLDS["glyph_min"]:
        return out
    hs = np.array([g[3] - g[2] + 1 for g, _ in val], float)
    hv = float(np.median(hs))
    out["height"] = hv
    if hv < THRESHOLDS["glyph_min_px"]:
        return out  # too small: one pixel is already a large fraction of a digit
    if len(ref_tall) >= THRESHOLDS["glyph_min"]:
        out["height_ratio"] = hv / float(np.median([g[3] - g[2] + 1 for g, _ in ref_tall]))
    vm, vr = _stroke(diff, [(g[0], g[1]) for g, _ in val])
    if vr and ref_runs >= 40:
        out["stroke_ratio"] = (vm / vr) / (ref_mass / ref_runs)
    if len(val) >= 4:
        # digits of another size or off the line: each digit against the median height and a straight top line and
        # baseline fitted through the value (a tilted photo stays straight); one odd digit can be a scratch or noise
        xs = np.array([(g[0] + g[1]) / 2 for g, _ in val])
        odd = np.abs(hs - hv) > 0.15 * hv
        for k in (2, 3):
            ys = np.array([g[k] for g, _ in val], float)
            odd |= np.abs(ys - np.polyval(np.polyfit(xs, ys, 1), xs)) > THRESHOLDS["glyph_off_line"] * hv
        out["odd_digits"] = int(odd.sum())
        out["odd_share"] = float(odd.mean())
    return out


def _glyph_signs(m: dict, what: str) -> list[Sign]:
    t, box, out = THRESHOLDS, m["box"], []
    if "height_ratio" in m and abs(m["height_ratio"] - 1) > t["glyph_height_ratio"]:
        out.append(Sign("L3b", "glyph_height",
                        f"The {what} digits are {m['height_ratio']:.2f} times the height of the capitals and digits "
                        "of the text around them: they may have been typed in afterwards.", WEAK, box))
    if "stroke_ratio" in m and not t["glyph_stroke_thin"] <= m["stroke_ratio"] <= t["glyph_stroke_thick"]:
        word = "thinner" if m["stroke_ratio"] < 1 else "thicker"
        out.append(Sign("L3b", "glyph_stroke",
                        f"The {what} digits are drawn with {word} strokes than the text of the same style around "
                        f"them ({m['stroke_ratio']:.2f} times): another font may have been typed over it.", WEAK, box))
    if m.get("odd_digits", 0) >= t["glyph_odd_min"] and m.get("odd_share", 0) >= t["glyph_odd_share"]:
        out.append(Sign("L3b", "glyph_mixed",
                        f"The {what} digits are not all of one height on one line: some may have been typed or pasted "
                        "in from another font.", WEAK, box))
    return out


def pixel_signs(rgb: np.ndarray, words: list[OcrWord], fields: dict | None, lossless: bool = False) -> list[Sign]:
    """L3b: only around the OCR boxes the amount and the UTR were read from. lossless: the file is a PNG (or another
    lossless format), where any noise inside a flat box is itself a trace."""
    out = []
    for field, what in (("amount_paise", "amount"), ("utr", "UTR")):
        f = (fields or {}).get(field) or {}
        if not f.get("bbox") or f.get("value") is None:
            continue
        box = tuple(int(v) for v in f["bbox"])
        if (bm := background_measure(rgb, words, box)) is not None:
            out += _background_signs(bm, what, lossless)
        line = next((w for w in words if _box(w) == box), None)
        if line is not None and _ok(line) and (gm := glyph_measure(rgb, words, line, field, f["value"])):
            out += _glyph_signs(gm, what)
    return out


# ================================================================== L3c error level analysis (a picture only)


def ela_picture(data: bytes, quality: int = 90) -> Image.Image:
    """Error level analysis: the picture re-saved once as JPEG at `quality`, the difference brightened so its
    strongest pixel is white. For the officer to look at beside the original, never a score and never a sign: a
    pasted area MAY stand out, but text edges always do, and a native PNG shows little."""
    with Image.open(io.BytesIO(data)) as im:
        original = ImageOps.exif_transpose(im).convert("RGB")
    buf = io.BytesIO()
    original.save(buf, "JPEG", quality=quality)
    buf.seek(0)
    with Image.open(buf) as resaved:
        diff = ImageChops.difference(original, resaved.convert("RGB"))
    top = max(hi for _, hi in diff.getextrema()) or 1
    return diff.point(lambda v: min(255, v * 255 // top))
