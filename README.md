# Sakshya-Trail

Money trail verification and evidence handling for UPI fraud investigations.

Team DevSync, Graphic Era (Deemed to be University), Dehradun. Surakshit Bharat Innovation Challenge, theme: AI-Powered Tools to Analyse Digital Evidence.

**Status:** working prototype. The engine, the officer app, screenshot OCR and synthetic sample cases are in this repo.

## Problem

In a UPI fraud case, CFCFRMS (the system behind the 1930 helpline) gives police a layer-wise money trail report. The investigating officer then has to match that trail against bank statements by hand, work out how much of each victim's money is in each account, and issue hold notices that state the exact amount (courts now quash blanket freezes). The files also need SHA-256 hashes for the Section 63 BSA certificate.

## User

The Investigating Officer (IO) at a cyber crime police station, working one FIR with a few victims and several mule accounts, on a single office computer.

## Approach

1. Intake: copy each file, hash it (SHA-256), log it.
2. Classify files by content: trail report, bank statement, complaint, screenshot.
3. Extract transactions: rule-based parsers for statements and trail reports, OCR for screenshots.
4. Rebuild the trail from statements and the trail report; match each hop to its debit and credit rows and flag mismatches.
5. Split held money among victims using the two MHA SOP rules (sequence and pro-rata).
6. Officer reviews and approves; the system drafts the hold notice and evidence register.

Every extracted value keeps a reference to its source file and row.

## Stack

- Python 3.12
- Streamlit for the officer app
- PaddleOCR (PP-OCRv5 mobile, CPU) for screenshots and scanned PDF pages
- Tesseract (English + Hindi) as the fallback OCR
- SQLite for case data
- pytest for tests

Runs locally and offline.

## Screenshot OCR

Payment screenshots, chat pictures and scanned PDF pages are read on this computer. PaddleOCR is tried first; if it is missing, fails to load, errors or takes too long, Tesseract reads the picture instead. If neither can, the officer gets a check asking them to type the payment in by hand. Each value records which engine read it.

The rules then pick out the UTR, amount, payer, payee and time. A screenshot is a claim, checked against the bank statements; it is never used as a payment by itself.

PaddleOCR models go in `models/ocr` (not in git), downloaded once by `setup.ps1`.

## Run it

In PowerShell, from the repo root:

```
powershell -ExecutionPolicy Bypass -File .\setup.ps1        one-time setup (.venv, packages, checks)
powershell -ExecutionPolicy Bypass -File .\run_demo.ps1     run the checks, then open the officer app
powershell -ExecutionPolicy Bypass -File .\run_round1.ps1   Round 1 demo (screenshots kept but not read)
```

The app opens at http://localhost:8503 and only this computer can reach it. `demo/index.html` is a static mock-up of case C01 that opens in any browser.

## Out of scope

First-hour freezing, bank response times, identifying the fraudster.

## Data

Synthetic sample cases only. No real case or bank data.

## Repo layout

```
code/sakshya_trail/   engine: intake, reading, OCR, trail, split, review, approve, drafts
code/app/             officer app (Streamlit)
code/data/            synthetic sample cases
code/tests/           tests
demo/                 static mock-up of the app on case C01
setup.ps1, run_demo.ps1, run_round1.ps1, requirements*.txt, constraints.txt
```
