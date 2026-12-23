# Architecture

Sakshya-Trail is a single-computer application: a Python engine, a small local web server and a browser page. Nothing
leaves the computer. This page describes how a case moves through the system and where each part lives in `code/`.

## Overview

```mermaid
flowchart TB
    subgraph Browser["Officer's browser (localhost only)"]
        UI[web/static: HTML, CSS, JS<br/>5 interface languages]
    end
    subgraph Server["web/server.py (JSON API)"]
        AUTH[auth.py<br/>sign-in, salted hashes]
        INC[incoming.py<br/>open a new case]
        VIEW[check_place.py + app/*<br/>what each step shows]
    end
    subgraph Engine["sakshya_trail (engine)"]
        PIPE[pipeline.py]
        INTAKE[intake.py + archives.py<br/>copy, SHA-256, unpack]
        SORT[sort.py + formats.py]
        READ[read.py, anyfile.py, tables.py,<br/>pdfread.py, printout.py]
        OCR[ocr.py + ocr_worker.py<br/>PaddleOCR, Tesseract, Hindi pass]
        VLM[vlm.py<br/>optional local second reader]
        CLAIMS[claims.py + authentic.py<br/>screenshots as claims]
        TRAIL[trail.py]
        SPLIT[split/engine.py<br/>sequence + pro-rata]
        CHECKS[holdcheck.py, crosscase.py,<br/>behaviour.py, act.py]
        REVIEW[review.py + approve.py]
        DRAFTS[drafts/<br/>papers, Word export]
        STORE[(store.py: SQLite per case<br/>log.py: hash-chained log)]
    end
    UI <--> Server
    Server --> PIPE
    PIPE --> INTAKE --> SORT --> READ --> TRAIL --> SPLIT --> CHECKS
    READ --> OCR
    OCR -.-> VLM
    OCR --> CLAIMS --> TRAIL
    REVIEW --> TRAIL
    CHECKS --> DRAFTS
    PIPE --- STORE
```

## Processing pipeline

`sakshya_trail/pipeline.py` runs a case folder from files to split, offline, recording every step in the process log.

| Step | Module(s) | What it does |
|---|---|---|
| 1. Intake | `intake.py`, `archives.py`, `formats.py` | Copies each file into the case workspace, computes SHA-256, registers it as evidence (size, picture EXIF). Unpacks ZIP, 7Z, `.eml` and Outlook `.msg` files with safety limits. Refuses unsupported files with a plain reason. Same file twice is registered once. |
| 2. Sorting | `sort.py` | Decides each file's kind (statement, trail report, complaint, screenshot, other), by its folder or its structure, not its name. |
| 3. Reading | `read.py`, `anyfile.py`, `tables.py`, `pdfread.py`, `printout.py` | Reads bank statements (CSV, TSV, XLSX, XLS, ODS, text PDF, scanned PDF, Word, HTML, RTF, text and line-printer printouts), the CFCFRMS trail report and NCRP complaints, by fixed rules. Maps columns to standard names, parses UPI/IMPS/NEFT/RTGS/ATM/AePS/POS narrations, checks the balance chain. |
| 4. Screenshot reading | `ocr.py`, `ocr_worker.py`, `indic.py`, `vlm.py` | PaddleOCR (PP-OCRv5 mobile) in its own process with the network blocked, Tesseract as fallback, a Hindi (Devanagari) pass, rules that pick out UTR, amount, payer, payee, time and status, and Indian-language words and digits. An optional local vision model is asked only for values OCR missed, and its value is used only if the OCR text contains it. |
| 5. Claims | `claims.py`, `authentic.py` | Treats each screenshot as a claim and checks it against the bank rows (`CLAIM_MISMATCH`, `CLAIM_NOT_FOUND`, `AMBIGUOUS_MATCH`, `UTR_CLAIMED_TWICE`). Looks for signs of editing (`PICTURE_EDIT_SIGNS`) and reused pictures by fingerprint (`PICTURE_REUSED`). A screenshot never adds a payment. |
| 6. Officer review | `review.py` | The officer confirms, corrects or rejects each reading before the trail uses it. |
| 7. Trail | `trail.py` | Builds one canonical transfer per payment, joining the trail report to statement rows by UTR and exact amount; assigns each account its class and layer; proposes victims and their first payments; flags gaps, loops, time gaps and rows with no statement. |
| 8. Split | `split/engine.py` | Works out whose money is left in each account under the MHA SOP sequence rule and pro-rata rule, both every time. Victim money leaves first, the holder's own money last; money from unknown senders is kept apart; an account with no statement gets a ceiling ("up to") and a next-bank notice. Invariants are checked on every run (conservation, hold within balance, share within loss). |
| 9. Further checks | `holdcheck.py`, `crosscase.py`, `behaviour.py`, `act.py` | Compares the bank's own holds with the victim money (`REPORT_HOLD_DIFFERS`), finds accounts, UPI IDs or UTRs seen in another case on this computer (`ACCOUNT_IN_OTHER_CASE`), describes how money moved through each account as facts with their rows, and orders where to act first. None of these changes a money figure. |
| 10. Approval | `approve.py` | Records the officer's approvals: victim payments, the SOP rule and each hold. An approval goes stale if a file changes. |
| 11. Papers | `drafts/` | Drafts papers from approved holds only: s.106 hold notices, next-bank notices, the seizure report to the Magistrate, the s.107 application, hold release requests, the s.63 BSA evidence register with hashes, and the process report. Exports to Word (`drafts/word.py`). Gaps are marked for the officer to fill. |

