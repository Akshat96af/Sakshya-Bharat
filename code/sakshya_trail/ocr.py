"""Screenshot OCR: read the text on this PC, then rules that pick out payment fields (role C module `ocr`).

Two steps, kept apart so a wrong answer can be traced to the step that caused it:
  read(image)            -> OcrResult   text lines with box and confidence (CONTRACTS `ocr.read`)
  analyse(result)        -> dict        kind, status and utr, amount_paise, payer, payee, ts (the TruthField
                                        names), each with the line it came from, its box and the OCR confidence
  read_and_analyse(image)-> dict        both, plus which engine read it and a check when nothing could

Engines, tried in order; a picture never stops the case:
  1. PaddleOCR (PP-OCRv5 mobile, CPU). Models live in <repo>/models/ocr (gitignored), put there once by
     setup.ps1 (`python -m sakshya_trail.ocr --download`). At run time nothing goes online: the model folder is
     fixed, the model-source check is off, and a missing model is an error here, never a download.
  2. Tesseract (setup.ps1 step 5), if PaddleOCR is missing, fails to load, errors or takes too long.
     Its words are joined into lines, so the same rules run on the same line-shaped OcrWords.
  3. Neither: no fields, and a FILE_UNREADABLE check asking the officer to fill in the payment by hand.
Every value records the engine that read it (Provenance method ocr_rules, model = engine and version).

The rules need only the standard library, so code/tests/test_ocr_rules.py runs without any OCR engine.
Layouts, traps, research and scores behind these rules: context/research/2026-12-18_ocr-screenshot-rules.md.
Note: PaddleOCR reads whole text lines, so each OcrWord here is one line (text, box, confidence).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import statistics
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from importlib import metadata
from pathlib import Path

from sakshya_trail import indic
from sakshya_trail.contracts import IST, OcrResult, OcrWord, Provenance, ProvenanceMethod

DET_MODEL = "PP-OCRv5_mobile_det"  # text detection (finds the lines); ~2 s per screenshot vs ~26 s for server_det
REC_MODEL = "PP-OCRv5_mobile_rec"  # text recognition, multilingual: reads ₹ (the English model read it as 2 or 7)
# Hindi pass: REC_MODEL has no Devanagari (Hindi words come out as junk, so a balance was taken as the amount).
# A picture whose Hindi reading holds Hindi letters is read with this model instead (Hindi and Marathi).
HINDI_REC = "devanagari_PP-OCRv5_mobile_rec"
LOW_CONF = 0.80  # below this, a line is flagged for the officer to check
MODELS_DIR = Path(__file__).resolve().parents[2] / "models" / "ocr"  # fixed project folder, gitignored
MKLDNN = True  # oneDNN on: measured choice, see the research notes (engine section)
PADDLE_TIMEOUT_S = 90.0  # first image includes loading the models (~8 s here); after that ~2-3 s
TESSERACT_TIMEOUT_S = 60.0
ENGINES = ("paddleocr", "tesseract")
TESSERACT_PLACES = [
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tesseract-OCR" / "tesseract.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
]

_engine = None
_hindi_engine = None
_paddle_broken: str | None = None  # once PaddleOCR failed to load or hung, later images go straight to Tesseract
_lock = threading.Lock()
_predict_lock = threading.Lock()


class EngineUnavailable(RuntimeError):
    """This OCR engine cannot read on this PC (not installed, no models, failed to load)."""


@dataclass
class Reading:
    """What read_image gives: the lines, the engine that read them, and why other engines were skipped."""

    result: OcrResult
    engine: str | None  # "paddleocr" | "tesseract" | None (nothing could read it)
    provenance: Provenance | None
    seconds: float = 0.0
    notes: list[str] = field(default_factory=list)
    check: dict | None = None  # FILE_UNREADABLE when no engine could read the picture


def _version(dist: str) -> str:
    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return "?"


def model_dir(name: str) -> Path:
    return MODELS_DIR / "official_models" / name


def _offline_env() -> None:
    """PaddleX reads these when it is first imported: models only from the project folder, no online check."""
    os.environ["PADDLE_PDX_CACHE_HOME"] = str(MODELS_DIR)
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"


def _new_paddle(**model_args):
    _offline_env()
    from paddleocr import PaddleOCR  # imported here so the rest of the engine never needs Paddle

    return PaddleOCR(
        use_doc_orientation_classify=False,  # screenshots are upright
        use_doc_unwarping=False,  # and flat
        use_textline_orientation=False,
        enable_mkldnn=MKLDNN,
        **model_args,
    )


def _get_engine():
    """Load PaddleOCR once per process from the project model folder (never downloads)."""
    global _engine
    with _lock:
        if _engine is None:
            if _paddle_broken:
                raise EngineUnavailable(_paddle_broken)
            missing = [n for n in (DET_MODEL, REC_MODEL) if not (model_dir(n) / "inference.yml").exists()]
            if missing:
                raise EngineUnavailable(
                    f"PaddleOCR models not in {MODELS_DIR}: {', '.join(missing)}. Run setup.ps1 once (with internet)."
                )
            _engine = _new_paddle(
                text_detection_model_name=DET_MODEL,
                text_detection_model_dir=str(model_dir(DET_MODEL)),
                text_recognition_model_name=REC_MODEL,
                text_recognition_model_dir=str(model_dir(REC_MODEL)),
            )
        return _engine


def download_models() -> list[Path]:
    """Setup only (needs the internet once): put the models into MODELS_DIR (detection, the main recognition
    model and the Hindi one, about 29 MB). Returns their folders."""
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    _new_paddle(text_detection_model_name=DET_MODEL, text_recognition_model_name=REC_MODEL)
    _new_paddle(text_detection_model_name=DET_MODEL, text_recognition_model_name=HINDI_REC)
    dirs = [model_dir(DET_MODEL), model_dir(REC_MODEL), model_dir(HINDI_REC)]
    for d in dirs:
        if not (d / "inference.yml").exists():
            raise RuntimeError(f"model not downloaded: {d}")
    return dirs


def paddle_label() -> str:
    return (
        f"paddleocr {_version('paddleocr')} + paddlex {_version('paddlex')} + paddlepaddle {_version('paddlepaddle')}"
        f", {DET_MODEL} / {REC_MODEL}, oneDNN {'on' if MKLDNN else 'off'}"
        + (f", Hindi pass {HINDI_REC}" if hindi_ready() else "")
    )


def _res_dict(r) -> dict:
    """PaddleOCR 3.x result: dict-like; fall back to its .json form."""
    try:
        r["rec_texts"]
        return r
    except (KeyError, TypeError):
        return r.json["res"]


def _as_input(image):
    """A path is passed as is; raw bytes (an upload) are decoded in memory and never written to disk."""
    if isinstance(image, (bytes, bytearray)):
        import numpy as np

        return np.ascontiguousarray(np.asarray(_as_pil(image))[:, :, ::-1])  # PaddleOCR expects BGR, like OpenCV
    return str(image)


def _as_pil(image):
    """Path or bytes -> an upright RGB picture in memory."""
    import io

    from PIL import Image, ImageOps

    src = io.BytesIO(image) if isinstance(image, (bytes, bytearray)) else image
    with Image.open(src) as im:
        return ImageOps.exif_transpose(im).convert("RGB")


def _with_timeout(fn, seconds: float):
    """Run fn in a worker thread; give up after `seconds` (the thread is left to finish on its own)."""
    box: dict = {}

    def run():
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001 - handed back to the caller below
            box["error"] = e

    t = threading.Thread(target=run, daemon=True, name="ocr-engine")
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError(f"no answer within {seconds:.0f} s")
    if "error" in box:
        raise box["error"]
    return box["value"]


def _reload_without_onednn(err: Exception) -> None:
    """Measured on Windows: paddlepaddle 3.3.x with oneDNN raises NotImplementedError
    (ConvertPirAttribute2RuntimeAttribute) on the first picture; it works with oneDNN off, ~4x slower."""
    global _engine, MKLDNN
    with _lock:
        MKLDNN = False
        _engine = None


def _paddle_read(image, hindi: bool = False) -> OcrResult:
    """hindi=True: the Hindi pass (HINDI_REC). Its failure never switches the main reader off."""
    global _paddle_broken
    if _paddle_broken:
        raise EngineUnavailable(_paddle_broken)
    data = _as_input(image)
    if hindi:
        res = _with_timeout(lambda: _locked_predict(_get_hindi_engine(), data), PADDLE_TIMEOUT_S)
        return _paddle_lines(res)

    def run():
        with _predict_lock:
            return _get_engine().predict(input=data)

    try:
        try:
            res = _with_timeout(run, PADDLE_TIMEOUT_S)
        except NotImplementedError as e:
            if not (MKLDNN and "onednn" in str(e).lower()):
                raise
            _reload_without_onednn(e)  # paddlepaddle 3.3.x on Windows: oneDNN crashes on the first picture
            res = _with_timeout(run, PADDLE_TIMEOUT_S)
    except TimeoutError as e:
        _paddle_broken = f"PaddleOCR {e}; not used again until the app restarts"
        raise
    except Exception as e:  # noqa: BLE001
        if _engine is None:  # failed while loading: do not try again for every picture
            _paddle_broken = f"PaddleOCR could not load: {type(e).__name__}: {e}"
            raise EngineUnavailable(_paddle_broken) from e
        raise  # failed on this picture only
    return _paddle_lines(res)


def _locked_predict(engine, data):
    with _predict_lock:
        return engine.predict(input=data)


def _paddle_lines(res) -> OcrResult:
    lines: list[OcrWord] = []
    slopes: list[float] = []
    for r in res:
        d = _res_dict(r)
        polys = d.get("rec_polys") if hasattr(d, "get") else None
        for k, (text, score, box) in enumerate(zip(d["rec_texts"], d["rec_scores"], d["rec_boxes"], strict=False)):
            text = str(text).strip()
            if not text:
                continue
            x0, y0, x1, y1 = (max(0, int(v)) for v in box)
            lines.append(OcrWord(text=text, bbox=(x0, y0, x1, y1), conf=round(float(score), 4)))
            if polys is not None and k < len(polys):
                slopes.extend(_slope(polys[k]))
    # a photo of a screen is often tilted: rows are then grouped along the tilt (median slope of the wide lines)
    lines = reading_order(lines, statistics.median(slopes) if len(slopes) >= 3 else 0.0)
    return OcrResult(text="\n".join(w.text for w in lines), words=lines)


# ------------------------------------------------------------------ Hindi pass and the per-picture script record

# Which reader a picture needs, kept by its sha256 so the Hindi check runs once per picture, ever:
# SCRIPT_HINTS is committed (the case pictures; data/build_hindi_screens.py writes it), LOCAL_HINTS is this PC's own
# record of every other picture (models/ is gitignored and never cleared, unlike the reading cache).
SCRIPT_HINTS = Path(__file__).resolve().parents[1] / "data" / "ocr" / "script_hints.json"
LOCAL_HINTS = MODELS_DIR / "script_hints.json"
_hints: dict[str, str] | None = None
_hints_lock = threading.Lock()


def hindi_ready() -> bool:
    """The Hindi pass runs when its model is in models/ocr (setup puts it there) and SAKSHYA_OCR_HINDI is not off."""
    return (os.environ.get("SAKSHYA_OCR_HINDI", "on").lower() != "off"
            and (model_dir(HINDI_REC) / "inference.yml").exists())


def _get_hindi_engine():
    global _hindi_engine
    with _lock:
        if _hindi_engine is None:
            _hindi_engine = _new_paddle(
                text_detection_model_name=DET_MODEL,
                text_detection_model_dir=str(model_dir(DET_MODEL)),
                text_recognition_model_name=HINDI_REC,
                text_recognition_model_dir=str(model_dir(HINDI_REC)),
            )
        return _hindi_engine


def _load_hints(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {sha: h["script"] for sha, h in data.get("pictures", {}).items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def script_hint(sha256: str) -> str | None:
    """'deva' (read with the Hindi model), 'none' (the main reader), or None (never checked)."""
    global _hints
    with _hints_lock:
        if _hints is None:
            _hints = {**_load_hints(LOCAL_HINTS), **_load_hints(SCRIPT_HINTS)}  # the committed record wins
        return _hints.get(sha256)


def remember_script(sha256: str, script: str, letters: int) -> None:
    """Add a picture to this PC's record (never fails the reading if the file cannot be written)."""
    with _hints_lock:
        if _hints is not None:
            _hints[sha256] = script
        try:
            data = json.loads(LOCAL_HINTS.read_text(encoding="utf-8")) if LOCAL_HINTS.exists() else {}
        except (OSError, ValueError):
            data = {}
        data.setdefault("_how", "sakshya_trail/ocr.py: which reader each picture needs, by sha256; 'deva' = the "
                                "Hindi model (Hindi letters found by the Hindi pass), 'none' = the main reader")
        data.setdefault("pictures", {})[sha256] = {
            "script": script, "hindi_letters": letters, "checked": datetime.now(IST).isoformat(timespec="seconds")}
        try:
            LOCAL_HINTS.parent.mkdir(parents=True, exist_ok=True)
            tmp = LOCAL_HINTS.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, LOCAL_HINTS)
        except OSError:
            pass


