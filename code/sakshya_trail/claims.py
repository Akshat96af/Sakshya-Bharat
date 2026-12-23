"""Screenshots in a case: what each picture claims, checked against the payments; never used as a payment.

    claims.read_screenshot(ev, data, case_id) -> (ScreenReading, [claim Observation], [check dict])
    claims.current(store)                     -> claim observations with the officer's decisions applied
    claims.run(store, transfers)              -> [Check]   (group "claims": CLAIM_MISMATCH, CLAIM_NOT_FOUND,
                                                           UTR_CLAIMED_TWICE, PICTURE_REUSED)
    claims.supports(store, transfers)         -> {transfer_id: [obs_id]}  (claims that agree with a payment)

A picture never stops the case (D-23):
- a broken, huge or odd file is a check before any OCR (picture_problem);
- PaddleOCR runs in its own process (ocr_worker) with a time limit per picture, so a crash or a hang cannot take
  the app down; then Tesseract; then a check asking the officer to type the payment (the officer form);
- what an engine read is cached by sha256 + engine + engine version (CACHE_DIR), so a picture is read once per
  engine version; the field rules (ocr.analyse) run again on every reading, so a rule change needs no new OCR;
- the signs of editing (authentic.signs, WP2) are looked for on every reading, fresh or cached, and cached under a key
  that holds the OCR lines and the versions of authentic.py and ocr.py: one PICTURE_EDIT_SIGNS warn check per
  picture with signs (reasons to look closer, never proof; no money figure changes).
Claims come from uv's ocr_claims.py and claims.py (branch uv, 42d40d3), reworked: the cache, the limits, the
worker process, the ScreenReading record (CONTRACTS v2.3) and the officer's decisions.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import json
import os
import re
import subprocess
import time
import warnings
from collections import Counter
from datetime import datetime, timedelta
from importlib import util as importlib_util
from pathlib import Path

from sakshya_trail import ocr, progress, vlm
from sakshya_trail.common import dhash, hamming, make_check, source_of
from sakshya_trail.contracts import (
    Check,
    CheckCode,
    CheckStage,
    DecisionAction,
    DecisionTargetType,
    Evidence,
    Observation,
    ObservationKind,
    OcrResult,
    Provenance,
    ProvenanceMethod,
    ScreenLayout,
    ScreenReading,
    ScreenStatus,
    Severity,
    Source,
    TimeRef,
    Transfer,
    TxnStatus,
)
from sakshya_trail.fmt import fmt_rs, fmt_when
from sakshya_trail.intake import IMAGE_SUFFIXES
from sakshya_trail.ocr_worker import OcrWorker, WorkerFailed

MAX_BYTES = 25 * 1024 * 1024       # a phone screenshot is well under 2 MB; a photo of a screen under 10 MB
MAX_PIXELS = 40_000_000            # 40 megapixels; larger pictures are refused before decoding (no memory blow-up)
MIN_SIDE = 40                      # pixels; smaller is an icon or a thumbnail, not a readable screenshot
FORMATS = ("PNG", "JPEG", "WEBP", "BMP", "GIF", "TIFF")  # the only openers tried; MPO (camera JPEG) opens as JPEG
WINDOW = timedelta(minutes=10)     # a claim with no UTR matches a payment of the same amount this close in time
CACHE_DIR = Path(os.environ.get("SAKSHYA_OCR_CACHE") or Path(__file__).resolve().parents[1] / "data" / "runs"
                 / "ocr_cache")
RULES_VERSION = hashlib.sha256(Path(ocr.__file__).read_bytes()).hexdigest()[:12]   # changes when ocr.py changes
# the signs of editing (authentic.py) are cached under a key that holds this: it changes when authentic.py changes
SIGNS_VERSION = hashlib.sha256(Path(__file__).with_name("authentic.py").read_bytes()).hexdigest()[:12]
FIELD_WORDS = {"utr": "UTR", "amount_paise": "amount", "payer": "payer", "payee": "payee", "ts": "date and time"}
KIND_WORDS = {"payment_app": "payment app receipt", "sms_alert": "bank SMS", "chat_instruction": "chat message",
              "transaction_list": "list of payments", "unknown": "picture"}
STATUS = {"success": TxnStatus.ok, "failed": TxnStatus.failed, "reversed": TxnStatus.reversed,
          "pending": TxnStatus.ok}
FORM_FIELDS = ("utr", "amount_paise", "ts", "payer", "payee")

READ_MODE = "bytes-checked"         # the worker reads the bytes it checked against the sha256 (part of the cache key)
TESSERACT_TIMEOUT_S = 60.0         # each picture read by Tesseract, in its own worker process
_worker: OcrWorker | None = None
_tess_worker: OcrWorker | None = None
_tess_label: str | None = None


def worker() -> OcrWorker:
    """The app's PaddleOCR worker (started on the first picture; tests may put their own in with set_worker)."""
    global _worker
    if _worker is None:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _worker = OcrWorker(log_path=CACHE_DIR / "ocr_worker.log")
    return _worker


def set_worker(w: OcrWorker | None) -> None:
    global _worker
    if _worker is not None and _worker is not w:
        _worker.stop()
    _worker = w


def tess_worker() -> OcrWorker:
    """Tesseract runs in a worker process too, so a hang in it cannot freeze the app (set_tess_worker for tests)."""
    global _tess_worker
    if _tess_worker is None:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _tess_worker = OcrWorker(log_path=CACHE_DIR / "ocr_worker_tesseract.log", first_timeout=TESSERACT_TIMEOUT_S,
                                 timeout=TESSERACT_TIMEOUT_S)
    return _tess_worker


def set_tess_worker(w: OcrWorker | None) -> None:
    global _tess_worker
    if _tess_worker is not None and _tess_worker is not w:
        _tess_worker.stop()
    _tess_worker = w


# ------------------------------------------------------------------ the picture itself, before any OCR

def picture_problem(data: bytes) -> tuple[dict | None, list[str]]:
    """(problem, notes). problem is None when the picture can be read; else message, cause and what to do."""
    from PIL import Image

    if len(data) > MAX_BYTES:
        return {"message": f"is {len(data) / 1024 / 1024:,.1f} MB, too large to read as a screenshot",
                "likely_cause": "a very large photo or a file that is not a screenshot",
                "what_to_do": "Crop the payment part of the picture, or type the payment in the form."}, []
    notes: list[str] = []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            # only the allowed formats are even tried (an EPS would call Ghostscript when decoded)
            with Image.open(io.BytesIO(data), formats=FORMATS) as im:
                (w, h) = im.size
                if w * h > MAX_PIXELS:
                    return {"message": f"is {w:,} x {h:,} pixels, too large to read safely",
                            "likely_cause": "a very large photo or an image made to look like a picture",
                            "what_to_do": "Crop the payment part of the picture, or type the payment in the form."}, []
                if min(w, h) < MIN_SIDE:
                    return {"message": f"is only {w} x {h} pixels, too small to read",
                            "likely_cause": "a thumbnail or an icon, not the screenshot itself",
                            "what_to_do": "Ask for the original screenshot, or type the payment in the form."}, []
                several = bool(getattr(im, "is_animated", False))  # looks at one more frame, never counts them all
                im.load()                                        # a truncated or damaged file fails here
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return {"message": "is too large to open safely (decompression limit)",
                "likely_cause": "an image made to look small on disk but huge when opened",
                "what_to_do": "Type the payment in the form."}, []
    except Exception as e:  # noqa: BLE001 - any decoder error means: not a readable picture
        return {"message": "cannot be opened as a picture: it is not a readable PNG, JPEG, WebP, BMP, GIF or TIFF "
                           f"({type(e).__name__})",
                "likely_cause": "a damaged file, another picture format, or another kind of file with a picture's name",
                "what_to_do": "Open the file on the computer it came from; save it as PNG or JPEG and add it again, "
                              "or type the payment."}, []
    if several:
        notes.append("the picture has more than one frame; the first is read")
    return None, notes


# ------------------------------------------------------------------ OCR with the cache

def paddle_ready() -> str | None:
    """None when PaddleOCR can run here, else why not (checked without loading it)."""
    if importlib_util.find_spec("paddleocr") is None:
        return "PaddleOCR is not installed (setup.ps1 installs it)"
    missing = [n for n in (ocr.DET_MODEL, ocr.REC_MODEL) if not (ocr.model_dir(n) / "inference.yml").exists()]
    if missing:
        return f"PaddleOCR models not in {ocr.MODELS_DIR} (setup.ps1 step 6 puts them there)"
    if worker().disabled:
        return worker().disabled
    return None


