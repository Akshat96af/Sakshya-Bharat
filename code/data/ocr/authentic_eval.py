"""Score the signs-of-editing checks (sakshya_trail/authentic.py) on labelled picture sets.

    .venv\\Scripts\\python.exe code\\data\\ocr\\authentic_eval.py                  # clean negatives + AI-made originals
    .venv\\Scripts\\python.exe code\\data\\ocr\\authentic_eval.py --set synth/tampered/dev   # a labelled set (tuning)
    .venv\\Scripts\\python.exe code\\data\\ocr\\authentic_eval.py --final          # ONCE: unseen + gptimg_fakes
    add -v to print every sign's reason

Sets (folders under code/data/ocr unless an absolute path or local/...):
  clean negatives   gptimg, gptimg_hard, gptimg_degraded, samples, synth/dev: all unedited, so any sign is a false flag
  AI-made originals local/gptimg_raw, local/gptimg_hard_raw: GPT image PNGs with their C2PA manifest. A c2pa_ai sign
                    on them is TRUE ("AI-made detected"), reported apart; any other sign is a false flag
  labelled          synth/tampered/dev (tune here), synth/tampered/unseen and gptimg_fakes (scored once, --final):
                    truth.json says which pictures are edited
A picture counts as flagged when it has at least one sign; the strong-only count is shown beside it.
OCR words come from sakshya_trail.ocr.read_image (CPU PaddleOCR), cached by sha256 in local/runs/authentic_ocr/
(local/ is never pushed). The table is also written to local/runs/authentic_eval_*.md.
"""

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent  # code/data/ocr
ROOT = HERE.parents[2]  # repo root
sys.path.insert(0, str(ROOT / "code"))
from sakshya_trail import authentic, ocr  # noqa: E402
from sakshya_trail.contracts import OcrResult, OcrWord  # noqa: E402

CACHE = ROOT / "local" / "runs" / "authentic_ocr"
RUNS = ROOT / "local" / "runs"
CLEAN = ["gptimg", "gptimg_hard", "gptimg_degraded", "samples", "synth/dev"]
AI_RAW = ["local/gptimg_raw", "local/gptimg_hard_raw"]
DEV = ["synth/tampered/dev"]
FINAL = ["synth/tampered/unseen", "gptimg_fakes"]
PICTURES = {".png", ".jpg", ".jpeg", ".webp"}
FINAL_MARK = RUNS / "authentic_final.json"


def folder(name: str) -> Path:
    p = Path(name)
    if p.is_absolute():
        return p
    return ROOT / p if name.startswith("local/") else HERE / p


def words_of(path: Path, data: bytes) -> tuple[list[OcrWord], str | None]:
    sha = hashlib.sha256(data).hexdigest()
    hit = CACHE / f"{sha}.json"
    if hit.exists():
        d = json.loads(hit.read_text(encoding="utf-8"))
        return [OcrWord.model_validate(w) for w in d["words"]], d.get("engine")
    rd = ocr.read_image(data)
    CACHE.mkdir(parents=True, exist_ok=True)
    hit.write_text(json.dumps({"file": str(path), "engine": rd.engine, "notes": rd.notes,
                               "words": [w.model_dump(mode="json") for w in rd.result.words]}), encoding="utf-8")
    return list(rd.result.words), rd.engine


def edited_flag(entry: dict) -> bool:
    """Whether a truth entry is an edited picture (accepts the usual spellings of the label)."""
    for key in ("edited", "tampered", "fake", "is_edited"):
        if isinstance(entry.get(key), bool):
            return entry[key]
    label = str(entry.get("label") or entry.get("class") or "").lower()
    if label:
        return label in ("edited", "tampered", "fake", "forged")
    if "edit" in entry:
        return entry["edit"] not in (None, "", "none", "clean", False)
    raise KeyError(f"truth entry for {entry.get('file')} does not say whether it is edited: {sorted(entry)}")


def truth_of(d: Path) -> dict[str, dict] | None:
    f = d / "truth.json"
    if not f.exists():
        return None
    t = json.loads(f.read_text(encoding="utf-8"))
    items = t.get("samples") or t.get("pictures") or t.get("files") or t.get("items") if isinstance(t, dict) else t
    if isinstance(items, dict):
        items = [dict(v, file=k) for k, v in items.items()]
    return {e["file"]: e for e in items}