def _image_bytes(image) -> bytes:
    return bytes(image) if isinstance(image, (bytes, bytearray)) else Path(image).read_bytes()


def _paddle_any_script(image) -> tuple[OcrResult, str]:
    """PaddleOCR with the Hindi pass: (reading, recognition model used). A picture with a record goes straight to
    its reader; a new one is read by both and recorded: Hindi when the Hindi reading holds at least
    indic.MIN_LETTERS Hindi letters (measured 23 Dec: 58 and 98 on case 1's Hindi pictures, 0 on its English ones)."""
    if not hindi_ready():
        return _paddle_read(image), REC_MODEL
    data = _image_bytes(image)
    sha = hashlib.sha256(data).hexdigest()
    hint = script_hint(sha)
    if hint == "deva":
        try:
            return _paddle_read(data, hindi=True), HINDI_REC
        except Exception:  # noqa: BLE001 - the Hindi model failed: the main reader still reads the digits
            return _paddle_read(data), REC_MODEL
    first = _paddle_read(data)
    if hint == "none":
        return first, REC_MODEL
    try:
        second = _paddle_read(data, hindi=True)
    except Exception:  # noqa: BLE001 - not recorded, so the check runs again next time
        return first, REC_MODEL
    letters = indic.letters(second.text, "deva")
    script = "deva" if letters >= indic.MIN_LETTERS else "none"
    remember_script(sha, script, letters)
    return (second, HINDI_REC) if script == "deva" else (first, REC_MODEL)


