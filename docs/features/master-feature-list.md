# Sakshya-Trail: master feature list

State on 23 Dec 2026. Features with their own page in this folder are linked below and listed in
[README.md](README.md). Planned items are not built.

**Status:**
- ✅ Built
- 🟡 Partly built, or not available on the website
- 🔵 Planned

**Built on 23 Dec:** bank hold check and release request, signs of editing in the app, reused or copied picture,
UTR claimed twice, cross-case warning, account behaviour by rules, CONTRACTS v2.4, Hindi OCR pass, Indian-language
reading rules, language dropdown, archives and uploads, any file type, Open a new case, case 5, loading bar,
who is the victim, remove a case.

---

## 1. Case intake and evidence integrity
- ✅ Copy every file into the case; SHA-256 at intake
- ✅ File size, EXIF of pictures kept
- ✅ Same file added twice → registered once (`DUPLICATE_FILE`)
- ✅ Hashes re-checked before sorting, reading and every split (`HASH_CHANGED`); a changed or missing copy is restored when the original is added again
- ✅ Original never edited; work on the case copy
- ✅ Remove a file added by mistake
- ✅ Read only new or changed files (cache by hash)
- ✅ Picture fingerprint: `Evidence.dhash` filled at intake for pictures ([reused pictures](reused-pictures.md))
- ✅ ZIP, 7Z, EML and Outlook MSG taken apart within safety limits; HEIC pictures taken; videos, RAR and other unsupported types refused with a reason ([page](archives-uploads.md))

## 2. Sorting and reading files
- ✅ File kind found from content, not name: statement, trail report, complaint, screenshot, other
- ✅ Bank statements: CSV, TSV, XLSX, XLS, ODS, text PDF, scanned PDF (OCR), Word, HTML, RTF, text and line-printer printouts ([any format](any-format.md))
- ✅ Many column layouts; debit/credit or amount + Dr/Cr
- ✅ Narration parser: UPI, IMPS, NEFT, RTGS, ATM, AePS, POS, cheque
- ✅ Reversals and failed rows kept, never counted as money
- ✅ Balance chain check (`BALANCE_BREAK`); overlaps and gaps between periods
- ✅ Two accounts in one PDF
- ✅ Password-locked PDF → flagged (`PASSWORD_PENDING`); the officer adds an unlocked copy
- ✅ CFCFRMS trail report: layers, rows, disputed amounts, hold rows
- ✅ NCRP complaint PDFs: acknowledgement number, payments, row-level source
- ✅ Officer can type a statement or a payment the app could not read
- ✅ Call records, KYC sheets, notes kept as "other"
- 🔵 Bank format profiles: map an unknown layout once, saved

## 3. Screenshot reading
- ✅ PaddleOCR (PP-OCRv5) → Tesseract → officer form
- ✅ OCR in its own process: time limits, crash-safe, network blocked
- ✅ Rules pick UTR, amount, payer, payee, time, status
- ✅ Tilted photos, cropped and forwarded pictures
- ✅ Unsure value → left unread or flagged, never guessed
- ✅ Second reader: local vision model (`qwen3-vl:2b`, Ollama, this PC only)
  - asked only when PaddleOCR missed or flagged the UTR, amount or payer (the payee, for a chat message)
  - **source rule:** a model value is used only if the OCR text holds it
  - tags shown: OCR / AI / OCR+AI
- ✅ Unreadable picture: what each reader saw, plus a suggested matching payment from the case records → officer verifies
- ✅ Reading cache: OCR by hash + engine version; second reader by hash + model digest + prompt version
- ✅ **Hindi pass:** PaddleOCR Devanagari model on each new picture; 6 or more Hindi letters → its reading is used
  - choice remembered by SHA-256 (`script_hints.json`); `SAKSHYA_OCR_HINDI=off` turns it off
  - case 1 through the app: 23/25 fields, 0 wrong (17/25 without the Hindi pass)
- ✅ **Indian-language rules (Hindi, Marathi, Bengali, Telugu):**
  - a balance (शेष राशि, शिल्लक, ব্যালেন্স…) is never taken as the amount
  - native digits (०-९, ০-৯, ౦-౯) → 0-9
  - month names, payer/payee labels (प्राप्तकर्ता, खाते से…)
- ✅ Research and test bench: 12 languages, 521 payment words, 144 test pictures (`indic_bench.py`)
- 🔵 Readers for other scripts: Tamil, Telugu (PaddleOCR); Bengali, Gujarati and others (Tesseract)
- 🔵 Dark-screen pass; IFSC check; small-picture double read

