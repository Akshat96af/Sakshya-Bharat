"""Step 0 of the AI design notes: time local vision models through Ollama on a case's screenshots.

    .venv\\Scripts\\python.exe code\\data\\ocr\\vlm_timing.py                # qwen3-vl:4b and :2b on C01_SCREENS
    .venv\\Scripts\\python.exe code\\data\\ocr\\vlm_timing.py --models qwen3-vl:2b    # one model
    .venv\\Scripts\\python.exe code\\data\\ocr\\vlm_timing.py --case C02 --repeat 2   # each picture twice

Talks only to the Ollama server on this machine (127.0.0.1); any other host is refused, so no
picture can leave the laptop through this script. Run it with Wi-Fi off; the Wi-Fi state is recorded.

Per model it records:
  Ollama version and model digest; how much of the model sits on the GPU (Ollama's /api/ps);
  first-call seconds (model unloaded first, so this includes loading it);
  median seconds per picture once warm; peak RAM of the Ollama processes; peak VRAM (nvidia-smi);
  whether each answer was valid JSON with the five fields;
  per field correct / missed / WRONG / extra against data/truth/screens/<case>.json, with the same
  normalising as ocr_eval.py (WRONG and extra are the dangerous ones and must stay 0).
The model is asked for values as printed; amount and date are then parsed by the app's own rules
(ocr._paise, ocr._find_ts), so a wrong conversion counts against the model, not hidden by it.

Changes no app code. Writes local/runs/vlm_timing_<case>.md and .json (local/ is never pushed).
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import psutil

HERE = Path(__file__).resolve().parent  # code/data/ocr
ROOT = HERE.parents[2]  # repo root
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(HERE))
from ocr_eval import FIELDS, norm  # noqa: E402  same fields and normalising as the PaddleOCR scorer

from sakshya_trail import ocr  # noqa: E402
from sakshya_trail.contracts import OcrWord  # noqa: E402

PROMPT_VERSION = "step0-v1"
SEED = 7
OPTIONS = {"num_predict": 2048, "num_ctx": 4096}  # thinking models reason first: room to finish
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
KEYS = ("utr", "amount", "date_time", "payer", "payee")
SCHEMA = {
    "type": "object",
    "properties": {k: {"type": "string"} for k in KEYS},
    "required": list(KEYS),
}
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


# ---------------------------------------------------------------- Ollama (loopback only)
class Ollama:
    def __init__(self, host: str, timeout: float):
        if urlparse(host).hostname not in LOOPBACK:
            sys.exit(f"Refusing {host}: this script talks only to the Ollama server on this machine (127.0.0.1).")
        self.host = host.rstrip("/")
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy

    def call(self, path: str, body: dict | None = None, timeout: float | None = None) -> dict:
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.host + path, data=data, headers={"Content-Type": "application/json"})
        with self.opener.open(req, timeout=timeout or self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def unload_all(self) -> None:
        for m in self.call("/api/ps").get("models", []):
            self.call("/api/generate", {"model": m["name"], "keep_alive": 0})
        for _ in range(60):
            if not self.call("/api/ps").get("models"):
                return
            time.sleep(0.5)


# ---------------------------------------------------------------- peak memory while a model runs
def vram_used_mib() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        ).stdout
        return int(out.split()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def ollama_ram_mb() -> float:
    total = 0
    for p in psutil.process_iter(["name", "memory_info"]):
        name = (p.info.get("name") or "").lower()
        if name.startswith("ollama") and p.info.get("memory_info"):
            total += p.info["memory_info"].rss
    return total / 2**20


class Peaks(threading.Thread):
    def __init__(self, every: float = 0.3):
        super().__init__(daemon=True)
        self.every, self.stop_flag = every, threading.Event()
        self.vram = self.ram = 0.0

    def run(self) -> None:
        while not self.stop_flag.is_set():
            v = vram_used_mib()
            if v is not None:
                self.vram = max(self.vram, v)
            self.ram = max(self.ram, ollama_ram_mb())
            self.stop_flag.wait(self.every)

    def stop(self) -> tuple[float, float]:
        self.stop_flag.set()
        self.join(timeout=10)
        return self.ram, self.vram


def wifi_state() -> str:
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    states = re.findall(r"^\s*State\s*:\s*(\S+)", out, re.M)
    return ", ".join(states) if states else "no Wi-Fi interface reported"


# ---------------------------------------------------------------- one picture
def ask(ol: Ollama, model: str, image: Path, think: bool | None) -> dict:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": PROMPT,
                      "images": [base64.b64encode(image.read_bytes()).decode("ascii")]}],
        "format": SCHEMA,
        "stream": False,
        "options": {"temperature": 0, "seed": SEED, **OPTIONS},
        "keep_alive": "15m",
    }
    if think is not None:
        body["think"] = think
    t0 = time.perf_counter()
    try:
        res = ol.call("/api/chat", body)
        err = None
    except urllib.error.HTTPError as e:
        res, err = {}, f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        res, err = {}, f"{type(e).__name__}: {e}"
    secs = time.perf_counter() - t0
    msg = res.get("message") or {}
    content = msg.get("content") or ""
    try:
        parsed = json.loads(content)
        valid = isinstance(parsed, dict) and all(isinstance(parsed.get(k), str) for k in KEYS)
    except json.JSONDecodeError:
        parsed, valid = None, False
    return {
        "secs": round(secs, 2),
        "error": err,
        "raw": content,
        "thinking_chars": len(msg.get("thinking") or ""),
        "parsed": parsed if valid else None,
        "valid": valid,
        "done_reason": res.get("done_reason"),
        "ollama_ns": {k: res.get(k) for k in ("total_duration", "load_duration", "prompt_eval_count",
                                               "prompt_eval_duration", "eval_count", "eval_duration")},
    }


def to_fields(p: dict | None) -> dict:
    """The model's printed values -> the truth file's shapes, using the app's own parsers."""
    out = dict.fromkeys(FIELDS)
    if not p:
        return out
    utr = re.sub(r"[^A-Za-z0-9]", "", p.get("utr", "")).upper()
    out["utr"] = utr or None
    if m := re.search(r"\d[\d,]*(?:\.\d{1,2})?", p.get("amount", "")):
        out["amount_paise"] = ocr._paise(m.group(0))
    if (dt := p.get("date_time", "").strip()):
        f = ocr._find_ts([OcrWord(text=dt, bbox=(0, 0, 1, 1), conf=1.0)])
        out["ts"] = f["value"] if f else None
    for k in ("payer", "payee"):           # a UPI id or an account's digits; a name alone is no party (as in ocr.py)
        v = p.get(k, "").strip()
        out[k] = v if ("@" in v or re.search(r"\d{3,}", v)) else None
    return out


