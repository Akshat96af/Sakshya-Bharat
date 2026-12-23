# Sakshya-Trail

**Money-trail verification and evidence handling for UPI fraud investigations.**

Sakshya-Trail is an offline tool for a police Investigating Officer (IO). It takes the bank statements, the CFCFRMS
trail report, victim complaints and payment screenshots of a case, and produces a checked money trail, an exact hold
amount per account for every victim, and court-ready papers. Every figure links back to the file and row it came from.

Team DevSync, Graphic Era (Deemed to be University), Dehradun.
Surakshit Bharat Innovation Challenge 2026, theme: *AI-Powered Tools to Analyse Digital Evidence*.

[Presentation (PDF)](presentation/Sakshya-Trail-Final-Presentation.pdf) ·
[Project report](docs/REPORT.md) ·
[User guide](docs/user-guide.md) ·
[Architecture](docs/architecture.md)

> All data in this repository is synthetic. No real case, bank or personal data is included.

---

## The problem

In a UPI fraud case, CFCFRMS (the system behind the 1930 helpline) gives the police a layer-wise money-trail report.
The IO then has to:

1. match each hop of that trail against the bank statements by hand;
2. work out how much of **each victim's** money is still in **each** account, when many victims' money is mixed in the
   same mule accounts;
3. issue hold notices for an exact amount, because courts quash blanket freezes; and
4. keep a SHA-256 hash of every file for the certificate under Section 63 of the Bharatiya Sakshya Adhiniyam (BSA).

This is spreadsheet work done under time pressure. One wrong figure can freeze an innocent person's money or leave a
victim's money unprotected.

## What Sakshya-Trail does

| Stage | What happens |
|---|---|
| **Intake** | Each file is copied into the case and hashed (SHA-256). Originals are never edited, and hashes are re-checked before every step. ZIP, 7Z and email files are unpacked. |
| **Reading** | Statements (CSV, Excel, text and scanned PDF, Word, HTML, line-printer printouts), trail reports and complaints are read by fixed rules. Screenshots are read by OCR on the same PC, in English and Indian languages. |
| **Verification** | Every screenshot is treated as a *claim* and checked against the bank's own rows. Edited, reused or duplicate pictures and UTRs are flagged. |
| **Money trail** | The trail report is checked row by row against the statements (UTR and exact amount). Gaps, mismatches, loops and cash-outs are flagged. |
| **Split** | Held money is divided among victims under both MHA SOP rules (sequence and pro rata), with the working shown line by line. |
| **Officer review** | The officer confirms, corrects or rejects every reading and approves every hold. For a bank statement with no complaint, the officer names the victim's payment from a search and a short list of likely payments. Every action is logged under the signed-in officer. |
| **Papers** | Hold notices (s.106 BNSS), next-bank notices, the seizure report to the Magistrate, the s.107 application, the s.63 BSA evidence register and a process report, all downloadable as Word documents. |

### Design principles

- **The officer decides, not the software.** No AI model decides a match, a hold or a share. Checks only flag; none
  changes a money figure.
- **Every number has a source.** Each value keeps a link to its file, page, row or picture region, and to the file's
  SHA-256.
- **Offline by design.** Everything runs on one computer. The OCR worker runs with the network blocked, and the optional
  local AI model is called only on the computer's own address.
- **Unsure means flagged, never guessed.** A value the readers are not sure of is left for the officer.

## How it works

```mermaid
flowchart LR
    A[Case files] --> B[Intake<br/>copy + SHA-256]
    B --> C[Sort by content]
    C --> D[Read<br/>rules + OCR]
    D --> E[Officer checks readings]
    E --> F[Rebuild trail<br/>match each hop]
    F --> G[Split<br/>sequence + pro rata]
    G --> H[Officer approves holds]
    H --> I[Papers + evidence register]
    D -. screenshots as claims .-> F
```

The officer works through six steps on the website: Files, Readings, Money trail, Approve, Report and Recommendation.
[docs/architecture.md](docs/architecture.md) describes the modules and data flow.

## Quick start (Windows 10/11)

**Requirements:** Python 3.12. `setup.ps1` also checks for Tesseract OCR (with Hindi) and, optionally, Graphviz and
Ollama, and prints the `winget` command for anything missing. Internet is needed once, for the first setup.

Open PowerShell in the repository folder and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

