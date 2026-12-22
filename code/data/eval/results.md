# Scoreboard (measured)

Run 19 Dec 2026 16:51 IST on commit a1ebec1, offline, by `python -m sakshya_trail.score --write`. Each case is read from its folder; the only stand-in for the officer confirms the victim payments the tool proposed. Counts are right / out of; holds and shares count as right within Rs 1. Seconds are for files to split on this PC, with pictures already read once served from the OCR cache. Measured results only: targets are in the plan, not here. Screenshot reading is also scored on its own sets of pictures, development and held-out apart, in `context/research/2026-12-19_ocr-stability-and-scores.md`.

## Development cases (built and seen while the code was written: not blind)

| Development cases (not blind) | C01 | C01_SCREENS | C02 | SOP_ILL1 | SOP_ILL2 | All |
|---|---|---|---|---|---|---|
| file kinds | 4/4 | 9/9 | 11/11 | 4/4 | 6/6 | 34/34 |
| transfers found that are in the truth (precision) | 4/4 | 4/4 | 5/5 | 5/5 | 6/6 | 24/24 |
| truth transfers found (recall) | 4/4 | 4/4 | 5/5 | 5/5 | 6/6 | 24/24 |
| statement rows: class | 7/7 | 7/7 | 9/9 | 5/5 | 6/6 | 34/34 |
| parties: class and layer | 5/5 | 5/5 | 6/6 | 6/6 | 7/7 | 29/29 |
| victim payments proposed | 2/2 | 2/2 | 2/2 | 3/3 | 5/5 | 14/14 |
| holds, sequence rule (to Rs 1) | 3/3 | 3/3 | 3/3 | 3/3 | 2/2 | 14/14 |
| shares, sequence rule (to Rs 1) | 2/2 | 2/2 | 2/2 | 3/3 | 5/5 | 14/14 |
| next-bank notices, sequence rule (up to, to Rs 1) | 1/1 | 1/1 | 1/1 | 2/2 | 1/1 | 6/6 |
| where to act first, sequence rule (whole order) | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 5/5 |
| holds, pro-rata rule (to Rs 1) | 3/3 | 3/3 | 3/3 | 3/3 | 2/2 | 14/14 |
| shares, pro-rata rule (to Rs 1) | 2/2 | 2/2 | 2/2 | 3/3 | 5/5 | 14/14 |
| next-bank notices, pro-rata rule (up to, to Rs 1) | 1/1 | 1/1 | 1/1 | 2/2 | 1/1 | 6/6 |
| where to act first, pro-rata rule (whole order) | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 5/5 |
| SOP Annexure V Ill. 1 reproduced (both rules) |  |  |  | 1/1 |  | 1/1 |
| SOP Annexure V Ill. 2 reproduced (both rules) |  |  |  |  | 1/1 | 1/1 |
| planted problems caught | 1/1 | 3/3 | 3/3 |  |  | 7/7 |
| decoys left alone (no false alarm) |  |  | 1/1 |  |  | 1/1 |
| screenshot values read (UTR, amount, payer, payee, time) |  | 22/25 | 21/25 |  |  | 43/50 |
| sources of payments and checks that resolve to the file (sha256) | 20/20 | 23/23 | 26/26 | 13/13 | 21/21 | 103/103 |
| seconds to run the case (files to split) | 0.4 | 0.6 | 1.1 | 0.4 | 0.4 | 2.9 |

## Held-out cases (blind)

Not run here: no held-out case is in `code/data/heldout/` in this clone. Role D keeps those cases apart and runs them once; their counts are reported in their own table, never added to these.

## Notes

- C02: 1 statement row(s) with no named other party (interest, cash at the counter) are not counted as transfers; their class is counted with the statement rows.

## What was missed (development cases)

- C01_SCREENS, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_photo.jpg payer: None, truth 'acct:0101'
- C01_SCREENS, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_failed_attempt.png payer: None, truth 'acct:0101'
- C01_SCREENS, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_payment_not_in_trail.png payer: None, truth 'acct:0102'
- C02, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_receipt.png payer: None, truth 'acct:0301'
- C02, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_fund_transfer.png amount: 200, truth 2000000
- C02, screenshot values read (UTR, amount, payer, payee, time): screenshots/V1_failed_attempt.png payer: None, truth 'acct:0301'
- C02, screenshot values read (UTR, amount, payer, payee, time): screenshots/V2_payment_not_in_trail.png payer: None, truth 'acct:0302'
