"""Make the gptimg test pictures with GPT image generation (Codex CLI, signed in with ChatGPT).

Run from the repo root:
    python code/data/ocr/gptimg/make_gptimg.py --out local/gptimg_raw [--only app_failed.png] [--jobs 2]
    python code/data/ocr/gptimg/make_gptimg.py --out local/gptimg_hard_raw \
        --prompts code/data/ocr/gptimg_hard/prompts.json

Pictures already in --out are skipped, so a failed run can be started again. Each picture is one
`codex exec` call (about 50 s). Only the prompts in prompts.json are sent: no case file, no personal data.
Only the pictures are AI-made. A person then reads each picture and writes truth.json from what it shows.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent


def codex_exe() -> str:
    """The codex program: $CODEX, then PATH, then the one inside the Codex app (Windows)."""
    found = os.environ.get("CODEX") or shutil.which("codex")
    if found:
        return found
    if os.name == "nt":
        ask = "(Get-AppxPackage -Name OpenAI.Codex).InstallLocation"
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True)
        exe = Path(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "") / "app" / "resources" / "codex.exe"
        if exe.is_file():
            return str(exe)
    sys.exit("codex not found: install the Codex app or CLI, or set CODEX to its path")


def make(cx: str, out: Path, pic: dict, prefix: str) -> str:
    target = out / pic["file"]
    if target.exists():
        return f"{pic['file']}: already there"
    start = time.time()
    prompt = prefix.format(file=pic["file"]) + pic["prompt"]
    try:
        r = subprocess.run([cx, "exec", "-s", "workspace-write", "-C", str(out), prompt], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=600)
    except subprocess.TimeoutExpired:
        return f"{pic['file']}: FAILED (no answer in 600 s)"
    if target.exists():
        return f"{pic['file']}: made in {time.time() - start:.0f} s"
    return f"{pic['file']}: FAILED (exit {r.returncode})\n{r.stdout[-600:]}\n{r.stderr[-600:]}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, help="folder for the pictures (keep it out of git until they are checked)")
    ap.add_argument("--only", action="append", help="make only this file (may be given more than once)")
    ap.add_argument("--jobs", type=int, default=2, help="pictures made at the same time")
    ap.add_argument("--prompts", default=str(HERE / "prompts.json"),
                    help="prompts file (e.g. ../gptimg_hard/prompts.json)")
    a = ap.parse_args()
    spec = json.loads(Path(a.prompts).read_text(encoding="utf-8"))
    pics = [p for p in spec["pictures"] if not a.only or p["file"] in a.only]
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cx = codex_exe()
    print(f"{len(pics)} pictures, codex: {cx}", flush=True)
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        for line in pool.map(lambda p: make(cx, out, p, spec["prefix"]), pics):
            print(line, flush=True)


if __name__ == "__main__":
    main()