This creates `.venv`, installs the pinned packages, downloads the OCR models into `models/ocr` and ends with a
PASS/FAIL table. Then start the demo:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_demo.ps1
```

It runs the test suite and an OCR self-test, then opens the officer website at **http://localhost:8510** (reachable
only from this computer). Sign in with either of the two synthetic demo officers listed on the sign-in page (password
`trail-demo-2026`).

Options:

- `setup.ps1 -WithExtras`: also install reportlab, used only to rebuild the synthetic PDF cases.
- `setup.ps1 -SkipModel`: skip the optional local AI model.
- `run_demo.ps1 -NoApp`: run the checks without starting the website.

Full details are in [docs/setup.md](docs/setup.md).

## Sample cases

| Case | What it shows |
|---|---|
| `1_simple` | One fraud in every file format, including an SMS in Hindi digits |
| `2_mistakes_in_xl` | The same fraud as each bank formats its files, with spreadsheet mistakes |
| `3_distorted_image` | Blurred, skewed and photographed screenshots, and an unreadable picture |
| `4_messy_files` | Duplicates, a locked PDF, resent statements and unrelated files |
| `5_holds_and_links` | Bank holds that differ from the victim money, a shared account, a reused and an edited receipt |
| `6_deep_layers` | Four mule layers, a loop, a refund, AePS and POS exits (added with *Open a new case*) |
| `7_printout_mule` | A 17-page line-printer bank statement (added with *Open a new case*) |

Cases 1 to 5 are in `code/data/cases/`, and cases 6 and 7 in `code/data/incoming/`. Each has a hand-made truth file
in `code/data/truth/`. More datasets, including the two worked illustrations from the MHA SOP, are in
`code/data/extra_reference/`.

## Testing and evaluation

The suite has 1,245 automated tests. From the `code` folder:

```powershell
..\.venv\Scripts\python.exe -m pytest -q                         # full test suite
..\.venv\Scripts\python.exe -m sakshya_trail.score --reference   # scoreboard against the truth files
..\.venv\Scripts\python.exe -m sakshya_trail.split               # split engine self-checks (SOP illustrations)
```

Measured results for reading, verification and the split are in [docs/evaluation.md](docs/evaluation.md).

## Repository layout

```
code/
  sakshya_trail/   engine: intake, sorting, reading, OCR, claims, trail, split, checks, approvals, papers
  web/             officer website (Python HTTP server + HTML/CSS/JS), sign-in, case intake
  app/             view helpers used by the website (case state, report, trail graph)
  data/            synthetic cases, truth files, OCR test sets, evaluation scripts
  tests/           pytest suite
docs/              architecture, setup, user guide, evaluation, feature pages, project report
presentation/      final presentation (PPTX and PDF)
setup.ps1          one-time setup with a PASS/FAIL table
run_demo.ps1       runs every check, then opens the website
requirements*.txt  pinned dependencies; constraints.txt freezes every sub-dependency
```

## Documentation

- [Architecture](docs/architecture.md): modules, data flow and data contracts
- [Setup](docs/setup.md): installation, options and troubleshooting
- [User guide](docs/user-guide.md): the officer's six steps on the website
- [Evaluation](docs/evaluation.md): test cases and measured results
- [Features](docs/features/README.md): one page per feature, with its tests and measured results
- [Project report](docs/REPORT.md), also as a [Word document](docs/Sakshya-Trail_Project_Report.docx)
- [Presentation](presentation/Sakshya-Trail-Final-Presentation.pdf), also as [PowerPoint](presentation/Sakshya-Trail-Final-Presentation.pptx)

## Scope

- Built and tested on synthetic data. New bank statement layouts are added as reader rules.
- Values the screenshot readers cannot read with confidence are left for the officer to type in.
- The signs-of-editing check gives reasons to look closer, not a verdict.
- Legal wording in the papers is drafted for the officer to check and sign; it is not legal advice.
- Runs on Windows.

Not covered: first-hour freezing, bank response times, identifying the fraudster, and any guilt or "mule" score.

## Team

Team DevSync, Graphic Era (Deemed to be University), Dehradun:

- Mohd Uvais Ahmed (team leader)
- Akshat Joshi
- Kartikey Vashisht
- Rasesh Uniyal

## Credits

Third-party software and models:

- [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) (PP-OCRv5 mobile models) and PaddlePaddle: screenshot OCR
- [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) (English and Hindi): fallback OCR
- [Ollama](https://ollama.com) with the Qwen3-VL 2B vision model: optional local second reader for screenshots
- pdfplumber, openpyxl, xlrd, python-docx, Pillow, pillow-heif, NetworkX, Pydantic, py7zr, extract-msg,
  BeautifulSoup and the other libraries pinned in `requirements.txt`
- [Noto Sans](https://fonts.google.com/noto) font (SIL Open Font License)
- Some synthetic OCR test pictures were generated with GPT image generation; the prompts are in `code/data/ocr/`

Legal and procedural references: the MHA Standard Operating Procedure for the release of frozen money (Annexure V
illustrations), BNSS sections 106 and 107, and BSA section 63.

## License

[MIT](LICENSE)
