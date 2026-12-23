# Case 7: a mule's line-printer statement (`7_printout_mule`)

## What it does
On 23 Dec 2026 the judges handed out one mule account's Bank of India "SWEEP FACILITY ACCOUNTS STATEMENTS" print and said a different statement will be given for the on-spot results. That file names a real person and is not in the repo. Case 7 puts its layout into a small trail so the whole path can be tested: read the print, find the victims' money among hundreds of other rows, follow it to the next accounts and work out the holds.

The trail drawing has 8 boxes (the website draws a whole trail only up to 12):
- **3 victims** of a part-time "task job" scam on Telegram and WhatsApp, all paying M1 by UPI:
  - V1 (SBI 999100000508): Rs 60,000 on 15 Dec 2026;
  - V2 (HDFC 999100000509): Rs 40,000 on 15 Dec;
  - V3 (ICICI 999100000510): Rs 50,000 on 16 Dec.
- **M1** (Bank of India 999200000901, layer 1). Its statement uses the judges' print layout:
  - 17 pages, 439 rows, dates only (no times);
  - each row on 2 or 3 printed lines; Debit and Credit split into Normal and Sweep columns; balances in Indian grouping with Cr/Dr;
  - the victims' three payments and M1's two IMPS payouts (UTR in the narration) are 5 of the 439 rows.
- **M1 pays on by IMPS:**
  - to M2 (Bank of Baroda 999200000902, layer 2, CSV statement): Rs 50,000. M2 takes Rs 30,000 from an ATM (BARB0712, Haridwar).
  - to M3 (Kotak Mahindra Bank 999200000903, layer 2, XLSX statement): Rs 60,000. M3 sends Rs 45,000 to M4.
- **M4** (Punjab National Bank 999200000904, layer 3) has no statement. Its hold is a ceiling ("up to"), with a next-bank notice.

M1's other 434 rows are the holder's own money and other senders' money. They copy what the judges' file shows:
- from 10 Aug to 14 Dec, before any victim money:
  - four test pings of Rs 10-11;
  - three bursts of small UPI credits from many senders, paid out by IMPS and NEFT whenever the balance passes a threshold;
  - one payout that overdraws the account: 18 balances print Dr until credits repay the bank;
  - an IMPS payout that comes back the next day (REV/IMPSUAIB, same UTR), then an A01IMPSREV credit;
  - two UPI returns (E01UPI) and the quarter's interest (SBInt.Pd).
- on 15 and 16 Dec: small UPI credits keep arriving around the five trail rows. There is no other debit.
- from 17 to 21 Dec: credits only. The bank marked a debit freeze after the complaints.

FIR 0309/2026, acknowledgement numbers 31511260000508 to 31511260000510. No account, UTR, acknowledgement number or FIR is shared with cases 1 to 6. All data is synthetic.

### Where the case waits
The case waits in `code/data/incoming/7_printout_mule/` (complaints, statements, trail_report), like case 6. That folder has no `case_meta.json`: the officer picks the folder in the website's "Open a new case", types the FIR details, and the website writes it. The values to type are in `code/data/truth/7_printout_mule.case_meta.json`:
- FIR 0309/2026, dated 2026-12-19;
- the same synthetic police station, district, state and IO as cases 5 and 6;
- display name "7th printout mule: a bank's line-printer statement hides three victims' money, FIR 0309/2026".

M1's print has its own answer key, `code/data/truth/7_printout_mule.m1_rows.json`. For every row it gives:
- date, full particulars, kind and direction;
- amount and running balance in paise (a Dr balance is negative);
- UTR or reference, and the other party as printed;
- the page the row starts on, and its printed line on that page;
- its class: trail, genuine or unrelated.

The case truth file cannot hold M1's rows. The scorer names a statement row by file and line only, and a 17-page print repeats every line number. So the truth file's `row_classes` lists only M2's and M3's rows.