# ------------------------------------------------------------------ Tesseract fallback


def tesseract_cmd() -> str | None:
    """The tesseract program: on PATH or in its usual install folders (as setup.ps1 looks for it)."""
    found = shutil.which("tesseract")
    if found:
        return found
    return next((str(p) for p in TESSERACT_PLACES if p.is_file()), None)


def _tesseract_langs(cmd: str) -> str:
    import pytesseract

    pytesseract.pytesseract.tesseract_cmd = cmd
    try:
        have = set(pytesseract.get_languages(config=""))
    except Exception:  # noqa: BLE001 - an old Tesseract without --list-langs: English only
        have = {"eng"}
    return "+".join(x for x in ("eng", "hin") if x in have) or "eng"


def tesseract_label() -> str:
    cmd = tesseract_cmd()
    if not cmd:
        return "tesseract (not installed)"
    try:
        import pytesseract

        pytesseract.pytesseract.tesseract_cmd = cmd
        ver = str(pytesseract.get_tesseract_version())
    except Exception:  # noqa: BLE001
        ver = "?"
    return f"tesseract {ver} via pytesseract {_version('pytesseract')} ({_tesseract_langs(cmd)})"


def _tesseract_data(img, lang: str) -> dict:
    """pytesseract.image_to_data as a dict (kept apart so tests can stand in for the program)."""
    import pytesseract

    return pytesseract.image_to_data(
        img, lang=lang, config="--psm 3", output_type=pytesseract.Output.DICT, timeout=TESSERACT_TIMEOUT_S
    )


def tesseract_lines(data: dict, scale: float = 1.0) -> list[OcrWord]:
    """Tesseract gives words; join each (block, paragraph, line) into one line-shaped OcrWord, like PaddleOCR's:
    text joined by spaces, the union of the boxes, the mean word confidence (0-100 scaled to 0..1)."""
    groups: dict[tuple, list[int]] = {}
    for i, text in enumerate(data.get("text", [])):
        if str(text).strip() and float(data["conf"][i]) >= 0:
            groups.setdefault((data["block_num"][i], data["par_num"][i], data["line_num"][i]), []).append(i)
    out = []
    for idx in groups.values():
        idx.sort(key=lambda i: data["left"][i])
        x0 = min(data["left"][i] for i in idx)
        y0 = min(data["top"][i] for i in idx)
        x1 = max(data["left"][i] + data["width"][i] for i in idx)
        y1 = max(data["top"][i] + data["height"][i] for i in idx)
        conf = sum(float(data["conf"][i]) for i in idx) / len(idx) / 100
        out.append(
            OcrWord(
                text=" ".join(str(data["text"][i]).strip() for i in idx),
                bbox=tuple(int(round(v / scale)) for v in (x0, y0, x1, y1)),
                conf=round(min(1.0, max(0.0, conf)), 4),
            )
        )
    return out


def _tesseract_read(image) -> OcrResult:
    cmd = tesseract_cmd()
    if not cmd:
        raise EngineUnavailable("Tesseract is not installed (setup.ps1 step 5 prints the winget command)")
    from PIL import ImageOps, ImageStat

    img = _as_pil(image)
    gray = ImageOps.grayscale(img)
    if ImageStat.Stat(gray).mean[0] < 110:  # dark mode: Tesseract reads dark text on a light page
        gray = ImageOps.invert(gray)
    scale = 2.0 if gray.width < 1000 else 1.0  # small (forwarded) screenshots: enlarge before reading
    if scale != 1.0:
        gray = gray.resize((int(gray.width * scale), int(gray.height * scale)))
    lines = reading_order(tesseract_lines(_tesseract_data(gray, _tesseract_langs(cmd)), scale))
    return OcrResult(text="\n".join(w.text for w in lines), words=lines)


# ------------------------------------------------------------------ one entry point that never crashes

_READERS = {"paddleocr": lambda img: _paddle_any_script(img), "tesseract": lambda img: _tesseract_read(img)}
_LABELS = {"paddleocr": lambda: paddle_label(), "tesseract": lambda: tesseract_label()}


def read_image(image: str | Path | bytes, engines: tuple[str, ...] = ENGINES) -> Reading:
    """Try each engine in turn. Never raises: if none can read the picture, the Reading has no lines,
    engine None and a FILE_UNREADABLE check for the officer."""
    notes = []
    for name in engines:
        t0 = time.perf_counter()
        try:
            result = _READERS[name](image)
        except Exception as e:  # noqa: BLE001 - any engine failure means: try the next one
            notes.append(f"{name}: {type(e).__name__}: {e}")
            continue
        model = None
        if isinstance(result, tuple):
            result, model = result
        try:
            label = _LABELS[name]()
        except Exception:  # noqa: BLE001
            label = name
        if model == HINDI_REC:
            label += "; this picture: Hindi words, read with " + HINDI_REC
            notes.append("Hindi letters found: read with the Hindi model " + HINDI_REC)
        return Reading(
            result=result,
            engine=name,
            provenance=Provenance(method=ProvenanceMethod.ocr_rules, model=label),
            seconds=time.perf_counter() - t0,
            notes=notes,
        )
    return Reading(
        result=OcrResult(text="", words=[]),
        engine=None,
        provenance=None,
        notes=notes,
        check={
            "code": "FILE_UNREADABLE",
            "severity": "warn",
            "message": "No OCR engine could read this picture, so no payment fields were taken from it.",
            "likely_cause": "; ".join(notes) or "no OCR engine configured",
            "what_to_do": "Read the screenshot and fill in the payment form by hand (UTR, amount, payer, payee, time).",
        },
    )


def read(image: str | Path | bytes) -> OcrResult:
    """CONTRACTS `ocr.read`: OCR one image (a file path, or the image's bytes). Lines come back in reading order:
    top to bottom, then left to right. Never raises: no engine -> no lines (read_image says why).
    Nothing is cached or saved: only the rules below are kept between images."""
    return read_image(image).result


def read_and_analyse(image: str | Path | bytes, engines: tuple[str, ...] = ENGINES) -> dict:
    """read_image + analyse: the fields, which engine read them, and the checks for the officer."""
    rd = read_image(image, engines)
    out = analyse(rd.result, rd.provenance)
    out.update(
        engine=rd.engine,
        engine_model=rd.provenance.model if rd.provenance else None,
        engine_notes=rd.notes,
        seconds=round(rd.seconds, 2),
        checks=[rd.check] if rd.check else [],
        result=rd.result,
    )
    return out


