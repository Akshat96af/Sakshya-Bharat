# Case 5: holds and links (`5_holds_and_links`)

## What it does
The four demo cases (1_simple to 4_messy_files) are one fraud story read at four quality levels. They share every mule account and both acknowledgement numbers, and none of their trail reports has a "Transaction put on hold" row. So they cannot exercise the bank hold check, edit signs, reused pictures, UTR claimed twice or cross-case links.

Case 5 is a small case that carries what they lack. One screen of it shows each of these checks:
- **Bank holds ([bank hold check](bank-hold-check.md)).** The trail reports have "Transaction put on hold" rows that differ from the victim money the engine holds:
  - account A is over-held: the bank holds Rs 45,000 against Rs 8,000 of victim money (Rs 37,000 above);
  - account B is under-held: the bank holds Rs 8,000 against Rs 12,000 (Rs 4,000 of victim money not held);
  - account S is held exactly: Rs 14,500 against Rs 14,500 (no check);
  - account C has no statement yet: the bank holds Rs 11,000 against a ceiling of Rs 9,000 (Rs 2,000 above).
- **A link to another case ([cross-case links](cross-case-links.md)).** Account S (Yes Bank 999200000603) has the same full account number as case 1's M3. No other account, acknowledgement number, UTR or FIR is shared, so the link is a single line.
- **Pictures ([edit signs](edit-signs.md), [reused pictures](reused-pictures.md), [UTR claimed twice](utr-claimed-twice.md)).** Four screenshots:
  - `V1_receipt.png`: the victim's payment receipt;
  - `V1_receipt_resent.jpg`: the same receipt saved again as a JPEG (different SHA-256, same values);
  - `V2_receipt_edited.png`: a near copy of the receipt with only the amount changed to Rs 48,000 (a near-white patch and another font);
  - `V2_sms.png`: an SMS with the same UTR but another payer (A/c XX0504).

The case has its own FIR (0307/2026), two new acknowledgement numbers (31511260000503 and 31511260000504), two victims (V1 SBI, Rs 40,000; V2 HDFC, Rs 24,000), one complaint PDF and one trail report per acknowledgement number. All data is synthetic.

The case is data only. It adds no check code, no paper and no contract field. The checks it should raise were written down in advance so the features above could be tested against it.

## Where the code is
- `code/data/build_holds_case.py`: builds the case and its truth files with fixed dates and a fixed seed. Run from `code/`: `python data/build_holds_case.py`. Main functions:
  - `build(cases, truths)`: writes the case folder and the four truth files;
  - `pictures()`: the four screenshots; `edit_amount()` makes the edited copy;
  - `_layers()`, `_report_rows()`, `_hold()`: the trail report rows, including the hold rows;
  - `_expected_checks()`: the expected checks file.
  The module's docstring has the money trail worked by hand under both split rules.
- `code/data/cases/5_holds_and_links/`: the case (complaints, statements for A, B and S, screenshots, trail reports, `case_meta.json`).
- `code/data/truth/5_holds_and_links.json`: the case truth (file kinds, transfers, parties, holds, shares, notices), in the existing `TruthFile` format.
- `code/data/truth/5_holds_and_links.sources.json` and `code/data/truth/screens/5_holds_and_links.json`: sources and screen values, as for the other cases.
- `code/data/truth/5_holds_and_links.expected_checks.json` (a new kind of file): what the five features should raise:
  - `report_holds`: per account, the hold rows (file and row), bank holds, victim money, difference and situation (over, under, equal, above_ceiling);
  - `REPORT_HOLD_DIFFERS` for A, B and C, none for S;
  - `PICTURE_EDIT_SIGNS` "possible" on the edited receipt only;
  - `PICTURE_REUSED` for the resent copy (values the same) and the edited copy (values differ);
  - `UTR_CLAIMED_TWICE` for the edited receipt (amount differs) and the SMS (payer differs);
  - `ACCOUNT_IN_OTHER_CASE` for S against cases 1 to 4, and the info line for cases that share an acknowledgement number.
  All money is in paise.
- `code/tests/test_case5_holds_and_links.py`: the tests. `code/tests/test_web.py`: the site's case list now has five cases.

## What the officer sees
The case is the fifth on the website's case list ("5th holds and links ..., FIR 0307/2026"). It opens and is traced like the other cases: the holds, shares and next-bank notice are right, and the edited receipt raises the existing `CLAIM_MISMATCH` check. The hold, picture and cross-case lines come from the features linked above; the [features index](README.md#case-5-end-to-end) lists what each raises on this case.

