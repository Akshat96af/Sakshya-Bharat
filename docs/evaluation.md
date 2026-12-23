# Evaluation

All results below were measured on synthetic data on one laptop. They show how the tool performs on the cases the team
built; they are not a rate for real investigations. No targets or expected benefits are mixed in.

## How it is measured

- Truth files: each test case has a hand-made answer key in `code/data/truth/` (or
  `code/data/extra_reference/truth/`). It lists every transfer, the class and layer of every account, the expected
  holds and shares under both rules, the planted problems, and the values on every screenshot. The pipeline never
  reads these files; only the scorer does.
- Scorer: `python -m sakshya_trail.score --reference` runs each case from its folder, offline, and compares the result
  with its truth file. The only stand-in for the officer is that the victim payments the tool proposes are confirmed.
  Holds and shares count as right within Rs 1.
- Conditions of this run: final build, 23 Dec 2026, Intel Core i7-12650H, CPU only. The optional second reader was
  off (`SAKSHYA_VLM=off`) and the Hindi OCR model was not installed, so the screenshot figures are for PaddleOCR and
  the rules alone.
- Not blind: these cases were built and seen while the code was written. They show the tool does what it was designed
  to do; they do not show how it generalises.

## Scoreboard: all 12 cases

The twelve cases are the five in `code/data/cases` (`1_simple` to `5_holds_and_links`) and the seven reference
datasets in `code/data/extra_reference` (C01, C01_SCREENS, C02, D1_CLEAN, D2_GAP and the two MHA SOP Annexure V
illustrations).

| Measure | Result |
|---|---|
| File kinds identified | 111/111 |
| Transfers found that are in the truth (precision) | 64/64 |
| Truth transfers found (recall) | 64/65 |
| Statement rows classified | 104/108 |
| Accounts: class and layer | 75/76 |
| Victim payments proposed | 28/28 |
| Holds, sequence rule (to Rs 1) | 41/42 |
| Shares, sequence rule (to Rs 1) | 26/28 |
| Holds, pro-rata rule (to Rs 1) | 41/42 |
| Shares, pro-rata rule (to Rs 1) | 26/28 |
| Next-bank notices, both rules | 9/9 each |
| Where to act first (whole order), both rules | 12/12 each |
| MHA SOP Annexure V Illustrations 1 and 2 reproduced (both rules) | 2/2 |
| Bank holds checked against victim money (case 5) | 4/4 |
| Planted problems caught | 21/21 |
| Decoys left alone (no false alarm) | 4/4 |
| Screenshot values read (UTR, amount, payer, payee, time) | 153/185 (83%) |
| Payments and checks whose source resolves to the file's SHA-256 | 314/314 |
| Time, files to split, all 12 cases | 7 s (pictures already in the OCR cache; 30 s in an earlier run) |

Four cases are complete on every count: `5_holds_and_links`, C01 and both SOP illustrations. Every case except
`2_mistakes_in_xl` is complete on every money count (holds, shares, notices and order of action).

Two further cases, `6_deep_layers` and `7_printout_mule`, wait in `code/data/incoming/` and are checked by their own
tests (`code/tests/test_case6_deep_layers.py`, `code/tests/test_case7_printout.py`). Case 7's 17-page line-printer
statement is read row for row (439/439 rows), and its holds and shares match the truth to the paisa under both rules.

## What was missed

1. A statement split across two sheets (case `2_mistakes_in_xl`). The Canara Bank workbook keeps the account number
   on an "Account Summary" sheet and the rows on a "Transactions" sheet. The reader looks for the account number above
   the columns on the same sheet, so it takes no rows from the file. The officer sees an `UNKNOWN_LAYOUT` warning on
   the file and can type the rows in. If that is not done, one transfer is missing, one hold shows as a ceiling ("up
   to Rs 9,000") instead of an exact amount, and both victims' shares are wrong under both rules. This accounts for
   every money miss in the table above.
2. Screenshot payer fields. Most screenshot misses (17 of 32) are the payer's account, which receipts often show only
   as masked digits or split across two text boxes. The rules leave such a value unread rather than guess.
3. Badly degraded pictures. In `3_distorted_image`, a pixelated receipt and a deliberately unreadable picture give no
   values (10 of the 12 misses in that case). Both are flagged for the officer to type in.
4. Hindi screenshots without the Hindi model. Case 1's two Hindi pictures lost 7 values in this run, which did not
   have the Hindi model installed. With the Hindi pass, case 1 was measured at 23/25 through the app; without it,
   17/25, the same as this run.

Every screenshot miss above is a value left unread, not a wrong value. Screenshots never create payments; they are
only checked against bank rows, so a missed screenshot value does not change a money figure.

## Feature-level measurements

Each feature page in [features/](features/README.md) lists its own tests and measured results. In summary:

| Check | Result on synthetic sets |
|---|---|
| Bank hold differs from victim money (`REPORT_HOLD_DIFFERS`) | 3/3 differing accounts flagged, 0 false flags on the five cases in `code/data/cases` |
| One UTR claimed twice (`UTR_CLAIMED_TWICE`) | 2/2 planted on case 5, 0 on cases 1 to 4 |
| Reused or copied picture (`PICTURE_REUSED`), unseen set | re-saved copies 207/213, edited copies 407/495 with the app's OCR, 0 false flags in 23,953 other-receipt pairs |
| Signs of editing (`PICTURE_EDIT_SIGNS`), unseen set | 32/132 edited pictures flagged (24%), 4/72 clean pictures falsely flagged (5.6%) |
| Any file type | the same statement in 15 file types (CSV, TSV, XLSX, XLS, ODS, HTML, DOCX, ODT, RTF, two plain-text layouts, text PDF, PNG, HEIC, JPEG) read with every value the same |

The signs-of-editing check catches about a quarter of edited pictures. It is a reason to look closer, never a verdict;
checking each screenshot against the bank rows remains the main defence.

## Automated tests

The `pytest` suite in `code/tests` covers the SOP illustrations to the paisa, split invariants, readers for each file
type, OCR rules, the claims checks, the website API, sign-in, uploads and archives, and each demo case end to end.

## Limitations of this evaluation

- Synthetic data only; real bank layouts and real screenshots will differ.
- No blind held-out case set is included in this repository.
- Small numbers: five scored demo cases and seven reference datasets.
- Single machine; timings depend on the computer and on whether pictures are already cached.
