# Bank hold check and release request

## What it does
Banks often hold the whole balance of an account named in an NCRP complaint, including the holder's own money, and
courts lift holds that go beyond the money traced. The trail report says what each bank holds ("Transaction put on
hold" rows); the split says how much of each account is the victims' money. This feature compares the two, per
account:

- Bank holds more (by more than Rs 1): `REPORT_HOLD_DIFFERS` (warn), for example "Rs 37,000 above the victim money is frozen (bank holds Rs 45,000, victim money Rs 8,000); it is the holder's own or other money (trail report 31511260000503.xlsx row 6, 31511260000504.xlsx row 5)".
- Bank holds less (by more than Rs 1): `REPORT_HOLD_DIFFERS` (warn), "Rs 4,000 of victim money is not held ...", pointing to the s.106(1) notice.
- No statement: the split gives a ceiling (the most that can be victim money). The account is flagged only when the bank holds more than the ceiling; holding less is expected while the statement is awaited.
- Hold on an account no victim money is traced to: named in a warn check, never compared, and no paper asks anything about it.
- A hold row with no amount: a warn check; the account is not compared.

The check only flags. It changes no money figure, no hold and no approval.

When the officer approves the hold on an account in which the bank holds too much, the papers include a request to
the bank (`hold_release_request`): release the excess and keep the victims' money on hold. The request lists the
bank's hold rows (file, sheet, row) and the split's working for the amount kept. There is one request per bank,
ordered with the largest release first. Accounts that are not approved, held equally or held too little get no
request.

## Where the code is
- `code/sakshya_trail/holdcheck.py`:
  - `compare(rows, entities, splits)`: pure; one `BankHold` per account held (bank holds, victim money, kind, difference, situation);
  - `checks(holds, case_id, revision)`: the `REPORT_HOLD_DIFFERS` checks, with the hold rows as sources and `observed` = account, bank holds, difference, situation, rows;
  - `run(store, rows, entities, splits)`: called by `pipeline.recompute()` after the split; keeps the checks in group `"holdcheck"`; an internal error becomes one `MODULE_ERROR` check;
  - `for_case(store)`: the same comparison from the store (papers, website);
  - `python -m sakshya_trail.holdcheck <case folder>` prints each account's comparison.
- `code/sakshya_trail/pipeline.py`: calls `holdcheck.run` after the split; the split's process-log line gains one sentence when the trail report has hold rows.
- `code/sakshya_trail/drafts/__init__.py`: `_releasable` and `_release_request`, called in `compose()` after the next-bank notices.
- `code/sakshya_trail/score.py`: the measure "bank holds against the victim money (hold check)", read from `data/truth/<case>.expected_checks.json` (`report_holds`) when the case has one.
- `code/web/server.py`: `bank_hold_lines(v)`; the Approve and Recommendation step data get `bank_hold` per account. `code/web/static/app.js`: `bankHold()` draws the line.

## What the officer sees
On step 4 (Approve) and step 6 (Recommendation), under each account the bank holds money in:
`Bank holds ₹45,000 · Victim money ₹8,000 · Above it ₹37,000`. A "Differs" mark in the warning colour is shown when
the amounts differ ("Not held" ends the line when the bank holds less), "The same" when they are equal, and "Victim
money at most ..." for an account with no statement. The check itself shows on the trail report's page in Readings.
On step 5 (Report), the papers list gains "Request to Punjab National Bank: release Rs 37,000.00 held above the
victims' money".

## Check codes and papers
- `REPORT_HOLD_DIFFERS` (already in the contracts, now raised), always warn, stage split.
- `PaperType.hold_release_request` (contracts v2.4, see [data contracts](data-contracts.md)). No other contract change.

## How it was tested
`code/tests/test_holdcheck.py` (15 tests) covers:
- equal (and within Rs 1), over (message, rows, sources, payload), under (points to s.106), ceiling (above and within);
- a hold row for an account not in the trail (no account; an account with no split), a row with no amount, non-hold rows left out, and accounts matched by digits;
- on case 5: the checks named in its expected checks file and none for S, the bank holds as the truth states, no money figure changed (the split with the check switched off is identical), the scoreboard row (4/4), and a missed check counted as a miss;
- the release request only for approved accounts held too much (A and C, not B or S), its amounts, hold rows and working; the Word export; the Approve and Recommendation lines.

## Measured results
Measured on 23 Dec, on these cases only (not targets):
- Tests run (the full suite was not run; second-reader tests deselected): `test_holdcheck.py`, `test_case5_holds_and_links.py`, `test_pipeline.py`, `test_drafts.py`, `test_drafts_check2.py`, `test_paper_word.py`, `test_score.py`, `test_web.py`: 138 passed. A second pass with `test_approve.py` added (recompute and the papers call approve): 161 passed, 1 warning (paddle's "No ccache found"). ruff clean on the changed files.
- Case 5: `REPORT_HOLD_DIFFERS` on A (over, Rs 37,000), B (under, Rs 4,000) and C (above the ceiling, Rs 2,000), none on S; scoreboard 4/4.
- Cases 1 to 4: no hold rows and no `REPORT_HOLD_DIFFERS`; every split, share and notice identical with the check on and off, and other checks unchanged.
- Catch and false flags on these five cases: 3 of 3 differing accounts flagged (A, B, C), 0 false flags (none on S, none on cases 1 to 4). These are five small synthetic cases, not a rate for real trail reports.
- A forced internal error gives one `MODULE_ERROR` (serious) check in the `holdcheck` group; the rest of the recompute finishes.
- When the officer rejects A's Rs 28,000 hold row, A's release request drops to Rs 9,000: the paper follows the officer's decision.
- Case 5 with every hold approved: the papers are 3 s.106 notices, 1 next-bank notice, 2 release requests (Punjab National Bank Rs 37,000; Axis Bank Rs 2,000), the Magistrate report and the register.

## Limits
- The bank's holds are the sum of the account's hold rows. If two trail reports print the same hold twice (one per complaint), it is counted twice; the officer can reject the duplicate row in Readings.
- A hold row with a masked account number is not matched to the trail; it is named as "not in the trail".
- The legal wording of the release request ("a hold on money not traced to the offence may be lifted ...") carries `[verify]`: it has not been checked against the bare act or the SOP.
- Case 5 shows each situation once; it does not measure how often the check is right on real trail reports.

## How to run its tests
From `code/`:
```
set PYTHONPATH=.
set PYTHONUTF8=1
..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_holdcheck.py tests/test_case5_holds_and_links.py tests/test_drafts.py tests/test_score.py tests/test_web.py tests/test_approve.py -k "not vlm and not second_reader"
```
