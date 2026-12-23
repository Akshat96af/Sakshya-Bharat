# Scoreboard (measured)

Run 23 Dec 2026 17:21 IST on commit e8d8e91, offline, by `python -m sakshya_trail.score --write`. Each case is read from its folder; the only stand-in for the officer confirms the victim payments the tool proposed. Counts are right / out of; holds and shares count as right within Rs 1. Seconds are for files to split on this PC, with pictures already read once served from the OCR cache. Measured results only. Screenshot reading is also scored on its own sets of pictures in code/data/ocr (ocr_eval.py).

## Development cases (built and seen while the code was written: not blind)

| Development cases (not blind) | 1_simple | 2_mistakes_in_xl | 3_distorted_image | 4_messy_files | 5_holds_and_links | C01 | C01_SCREENS | C02 | D1_CLEAN | D2_GAP | SOP_ILL1 | SOP_ILL2 | All |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| file kinds | 13/13 | 12/12 | 8/8 | 12/12 | 11/11 | 4/4 | 9/9 | 11/11 | 11/11 | 10/10 | 4/4 | 6/6 | 111/111 |
| transfers found that are in the truth (precision) | 6/6 | 5/5 | 6/6 | 6/6 | 5/5 | 4/4 | 4/4 | 5/5 | 6/6 | 6/6 | 5/5 | 6/6 | 64/64 |
| truth transfers found (recall) | 6/6 | 5/6 | 6/6 | 6/6 | 5/5 | 4/4 | 4/4 | 5/5 | 6/6 | 6/6 | 5/5 | 6/6 | 64/65 |
| statement rows: class | 14/14 | 10/14 |  | 10/10 | 10/10 | 7/7 | 7/7 | 9/9 | 14/14 | 12/12 | 5/5 | 6/6 | 104/108 |
| parties: class and layer | 7/7 | 6/7 | 7/7 | 6/6 | 6/6 | 5/5 | 5/5 | 6/6 | 7/7 | 7/7 | 6/6 | 7/7 | 75/76 |
| victim payments proposed | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 3/3 | 5/5 | 28/28 |
| holds, sequence rule (to Rs 1) | 4/4 | 3/4 | 4/4 | 4/4 | 4/4 | 3/3 | 3/3 | 3/3 | 4/4 | 4/4 | 3/3 | 2/2 | 41/42 |
| shares, sequence rule (to Rs 1) | 2/2 | 0/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 3/3 | 5/5 | 26/28 |
| next-bank notices, sequence rule (up to, to Rs 1) |  |  |  | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 |  | 1/1 | 2/2 | 1/1 | 9/9 |
| where to act first, sequence rule (whole order) | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 12/12 |
| holds, pro-rata rule (to Rs 1) | 4/4 | 3/4 | 4/4 | 4/4 | 4/4 | 3/3 | 3/3 | 3/3 | 4/4 | 4/4 | 3/3 | 2/2 | 41/42 |
| shares, pro-rata rule (to Rs 1) | 2/2 | 0/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 3/3 | 5/5 | 26/28 |
| next-bank notices, pro-rata rule (up to, to Rs 1) |  |  |  | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 |  | 1/1 | 2/2 | 1/1 | 9/9 |
| where to act first, pro-rata rule (whole order) | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 12/12 |
| SOP Annexure V Ill. 1 reproduced (both rules) |  |  |  |  |  |  |  |  |  |  | 1/1 |  | 1/1 |
| SOP Annexure V Ill. 2 reproduced (both rules) |  |  |  |  |  |  |  |  |  |  |  | 1/1 | 1/1 |
| bank holds against the victim money (hold check) |  |  |  |  | 4/4 |  |  |  |  |  |  |  | 4/4 |
| planted problems caught |  |  |  | 12/12 | 1/1 | 1/1 | 3/3 | 3/3 |  | 1/1 |  |  | 21/21 |
| decoys left alone (no false alarm) |  |  |  | 3/3 |  |  |  | 1/1 |  |  |  |  | 4/4 |
| screenshot values read (UTR, amount, payer, payee, time) | 17/25 | 12/15 | 8/20 | 24/25 | 20/20 |  | 22/25 | 22/25 | 14/15 | 14/15 |  |  | 153/185 |
| sources of payments and checks that resolve to the file (sha256) | 27/27 | 24/24 | 28/28 | 45/45 | 41/41 | 20/20 | 23/23 | 23/23 | 25/25 | 24/24 | 13/13 | 21/21 | 314/314 |
| seconds to run the case (files to split) | 0.6 | 0.4 | 0.4 | 0.6 | 0.5 | 0.2 | 0.4 | 0.6 | 0.5 | 0.4 | 0.2 | 0.3 | 5.1 |

## Held-out cases (blind)

Not run here: no held-out case is in `code/data/heldout/`. Held-out cases are kept apart and run once; their counts are reported in their own table, never added to these.

## Notes

