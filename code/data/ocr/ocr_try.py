"""Try the screenshot OCR from the terminal.

    .venv\\Scripts\\python.exe code\\data\\ocr\\ocr_try.py <image> [<image> ...]

Prints which engine read it, every line read (with confidence), then the five payment fields and where each
came from.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # code/

from sakshya_trail import ocr  # noqa: E402
from sakshya_trail.fmt import fmt_rs  # noqa: E402

for p in sys.argv[1:]:
    t0 = time.perf_counter()
    res = ocr.read_and_analyse(p)
    result = res["result"]
    secs = time.perf_counter() - t0
    print(f"\n=== {p}  ({len(result.words)} lines, {secs:.1f} s, read by {res['engine_model'] or 'no engine'})")
    for note in res["engine_notes"]:
        print(f"  not used: {note}")
    for c in res["checks"]:
        print(f"  CHECK {c['code']}: {c['message']} {c['what_to_do']}")
    for w in result.words:
        print(f"  {w.conf:.2f}{' LOW' if w.conf < ocr.LOW_CONF else '    '}  {w.text}")
    print(f"  --- kind: {res['kind']} ({res['kind_why']})")
    if res["extras"]:
        print(f"  --- extras: {res['extras']}")
    print("  --- fields")
    for k, f in res["fields"].items():
        if f is None:
            print(f"  {k:13} not found")
        else:
            v = fmt_rs(f["value"]) if k == "amount_paise" else f["value"]
            print(
                f"  {k:13} {v}{'  CHECK' if f['check'] else ''}   "
                f'[conf {f["conf"]:.2f}, from "{f["line"]}", {f["rule"]}]'
            )