def tesseract_ready() -> str | None:
    if not ocr.tesseract_cmd():
        return "Tesseract is not installed (setup.ps1 step 5 prints how)"
    return tess_worker().disabled


def _tesseract_label() -> str:
    """Tesseract's version and languages, asked once with a time limit (a program that hangs is not waited for)."""
    global _tess_label
    if _tess_label is None:
        cmd = ocr.tesseract_cmd()

        def ask(*args: str) -> str:
            try:
                done = subprocess.run([cmd, *args], capture_output=True, text=True, timeout=15,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                return (done.stdout or "") + (done.stderr or "")
            except (OSError, subprocess.TimeoutExpired):
                return ""

        version = (ask("--version").strip().splitlines() or ["tesseract ?"])[0].strip()
        langs = [x.strip() for x in ask("--list-langs").splitlines()[1:] if x.strip() in ("eng", "hin")]
        _tess_label = f"{version} ({'+'.join(sorted(langs)) or 'languages not listed'})"
    return _tess_label


def engine_label(engine: str) -> str:
    return ocr.paddle_label() if engine == "paddleocr" else _tesseract_label()


def cache_key(sha256: str, engine: str, label: str) -> str:
    return hashlib.sha256(f"{sha256}|{engine}|{label}|{READ_MODE}".encode()).hexdigest()[:40]


def _cache_get(key: str) -> dict | None:
    p = CACHE_DIR / f"{key}.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        OcrResult.model_validate(d["result"])
        return d if d.get("engine") else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _cache_put(key: str, reading: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_DIR / f"{key}.tmp"
        tmp.write_text(json.dumps(reading), encoding="utf-8")
        tmp.replace(CACHE_DIR / f"{key}.json")
    except OSError:
        pass                                                     # no cache is slower, never wrong


def _engine_key(engine: str, sha256: str) -> tuple[str | None, str | None]:
    """(why the engine cannot run here, None) or (None, the cache key of this picture's reading by it)."""
    why_not = paddle_ready() if engine == "paddleocr" else tesseract_ready()
    if why_not:
        return why_not, None
    return None, cache_key(sha256, engine, engine_label(engine))


def cached_reading(sha256: str) -> dict | None:
    """The reading ocr_reading would take from the cache for these bytes, without starting a worker; None when
    ocr_reading would read the picture (the loading bar's plan weighs such a picture as a new one)."""
    for engine in ocr.ENGINES:
        why_not, key = _engine_key(engine, sha256)
        if why_not:
            continue
        return _cache_get(key)
    return None


def worker_running() -> bool:
    """The PaddleOCR worker process is up (its model is loaded), so the next new picture has no model start. Asked
    only for the loading bar: a worker that cannot say (a test's stand-in) counts as not running."""
    try:
        return _worker is not None and _worker.pid() is not None
    except Exception:  # noqa: BLE001 - the loading bar never stops the reading
        return False


def ocr_reading(path: Path, data: bytes, sha256: str) -> tuple[dict | None, bool, str | None, list[str]]:
    """(reading, from_cache, cache_key, notes). PaddleOCR, then Tesseract, each in its own worker process that reads
    the file only if its bytes still hash to sha256; None when neither could read the picture. Each engine's reading
    is looked up in the cache first. (data, the checked bytes, is kept for callers that read without a worker.)"""
    notes: list[str] = []
    for engine in ocr.ENGINES:
        why_not, key = _engine_key(engine, sha256)
        if why_not:
            notes.append(f"{engine}: {why_not}")
            continue
        hit = _cache_get(key)
        if hit is not None:
            return hit, True, key, notes
        starting = engine == "paddleocr" and not worker_running()
        if starting:
            progress.note("model start")                 # the loading bar's note only; nothing is logged
        try:
            reading = (worker() if engine == "paddleocr" else tess_worker()).read(path, (engine,), sha256)
        except WorkerFailed as e:
            notes.append(f"{engine}: {e}")
            continue
        finally:
            if starting:
                progress.note(None)
        if not reading.get("engine"):
            notes.extend(reading.get("notes") or [f"{engine}: could not read the picture"])
            continue
        _cache_put(key, reading)
        return reading, False, key, notes
    return None, False, None, notes


# ------------------------------------------------------------------ one picture -> claims

def _bbox(b) -> tuple[int, int, int, int] | None:
    try:
        x0, y0, x1, y1 = (max(0, int(round(float(v)))) for v in b)
    except (TypeError, ValueError):
        return None
    return (x0, y0, max(x0, x1), max(y0, y1))


def _src(ev: Evidence, f: dict | None) -> Source:
    s = source_of(ev)
    box = _bbox(f.get("bbox")) if f else None
    return s.model_copy(update={"bbox": box}) if box else s


def _party(value: str | None) -> tuple[str | None, str | None]:
    """(upi, acct): a UPI id has '@'; anything else (masked or full account) is an account."""
    if not value:
        return None, None
    value = str(value).removeprefix("acct:").strip()
    return (value, None) if "@" in value else (None, value)


def parse_when(value: str | None) -> datetime | None:
    """An ISO 8601 time in IST, as kept in decisions; anything else is None."""
    return _when(value)


def _when(value: str | None) -> datetime | None:
    try:
        t = datetime.fromisoformat(value) if value else None
    except ValueError:
        return None
    return t if t is not None and t.utcoffset() == timedelta(hours=5, minutes=30) else None


def _claim(ev: Evidence, case_id: str, obs_id: str, fields: dict, *, status, prov, raw: dict) -> Observation:
    utr, amount, payer, payee, ts = (fields.get(k) for k in ("utr", "amount_paise", "payer", "payee", "ts"))
    payer_upi, payer_acct = _party(payer and payer["value"])
    payee_upi, payee_acct = _party(payee and payee["value"])
    when = _when(ts and ts["value"])
    sources, conf = {}, {}

    def keep(name: str, f: dict | None) -> None:
        if f is not None:
            sources[name] = _src(ev, f)
            conf[name] = max(0.0, min(1.0, float(f.get("conf") or 0.0)))

    keep("utr", utr if utr and utr.get("value") else None)
    keep("amount_paise", amount if amount and amount.get("value") is not None else None)
    keep("claim_payer_upi" if payer_upi else "claim_payer_acct", payer if payer_upi or payer_acct else None)
    keep("counterparty_upi" if payee_upi else "counterparty_acct", payee if payee_upi or payee_acct else None)
    keep("ts", ts if when else None)
    for key, f in fields.items():
        if f is not None:
            raw[f"{key}_line"] = str(f.get("line") or "")
            raw[f"{key}_check"] = "yes" if f.get("check") else "no"
    return Observation(
        obs_id=obs_id, case_id=case_id, kind=ObservationKind.claim, claim_payer_upi=payer_upi,
        claim_payer_acct=payer_acct, direction=None,
        utr=str(utr["value"]) if utr and utr.get("value") else None,
        amount_paise=abs(int(amount["value"])) if amount and amount.get("value") is not None else None,
        ts=when, ts_ref=TimeRef(evidence_id=ev.evidence_id) if when else None, counterparty_raw=raw.get("name_shown"),
        counterparty_upi=payee_upi, counterparty_acct=payee_acct, status=status, ai_read=True,
        confirmed_by_officer=False, block_id=ev.evidence_id, raw=raw, field_sources=sources, fields_conf=conf,
        source=source_of(ev), provenance=prov)


def _check(code, severity, message, cause, todo, **kw) -> dict:
    return dict(code=code, severity=severity, message=message, likely_cause=cause, what_to_do=todo, **kw)


# A picture no reader can read (a screenshot shrunk, forwarded or compressed until its text is gone): a payment screen
# prints a dozen lines or more, so at most UNREADABLE_LINES lines of text found and no payment means the text is lost.
UNREADABLE_LINES = 5
SHARP_EDGE, SHARP_SHARE = 60, 0.012   # share of pixels on a sharp edge (PIL FIND_EDGES > 60): crisp screenshots
# 0.02 to 0.09, pixelated or heavily blurred ones below 0.01 (measured on the case pictures, 23 Dec)


def sharpness(data: bytes) -> float | None:
    """The share of the picture's pixels on a sharp edge (0 to 1), or None if it cannot be opened."""
    from PIL import Image, ImageFilter

    try:
        with Image.open(io.BytesIO(data), formats=FORMATS) as im:
            g = im.convert("L")
            g.thumbnail((720, 1440))
            e = g.filter(ImageFilter.FIND_EDGES)
            hist = e.histogram()
            return sum(hist[SHARP_EDGE + 1:]) / max(1, e.width * e.height)
    except Exception:  # noqa: BLE001 - a picture that cannot be opened has no sharpness
        return None


def fallback_reading(path: Path, sha256: str) -> tuple[dict | None, str]:
    """Tesseract's reading of a picture PaddleOCR could not read (cached like any reading), or why there is none."""
    why = tesseract_ready()
    if why:
        return None, f"not run: {why}"
    label = engine_label("tesseract")
    key = cache_key(sha256, "tesseract", label)
    hit = _cache_get(key)
    if hit is None:
        try:
            hit = tess_worker().read(path, ("tesseract",), sha256)
        except WorkerFailed as e:
            return None, f"failed: {e}"
        if not hit.get("engine"):
            return None, "found no text"
        _cache_put(key, hit)
    return hit, ""


def _seen(words) -> str:
    """What a reader found, as one line: its pieces of text in reading order, or '' for none."""
    return " | ".join(w.text.strip() for w in words if w.text.strip())


def edit_signs(data: bytes, sha256: str, words, fields: dict | None) -> tuple[list[dict], float, bool, str]:
    """(signs, seconds, from_cache, note): authentic.signs() on one picture, in this process, each sign as
    {layer, rule, reason, strength, bbox}. The result is cached beside the OCR readings under a key made of the
    picture's sha256, the OCR lines and fields it was given, and the versions of authentic.py and ocr.py, so a rule
    change looks again and a cached OCR reading gives the same signs as a fresh one. seconds: the time it took when
    it was worked out. A failure is a note, never an error: the picture is still read."""
    # the fields without their provenance (a cached reading names the cache): only what the rules look at
    seen = {k: {n: f.get(n) for n in ("value", "bbox", "line", "conf")} if isinstance(f, dict) else f
            for k, f in (fields or {}).items()}
    lines = json.dumps({"words": [w.model_dump(mode="json") for w in words], "fields": seen},
                       sort_keys=True, default=str)
    key = hashlib.sha256(f"{sha256}|{SIGNS_VERSION}|{RULES_VERSION}|{lines}".encode()).hexdigest()[:40]
    path = CACHE_DIR / f"signs-{key}.json"
    try:
        hit = json.loads(path.read_text(encoding="utf-8"))
        return list(hit["signs"]), float(hit["seconds"]), True, ""
    except (OSError, ValueError, KeyError, TypeError):
        pass
    from sakshya_trail import authentic  # numpy and the pixel rules load only when a case has pictures

    t0 = time.perf_counter()
    try:
        found = [s.as_dict() for s in authentic.signs(data, list(words), fields or {})]
    except Exception as e:  # noqa: BLE001 - the signs only add reasons to look closer; they never stop a picture
        return [], time.perf_counter() - t0, False, f"signs of editing: not looked for ({type(e).__name__})"
    seconds = round(time.perf_counter() - t0, 3)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"signs": found, "seconds": seconds}), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass                                                     # no cache is slower, never wrong
    return found, seconds, False, ""


