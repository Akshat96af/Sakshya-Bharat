"""Score the screenshot OCR on every labelled sample (code/data/ocr).

    .venv\\Scripts\\python.exe code\\data\\ocr\\ocr_eval.py                      # samples/ (7 mock-ups)
    .venv\\Scripts\\python.exe code\\data\\ocr\\ocr_eval.py gpay                 # only files whose name contains "gpay"
    .venv\\Scripts\\python.exe code\\data\\ocr\\ocr_eval.py --set synth/dev      # another folder (heldout*: once)
    .venv\\Scripts\\python.exe code\\data\\ocr\\ocr_eval.py --engine tesseract   # one engine alone, no fallback
    .venv\\Scripts\\python.exe code\\data\\ocr\\ocr_eval.py --case C01_SCREENS  # a case's screenshots (truth in
                                                                           # data/truth/screens/<case>.json)
    ... --case S01 --cases-dir <folder of cases> --truth-dir <folder holding screens/S01.json>   # another case set

Also scores status (success/failed/pending/reversed) and, for transaction lists, rows
(each row = utr + amount; a row is correct only if both match).

Each field is one of:
  correct     value matches truth (or both empty)
  missed      truth has a value, the rules found none   (safe: the officer fills it in)
  WRONG       the rules found a different value          (dangerous: must be zero)
  extra       truth is empty, the rules found something  (also dangerous)
Writes the table to local/runs/ocr_eval*.md as well (local/ is never pushed).
"""

import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent  # code/data/ocr
ROOT = HERE.parents[2]  # repo root
sys.path.insert(0, str(ROOT / "code"))
from sakshya_trail import ocr  # noqa: E402

SAMPLES = HERE / "samples"
FIELDS = ["utr", "amount_paise", "payer", "payee", "ts"]


def norm(field, v):
    if v is None:
        return None
    v = str(v).strip()
    if field in ("payer", "payee"):
        if v.startswith("acct:") or not re.search(r"@", v):  # masked account: compare visible digits
            d = re.findall(r"\d+", v)
            return "acct:" + d[-1] if d else v.lower()
        return v.lower()
    return v