## 4. Screenshot as a claim (verification)
- ✅ Every screenshot checked against the bank's own rows
- ✅ Same UTR, other amount → `CLAIM_MISMATCH`
- ✅ UTR not in any statement → `CLAIM_NOT_FOUND`
- ✅ Several close matches → `AMBIGUOUS_MATCH`
- ✅ **One UTR claimed for different payers or amounts → `UTR_CLAIMED_TWICE`** (2/2 planted on case 5, 0 on cases 1–4; [page](utr-claimed-twice.md))
- ✅ A screenshot never adds a payment or moves money

## 5. Fake and edited screenshot checks
- ✅ Editing signs (`authentic.py`): metadata, C2PA "made by AI", consistency, pixel checks around amount/UTR
  - unseen set: 32/132 edited flagged, 4/72 clean falsely flagged
  - raised in the app as `PICTURE_EDIT_SIGNS` (warn), with each sign's box on the picture ([page](edit-signs.md))
- ✅ ELA view for the officer (Compare (ELA) button on the reading panel)
- ✅ Reused or copied picture: `PICTURE_REUSED` (warn) from the fingerprint and the read values ([page](reused-pictures.md))
  - the edited copy's fingerprint matches the original, so the read values are compared too

## 6. Money trail
- ✅ Trail report as backbone, checked row by row against statements
- ✅ Joins by UTR + exact amount; cash-outs by account, kind, amount
- ✅ Victims and their first payments proposed; officer confirms
- ✅ Layers; loops; layer inferred when missing
- ✅ Checks: amount, account, time gaps, near-miss UTR, sources disagree, not in report, report row with no statement
- ✅ Masked accounts handled
- ✅ Paid back to victim / already restored
- ✅ **Cross-case warning:** account, UPI ID or UTR also in another case → `ACCOUNT_IN_OTHER_CASE` ([page](cross-case-links.md))
  - one index on this PC (`crosscase.py`); names the other case and its FIR
  - "Also in case …" under the file and on the trail box; masked match → info only
  - same complaint in two cases → info line with its sources

## 7. Money split (MHA SOP rules)
- ✅ Sequence rule and pro-rata rule, both computed every time
- ✅ Victim money leaves first, holder's own money last
- ✅ Money from unknown senders kept apart
- ✅ Account with no statement → ceiling ("up to") + next-bank notice
- ✅ Checks: conservation, hold ≤ balance, share ≤ loss, shares ≤ frozen
- ✅ Where to act first: largest hold, then latest arrival
- ✅ Working shown line by line, with rows
- ✅ SOP Annexure V Illustrations 1 and 2 reproduced to the paisa
- ✅ **Bank hold check:** trail report's hold rows vs victim money left → `REPORT_HOLD_DIFFERS` (more or less held) ([page](bank-hold-check.md))
  - 3/3 differing accounts flagged, 0 false flags on the five cases (`holdcheck.py`)

## 8. Account behaviour
- ✅ **By fixed rules** (`behaviour.py`): how victim money moved through each account, as facts with rows ([page](account-behaviour.md))
  - facts against and for the holder, shown equally; rules that fired named in words
  - a paragraph for the case diary; never a verdict, never a guilt label
  - panel "How the money moved through each account" in the Money trail step
  - figures from the split engine's own tracing, read-only: never feeds holds or shares
- 🔵 AI version: LightGBM on a simulated population, scored against the rules (see section 14)

## 9. Officer review and approval
- ✅ Confirm, correct or reject each reading; reason and name logged
- ✅ Add a payment a complaint lists but the app could not read
- ✅ Confirm victim payments
- ✅ **Who is the victim:** for a statement with no complaint or trail report, the IO searches the payments, sees suggestions with reasons and names the victim's payment ([page](who-is-the-victim.md))
- ✅ Officer recommends a sharing rule to the court (optional, can be changed)
- ✅ Approve each hold; an approval goes stale when a later file or correction changes the hold
- 🟡 Legal basis (s.106 / s.107): read from the case's `case_meta.json` and decides which papers are drafted; shown in Case details, not editable on the website
- ✅ Results marked provisional while a serious check is open