def _signs_check(ev: Evidence, signs: list[dict], obs_ids: list[str]) -> dict:
    """PICTURE_EDIT_SIGNS: one per picture with signs, always a warning (a strong sign too), each reason listed and
    each box a source on the picture."""
    listed = " ".join(f"({i}) {s['reason']} [{s['strength']}]" for i, s in enumerate(signs, 1))
    boxed = [source_of(ev).model_copy(update={"bbox": b}) for s in signs if (b := _bbox(s.get("bbox") or ()))]
    whole = [source_of(ev)] if not boxed or any(not s.get("bbox") for s in signs) else []
    return _check(
        CheckCode.PICTURE_EDIT_SIGNS, Severity.warn,
        f"{ev.file}: Signs of editing: reasons to look closer, not proof. {len(signs)} "
        f"{'sign' if len(signs) == 1 else 'signs'}: {listed}",
        "the picture may have been edited; a re-save, a photo of a screen or the app's own design can leave the "
        "same traces",
        "Compare the payment with the bank's own rows (UTR and amount). Open the picture and use Compare (ELA) "
        "beside the original. Ask the victim for the original screenshot from the phone.",
        obs_ids=obs_ids, sources=boxed + whole, observed={"signs": signs})


def read_screenshot(ev: Evidence, data: bytes, case_id: str, *, picture: tuple[Path, bytes, str] | None = None,
                    tag: str = "") -> tuple[ScreenReading, list[Observation], list[dict]]:
    """One picture of the case. Never raises for a picture that cannot be read: that is a check.
    picture: what to read when the file is not a picture the OCR worker opens as it is (an iPhone HEIC photo made
    PNG, a page of a PDF drawn as a picture): (its file in the OCR cache, its bytes, their sha256). The sources and
    the ScreenReading stay the file's own (its evidence id and sha256). tag: added to the claims' ids (":p2", the
    second page of a PDF)."""
    path, data, sha = picture or (Path(ev.stored_path), data, ev.sha256)
    def screen(**kw) -> ScreenReading:
        base = dict(evidence_id=ev.evidence_id, case_id=case_id, sha256=ev.sha256, layout=ScreenLayout.unknown,
                    layout_why="", status=None, engine=None, engine_model=None, seconds=0.0, from_cache=False,
                    lines=[], extras={}, list_rows=0, claim_ids=[], notes=[])
        base.update(kw)
        return ScreenReading(**base)

    problem, notes = picture_problem(data)
    if problem:
        return screen(notes=notes), [], [_check(CheckCode.FILE_UNREADABLE, Severity.warn,
                                                f"{ev.file} {problem['message']}; no payment was read from it.",
                                                problem["likely_cause"], problem["what_to_do"],
                                                sources=[source_of(ev)])]
    reading, from_cache, key, engine_notes = ocr_reading(path, data, sha)
    notes += engine_notes
    if reading is None:
        return screen(notes=notes), [], [_check(
            CheckCode.FILE_UNREADABLE, Severity.warn,
            f"{ev.file}: no OCR engine could read this picture, so no payment was taken from it.",
            "; ".join(engine_notes) or "no OCR engine on this computer",
            "Type the payment from the picture in the form (UTR, amount, date and time, from, to).",
            sources=[source_of(ev)])]
    result = OcrResult.model_validate(reading["result"])
    label = reading.get("engine_model") or reading["engine"]
    if from_cache:
        prov = Provenance(method=ProvenanceMethod.cache, model=label, prompt_version=f"ocr rules {RULES_VERSION}",
                          cache_key=key)
    else:
        prov = Provenance(method=ProvenanceMethod.ocr_rules, model=label)
    out = ocr.analyse(result, prov)
    kind = out.get("kind") or "unknown"
    extras = {k: str(v) for k, v in (out.get("extras") or {}).items() if v}
    raw = {"screenshot_kind": kind, "status": out.get("status"), "engine": label,
           "name_shown": extras.get("payee_name"), "ifsc": extras.get("ifsc"),
           "full_account": extras.get("payee_account")}
    fields = dict(out.get("fields") or {})
    if kind == "chat_instruction" and fields.get("payee") is None and extras.get("payee_account"):
        line = next((w for w in result.words if extras["payee_account"] in w.text), None)
        if line is not None:
            fields["payee"] = {"value": extras["payee_account"], "line": line.text, "bbox": list(line.bbox),
                               "conf": line.conf, "rule": "the account number named in the message",
                               "check": line.conf < ocr.LOW_CONF}
    # the second reader (vlm.py): a local vision model, only where PaddleOCR missed or flagged a value; its values
    # are used only when they agree with OCR or are found in OCR's own text (the source rule)
    if vlm.needed(fields, kind):
        progress.note("second reader")                   # the loading bar's note only; nothing is logged
        try:
            second = vlm.read(data, sha, CACHE_DIR)
        finally:
            progress.note(None)
    else:
        second = vlm.Seen(None)
    if second.note:
        notes.append(second.note)
    merged = vlm.merge(fields, result.words, second, kind)
    fields = merged.fields
    # PaddleOCR found almost no text and no payment: the fallback reader (Tesseract) tries the picture too. Its
    # values, if any, are used like PaddleOCR's but every one is marked for the officer to compare with the picture.
    first_seen, fallback_note, fallback_seen = _seen(result.words), "", None
    payment = ("utr", "amount_paise", "payer", "payee")
    if (kind != "transaction_list" and len(result.words) <= UNREADABLE_LINES
            and not any(fields.get(k) for k in payment) and reading["engine"] != "tesseract"):
        other, fallback_note = fallback_reading(path, sha)
        if other is not None:
            r2 = OcrResult.model_validate(other["result"])
            fallback_seen = _seen(r2.words)
            out2 = ocr.analyse(r2, Provenance(method=ProvenanceMethod.ocr_rules, model=other.get("engine_model")
                                              or other["engine"]))
            f2 = dict(out2.get("fields") or {})
            if any(f2.get(k) for k in payment):
                label = f"{other.get('engine_model') or other['engine']} (fallback)"
                result, out, kind = r2, out2, out2.get("kind") or "unknown"
                fields = {k: (dict(f, check=True) if f else f) for k, f in f2.items()}
                prov = Provenance(method=ProvenanceMethod.ocr_rules, model=label)
                extras = {k: str(v) for k, v in (out.get("extras") or {}).items() if v}
                raw.update(screenshot_kind=kind, status=out.get("status"), engine=label)
                notes.append("PaddleOCR found no payment; the fallback reader (Tesseract) read this one")
            elif not fallback_seen:
                fallback_note = "found no text"
    if second.values is not None:
        notes.append(f"second reader {second.label}{' (cache)' if second.from_cache else ''}: "
                     f"agrees on {', '.join(merged.agreed) or 'nothing'}; filled from the OCR text: "
                     f"{', '.join(merged.filled) or 'nothing'}; not in the OCR text: "
                     f"{', '.join(merged.suggested) or 'nothing'}; differs on {', '.join(merged.differ) or 'nothing'}"
                     + (f"; took {second.seconds:.1f} s" if second.seconds and not second.from_cache else ""))
    if merged.used:
        prov = Provenance(method=ProvenanceMethod.local_model, model=f"{label} + {second.label}",
                          prompt_version=f"{vlm.PROMPT_VERSION}; ocr rules {RULES_VERSION}", cache_key=second.cache_key)
        raw.update(second_reader=second.label, second_reader_agreed=", ".join(merged.agreed),
                   second_reader_filled=", ".join(merged.filled))
    obs: list[Observation] = []
    checks: list[dict] = []
    rows = out.get("rows") or []
    if kind == "transaction_list":
        def box(text) -> list | None:                    # the line of the picture this value was read from
            w = next((w for w in result.words if text and str(text) in w.text), None)
            return list(w.bbox) if w is not None else None

        for i, row in enumerate(rows, 1):
            f = {"utr": {"value": row["utr"], "line": row["line"], "conf": row["conf"], "check": True,
                         "bbox": box(row["utr"])},
                 "amount_paise": ({"value": row["amount_paise"], "line": row.get("amount_line"), "conf": row["conf"],
                                   "check": True, "bbox": box(row.get("amount_line"))}
                                  if row.get("amount_paise") is not None else None)}
            obs.append(_claim(ev, case_id, f"{ev.evidence_id}{tag}:ocr:r{i}", f, status=TxnStatus.ok, prov=prov,
                              raw=dict(raw, list_row=str(i), direction=row.get("direction"))))
        if obs:
            checks.append(_check(CheckCode.OCR_LOW_CONFIDENCE, Severity.info,
                                 f"{ev.file}: a list of {len(obs)} payments; each row is paired with its amount by "
                                 "position, so each is marked for checking against the picture.",
                                 "rows of a list are paired with amounts by position",
                                 "Compare each row with the picture before using it.",
                                 obs_ids=[o.obs_id for o in obs], sources=[source_of(ev)]))
    elif any(fields.get(k) for k in ("utr", "amount_paise", "payer", "payee")):   # a time alone is no payment
        obs.append(_claim(ev, case_id, f"{ev.evidence_id}{tag}:ocr", fields,
                          status=STATUS.get(out.get("status") or "", TxnStatus.ok), prov=prov, raw=raw))
    unreadable = not obs and kind != "transaction_list" and len(result.words) <= UNREADABLE_LINES
    if unreadable:
        sharp = sharpness(data)
        saw = ", ".join(f"{FIELD_WORDS[k]} {v!r}" for k, v in merged.suggested.items())
        ai = (f"the AI reader ({second.label}) saw {saw} but none of it is in the text the OCR found" if saw
              else "the AI reader could not read it either: too little detail is left in the picture"
              if second.values is None                  # uv, 23 Dec: the plain words on screen; the technical
                                                        # reason (second.note) is kept in the reading as ai_detail
              else f"the AI reader ({second.label}) read nothing it could use")
        seen = f"found only '{first_seen}'" if first_seen else "found no text"
        fb = (f"found only '{fallback_seen}'" if fallback_seen else fallback_note or "was not tried")
        looks = (f"it looks pixelated or blurred (sharp-edge share {sharp:.3f}; a clear screenshot has 0.02 or more)"
                 if sharp is not None and sharp < SHARP_SHARE else "its text is lost")
        extras.update(unreadable="yes", seen_ocr=first_seen, seen_fallback=fallback_seen or "",
                      fallback_note=fallback_note, ai_note=ai, ai_detail=second.note or "",
                      sharpness=f"{sharp:.4f}" if sharp is not None else "")
        for k, val in merged.suggested.items():
            extras[f"ai_saw_{k}"] = str(val)
        checks.append(_check(
            CheckCode.FILE_UNREADABLE, Severity.warn,
            f"{ev.file}: no reader could read this picture. PaddleOCR {seen}, the fallback reader (Tesseract) {fb}, "
            f"and {ai}; {looks}. No payment was taken from it.",
            "the picture lost its detail: shrunk, forwarded or compressed many times",
            "Ask the victim to send the original screenshot again. The app may suggest the payment of the case it "
            "most likely shows; verify that against the case records before using it.",
            sources=[source_of(ev)]))
    elif not obs:
        checks.append(_check(CheckCode.UNKNOWN_LAYOUT, Severity.info,
                             f"{ev.file}: no payment details were found in this picture; it is kept as evidence only.",
                             "a picture that is not a payment receipt, SMS or chat, or text that could not be read",
                             "Open the picture; if it shows a payment, type it in the form.",
                             sources=[source_of(ev)]))
    elif kind != "transaction_list":
        o = obs[0]
        unsure = [k for k, f in fields.items() if f and f.get("check")]
        if unsure:
            differ = "; ".join(f"{FIELD_WORDS[k]} '{a}' or '{b}'" for k, (a, b) in merged.differ.items())
            checks.append(_check(
                CheckCode.OCR_LOW_CONFIDENCE, Severity.warn,
                f"{ev.file}: the {', '.join(FIELD_WORDS[k] for k in unsure)} read from this {KIND_WORDS[kind]} "
                "should be compared with the picture before it is used."
                + (f" OCR and the second reader differ: {differ}." if differ else ""),
                "low OCR confidence, or a rule that is unsure (for example a rupee sign read as another symbol)",
                "Open the picture and confirm or correct the marked values.",
                obs_ids=[o.obs_id], sources=[_src(ev, fields[k]) for k in unsure]))
        if (out.get("status") or "") in ("failed", "reversed", "pending"):
            amount = f" of {fmt_rs(o.amount_paise)}" if o.amount_paise is not None else ""
            checks.append(_check(
                CheckCode.REVERSED_OR_FAILED, Severity.warn,
                f"{ev.file} shows a {out['status']} payment{amount}" + (f" (UTR {o.utr})" if o.utr else "")
                + "; it is not counted as money moved.",
                "a failed or pending attempt, often before a successful retry",
                "Keep it as evidence of the attempt; check the bank statement for the final status.",
                obs_ids=[o.obs_id], sources=[_src(ev, out.get("status_field"))]))
    if merged.suggested:
        saw = ", ".join(f"{FIELD_WORDS[k]} '{v}'" for k, v in merged.suggested.items())
        checks.append(_check(
            CheckCode.AI_VALUE_NOT_IN_SOURCE, Severity.info,
            f"{ev.file}: the second reader ({second.model}) saw {saw}, but the same text is not in what OCR read "
            "from the picture, so it was not used.",
            "the local AI model may have misread or invented it, or OCR could not read that line",
            "Open the picture; if the value is there, type it in the form.",
            sources=[source_of(ev)], **({"obs_ids": [obs[0].obs_id]} if obs else {})))
    # signs of editing (WP2): on the lines and fields of the reader whose reading was used (OCR's own fields, not the
    # second reader's, so the signs never depend on the AI model); reasons to look closer, never a money change
    signs, sign_seconds, signs_cached, sign_note = edit_signs(data, sha, result.words, out.get("fields"))
    if sign_note:
        notes.append(sign_note)
    extras["edit_signs_seconds"] = f"{sign_seconds:.3f}"
    if signs_cached:
        extras["edit_signs_from_cache"] = "yes"
    if signs:
        extras["edit_signs"] = json.dumps(signs, ensure_ascii=False)
        checks.append(_signs_check(ev, signs, [o.obs_id for o in obs]))
    status = out.get("status")
    sr = screen(layout=ScreenLayout(kind) if kind in ScreenLayout.__members__ else ScreenLayout.unknown,
                layout_why=str(out.get("kind_why") or ""),
                status=ScreenStatus(status) if status in ScreenStatus.__members__ else None,
                engine=reading["engine"], engine_model=label,     # OCR's own time; the second reader's is in notes
                seconds=0.0 if from_cache else max(0.0, float(reading.get("seconds") or 0.0)),
                from_cache=from_cache, lines=list(result.words), extras=extras, list_rows=len(rows),
                claim_ids=[o.obs_id for o in obs], notes=notes)
    return sr, obs, checks


