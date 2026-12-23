# Sakshya-Trail: project report

**Money-trail verification and evidence handling for UPI fraud investigations**

| | |
|---|---|
| Team | DevSync |
| Institution | Graphic Era (Deemed to be University), Dehradun |
| Event | Surakshit Bharat Innovation Challenge, grand finale, 22–23 December 2026 |
| Theme | AI-Powered Tools to Analyse Digital Evidence |
| Repository | `Akshat96af/Sakshya-Bharat` (MIT License) |

---

## Abstract

When many victims of a UPI fraud lose money into the same chain of mule accounts, the Investigating Officer (IO) has
to work out, account by account, how much of each victim's money is still there before asking banks to hold it.
Courts increasingly set aside holds on whole accounts and expect a hold limited to the traced amount, reported to a
Magistrate. Today this is done by hand in spreadsheets, from the CFCFRMS money-trail report (the trail report), bank
statements in many formats, complaints and payment screenshots.

Sakshya-Trail is an offline tool for one office computer. It takes these files in as evidence, hashes them, reads
them, rebuilds and checks the money trail, and divides the held money among victims under both rules of the Ministry
of Home Affairs (MHA) Standard Operating Procedure. It then drafts the hold notices, the report to the Magistrate and
the evidence register for the certificate under Section 63 of the Bharatiya Sakshya Adhiniyam (BSA). AI is used only
for reading and for warnings: optical character recognition (OCR) of payment screenshots in English and Indian
languages, an optional local vision model as a second reader, and checks for edited or reused pictures. No AI
component decides a match, a hold or a share. The officer confirms every reading and approves every hold, and every
figure links back to the file, page and row it came from.

On twelve synthetic test cases with hand-made answer keys, the tool identified 111/111 files, found 64 of 65 transfers
with no false ones, reproduced both worked illustrations of the MHA SOP to the rupee, caught 21/21 planted problems and
got 41 of 42 holds right under each rule. Its main measured gap is a bank statement split across two spreadsheet sheets,
which it flags but does not read.

---

## 1. Problem

### 1.1 Background

A victim of online financial fraud reports it on the 1930 helpline or the National Cybercrime Reporting Portal (NCRP).
The Citizen Financial Cyber Fraud Reporting and Management System (CFCFRMS) passes the complaint to the banks, which
trace the money and mark holds. The police receive the trail report, layer by layer: which account received the
victim's money, where it went next, and what was put on hold.

The money usually passes quickly through several layers of mule accounts, is mixed with other victims' money and the
account holder's own money, and partly leaves as cash, AePS or card withdrawals.

### 1.2 What the officer has to do

1. **Verify the trail.** Match each hop of the trail report against the debit and credit rows of the bank statements.
   These arrive as CSV, Excel, PDF (sometimes scanned or password-locked), printouts and email attachments, each bank
   with its own layout.
2. **Attribute the money.** Decide how much of each victim's money remains in each account when several victims'
   money is mixed. The MHA *Standard Operating Procedure on NCRP-CFCFRMS* (2 January 2026) gives two methods, with
   worked illustrations in its Annexure V: a **sequence rule** (each debit is taken from the most recent victim credit
   first) and a **pro-rata rule** (each debit is shared among the victims in proportion to their money in the account).
3. **Issue exact holds.** Ask each bank to hold a stated amount under Section 106 of the Bharatiya Nagarik Suraksha
   Sanhita (BNSS) and report the seizure to the Magistrate. Recent High Court rulings have set aside holds on whole
   accounts and asked that holds be limited to the identified, disputed amount.
4. **Preserve the evidence.** Keep the files unaltered, with hash values, for the s.63 BSA certificate.

### 1.3 Why this matters

Done by hand, this work is slow and error-prone. A wrong figure either holds an innocent holder's money, which courts
then release, or leaves part of a victim's money unprotected. Screenshots sent by victims can be edited, resent or
claimed twice. The officer needs a result they can defend line by line.

### 1.4 User

An officer at a district cyber crime police station, working one FIR with a few victims and several mule accounts, on
a single office computer that may not have reliable internet and must not send case data outside.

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

### Design principles

- **The officer decides.** The software proposes and checks. It never decides a match, a hold or a share.
- **Checks only flag.** No check changes a money figure.
- **Every number has a source.** Each value keeps its file's SHA-256 and its page, row or picture region, which opens
  in a source viewer.
- **Unsure means unread.** A value the readers are not sure of is left for the officer, never guessed.
- **Offline.** Case data does not leave the computer.

---

## 4. System design

The full module map is in [architecture.md](architecture.md).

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
number. The interface is available in English, Hindi, Bengali, Marathi and Telugu. Values and legal papers are never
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
| Documents | pdfplumber, openpyxl, xlrd, python-docx, BeautifulSoup, extract-msg, py7zr, pillow-heif |
| Tests | pytest |
| Setup | `setup.ps1` (eight checked steps, pinned versions) and `run_demo.ps1` (tests, then the website) |

The source is organised as an engine package (`code/sakshya_trail`), the website (`code/web`), a Streamlit app whose
view helpers the website also uses (`code/app`), data (`code/data`) and tests (`code/tests`).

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

