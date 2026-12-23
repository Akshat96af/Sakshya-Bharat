# Cross-case warning (`ACCOUNT_IN_OTHER_CASE`)

## What it does
One mule account is often used against many victims, and each victim's complaint can end up in a different case. The tool tells the officer when an account, UPI ID or UTR of this case is also in another case on the same computer.

- **Warning:** a full account number, UPI ID or UTR found in another case raises `ACCOUNT_IN_OTHER_CASE` (warn). There is one check per identifier, naming every other case, its FIR and what the identifier is there (for example "mule account 999200000603").
- **Same complaints:** two cases that share an NCRP acknowledgement number hold the same complaints (the same fraud read again, or a complaint taken in twice). They get one info line, "Case X holds the same complaints (ack ...)", and no warning per account between them. The line points to where this case holds those numbers (the complaint file's reading and the trail-report rows of each shared acknowledgement number), so it shows on those files in Files and Readings.
- **Masked numbers:** a match on bank and last 4 digits only, where at least one side is a masked number (XXXXXX0603), is info: "possible, a masked number". Two different full numbers that end alike are not linked.
- **Not linked:** accounts of wallets, merchants and cash-out points, which many unrelated cases share.
- The check only flags. No money figure, hold or share changes.

## Where the code is
- `code/sakshya_trail/crosscase.py` (new):
  - `index_case(store)`: writes the case's identifiers into `index.sqlite` in the same runs folder as the case stores, replacing what the case had there;
  - `find_links(store)`: the checks for this case (not stored);
  - `run(store)`: both, stored as the case's checks in group `crosscase`. If the index cannot be read or written, the result is one warn `MODULE_ERROR`; the case still runs;
  - `rebuild(runs_dir, from_dir=None)`: empties the index and indexes every case store found directly in a folder (subfolders such as `runs/_earlier` are skipped);
  - `also_in(checks)`: entity -> other cases, for the website's mark.
  - Table `ids(kind, value, case_id, entity_id, role)`, with kinds `account` (digits only, 9 digits or more), `account_end` (bank + last 4), `upi` (lower case) and `utr` (upper case); table `cases(case_id, fir, acks)`.
  - Runnable check: `python -m sakshya_trail.crosscase [RUNS_DIR]` rebuilds the index of a runs folder and prints each case's links.
- `code/sakshya_trail/pipeline.py`: `recompute()` calls `crosscase.run(store)` after the split and the bank hold check; the split's process-log line says how many links were found ("Other cases: ...").
- `code/web/server.py`:
  - `index_every_case()`: the start-up scratch read of every case also builds the real index from those reads, so a case shows its links the first time it is opened;
  - `reset_cases()`: Developer Reset sets every case's work aside and builds the index again from the cases in the case folder, so no stale link remains;
  - the trail graph's boxes and the Readings statement panel carry `also` (the other cases).
- `code/web/static/app.js`, `site.css`: "Also in case 1_simple +3" in the trail box, and "Also in case 1_simple (FIR 0304/2026), ..." under the account's facts in Readings. Each case name is a link that opens that case. A masked match says "Possibly in case ... (a masked number)".

## What the officer sees
On case 5 (`5_holds_and_links`), the first time it is opened:
- one warning: "Account 999200000603 (Yes Bank) is also in 4 other cases: 1_simple (FIR 0304/2026, mule account 999200000603); 2_mistakes_in_xl ...; 3_distorted_image ...; 4_messy_files .... No NCRP acknowledgement number is shared with them.";
- on the Yes Bank ...0603 box in the trail and under the S_yes.csv statement in Readings: "Also in case 1_simple ...".

On cases 1 to 4: the same warning back (account 999200000603 in 5_holds_and_links), and three info lines, one per other demo case, such as "Case 2_mistakes_in_xl (FIR 0305/2026) holds the same complaints (ack 31511260000501, 31511260000502) ...".

## Check codes and papers
`ACCOUNT_IN_OTHER_CASE` (already in CONTRACTS, stage split): warn for a full match, info for same complaints and masked matches. No new code, field or paper. `observed` carries `match` (full, same_complaints or masked) and `other` (case, FIR, entity, role). Full and masked matches also carry `kind` and `value`; a same-complaints line carries `acks`.

## How it was tested
`code/tests/test_crosscase.py` (11 tests, written before the code):
- two temporary cases sharing an account written two ways (`999200000603` and `9992-0000-0603`) each get one warning naming the other case and its FIR;
- a shared UPI ID (in any letter case) or UTR is also a warning;
- cases sharing an acknowledgement number get one info line and no warning, even though they share two accounts and a UTR;
- a masked number with the same bank and last 4 digits is info only, in both cases; two different full numbers ending alike are not linked;
- a wallet account shared by two cases is not linked;
- re-indexing a case drops identifiers it no longer has; `rebuild` skips `runs/_earlier` and leaves no stale link;
- the five demo cases through the pipeline: case 5's account S links to cases 1 to 4 as `5_holds_and_links.expected_checks.json` says; case 1 gets the link back and one info line for each of cases 2 to 4, each pointing to its complaint file and trail-report rows and shown on a file of the case; case 1's holds are the same before and after;
- the website: after `fresh_start`, the first open of case 5 shows the warning, and the trail box and Readings carry "also"; after a case folder is removed and Reset runs, case 5 shows no cross-case line.

## Measured results
Measured on the five demo cases on this PC with a warm reading cache; not targets.
- Tests: `test_crosscase.py`, `test_pipeline.py`, `test_web.py`, `test_check_place.py`, `test_case5_holds_and_links.py` with `-k "not vlm and not second_reader"`: 61 passed. The full suite and the second-reader tests were not run.
- After integration with the [bank hold check](bank-hold-check.md) and [account behaviour](account-behaviour.md): the same files plus `test_holdcheck.py` and `test_behaviour.py`: 99 passed.
- Links on the five cases: case 5 has one warning (S against cases 1 to 4) and no info line; cases 1 to 4 have one warning each (S in case 5) and three same-complaint info lines each. No other link.
- Time: rebuilding the index of five cases and finding every link took 0.27 s; one recompute of case 1 with the index took 0.42 s. Developer Reset read every case again for the index in 12 to 14 s for the five cases, from the reading cache. Reset now also sets the reading cache aside, so every picture is read again and Reset takes about as long as the website's first start; that time was not measured here.
- Website (scratch copy on port 8512): the "Also in case" line shows under S_yes.csv in Readings on the first open; the trail box of Yes Bank ...0603 shows "Also in case 1_simple +3"; a case link opens that case.

## Limits
- Links are found when a case is recomputed. The website indexes every case at start-up and at Reset; a case recomputed before another case changes learns of the change at its next recompute.
- The index covers the cases on this computer only. It is not a national or shared database.
- Bank names are compared after a small clean-up (letter case, "Ltd", a few short names such as SBI and PNB). A bank written another way misses a masked match; that only loses an info line.
- Account numbers shorter than 9 digits are not indexed as full numbers.
- A case folder named `index` would clash with `index.sqlite`.
- Reset is slow because it reads every case again to rebuild the index, and it now reads every picture again too.

## How to run its tests
From `code/`:
```
set PYTHONPATH=.
set PYTHONUTF8=1
..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_crosscase.py tests/test_pipeline.py tests/test_web.py tests/test_check_place.py tests/test_case5_holds_and_links.py -k "not vlm and not second_reader"
```
To see the links of a runs folder: `..\.venv\Scripts\python.exe -m sakshya_trail.crosscase data\runs`.
