"""Tune and score the reused-picture check (claims.reused: common.dhash fingerprint + values read) on labelled pairs.

    .venv\\Scripts\\python.exe code\\data\\ocr\\dhash_eval.py            # dev pairs: the tuning table
    .venv\\Scripts\\python.exe code\\data\\ocr\\dhash_eval.py --final    # ONCE: unseen pairs at claims.REUSE_DISTANCE
    add --ocr to take each picture's values from the app's own reading (PaddleOCR, ocr.read_image + ocr.analyse)
    instead of the truth file; add -v to list every pair the rule gets wrong

Sets (folders under code/data/ocr):
  dev     synth/tampered/dev (from heldout2) + synth/dev           tune the distance here only
  unseen  synth/tampered/unseen (from heldout3) + synth/heldout + synth/heldout4    scored once (--final)
Every pair of pictures in a set is labelled from the truth files (make_tampered.py says which file comes from which):
  resaved        the same picture in another file (PNG, JPEG q90, WhatsApp-style JPEG q70), same values   -> flag "same"
  edited_one     a copy with ONE value (UTR or amount) edited, against the clean picture or another file of
                 the same edit                                                                      -> flag "differs"
  edited_two     two copies with different edits (the UTR in one, the amount in the other, or two rows of a
                 list): two values differ between them; each is caught against the clean picture instead
  theme_twin     the same payment drawn again in dark mode: same values, another picture              -> no flag
  other_receipt  two different receipts (other values), many of the same app layout                   -> no flag
                 also scored with the second receipt given the first one's amount (two real payments of one
                 amount, as instalments are): the UTR and time still differ                          -> no flag
A pair is flagged when the fingerprints are at most D bits apart (fingerprint) and, for the full rule, when
claims.reuse_verdict on the two pictures' values gives "same" or "differs" (one value changed).
The table is also written to local/runs/dhash_eval_*.md (local/ is never pushed).
"""

import argparse
import hashlib
import itertools
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent  # code/data/ocr
ROOT = HERE.parents[2]  # repo root
sys.path.insert(0, str(ROOT / "code"))
from sakshya_trail import claims  # noqa: E402
from sakshya_trail.common import dhash, hamming  # noqa: E402

RUNS = ROOT / "local" / "runs"
OCR_CACHE = RUNS / "dhash_ocr"
DEV = ["synth/tampered/dev", "synth/dev"]
FINAL = ["synth/tampered/unseen", "synth/heldout", "synth/heldout4"]
PICTURES = {".png", ".jpg", ".jpeg", ".webp"}
LABELS = ("resaved", "edited_one", "edited_two", "theme_twin", "other_receipt")
SHOULD_FLAG = {"resaved": "same", "edited_one": "differs"}
DISTANCES = range(0, 17)


def truth_values(entry: dict) -> list[tuple]:
    """(utr, amount_paise) per payment the picture shows: one per row of a list, else one."""
    rows = entry.get("rows")
    if rows:
        return [(r.get("utr") or None, r.get("amount_paise"), r.get("ts") or None) for r in rows]
    if not entry.get("utr") and entry.get("amount_paise") is None:
        return []
    return [(entry.get("utr") or None, entry.get("amount_paise"), entry.get("ts") or None)]


def ocr_values(path: Path, data: bytes) -> list[tuple]:
    """The values the app reads (PaddleOCR in this process, then the field rules), cached by sha256."""
    from sakshya_trail import ocr

    sha = hashlib.sha256(data).hexdigest()
    hit = OCR_CACHE / f"{sha}.json"
    if hit.exists():
        return [tuple(v) for v in json.loads(hit.read_text(encoding="utf-8"))["values"]]
    rd = ocr.read_image(data)
    res = ocr.analyse(rd.result)
    rows = res.get("rows") or []
    if rows:
        vals = [(r.get("utr"), abs(r["amount_paise"]) if r.get("amount_paise") is not None else None, None)
                for r in rows]
    else:
        f = res["fields"]
        utr, amount, ts = ((f.get(k) or {}).get("value") for k in ("utr", "amount_paise", "ts"))
        vals = [] if utr is None and amount is None else [(utr, abs(int(amount)) if amount is not None else None,
                                                           ts)]
    OCR_CACHE.mkdir(parents=True, exist_ok=True)
    hit.write_text(json.dumps({"file": str(path), "engine": rd.engine, "values": vals}), encoding="utf-8")
    return vals