Each case has a hand-made answer key. The scorer (`python -m sakshya_trail.score --reference`) runs every case offline
from its folder and compares the output with the key. The only stand-in for the officer is the confirmation of the
victim payments the tool proposes. Holds and shares count as right within Rs 1. The run below was on the final build,
on an Intel Core i7-12650H laptop, CPU only, without the optional second reader and without the Hindi OCR model.

### 7.2 Results on twelve cases

| Measure | Result |
|---|---|
| File kinds identified | 111/111 |
| Transfers found (precision / recall) | 64/64 / 64/65 |
| Accounts: class and layer | 75/76 |
| Victim payments proposed | 28/28 |
| Holds, sequence rule / pro-rata rule | 41/42 / 41/42 |
| Shares, sequence rule / pro-rata rule | 26/28 / 26/28 |
| SOP Annexure V illustrations reproduced | 2/2 |
| Planted problems caught / decoys left alone | 21/21 / 4/4 |
| Screenshot values read | 153/185 (83%) |
| Sources that resolve to the file's hash | 314/314 |
| Time, all twelve cases, files to split | 30 s |

### 7.3 Feature checks

| Check | Measured on synthetic sets |
|---|---|
| Bank hold differs from victim money | 3/3 differing accounts flagged, 0 false flags |
| One UTR claimed twice | 2/2 planted, 0 false |
| Reused or edited copy of a receipt (unseen set) | 207/213 re-saved and 407/495 edited copies caught; 0 false flags in 23,953 pairs |
| Signs of editing (unseen set) | 32/132 edited pictures flagged; 4/72 clean pictures falsely flagged |
| Line-printer statement (case 7) | 439/439 rows read; holds and shares exact under both rules |

### 7.4 What was missed

1. **A statement split across two spreadsheet sheets** (account number on one sheet, rows on another) is flagged as an
   unknown layout and not read. Unless the officer types the rows in, one hold is shown as a ceiling and two victims'
   shares are wrong. This accounts for every money miss in the results.
2. **Screenshot payer fields**, often masked or split across two text boxes, are the largest group of unread values
   (17 of 32).
3. **Badly degraded pictures** (pixelated or deliberately unreadable) give no values and are flagged.
4. **Hindi screenshots** lose values without the Hindi model. With it, case 1 was measured at 23/25 values instead of
   17/25.

Every screenshot miss is a value left unread, not a wrong value. The signs-of-editing check catches about a quarter of
edited pictures. It is a prompt to look closer; checking each screenshot against the bank rows remains the main
defence. These cases were built while the code was written, so the results show that the tool meets its design, not
how it will perform on real cases.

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

## 9. Limitations

- Tested only on synthetic data; real bank layouts will need more reader rules.
- No blind held-out case set, and a small number of cases.
- Screenshot reading misses some values, which the officer must enter.
- The editing check has a low catch rate and some false flags.
- Tested on Windows only.
- Legal wording follows the team's reading of the SOP and statutes and should be reviewed by a legal expert before use.

---

## 10. Future work

- Bank format profiles: map an unknown layout once and reuse it (this also fixes the two-sheet statement).
- Readers for more scripts (Tamil, Gujarati and others) and a pass for dark or very small pictures.
- A court bundle with an independent verification script for the hashes and figures.
- Reading in the background with progress shown, and fonts for Indian scripts bundled with the app.
- Evaluation on real, anonymised statement layouts with a police partner, and a blind held-out case set.
- With the rules kept as the reference and any change measured against them: a model for account behaviour, and fuzzy
  matching of the same account across complaints.

---

## 11. Conclusion

Sakshya-Trail turns the officer's most error-prone task, attributing mixed victim money across mule accounts and
stating an exact hold, into a checked, explained and traceable result on an ordinary office computer. It uses AI only
for reading and for warnings, keeps every decision with the officer, and shows the source of every figure. On
synthetic cases it reproduces the SOP's own worked examples and catches every planted problem. Its measured weak
points are listed in section 7.4 and are the focus of further work.

---

## References

1. Ministry of Home Affairs, *Standard Operating Procedure on NCRP-CFCFRMS*, 2 January 2026, Annexure V (Illustrations
   1 and 2).
2. *Bharatiya Nagarik Suraksha Sanhita*, 2023: Sections 106 and 107.
3. *Bharatiya Sakshya Adhiniyam*, 2023: Section 63 and its Schedule (certificate for electronic records).
4. PaddleOCR (PP-OCRv5), PaddlePaddle: https://github.com/PaddlePaddle/PaddleOCR
5. Tesseract OCR: https://github.com/tesseract-ocr/tesseract
6. Ollama: https://ollama.com; Qwen3-VL model family (Qwen team, Alibaba Cloud).

> Note: the legal citations and the court rulings mentioned in this report should be checked against their primary
> sources before the report is relied on.

## Appendix A: Running the project

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1      # one-time setup
powershell -ExecutionPolicy Bypass -File .\run_demo.ps1   # tests, then the website at http://localhost:8510
```

Sign in with a synthetic demo officer (password `trail-demo-2026`). Details: [setup.md](setup.md) and
[user-guide.md](user-guide.md).

## Appendix B: Check codes used in this report

| Code | Meaning |
|---|---|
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