def _slope(poly) -> list[float]:
    """Slope of a text line's top edge, from its 4-point polygon; only wide lines (short ones give noise)."""
    try:
        (ax, ay), (bx, by), _, (dx, dy) = [(float(p[0]), float(p[1])) for p in poly]
    except (TypeError, ValueError):
        return []
    width, height = bx - ax, math.hypot(dx - ax, dy - ay)
    if width <= 2 * max(1.0, height):
        return []
    s = (by - ay) / width
    return [s] if abs(s) < 0.15 else []  # more than ~8 degrees: not a tilt, ignore


def reading_order(words: list[OcrWord], slope: float = 0.0) -> list[OcrWord]:
    """Group boxes into rows (vertical centres within half a line height), then left to right.
    slope: the page tilt (dy/dx); centres are corrected by it so a tilted row stays one row."""
    if not words:
        return []

    def cy(w):
        return (w.bbox[1] + w.bbox[3]) / 2 - slope * (w.bbox[0] + w.bbox[2]) / 2

    ws = sorted(words, key=cy)
    rows: list[list[OcrWord]] = [[ws[0]]]
    for w in ws[1:]:
        last = rows[-1][-1]
        h = max(1, min(last.bbox[3] - last.bbox[1], w.bbox[3] - w.bbox[1]))
        if abs(cy(w) - cy(last)) <= h / 2:
            rows[-1].append(w)
        else:
            rows.append([w])
    return [w for row in rows for w in sorted(row, key=lambda w: w.bbox[0])]


# ------------------------------------------------------------------ field rules (provenance "ocr_rules")

UTR_LABEL = re.compile(
    r"\b(utr|upi\s*ref|ref(erence)?\s*(no|number|id)?|rrn|upi\s*transaction\s*id|"
    r"transaction\s*id|txn\s*id)\b",
    re.I,
)
UTR_VALUE = re.compile(r"(?<!\d)(\d{12})(?!\d)")  # UPI / IMPS reference (RRN): 12 digits
# NEFT UTR: 16 = 4-letter bank code + N + 11 (e.g. SBINN26350123456); RTGS UTR: 22 = bank code + R + 17.
# Only taken next to a UTR label. An IFSC is 11 characters, so it never matches.
UTR_ALNUM = re.compile(r"(?<![A-Z0-9])([A-Z]{4}N[A-Z0-9]{11}|[A-Z]{4}R[A-Z0-9]{17})(?![A-Z0-9])")
UTR_ALNUM_OTHER = re.compile(r"(?<![A-Z0-9])([A-Z0-9]{16,22})(?![A-Z0-9])")  # other bank formats: check=True
CURRENCY = r"(?:₹|rs\.?|inr|\u20b9|" + indic.RUPEE_BEFORE + r")"  # रु. / रू. / రూ. are written before it too
# The mark must start its word: "INR" inside an RTGS UTR ("SBINR5202...", bank code + R) is not a currency.
AMOUNT_WITH_CURRENCY = re.compile(r"(?<![A-Za-z0-9])" + CURRENCY + r"\s*([0-9][0-9,]*(?:\.\d{1,2})?)", re.I)
# The group commas misread as dots: 'Rs30.000.00', 'Rs 1.23.456.00' (paise always last, two digits)
AMOUNT_DOTTED = re.compile(r"(?<![A-Za-z0-9])" + CURRENCY + r"\s*(\d{1,3}(?:\.\d{2,3})+\.\d{2})(?![\d.])", re.I)
AMOUNT_LABEL = re.compile(r"\b(amount|paid|debited|credited|sent|received|total)\b", re.I)
# "Avl Bal Rs 9,500.00", "शेष राशि ₹42,180.00": a balance is never the payment amount
BALANCE_LABEL = re.compile(r"\b(?:avl|available|closing|ledger|clear)?\.?\s*bal(?:ance)?\b|" + indic.BALANCE.pattern, re.I)
# Bengali and Hindi can write the currency after the number: "3,200.00 টাকা", "15,000 रुपये"
AMOUNT_RUPEE_AFTER = re.compile(r"(?<![\d,.])([0-9][0-9,]*(?:\.\d{1,2})?)\s*(?:" + indic.RUPEE_AFTER.pattern + r")")
# A lone symbol before the number on a line of its own: the big "₹5,000" of a payment screen whose ₹ was
# misread (seen: "天5,000", "<48,500"). The number must look like an amount (comma groups or paise), and the
# symbol may not be + or - (seen: "+919876543210", a phone number). A leading DIGIT is never stripped:
# "25,000" may be real or a misread ₹5,000.
AMOUNT_SHAPE = r"([0-9]{1,3}(?:,[0-9]{2,3})+(?:\.\d{1,2})?|[0-9]+\.\d{2})"
AMOUNT_ODD_SIGN = re.compile(r"^\s*([^\w\s,.+\-]|[^\x00-\x7f]|[Zz%])\s*" + AMOUNT_SHAPE + r"\s*$")
AMOUNT_BARE = re.compile(r"(?<![\d@])" + AMOUNT_SHAPE + r"(?!\d)")
VPA = re.compile(r"\b([a-z0-9][a-z0-9._\-]{1,}@[a-z][a-z0-9]{1,})\b", re.I)
MASK = r"(?:(?<![a-z0-9])x{2,}|(?=[.*•·∙●…]*[*•·∙●…])[.*•·∙●…]{2,}|…|\.{3})"  # XX4821, ••••4821, …·5139, …4103, ...4821
ACCOUNT = re.compile(r"(" + MASK + r"\s?\d{3,6}(?!\d)|\ba/?c\s*(?:no\.?)?\s*[x*]*\d{3,6}(?!\d))", re.I)
# OCR reads the o of "Account No" as a zero ("Acc0unt N0", seen on a chat picture): still an account, never a UTR
FULL_ACCOUNT = re.compile(r"\b(?:acc[o0]unt|a/?c)\s*(?:n[o0]|number)?\.?\s*:?\s*(\d{9,18})(?!\d)", re.I)
IFSC = re.compile(r"(?<![A-Z])([A-Z]{4}0[A-Z0-9]{6})(?![A-Z0-9])")
NAME = re.compile(r"\bname\s*:\s*(.+)", re.I)
PHONE = re.compile(r"\+91[\s\-]?\d{5}[\s\-]?\d{5}(?!\d)|(?<!\d)[6-9]\d{4}[\s\-]?\d{5}(?!\d)")
PAYEE_LABEL = re.compile(r"\b(to|paid\s*to|sent\s*to|beneficiary|payee|credited\s*to)\b", re.I)
PAYER_LABEL = re.compile(r"\b(from|debited\s*from|paid\s*by|sender|payer|sent\s*by|debit\s*(?:account|a/?c))\b", re.I)
PAYEE_ANY = re.compile(PAYEE_LABEL.pattern + "|" + indic.PAYEE.pattern, re.I)  # + प्राप्तकर्ता, लाभार्थी ...
PAYER_ANY = re.compile(PAYER_LABEL.pattern + "|" + indic.PAYER.pattern, re.I)  # + खाते से ...
SMS_SENDER = re.compile(r"\b[A-Z]{2}-[A-Z0-9]{5,9}\b")  # AD-SBIALERT, AX-AXISBK, VM-HDFCBK
# An OTP message (a notification over a receipt, or an OTP SMS) is never a payment record: "OTP" with its code
OTP_WORD = re.compile(r"\bOTP\b|one[\s-]*time\s*pass(?:word|code)|" + indic.OTP.pattern, re.I)
OTP_CODE = re.compile(r"(?:\bOTP\b|\bis|" + indic.OTP.pattern + r")\s*:?\s*\d{4,8}\b(?![.,]\d)", re.I)

