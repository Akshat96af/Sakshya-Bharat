# Sakshya-Trail: project report

**Money-trail verification and evidence handling for UPI fraud investigations**

| | |
|---|---|
| Team | DevSync |
| Institution | Graphic Era (Deemed to be University), Dehradun |
| Event | Surakshit Bharat Innovation Challenge, grand finale, 22–23 December 2026 |
| Theme | AI-Powered Tools to Analyse Digital Evidence |
| Repository | https://github.com/Akshat96af/Sakshya-Bharat (MIT License) |

---

## Abstract

When many victims of a Unified Payments Interface (UPI) fraud lose money into the same chain of mule accounts
(accounts used to pass stolen money on), the Investigating Officer (IO) has to work out, account by account, how much
of each victim's money is still there before asking banks to hold it. High Courts have set aside holds on whole
accounts and expect a hold limited to the traced amount, reported to a Magistrate. Today this is done by hand in
spreadsheets, from the money-trail report of the Citizen Financial Cyber Fraud Reporting and Management System
(CFCFRMS) (the trail report), bank statements in many formats, complaints and payment screenshots.

Sakshya-Trail is an offline tool that runs entirely on a single computer at the police station, with no internet
connection and no case data sent outside. It takes these files in as evidence, hashes them, reads
them, rebuilds and checks the money trail, and divides the held money among victims under both rules of the Ministry
of Home Affairs (MHA) Standard Operating Procedure. It then drafts the hold notices, the report to the Magistrate and
the evidence register for the certificate under Section 63 of the Bharatiya Sakshya Adhiniyam (BSA). AI is used only
for reading and for warnings: optical character recognition (OCR) of payment screenshots in English and Indian
languages, an optional local vision model as a second reader, and checks for edited or reused pictures. No AI
component decides a match, a hold or a share. The officer confirms every reading and approves every hold, and every
figure links back to the file, page and row it came from.

Tested on twelve synthetic cases with hand-made answer keys, the tool recognised every file, found all but one money
transfer without inventing any, reproduced both worked examples of the MHA SOP to the rupee, flagged every problem
planted in the test data, and got the hold amount right for all but one account under each rule. That one account's
statement is split across two spreadsheet sheets; the tool flags it for the officer to type in, and the hold then
follows.

---

## 1. Problem

### 1.1 Background

A victim of online financial fraud reports it on the 1930 helpline or the National Cybercrime Reporting Portal (NCRP).
The Citizen Financial Cyber Fraud Reporting and Management System (CFCFRMS) passes the complaint to the banks, which
trace the money and mark holds. The police receive the trail report, layer by layer: which account received the
victim's money, where it went next, and what was put on hold.

The money usually passes quickly through several layers of mule accounts, is mixed with other victims' money and the
account holder's own money, and partly leaves as cash, Aadhaar-enabled Payment System (AePS) or card withdrawals.

### 1.2 What the officer has to do

1. **Verify the trail.** Match each hop of the trail report against the debit and credit rows of the bank statements.
   These arrive as CSV, Excel, PDF (sometimes scanned or password-locked), printouts and email attachments, each bank
   with its own layout.
2. **Attribute the money.** Decide how much of each victim's money remains in each account when several victims'
   money is mixed. The MHA *Standard Operating Procedure on NCRP-CFCFRMS* (2 January 2026) gives two methods, with
   worked illustrations in its Annexure V: a **sequence rule** (each debit is taken from the most recent victim credit
   first) and a **pro-rata rule** (each debit is shared among the victims in proportion to their money in the account).
3. **Issue exact holds.** Ask each bank to hold a stated amount under Section 106 of the Bharatiya Nagarik Suraksha
   Sanhita (BNSS) and report the seizure to the Magistrate. High Court rulings in 2026 have set aside holds on whole
   accounts and asked that holds be limited to the identified, disputed amount (references 7 and 8).
4. **Preserve the evidence.** Keep the files unaltered, with hash values, for the s.63 BSA certificate.

### 1.3 Why this matters

Done by hand, this work is slow and error-prone. A wrong figure either holds an innocent holder's money, which courts
then release, or leaves part of a victim's money unprotected. Screenshots sent by victims can be edited, resent or
claimed twice. The officer needs a result they can defend line by line.

