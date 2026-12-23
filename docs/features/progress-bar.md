# Loading bar with a percentage

Built 23 Dec 2026.

## What the officer sees

A long wait shows one card: the existing line ("Loading FIR 0307/2026…", "Reading the new files…", "Resetting every case…"), **one bar and its percent**. There is no other moving bar. A short wait (under 300 ms) shows only the waiting cursor.

- **Opening a case whose pictures are not read yet** (a case added with Open a new case, or a new PC): 7–30 s measured with an empty OCR cache.
- **Read new files** with pictures, **Set what it is** when a file becomes a screenshot, and **Type the statement**.
- **Developer Reset:** the bar plus "Reading case 2 of 5".
- **Add files** and **Open a new case:** the browser counts what it sends ("Sending file 3 of 13"), and the bar follows the bytes sent.
- **Start-up** prints "Getting the cases ready: 2 of 5" in the console (it runs before the website answers).
- "Still working…" appears under the bar when nothing has moved for 30 s, and names the second reader while that is running.

Every other wait was measured under 0.7 s and has no bar.

## How the percent is worked out

1. **The work (server).** Before reading, `read.run` lists the files it will read. Each file is weighted by its median seconds on the development PC: a picture not yet in the OCR cache counts 2.5, plus 9 on the first one if the OCR engine has not started; every other file counts 0.05; working out the trail and the split counts 0.3. A statement or complaint saved as a photo counts as a picture, because it goes through the same OCR. A file counts only once it is finished, so the work figure never goes back.
2. **Inside a file (page).** While a file is being read, the bar creeps towards the point that file will reach when it is finished. It moves fast at first and slower as it gets close, and covers at most 90% of the gap: `gap × 0.9 × (1 − e^(−t / file's median seconds))`. It never shows a file as finished before it is. The server sends `next` (where the file will take the bar) and `expect` (its median seconds) for this.
3. **Over the whole job (page).** The value shown follows `f(x) = x(1 + x)/2`. It starts at half the pace of a straight line and ends at one and a half times it.
   - *Why accelerating:* Harrison et al., *Rethinking the progress bar* (UIST 2007), compared nine curves with 22 people in 990 paired comparisons.
     - Only the two curves that speed up towards the end were seen as faster than a straight line.
     - Curves with pauses near the end were seen as slower.
     - A curve that starts fast and slows at the end was seen as no faster.
   - *Why not their exact curve:* their "Power" curve, (x + 0.03(1 − x))², shows 0% for the first seconds and looks stuck, so a gentler curve that still speeds up was used.
4. **Catching up.** When a file finishes sooner than its median, the shown number catches up within about a second (fast, then slower: `e^(−dt / 300 ms)`) instead of jumping.
5. **Rules kept.**
   - The bar never goes back and shows at most 99% while the work runs.
   - It shows 100% only when the work has ended, and stays at 100% for 250 ms so the end reads as done.
   - A failed job stops where it is and shows the error panel; it never jumps to 100%.

Progress is held in memory only. It is never written to the process log, the case store or any file, and it changes nothing that is read or computed. A test reads case 2 with and without the bar and gets the same money, checks and log entries.

## Where the code is

| Part | File |
|---|---|
| The work record: plan, begin, note, end, and a receiver per thread | `code/sakshya_trail/progress.py` |
| Hooks in the reading loop, `progress_plan`, OCR cache look-up without a read | `code/sakshya_trail/read.py`, `claims.py` (`cached_reading`, `worker_running`), `pdfread.py`, `pipeline.py` |
| Jobs in memory, with their own lock (never the server's `LOCK`) | `code/web/jobs.py` |
| `GET /api/case/<id>/progress?job=<token>`, `GET /api/progress`, the `X-Job` header, an error attached once, closed connections not reported, Reset's count, start-up console count | `code/web/server.py` |
| The meter, the creep, the curve, catch-up, polling every 500 ms | `code/web/static/progress.js` |
| The card, the bar, and the screen-reader updates at 25, 50 and 75%, at the end and on failure | `code/web/static/app.js`, `site.css`, `index.html` |
| New texts in Hindi, Bengali, Marathi and Telugu | `code/web/static/lang/*.json` |

## Measured (scratch copy of the website on this PC, empty OCR cache, second reader off)

| Run | What the bar showed |
|---|---|
| Before: case 5, first open | 0% for 8.4 s (the OCR engine starting), then 59, 71, 84, 98%, closed at 18.2 s |
| After: case 5, first open | 1, 2, 3 … 12% over the first 6 s, then on to 97%, closed at 9.8 s (that run's engine started in 6.6 s); this run was before the catch-up step, so it still jumped 12 → 47% when the first picture ended |
| After, with catch-up: case 3, first open | 1, 2, 3, 4, 6, 7, 9 … 69% in steps of 1–5 every 0.1 s, closed at 5.9 s |
| After, with catch-up and 100% at the end: case 2, first open | 1, 3, 7, 11 … 54%, then 100% held for 250 ms, closed at 3.6 s |

## Tests

From `code/`, with `PYTHONPATH=. PYTHONUTF8=1 SAKSHYA_VLM=off`:

```
..\.venv\Scripts\python.exe -m pytest -q tests/test_progress.py tests/test_pipeline_progress.py tests/test_web_progress.py tests/test_web.py tests/test_web_languages.py -k "not vlm and not second_reader"
node tests/js/test_progress_page.js
```

Last run: 46 passed, 1 skipped (Playwright not installed), 1 expected failure (one lock per case, below); node: 18 passed. The files these changes touch (`test_pipeline`, `test_claims`, `test_pdf_reading`, `test_any_format`, `test_printout`, `test_web_incoming*`): 197 passed, 1 skipped (reportlab).

## Limits

- **Weights are medians from one PC.** On a slower PC a picture takes longer than its weight. The bar then creeps to 90% of that file's gap and waits there, and "Still working…" shows after 30 s.
- **Unknown in advance:**
  - a scanned PDF's pages, which are found only while reading;
  - the Tesseract fallback;
  - the second reader (10–18 s a picture when it runs).
- **One lock for the whole site.** While one case is read, other requests wait. The progress routes are the exception: they never wait. One lock per case is not built; a test marks it as expected to fail.
- **The overlay's own texts** are in all four languages, as are "Still working…" and the counts.
