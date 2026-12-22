"""Screenshots in a case: what each picture claims, checked against the payments; never used as a payment.

    claims.read_screenshot(ev, data, case_id) -> (ScreenReading, [claim Observation], [check dict])
    claims.current(store)                     -> claim observations with the officer's decisions applied
    claims.run(store, transfers)              -> [Check]   (group "claims": CLAIM_MISMATCH, CLAIM_NOT_FOUND)
    claims.supports(store, transfers)         -> {transfer_id: [obs_id]}  (claims that agree with a payment)

A picture never stops the case (D-23):
- a broken, huge or odd file is a check before any OCR (picture_problem);
- PaddleOCR runs in its own process (ocr_worker) with a time limit per picture, so a crash or a hang cannot take
  the app down; then Tesseract; then a check asking the officer to type the payment (the officer form);
- what an engine read is cached by sha256 + engine + engine version (CACHE_DIR), so a picture is read once per
  engine version; the field rules (ocr.analyse) run again on every reading, so a rule change needs no new OCR.
Claims come from uv's ocr_claims.py and claims.py (branch uv, 42d40d3), reworked: the cache, the limits, the
worker process, the ScreenReading record (CONTRACTS v2.3) and the officer's decisions.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import warnings
from datetime import datetime, timedelta
from importlib import util as importlib_util
from pathlib import Path

from sakshya_trail import ocr
from sakshya_trail.common import make_check, source_of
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
from sakshya_trail.ocr_worker import OcrWorker, WorkerFailed

MAX_BYTES = 25 * 1024 * 1024       # a phone screenshot is well under 2 MB; a photo of a screen under 10 MB
MAX_PIXELS = 40_000_000            # 40 megapixels; larger pictures are refused before decoding (no memory blow-up)
MIN_SIDE = 40                      # pixels; smaller is an icon or a thumbnail, not a readable screenshot
FORMATS = ("PNG", "JPEG", "WEBP", "BMP", "GIF", "TIFF")  # the only openers tried; MPO (camera JPEG) opens as JPEG
WINDOW = timedelta(minutes=10)     # a claim with no UTR matches a payment of the same amount this close in time
CACHE_DIR = Path(os.environ.get("SAKSHYA_OCR_CACHE") or Path(__file__).resolve().parents[1] / "data" / "runs"
                 / "ocr_cache")
RULES_VERSION = hashlib.sha256(Path(ocr.__file__).read_bytes()).hexdigest()[:12]   # changes when ocr.py changes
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


def ocr_reading(path: Path, data: bytes, sha256: str) -> tuple[dict | None, bool, str | None, list[str]]:
    """(reading, from_cache, cache_key, notes). PaddleOCR, then Tesseract, each in its own worker process that reads
    the file only if its bytes still hash to sha256; None when neither could read the picture. Each engine's reading
    is looked up in the cache first. (data, the checked bytes, is kept for callers that read without a worker.)"""
    notes: list[str] = []
    for engine in ocr.ENGINES:
        why_not = paddle_ready() if engine == "paddleocr" else tesseract_ready()
        if why_not:
            notes.append(f"{engine}: {why_not}")
            continue
        label = engine_label(engine)
        key = cache_key(sha256, engine, label)
        hit = _cache_get(key)
        if hit is not None:
            return hit, True, key, notes
        try:
            reading = (worker() if engine == "paddleocr" else tess_worker()).read(path, (engine,), sha256)
        except WorkerFailed as e:
            notes.append(f"{engine}: {e}")
            continue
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


def read_screenshot(ev: Evidence, data: bytes, case_id: str) -> tuple[ScreenReading, list[Observation], list[dict]]:
    """One picture of the case. Never raises for a picture that cannot be read: that is a check."""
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
    reading, from_cache, key, engine_notes = ocr_reading(Path(ev.stored_path), data, ev.sha256)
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
            obs.append(_claim(ev, case_id, f"{ev.evidence_id}:ocr:r{i}", f, status=TxnStatus.ok, prov=prov,
                              raw=dict(raw, list_row=str(i), direction=row.get("direction"))))
        if obs:
            checks.append(_check(CheckCode.OCR_LOW_CONFIDENCE, Severity.info,
                                 f"{ev.file}: a list of {len(obs)} payments; each row is paired with its amount by "
                                 "position, so each is marked for checking against the picture.",
                                 "rows of a list are paired with amounts by position",
                                 "Compare each row with the picture before using it.",
                                 obs_ids=[o.obs_id for o in obs], sources=[source_of(ev)]))
    elif any(fields.get(k) for k in ("utr", "amount_paise", "payer", "payee")):   # a time alone is no payment
        obs.append(_claim(ev, case_id, f"{ev.evidence_id}:ocr", fields,
                          status=STATUS.get(out.get("status") or "", TxnStatus.ok), prov=prov, raw=raw))
    if not obs:
        checks.append(_check(CheckCode.UNKNOWN_LAYOUT, Severity.info,
                             f"{ev.file}: no payment details were found in this picture; it is kept as evidence only.",
                             "a picture that is not a payment receipt, SMS or chat, or text that could not be read",
                             "Open the picture; if it shows a payment, type it in the form.",
                             sources=[source_of(ev)]))
    elif kind != "transaction_list":
        o = obs[0]
        unsure = [k for k, f in fields.items() if f and f.get("check")]
        if unsure:
            checks.append(_check(
                CheckCode.OCR_LOW_CONFIDENCE, Severity.warn,
                f"{ev.file}: the {', '.join(FIELD_WORDS[k] for k in unsure)} read from this {KIND_WORDS[kind]} "
                "should be compared with the picture before it is used.",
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
    status = out.get("status")
    sr = screen(layout=ScreenLayout(kind) if kind in ScreenLayout.__members__ else ScreenLayout.unknown,
                layout_why=str(out.get("kind_why") or ""),
                status=ScreenStatus(status) if status in ScreenStatus.__members__ else None,
                engine=reading["engine"], engine_model=label,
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


def run(store, transfers: list[Transfer]) -> list[Check]:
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
                  f"UTR ({t.transfer_id}).", f"a misread amount in the {noun(o)}, or a different payment",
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
                  f"within 10 minutes of {fmt_when(o.ts)} ({', '.join(t.transfer_id for t in near)}). It is not "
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
    store.replace("checks", [(k.check_id, k) for k in checks], group="claims")
    return checks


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