# Status of the payment, from the words on screen (checked in this order; failed screens often say
# "it will be refunded", so a future refund is not a reversal).
STATUS_WORDS = [
    ("failed", re.compile(r"\b(failed|failure|declined|unsuccessful|rejected)\b", re.I)),
    (
        "reversed",
        re.compile(r"(?<!will be )\b(reversed|reversal|refunded|refund\s*(?:of|credited)|upi-?rev|upi-?ret)\b", re.I),
    ),
    ("pending", re.compile(r"\b(pending|processing|in\s*progress|awaiting)\b", re.I)),
    ("success", re.compile(r"\b(successful|success|completed|debited|credited|withdrawn|paid|sent|received)\b", re.I)),
]
# UPI/DR/435281902847/NAME, "Paid to Pooja N · UPI Ref 435241100772" (matched with spaces removed)
STATEMENT_REF = re.compile(r"(?<![a-z])(?:UPI|IMPS|NEFT|RTGS|ATM).*?(?<!\d)(\d{12})(?!\d)", re.I)
# -48,500.00 / +₹15,000 / -天42,000 (₹ misread) / Rs 500.00 Dr
SIGNED_AMOUNT = re.compile(
    r"^\s*([+\-−])?\s*(?:" + CURRENCY + r"|[^\w\s,.+\-]|[^\x00-\x7f])?\s*" + AMOUNT_SHAPE + r"\s*(cr|dr)?\s*$", re.I
)

MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"  # "Sept" matches via the [a-z]* after it
MONTH_NO = {m: i + 1 for i, m in enumerate(MONTHS.split("|"))}
DATE_PATTERNS = [
    re.compile(r"(\d{1,2})[\s\-]*(" + MONTHS + r")[a-z]*[\s\-,]*(\d{4}|\d{2})(?!\d)", re.I),  # 18 Dec 2026, 16-Dec-26
    re.compile(r"(" + MONTHS + r")[a-z]*\s*(\d{1,2})(?:,\s*|\s+)(\d{4})(?!\d)", re.I),  # Dec 18, 2026 (not Nov202610)
    re.compile(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})"),  # 18/12/2026
]
TIME = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([ap]\.?\s?m\.?)?", re.I)


from sakshya_trail.common import UPI_HANDLES, cut_handle  # noqa: E402,F401 - kept here for callers


def _field(value, w: OcrWord, why: str, check: bool = False) -> dict:
    """check=True: the rule is unsure even if OCR confidence is high; the officer should look."""
    return {
        "value": value,
        "line": w.text,
        "bbox": list(w.bbox),
        "conf": w.conf,
        "rule": why,
        "check": check or w.conf < LOW_CONF,
    }


def _paise(s: str) -> int | None:
    s = s.replace(",", "")
    try:
        whole, _, frac = s.partition(".")
        return int(whole) * 100 + int((frac + "00")[:2]) if whole else None
    except ValueError:
        return None


def _near(words: list[OcrWord], i: int, k: int = 2) -> list[OcrWord]:
    """The line itself, then the next k lines (values often sit just under or beside their label)."""
    return words[i : i + 1 + k]


def _no_phones(text: str) -> str:
    return PHONE.sub(" ", text)


def classify(words: list[OcrWord]) -> tuple[str, str]:
    """What kind of screenshot this is: sms_alert | payment_app | chat_instruction | unknown (with the reason).
    The kind decides which rules run: a chat telling the victim where to pay has no UTR, amount or time."""
    text = "\n".join(w.text for w in words)
    low = text.lower()
    has_ref = any(UTR_LABEL.search(w.text) or indic.REFERENCE.search(w.text) for w in words)
    refs = {m.group(1) for w in words if (m := STATEMENT_REF.search(w.text.replace(" ", "")))}
    amounts = sum(1 for w in words if SIGNED_AMOUNT.match(w.text))
    if len(refs) >= 2 and amounts >= 2:
        return "transaction_list", f"{len(refs)} statement lines (UPI/IMPS/... with a 12-digit reference) and amounts"
    done = re.search(
        r"(payment|transaction|transfer|money\s*sent)\s*(successful|completed|failed|pending|declined|"
        r"processing)",
        low,
    )
    if (
        not has_ref
        and not done
        and (
            IFSC.search(text.upper())
            or FULL_ACCOUNT.search(text)
            or re.search(r"send\s*(the\s*)?money|pay\s*(to|on|in)\s*this", low)
            or (VPA.search(text) and re.search(r"\b(pay|send|transfer)\b", low))
        )
    ):
        return "chat_instruction", "a UPI ID / account and 'pay / send' with no transaction reference"
    verb = re.search(r"debited|credited|withdrawn|withdrawal", low) or indic.DEBIT.search(text) or indic.CREDIT.search(text)
    if verb and (re.search(r"avl\.?\s*bal|available\s*bal", low) or indic.BALANCE.search(text) or SMS_SENDER.search(text)):
        return "sms_alert", "debited/credited/withdrawn with a balance or an SMS sender ID"
    if SMS_SENDER.search(text) and (UTR_VALUE.search(_no_phones(text)) or ACCOUNT.search(text)):
        return "sms_alert", "SMS sender ID with a reference or account (words not read, e.g. Hindi)"
    if done or re.search(r"upi\s*transaction\s*id|utr|upi\s*ref|paid\s*to|txn\s*id", low) or indic.REFERENCE.search(text):
        return "payment_app", "payment status message or a transaction-ID label"
    return "unknown", "none of the known layouts"


_INDIC_STATUS = dict(indic.STATUS)  # असफल / विफल, रिफंड, लंबित / పెండింగ్, सफल ...
# as in English ("debited" is a done payment): डेबिट किए गए, जमा किए गए ...
_INDIC_STATUS["success"] = re.compile("|".join(p.pattern for p in (_INDIC_STATUS["success"], indic.DEBIT, indic.CREDIT)))


def find_status(words: list[OcrWord]):
    for status, pat in STATUS_WORDS:
        for w in words:
            if m := pat.search(w.text) or _INDIC_STATUS[status].search(w.text):
                return _field(status, w, f"the word '{m.group(0)}'")
    return None


