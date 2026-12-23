# Setup

Sakshya-Trail runs on one Windows 10 or 11 computer. The internet is needed only during the first setup, to download
the Python packages, the OCR models and, if Ollama is installed, the local vision model. After that it works offline.

## Requirements

| Component | Needed for | Notes |
|---|---|---|
| Python 3.12 | everything | `winget install -e --id Python.Python.3.12` |
| Tesseract OCR with Hindi | scanned pages, and screenshots when PaddleOCR cannot run | `setup.ps1` prints the install command if missing |
| Graphviz (optional) | not used by the website, which draws the trail in the browser | checked by `setup.ps1` |
| Ollama (optional) | local second reader for screenshots | the app works without it; see below |

`setup.ps1` reports FAIL for a missing Graphviz or Ollama even though the website runs without them.

Hardware used for development and measurement: Intel Core i7-12650H, 32 GB RAM, NVIDIA RTX 3050 laptop GPU (4 GB).
The engine and OCR run on the CPU; no GPU is required.

## One-time setup

From PowerShell in the repository folder, run:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` runs eight steps and explains each one as it goes:

1. Checks for Python 3.12.
2. Creates the `.venv` folder.
3. Installs the pinned packages (`requirements.txt` with `constraints.txt`) and checks the installed versions.
4. Checks for Tesseract OCR with English and Hindi.
5. Downloads the PaddleOCR models (detection, recognition and the Hindi recognition model) into `models/ocr`, then
   reads a sample screenshot with the network blocked.
6. Checks for Graphviz.
7. Checks for Ollama and downloads the `qwen3-vl:2b` model (skipped with `-SkipModel`). If `OLLAMA_MODELS` is not set,
   Ollama has no models yet and a fixed `E:` drive exists, it sets `OLLAMA_MODELS` to `E:\ollama\models` for your
   user.
8. Runs the data-contract self-checks (`python -m sakshya_trail.contracts`).

It ends with a PASS/FAIL table and is safe to run again. It never installs a program itself: for anything missing it
prints the `winget` command to run.

Options:

- `-WithExtras` also installs `requirements-extras.txt` (ReportLab, used by the synthetic-data builders and some PDF
  reading tests; the papers do not need it).
- `-SkipModel` skips downloading the local vision model.

## Running

```powershell
powershell -ExecutionPolicy Bypass -File .\run_demo.ps1
```

`run_demo.ps1` runs the full test suite (`pytest -q`) and the screenshot OCR self-test, then starts the officer website
at `http://localhost:8510` and opens the browser. Only this computer can reach it. Close the window to stop it.

A failing OCR self-test is only a warning: screenshots are then read by Tesseract or typed in by the officer. A failing
test stops the script.

Options:

- `-NoApp` runs the checks only.
- `-Fresh` moves earlier case work to `local\runs-before-<time>` before the website opens. The OCR cache is kept.
- `-Case <id>` names the case for a smoke test (default `C01`). The smoke test is skipped until
  `code/sakshya_trail/smoke` exists.

To start the website without the checks, run:

```powershell
cd code
..\.venv\Scripts\python.exe -m web.server            # --keep keeps each case's earlier work; --port changes the port
```

By default the website reads every case once at start-up and opens each one as Not started; earlier work is moved to
`code/data/runs/_earlier/`.

Sign in with one of the synthetic demo officers from the **Demo account** list on the sign-in page (password
`trail-demo-2026`; see `code/data/officers.md`).

## Optional: local second reader

When PaddleOCR misses or flags the UTR, amount or payer on a screenshot (the payee, for a chat message), a small vision
model running on this computer through Ollama is asked for the same values. A value that only the model read is used
only if the OCR text contains it, and is tagged "AI" on screen for the officer to compare with the picture; a value
both readers agree on is tagged "OCR+AI". A model value not found in the OCR text is shown only as a suggestion. After
two failed calls in a row the second reader is not tried again until the next run.

1. Install Ollama: `winget install -e --id Ollama.Ollama`
2. Download the model (or run `setup.ps1` again): `ollama pull qwen3-vl:2b`

Settings (environment variables): `SAKSHYA_VLM` sets the model name, or `off` to disable the second reader;
`SAKSHYA_OLLAMA` sets the server address (default `http://127.0.0.1:11434`; only loopback addresses are accepted).

## Other settings

| Variable | Default | Purpose |
|---|---|---|
| `SAKSHYA_CASES` | `code/data/cases` | folder the website lists cases from |
| `SAKSHYA_RUNS` | `code/data/runs` | per-case working data and error reports |
| `SAKSHYA_OCR_CACHE` | `code/data/runs/ocr_cache` | OCR result cache |
| `SAKSHYA_OCR_HINDI` | on | `off` disables the Hindi OCR pass |
| `SAKSHYA_OFFICERS` | `code/data/officers.json` | officer accounts for sign-in |

## Troubleshooting

- **"No .venv folder"**: run `setup.ps1` first.
- **OCR warning in `run_demo.ps1`**: PaddleOCR could not run; screenshots fall back to Tesseract or to the officer
  typing the values. Run `setup.ps1` again to repair the models.
- **A step fails**: `run_demo.ps1` saves the details in `local\last_error.txt`.
- **Pictures are slow to read the first time**: each picture is read once and then served from the cache.