# ------------------------------------------------------------------ the officer's decisions on claims

def _form_claim(ev: Evidence, case_id: str, obs_id: str, value: dict, decided_by: str) -> Observation | None:
    """A payment the officer typed from a picture (the officer form)."""
    if not isinstance(value, dict):
        return None
    payer_upi, payer_acct = _party(value.get("payer"))
    payee_upi, payee_acct = _party(value.get("payee"))
    when = _when(value.get("ts"))
    amount = value.get("amount_paise")
    named = [k for k in FORM_FIELDS if value.get(k) not in (None, "")]
    src = source_of(ev)
    field_names = {"utr": "utr", "amount_paise": "amount_paise", "ts": "ts",
                   "payer": "claim_payer_upi" if payer_upi else "claim_payer_acct",
                   "payee": "counterparty_upi" if payee_upi else "counterparty_acct"}
    return Observation(
        obs_id=obs_id, case_id=case_id, kind=ObservationKind.claim, claim_payer_upi=payer_upi,
        claim_payer_acct=payer_acct, utr=str(value["utr"]) if value.get("utr") else None,
        amount_paise=amount if type(amount) is int and amount >= 0 else None, ts=when,
        ts_ref=TimeRef(evidence_id=ev.evidence_id) if when else None, counterparty_upi=payee_upi,
        counterparty_acct=payee_acct, status=TxnStatus.ok, ai_read=False, confirmed_by_officer=True,
        block_id=ev.evidence_id, raw={"typed_by": decided_by, "ack": str(value.get("ack") or "") or None},
        field_sources={field_names[k]: src for k in named if k != "ts" or when},
        fields_conf={field_names[k]: 1.0 for k in named if k != "ts" or when}, source=src,
        provenance=Provenance(method=ProvenanceMethod.officer))


