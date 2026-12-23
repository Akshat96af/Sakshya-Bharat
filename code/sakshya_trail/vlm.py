"""A second reader for screenshots: a local vision model through Ollama on this computer (AI_CHANGES.md 4.2).

    vlm.ready()                             -> None when the second reader can run, else why not (kept as a note)
    vlm.read(data, sha256, cache_dir)       -> Seen: the five values the model saw, as printed, or why there are none
    vlm.merge(fields, words, seen, kind)    -> Merged: PaddleOCR's fields with the model's, by the source rule

The source rule (AI_CHANGES.md: a value AI read that cannot be found in the source is dropped):
- both readers read the same value: PaddleOCR's value, line and box, marked "two readers agree" and no longer
  flagged; agreement is the confidence, the model's own score is never used;
- only PaddleOCR read it: unchanged;
- only the model read it: kept only when the same value is in a line of the OCR text; it then carries that line and
  its box, is flagged for the officer and says it came from the second reader. Otherwise it is dropped and only
  shown to the officer as a suggestion (check AI_VALUE_NOT_IN_SOURCE);
- they differ: PaddleOCR's value, flagged, with both values shown (check OCR_LOW_CONFIDENCE).
A chat message is an instruction, not a payment: from a chat only the payee is taken. A payer equal to the payee
is dropped. A name alone is no party (as in ocr.py). The model never decides money: a screenshot stays a claim that
the officer confirms and that the bank's own rows confirm or contradict (claims.run).

Offline: only the Ollama server on this computer is called (127.0.0.1, localhost or ::1; any other address is
refused), from the main process (the OCR worker blocks every socket, loopback included). If Ollama is not running,
the model is not pulled, or a call fails or runs out of time, the picture is read exactly as before and a note says
why; after 2 failures in a row it is not tried again in this run. Answers are cached by sha256 + model digest +
prompt version + options, so a picture is read once per model; an answer the model could not finish is cached too
(it would stop the same way again), a time-out or a connection error is not.

Settings (environment): SAKSHYA_VLM = the model (default MODEL_DEFAULT) or "off"; SAKSHYA_OLLAMA = the server.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from sakshya_trail import ocr
from sakshya_trail.contracts import OcrWord

MODEL_DEFAULT = "qwen3-vl:2b"       # step 0 (context/research/2026-12-22_vlm-timing-and-second-reader.md): 4 GB GPU
HOST_DEFAULT = "http://127.0.0.1:11434"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
PROMPT_VERSION = "screens-v1"
OPTIONS = {"temperature": 0, "seed": 7, "num_predict": 3072, "num_ctx": 5120}   # a thinking model needs room:
# a Hindi SMS took 2,682 tokens (22 Dec, synth/dev); a picture it cannot finish stops at ~45 s on the RTX 3050
MAX_SIDE = 1600                     # pixels: larger pictures are scaled down first (a 720x1440 screenshot is not)
PING_TIMEOUT_S = 2.0
FIRST_TIMEOUT_S = 180.0             # the first picture includes loading the model
TIMEOUT_S = 90.0
MAX_FAILURES = 2                    # connection errors or time-outs in a row; an unfinished answer is not one
RECHECK_S = 60.0                    # Ollama found down or the model missing: look again after this long
FIELDS = ("utr", "amount_paise", "ts", "payer", "payee")
KEY_OF = {"utr": "utr", "amount_paise": "amount", "ts": "date_time", "payer": "payer", "payee": "payee"}
KEYS = tuple(KEY_OF.values())
PROMPT = """You are reading one screenshot from an Indian cyber-fraud case: a payment app receipt, a bank SMS, \
or a chat message.
Copy these five values exactly as they are printed in the picture. Do not guess, do not calculate, and do not \
fill anything in from context.
- utr: the transaction reference (UTR, UPI Ref No., RRN, IMPS or NEFT reference, or transaction ID).
- amount: the amount of the payment, as printed (for example "₹20,000.00").
- date_time: the date and time of the payment, as printed (not the phone's status-bar clock).
- payer: who the money came FROM: a UPI ID (name@bank), or a bank account written as the bank name and the \
visible digits (for example "HDFC Bank XX0101").
- payee: who the money went TO, written the same way.
If a value is not shown in the picture, give an empty string."""
SCHEMA = {"type": "object", "properties": {k: {"type": "string"} for k in KEYS}, "required": list(KEYS)}

_state: dict = {"failures": 0, "loaded": False, "down_why": None, "down_at": 0.0, "digest": {}}


@dataclass
class Seen:
    """What the second reader saw in one picture: values as printed (all five keys), or None with a note."""
    values: dict[str, str] | None
    model: str | None = None
    label: str = ""                  # model, digest and prompt version, for the provenance and the screen
    seconds: float = 0.0
    from_cache: bool = False
    cache_key: str | None = None
    note: str | None = None


@dataclass
class Merged:
    fields: dict
    agreed: list[str] = field(default_factory=list)          # both readers, same value
    filled: list[str] = field(default_factory=list)          # model only, found in the OCR text
    suggested: dict[str, str] = field(default_factory=dict)  # model only, not in the OCR text: as printed
    differ: dict[str, tuple] = field(default_factory=dict)   # field -> (PaddleOCR's value, model's as printed)
    dropped: dict[str, str] = field(default_factory=dict)    # field -> why the model's value was not used

    @property
    def used(self) -> bool:
        return bool(self.agreed or self.filled)


# ---------------------------------------------------------------- Ollama on this computer
def settings() -> tuple[str | None, str]:
    model = os.environ.get("SAKSHYA_VLM", MODEL_DEFAULT).strip()
    host = (os.environ.get("SAKSHYA_OLLAMA") or HOST_DEFAULT).strip().rstrip("/")
    return (None if model.lower() in ("", "off", "0", "no", "false") else model), host


def _local(host: str) -> bool:
    return urlparse(host).hostname in LOOPBACK


def _call(host: str, path: str, body: dict | None = None, timeout: float = TIMEOUT_S) -> dict:
    if not _local(host):
        raise ValueError(f"{host} is not this computer")
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(host + path, data=data, headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # never through a proxy
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _down(why: str) -> str:
    _state.update(down_why=why, down_at=time.monotonic())
    return why


def ready() -> str | None:
    model, host = settings()
    if model is None:
        return "second reader off (SAKSHYA_VLM=off)"
    if not _local(host):
        return f"second reader off: {host} is not this computer, and case files never leave it"
    if _state["failures"] >= MAX_FAILURES:
        return "second reader off for this run after 2 failed reads"
    if _state["down_why"] and time.monotonic() - _state["down_at"] < RECHECK_S:
        return _state["down_why"]
    try:
        tags = _call(host, "/api/tags", timeout=PING_TIMEOUT_S).get("models") or []
    except (urllib.error.URLError, OSError, ValueError):
        return _down(f"second reader off: Ollama is not running on {host}")
    digest = next((m.get("digest") for m in tags if model in (m.get("name"), m.get("model"))), None)
    if not digest:
        return _down(f"second reader off: the model {model} is not on this computer (ollama pull {model})")
    _state["down_why"] = None
    _state["digest"][model] = digest
    return None


def reset() -> None:
    """Forget failures, the loaded model and Ollama's state (tests, or after Ollama was restarted)."""
    _state.update(failures=0, loaded=False, down_why=None, down_at=0.0, digest={})


def _cache_get(cache_dir: Path | None, key: str) -> dict | None:
    """The cached answer: the five values, or {"no_answer": why} for an answer the model could not finish."""
    if cache_dir is None:
        return None
    try:
        d = json.loads((cache_dir / f"vlm_{key}.json").read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("no_answer"), str):
            return {"no_answer": d["no_answer"]}
        return d if isinstance(d, dict) and all(isinstance(d.get(k), str) for k in KEYS) else None
    except (OSError, ValueError):
        return None


def _cache_put(cache_dir: Path | None, key: str, values: dict) -> None:
    if cache_dir is None:
        return
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = cache_dir / f"vlm_{key}.tmp"
        tmp.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache_dir / f"vlm_{key}.json")
    except OSError:
        pass                                                     # no cache is slower, never wrong