### 1.4 User

An officer at a district cyber crime police station, working one FIR with a few victims and several mule accounts, on
the station's own computer, which may not have reliable internet and must keep case data on the premises.

---

## 2. Objectives

1. Take in every file of a case as evidence, with SHA-256 hashes and an unbroken log.
2. Read statements, trail reports, complaints and screenshots in the formats banks and victims actually send.
3. Rebuild the money trail and check every hop against the bank's own rows.
4. Compute each victim's money in each account under both SOP rules, with the working shown.
5. Keep the officer in control: every reading confirmed, every hold approved, every figure traceable.
6. Draft the papers the officer must file.
7. Run fully offline on an ordinary computer.

Out of scope: the first-hour hold placed through CFCFRMS, bank response times, identifying the fraudster, and any guilt
or "mule" score.

---

## 3. Solution overview

Sakshya-Trail is a Python engine with a local website. The officer signs in, opens a case and works through six steps:
**Files → Readings → Money trail → Approve → Report → Recommendation.** The engine's processing behind those steps:

```mermaid
flowchart LR
    A[Case files] --> B[Intake: copy + SHA-256]
    B --> C[Sort by content]
    C --> D[Read: rules + OCR]
    D --> E[Officer checks readings]
    E --> F[Rebuild and check trail]
    F --> G[Split: sequence + pro-rata]
    G --> H[Officer approves holds]
    H --> I[Papers + evidence register]
```

*Figure 1. The engine's processing, from case files to papers.*

### Design principles

- **The officer decides.** The software proposes and checks. It never decides a match, a hold or a share.
- **Checks only flag.** No check changes a money figure.
- **Every number has a source.** Each value keeps its file's SHA-256 and its page, row or picture region, which opens
  in a source viewer.
- **Unsure means unread.** A value the readers are not sure of is left for the officer, never guessed.
- **Offline.** Case data does not leave the computer.

---

## 4. System design

Figure 2 shows how the parts fit together: the officer's website, the local web server, and the engine with its
processing steps, from intake to papers.