def corrected(o: Observation, value: dict) -> Observation:
    """The claim with the officer's values. A corrected field's source is the picture as a whole (the officer read
    it there), with confidence 1; a field the officer cleared loses its source; the boxes of replaced values go."""
    upd: dict = {"confirmed_by_officer": True}
    conf, sources = dict(o.fields_conf), dict(o.field_sources)

    def put(name: str, v) -> None:
        upd[name] = v
        sources.pop(name, None)
        conf.pop(name, None)
        if v is not None:
            sources[name], conf[name] = o.source, 1.0

    for key, v in (value or {}).items():
        if key == "utr":
            put("utr", str(v) if v else None)
        elif key == "amount_paise" and (v is None or (type(v) is int and v >= 0)):
            put("amount_paise", v)
        elif key == "ts":
            when = _when(v)
            put("ts", when)
            upd["ts_ref"] = TimeRef(evidence_id=o.source.evidence_id) if when else None
        elif key in ("payer", "payee"):
            upi, acct = _party(v)
            names = ("claim_payer_upi", "claim_payer_acct") if key == "payer" else ("counterparty_upi",
                                                                                   "counterparty_acct")
            put(names[0], upi)
            put(names[1], acct)
    upd["fields_conf"] = {k: c for k, c in conf.items() if k in type(o).model_fields}
    upd["field_sources"] = {k: v for k, v in sources.items() if k in type(o).model_fields}
    upd["raw"] = {**o.raw, "corrected": ", ".join(sorted(value or {}))}
    return Observation.model_validate({**o.model_dump(), **upd})


def claim_seen(o: Observation) -> dict:
    """The payment read from a picture as the officer saw it when deciding: UTR, amount, time, both parties and
    the status. A decision applies to this reading only."""
    return {"utr": o.utr or None, "amount_paise": o.amount_paise, "ts": o.ts.isoformat() if o.ts else None,
            "payer_upi": o.claim_payer_upi or None, "payer_acct": o.claim_payer_acct or None,
            "payee_upi": o.counterparty_upi or None, "payee_acct": o.counterparty_acct or None,
            "status": o.status.value}


def same_reading(o: Observation, old) -> bool:
    """A decision applies to the reading it was made on: old_value_json keeps the claim as the officer saw it
    (claim_seen). Only the keys a decision kept are compared, so older decisions (UTR and amount only) apply as
    before."""
    if not isinstance(old, dict):
        return True
    now = claim_seen(o)
    return all((old[k] or None) == (v or None) if k != "amount_paise" else old[k] == v
               for k, v in now.items() if k in old)


_TYPED = re.compile(r":form(?::\d+)?$")      # a payment typed by hand: "<E>:form", or "<E>:form:<n>" for one more


def current(store) -> list[Observation]:
    """Claims as the officer left them: confirmed, corrected, rejected (dropped) or typed by hand (`<E>:form`, and
    `<E>:form:<n>` for each more payment added from a complaint).
    Claims from a file the officer removed from the case are dropped too. A decision made on another reading of the
    picture (the reading changed since) is not applied; claims.run says so."""
    return _current(store)[0]


def _current(store) -> tuple[list[Observation], list[tuple[Observation, object]]]:
    decisions = store.latest_decisions()
    outdated: list[tuple[Observation, object]] = []
    removed = {tid for (tt, tid), d in decisions.items()
               if tt == DecisionTargetType.evidence_kind.value and d.action == DecisionAction.reject}
    evidence = {e.evidence_id: e for e in store.all("evidence")}
    out = []
    for o in store.all("observations"):
        if o.kind != ObservationKind.claim or o.source.evidence_id in removed:
            continue
        d = decisions.get((DecisionTargetType.observation.value, o.obs_id))
        if d is not None and not same_reading(o, d.old_value_json):
            outdated.append((o, d))
            out.append(o)
        elif d is None:
            out.append(o)
        elif d.action == DecisionAction.reject:
            continue
        elif d.action == DecisionAction.correct:
            out.append(corrected(o, d.new_value_json if isinstance(d.new_value_json, dict) else {}))
        elif d.action in (DecisionAction.accept, DecisionAction.confirm):
            out.append(o.model_copy(update={"confirmed_by_officer": True}))
        else:
            out.append(o)
    for (tt, tid), d in sorted(decisions.items()):
        if tt != DecisionTargetType.observation.value or not _TYPED.search(tid):
            continue
        ev = evidence.get(tid.split(":form")[0])
        if ev is None or ev.evidence_id in removed or d.action != DecisionAction.correct:
            continue
        typed = _form_claim(ev, store.case_id, tid, d.new_value_json, d.decided_by)
        if typed is not None:
            out.append(typed)
    return out, outdated


# ------------------------------------------------------------------ claims against the payments

def _near(claim: Observation, transfers: list[Transfer]) -> list[Transfer]:
    """Payments (not cash-outs) of the claim's amount within WINDOW of its time."""
    return [t for t in transfers if t.exit_type is None and t.amount_paise == claim.amount_paise
            and abs(t.ts - claim.ts) <= WINDOW]


def match(claim: Observation, transfers: list[Transfer]) -> tuple[Transfer | None, str]:
    """The payment a claim points to and how it was found: 'utr', 'utr_other_amount', 'amount_time', or why not:
    'ambiguous' (two or more fit), 'no_utr_no_time' (nothing to match on) or '' (none fits)."""
    if claim.utr:
        same = [t for t in transfers if t.utr and t.utr.strip().upper() == claim.utr.strip().upper()]
        if same:
            exact = [t for t in same if claim.amount_paise is None or t.amount_paise == claim.amount_paise]
            return (exact[0], "utr") if exact else (same[0], "utr_other_amount")
        return None, ""
    if claim.amount_paise is None or claim.ts is None:
        return None, "no_utr_no_time"
    near = _near(claim, transfers)
    if len(near) == 1:
        return near[0], "amount_time"
    return None, "ambiguous" if near else ""


