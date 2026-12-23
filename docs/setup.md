# Setup

Sakshya-Trail runs on one Windows 10 or 11 computer. The internet is needed only once, during the first setup, to
download Python packages and the OCR models. After that everything works offline.

## Requirements

| Component | Needed for | Notes |
|---|---|---|
| Python 3.12 | everything | `winget install -e --id Python.Python.3.12` |
| Tesseract OCR with Hindi | fallback OCR for scans and screenshots | `setup.ps1` prints the install command if missing |
| Graphviz (optional) | not used by the website, which draws the trail itself | checked by `setup.ps1` |
| Ollama (optional) | local second reader for screenshots | the app works without it; see below |

Hardware used for development and measurement: Intel Core i7-12650H, 32 GB RAM, NVIDIA RTX 3050 laptop GPU (4 GB).
The engine and OCR run on the CPU; no GPU is required.

## One-time setup

From PowerShell in the repository folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` runs eight steps and explains each one as it goes:

1. checks Python 3.12
2. creates the `.venv` folder
3. installs the pinned packages (`requirements.txt` with `constraints.txt`)
4. checks Tesseract OCR with Hindi
5. downloads the PaddleOCR models (detection, recognition and the Hindi recognition model) into `models/ocr` and tests
   them offline
6. checks Graphviz (optional)
7. checks Ollama and the local vision model (skipped with `-SkipModel`)
8. runs the data-contract self-checks

It ends with a PASS/FAIL table, is safe to run again, and never installs a program by itself: for anything missing it
prints the `winget` command to run.

Options:

- `-WithExtras` also installs `requirements-extras.txt` (PDF versions of the papers).
- `-SkipModel` skips the local vision model.

## Running

```powershell
powershell -ExecutionPolicy Bypass -File .\run_demo.ps1
```

`run_demo.ps1` runs the full test suite and the OCR self-test, then starts the officer website at
`http://localhost:8510` and opens the browser. Only this computer can reach it. Close the window to stop it.

Options:

- `-NoApp` runs the checks only.
- `-Fresh` moves earlier case work aside before the website opens.

To start the website without the checks:

```powershell
cd code
..\.venv\Scripts\python.exe -m web.server            # add --keep to keep each case's earlier work
```

Sign in with one of the synthetic demo officers listed on the sign-in page (password `trail-demo-2026`).

## Optional: local second reader

When OCR misses or doubts a value on a screenshot, a small vision model running on this computer can be asked for a
second reading. Its answer is used only if the OCR text contains it, and every value it supplies is tagged "AI" on
screen for the officer to compare with the picture.

1. Install Ollama: `winget install -e --id Ollama.Ollama`
2. Pull the model: `ollama pull qwen3-vl:2b`

Settings (environment variables): `SAKSHYA_VLM` sets the model name, or `off` to disable the second reader;
`SAKSHYA_OLLAMA` sets the server address (default `http://127.0.0.1:11434`).

## Other settings

| Variable | Default | Purpose |
|---|---|---|
| `SAKSHYA_CASES` | `code/data/cases` | folder the website lists cases from |
| `SAKSHYA_RUNS` | `code/data/runs` | per-case working data |
| `SAKSHYA_OCR_CACHE` | `code/data/runs/ocr_cache` | OCR result cache |
| `SAKSHYA_OCR_HINDI` | on | `off` disables the Hindi OCR pass |
| `SAKSHYA_OFFICERS` | `code/data/officers.json` | officer accounts for sign-in |

## Troubleshooting

- **"No .venv folder"**: run `setup.ps1` first.
- **OCR warning in `run_demo.ps1`**: PaddleOCR could not run; screenshots fall back to Tesseract or to the officer typing
  the values. Run `setup.ps1` again to repair the models.
- **A step fails**: `run_demo.ps1` saves the details in `local\last_error.txt`.
- **Pictures are slow to read the first time**: each picture is read once and then served from the cache.