## 10. Papers and court outputs
- ✅ s.106 BNSS hold notice per bank
- ✅ Next-bank notice (asks for the statement)
- ✅ Report to the Magistrate under s.106(3) BNSS
- ✅ s.107 BNSS application (when the case's legal basis is s.107)
- ✅ s.63 BSA Part A: evidence register and hash list
- ✅ Process report and court report (HTML downloads)
- ✅ Papers download for Word (A4, fill marks kept)
- ✅ **Hold release request:** money frozen above the victim money ([bank hold check](bank-hold-check.md))
- ✅ **Account behaviour section** in the Magistrate report and the s.107 application, for approved accounts
- 🔵 Chargesheet annexure (paper type exists, not drafted)
- 🔵 Court bundle zip + independent `verify.py`

## 11. Officer website
- ✅ Sign-in: officer ID + password (salted hash), session cookie
- ✅ Your cases page; Open a new case (folder) and Open from files; one-line case header; case details
- ✅ Six steps: Files → Readings → Money trail → Approve → Report → Recommendation
- ✅ Each check shown on the file it is about (serious ones on the Money trail too); a "Now" band on each step says what to do next
- ✅ Source viewer: opens the file at the page, row and box
- ✅ Trail drawing: per victim, one victim at a time when large, full account labels, save as SVG
- ✅ Process log view
- ✅ **Loading bar** with a percent on the long waits ([page](progress-bar.md))
- ✅ **Remove a case** from the Cases page: moved aside with its work, never deleted ([page](remove-case.md))
- ✅ Plain error panel with an error number; full report saved
- ✅ Every action recorded under the signed-in officer
- ✅ Developer panel: truth, Reset (work set aside in `runs/_earlier`; the five most recent sets are kept)
- ✅ Look: white, graphite and forest green, Noto Sans, no glow
- ✅ One interface: the officer website (the earlier Streamlit screens were removed; the view helpers in `code/app` are kept and shared)
- ✅ **5 languages: English, हिन्दी, বাংলা, मराठी, తెలుగు**
  - dropdown top-right (sign-in page and top bar), remembered for the next visit
  - 668 texts per language; values (names, amounts, UTRs, dates, accounts) never translated
  - papers, log, checks' own sentences and source files stay English (legal record)
  - missing translation → English, never a guess
- 🔵 Devanagari, Bengali, Telugu fonts bundled (today: the PC's own fonts)
- 🔵 Read in the background with progress; one lock per case
- 🔵 Money-width (Sankey) trail view

## 12. Offline, security and privacy
- ✅ Runs on one PC; nothing leaves it
- ✅ Network blocked inside the OCR worker (Python sockets; not a firewall)
- ✅ Local model called only on a loopback address (other addresses refused)
- ✅ Synthetic data only; no real case or bank data
- ✅ Hash-chained process log; a cut or edit is detected and kept
- ✅ Cross-case index stays on this PC (not a shared database)
- 🔵 Recorded Wi-Fi-off run

## 13. Testing and proof
- ✅ Full suite: 919 passed on the code before the 23 Dec features; each feature since has its own tests (feature pages list them)
- ✅ Scoreboard (`score.py`) against hand-made truth files
- ✅ **Five test cases** in `data/cases`: simple, mistakes in Excel, distorted pictures, messy files, **holds and links**; two more in `data/incoming`: deep layers, printout mule
- ✅ Reference cases: C01, C02, SOP illustrations, D1, D2
- ✅ OCR sets: dev, held-out (scored once), realistic GPT-made pictures, tampered sets, Indian-language bench
- ✅ Scorers: `ocr_eval`, `vlm_eval`, `authentic_eval`, `indic_bench`
- ✅ Feature pages per feature in `docs/features/`; `setup.ps1`, `run_demo.ps1`
- ✅ Case 5 end to end: every expected check met, scoreboard complete ([README.md](README.md#case-5-end-to-end))
- 🔵 Full-suite run after the 23 Dec changes; scoreboard on the five cases

## 14. Planned AI features (models)
- 🔵 Account behaviour model: LightGBM hybrid on a simulated population, scored against the rules
- 🔵 Same account across many complaints with fuzzy matching (record linkage beyond today's exact cross-case index)
- 🔵 Bank statement understanding (only if tested on unseen layouts)
- 🔵 Complaint text reading (Hindi, English, Hinglish) with the source rule

## Never in scope
- Guilt or "mule" score
- AI deciding matches, holds or shares
- Audio/video deepfake claims
- First-hour freezing; identifying the fraudster