def _digits_in(text: str) -> list[str]:
    """Each run of digits in a piece of text, with the separators a printed number has (1,45,000.00) taken out and
    the paise dropped: '₹145,000' -> ['145000']."""
    runs = re.findall(r"\d[\d,]*(?:\.\d{1,2})?", text or "")
    return [re.sub(r"\D", "", r.split(".")[0]) for r in runs]


def suggest(screen: ScreenReading, transfers: list[Transfer], victims: set[str] = frozenset()) -> dict | None:
    """The payment of the case a picture no reader could read most likely shows (extras 'unreadable'), or None.
    Never a reading: it is the payment in the case records that best fits the scraps the readers did see, for the
    officer to verify. What counts, longest match first: the AI reader's own values (when it ran), then a run of
    digits OCR or the fallback reader saw that holds a payment's amount in rupees or part of its UTR (4 digits or
    more). Payments from a victim's account come first on a tie; a tie that remains gives no suggestion.
    Returns {"transfer", "why": [...], "by_ai": bool, "seen": [...]}."""
    x = screen.extras or {}
    if x.get("unreadable") != "yes":
        return None
    pieces = [p for k in ("seen_ocr", "seen_fallback") for p in (x.get(k) or "").split(" | ") if p]
    ai = {k.removeprefix("ai_saw_"): v for k, v in x.items() if k.startswith("ai_saw_") and v}
    best: list[tuple[int, int, Transfer, list[str]]] = []
    for t in transfers:
        if t.status != TxnStatus.ok or t.amount_paise is None:
            continue
        score, why = 0, []
        rupees = str(t.amount_paise // 100) if t.amount_paise % 100 == 0 else ""
        utr = re.sub(r"\D", "", t.utr or "")
        for name, val in ai.items():
            d = "".join(_digits_in(val))
            if name == "amount_paise" and rupees and d in (rupees, str(t.amount_paise)):
                score, why = score + 20, [*why, f"the AI reader saw the amount {val}"]
            elif name == "utr" and utr and d and (d == utr or (len(d) >= 6 and (d in utr or utr in d))):
                score, why = score + 20, [*why, f"the AI reader saw the UTR {val}"]
        for piece in pieces:
            for d in _digits_in(piece):
                if rupees and len(rupees) >= 4 and rupees in d:
                    score, why = score + len(rupees), [*why, f"OCR saw '{piece}', which holds {fmt_rs(t.amount_paise)}"]
                elif utr and len(d) >= 6 and d in utr:
                    score, why = score + len(d), [*why, f"OCR saw '{piece}', part of the UTR {t.utr}"]
        if score:
            best.append((score, 1 if t.from_entity in victims else 0, t, why))
    if not best:
        return None
    best.sort(key=lambda b: (b[0], b[1]), reverse=True)
    top = best[0]
    if len(best) > 1 and (best[1][0], best[1][1]) == (top[0], top[1]):
        return None
    return {"transfer": top[2], "why": top[3], "by_ai": bool(ai), "seen": pieces}


def _compared(o: Observation) -> bool:
    """Failed, reversed and pending pictures, list rows and chats naming an account are not compared."""
    return (o.status == TxnStatus.ok and o.raw.get("status") != "pending" and not o.raw.get("list_row")
            and (o.utr is not None or o.amount_paise is not None))


def supports(store, transfers: list[Transfer]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for o in current(store):
        if _compared(o):
            t, how = match(o, transfers)
            if t is not None and how in ("utr", "amount_time"):
                out.setdefault(t.transfer_id, []).append(o.obs_id)
    return out


def settle_low_confidence(store) -> list[str]:
    """OCR_LOW_CONFIDENCE on a picture's payments asks the officer to compare them with the picture. Once the officer
    has confirmed, corrected or rejected every payment it names, on this reading, it is answered and goes, as the
    other checks on a decided reading go when they are worked out again (app check 2, bug 5). A new reading of the
    picture (read.run writes the reading's checks again) brings it back until the officer decides again.
    Returns the ids of the checks taken away."""
    decisions = store.latest_decisions()
    seen = {o.obs_id: o for o in store.all("observations") if o.kind == ObservationKind.claim}

    def decided(obs_id: str) -> bool:
        o, d = seen.get(obs_id), decisions.get((DecisionTargetType.observation.value, obs_id))
        return o is not None and d is not None and same_reading(o, d.old_value_json)

    gone = [k.check_id for k in store.all("checks", group="read")
            if k.code == CheckCode.OCR_LOW_CONFIDENCE and k.obs_ids and all(map(decided, k.obs_ids))]
    for check_id in gone:
        store.delete("checks", check_id)
    return gone


def run(store, transfers: list[Transfer]) -> list[Check]:
    settle_low_confidence(store)
    revision = store.revision()
    checks: list[Check] = []

    def check(code, severity, message, cause, todo, **kw):
        checks.append(make_check(f"claims-{len(checks) + 1:03d}", store.case_id, revision, CheckStage.trail, code,
                                 severity, message, cause, todo, **kw))

    claims_now, outdated = _current(store)
    kinds = {e.evidence_id: e.kind for e in store.all("evidence")}

    def noun(o: Observation) -> str:
        return "complaint" if kinds.get(o.source.evidence_id) == "ncrp_complaint" else "picture"

    for o, d in outdated:
        old = d.old_value_json
        was = ", ".join(x for x in (f"UTR {old['utr']}" if old.get("utr") else "",
                                    fmt_rs(old["amount_paise"]) if old.get("amount_paise") is not None else "") if x)
        now = ", ".join(x for x in (f"UTR {o.utr}" if o.utr else "",
                                    fmt_rs(o.amount_paise) if o.amount_paise is not None else "") if x)
        check(CheckCode.SOURCES_DISAGREE, Severity.warn,
              f"{o.source.file}: decision {d.decision_id} ({d.action.value}) was made when this {noun(o)} read "
              f"{was or 'no UTR or amount'}; it now reads {now or 'no UTR or amount'}. The decision is not used.",
              f"the {noun(o)} was read again (another reader or version) and gave other values",
              f"Open the {noun(o)} and decide again.", expected=old, observed={"utr": o.utr,
                                                                             "amount_paise": o.amount_paise},
              obs_ids=[o.obs_id], sources=[o.source])
    for o in claims_now:
        if not _compared(o):
            continue
        t, how = match(o, transfers)
        amount = fmt_rs(o.amount_paise) if o.amount_paise is not None else "an amount not read"
        if how == "utr_other_amount":
            check(CheckCode.CLAIM_MISMATCH, Severity.warn,
                  f"{o.source.file} shows {amount} with UTR {o.utr}; the trail has {fmt_rs(t.amount_paise)} for that "
                  "UTR.", f"a misread amount in the {noun(o)}, or a different payment",
                  f"Compare the {noun(o)} with the bank statement row.", expected={"amount_paise": t.amount_paise},
                  observed={"amount_paise": o.amount_paise}, obs_ids=[o.obs_id], transfer_ids=[t.transfer_id],
                  sources=[o.source, *t.sources[:1]])
        elif t is None and o.utr:
            check(CheckCode.CLAIM_NOT_FOUND, Severity.warn,
                  f"{o.source.file} shows {amount} paid (UTR {o.utr})" + (f" at {fmt_when(o.ts)}" if o.ts else "")
                  + "; this payment is not in the trail yet.",
                  "the statement or trail report that shows this payment has not been added",
                  "Ask the sending bank for the statement, or add the complaint's trail report.",
                  observed={"amount_paise": o.amount_paise}, obs_ids=[o.obs_id], sources=[o.source])
        elif how == "ambiguous":
            near = _near(o, transfers)
            check(CheckCode.AMBIGUOUS_MATCH, Severity.warn,
                  f"{o.source.file} shows {amount} with no UTR; {len(near)} payments of that amount are in the trail "
                  f"within 10 minutes of {fmt_when(o.ts)} (at {', '.join(fmt_when(t.ts) for t in near)}). It is not "
                  "matched to any of them.", "the UTR is not printed or not readable, and the amount and time fit "
                  "more than one payment", f"Read the UTR from the {noun(o)}, or match the payment by hand.",
                  obs_ids=[o.obs_id], transfer_ids=[t.transfer_id for t in near],
                  sources=[o.source, *(t.sources[0] for t in near if t.sources)])
        elif how == "no_utr_no_time":
            check(CheckCode.CLAIM_NOT_FOUND, Severity.info,
                  f"{o.source.file} shows {amount}, but no UTR and no time could be read, so it cannot be matched to "
                  "a payment automatically.", "the UTR and the time are not printed or not readable",
                  f"Read the UTR or the time from the {noun(o)}, or match the payment by hand.", obs_ids=[o.obs_id],
                  sources=[o.source])
        elif t is None:
            check(CheckCode.CLAIM_NOT_FOUND, Severity.info,
                  f"{o.source.file} shows {amount} but no UTR could be read; no payment of that amount is in the trail "
                  "within 10 minutes of the time shown.", "the UTR is not printed or not readable",
                  f"Read the UTR from the {noun(o)}, or match the payment by hand.", obs_ids=[o.obs_id],
                  sources=[o.source])
    _utr_claimed_twice(claims_now, transfers, check, noun)
    checks += reused(store, claims_now, revision)
    store.replace("checks", [(k.check_id, k) for k in checks], group="claims")
    return checks


# ------------------------------------------------------------------ one UTR claimed twice (WP4, CONTRACTS v2.4)

def _payer(o: Observation) -> tuple[str, str] | None:
    """The claim's payer in a form two files can be compared on, or None: a UPI ID in lower case, an account as its
    digits (a masked 'A/c XX0504' keeps the digits it shows, '0504'). Fewer than 4 digits names no account."""
    if o.claim_payer_upi:
        return "upi", o.claim_payer_upi.strip().lower()
    digits = re.sub(r"\D", "", o.claim_payer_acct or "")
    return ("acct", digits) if len(digits) >= 4 else None


def _differs(a: Observation, b: Observation) -> list[str]:
    """What two claims of one UTR disagree on: 'payer' and/or 'amount'. A value one of them lacks is not a
    difference. A masked account is the same payer as a full one ending in the digits it shows (as score.py and
    ocr_eval.py compare a masked payer); a UPI ID and an account cannot be compared, so they are not a difference."""
    out = []
    pa, pb = _payer(a), _payer(b)
    if pa and pb and pa[0] == pb[0]:
        same = pa[1] == pb[1] if pa[0] == "upi" else pa[1].endswith(pb[1]) or pb[1].endswith(pa[1])
        if not same:
            out.append("payer")
    if a.amount_paise is not None and b.amount_paise is not None and a.amount_paise != b.amount_paise:
        out.append("amount")
    return out


def _keys(c: Observation, what: list[str]) -> list[str]:
    """The claim's field names for the values two claims disagree on (field_sources and fields_conf keys)."""
    return [("claim_payer_upi" if c.claim_payer_upi else "claim_payer_acct") if w == "payer" else "amount_paise"
            for w in what]


def _shows(c: Observation, what: list[str]) -> str:
    """'payer A/c XX0504 and Rs 48,000': the disagreeing values as the claim shows them."""
    return " and ".join([f"payer {c.claim_payer_upi or c.claim_payer_acct}"] * ("payer" in what)
                        + [fmt_rs(c.amount_paise)] * ("amount" in what))


def _values(c: Observation) -> dict:
    return {"utr": c.utr, "file": c.source.file, "amount_paise": c.amount_paise,
            "payer": c.claim_payer_upi or c.claim_payer_acct}


def _utr_claimed_twice(claims_now: list[Observation], transfers: list[Transfer], check, noun) -> None:
    """UTR_CLAIMED_TWICE (warn): a UTR is one payment, so two files that show it with another payer or another
    amount cannot both be right (an edited or reused picture, or a misread value). Same payer and amount: the files
    support each other, no check. Claims from one file are not compared with each other.

    Each disagreeing claim gets one check, against the claim it is compared with: the one that fits the bank's
    amount for the UTR, then the one most other files agree with, then a picture before a complaint, then by file
    name. Claims that agree with it are kept; a claim that disagrees with a kept one is flagged and not kept, so a
    picture is named once, not once per other file. The check's confidence is the lowest of the compared values'.
    Only flags: no claim, payment or amount is changed."""
    groups: dict[str, list[Observation]] = {}
    for o in claims_now:
        if o.utr and _compared(o):
            groups.setdefault(o.utr.strip().upper(), []).append(o)
    said = {"payer": "another payer", "amount": "another amount"}
    for _, group in sorted(groups.items()):
        if len({o.source.evidence_id for o in group}) < 2:
            continue
        bank = {o.obs_id: match(o, transfers) for o in group}
        agree = {o.obs_id: sum(1 for x in group if x.source.evidence_id != o.source.evidence_id and not _differs(o, x))
                 for o in group}
        order = sorted(group, key=lambda o: (bank[o.obs_id][1] != "utr", -agree[o.obs_id], noun(o) != "picture",
                                             o.source.file, o.obs_id))
        kept: list[Observation] = []
        for o in order:
            other = next((x for x in kept if x.source.evidence_id != o.source.evidence_id and _differs(o, x)), None)
            if other is None:
                kept.append(o)
                continue
            what = _differs(o, other)
            t = bank[o.obs_id][0] or bank[other.obs_id][0]
            pair = [(c, k) for c in (o, other) for k in _keys(c, what)]
            conf = min((c.fields_conf[k] for c, k in pair if k in c.fields_conf), default=1.0)
            trail = (f" The trail has {fmt_rs(t.amount_paise)} for that UTR." if t is not None
                     else " The trail does not have that UTR yet.")
            check(CheckCode.UTR_CLAIMED_TWICE, Severity.warn,
                  f"UTR {o.utr} is claimed twice with {' and '.join(said[w] for w in what)}: {o.source.file} shows "
                  f"{_shows(o, what)}; {other.source.file} shows {_shows(other, what)}." + trail,
                  "one UTR is one payment: one of the files may be edited or reused for another payment, or a value "
                  "is misread", f"Open both files and compare them with the bank's row for UTR {o.utr}; reject the "
                  "claim that does not fit.", expected=_values(other), observed={**_values(o), "differs": what},
                  obs_ids=[o.obs_id, other.obs_id], transfer_ids=[t.transfer_id] if t is not None else [],
                  sources=[*(c.field_sources.get(k) or c.source for c, k in pair), *(t.sources[:1] if t else [])],
                  confidence=conf)


# ------------------------------------------------------------------ a picture sent twice, or a near copy (WP3)

# Fingerprints (common.dhash) at most this many bits apart are near. Tuned on the dev pairs only
# (data/ocr/dhash_eval.py on synth/tampered/dev + synth/dev): every copy the values can judge was within 7 bits, so 7
# plus one bit of margin. The table and the unseen score: docs/features/reused-pictures.md.
REUSE_DISTANCE = 8
_FIELDS = ("utr", "amount_paise")
_FIELD_WORDS = {"utr": "UTR", "amount_paise": "amount"}


def _one_payment(a: tuple, b: tuple, ta=None, tb=None, anchored=False) -> tuple[str, str | None] | None:
    both = [i for i in range(2) if a[i] is not None and b[i] is not None]   # the fields read on both pictures
    differ = [i for i in both if a[i] != b[i]]
    if not both:
        return None
    if not differ:                                  # the same UTR names one payment; an amount alone needs the time
        return ("same", None) if 0 in both or anchored or (ta is not None and ta == tb) else None
    if len(differ) != 1 or len(both) != 2:
        return None                                 # both values differ, or the only one read: another receipt
    if _FIELDS[differ[0]] == "utr" and not anchored and (ta is None or ta != tb):
        return None                                 # same amount, other UTR: a copy only if the time is the same too
    return "differs", _FIELDS[differ[0]]


def reuse_verdict(a: list[tuple], b: list[tuple]) -> tuple[str, str | None] | None:
    """What the values read from two near pictures say. Each value is (utr, amount_paise) or (utr, amount_paise, ts)
    per payment the picture shows, None where not read.
    ("same", None): the same payments (UTR and amount, as far as both were read; with no UTR read on both, the
    amount and the time).
    ("differs", field): one value of one payment changed and the rest is the same. A changed amount under the same
    UTR is enough (a UTR names one payment); a changed UTR with the same amount also needs the same time read on
    both (or the other rows of a list to be the same), because two real payments of one amount from one app look
    alike (instalments).
    None: another receipt (both values differ), or too little read to tell."""
    def keyed(v: list[tuple]) -> tuple[list[tuple], dict]:
        keys, when = [], {}
        for u, m, *t in v:
            k = (_utr(u), m)
            keys.append(k)
            when.setdefault(k, t[0] if t else None)
        return keys, when

    (ka, wa), (kb, wb) = keyed(a), keyed(b)
    if not ka or not kb or len(ka) != len(kb):
        return None
    if len(ka) == 1:
        return _one_payment(ka[0], kb[0], wa[ka[0]], wb[kb[0]])
    ca, cb = Counter(ka), Counter(kb)
    left, right = list((ca - cb).elements()), list((cb - ca).elements())
    if not left:
        return ("same", None) if any(u is not None or m is not None for u, m in ka) else None
    if len(left) == 1 and len(right) == 1:
        return _one_payment(left[0], right[0], wa[left[0]], wb[right[0]], anchored=sum((ca & cb).values()) > 0)
    return None


def _utr(u) -> str | None:
    return str(u).strip().upper() or None if u else None


def _fingerprint(ev: Evidence) -> str | None:
    """The fingerprint kept at intake; for a store written before v2.4, worked out from the case copy, only when the
    copy is still the file as received (a changed copy is HASH_CHANGED, not compared). Nothing is written back."""
    if ev.dhash:
        return ev.dhash
    if Path(ev.file).suffix.lower() not in IMAGE_SUFFIXES:
        return None
    try:
        data = Path(ev.stored_path).read_bytes()
        return dhash(data) if hashlib.sha256(data).hexdigest() == ev.sha256 else None
    except (OSError, ValueError):
        return None


def _field_source(o: Observation, field: str | None) -> Source:
    return (o.field_sources.get(field) if field else None) or o.source


def _script(ev: Evidence, obs: list[Observation]) -> str:
    """'deva' for a picture read with the Hindi model (its reading or the script record says so), else 'latin'."""
    if ocr.script_hint(ev.sha256) == "deva" or any(f"read with {ocr.HINDI_REC}" in str(o.raw.get("engine") or "")
                                                   for o in obs):
        return "deva"
    return "latin"


def reused(store, claims_now: list[Observation], revision: int) -> list[Check]:
    """PICTURE_REUSED (warn), one per picture: a picture whose fingerprint is within REUSE_DISTANCE of an earlier
    picture of the case (lower evidence id) and whose values say it is the same receipt, or a copy of it with one
    value changed. The earlier picture named is the first that fits. Exact same bytes never get here (intake keeps
    them once, DUPLICATE_FILE). Only pictures with a current reading are compared (a rejected reading or a removed
    file takes its picture out). Pictures read in different scripts (Hindi and English) are two screens of a
    payment, not one picture sent twice, so they are not compared; one UTR with two values is UTR_CLAIMED_TWICE.
    The check never changes a payment."""
    evidence = {e.evidence_id: e for e in store.all("evidence")}
    by_picture: dict[str, list[Observation]] = {}
    for o in claims_now:
        if o.source.evidence_id in evidence:
            by_picture.setdefault(o.source.evidence_id, []).append(o)
    pics = []
    for eid in sorted(by_picture, key=lambda e: (len(e), e)):
        fp = _fingerprint(evidence[eid])
        if fp is not None:
            pics.append((evidence[eid], fp, by_picture[eid]))
    out: list[Check] = []
    done: set[str] = set()
    for (ea, fa, ca), (eb, fb, cb) in itertools.combinations(pics, 2):
        if eb.evidence_id in done or ea.sha256 == eb.sha256 or _script(ea, ca) != _script(eb, cb):
            continue
        d = hamming(fa, fb)
        if d > REUSE_DISTANCE:
            continue
        verdict = reuse_verdict([(o.utr, o.amount_paise, o.ts) for o in ca],
                                [(o.utr, o.amount_paise, o.ts) for o in cb])
        if verdict is None:
            continue
        done.add(eb.evidence_id)
        out.append(_reused_check(store.case_id, revision, (ea, fa, ca), (eb, fb, cb), d, *verdict))
    return out


def _reused_check(case_id: str, revision: int, first, second, d: int, values: str, field: str | None) -> Check:
    (ea, fa, ca), (eb, fb, cb) = first, second
    oa, ob = ca[0], cb[0]
    if values == "differs":                              # the payment whose value changed
        keys = {(o.utr, o.amount_paise) for o in ca}
        ob = next((o for o in cb if (o.utr, o.amount_paise) not in keys), ob)
        oa = next((o for o in ca if (o.utr if field == "amount_paise" else o.amount_paise)
                   == (ob.utr if field == "amount_paise" else ob.amount_paise)), oa)

    def shown(o: Observation) -> str:
        return f"UTR {o.utr}" if field == "utr" else fmt_rs(o.amount_paise)

    near = f"the two pictures look the same (fingerprints {d} of 64 bits apart)"
    if values == "same":
        what = ", ".join(x for x in (f"UTR {oa.utr}" if oa.utr else "", fmt_rs(oa.amount_paise)
                                     if oa.amount_paise is not None else "") if x)
        message = (f"{eb.file} and {ea.file}: the same receipt was sent twice; {near} and show the same {what}. "
                   "Count the payment once.")
        cause, todo = ("the same screenshot sent again, re-saved, forwarded or compressed (other bytes, one picture)",
                       "Keep both files as received; count the payment once, from the bank's own row.")
        conf = 1.0
    else:
        word = _FIELD_WORDS[field]
        message = (f"{eb.file} is a near copy of {ea.file}, but the {word} differs ({shown(ob)} here, {shown(oa)} "
                   f"there); compare both: {near}.")
        cause = (f"one picture may have been edited from the other (the {word} changed), or one {word} was misread")
        todo = ("Open both pictures side by side and check the bank's own row for this payment; ask the payment app "
                "or the bank for the original receipt.")
        confs = [o.fields_conf.get(field) for o in (oa, ob) if o.fields_conf.get(field) is not None]
        conf = min(confs) if confs else 1.0              # a low-confidence read of the changed value shows here

    def side(e: Evidence, o: Observation, fp: str) -> dict:
        return {"file": e.file, "evidence_id": e.evidence_id, "dhash": fp, "utr": o.utr,
                "amount_paise": o.amount_paise}

    observed = {**side(eb, ob, fb), "distance": d, "values": values, "field": field}
    return make_check(
        f"claims-reused-{eb.evidence_id}", case_id, revision, CheckStage.reading, CheckCode.PICTURE_REUSED,
        Severity.warn, message, cause, todo, expected=side(ea, oa, fa), observed=observed,
        obs_ids=[ob.obs_id, oa.obs_id], sources=[_field_source(ob, field), source_of(eb), _field_source(oa, field),
                                                 source_of(ea)], confidence=conf)


# ------------------------------------------------------------------ self-test (setup.ps1 and run_demo.ps1)

def selftest(image: Path | None = None, want: dict | None = None,
             worker: OcrWorker | None = None) -> tuple[bool, str]:
    """Read one known picture the way the app does (PaddleOCR in the OCR worker, network blocked, no cache) and
    compare its UTR and amount with the truth. Fails if the engine tried to reach the network."""
    image = image or ocr.SELFTEST_IMAGE
    if want is None:
        truth = json.loads((image.parent / "truth.json").read_text(encoding="utf-8"))["samples"]
        want = next(t for t in truth if t["file"] == image.name)
    w = worker or OcrWorker(log_path=CACHE_DIR / "ocr_selftest.log" if CACHE_DIR.is_dir() else None)
    try:
        reading = w.read(image, ("paddleocr",))
    except WorkerFailed as e:
        return False, f"the OCR worker could not read {image.name}: {e}"
    finally:
        if worker is None:
            w.stop()
    if reading.get("engine") is None:
        return False, f"no engine could read {image.name}: " + "; ".join(reading.get("notes") or [])
    fields = ocr.analyse(OcrResult.model_validate(reading["result"]))["fields"]
    got = {k: (fields[k]["value"] if fields.get(k) else None) for k in ("utr", "amount_paise")}
    bad = [f"{k} {got[k]} (want {want[k]})" for k in got if got[k] != want[k]]
    if not w.offline:
        bad.append("the worker did not confirm that the network was blocked")
    if w.network_attempts:
        n = len(w.network_attempts)
        bad.append(f"the engine tried to reach the network ({n} {'try' if n == 1 else 'tries'}, all refused; "
                   f"first: {w.network_attempts[0]})")
    msg = (f"{reading.get('engine_model')}: {image.name} utr {got['utr']}, amount_paise {got['amount_paise']}, "
           f"{reading.get('seconds')} s, in the OCR worker with the network blocked")
    return (not bad), msg + ("; " + "; ".join(bad) if bad else "")


if __name__ == "__main__":
    import sys

    if "--selftest" in sys.argv:
        ok, message = selftest()
        print(("PASS " if ok else "FAIL ") + message)
        sys.exit(0 if ok else 1)
    print(__doc__)