## Holds and shares (worked by hand)
The split's rules (`split/engine.py`):
- every debit takes victim money first, then other money, then the holder's own money last;
- the sequence rule takes the most recent victim money first;
- the pro-rata rule shares each debit among the victims in proportion to what each has in the account.

Before 15 Dec M1 holds only its own money, and the overdraft is repaid by then. Credits from unknown senders after V1's payment are other money and are never given to a victim. Only the six trail payments and M2's ATM withdrawal move victim money.

| Account | Hold | Sequence (per victim) | Pro-rata (per victim) |
|---|---|---|---|
| M1 999200000901 | Rs 40,000 exact | V1 40,000 | V1 12,000, V2 8,000, V3 20,000 |
| M2 999200000902 | Rs 20,000 exact | V1 10,000, V2 10,000 | V1 12,000, V2 8,000 |
| M3 999200000903 | Rs 15,000 exact | V1 10,000, V3 5,000 | V1 4,500, V2 3,000, V3 7,500 |
| M4 999200000904 | up to Rs 45,000 (ceiling; notice for Rs 45,000) | V3 45,000 | V1 13,500, V2 9,000, V3 22,500 |

| Shares (exact holds) | V1 | V2 | V3 | Cashed out (ATM) |
|---|---|---|---|---|
| Sequence | Rs 60,000 | Rs 10,000 | Rs 5,000 | V2 30,000 |
| Pro-rata | Rs 28,500 | Rs 19,000 | Rs 27,500 | V1 18,000, V2 12,000 |

Under the sequence rule all of V1's Rs 60,000 is still held (Rs 40,000 in M1, Rs 10,000 each in M2 and M3). Each payout from M1 took the most recent victim's money first and only then V1's, and the later debits at M2 and M3 again took the most recent victim's money, so V1's part stayed where it landed.

Where to act first (largest amount first, ceilings included): M4, M1, M2, M3.

Every rupee is accounted for: Rs 1,50,000 paid in = Rs 30,000 cashed out + Rs 75,000 in exact holds + Rs 45,000 under the ceiling. The step-by-step working is in the builder's docstring.

## Expected checks (`data/truth/7_printout_mule.expected_checks.json`)
| Planted in the print | Check | Severity |
|---|---|---|
| The payout of 19 Nov overdraws M1 (Dr stretch) | `OVERDRAFT`, once per rule | info |
| 139 credits from other senders after V1's payment (Rs 1,76,894.18) | `OTHER_MONEY` on M1 | warn |
| 14 own payouts before the fraud; the reversed one moves no money | `NOT_IN_REPORT`, 13 checks | warn |
| The A01IMPSREV credit gives back no payout printed in the statement | `REVERSAL_UNPAIRED` | warn |

Also expected:
- `REVERSED_OR_FAILED` (info) for the REV/IMPSUAIB pair;
- `LAYER_INFERRED` (info) for the 13 payees the print does not name;
- one `TIE_ORDER_CHANGES_SHARE` info line per rule. One day's rows share a date, but no trail row sits next to another, so no share changes.