def score(truth: dict, got: dict) -> dict:
    marks = {}
    for f in FIELDS:
        want, have = norm(f, truth.get(f)), norm(f, got.get(f))
        if want == have:
            marks[f] = ("correct", have)
        elif have is None:
            marks[f] = ("missed", None)
        elif want is None:
            marks[f] = ("extra", have)
        else:
            marks[f] = ("WRONG", have)
    return marks


# ---------------------------------------------------------------- one model
def run_model(ol: Ollama, model: str, pictures: list[tuple[Path, dict]], repeat: int) -> dict:
    tags = {m["name"]: m for m in ol.call("/api/tags").get("models", [])}
    if model not in tags:
        return {"model": model, "skipped": f"not pulled here (run: ollama pull {model})"}
    print(f"\n== {model}: unloading other models, then a cold first call ...", flush=True)
    ol.unload_all()
    idle_vram, idle_ram = vram_used_mib(), ollama_ram_mb()
    peaks = Peaks()
    peaks.start()

    think: bool | None = False  # ask for no thinking; if the model refuses the option, retry without it
    first = ask(ol, model, pictures[0][0], think)
    if first["error"] and "think" in first["error"].lower():
        think = None
        ol.unload_all()
        first = ask(ol, model, pictures[0][0], think)
    ps = next((m for m in ol.call("/api/ps").get("models", []) if m["name"] == model), {})

    warm = []
    order = pictures[1:] + pictures[:1]   # the cold picture last, once others have pushed it out of Ollama's cache
    for r in range(repeat):
        for path, truth in order:
            a = ask(ol, model, path, think)
            a["file"], a["round"] = path.name, r + 1
            a["fields"] = to_fields(a["parsed"])
            a["marks"] = score(truth, a["fields"])
            warm.append(a)
            print(f"  {path.name}: {a['secs']:.1f} s, valid JSON {a['valid']}"
                  + (f", error {a['error']}" if a["error"] else ""), flush=True)
    peak_ram, peak_vram = peaks.stop()

    tally = dict.fromkeys(("correct", "missed", "WRONG", "extra"), 0)
    for a in warm:
        for kind, _ in a["marks"].values():
            tally[kind] += 1
    size, size_vram = ps.get("size"), ps.get("size_vram")
    warm_secs = [a["secs"] for a in warm if not a["error"]]
    return {
        "model": model,
        "digest": tags[model].get("digest"),
        "disk_gb": round(tags[model].get("size", 0) / 1e9, 2),
        "think_option": think,
        "loaded_gb": round(size / 1e9, 2) if size else None,
        "on_gpu_pct": round(100 * size_vram / size) if size and size_vram is not None else None,
        "cold_file": pictures[0][0].name,
        "first_call_s": first["secs"],
        "first_call_error": first["error"],
        "first_load_s": round((first["ollama_ns"].get("load_duration") or 0) / 1e9, 2),
        "same_answer_cold_and_warm": first["parsed"]
        == next((a["parsed"] for a in warm if a["file"] == pictures[0][0].name), None),
        "median_warm_s": round(statistics.median(warm_secs), 2) if warm_secs else None,
        "max_warm_s": max(warm_secs) if warm_secs else None,
        "idle_vram_mib": idle_vram,
        "peak_vram_mib": peak_vram or None,
        "idle_ram_mb": round(idle_ram),
        "peak_ram_mb": round(peak_ram),
        "valid_json": f"{sum(a['valid'] for a in warm)}/{len(warm)}",
        "tally": tally,
        "first": first,
        "warm": warm,
    }