def pictures(sets: list[str], use_ocr: bool) -> list[dict]:
    """Every labelled picture of the sets: name, group (the picture it was made from), dark twin, values, dhash."""
    out = []
    for name in sets:
        d = HERE / name
        truth = {e["file"]: e for e in json.loads((d / "truth.json").read_text(encoding="utf-8"))["samples"]}
        for p in sorted(x for x in d.iterdir() if x.suffix.lower() in PICTURES):
            e = truth[p.name]
            data = p.read_bytes()
            src = str(e.get("source") or f"{name}/{p.name}").split(" (")[0]
            out.append({"file": f"{name}/{p.name}", "group": src, "dark": bool(e.get("dark_twin")),
                        "edit": (e.get("edit") or {}).get("field"),
                        "values": ocr_values(p, data) if use_ocr else truth_values(e),
                        "truth": truth_values(e), "dhash": dhash(data)})
    return out


def label(a: dict, b: dict) -> str:
    if a["group"] != b["group"]:
        return "other_receipt"
    if a["dark"] != b["dark"]:
        return "theme_twin"
    ka, kb = (Counter((u, m) for u, m, *_ in x["truth"]) for x in (a, b))
    left, right = list((ka - kb).elements()), list((kb - ka).elements())
    if not left and not right:
        return "resaved"
    if len(left) == 1 == len(right) and sum(x != y for x, y in zip(left[0], right[0], strict=True)) == 1:
        return "edited_one"
    return "edited_two"


def pairs(pics: list[dict]) -> list[dict]:
    out = []
    for a, b in itertools.combinations(pics, 2):
        verdict = claims.reuse_verdict(a["values"], b["values"])
        twin = None                                     # instalment test: b given a's amount, other UTR and time
        if len(a["values"]) == 1 == len(b["values"]) and a["values"][0][1] is not None:
            u, _, *t = b["values"][0]
            twin = claims.reuse_verdict(a["values"], [(u, a["values"][0][1], *t)])
        out.append({"twin": twin[0] if twin else None, "a": a["file"], "b": b["file"], "label": label(a, b),
                    "d": hamming(a["dhash"], b["dhash"]),
                    "verdict": verdict[0] if verdict else None,
                    "receipts": tuple(sorted((a["group"] + ("#dark" if a["dark"] else ""),
                                              b["group"] + ("#dark" if b["dark"] else ""))))})
    return out


def flagged(p: dict, dist: int, full: bool) -> bool:
    return p["d"] <= dist and (not full or p["verdict"] is not None)


def right(p: dict, dist: int) -> bool:
    """A flagged copy is right when the rule says what it is ("same" for a re-save, "differs" for an edit)."""
    return flagged(p, dist, True) and p["verdict"] == SHOULD_FLAG[p["label"]]


def table(prs: list[dict], dists, lines: list[str]) -> None:
    n = Counter(p["label"] for p in prs)
    other_receipts = {p["receipts"] for p in prs if p["label"] == "other_receipt"}
    head = ("| D | re-saved caught (said 'same') | edited caught (said 'differs') | two edits, flagged | "
            "dark twin flagged | other receipt, fingerprint only | other receipt, full rule | "
            "receipt pairs falsely flagged | other receipt given the same amount, full rule |")
    lines += [head, "|" + "---|" * 9]
    print(head)
    for dist in dists:
        res = {k: sum(flagged(p, dist, True) for p in prs if p["label"] == k) for k in LABELS}
        ok = {k: sum(right(p, dist) for p in prs if p["label"] == k) for k in SHOULD_FLAG}
        fp_only = sum(flagged(p, dist, False) for p in prs if p["label"] == "other_receipt")
        bad_receipts = {p["receipts"] for p in prs if p["label"] == "other_receipt" and flagged(p, dist, True)}
        row = (f"| {dist} | {res['resaved']}/{n['resaved']} ({ok['resaved']}) | {res['edited_one']}/{n['edited_one']}"
               f" ({ok['edited_one']}) | {res['edited_two']}/{n['edited_two']} | {res['theme_twin']}/{n['theme_twin']}"
               f" | {fp_only}/{n['other_receipt']} | {res['other_receipt']}/{n['other_receipt']} | "
               f"{len(bad_receipts)}/{len(other_receipts)} | {twins(prs, dist)} |")
        lines.append(row)
        print(row)