def parse_answer(content: str) -> dict[str, str] | None:
    """The model's JSON answer -> the five values as strings, or None. A thinking model may leave text before it."""
    blocks = re.findall(r"\{[^{}]*\}", content or "")
    for text in reversed(blocks):
        try:
            d = json.loads(text)
        except ValueError:
            continue
        if isinstance(d, dict) and any(k in d for k in KEYS):
            return {k: str(d.get(k) or "").strip() for k in KEYS}
    return None


def _failed(seen: Seen, why: str, count: bool = True) -> Seen:
    _state["failures"] += count
    seen.note = f"second reader: {why}; the picture was read as before"
    return seen


def _image(data: bytes) -> bytes:
    """The picture as sent: scaled down to MAX_SIDE when larger (fewer image tokens), else the bytes unchanged."""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            if max(im.size) <= MAX_SIDE:
                return data
            im = im.convert("RGB")
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            buf = io.BytesIO()
            im.save(buf, "PNG")
            return buf.getvalue()
    except Exception:                                            # noqa: BLE001 - claims.picture_problem checked it
        return data


def read(data: bytes, sha256: str, cache_dir: Path | None = None) -> Seen:
    """Ask the local model for the five values in this picture (the checked bytes). Never raises."""
    why = ready()
    model, host = settings()
    if why:
        return Seen(None, model, note=why)
    digest = _state["digest"][model]
    label = f"{model} ({digest[:12]}), prompt {PROMPT_VERSION}"
    key = hashlib.sha256(
        f"{sha256}|{model}|{digest}|{PROMPT_VERSION}|{json.dumps(OPTIONS, sort_keys=True)}|{MAX_SIDE}".encode()
    ).hexdigest()[:40]
    seen = Seen(None, model, label, cache_key=key)
    if (hit := _cache_get(cache_dir, key)) is not None:
        seen.from_cache = True
        if "no_answer" in hit:                                   # it stops the same way again: not asked again
            return _failed(seen, f"no usable answer (stopped: {hit['no_answer']}) (cached)", count=False)
        seen.values = hit
        return seen
    picture = base64.b64encode(_image(data)).decode("ascii")
    body = {"model": model, "stream": False, "format": SCHEMA, "options": OPTIONS, "keep_alive": "30m",
            "think": False, "messages": [{"role": "user", "content": PROMPT, "images": [picture]}]}
    timeout = TIMEOUT_S if _state["loaded"] else FIRST_TIMEOUT_S
    t0 = time.perf_counter()
    try:
        try:
            res = _call(host, "/api/chat", body, timeout)
        except urllib.error.HTTPError as e:                      # a model without a thinking switch refuses it
            if e.code != 400 or "think" not in e.read().decode("utf-8", "replace").lower():
                raise
            body.pop("think")
            res = _call(host, "/api/chat", body, timeout)
    except (urllib.error.URLError, OSError, ValueError) as e:     # HTTPError and timeouts are among these
        return _failed(seen, f"{type(e).__name__} after {time.perf_counter() - t0:.0f} s")
    seen.seconds = round(time.perf_counter() - t0, 2)
    values = parse_answer((res.get("message") or {}).get("content") or "")
    if values is None:              # temperature 0 and a fixed seed: the same picture stops the same way, so keep it
        stopped = str(res.get("done_reason"))
        _cache_put(cache_dir, key, {"no_answer": stopped})
        return _failed(seen, f"no usable answer (stopped: {stopped}) after {seen.seconds:.0f} s", count=False)
    _state.update(failures=0, loaded=True)
    _cache_put(cache_dir, key, values)
    seen.values = values
    return seen


