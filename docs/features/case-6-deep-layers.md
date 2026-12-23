# Case 6: deep layers (`6_deep_layers`)

## What it does
Cases 1 to 5 have at most three mule layers, no loop, no money paid back to a victim and no exit other than ATM. Case 6 is a small case that has all of these. Its trail drawing has 10 boxes (the website draws a whole trail only up to 12):
- **3 victims** of a fake stock-trading group (a WhatsApp "investment club" with a trading app): V1 (SBI 999100000505) Rs 45,000, V2 (HDFC 999100000506) Rs 30,000, V3 (ICICI 999100000507) Rs 10,000, all on 12 Dec 2026.
- **5 mule accounts in 4 layers:**
  - M1 (Indian Bank 999200000801, layer 1) receives from all three victims;
  - M1 fans out to M2 (IndusInd 999200000802) and M3 (Canara 999200000803), layer 2;
  - M2 and M3 both send to M4 (Federal 999200000804), layer 3 (fan-in);
  - M4 sends to M5 (Bandhan 999200000805), layer 4.
- **2 exits, neither of them ATM:** M5 cashes out Rs 17,000 by AePS at an agent; M3 pays Rs 6,000 to a jeweller by POS (end use).
- **A loop:** M4 sends Rs 4,000 back to M2.
- **Money paid back to a victim:** M1 sends V1 Rs 5,000 "profit" (the lure) before V2 and V3 pay. V1's net loss is Rs 40,000.
- **M5 has no statement:** its hold is a ceiling ("up to"), with a next-bank notice for the Rs 30,000 that arrived.
- **Mixed files:**
  - statements: M1 a text PDF, M2 an XLSX, M3 and M4 CSVs;
  - one trail report per complaint (3);
  - 3 complaint PDFs;
  - 3 pictures. V2's SMS shows UTR 634912100536, one digit off the bank's 634912100506.
- **A three-day gap between documents:** M4's statement debits the payment to M5 on 12 Dec at 15:10; the trail report prints it on 15 Dec at 11:20.

FIR 0308/2026, acknowledgement numbers 31511260000505 to 31511260000507. No account, UTR or acknowledgement number is shared with cases 1 to 5. All data is synthetic.

### Where the case waits
The case is not in `code/data/cases/`. It is in `code/data/incoming/6_deep_layers/` (complaints, statements, trail_report, screenshots), and that folder has no `case_meta.json`. To open it, the officer clicks "Open a new case" on the website, picks this folder in the browser's folder picker and types the FIR details. The website then writes `case_meta.json` and copies the files into `data/cases/`. The values to type are in `code/data/truth/6_deep_layers.case_meta.json`, a valid `CaseMeta`:
- FIR 0308/2026, dated 2026-12-18;
- the same synthetic police station, district, state and IO as case 5;
- sections 318(4) BNS and 66D IT Act;
- the three acknowledgement numbers;
- display name "6th deep layers: four layers of mule accounts, a loop, a refund and two exits, FIR 0308/2026".

`.gitattributes` keeps `code/data/incoming/**` byte for byte, as it does `code/data/cases/**`, so an opened case keeps the SHA-256 values its truth files expect.

## Holds and shares (worked by hand; the engine agrees to the paisa)
Victim money goes out first and the holder's own money last. The sequence rule takes the most recent victim money first. The refund leaves M1 before V2 and V3 pay, so under both rules it is V1's money.

| Account | Hold | Sequence (per victim) | Pro-rata (per victim) |
|---|---|---|---|
| M1 999200000801 | Rs 24,000 exact | V1 24,000 | V1 12,000, V2 9,000, V3 3,000 |
| M2 999200000802 | Rs 12,000 exact | V1 2,000, V2 10,000 | V1 6,000, V2 4,500, V3 1,500 |
| M3 999200000803 | Rs 6,000 exact | V1 6,000 | V1 3,000, V2 2,250, V3 750 |
| M4 999200000804 | Rs 2,000 exact | V2 2,000 | V1 1,000, V2 750, V3 250 |
| M5 999200000805 | up to Rs 13,000 (ceiling; notice for Rs 30,000) | V2 12,000, V3 1,000 | V1 6,500, V2 4,875, V3 1,625 |

| Shares (exact holds) | V1 | V2 | V3 |
|---|---|---|---|
| Sequence | Rs 32,000 | Rs 12,000 | Rs 0 |
| Pro-rata | Rs 22,000 | Rs 16,500 | Rs 5,500 |

Where to act first (largest amount first): M1, M5, M2, M3, M4. Every rupee is accounted for: Rs 85,000 paid in = Rs 5,000 paid back + Rs 23,000 cashed out + Rs 44,000 in exact holds + Rs 13,000 under the ceiling. The step-by-step working is in the builder's docstring.

