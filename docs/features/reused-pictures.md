# Reused or copied picture (fingerprint), `PICTURE_REUSED`

## What it does
A victim or a helper sometimes sends the same receipt twice (once as a PNG, once forwarded on WhatsApp), or a copy of
a receipt with one value changed. Files with exactly the same bytes are already caught at intake (`DUPLICATE_FILE`).
This check catches copies whose bytes differ.

Each picture gets a fingerprint at intake: a 64-bit difference hash (dHash). A re-saved, re-compressed or lightly
edited copy keeps nearly the same fingerprint. Two different receipts from the same app can also have close
fingerprints, so the fingerprint alone is never enough. When two fingerprints are within 8 bits, the check compares
the values read from both pictures:

- Same UTR and amount: "the same receipt was sent twice". Count the payment once.
- One value changed, the rest the same: "a near copy of the other picture, but the amount differs (Rs 48,000 here,
  Rs 40,000 there); compare both".
  - A changed amount under the same UTR is enough, because a UTR names one payment.
  - A changed UTR with the same amount also needs the same time read on both pictures (or, for a list of payments,
    the other rows the same). Two real payments of one amount from one app look alike, for example a victim paying in
    equal instalments.
  - When no UTR is read on both pictures, "same" also needs the same amount and time.
- Both values differ, or too little was read: no check. That is another receipt.

The check is always `warn`. It never changes a money figure, never drops a picture and never decides which picture is
genuine.

## Where the code is
- `code/sakshya_trail/common.py`
  - `dhash(data) -> str`: turns the picture upright by its EXIF orientation, converts it to greyscale, shrinks it to
    9 x 8 pixels, compares each pixel with its right-hand neighbour and returns 16 lowercase hex characters. It opens
    only PNG, JPEG, WEBP, BMP, GIF and TIFF, and refuses a picture over 40 megapixels before decoding (raises
    `ValueError`).
  - `hamming(a, b) -> int`: how many of the 64 bits differ.
- `code/sakshya_trail/intake.py`: `fingerprint(path)`. `add()` fills `Evidence.dhash` for pictures only; it is null for
  other files and for a picture that cannot be decoded. A HEIC/HEIF picture is turned upright and converted to PNG in
  memory first.