![Figure 2. Sakshya-Trail architecture: the officer's website, the local web server and the engine.](architecture.svg)

### 4.1 Intake and integrity

Each file is copied into the case workspace and hashed with SHA-256. The original is never edited. Picture metadata
(EXIF) is kept. ZIP, 7Z, `.eml` and Outlook `.msg` files are unpacked with limits on total size, file count and
compression ratio. Unsupported files such as videos are refused with a reason. Hashes are checked again before
sorting, reading and every recompute of the split. A changed copy raises `HASH_CHANGED` and makes the results
provisional; adding the original again restores the copy. The process log is append-only and hash-chained, so a
removed or edited entry is detected.

### 4.2 Reading by rules

Files are sorted by content, not by name. Statements are read from CSV, TSV, Excel (XLSX, XLS), OpenDocument, text and
scanned PDF, Word, HTML, RTF, plain text and line-printer printouts. Columns are mapped to standard names. Narrations
are parsed for UPI, IMPS, NEFT, RTGS, ATM, AePS, POS and cheque. Reversals and failed rows are kept but never counted
as money, and the running balance is checked row by row. The trail report and NCRP complaints are read the same way.
Rules were chosen over a language model here because every value must be reproducible and traceable to its row.

### 4.3 AI components

| Component | Method | Safeguard |
|---|---|---|
| Screenshot OCR | PaddleOCR PP-OCRv5 mobile models on the CPU, in a separate process with the network blocked; Tesseract as fallback | Time limits and crash isolation; a value the rules cannot confirm is left unread |
| Indian languages | A Devanagari recognition pass for Hindi and Marathi pictures; rules for Hindi, Marathi, Bengali and Telugu payment words, month names and native digits | A balance is never taken as the amount |
| Second reader (optional) | A small vision model (Qwen3-VL 2B) through Ollama on the same computer, asked only when OCR missed or flagged the UTR, amount or payer | Its value is used only if the OCR text contains it; marked "AI" for the officer to compare |
| Signs of editing | Metadata, C2PA "made by AI" labels, consistency checks and pixel checks around the amount and UTR | Raises a warning with reasons, never a verdict |
| Reused pictures | A perceptual fingerprint (difference hash) computed at intake, combined with the values read | Flags a resent or edited copy of another receipt |

### 4.4 Screenshots as claims

A screenshot is evidence of what a victim says happened, not of what the bank did. Each screenshot is checked against
the bank's rows and never creates a payment. The checks raised are: amount differs for the same UTR
(`CLAIM_MISMATCH`), UTR in no statement (`CLAIM_NOT_FOUND`), several close matches (`AMBIGUOUS_MATCH`) and one UTR
claimed for different payers or amounts (`UTR_CLAIMED_TWICE`).

### 4.5 Money trail

The trail report is the backbone. Each hop is joined to statement rows by UTR and exact amount; cash-outs, which have
no UTR, by account, kind and amount within 24 hours. Each account gets a class (victim, mule, genuine, wallet or
gateway, intermediary, merchant end use, cash-out point) and a layer. Loops and missing layers are handled. Checks flag
amount or account differences, time gaps, near-miss UTRs, rows not in the report, and report rows with no statement.
The victims and their first payments are proposed for the officer to confirm.

### 4.6 Split engine

For each account the engine computes, under both SOP rules on every run, how much of each victim's money remains.
Victim money is treated as leaving first and the holder's own money last; money from unknown senders is kept apart.
An account with no statement gets a ceiling ("up to") and a notice asking the next bank for its statement. Invariants
are checked on every run: money is conserved, a hold never exceeds the balance, a share never exceeds the loss, and
shares never exceed what is held. The working is shown line by line with the rows behind it. Both worked
illustrations in Annexure V of the SOP are reproduced exactly as published.

### 4.7 Further checks

- **Bank hold check:** compares the holds in the trail report with the victim money the split leaves in each account
  and drafts a release request for any excess.
- **Cross-case links:** an account, UPI ID or UTR also seen in another case on this computer is shown with that case's
  FIR.
- **Account behaviour:** facts about how money moved through each account (pass-through or ordinary use), with their
  rows, for and against the holder. A pattern line summarises them, but there is no score and no guilt label.

### 4.8 Officer review and papers

The officer confirms, corrects or rejects each reading with a reason, confirms the victim payments and approves each
hold. The hold amount is the same under both rules, so approval needs no choice of rule. An approval goes stale if the
hold it approved changes, for example after a file or a reading changes. Papers are drafted only from approved holds:
s.106 BNSS hold notices and the seizure report to the Magistrate (or, when the case is set up as an s.107 BNSS
attachment, an s.107 application to the Magistrate in their place), next-bank notices, hold release requests and the
s.63 BSA Part A evidence register with hashes. Each paper can be downloaded as a Word document for the officer to check and sign. A process
report, built from the log, is downloaded as an HTML page. In the last step the officer may recommend one of the two
rules to the court for sharing the held money among victims; the court decides.

### 4.9 Officer website

A local website on `127.0.0.1` with officer sign-in (salted PBKDF2 password hashes), a "Your cases" page, the six steps, a
source viewer, a trail drawing that can be saved as SVG, the process log, and plain error messages with an error
number. Long jobs show a progress bar that only moves forward. For a case with a statement but no complaint or trail
report, a "Who is the victim?" panel lists payments worth checking first and lets the officer name the victim's
payment; the trail and holds then follow it. The interface is available in English, Hindi, Bengali, Marathi and Telugu. Values and legal papers are never
translated.

---

## 5. Implementation

| Aspect | Choice |
|---|---|
| Language | Python 3.12 |
| Data contracts | Pydantic models; money in integer paise; times with the +05:30 offset |
| Storage | One SQLite file per case; append-only JSON-lines process log |
| Web | Python standard-library HTTP server; plain HTML, CSS and JavaScript |
| OCR | PaddleOCR (PP-OCRv5 mobile, CPU), Tesseract (English and Hindi) |
| Local model | Ollama with Qwen3-VL 2B (optional) |
| Documents | pdfplumber, openpyxl, xlrd, python-docx, BeautifulSoup, striprtf, extract-msg, py7zr, pillow-heif |
| Tests | pytest |
| Setup | `setup.ps1` (eight checked steps, pinned versions) and `run_demo.ps1` (tests, then the website) |

The source is organised as an engine package (`code/sakshya_trail`), the website (`code/web`), the
helpers the website uses to word each step (`code/app`), data (`code/data`) and tests (`code/tests`).

---

## 6. Data

All data is synthetic. No real case, bank or personal data was used.

- **Seven demo cases** covering a clean case, spreadsheet mistakes, distorted pictures, messy files, bank holds with
  shared accounts and reused receipts, four layers of mule accounts with a loop and a refund, and a 17-page
  line-printer statement.
- **Reference datasets**, including the two worked illustrations from Annexure V of the MHA SOP.
- **OCR test sets** of generated screenshots (development, held-out and tampered sets) and realistic pictures made
  with an image-generation model, with their prompts recorded.
- **Truth files** for every case, used only by the scorer.

---

## 7. Testing and evaluation

### 7.1 Method

Each case has a hand-made answer key. The scorer (`python -m sakshya_trail.score --reference`, run from the `code`
folder) runs every case offline from its folder and compares the output with the key. The only stand-in for the
officer is the confirmation of the victim payments the tool proposes. Holds and shares count as right within Rs 1. The
run below was on the final build, on an Intel Core i7-12650H laptop, CPU only, without the optional second reader and
without the Hindi OCR model; the Hindi figures in section 7.4 come from a separate run with that model.

### 7.2 Results on twelve cases

The twelve cases are demo cases 1 to 5 and the seven reference datasets, including the two SOP illustrations. Demo
cases 6 and 7 are checked by their own automated tests. Each result is given as the number correct out of the total,
with what it means.

| Measure | Result | What it means |
|---|---|---|
| File kinds identified | 111 of 111 | Every file was recognised correctly as a statement, trail report, complaint, screenshot or other file. |
| Transfers reported that are real (precision) | 64 of 64 | Every money transfer the tool reported was a real one; it invented none. |
| Real transfers found (recall) | 64 of 65 | The one open transfer is in the two-sheet statement, which the officer types in (section 7.4). |
| Account role and layer | 75 of 76 | All but one account got the right role (victim, mule, cash-out point and so on) and the right place in the chain; that account is in the two-sheet statement. |
| Victim payments proposed | 28 of 28 | The tool found every victim's payment and put it to the officer to confirm. |
| Hold amounts, under each SOP rule | 41 of 42 | The amount to hold was right to within Rs 1 for all but one account, under both rules. |
| Victim shares, under each SOP rule | 26 of 28 | Each victim's share of the held money was right except for two, and both come from the same two-sheet statement. |
| Next-bank notices, under each SOP rule | 9 of 9 | Every "up to" amount asked of the next bank was right to within Rs 1. |
| Where to act first, under each SOP rule | 12 of 12 | In every case the accounts were put in the right order for the officer to act on. |
| SOP worked examples reproduced | 2 of 2 | Both worked illustrations in Annexure V of the MHA SOP gave exactly the published figures. |
| Planted problems caught | 21 of 21 | Every problem deliberately planted in the test cases was flagged. |
| Decoys left alone | 4 of 4 | None of the decoys, made to look like problems, raised a false alarm. |
| Screenshot values read | 153 of 185 (83%) | The UTR, amount, payer, payee and time read from screenshots. The rest were left blank for the officer, never guessed. |
| Values traced to their source | 314 of 314 | Every payment and check links back to the exact file it came from, confirmed by that file's SHA-256 hash. |
| Processing time | 5 to 7 seconds | All twelve cases together, from the case files to the split, on one laptop, with the screenshots already in the OCR cache. |

### 7.3 Feature checks

| Check | What it looks for | Result on synthetic sets |
|---|---|---|
| Bank hold check | A bank's hold that differs from the victim money in the account | All 3 such accounts flagged, with no false flags |
| One UTR claimed twice | The same payment reference claimed by different payers or for different amounts | Both planted cases flagged, with no false flags |
| Reused or edited receipt (unseen set) | A receipt that is a re-saved or edited copy of another | 97% of re-saved copies and 82% of edited copies caught; no false flags among 23,953 pairs of different receipts |
| Signs of editing (unseen set) | Traces of editing inside a picture | About 1 in 4 edited pictures flagged; 4 of 72 clean pictures also flagged for a closer look |
| Line-printer statement (case 7) | A 17-page bank statement printed on a line printer | Every row read; holds and shares exact under both rules |

### 7.4 How hard inputs are handled

1. **A statement split across two spreadsheet sheets** (account number on one sheet, rows on another) is flagged as
   an unknown layout for the officer to type in. Once typed in, the hold and both victims' shares follow. This one file
   accounts for the open money counts in the results.
2. **Screenshot payer fields**, often masked or split across two text boxes, are left for the officer instead of
   guessed; they are just over half of the values left unread.
3. **Heavily degraded pictures** (pixelated or deliberately unreadable) are flagged for the officer to type in.
4. **Hindi screenshots** are read by the Hindi OCR model that setup installs: 23 of the 25 values in case 1.

Every screenshot value that was read was right; the 32 not read were left blank for the officer. The signs-of-editing check
points the officer to pictures worth a closer look; checking each screenshot against the bank rows is the main
defence. The cases are synthetic and were built alongside the code; a supervised trial on closed real cases is the
next step.

### 7.5 Automated tests

The pytest suite has 1,245 tests covering the readers, the trail, the split engine, the checks, the papers and the
website. `run_demo.ps1` runs the whole suite before it starts the website.

---

## 8. Security, privacy and legal safeguards

- Runs on one computer. The OCR worker has the network blocked, and the optional model is reached only on a loopback
  address (`127.0.0.1`, `localhost` or `::1`).
- Original files are never edited, and hashes are checked again before each processing step.
- Every action is logged under the signed-in officer in a hash-chained log.
- Passwords are stored only as salted hashes.
- Uploads are limited against oversized files and zip bombs. A path that leads outside an archive is refused, and each
  file taken out is stored under its own file name.
- Papers are drafts: wording that needs a legal check is marked `[verify]`, and the officer signs.

---

## 9. Scope

- Built and tested on synthetic cases; new bank statement layouts are added as reader rules.
- Twelve synthetic cases with hand-made truth files; a blind held-out set on real, anonymised layouts is the next step.
- Runs on Windows 10 and 11.
- Legal wording follows the team's reading of the SOP and statutes and is drafted for review and signature by the officer.

---

## 10. Future work

- Bank format profiles: map an unknown layout once and reuse it (this also covers the two-sheet statement).
- Readers for more scripts (Tamil, Gujarati and others) and a pass for dark or very small pictures.
- A court bundle with an independent verification script for the hashes and figures.
- Reading in the background with progress shown, and fonts for Indian scripts bundled with the app.
- Evaluation on real, anonymised statement layouts with a police partner, and a blind held-out case set.
- With the rules kept as the reference and any change measured against them: a model for account behaviour, and fuzzy
  matching of the same account across complaints.

---

## 11. Conclusion

Sakshya-Trail turns the officer's most error-prone task, attributing mixed victim money across mule accounts and
stating an exact hold, into a checked, explained and traceable result on a standard police-station computer. It uses AI only
for reading and for warnings, keeps every decision with the officer, and shows the source of every figure. On
synthetic cases it reproduces the SOP's own worked examples and catches every planted problem. The next step is a
supervised trial on closed real cases with a police partner.

---

## References

1. Ministry of Home Affairs, *Standard Operating Procedure on NCRP-CFCFRMS*, 2 January 2026, Annexure V (Illustrations
   1 and 2).
2. *Bharatiya Nagarik Suraksha Sanhita*, 2023: Sections 106 and 107.
3. *Bharatiya Sakshya Adhiniyam*, 2023: Section 63 and its Schedule (certificate for electronic records).
4. PaddleOCR (PP-OCRv5), PaddlePaddle: https://github.com/PaddlePaddle/PaddleOCR
5. Tesseract OCR: https://github.com/tesseract-ocr/tesseract
6. Ollama: https://ollama.com; Qwen3-VL model family (Qwen team, Alibaba Cloud).
7. High Court of Judicature at Allahabad (Division Bench), *Ashish Rawat v. Union of India*, 8 April 2026,
   2026:AHC:78406-DB.
8. High Court of Rajasthan, *Shree Balaji Enterprises v. Reserve Bank of India*, 20 August 2026, 2026:RJ-JP:33344.

## Appendix A: Installation and operating instructions

**Requirements.** Windows 10 or 11, Python 3.12, and Tesseract OCR with English and Hindi data (`setup.ps1` prints
the install command if it is missing). Optional: Ollama, for the local second reader of screenshots, and Graphviz.
The website runs without both.

**Installation.**

1. Install the requirements above.
2. Download or clone https://github.com/Akshat96af/Sakshya-Bharat and open PowerShell in its folder.
3. Run the one-time setup: `powershell -ExecutionPolicy Bypass -File .\setup.ps1`. It creates the `.venv`, installs
   the pinned packages, downloads the OCR models (and the `qwen3-vl:2b` model if Ollama is installed), runs the
   self-checks and ends with a PASS/FAIL table. Internet is needed only for this step.
4. Start the tool: `powershell -ExecutionPolicy Bypass -File .\run_demo.ps1`. It runs the test suite, then opens the
   website at http://localhost:8510. Add `-NoApp` to run the checks only, or `-Fresh` to move old case runs aside
   first. If a step fails, the details are saved in `local\last_error.txt`.
5. Sign in with one of the synthetic demo officers listed on the sign-in page (password `trail-demo-2026`).
6. To stop the website, close its PowerShell window.

**Operating the website.** After signing in, **Your cases** lists every case. Open a case, or click **Open a new case** and drop its files, a folder or a ZIP. Each case is worked in six steps, listed down the side of the page; a **Now** band on each step says what to do next.

1. **Files**: every file with its kind and SHA-256. Add files, then click **Read new files**.
2. **Readings**: what was read from each file, beside the file. Confirm, correct or reject each screenshot reading; for a statement with no complaint, name the victim's payment from the search.
3. **Money trail**: the trail from each victim through every layer to cash-outs and holds. Click an account to follow only its money.
4. **Approve**: confirm the victims' payments, then approve or do not approve each hold, largest first.
5. **Report**: read the report for the court and the papers, then save them; papers download as Word documents.
6. **Recommendation** (optional): the split under both MHA SOP rules with the working; recommend one rule to the court.

**Tests and scoreboard.** From the `code` folder: `..\.venv\Scripts\python.exe -m pytest -q` runs the test suite,
and `..\.venv\Scripts\python.exe -m sakshya_trail.score --reference` prints the scoreboard against the truth files.

The full user guide is at https://github.com/Akshat96af/Sakshya-Bharat/blob/main/docs/user-guide.md.

## Appendix B: Terms and check codes used in this report

| Term or code | Meaning |
|---|---|
| UTR | Unique Transaction Reference: the bank's reference number for a payment |
| IMPS, NEFT, RTGS | interbank transfer systems: immediate, batch and large-value |
| POS | point of sale: a card payment at a shop |
| FIR | First Information Report: the police record that opens a case |
| NCRP | National Cybercrime Reporting Portal |
| C2PA | Coalition for Content Provenance and Authenticity: a standard for labels that record how a picture was made |
| SOP | the MHA Standard Operating Procedure on NCRP-CFCFRMS (reference 1) |
| `CLAIM_MISMATCH` | a screenshot's amount differs from the bank row with the same UTR |
| `CLAIM_NOT_FOUND` | a screenshot's UTR is in no statement |
| `AMBIGUOUS_MATCH` | several bank rows could match a screenshot |
| `UTR_CLAIMED_TWICE` | one UTR is claimed by different payers or for different amounts |
| `PICTURE_EDIT_SIGNS` | a picture shows signs of editing |
| `PICTURE_REUSED` | a picture is a copy or edited copy of another |
| `REPORT_HOLD_DIFFERS` | the bank's hold differs from the victim money in the account |
| `ACCOUNT_IN_OTHER_CASE` | an account, UPI ID or UTR also appears in another case |
| `UNKNOWN_LAYOUT` | a file's layout could not be read |
| `HASH_CHANGED` | a file's hash changed after intake |