def run_set(name: str, verbose: bool, lines: list[str]) -> dict:
    d = folder(name)
    if not d.is_dir():
        print(f"== {name}: not found, skipped")
        return {}
    truth = truth_of(d)
    labelled = truth is not None and any(_has_label(e) for e in truth.values())
    files = sorted(p for p in d.rglob("*") if p.suffix.lower() in PICTURES)
    if labelled:
        files = [p for p in files if p.relative_to(d).as_posix() in truth or p.name in truth]
    ai_raw = name in AI_RAW
    tally = Counter()
    rules = Counter()
    by = {}  # (clean|edited, group) -> [flagged, n]: groups are the file kind (PNG, JPEG q90, WhatsApp) and edit method
    lines += [f"\n## {name}\n", "| file | truth | signs |", "|---|---|---|"]
    print(f"\n== {name} ({len(files)} pictures)")
    for p in files:
        data = p.read_bytes()
        words, engine = words_of(p, data)
        t0 = time.perf_counter()
        fields = ocr.analyse(OcrResult(text="\n".join(w.text for w in words), words=words))["fields"]
        found = authentic.signs(data, words, fields)
        secs = time.perf_counter() - t0
        key = p.relative_to(d).as_posix()
        entry = (truth or {}).get(key) or (truth or {}).get(p.name) or {}
        edited = edited_flag(entry) if labelled else False
        ai_signs = [s for s in found if s.rule == "c2pa_ai"]
        other = [s for s in found if s.rule != "c2pa_ai"] if ai_raw else found
        flagged, strong = bool(other), any(s.strength == authentic.STRONG for s in other)
        for s in found:
            rules[s.rule] += 1
        if ai_raw:
            tally["n"] += 1
            tally["ai_detected"] += bool(ai_signs)
            tally["false"] += flagged
            tally["false_strong"] += strong
        elif edited:
            tally["edited"] += 1
            tally["edited_flagged"] += flagged
            tally["edited_strong"] += strong
        else:
            tally["clean"] += 1
            tally["false"] += flagged
            tally["false_strong"] += strong
        if labelled:
            groups = [_kind(entry, p)] + ([f"method {_how(entry)}"] if edited and _how(entry) else [])
            for g in groups:
                cell = by.setdefault(("edited" if edited else "clean", g), [0, 0])
                cell[0] += flagged
                cell[1] += 1
        if ai_raw:
            label = "AI-made"
        else:
            label = "EDITED" + (f" ({_how(entry)})" if _how(entry) else "") if edited else "clean"
        label += f" {_kind(entry, p)}" if labelled else ""
        shown = ", ".join(f"{s.layer}:{s.rule}({s.strength[0]})" for s in found) or "-"
        mark = ""
        if not ai_raw:
            mark = "  <- FALSE FLAG" if flagged and not edited else ("  <- missed" if edited and not flagged else "")
        print(f"  {key:44s} {label:34s} {shown}{mark}  [{secs:.2f}s, {engine}]")
        if verbose:
            for s in found:
                print(f"      {s.layer} {s.strength}: {s.reason}" + (f" box {list(s.bbox)}" if s.bbox else ""))
        lines.append(f"| {key} | {label} | {shown}{mark} |")
    summary = _summary(name, tally, ai_raw)
    for (cls, g), (f, n) in sorted(by.items()):
        what = "flagged" if cls == "edited" else "falsely flagged"
        summary += f"\n    {cls} {g}: {what} {f}/{n}"
    print("  " + summary)
    if rules:
        print("  signs by rule: " + ", ".join(f"{r} {n}" for r, n in rules.most_common()))
    lines.append(f"\n{summary}\n")
    return {"name": name, "tally": dict(tally), "rules": dict(rules), "summary": summary}


def _has_label(e: dict) -> bool:
    try:
        edited_flag(e)
        return True
    except KeyError:
        return False


def _how(entry: dict) -> str:
    """The edit method from the truth entry (scoring only: authentic.py never sees it)."""
    e = entry.get("edit")
    if isinstance(e, dict):
        return str(e.get("method") or e.get("how") or "")[:30]
    for key in ("how", "method", "edit_type"):
        if entry.get(key):
            return str(entry[key])[:30]
    return ""


def _kind(entry: dict, p: Path) -> str:
    """PNG, JPEG q90 or WhatsApp copy, from the truth entry (scoring only)."""
    if entry.get("recompressed"):
        return "WhatsApp copy"
    fmt = str(entry.get("format") or p.suffix.lstrip(".")).lower()
    return "PNG" if fmt == "png" else "JPEG q90" if fmt in ("jpeg", "jpg") else fmt


def _summary(name: str, t: Counter, ai_raw: bool) -> str:
    if ai_raw:
        return (f"{name}: AI-made detected {t['ai_detected']}/{t['n']} (C2PA); other signs (false flags) "
                f"{t['false']}/{t['n']} (strong {t['false_strong']})")
    parts = []
    if t["edited"]:
        parts.append(f"edited flagged {t['edited_flagged']}/{t['edited']} (strong {t['edited_strong']})")
    parts.append(f"clean falsely flagged {t['false']}/{t['clean']} (strong {t['false_strong']})")
    return f"{name}: " + ", ".join(parts)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", action="append", help="a set folder (repeatable); default: clean negatives + AI-made")
    ap.add_argument("--final", action="store_true", help="score tampered/unseen and gptimg_fakes: ONCE, at the end")
    ap.add_argument("--again", action="store_true", help="allow --final a second time (then it is no longer unseen)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    if a.final:
        if FINAL_MARK.exists() and not a.again:
            print(f"--final was already run ({FINAL_MARK}); the unseen sets are no longer unseen. Use --again to "
                  "run it anyway and report it as such.")
            return 2
        sets = FINAL
    else:
        sets = a.set or (CLEAN + AI_RAW)
    lines = ["# authentic.py signs", "", "thresholds: `" + json.dumps(authentic.THRESHOLDS) + "`"]
    results = [r for s in sets if (r := run_set(s, a.verbose, lines))]
    print("\n== summary")
    for r in results:
        print("  " + r["summary"])
    RUNS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = RUNS / f"authentic_eval_{'final_' if a.final else ''}{stamp}.md"
    out.write_text("\n".join(lines + ["", "## summary", ""] + [r["summary"] for r in results]) + "\n",
                   encoding="utf-8")
    if a.final:
        FINAL_MARK.write_text(json.dumps({"when": stamp, "thresholds": authentic.THRESHOLDS, "results": results},
                                         indent=1), encoding="utf-8")
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
