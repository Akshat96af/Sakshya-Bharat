"""Before and after: PaddleOCR alone, and PaddleOCR + the second reader (sakshya_trail/vlm.py), on a labelled set.

    .venv\\Scripts\\python.exe code\\data\\ocr\\vlm_eval.py --set synth/dev          # tune here
    .venv\\Scripts\\python.exe code\\data\\ocr\\vlm_eval.py --set synth/heldout4     # unseen: score once
    .venv\\Scripts\\python.exe code\\data\\ocr\\vlm_eval.py --case C01_SCREENS       # a case's screenshots

Same scoring as ocr_eval.py on the five fields: correct / missed / WRONG / extra (WRONG and extra must stay 0).
Exactly as in the app: the second reader runs only where PaddleOCR missed or flagged a value (vlm.needed), and its
values are used only by the source rule (vlm.merge). Also counted: values flagged for the officer to check (less
is less work), and the model's suggestions that the source rule kept out (right or wrong against the truth).
The model is SAKSHYA_VLM (default vlm.MODEL_DEFAULT); answers are cached in local/runs/vlm_cache.
Writes local/runs/vlm_eval_<set>.md (local/ is never pushed).
"""

import hashlib
import json
import os
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent  # code/data/ocr
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(HERE))
from ocr_eval import FIELDS, norm  # noqa: E402

from sakshya_trail import ocr, vlm  # noqa: E402

CACHE = ROOT / "local" / "runs" / "vlm_cache"
MARK = {"correct": "ok", "missed": "missed", "WRONG": "WRONG", "extra": "EXTRA"}


def mark(want, have, field) -> str:
    want, have = norm(field, want), norm(field, have)
    if want == have:
        return "correct"
    return "missed" if have is None else ("extra" if want is None else "WRONG")


def main(folder: Path, truth_file: Path, name: str) -> None:
    truth = json.loads(truth_file.read_text(encoding="utf-8"))["samples"]
    model, _ = vlm.settings()
    tally = {w: dict.fromkeys(("correct", "missed", "WRONG", "extra", "flagged"), 0) for w in ("before", "after")}
    sugg = {"n": 0, "right": 0, "wrong": 0}
    calls, secs = 0, []
    rows = ["| file | kind | " + " | ".join(FIELDS) + " | second reader |", "|---" * (len(FIELDS) + 3) + "|"]
    for t in truth:
        path = folder / t["file"]
        data = path.read_bytes()
        res = ocr.read_and_analyse(path)
        before, kind = res["fields"], res.get("kind") or "unknown"
        seen, note = vlm.Seen(None), "not needed"
        if vlm.needed(before, kind):
            seen = vlm.read(data, hashlib.sha256(data).hexdigest(), CACHE)
            calls += 1
            if seen.values is not None and not seen.from_cache:
                secs.append(seen.seconds)
            note = seen.note or (f"{seen.seconds} s" + (" (cache)" if seen.from_cache else ""))
        merged = vlm.merge(before, res["result"].words if res.get("result") else [], seen, kind)
        cells = []
        for fld in FIELDS:
            got = {}
            for when, fields in (("before", before), ("after", merged.fields)):
                f = fields.get(fld)
                k = mark(t.get(fld), f["value"] if f else None, fld)
                tally[when][k] += 1
                tally[when]["flagged"] += bool(f and f.get("check") and k == "correct")
                got[when] = MARK[k] + (" ⚠" if f and f.get("check") else "")
            tag = " (2 agree)" if fld in merged.agreed else (" (filled)" if fld in merged.filled else "")
            cells.append(got["before"] if got["before"] == got["after"] and not tag else
                         f"{got['before']} → {got['after']}{tag}")
        for fld, printed in merged.suggested.items():
            sugg["n"] += 1
            right = norm(fld, vlm.value_of(fld, seen.values)) == norm(fld, t.get(fld))
            sugg["right" if right else "wrong"] += 1
            note += f"; kept out {fld} '{printed}' ({'right' if right else 'wrong'})"
        rows.append(f"| {t['file']} | {kind} | " + " | ".join(cells) + f" | {note} |")
    n = len(truth) * len(FIELDS)

    def line(w):
        x = tally[w]
        return (f"{w}: {x['correct']}/{n} correct, {x['missed']} missed, {x['WRONG']} WRONG, {x['extra']} extra; "
                f"{x['flagged']} correct values flagged for checking")

    med = f", median {statistics.median(secs):.1f} s per fresh read" if secs else ""
    head = (f"Set {name}: {len(truth)} pictures. Second reader {model or 'off'} (prompt {vlm.PROMPT_VERSION}), "
            f"asked on {calls} pictures{med}. {time.strftime('%Y-%m-%d %H:%M')}.")
    kept_out = (f"Model values kept out by the source rule: {sugg['n']} ({sugg['right']} would have been right, "
                f"{sugg['wrong']} wrong).")
    out = "\n".join(rows) + "\n\n" + "\n".join([head, line("before"), line("after"), kept_out])
    print(out)
    runs = ROOT / "local" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    (runs / f"vlm_eval_{name}.md").write_text(out + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("SAKSHYA_VLM", vlm.MODEL_DEFAULT)
    args = sys.argv[1:]
    if "--case" in args:
        case = args[args.index("--case") + 1]
        data = HERE.parents[0]
        if not (data / "cases" / case).is_dir():          # older cases moved to data/extra_reference (22 Dec)
            data = data / "extra_reference"
        main(data / "cases" / case / "screenshots", data / "truth" / "screens" / f"{case}.json", case)
    else:
        rel = args[args.index("--set") + 1] if "--set" in args else "samples"
        main(HERE / rel, HERE / rel / "truth.json", Path(rel).name)