- `code/sakshya_trail/claims.py`
  - `REUSE_DISTANCE = 8`: the tuned distance (see below).
  - `reuse_verdict(a, b)`: the rule on the values above. Each side is a list of `(utr, amount_paise, ts)`, one per
    payment the picture shows.
  - `reused(store, claims_now, revision)`, called at the end of `claims.run()`: compares each pair of pictures that
    have a current reading, in evidence order, and raises at most one check per picture, naming the first earlier
    picture that fits.
  - `_script(ev, obs)`: a picture read with the Hindi recognition model (as the script record `ocr.script_hint` or
    its reading says) is compared only with other pictures read with it. A Hindi and an English screen of one payment
    look the same at 9 x 8 (case 1's two V1 receipts are 0 bits apart), but the words on them differ, so one is not a
    copy of the other. A changed amount under one UTR across the two is still raised by `UTR_CLAIMED_TWICE` (see
    [UTR claimed twice](utr-claimed-twice.md)).
  - A store written before v2.4 has no `dhash`. The fingerprint is then worked out on the fly from the case copy, only
    while that copy is still the file as received (SHA-256 checked). Nothing is written back.
- `code/data/ocr/dhash_eval.py`: the tuning table and the one-time unseen score.
- `code/tests/test_picture_reused.py`: the tests.

## What the officer sees
The check shows on both files. Its sources name both, with SHA-256 and, for a changed value, the box of that value on
each picture. On case 5:
- `screenshots/V1_receipt_resent.jpg and screenshots/V1_receipt.png: the same receipt was sent twice; the two pictures look the same (fingerprints 1 of 64 bits apart) and show the same UTR 634910050503, Rs 40,000. Count the payment once.`
- `screenshots/V2_receipt_edited.png is a near copy of screenshots/V1_receipt.png, but the amount differs (Rs 48,000 here, Rs 40,000 there); compare both: the two pictures look the same (fingerprints 0 of 64 bits apart).` Confidence 0.95, the lower OCR confidence of the two amounts.

The check also keeps both fingerprints, the distance, both values and which field differs (`expected` is the earlier
picture, `observed` this picture).

## Check codes and papers
- `PICTURE_REUSED` (CONTRACTS v2.4, stage `reading`, always `warn`), in the check group `claims`. Check id
  `claims-reused-<evidence id>`.
- `Evidence.dhash` (v2.4, see [data contracts](data-contracts.md)) is filled at intake.
- No paper.

## How it was tested
`code/tests/test_picture_reused.py` holds 27 tests. 26 were written before the code; the Hindi and English test was
added at integration.
- The fingerprint: `test_the_fingerprint_is_16_lowercase_hex_characters_and_the_same_every_time`, `test_a_picture_turned_by_its_exif_orientation_has_the_fingerprint_of_the_upright_picture`, `test_a_resaved_jpeg_and_a_whatsapp_copy_are_near_the_png`, `test_bytes_that_are_not_a_picture_have_no_fingerprint`, `test_hamming_counts_the_bits_that_differ`.
- Intake: `test_intake_keeps_the_fingerprint_of_pictures_only`, `test_a_file_named_as_a_picture_that_is_not_one_is_kept_without_a_fingerprint`.
- The rule on the values: `test_the_values_decide_once_the_pictures_are_near`, `test_a_list_with_one_row_changed_differs_in_that_row`, `test_two_different_receipts_from_one_app_are_not_flagged_at_the_chosen_distance`, `test_an_edited_copy_from_the_dev_set_is_near_and_differs_in_the_edited_value`.
- The check in `claims.run()`: `test_a_resaved_jpeg_of_a_png_is_the_same_receipt_sent_twice`, `test_an_edited_amount_is_a_near_copy_that_differs`, `test_two_different_receipts_from_one_app_are_not_flagged`, `test_two_pictures_far_apart_are_not_flagged_even_with_the_same_values`, `test_identical_bytes_are_a_duplicate_file_not_a_reused_picture`, `test_an_older_store_without_fingerprints_still_gets_the_check`, `test_a_changed_case_copy_is_not_fingerprinted_on_the_fly`, `test_a_rejected_reading_takes_its_picture_out_of_the_comparison`.
- Hindi and English screens: `test_the_same_receipt_in_another_language_is_another_screen_not_a_picture_sent_twice` (added after case 1 got its Hindi pictures).
- The cases: `test_case_5_raises_exactly_the_reused_pictures_its_truth_expects`, `test_case_5_fingerprints_are_kept_at_intake`, `test_the_check_changes_no_money`, `test_the_four_demo_cases_raise_no_reused_picture` (cases 1 to 4).

Test runs (full suite not run; second-reader tests deselected):
- Before integration: `test_picture_reused.py`, `test_claims.py`, `test_claims_check2.py`, `test_integrity.py`,
  `test_pipeline.py`, `test_case5_holds_and_links.py`: 125 passed, 3 deselected.
- After integration with the other features (bank hold check, UTR claimed twice, cross-case links and the Hindi
  reading): `test_picture_reused.py` (27), `test_claims.py`, `test_claims_check2.py`, `test_claims_utr_twice.py`,
  `test_integrity.py`, `test_pipeline.py`, `test_case5_holds_and_links.py`, `test_check_place.py`,
  `test_contracts.py`: 361 passed, 3 deselected. Before the script rule, case 1 failed two of them
  (`test_the_four_demo_cases_raise_no_reused_picture[1_simple]`,
  `test_a_clean_case_shows_no_check_before_or_after_approve`).
- A separate check recomputed the dev and unseen tables with the script's own functions and got the same numbers
  (truth values; the `--ocr` numbers were not re-run). It also checked `dhash` against an independent numpy version on
  all 204 dev pictures, with the same result.

## How the distance was tuned
The distance was tuned on dev pairs only, then scored once on unseen pairs, with `code/data/ocr/dhash_eval.py`. The
sets below are under `code/data/ocr/`. Every pair of pictures in a set is labelled from the truth files:
- re-saved: the same picture in another file (PNG, JPEG q90, WhatsApp-style JPEG q70), same values. The check should
  say "same".
- edited (one value): a copy with the amount or the UTR changed. The check should say "differs".
- two edits: two copies with different edits, so two values differ between them. Each is caught against the clean
  picture instead.
- dark twin: the same payment drawn again in dark mode, so a different picture of it. No check.
- other receipt: two different receipts, many with the same app layout. No check. These pairs are scored a second time
  with the second receipt given the first one's amount, as two real instalments of one amount would be.

Dev sets: `synth/tampered/dev` and `synth/dev` (216 pictures, 23,220 pairs), with values from the truth files (as if
read correctly):

| D | re-saved caught | edited caught | dark twin flagged | other receipt, fingerprint only | other receipt, full rule | same-amount test |
|---|---|---|---|---|---|---|
| 0 | 163/231 | 189/477 | 0/801 | 7/21,522 | 0/21,522 | 0/21,522 |
| 2 | 223/231 | 385/477 | 0/801 | 225/21,522 | 0/21,522 | 0/21,522 |
| 4 | 225/231 | 411/477 | 0/801 | 805/21,522 | 0/21,522 | 0/21,522 |
| 6 | 225/231 | 413/477 | 0/801 | 1,860/21,522 | 0/21,522 | 0/21,522 |
| 7 | 225/231 | 414/477 | 0/801 | 2,156/21,522 | 0/21,522 | 0/21,522 |
| **8** | **225/231** | **414/477** | **0/801** | **2,384/21,522** | **0/21,522** | **0/21,522** |
| 12 | 225/231 | 414/477 | 0/801 | 3,359/21,522 | 0/21,522 | 0/21,522 |
| 16 | 225/231 | 414/477 | 0/801 | 4,938/21,522 | 0/21,522 | 0/21,522 |

The script prints every distance from 0 to 16 and two more columns: two-edit pairs (0/189 at every distance) and
other-receipt pairs counted once per pair of receipts (0/618).

Fingerprint distances on dev: re-saved copies 0 to 4 bits, edited copies 0 to 7, dark twins all above 16, other
receipts from 0 bits up (7 pairs at 0, 54 at 1 or less).

Choice: D = 8. From 7 bits on, every dev copy the values can judge is caught. One more bit was added as a margin,
which costs nothing on dev: the full rule gives no false flag at any distance up to 16. The fingerprint alone would
flag 2,384 of 21,522 other-receipt pairs at 8 bits (11 %). The values comparison keeps those apart.

The time guard matters. Without it, the same-amount test would flag 1,963 of 21,522 other-receipt pairs at D = 8 (49
receipt pairs). With it, none.

With the values read by the app's OCR instead (`--ocr`: PaddleOCR in-process, then the field rules), at D = 8 on dev:
re-saved 225/231 flagged (225 said "same"), edited 367/477 flagged (355 said "differs"), other receipts 0/21,522, dark
twins 0/801. OCR leaves the time unread on the JPEG copies of the bank-transfer receipt, so the time guard leaves
their UTR edits unflagged (24 pairs).

## Measured results (unseen, scored once at D = 8)
Unseen sets: `synth/tampered/unseen` (from heldout3), `synth/heldout` and `synth/heldout4` (227 pictures, 25,651
pairs). These are measured results, not targets. All pictures are synthetic.

| values from | re-saved caught | edited caught | dark twin flagged | other receipt flagged | receipt pairs falsely flagged | same-amount test |
|---|---|---|---|---|---|---|
| truth file (read correctly) | 207/213 (97 %) | 432/495 (87 %) | 0/801 | 0/23,953 | 0/1,069 | 0/23,953 |
| app's OCR | 207/213 (205 said "same") | 407/495 (82 %; 401 said "differs") | 0/801 | 0/23,953 | 0/1,069 | 0/23,953 |

- False flags: 0 of 23,953 other-receipt pairs and 0 of 801 dark twins, with either value source. The fingerprint
  alone would have flagged 2,982 of the 23,953 (12 %).
- Unseen copies were farther apart than dev ones: edited copies up to 8 bits (3 pairs at 8), re-saved up to 7. Without
  the 1-bit margin those 3 would have been missed.
- Missed by design (truth values): the 6 re-saved chat pictures (no payment is read from them, so there is nothing to
  compare), and 63 UTR edits on the cropped picture (it shows a UTR but no amount, and a changed UTR alone cannot be
  told from another receipt).
- Missed because of OCR: 15 bank-transfer UTR edits (time not read on the JPEGs), 10 forwarded-picture edits, 2
  re-saved SMS that OCR read with another UTR (flagged as "differs", not "same"), and 6 edits read as the original
  value (flagged, but called "same").

On the cases (pipeline, shared OCR cache):
- Case 5: exactly the two checks its expected-checks file lists (resent copy "same", edited copy "differs" in amount).
  The edited copy is also a near copy of the resent JPEG; it is reported once, against the first picture.
- Cases 1 to 4: no `PICTURE_REUSED`. Case 1's English and Hindi V1 receipts are 0 bits apart with the same UTR and
  amount. They are not compared because they are read in different scripts (see `_script`); without that rule they
  gave a false "sent twice". Apart from them, the nearest pair is case 4's debit SMS and chat instruction, 10 bits
  apart.
- Time: `dhash` takes a median of 34 ms per picture (44 pictures, at most 160 ms), once, at intake.

## Limits
- The rule depends on what OCR reads. A misread value can turn "same" into "differs" (the officer then compares both
  and sees it), and a value not read gives no check.
- A UTR edit with the same amount is caught only when the time is read on both pictures (or other list rows match).
  An SMS shows only the date, so two real instalments of one amount on the same day, both SMS from one bank, would be
  flagged "differs" in the UTR. The check asks the officer to compare. It is a warning, never a decision.
- A copy edited in both UTR and amount is not caught against its original. It looks like another receipt.
- A crop, a different scroll position or a new screenshot of the same screen (another status bar) moves the
  fingerprint. This is not measured; the sets have no such pairs.
- The pairs are synthetic, made by `make_synth.py` and `make_tampered.py` (in `code/data/ocr/synth/`), with few
  layouts (12 kinds). The rates describe the rule on these pictures, not on real case material.
- The script rule knows only Devanagari, the one extra recognition model the app has
  (`devanagari_PP-OCRv5_mobile_rec`, used for Hindi). Two screens of one payment in two other languages that the main
  reader reads would still be flagged "sent twice". A Hindi copy of an English receipt with one value edited is not
  flagged by this check; `UTR_CLAIMED_TWICE` catches a changed amount under one UTR, not a changed UTR.
- Pictures are compared within one case only. The [cross-case links](cross-case-links.md) feature compares
  accounts, UPI IDs and UTRs, not fingerprints, so a picture reused in another case is not flagged by fingerprint.

## How to run its tests
From `code/`:
```
set PYTHONPATH=.
set PYTHONUTF8=1
..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_picture_reused.py tests/test_claims.py tests/test_claims_check2.py tests/test_integrity.py -k "not vlm and not second_reader"
```
The tuning table: `..\.venv\Scripts\python.exe data/ocr/dhash_eval.py` (add `--ocr` for the app's reading; the first
`--ocr` run reads every picture, about 6 s each). The unseen score: `--final`, once. A second run needs `--again`, and
the sets are then no longer unseen.
