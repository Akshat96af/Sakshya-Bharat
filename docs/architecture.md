# Architecture

Sakshya-Trail runs on one computer: a Python engine, a small local web server and a browser page. Case files do not
leave the computer. All code is under `code/`.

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
    TRAIL --> CLAIMS
    REVIEW --> TRAIL
    CHECKS --> DRAFTS
    PIPE --- STORE
```

## Processing pipeline

`sakshya_trail/pipeline.py` takes a case folder from files to split without network access and records each step in
the process log. `run_folder` runs intake, sorting and reading, then `recompute`; `recompute` runs again after every
officer decision.

| Step | Module(s) | What it does |
|---|---|---|
| 1. Intake | `intake.py`, `archives.py`, `formats.py` | Copies each file into the case workspace, computes its SHA-256 and registers it as evidence (size, picture EXIF, picture fingerprint). Unpacks ZIP, 7Z, `.eml` and Outlook `.msg` files within safety limits. Refuses unsupported file types with a plain reason. A file whose bytes are already in the case is registered once (`DUPLICATE_FILE`). |
| 2. Sorting | `sort.py` | Decides each file's kind (statement, trail report, complaint, screenshot, other) from its case sub-folder or its structure, not its name. The officer can set the kind by hand. |
| 3. Reading | `read.py`, `anyfile.py`, `tables.py`, `pdfread.py`, `printout.py` | Reads bank statements (CSV, TSV, XLSX, XLS, ODS, text PDF, scanned PDF, Word, HTML, RTF, text and line-printer printouts), the CFCFRMS trail report and NCRP complaints by fixed rules. Maps columns to standard names, parses UPI, IMPS, NEFT, RTGS, ATM, AePS and POS narrations, and checks the balance chain. |
| 4. Screenshot reading | `ocr.py`, `ocr_worker.py`, `indic.py`, `vlm.py` | PaddleOCR (PP-OCRv5 mobile) runs in a separate worker process with Python networking blocked; Tesseract is the fallback; a Devanagari model reads pictures with Hindi text. Rules pick out UTR, amount, payer, payee, time and status, including Indian-language words and digits. When PaddleOCR misses or flags the UTR, amount or payer, an optional local vision model is asked; a value only it read is used only if the OCR text contains it. |
| 5. Officer review | `review.py` | Applies the officer's confirmations, corrections and rejections to the readings before the trail is built. The original readings are kept as read. |
| 6. Trail | `trail.py` | Builds one canonical transfer per payment by joining the trail report to statement rows on UTR and exact amount. Assigns each account its class and layer, proposes victims and their first payments, and flags gaps, loops, time gaps and report rows with no statement. |
| 7. Claims | `claims.py`, `authentic.py` | Treats each screenshot as a claim and checks it against the payments (`CLAIM_MISMATCH`, `CLAIM_NOT_FOUND`, `AMBIGUOUS_MATCH`, `UTR_CLAIMED_TWICE`). Looks for signs of editing (`PICTURE_EDIT_SIGNS`) and reused pictures by fingerprint (`PICTURE_REUSED`). A screenshot never adds a payment. |
| 8. Split | `split/engine.py` | Works out whose money is left in each account under both the MHA SOP sequence rule and the pro-rata rule, on every run. Victim money leaves first and the holder's own money last; money from unknown senders is kept apart; an account with no statement gets a ceiling ("up to") and a next-bank notice. Invariants are checked on every run (conservation, hold within balance, share within loss, shares within the amount frozen). |
| 9. Further checks | `holdcheck.py`, `crosscase.py`, `behaviour.py`, `act.py` | Compares the bank's own holds with the victim money (`REPORT_HOLD_DIFFERS`), finds accounts, UPI IDs or UTRs seen in another case on this computer (`ACCOUNT_IN_OTHER_CASE`), describes how money moved through each account as facts with their rows, and orders where to act first (largest hold, then latest arrival). None of these changes a money figure. |
| 10. Approval | `approve.py` | Records the officer's decisions: victim payments, each hold, and the rule recommended to the court. Hold amounts are the same under both rules. An approval goes stale when a later file or correction changes the hold amount, its kind, the payments into the account or whose money it is. |
| 11. Papers | `drafts/` | Drafts papers from approved, non-stale holds only: s.106 BNSS hold notices, next-bank notices, hold release requests, the seizure report to the Magistrate (or the s.107 BNSS application, depending on the case's legal basis) and the s.63 BSA evidence register with hashes. Exports each paper to Word (`drafts/word.py`). Gaps are marked for the officer to fill. |

## Data and storage

- **Data contracts:** `contracts.py` (CONTRACTS v2.4) defines every shared data shape (evidence, rows, transfers,
  checks, holds, papers) as Pydantic models. Money is stored as integer paise; times carry the +05:30 offset.
- **Per-case store:** one SQLite file per case, `code/data/runs/<case_id>.sqlite`, created on first open and not in
  git.
- **Process log:** `code/data/runs/<case_id>/process_log.jsonl`, append-only and hash-chained. The line count and last
  line hash are also kept in the case's SQLite file, so a cut or an edit is detected. The process report is built from
  this log only.
- **Cross-case index:** `code/data/runs/index.sqlite`, on this computer only.
- **Provenance:** every value keeps a source reference (file SHA-256, page, row or picture box), shown in the
  website's source viewer.
- **Caches:** OCR results are cached by file hash, engine and engine version in `code/data/runs/ocr_cache/`; the field
  rules run again on every reading. Second-reader answers are cached by file hash, model digest, prompt version and
  options.
- **Set-aside work:** each start of the website (unless started with `--keep`) and the Developer panel's Reset move
  case work to `code/data/runs/_earlier/<time>/`. Reset also moves the OCR cache and cases added on the website. The
  five most recent set-aside folders are kept; older ones are deleted.

## Web application

- `web/server.py`: a standard-library HTTP server bound to `127.0.0.1` (default port 8510, `--port` to change). It
  answers only requests addressed to `localhost` or `127.0.0.1`, accepts writes only from its own page, and handles
  one write at a time. Unless started with `--keep`, it reads every case once at start-up to fill the reading cache,
  builds the cross-case index, and opens every case as Not started.
- `web/auth.py`: officer sign-in. Passwords are kept only as salted PBKDF2-SHA256 hashes in `code/data/officers.json`;
  sessions are held in memory. Every action is recorded under the signed-in officer.
- `web/incoming.py`: "Open a new case" from a folder (or "Open from files") picked in the browser. Files are copied
  byte for byte, at most 500 files of up to 50 MB each.
- `web/check_place.py`: decides on which file, and on which step, each check is shown.
- `web/static/`: the interface in plain HTML, CSS and JavaScript. `i18n.js` and `lang/` hold the Hindi, Bengali,
  Marathi and Telugu texts over the English page. Values (names, amounts, UTRs, dates), the court report, the papers,
  the process log, check sentences and the source viewer are never translated.
- `app/`: view helpers shared with the website (case state, step status, report, trail graph). They were first
  written for an earlier Streamlit interface, which `run_demo.ps1` no longer starts.

## Offline and safety measures

- `offline.py` blocks every connection made through Python's socket module inside the OCR worker. It is not a
  firewall: native code opening its own sockets would not be stopped.
- The optional second reader calls only an Ollama server on a loopback address (`127.0.0.1`, `localhost` or `::1`);
  any other address is refused.
- Archives and emails are limited to 500 files, 200 MB unpacked, a 100x growth ratio per file over 1 MB (zip-bomb
  guard) and three levels of nesting. An entry whose path leaves the container is not taken; email attachments keep
  only their file name. See [features/archives-uploads.md](features/archives-uploads.md).
- Errors are shown as a plain diagnosis with an error number; the full report is saved in
  `code/data/runs/errors/<error number>.txt`.

## Design rules

1. The officer decides every match, hold and share; the software proposes and checks.
2. Checks flag; they never change a money figure.
3. A value the readers are unsure of is left unread or flagged, never guessed.
4. Originals are never edited; case copies are hashed again before sorting, reading and every split.