## Check codes and papers
None added. The case is test data for `REPORT_HOLD_DIFFERS` and `ACCOUNT_IN_OTHER_CASE` (both already in CONTRACTS) and for the v2.4 codes `PICTURE_EDIT_SIGNS`, `PICTURE_REUSED` and `UTR_CLAIMED_TWICE`. It also gives the bank hold check's `hold_release_request` paper a case to draft for (account A).

## How it was tested
`code/tests/test_case5_holds_and_links.py`:
- `test_the_builder_rebuilds_the_committed_case_byte_for_byte`: two builds are identical and match the committed case; truth files are compared with line ends ignored (a Windows checkout may give them CRLF).
- `test_its_own_fir_and_acknowledgements_and_one_account_shared_with_case_1`: new FIR and acknowledgement numbers; exactly one mule account, S, is also in case 1.
- `test_the_truth_files_are_valid_and_state_the_expected_checks`: the truth file validates, and the expected checks are as listed above.
- `test_the_pipeline_gives_the_holds_and_shares_of_the_truth_file`: a real pipeline run gives the truth's holds, shares and notices under both rules, with no serious check.
- `test_each_hold_row_is_read_where_the_truth_file_says`: every hold row is read from the file and row the truth file names.
- `test_every_relied_on_picture_value_reads_right_and_sure`: UTR, amount and payer read right on all four pictures, with no low-confidence flag; `CLAIM_MISMATCH` falls on the edited receipt only.
- `test_the_editing_signs_today_fall_on_the_edited_receipt_only`: the editing-sign rules flag the edited receipt and none of the other three.

`code/tests/test_web.py`: `test_the_site_lists_only_the_shown_cases`.

## Measured results
These are measured on this one case; they are not targets.
- Tests: `test_case5_holds_and_links.py`, `test_web.py`, `test_app_errors.py` and `test_score.py` gave 59 passed. The full suite and the second-reader tests were not run.
- Rebuild: two builds byte for byte the same (16 files); the case folder matches the committed one (12 files).
- Pipeline holds, the same under both rules: S Rs 14,500 exact, A Rs 8,000 exact, B Rs 12,000 exact, C Rs 9,000 ceiling. Hold rows read at: 503.xlsx rows 6 (A, Rs 28,000) and 10 (S, Rs 14,500); 504.xlsx rows 5 (A, Rs 17,000), 9 (B, Rs 8,000) and 13 (C, Rs 11,000).
- Scorer (`score.py`) on case 5: full marks on every measure. Transfers 5/5 both ways, row classes 10/10, parties 6/6, holds 4/4, shares 2/2, notices 1/1, where to act first 1/1 under both rules, planted 1/1, sources 24/24, file kinds 11/11.
- OCR with an empty cache (a real read): screenshot values 20/20, 0 wrong, no low-confidence flag. The UTR was read on all four pictures; the amount read as 40,000 on the receipt, the resent copy and the SMS, and 48,000 on the edited receipt.
- Picture fingerprints (dHash distance to `V1_receipt.png`): resent copy 1, edited copy 0, SMS 22. The near copies are near; the SMS is far.
- Editing signs (measured before the edit-signs check was wired into the app): 1 of 1 edited picture caught (one weak sign, `box_background`), 0 of 3 untouched pictures falsely flagged. One case with four pictures says little about the rate on other pictures.

## Limits
- It is one small case. It shows each situation once; it does not measure how often a check is right on real cases.
- `score.py` reads only the `report_holds` part of the expected checks file (the bank hold check's measure). Each feature's tests read the other expected checks directly.
- The edited receipt has a near-white patch, which is an easy edit to spot. A careful edit may leave no sign.
- The edited copy's dHash distance is 0, so the fingerprint alone cannot tell it from the original. The reused-picture check therefore compares the read values too (the expected checks say "differs").
- The hand-worked money trail in the builder has not yet been checked by a second person.

## How to run its tests
From `code/`:
```
set PYTHONPATH=.
set PYTHONUTF8=1
..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_case5_holds_and_links.py tests/test_web.py tests/test_score.py -k "not vlm and not second_reader"
```
To rebuild the case: `..\.venv\Scripts\python.exe data/build_holds_case.py`.