def twins(prs: list[dict], dist: int) -> str:
    """Other receipts made to show the same amount (as two real instalments of one amount would): flagged pairs."""
    tested = [p for p in prs if p["label"] == "other_receipt" and "twin" in p]
    return f"{sum(p['d'] <= dist and p['twin'] is not None for p in tested)}/{len(tested)}"


def misses(prs: list[dict], dist: int) -> list[str]:
    out = []
    for p in prs:
        if p["label"] in SHOULD_FLAG and not right(p, dist):
            out.append(f"  missed {p['label']}: {p['a']} ~ {p['b']} d={p['d']} said {p['verdict']}")
        elif p["label"] in ("theme_twin", "other_receipt") and flagged(p, dist, True):
            out.append(f"  FALSE FLAG {p['label']}: {p['a']} ~ {p['b']} d={p['d']} said {p['verdict']}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--final", action="store_true", help="score the unseen pairs at claims.REUSE_DISTANCE: ONCE")
    ap.add_argument("--again", action="store_true", help="allow --final a second time (then it is no longer unseen)")
    ap.add_argument("--ocr", action="store_true", help="values from the app's reading, not the truth file")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    mark = RUNS / f"dhash_final{'_ocr' if a.ocr else ''}.json"
    if a.final and mark.exists() and not a.again:
        print(f"--final was already run ({mark}); the unseen pairs are no longer unseen. Use --again to run it "
              "anyway and report it as such.")
        return 2
    sets = FINAL if a.final else DEV
    started = time.perf_counter()
    pics = pictures(sets, a.ocr)
    prs = pairs(pics)
    values = "the app's OCR reading" if a.ocr else "the truth file (as if read right)"
    lines = ["# reused-picture check (claims.reused)", "",
             (f"sets: {', '.join(sets)}; {len(pics)} pictures, {len(prs)} pairs; values from {values}; "
              f"claims.REUSE_DISTANCE = {claims.REUSE_DISTANCE}"), ""]
    print("\n".join(lines))
    dists = [claims.REUSE_DISTANCE] if a.final else DISTANCES
    table(prs, dists, lines)
    dist_hist = defaultdict(Counter)
    for p in prs:
        dist_hist[p["label"]][p["d"]] += 1
    lines += ["", "fingerprint distance per label (distance: pairs):"]
    for k in LABELS:
        h = dist_hist[k]
        lines.append(f"- {k}: " + ", ".join(f"{d}: {h[d]}" for d in sorted(h) if d <= 16)
                     + (f", above 16: {sum(v for d, v in h.items() if d > 16)}" if any(d > 16 for d in h) else ""))
    print("\n".join(lines[-len(LABELS) - 1:]))
    wrong = misses(prs, claims.REUSE_DISTANCE)
    lines += ["", f"at D = {claims.REUSE_DISTANCE}: {len(wrong)} pairs the rule gets wrong (missed or false flag)"]
    print(lines[-1])
    if a.verbose or a.final:
        lines += wrong
        print("\n".join(wrong))
    secs = time.perf_counter() - started
    lines.append(f"\n{secs:.1f} s")
    RUNS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = RUNS / f"dhash_eval_{'final_' if a.final else ''}{'ocr_' if a.ocr else ''}{stamp}.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if a.final:
        mark.write_text(json.dumps({"when": stamp, "distance": claims.REUSE_DISTANCE, "lines": lines},
                                         indent=1), encoding="utf-8")
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