## Planted checks: what fires today
| Planted | What the engine raises | Fires |
|---|---|---|
| M4 to M5: statement 12 Dec, trail report 15 Dec | `TIME_GAP` (warn) on UTR 434915100845, citing `statements/M4_federal.csv` and the trail report for ack 31511260000505 | yes |
| M5 has no statement | `REPORT_ROW_NO_STATEMENT` (warn) on M5's AePS row. The payment into M5 is in M4's statement, so it is joined and gets no such check. | yes |
| V2's SMS with the UTR one digit off | `CLAIM_NOT_FOUND` (warn): "this payment is not in the trail yet" | yes |
| The loop M4 to M2 | `LOOP_DETECTED` is in CONTRACTS, but no module raises it. The split follows the loop: M2's hold includes the money that came back. | no |
| M1 pays V1 back | `PAID_BACK_TO_VICTIM`: no module raises it. M1's row gets the category `paid_back_to_victim`, and the split takes the money out as "paid back, not held". | no |
| The near-miss UTR | `UTR_NEAR_MISS`: no module raises it. A near miss between a statement and a trail report was deliberately not planted: the rows would not join (the join needs an exact UTR), so one payment would be counted twice. | no |

No other warn or serious check is raised: no `NOT_IN_REPORT`, no `PICTURE_REUSED`, no editing signs, no `OCR_LOW_CONFIDENCE`.

## Engine findings (reported, not fixed)
- **Net loss after a refund.** `trail._victim_records` sets `loss_net_paise` to the gross loss and `already_restored_paise` to 0. The engine therefore shows V1's net loss as Rs 45,000; the truth file says Rs 40,000. No share in this case reaches the net loss, so no share is capped wrongly here. It would matter when a refunded victim's traced money exceeds their real net loss.
- **A picture's time read as midnight.** `ocr._find_ts` returns 00:00 when it reads a date but no time. On V2's SMS, OCR read "11:1O", so the time is stored as 12 Dec 00:00 instead of being left unread. The CLAIM_NOT_FOUND message then says "at 00:00 on 12 Dec 2026". A picture with no UTR is matched by time within 10 minutes, so a wrong time could miss its payment. The test records this as a strict `xfail`.
- **No check for loops, refunds or near-miss UTRs.** These three codes are in CONTRACTS, but nothing raises them (see above).

## Where the code is
- `code/data/build_deep_layers_case.py`: builds the incoming folder and the truth files with fixed dates and seed 6. Run from `code/`: `python data/build_deep_layers_case.py`. Main parts:
  - `build(incoming, truths)`: writes everything;
  - `_layers()`: the trail-report rows;
  - `pictures()`: the three screenshots;
  - `case_meta()`: the officer's FIR details;
  - `_expected_checks()`: the expected checks;
  - `HOLDS`, `COMPOSITION`, `SHARES`: the hand-worked answers.
  It reuses the case 5 helpers (`build_handmade_cases`, `build_test_sets`, `pdfmake`, `build_case_screenshots`) and adds no dependency.
- `code/data/incoming/6_deep_layers/`: the case files.
- `code/data/truth/6_deep_layers.json` (TruthFile), `.sources.json`, `.expected_checks.json`, `.case_meta.json`, and `screens/6_deep_layers.json`.
- `code/tests/test_case6_deep_layers.py`: the tests.

## How to run
From `code/`, with `SAKSHYA_VLM=off`:
- `python data/build_deep_layers_case.py` rebuilds the case. It gives the same bytes on every run.
- `pytest -q tests/test_case6_deep_layers.py` copies the incoming folder and the officer's `case_meta.json` into a temporary cases folder and runs the pipeline. The tests check that:
  - the rebuild is byte for byte;
  - the case waits in incoming with no meta, and its FIR, acknowledgement numbers and accounts are not in cases 1 to 5;
  - the truth files are valid and the hand-worked numbers add up;
  - the trail has 10 boxes, with mule layers 1, 2, 2, 3, 4;
  - holds, composition per victim, shares and notices are right under both rules, with no serious check;
  - the three planted checks fire, and nothing else at warn;
  - the loop and the refund are followed;
  - the picture values read right or stay unread;
  - the SMS time is read or left unread: a strict `xfail` (engine finding above).

## Measured (23 Dec)
- `test_case6_deep_layers.py`: 9 passed, 1 xfailed. `test_case5_holds_and_links.py`: 7 passed.
- Scorer (`score.run_case` on an opened copy):
  - file kinds 13/13; transfers 10/10 both ways; statement rows 16/16; parties 8/8; victim payments 3/3;
  - holds 5/5, shares 3/3, notices 1/1 and the action order right under both rules;
  - planted problems 3/3;
  - screenshot values 12/15: the receipts' payer "SBI •••• 0505" and "ICICI Bank ••• 0507" read as two pieces and are left unread, and the SMS time is wrong (above).

## Limits
- The case is data only. It adds no check code and changes no engine code.
- Once the case is opened into `data/cases/`, `data/ocr/make_script_hints.py` can record its pictures. Until then the app runs the Hindi check on them once.
