# One UTR claimed twice (`UTR_CLAIMED_TWICE`)

## What it does
A UTR names one payment. When two files in a case show the same UTR with a different payer or a different amount,
both cannot be right: one picture may be edited, reused for another victim's payment, or misread. The check says so
and names both files and both values. It only flags: no claim, payment or money figure is changed.

- Same payer and amount: no check. The files support each other (a receipt and the complaint, or the same receipt
  sent twice).
- A different payer, a different amount, or both: one `UTR_CLAIMED_TWICE` check (warn) per file that disagrees.
- Claims from one file (a picture's reading and a payment the officer typed from it) are not compared with each other.

## How the values are compared
- UTR: surrounding spaces trimmed, case ignored (as `claims.match` does).
- Payer: a UPI ID in lower case; an account as its digits. A masked account (`A/c XX0504`, `…0503`) is the same payer
  as a full one ending in the digits it shows, as `score.py` and `ocr_eval.py` already compare a masked payer. Fewer
  than 4 digits names no account.
- A value one file lacks is not a difference. A UPI ID and an account number cannot be compared (one payment can show
  both), so they are not a difference either.
- Which claims: the claims as the officer left them (`claims.current`: confirmed, corrected, typed; rejected claims and
  removed files drop out), filtered the same way `CLAIM_MISMATCH` filters them (`_compared`: successful payments only,
  not failed, reversed or pending pictures, not rows of a payment list).

## Which file is named against which
In a group of claims with one UTR, the reference claim is chosen in this order: the one that fits the bank's amount
for the UTR, then the one most other files agree with, then a picture before a complaint, then the first by file
name. Claims that agree with it are kept. A claim that disagrees with a kept claim gets its check and is not kept, so
a picture is named once, not once per other file.

On case 5 this gives two checks, both against `V1_receipt.png`, which fits the bank's Rs 40,000 and is supported by
the resent copy and the complaint.

## Where the code is
- `code/sakshya_trail/claims.py`: `run()` calls `_utr_claimed_twice()` after the per-claim checks; helpers `_payer`,
  `_differs`, `_keys`, `_shows`, `_values`. Checks go in group `"claims"`, stage `trail`.
- Each check holds:
  - `observed`: this file's `{utr, file, amount_paise, payer, differs}`;
  - `expected`: the other file's `{utr, file, amount_paise, payer}`;
  - `obs_ids` of both claims;
  - the bank's payment in `transfer_ids` when the trail has the UTR;
  - `sources`: the boxes of the differing values on both pictures (file, SHA-256, bbox) and the bank's row;
  - `confidence`: the lowest confidence of the compared values.

## What the officer sees
The check shows on both files (Files and Readings) and on the bank statement that has the UTR, for example:

> UTR 634910050503 is claimed twice with another amount: screenshots/V2_receipt_edited.png shows Rs 48,000; screenshots/V1_receipt.png shows Rs 40,000. The trail has Rs 40,000 for that UTR.

When one amount is not the bank's, `CLAIM_MISMATCH` is raised beside it, as before. Rejecting the wrong claim removes
the check at the next run.

## Check codes and papers
`UTR_CLAIMED_TWICE` (CONTRACTS v2.4, always warn; see [data contracts](data-contracts.md)). No paper, no new contract
field.

## How it was tested
`code/tests/test_claims_utr_twice.py` holds 17 tests, written before the code. Of the 11 unit tests, 6 failed on the
old `claims.py`, as they should.
- Same UTR, payer and amount on two pictures: nothing (with and without the payment in the trail).
- A masked and a full account with the same last digits: one payer. A UPI ID in capitals: the same payer. A UPI ID
  against an account: not compared.
- Two claims from one file: nothing.
- A different payer: one check naming both files, both payers, both sources (with SHA-256), both claims and the
  payment.
- A different amount: one check, beside `CLAIM_MISMATCH` on the file whose amount is not the bank's.
- The claim that fits the bank is the reference, even when the other file comes first by name.
- A different payer and amount together: one check naming both.
- Two files that agree and one that does not: one check, on the odd file.
- The payments are unchanged, and the check goes when the officer rejects the odd claim.
- Case 5: exactly the two checks its expected-checks file lists (file, other file, what differs, both values); the
  resent copy and the complaint are not named.
- Cases 1 to 4 (one parametrised test each): no check.

## Measured results
Measured on the five demo cases on 23 Dec (OCR from the shared cache). These are measured results, not targets.
- Case 5: 2 checks, as `data/truth/5_holds_and_links.expected_checks.json` expects. `V2_sms.png` against
  `V1_receipt.png`, payer (`A/c XX0504` against `…0503`), confidence 0.88. `V2_receipt_edited.png` against
  `V1_receipt.png`, amount (Rs 48,000 against Rs 40,000), confidence 0.95. The resent JPEG and complaint
  31511260000503 agree with the receipt and are not named.
- Cases 1 to 4: 0 checks. Each repeats a UTR only between a complaint and one receipt or fund-transfer screen with the
  same amount and, where the picture shows the payer, the same last digits (`XXXXXXX0502`, `XX0501` against the
  complaint's full account).
- Tests run (only the relevant files, never the second-reader tests): `test_claims_utr_twice.py`, `test_claims.py`,
  `test_claims_check2.py`, `test_case5_holds_and_links.py`, `test_check_place.py`, `test_pipeline.py` with
  `-k "not vlm and not second_reader"`: 98 passed, 3 deselected. Ruff clean on the changed files.

## Limits
- A misread payer or amount on one picture raises the check too. The check names a misread value as one possible
  cause, and the confidence shows how sure the readings were.
- A UPI ID on one file and an account on the other are never compared. A picture reused for another payer that shows
  only a UPI ID, against an account elsewhere, is not caught by this check.
- Two masked accounts with the same last 4 digits are taken as one payer.
- It is measured on one case built for it; how often it is right on real cases is not known.

## How to run its tests
From `code/`:
```
set PYTHONPATH=.
set PYTHONUTF8=1
..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_claims_utr_twice.py tests/test_claims.py tests/test_claims_check2.py -k "not vlm and not second_reader"
```
Add `tests/test_case5_holds_and_links.py tests/test_check_place.py tests/test_pipeline.py` for the case and
website-placement checks. These are slower because they read the cases with OCR; set `SAKSHYA_OCR_CACHE` to reuse a
cache. Never run the second-reader tests for this feature.