## Data and storage

- **Data contracts:** `contracts.py` defines every shared data shape (evidence, rows, transfers, checks, holds, papers)
  as Pydantic models. Money is stored as integer paise; times carry the +05:30 offset.
- **Per-case store:** one SQLite file per case in `code/data/runs/<case_id>.sqlite`, created on first open (not in git).
- **Process log:** `code/data/runs/<case_id>/process_log.jsonl`, append-only and hash-chained, so a cut or an edit is
  detected.
- **Provenance:** every value keeps a source reference (file SHA-256, page, row or picture box), shown in the website's
  source viewer.
- **Caches:** OCR results are cached by file hash, engine and rule version in `code/data/runs/ocr_cache/`. The website's
  Reset sets case work and this cache aside in `code/data/runs/_earlier/`, never deleting them.

## Web application

- `web/server.py`: a standard-library HTTP server bound to `127.0.0.1` (port 8510), serving `web/static/` and a JSON
  API. On start it reads every case once and builds the cross-case index.
- `web/auth.py`: officer sign-in; passwords are kept only as salted hashes in a local file; every action is recorded
  under the signed-in officer.
- `web/incoming.py`: "Open a new case" from a folder picked in the browser; files are copied byte for byte.
- `web/static/`: the interface in plain HTML, CSS and JavaScript; `i18n.js` and `lang/` hold the English, Hindi,
  Bengali, Marathi and Telugu texts. Values (names, amounts, UTRs, dates) and legal papers are never translated.
- `app/`: view helpers shared with the website (case state, step status, report, trail graph). They were first
  written for an earlier Streamlit interface, which is no longer started.

## Offline and safety measures

- `offline.py` blocks every network connection inside the OCR worker.
- The optional second reader talks only to Ollama on `127.0.0.1`.
- Uploads are limited in size, count and compression ratio (zip-bomb guard); paths inside archives are cut to file
  names.
- Errors are shown as a plain diagnosis with an error number; the full report is saved locally.

## Design rules

1. The officer decides every match, hold and share; the software proposes and checks.
2. Checks flag; they never change a money figure.
3. A value the readers are unsure of is left unread or flagged, never guessed.
4. Originals are never edited; hashes are re-checked before sorting, reading and every split.
