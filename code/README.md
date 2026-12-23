# code/

Everything runnable. Run commands from this folder with the project's virtual environment
(`..\.venv\Scripts\python.exe`).

```
sakshya_trail/      engine
  pipeline.py         a case folder from files to split, offline, every step logged
  intake.py           copy, SHA-256, evidence register; archives.py unpacks ZIP/7Z/email
  sort.py formats.py  file kind by content; accepted and refused file types
  read.py anyfile.py tables.py pdfread.py printout.py
                      statements, trail reports and complaints in every supported format
  ocr.py ocr_worker.py indic.py vlm.py
                      screenshot OCR (PaddleOCR, Tesseract, Hindi pass), optional local second reader
  claims.py authentic.py
                      screenshots as claims; signs of editing and reused pictures
  trail.py            money trail, account classes and layers, trail checks
  split/              split engine: sequence and pro-rata rules (python -m sakshya_trail.split)
  holdcheck.py crosscase.py behaviour.py act.py
                      bank hold check, cross-case links, account behaviour, where to act first
  review.py approve.py  officer corrections and approvals
  drafts/             papers (HTML and Word)
  contracts.py        shared data shapes (Pydantic)
  store.py log.py     per-case SQLite store; hash-chained process log
  score.py            scoreboard against the truth files
web/                officer website: server.py (JSON API), auth.py, incoming.py, static/
app/                view helpers shared with the website
data/
  cases/              demo cases 1 to 5
  incoming/           demo cases 6 and 7, opened from the website ("Open a new case")
  truth/              answer keys (used only by the scorer)
  extra_reference/    reference datasets and the MHA SOP illustrations, with their answer keys
  ocr/                OCR test sets and scorers
  officers.json       synthetic demo officers (salted password hashes)
tests/              pytest suite
```

Common commands:

```powershell
..\.venv\Scripts\python.exe -m web.server                      # website at http://localhost:8510
..\.venv\Scripts\python.exe -m pytest -q                       # tests
..\.venv\Scripts\python.exe -m sakshya_trail.score --reference   # scoreboard
..\.venv\Scripts\python.exe -m sakshya_trail.split             # split engine self-checks
```

Per-case working data is written to `data/runs/` (not in git).