# ---------------------------------------------------------------- the model's values in PaddleOCR's shapes
def value_of(name: str, values: dict[str, str] | None):
    """One printed value -> the shape ocr.analyse gives that field (utr str, paise int, IST ISO time, party str)."""
    text = (values or {}).get(KEY_OF[name], "").strip()
    if not text:
        return None
    if name == "utr":
        u = re.sub(r"[^A-Za-z0-9]", "", text).upper()
        return u if 10 <= len(u) <= 35 and sum(c.isdigit() for c in u) >= 6 else None
    if name == "amount_paise":
        m = re.search(r"\d[\d,]*(?:\.\d{1,2})?", text.replace(" ", ""))
        p = ocr._paise(m.group(0)) if m else None
        return p if p else None
    if name == "ts":
        f = ocr._find_ts([OcrWord(text=text, bbox=(0, 0, 1, 1), conf=1.0)])
        return f["value"] if f else None
    if m := ocr.VPA.search(re.sub(r"\s*@\s*", "@", text)):           # payer / payee: a UPI id ...
        return m.group(1).lower()
    digits = re.findall(r"\d{3,}", text)                             # ... or an account's digits; a name is none
    if not digits:
        return None
    return digits[-1] if len(digits[-1]) >= 9 else "XX" + digits[-1]


def _digits(v) -> str:
    d = re.findall(r"\d+", str(v))
    return d[-1] if d else ""


def same(name: str, a, b) -> bool:
    if a is None or b is None:
        return False
    if name == "utr":
        return re.sub(r"[^A-Za-z0-9]", "", str(a)).upper() == re.sub(r"[^A-Za-z0-9]", "", str(b)).upper()
    if name == "amount_paise":
        return int(a) == int(b)
    if name == "ts":
        try:
            return datetime.fromisoformat(str(a)) == datetime.fromisoformat(str(b))
        except ValueError:
            return False
    sa, sb = str(a).strip().lower(), str(b).strip().lower()
    if "@" in sa or "@" in sb:
        return sa.replace(" ", "") == sb.replace(" ", "")
    da, db = _digits(sa), _digits(sb)
    return min(len(da), len(db)) >= 3 and (da.endswith(db) or db.endswith(da))


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _clock(m: re.Match) -> tuple[int, int]:
    """A TIME match (ocr.TIME) as a 24-hour (hour, minute)."""
    hh, mm = int(m.group(1)), int(m.group(2))
    ap = (m.group(4) or "").lower().replace(".", "").replace(" ", "")
    return (hh % 12 + (12 if ap == "pm" else 0) if ap else hh), mm