def find_rows(words: list[OcrWord]) -> list[dict]:
    """Statement / history list: each line with a 12-digit reference, paired with the amount whose box is
    vertically closest (amounts sit at the right of the row). Every row is flagged for checking."""
    amts = [w for w in words if SIGNED_AMOUNT.match(w.text)]
    rows, used = [], set()
    for w in words:
        m = STATEMENT_REF.search(w.text.replace(" ", ""))
        if not m:
            continue
        cy = (w.bbox[1] + w.bbox[3]) / 2
        best = min(
            (a for a in amts if id(a) not in used), default=None, key=lambda a: abs((a.bbox[1] + a.bbox[3]) / 2 - cy)
        )
        amount = None
        if best is not None:
            used.add(id(best))
            amount = _paise(SIGNED_AMOUNT.match(best.text).group(2))
        sign = SIGNED_AMOUNT.match(best.text).group(1) if best is not None else None
        rows.append(
            {
                "utr": m.group(1),
                "amount_paise": amount,
                "direction": "debit"
                if sign in ("-", "−") or "/DR/" in w.text.upper()
                else "credit"
                if sign == "+" or "/CR/" in w.text.upper()
                else None,
                "line": w.text,
                "amount_line": best.text if best is not None else None,
                "conf": min(w.conf, best.conf) if best is not None else w.conf,
                "check": True,
            }
        )
    return rows


def _find_utr(words, allow_unlabelled=True):
    for i, w in enumerate(words):
        if UTR_LABEL.search(w.text) or indic.REFERENCE.search(w.text):  # UPI संदर्भ संख्या
            for v in _near(words, i):
                t = v.text.replace(" ", "")
                if m := UTR_VALUE.search(t):
                    return _field(m.group(1), v, "12 digits next to a UTR / reference label")
                if m := UTR_ALNUM.search(t):           # the strict NEFT/RTGS shape: also after "Ref No" (B15)
                    return _field(m.group(1), v, "NEFT (16) / RTGS (22) UTR next to a UTR / reference label")
                if re.search(r"utr", w.text, re.I):
                    if (m := UTR_ALNUM_OTHER.search(t)) and len(re.findall(r"\d", m.group(1))) >= 8:
                        return _field(
                            m.group(1), v, "16-22 letters/digits next to a UTR label (unknown format)", check=True
                        )
    if allow_unlabelled:
        for w in words:
            m = UTR_VALUE.search(_no_phones(w.text).replace(" ", ""))
            if m:
                return _field(m.group(1), w, "a 12-digit number (no label found)", check=True)
    return None


WHOLE_AMOUNT = re.compile(r"^\s*(?:" + CURRENCY + r")?\s*" + AMOUNT_SHAPE + r"\s*$", re.I)


def _same_text(a: OcrWord, b: OcrWord) -> bool:
    """Two boxes on one line that overlap sideways: one reading of the same text (PaddleOCR can read a big amount
    as "Rs 2" and "20,000.00", the 2 twice). Never two texts to join."""
    ax0, ay0, ax1, ay1 = a.bbox
    bx0, by0, bx1, by1 = b.bbox
    across = min(ax1, bx1) - max(ax0, bx0)
    down = min(ay1, by1) - max(ay0, by0)
    return across > 0 and down > 0.5 * min(ay1 - ay0, by1 - by0)


def _is_balance(words, w: OcrWord, start: int) -> bool:
    """The number at position start of line w is a balance, not the payment: a balance word before it on its
    line ("Avl Bal Rs 9,500.00", "शेष राशि ₹42,180.00"), or the number starts its line and the line before is a
    balance label with no amount of its own ("शेष राशि" / "₹42,180.00")."""
    head = w.text[:start]
    if BALANCE_LABEL.search(head):
        return True
    if re.sub(CURRENCY, "", head, flags=re.I).strip(" :.-*"):
        return False
    i = next((k for k, v in enumerate(words) if v is w), 0)
    if i == 0:
        return False
    prev = words[i - 1].text
    return bool(BALANCE_LABEL.search(prev)) and not (AMOUNT_WITH_CURRENCY.search(prev) or AMOUNT_BARE.search(prev))


_GROUPED = re.compile(r"\d{1,2}(?:,\d{2})*,\d{3}(?:\.\d{1,2})?|\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?")


def _grouping_ok(number: str) -> bool:
    """Commas in Indian (1,00,000) or Western (100,000) places only. '30,000,00' is a misread decimal point
    (Tesseract on ₹३०,०००.००): taken as written it would be Rs 30 lakh, so it is never read."""
    return "," not in number or bool(_GROUPED.fullmatch(number))


def _amount_label(text: str) -> bool:
    return bool(AMOUNT_LABEL.search(text) or indic.AMOUNT.search(text) or indic.DEBIT.search(text)
                or indic.CREDIT.search(text))


def _find_amount(words):
    for w in words:
        d = AMOUNT_DOTTED.search(w.text)
        if d and not _is_balance(words, w, d.start()):  # 'Rs30.000.00' (a blurred photo): read as 'Rs30', a wrong value
            return _field(_paise(re.sub(r"\.(?=\d+\.)", ",", d.group(1))), w,
                          "number after ₹ / Rs / INR with its commas read as dots", check=True)
        m = next((x for x in AMOUNT_WITH_CURRENCY.finditer(w.text)
                  if not _is_balance(words, w, x.start()) and _grouping_ok(x.group(1))), None)
        if m and _paise(m.group(1)):
            if not re.fullmatch(AMOUNT_SHAPE, m.group(1)):     # "Rs 2": short; a whole amount may overlap it
                whole = [(v, _paise(x.group(1))) for v in words
                         if v is not w and _same_text(v, w) and (x := WHOLE_AMOUNT.match(v.text))]
                if len({p for _, p in whole}) > 1:
                    return None                              # two whole amounts on one reading disagree: never guess
                if whole:
                    v, p = whole[0]
                    return _field(p, v, f"whole amount in the box overlapping '{w.text.strip()}'")
            return _field(_paise(m.group(1)), w, "number after ₹ / Rs / INR")
        a = next((x for x in AMOUNT_RUPEE_AFTER.finditer(w.text)
                  if not _is_balance(words, w, x.start()) and _grouping_ok(x.group(1))), None)
        if a and _paise(a.group(1)):
            return _field(_paise(a.group(1)), w, "number before रुपये / টাকা (the currency after the number)")
    for w, nxt in zip(words, words[1:], strict=False):
        if re.fullmatch(r"\s*" + CURRENCY + r"\s*", w.text, re.I) and (
            m := re.fullmatch(r"\s*" + AMOUNT_SHAPE + r"\s*", nxt.text)
        ) and not _is_balance(words, w, 0) and _grouping_ok(m.group(1)):
            return _field(_paise(m.group(1)), nxt, f"number in the box after '{w.text.strip()}'")
    for w in words:
        m = AMOUNT_ODD_SIGN.match(_no_phones(w.text))
        if m and _paise(m.group(2)) and not _is_balance(words, w, m.start(2)) and _grouping_ok(m.group(2)):
            return _field(_paise(m.group(2)), w, f"number after '{m.group(1)}', probably a misread ₹", check=True)
    for i, w in enumerate(words):
        if _amount_label(w.text):
            for v in _near(words, i):
                m = AMOUNT_BARE.search(v.text)
                if m and _paise(m.group(1)) and not _is_balance(words, v, m.start()) and _grouping_ok(m.group(1)):
                    return _bare_amount(m.group(1), v)
    return None