- 1_simple: 1 statement row(s) with no named other party (interest, cash at the counter) are not counted as transfers; their class is counted with the statement rows.
- 2_mistakes_in_xl: 1 statement row(s) with no named other party (interest, cash at the counter) are not counted as transfers; their class is counted with the statement rows.
- 3_distorted_image: 1 statement row(s) with no named other party (interest, cash at the counter) are not counted as transfers; their class is counted with the statement rows.
- 4_messy_files: 1 statement row(s) with no named other party (interest, cash at the counter) are not counted as transfers; their class is counted with the statement rows.
- C02: 1 statement row(s) with no named other party (interest, cash at the counter) are not counted as transfers; their class is counted with the statement rows.
- D1_CLEAN: 1 statement row(s) with no named other party (interest, cash at the counter) are not counted as transfers; their class is counted with the statement rows.
- D2_GAP: 1 statement row(s) with no named other party (interest, cash at the counter) are not counted as transfers; their class is counted with the statement rows.

## What was missed (development cases)

- 1_simple, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt.png payer: None, truth 'acct:0501'
- 1_simple, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt_hindi.png payer: None, truth 'acct:0501'
- 1_simple, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt_hindi.png payee: None, truth 'eleven.99@okicici'
- 1_simple, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt_hindi.png time: None, truth '2026-12-09T10:12:00+05:30'
- 1_simple, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_sms_hindi.png UTR: None, truth 'HDFCN26343000502'
- 1_simple, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_sms_hindi.png payer: None, truth 'acct:0502'
- 1_simple, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_sms_hindi.png payee: None, truth 'acct:000601'
- 1_simple, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_sms_hindi.png time: None, truth '2026-12-09T10:41:00+05:30'
- 2_mistakes_in_xl, truth transfers found (recall): UTR 634218000888 payer.0888@okicici -> 999200000602 1,500.00
- 2_mistakes_in_xl, statement rows: class: statements/M2_canara.xlsx row 2: not read, truth genuine
- 2_mistakes_in_xl, statement rows: class: statements/M2_canara.xlsx row 3: not read, truth trail
- 2_mistakes_in_xl, statement rows: class: statements/M2_canara.xlsx row 4: not read, truth trail
- 2_mistakes_in_xl, statement rows: class: statements/M2_canara.xlsx row 5: not read, truth trail
- 2_mistakes_in_xl, parties: class and layer: payer.0888@okicici: not found, truth genuine layer None
- 2_mistakes_in_xl, holds, sequence rule (to Rs 1): 999200000602: 9,000.00 ceiling, truth 9,000.00 exact
- 2_mistakes_in_xl, shares, sequence rule (to Rs 1): V1: 28,000.00
- 2_mistakes_in_xl, shares, sequence rule (to Rs 1): V2: 15,500.00
- 2_mistakes_in_xl, holds, pro-rata rule (to Rs 1): 999200000602: 9,000.00 ceiling, truth 9,000.00 exact
- 2_mistakes_in_xl, shares, pro-rata rule (to Rs 1): V1: 26,100.00
- 2_mistakes_in_xl, shares, pro-rata rule (to Rs 1): V2: 17,400.00
- 2_mistakes_in_xl, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt_blurred.jpg payer: None, truth 'acct:0501'
- 2_mistakes_in_xl, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_fund_transfer_lowres.jpg payer: None, truth 'acct:0502'
- 2_mistakes_in_xl, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_fund_transfer_lowres.jpg time: None, truth '2026-12-09T10:41:00+05:30'
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt_photo_of_screen.jpg payer: None, truth 'acct:0501'
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_fund_transfer_shadow_skew.jpg time: None, truth '2026-12-09T10:41:00+05:30'
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt_pixelated.jpg UTR: None, truth '634310120501'
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt_pixelated.jpg amount: None, truth 4500000
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt_pixelated.jpg payer: None, truth 'acct:0501'
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt_pixelated.jpg payee: None, truth 'eleven.99@okicici'
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt_pixelated.jpg time: None, truth '2026-12-09T10:12:00+05:30'
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/unreadable image.png UTR: None, truth '634310120501'
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/unreadable image.png amount: None, truth 4500000
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/unreadable image.png payer: None, truth 'acct:0501'
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/unreadable image.png payee: None, truth 'eleven.99@okicici'
- 3_distorted_image, screenshot values read (UTR, amount, payer, payee, time): screenshots/unreadable image.png time: None, truth '2026-12-09T10:12:00+05:30'
- 4_messy_files, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_payment_not_in_trail.png payer: None, truth 'acct:0502'
- C01_SCREENS, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_photo.jpg payer: None, truth 'acct:0101'
- C01_SCREENS, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_failed_attempt.png payer: None, truth 'acct:0101'
- C01_SCREENS, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_payment_not_in_trail.png payer: None, truth 'acct:0102'
- C02, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt.png payer: None, truth 'acct:0301'
- C02, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_failed_attempt.png payer: None, truth 'acct:0301'
- C02, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_payment_not_in_trail.png payer: None, truth 'acct:0302'
- D1_CLEAN, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt.png payer: None, truth 'acct:0501'
- D2_GAP, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt.png payer: None, truth 'acct:0501'