# ---------------------------------------------------------------- report
def report(meta: dict, results: list[dict]) -> str:
    lines = [
        (
            f"Case {meta['case']} ({meta['pictures']} pictures, each read {meta['repeat']}x warm), "
            f"Ollama {meta['ollama_version']}, prompt {PROMPT_VERSION}, seed {SEED}, temperature 0, "
            f"num_predict {OPTIONS['num_predict']}, num_ctx {OPTIONS['num_ctx']}. "
            f"Wi-Fi: {meta['wifi']}. {meta['when']}."
        ),
        "",
        (
            "| Model | Digest | Loaded | On GPU | First call s (load s) | Median warm s | Peak VRAM MiB (idle) "
            "| Peak RAM MB | Valid JSON | Correct | Missed | WRONG | Extra |"
        ),
        "|---" * 13 + "|",
    ]
    for r in results:
        if "skipped" in r:
            lines.append(f"| {r['model']} | {r['skipped']} |" + " |" * 11)
            continue
        t = r["tally"]
        lines.append(
            f"| {r['model']} | {(r['digest'] or '')[:12]} | {r['loaded_gb']} GB | {r['on_gpu_pct']}% "
            f"| {r['first_call_s']} ({r['first_load_s']}) | {r['median_warm_s']} "
            f"| {r['peak_vram_mib']} ({r['idle_vram_mib']}) | {r['peak_ram_mb']} | {r['valid_json']} "
            f"| {t['correct']} | {t['missed']} | {t['WRONG']} | {t['extra']} |"
        )
    for r in results:
        if "skipped" in r:
            continue
        lines += ["", f"**{r['model']}** per picture (warm):", "",
                  "| File | " + " | ".join(FIELDS) + " | s | prompt tokens (s) | answer tokens (s) | thinking chars |",
                  "|---" * (len(FIELDS) + 5) + "|"]
        for a in r["warm"]:
            cells = []
            for f in FIELDS:
                kind, have = a["marks"][f]
                cells.append({"correct": "ok", "missed": "missed"}.get(kind, f"{kind} {have}"))
            n = a["ollama_ns"]
            prompt_s, answer_s = (n.get("prompt_eval_duration") or 0) / 1e9, (n.get("eval_duration") or 0) / 1e9
            lines.append(f"| {a['file']} | " + " | ".join(cells)
                         + f" | {a['secs']} | {n.get('prompt_eval_count')} ({prompt_s:.1f})"
                         + f" | {n.get('eval_count')} ({answer_s:.1f}) | {a['thinking_chars']} |")
        if r["first_call_error"]:
            lines.append(f"\nFirst call error: {r['first_call_error']}")
        lines.append(f"\nSame answer cold and warm on {r['cold_file']}: "
                     f"{r['same_answer_cold_and_warm']}. Think option sent: {r['think_option']}.")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--models", nargs="+", default=["qwen3-vl:4b", "qwen3-vl:2b"])
    ap.add_argument("--case", default="C01_SCREENS")
    ap.add_argument("--repeat", type=int, default=1, help="warm reads of each picture")
    ap.add_argument("--host", default="http://127.0.0.1:11434")
    ap.add_argument("--timeout", type=float, default=300.0, help="seconds per call (a cold load can be slow)")
    ap.add_argument("--num-predict", type=int, default=OPTIONS["num_predict"], help="most answer tokens")
    ap.add_argument("--num-ctx", type=int, default=OPTIONS["num_ctx"], help="context window in tokens")
    args = ap.parse_args()
    OPTIONS.update(num_predict=args.num_predict, num_ctx=args.num_ctx)

    data = HERE.parents[0]
    if not (data / "cases" / args.case).is_dir():         # older cases moved to data/extra_reference (22 Dec)
        data = data / "extra_reference"
    truth = json.loads((data / "truth" / "screens" / f"{args.case}.json").read_text(encoding="utf-8"))["samples"]
    folder = data / "cases" / args.case / "screenshots"
    pictures = [(folder / t["file"], t) for t in truth]

    ol = Ollama(args.host, args.timeout)
    try:
        version = ol.call("/api/version")["version"]
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"Ollama is not answering on {args.host} ({e}). Start it, then run this again.")
    meta = {"case": args.case, "pictures": len(pictures), "repeat": args.repeat, "ollama_version": version,
            "wifi": wifi_state(), "when": time.strftime("%Y-%m-%d %H:%M"), "prompt_version": PROMPT_VERSION}
    if "connected" in meta["wifi"].lower().split(", ") or meta["wifi"].lower() == "connected":
        print("WARNING: Wi-Fi is connected. Step 0 is meant to run with Wi-Fi off.", flush=True)

    runs = ROOT / "local" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    results = []
    for m in args.models:                       # saved after each model, so a stopped run keeps what it measured
        results.append(run_model(ol, m, pictures, args.repeat))
        out = report(meta, results)
        (runs / f"vlm_timing_{args.case}.md").write_text(out + "\n", encoding="utf-8")
        (runs / f"vlm_timing_{args.case}.json").write_text(
            json.dumps({"meta": meta, "prompt": PROMPT, "schema": SCHEMA, "results": results},
                       indent=1, ensure_ascii=False),
            encoding="utf-8")
    print("\n" + out)
    print(f"\nWritten: local/runs/vlm_timing_{args.case}.md and .json")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
