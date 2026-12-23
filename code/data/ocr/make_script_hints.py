"""Write data/ocr/script_hints.json: which reader each case picture needs, by sha256, so the app never runs the
Hindi check on them (ocr._paddle_any_script reads a recorded picture once, with the right model).

Each picture is read once with the Hindi model (devanagari_PP-OCRv5_mobile_rec). 'deva' when its reading holds at
least indic.MIN_LETTERS Hindi letters, else 'none'. Run again after a case picture changes (a changed picture has a
new sha256: without a record the app checks it once and keeps the answer in models/ocr/script_hints.json).

    python data/ocr/make_script_hints.py
"""

import hashlib
import json
import sys
from pathlib import Path

CODE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CODE))
from sakshya_trail import indic, ocr  # noqa: E402

PICTURES = (".png", ".jpg", ".jpeg")


def main() -> None:
    if not ocr.hindi_ready():
        raise SystemExit(f"Hindi model not in {ocr.model_dir(ocr.HINDI_REC)}: run setup.ps1 (or ocr.download_models())")
    pictures = {}
    for p in sorted((CODE / "data" / "cases").glob("*/screenshots/*")):
        if p.suffix.lower() not in PICTURES:
            continue
        data = p.read_bytes()
        try:
            letters = indic.letters(ocr._paddle_read(data, hindi=True).text, "deva")
        except Exception as e:  # noqa: BLE001 - an unreadable picture gets no record (the app checks it itself)
            print(f"skipped {p.name}: {type(e).__name__}: {e}")
            continue
        script = "deva" if letters >= indic.MIN_LETTERS else "none"
        pictures[hashlib.sha256(data).hexdigest()] = {
            "script": script, "hindi_letters": letters, "file": p.relative_to(CODE / "data").as_posix()}
        print(f"{script:5} {letters:4}  {p.relative_to(CODE / 'data').as_posix()}", flush=True)
    out = {"_how": "data/ocr/make_script_hints.py: each case picture read once with " + ocr.HINDI_REC + "; 'deva' "
                   f"when its reading holds at least {indic.MIN_LETTERS} Hindi letters (then the app reads it with "
                   "that model), 'none' otherwise (the main reader). Keyed by the picture's sha256.",
           "pictures": dict(sorted(pictures.items(), key=lambda kv: kv[1]["file"]))}
    ocr.SCRIPT_HINTS.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(ocr.SCRIPT_HINTS, len(pictures), "pictures")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
