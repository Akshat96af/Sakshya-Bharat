"""Measure the screenshot OCR on this PC: first-run time, time per picture, memory, network use.

    .venv\\Scripts\\python.exe code\\data\\ocr\\ocr_bench.py            (from the project folder)

Batch: 20 pictures (the 7 mock-ups, the 12 dev pictures and the first C01_SCREENS picture), read twice:
  1. in this process with the network blocked (offline.block: every connection and name lookup fails and is listed):
     model load + first picture, then each picture's time, and the process's peak memory;
  2. through the app's path (the OCR worker process, which blocks the network itself; cache off): start + first
     picture, per picture, the worker's peak memory and what the engine tried to reach.
Writes the table to local/runs/ocr_bench.md (local/ is never pushed) and prints it.
"""

import os
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "code"))

def batch() -> list[Path]:
    pics = sorted((HERE / "samples").glob("*.jpg")) + sorted((HERE / "samples").glob("*.png"))
    pics += sorted(p for p in (HERE / "synth" / "dev").iterdir() if p.suffix in (".png", ".jpg"))
    pics += sorted((HERE.parent / "extra_reference" / "cases" / "C01_SCREENS" / "screenshots").iterdir())[:1]
    return pics[:20]


def peak_mb(pid: int | None = None) -> float:
    """Peak memory of a process; for the worker, of the Python under the venv's python.exe launcher (Windows
    starts the real interpreter as a child of the launcher)."""
    import psutil

    proc = psutil.Process(pid)
    procs = [proc] + [c for c in proc.children(recursive=True) if c.name().lower().startswith("python")]
    infos = [x.memory_info() for x in procs]
    return max(getattr(i, "peak_wset", i.rss) for i in infos) / 1024 / 1024


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    pics = batch()
    lines = [f"# OCR timing on this PC ({len(pics)} pictures)", ""]
    import platform

    import psutil

    lines.append(f"PC: {platform.processor() or platform.machine()}, {os.cpu_count()} logical CPUs, "
                 f"{psutil.virtual_memory().total / 1024 ** 3:.1f} GB RAM, Python {platform.python_version()}")

    # 1. in this process, network blocked
    from sakshya_trail import offline

    attempts = offline.block()
    from sakshya_trail import ocr

    lines.append(f"Engine: {ocr.paddle_label()}")
    t0 = time.perf_counter()
    first = ocr.read_image(pics[0], engines=("paddleocr",))
    first_s = time.perf_counter() - t0
    times, engines = [], {first.engine}
    for p in pics[1:]:
        t = time.perf_counter()
        rd = ocr.read_image(p, engines=("paddleocr",))
        times.append(time.perf_counter() - t)
        engines.add(rd.engine)
    lines += ["", "## 1. In one process, network blocked", "",
              "| measure | value |", "|---|---|",
              f"| model load + first picture | {first_s:.1f} s |",
              (f"| per picture after that ({len(times)}) | median {statistics.median(times):.2f} s, "
               f"min {min(times):.2f} s, max {max(times):.2f} s |"),
              f"| whole batch of {len(pics)} | {first_s + sum(times):.1f} s |",
              f"| peak memory of the process | {peak_mb():.0f} MB |",
              f"| network attempts (refused) | {len(attempts)} |",
              f"| engines that read | {', '.join(sorted(str(e) for e in engines))} |"]

    # 2. the app's path: worker process, no cache
    from sakshya_trail import claims
    from sakshya_trail.ocr_worker import OcrWorker

    w = OcrWorker(log_path=ROOT / "local" / "runs" / "ocr_bench_worker.log")
    (ROOT / "local" / "runs").mkdir(parents=True, exist_ok=True)
    claims.set_worker(w)
    t0 = time.perf_counter()
    w.read(pics[0])
    start_first = time.perf_counter() - t0
    wtimes = []
    for p in pics[1:]:
        t = time.perf_counter()
        w.read(p)
        wtimes.append(time.perf_counter() - t)
    worker_peak = peak_mb(w.pid())
    claims.set_worker(None)
    lines += ["", "## 2. The app's path (OCR worker process, cache off)", "",
              "| measure | value |", "|---|---|",
              f"| worker start + model load + first picture | {start_first:.1f} s |",
              (f"| per picture after that ({len(wtimes)}) | median {statistics.median(wtimes):.2f} s, "
               f"max {max(wtimes):.2f} s |"),
              f"| whole batch of {len(pics)} | {start_first + sum(wtimes):.1f} s |",
              f"| peak memory of the worker process | {worker_peak:.0f} MB |",
              (f"| network attempts in the worker (refused) | {len(w.network_attempts)}; worker said offline: "
               f"{w.offline} |"),
              "", "Pictures: " + ", ".join(p.name for p in pics)]
    out = "\n".join(lines)
    print(out)
    (ROOT / "local" / "runs" / "ocr_bench.md").write_text(out + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