def in_source(name: str, value, words: list[OcrWord], utr: str | None = None) -> OcrWord | None:
    """The OCR line that holds this value, or None. A party's digits are never taken from the UTR's line."""
    if name == "utr":
        pat = re.compile(rf"(?<!\d){re.escape(value)}(?!\d)" if value.isdigit() else re.escape(value))
        return next((w for w in words if pat.search(_compact(w.text).upper())), None)
    if name == "amount_paise":
        for w in words:
            if any(ocr._paise(m.group(0)) == value for m in re.finditer(r"\d[\d,]*(?:\.\d{1,2})?", _compact(w.text))):
                return w
        return None
    if name == "ts":                 # ocr's own date rule already failed here, so: day, month, year and time present
        want = datetime.fromisoformat(value)
        mon = ocr.MONTHS.split("|")[want.month - 1]
        day = re.compile(rf"(?<!\d)0?{want.day}(?!\d)")
        month = re.compile(rf"{mon}|(?<!\d)0?{want.month}[/\-.]")
        clock_ok = (want.hour, want.minute) == (0, 0) or any(
            _clock(t) == (want.hour, want.minute) for w in words for t in ocr.TIME.finditer(w.text))
        for w in words:
            t = _compact(w.text).lower()
            if clock_ok and (str(want.year) in t or f"{want.year % 100:02d}" in t) and month.search(t) and day.search(
                    t.replace(str(want.year), " ")):
                return w
        return None
    if "@" in str(value):
        pat = re.compile(rf"(?<![a-z0-9._\-]){re.escape(value)}(?![a-z0-9])")
        return next((w for w in words if pat.search(re.sub(r"\s*@\s*", "@", w.text).lower())), None)  # words kept apart
    d = _digits(value)
    pat = re.compile(rf"(?<!\d){d}(?!\d)")
    for w in words:
        line = _compact(w.text).upper()
        if utr and utr.upper() in line:
            continue
        if pat.search(line):
            return w
    return None


def needed(fields: dict, kind: str) -> bool:
    """Ask the second reader only when PaddleOCR missed or flagged the UTR, amount or payer (AI_CHANGES.md F7); a
    clean reading stays as it is, and a missing payee or time alone (often not shown, as in an ATM SMS) is not worth
    a read. From a chat only the payee counts; a list of payments is never sent."""
    if kind == "transaction_list":
        return False
    names = ("payee",) if kind == "chat_instruction" else ("utr", "amount_paise", "payer")
    return any(not fields.get(n) or fields[n].get("value") in (None, "") or fields[n].get("check") for n in names)


def merge(fields: dict, words: list[OcrWord], seen: Seen, kind: str) -> Merged:
    """PaddleOCR's fields (ocr.analyse) with the second reader's values, by the source rule (module doc)."""
    out = Merged(dict(fields))
    if not seen.values or kind == "transaction_list":
        return out
    utr_now = (fields.get("utr") or {}).get("value") or value_of("utr", seen.values)
    for name in FIELDS:
        v = value_of(name, seen.values)
        if v is None:
            continue
        printed = seen.values[KEY_OF[name]]
        if kind == "chat_instruction" and name != "payee":
            out.dropped[name] = "a chat message is an instruction, not a payment"
            continue
        p = out.fields.get(name)
        have = p.get("value") if p else None
        if have not in (None, ""):
            if same(name, have, v):
                out.fields[name] = dict(p, check=False, rule=f"{p.get('rule', '')}; the second reader read the same")
                out.agreed.append(name)
            else:
                out.fields[name] = dict(p, check=True,
                                        rule=f"{p.get('rule', '')}; the second reader read '{printed}'")
                out.differ[name] = (have, printed)
            continue
        w = in_source(name, v, words, utr_now)
        if w is None:
            out.suggested[name] = printed
            continue
        out.fields[name] = {"value": v, "line": w.text, "bbox": list(w.bbox), "conf": w.conf, "check": True,
                            "rule": f"second reader ({seen.model}); the same value is in this line of the OCR text"}
        out.filled.append(name)
    for a, b in (("payer", "payee"), ("payee", "payer")):           # never one party on both sides
        if a in out.filled and same(a, out.fields[a]["value"], (out.fields.get(b) or {}).get("value")):
            out.fields[a] = fields.get(a)
            out.filled.remove(a)
            out.dropped[a] = f"the same as the {b}"
    return out