INDIAN = re.compile(r"\d{1,2}(?:,\d{2})*,\d{3}(?:\.\d{1,2})?|\d{1,3}(?:\.\d{1,2})?|\d+\.\d{2}")


def _bare_amount(text: str, v: OcrWord) -> dict:
    """A number with no ₹ before it. Indian apps group lakhs as 7,48,500: three digits before the thousands comma
    ('748,500') means the first digit is not the number's. A leading 2 or 7 is how OCR reads a ₹ (Tesseract,
    samples/phonepe_01.jpg): dropped, and flagged. Any other such number is kept as read, and flagged."""
    if INDIAN.fullmatch(text):
        return _field(_paise(text), v, "amount-shaped number next to an amount label")
    # text[1] != "0": '200,000' is not '₹00,000' (that would be read as ₹0, a wrong value); it is kept as read below
    if text[0] in "27" and text[1] != "0" and INDIAN.fullmatch(text[1:]) and "," in text[1:]:
        return _field(_paise(text[1:]), v, f"number after a leading '{text[0]}', probably a misread ₹", check=True)
    return _field(_paise(text), v, "amount-shaped number next to an amount label, not in Indian grouping",
                  check=True)


def _same_row_right(words, w: OcrWord) -> list[OcrWord]:
    """Boxes on the label's own row, to its right, nearest first: on a tilted photo OCR can give the value before
    its label (UV01 V3_photo.jpg: 'ICICIBank…4103' came just before 'From')."""
    x0, y0, x1, y1 = w.bbox
    mid = (y0 + y1) / 2
    row = [v for v in words if v is not w and v.bbox[0] >= x1 - 5 and v.bbox[1] <= mid <= v.bbox[3]]
    return sorted(row, key=lambda v: v.bbox[0])


def _find_party(words, label: re.Pattern, skip: set[str]):
    for i, w in enumerate(words):
        if lm := label.search(w.text):
            if not w.text[lm.end():].strip():           # the label alone on its line: its row first (B13)
                for v in _same_row_right(words, w):
                    for pat in (VPA, ACCOUNT):
                        m = pat.search(v.text)
                        if m and m.group(1).lower() not in skip:
                            return _field(m.group(1), v, f"UPI ID / account on the row of '{lm.group(0)}'")
            for v in _near(words, i, 3):  # 3: a long name can be split into two boxes
                text = v.text[lm.end() :] if v is w else v.text  # on the label's line: only after the label
                for pat in (VPA, ACCOUNT):
                    m = pat.search(text)
                    if m and m.group(1).lower() not in skip:
                        return _field(m.group(1), v, f"UPI ID / account next to '{lm.group(0)}'")
    return None


def _sms_account(words, verb: str, said: str):
    """Bank SMS: 'Your A/c XXXXXX4821 has been debited ...' - the account is the subject of the verb,
    within two lines before it (the sentence wraps) or the line after."""
    for i, w in enumerate(words):
        if re.search(verb, w.text, re.I):
            for v in [w] + words[max(0, i - 2) : i][::-1] + words[i + 1 : i + 2]:
                m = ACCOUNT.search(v.text)
                if m:
                    return _field(m.group(1), v, f"the account that was {said} (bank SMS)")
    return None


def _find_ts(words):
    for i, w in enumerate(words):
        for n, pat in enumerate(DATE_PATTERNS):
            m = pat.search(w.text)
            if not m:
                continue
            try:
                if n == 0:
                    day, mon, year = int(m.group(1)), m.group(2)[:3].lower(), int(m.group(3))
                    month = MONTH_NO[mon]
                    year += 2000 if year < 100 else 0
                elif n == 1:
                    mon, day, year = m.group(1)[:3].lower(), int(m.group(2)), int(m.group(3))
                    month = MONTH_NO[mon]
                else:
                    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
                    year += 2000 if year < 100 else 0
                if not 2000 <= year <= 2100:              # "Nov 20, 2610" from a glued "6Nov202610:41" (B14)
                    continue
                hh = mm = ss = 0
                src = w
                # time: on the date's own line first, then the line after, then the line before
                # (not further up, where the phone's status-bar clock sits)
                neighbours = [w] + words[i + 1 : i + 2] + words[max(0, i - 1) : i]
                for v in neighbours:
                    t = TIME.search(v.text[m.end() :] if v is w else v.text)
                    if t:
                        hh, mm, ss = int(t.group(1)), int(t.group(2)), int(t.group(3) or 0)
                        ap = (t.group(4) or "").lower().replace(".", "").replace(" ", "")
                        hh = hh % 12 + (12 if ap == "pm" else 0) if ap else hh
                        break
                return _field(
                    datetime(year, month, day, hh, mm, ss, tzinfo=IST).isoformat(),
                    src,
                    "date (and time if found nearby), read as IST",
                )
            except (ValueError, IndexError):
                continue
    return None


def extract_extras(words: list[OcrWord]) -> dict:
    """Not scored, but useful to the officer: full account, IFSC and name (mainly from chat instructions)."""
    text = "\n".join(w.text for w in words)
    out = {}
    if m := FULL_ACCOUNT.search(text):
        out["payee_account"] = m.group(1)
    if m := IFSC.search(text.upper()):
        out["ifsc"] = m.group(1)
    for w in words:
        if m := NAME.search(w.text):
            out["payee_name"] = m.group(1).strip()
            break
        if (m := re.match(r"^\s*to\s*:\s*([^@\d]+)$", w.text, re.I)) and len(m.group(1).strip()) > 2:
            out["payee_name"] = m.group(1).strip()
            break
    return out


def analyse(result: OcrResult, provenance: Provenance | None = None) -> dict:
    """kind of screenshot + the five fields + extras. Fields are None when not shown; rules never guess.
    provenance: the engine that read the lines; copied onto every value found (and every list row)."""
    out = _analyse(result)
    if provenance is not None:
        p = provenance.model_dump(mode="json")
        for f in [*out["fields"].values(), out["status_field"], *(out["rows"] or [])]:
            if f is not None:
                f["provenance"] = p
    return out


_AT_GAP = re.compile(r"\s*@\s*")


def _joined_at(words: list[OcrWord]) -> list[OcrWord]:
    """A UPI ID never holds a space, but OCR often splits one at the '@' ("geeta.1 @okicici"): join it."""
    return [w.model_copy(update={"text": _AT_GAP.sub("@", w.text)}) if "@" in w.text else w for w in words]