def main(filt="", folder=SAMPLES, engines=ocr.ENGINES, truth_file=None):
    truth = json.loads((truth_file or folder / "truth.json").read_text(encoding="utf-8"))["samples"]
    truth = [t for t in truth if filt in t["file"]]
    tally = {k: 0 for k in ("correct", "missed", "WRONG", "extra")}
    used: dict = {}
    total_s = 0.0
    kinds_ok = extras_ok = extras_n = 0
    st = {"ok": 0, "n": 0, "wrong": 0}
    rw = {"ok": 0, "n": 0, "wrong": 0}
    rows = [
        "| file | kind | status | " + " | ".join(FIELDS) + " | rows | extras | s |",
        "|---" * (len(FIELDS) + 6) + "|",
    ]
    for t in truth:
        t0 = time.perf_counter()
        res = ocr.read_and_analyse(folder / t["file"], engines)
        used[res["engine"]] = used.get(res["engine"], 0) + 1
        got = res["fields"]
        secs = time.perf_counter() - t0
        total_s += secs
        cells = []
        for f in FIELDS:
            want, have = norm(f, t[f]), norm(f, got[f]["value"] if got[f] else None)
            if want == have:
                k = "correct"
            elif have is None:
                k = "missed"
            elif want is None:
                k = "extra"
            else:
                k = "WRONG"
            tally[k] += 1
            mark = {"correct": "✅", "missed": "➖ missed", "WRONG": f"❌ got {have}", "extra": f"❌ extra {have}"}[k]
            flag = " ⚠" if got[f] and got[f]["check"] else ""
            cells.append(mark + flag)
        kind_cell = ("✅ " if res["kind"] == t.get("kind") else f"❌ want {t.get('kind')}, got ") + res["kind"]
        kinds_ok += res["kind"] == t.get("kind")
        st_cell = ""
        if "status" in t:
            want_s, have_s = t["status"], res.get("status")
            st["n"] += 1
            if want_s == have_s:
                st["ok"] += 1
                st_cell = f"✅ {have_s}"
            elif have_s is None:
                st_cell = f"➖ want {want_s}"
            else:
                st["wrong"] += 1
                st_cell = f"❌ want {want_s}, got {have_s}"
        rows_cell = ""
        want_r = t.get("rows") or []
        have_r = {(r.get("utr"), r.get("amount_paise")) for r in (res.get("rows") or [])}
        if want_r or have_r:
            want_set = {(r["utr"], r["amount_paise"]) for r in want_r}
            hit = len(want_set & have_r)
            bad = len(have_r - want_set)
            rw["n"] += len(want_set)
            rw["ok"] += hit
            rw["wrong"] += bad
            rows_cell = f"{hit}/{len(want_set)}" + (f" ❌{bad}" if bad else "")
        ex_want = t.get("extras", {})
        ex_hits = [
            k
            for k, v in ex_want.items()
            if str(res["extras"].get(k, "")).replace(" ", "").upper() == v.replace(" ", "").upper()
        ]
        extras_ok += len(ex_hits)
        extras_n += len(ex_want)
        ex_cell = f"{len(ex_hits)}/{len(ex_want)}" if ex_want else ""
        rows.append(
            f"| {t['file']} | {kind_cell} | {st_cell} | "
            + " | ".join(cells)
            + f" | {rows_cell} | {ex_cell} | {secs:.1f} |"
        )
    n = sum(tally.values())
    summary = (
        f"\n{len(truth)} screenshots, {n} fields: {tally['correct']} correct ({tally['correct'] / max(1, n):.0%}), "
        f"{tally['missed']} missed, {tally['WRONG'] + tally['extra']} wrong. "
        f"Kind right: {kinds_ok}/{len(truth)}. Extras: {extras_ok}/{extras_n}."
    )
    summary += f" Engines used: {used}. Time: {total_s:.1f} s ({total_s / max(1, len(truth)):.1f} s per image)."
    if st["n"]:
        summary += f" Status: {st['ok']}/{st['n']} ({st['wrong']} wrong)."
    if rw["n"] or rw["wrong"]:
        summary += f" List rows: {rw['ok']}/{rw['n']} ({rw['wrong']} wrong)."
    out = "\n".join(rows) + "\n" + summary
    print(out)
    (ROOT / "local" / "runs").mkdir(exist_ok=True)
    name = "ocr_eval" if folder == SAMPLES else "ocr_eval_" + (truth_file.stem if truth_file else folder.name)
    if engines != ocr.ENGINES:
        name += "_" + "_".join(engines)
    (ROOT / "local" / "runs" / (name + ".md")).write_text(out + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # the table has marks a cp1252 console cannot show
    args = sys.argv[1:]
    folder = SAMPLES
    if "--set" in args:
        i = args.index("--set")
        folder = HERE / args[i + 1]
        del args[i : i + 2]
    truth_file = None
    cases_dir, truth_dir = HERE.parents[0] / "cases", HERE.parents[0] / "truth"
    for opt in ("--cases-dir", "--truth-dir"):           # another case set (e.g. a folder of new test cases)
        if opt in args:
            i = args.index(opt)
            if opt == "--cases-dir":
                cases_dir = Path(args[i + 1])
            else:
                truth_dir = Path(args[i + 1])
            del args[i : i + 2]
    if "--case" in args:                       # a case's screenshots; their truth is kept outside the case folder
        i = args.index("--case")
        ref = HERE.parents[0] / "extra_reference"     # older datasets kept for reference (C01_SCREENS, C02, ...)
        if not (cases_dir / args[i + 1]).is_dir() and (ref / "cases" / args[i + 1]).is_dir():
            cases_dir, truth_dir = ref / "cases", ref / "truth"
        folder = cases_dir / args[i + 1] / "screenshots"
        truth_file = truth_dir / "screens" / f"{args[i + 1]}.json"
        del args[i : i + 2]
    engines = ocr.ENGINES
    if "--engine" in args:
        i = args.index("--engine")
        engines = (args[i + 1],)
        del args[i : i + 2]
    main(args[0] if args else "", folder, engines, truth_file)