Not expected: `BALANCE_GAP`, a `TIE_ORDER_CHANGES_SHARE` warning, `REPORT_ROW_NO_STATEMENT` (the payment into M4 is in M3's statement), or any serious check.

## Measured (23 Dec, with the printout reader `sakshya_trail/printout.py` and this case)
Pipeline on an opened copy (`tests/test_case7_printout.py`), with `SAKSHYA_VLM=off`. All of these match the truth:
- **M1's print is read row for row:**
  - read as a statement (layout `known:pdf_printout`), 439/439 rows;
  - every row's date, direction, amount and balance match the answer key, including the 18 Dr balances;
  - the five trail UTRs are read;
  - opening Rs 0 and closing Rs 2,48,652.57 exact.
- **Trail:**
  - the six trail payments are joined with the right accounts and amounts;
  - M1 to M4 are mule accounts at layers 1, 2, 2 and 3; `atm:BARB0712` is the cash-out point.
- **Money:** holds, per-victim composition, shares and the notice are exact to the paisa under both rules.
- **Checks:**
  - warnings: `NOT_IN_REPORT` 13, `OTHER_MONEY` (139 credits, Rs 1,76,894.18), `REVERSAL_UNPAIRED` 1, and nothing else;
  - info: `OVERDRAFT`, `REVERSED_OR_FAILED`, `LAYER_INFERRED` 13, `TIE_ORDER_CHANGES_SHARE` ("8 more pairs ... were not tried");
  - no serious check.
- **Time:** about 14 s for the whole case.
- **Scorer** (`score.run_case` on an opened copy): every count is complete:
  - file kinds 9/9; transfers 6/6 both ways; statement rows 4/4 (M2 and M3 only, see above); parties 7/7;
  - victim payments 3/3; holds 4/4, shares 3/3, notice 1/1 and the action order under both rules;
  - planted problems 4/4; sources 753/753 resolve to their files.
  - The 432 rows of M1 that name no account of the case are not counted as transfers.

Before the printout reader was added, the same case gave:
- M1's print as `other` (`FILE_KIND_UNSURE`), with 0 of its rows read;
- M1 as a ceiling (notice Rs 1,50,000), with three `REPORT_ROW_NO_STATEMENT` warnings;
- sequence shares of V1 20,000, V2 10,000 and V3 5,000.

## Where the code is
- `code/data/build_case7_printout.py` builds the incoming folder and the truth files (seed 7, fixed dates). Run it from `code/`: `python data/build_case7_printout.py`. Main parts:
  - `m1_builder()`: M1's rows. It uses `build_onspot_statement.Builder`'s row helpers and places the trail rows. That file is imported, not changed;
  - `m1_statement()`: draws the print with `Builder.lines()` and `build_onspot_statement.pdf()`, and writes the answer key;
  - `_layers()`: the trail-report rows;
  - `case_meta()`: the FIR details;
  - `_expected_checks()`: the expected checks;
  - `HOLDS`, `COMPOSITION`, `SHARES`, `CASHED`, `NOTICE`: the hand-worked answers.
  - No new dependency.
- `code/data/incoming/7_printout_mule/`: the case files.
- `code/data/truth/7_printout_mule.json` (TruthFile), plus `.sources.json`, `.expected_checks.json`, `.case_meta.json` and `.m1_rows.json` (M1's answer key).
- `code/tests/test_case7_printout.py`: the tests.

## How to run
From `code/`, with `SAKSHYA_VLM=off`:
- `python data/build_case7_printout.py` rebuilds the case. It gives the same bytes on every run.
- `pytest -q tests/test_case7_printout.py` (13 test functions; the split-engine test runs once per rule) checks that:
  - the rebuild is byte for byte;
  - the case waits in incoming with no meta, and none of its identifiers are in cases 1 to 6;
  - the truth files are valid;
  - the print has the judges' layout (every row's first line and balance line, checked in the PDF's text layer too);
  - every balance in the print follows from the amounts;
  - victim money is in M1 only between the trail rows;
  - the hand-worked numbers add up;
  - the split engine, fed every row of the three statements directly, gives the hand-worked holds, composition, shares, cash-outs and notice under both rules (this needs no reader);
  - the pipeline on an opened copy reads the print row for row, draws the 8 named boxes in their layers, gives the same holds and shares, and raises the planted checks and no other warning;
  - the whole trail is drawn at once (`app.graph.too_large` is false).

## Limits
- The case is data only. It adds no check code and changes no engine code.
- The trail is small and the print is a look-alike. The judges' next statement will have its own bank's layout. This case shows that the trail is found once a print is read; it does not show that every bank's print can be read.
- M1's other 434 rows add 433 more parties: 420 credit senders and 13 payees. The print names none of them by account, so the drawing leaves them out and the whole trail draws as 8 boxes. `app.graph.too_large` counts only the boxes drawn, not every party in the payments (441), so the site shows the whole trail at once.
- The victims' money never mixes with another debit in M1. A payout to an unnamed payee while victim money is in the account would need a ceiling at an unnamed account; this case does not cover that.