def _drop_otp(words: list[OcrWord]) -> list[OcrWord]:
    """Set aside an OTP message: a line with "OTP" whose code ("is 482913", "OTP: 4821") is on it or on the next
    line, with that next line. Its "Rs 500" and its sender ID were read as the payment (gptimg_hard/
    notification_overlap.jpg: an OTP banner over a Rs 6,400 receipt gave Rs 500 and "bank SMS"). A bank SMS that
    only warns "never share your OTP" has no code, so it keeps every line."""
    out, skip = [], set()
    for i, w in enumerate(words):
        if i in skip:
            continue
        if OTP_WORD.search(w.text):
            if OTP_CODE.search(w.text):
                continue
            if i + 1 < len(words) and OTP_CODE.search(words[i + 1].text):
                skip.add(i + 1)
                continue
        out.append(w)
    return out


def _indian_text(words: list[OcrWord], raw_of: dict[str, tuple[str, str | None]]) -> list[OcrWord]:
    """Indian-language lines: one spelling per word (NFC, no zero-width joiners) and 0-9 for native digits
    (०-९, ০-৯, ౦-౯ ...), month names as Jan-Dec inside a date. raw_of keeps, for each changed line, the text
    as read and the script of its converted digits (None: only words changed)."""
    out = []
    for w in words:
        text, script = indic.ascii_digits(indic.clean(w.text))
        text = indic.months_to_english(text)  # "9 दिसंबर 2026" -> "9 Dec 2026"
        if text != w.text:
            raw_of[text] = (w.text, script)
        out.append(w if text == w.text else w.model_copy(update={"text": text}))
    return out


def _flag_converted(found: list[dict | None], raw_of: dict[str, tuple[str, str | None]]) -> None:
    """A value read from native digits keeps its line as read and is always checked by the officer: readers
    without that script turn native digits into wrong Latin ones (measured 23 Dec: ₹१५,५०० read as ₹94,400)."""
    for f in found:
        if f and f.get("line") in raw_of:
            raw, script = raw_of[f["line"]]
            f["line"] = raw                   # the line as read is the evidence
            if not script:
                continue
            f["check"] = True
            if "rule" in f:
                f["rule"] += f"; digits read in {script} script and shown as 0-9: compare with the picture"


def _analyse(result: OcrResult) -> dict:
    raw_of: dict[str, tuple[str, str | None]] = {}
    ws = _drop_otp(_indian_text(_joined_at(result.words), raw_of))
    result = result.model_copy(update={"words": ws, "text": "\n".join(w.text for w in ws)})
    kind, why = classify(ws)
    status, rows = None, None
    if kind == "chat_instruction":
        # instructions, not a payment: only the beneficiary. No UTR, amount, payer or time can be in it.
        vpa = next(((w, m) for w in ws if (m := VPA.search(w.text))), None)
        acct = next(((w, m) for w in ws if (m := FULL_ACCOUNT.search(w.text))), None)
        if vpa:
            payee = _field(vpa[1].group(1), vpa[0], "UPI ID given in the instructions")
        elif acct:
            payee = _field("acct:" + acct[1].group(1), acct[0], "account number given in the instructions")
        else:
            payee = None
        fields = {"utr": None, "amount_paise": None, "payer": None, "payee": payee, "ts": None}
    elif kind == "transaction_list":
        # many payments on one screen: no single set of fields; each row is listed for the officer to pick
        rows = find_rows(ws)
        fields = {"utr": None, "amount_paise": None, "payer": None, "payee": None, "ts": None}
        status = _field("success", ws[0], "lines in a statement are posted transactions", check=True) if ws else None
    else:
        payee = _find_party(ws, PAYEE_ANY, set())
        payer = _find_party(ws, PAYER_ANY, {payee["value"].lower()} if payee else set())
        if kind == "sms_alert":
            low = result.text.lower()
            debit = re.search("debited|withdrawn", low) or indic.DEBIT.search(result.text)
            credit = "credited" in low or indic.CREDIT.search(result.text)
            if payer is None and debit:
                payer = _sms_account(ws, "debited|withdrawn|" + indic.DEBIT.pattern, "debited")
            elif payee is None and credit and not debit:
                payee = _sms_account(ws, "credited|" + indic.CREDIT.pattern, "credited")
        if kind == "payment_app" and payee is None:
            # the "To" label can be cut off or misread; a receipt's one UPI ID that is not the payer is the payee
            payer_v = (payer or {}).get("value", "").lower()
            vpas = {
                m.group(1).lower(): (w, m) for w in ws if (m := VPA.search(w.text)) and m.group(1).lower() != payer_v
            }
            if len(vpas) == 1:
                w, m = next(iter(vpas.values()))
                payee = _field(m.group(1), w, "the only UPI ID on the receipt (no 'To' label read)", check=True)
        status = find_status(ws)
        fields = {
            "utr": _find_utr(ws),
            "amount_paise": _find_amount(ws),
            "payer": payer,
            "payee": payee,
            "ts": _find_ts(ws),
        }
    for k in ("payer", "payee"):
        f = fields.get(k)
        if f and cut_handle(str(f.get("value") or "")):
            fields[k] = None                  # a UPI ID cut off at the picture's edge: unread beats wrong
    if raw_of:
        _flag_converted([*fields.values(), status, *(rows or [])], raw_of)
    return {
        "kind": kind,
        "kind_why": why,
        "status": status["value"] if status else None,
        "status_field": status,
        "fields": fields,
        "rows": rows,
        "extras": extract_extras(ws),
    }


def extract_fields(result: OcrResult) -> dict:
    """The five payment fields only (see analyse for the kind and extras)."""
    return analyse(result)["fields"]


# ------------------------------------------------------------------ setup helpers (setup.ps1, run_demo.ps1)

SELFTEST_IMAGE = Path(__file__).resolve().parents[1] / "data" / "ocr" / "samples" / "gpay_01.jpg"


def selftest(image: Path = SELFTEST_IMAGE, engines: tuple[str, ...] = ("paddleocr",)) -> tuple[bool, str]:
    """Read one known sample offline and compare the fields with its truth entry."""
    import json

    truth = json.loads((image.parent / "truth.json").read_text(encoding="utf-8"))["samples"]
    want = next(t for t in truth if t["file"] == image.name)
    res = read_and_analyse(image, engines)
    if res["engine"] is None:
        return False, "no engine could read it: " + "; ".join(res["engine_notes"])
    got = {k: (v["value"] if v else None) for k, v in res["fields"].items()}
    ok = got["utr"] == want["utr"] and got["amount_paise"] == want["amount_paise"]
    return (
        ok,
        f"{res['engine_model']}: {image.name} utr {got['utr']}, amount_paise {got['amount_paise']}, {res['seconds']} s",
    )


if __name__ == "__main__":
    import sys

    if "--download" in sys.argv:
        for d in download_models():
            print("model ready:", d)
    if "--selftest" in sys.argv:
        engine = sys.argv[sys.argv.index("--selftest") + 1] if len(sys.argv) > sys.argv.index("--selftest") + 1 else ""
        ok, msg = selftest(engines=(engine,) if engine in ENGINES else ("paddleocr",))
        print(("PASS " if ok else "FAIL ") + msg)
        sys.exit(0 if ok else 1)
