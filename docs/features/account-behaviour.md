# Account behaviour (`behaviour.py`)

## What it does
For every account that received victim money, the tool describes how the account behaved around that money, as
facts that each name the rows they rest on. It does this by fixed, written rules (no model). Facts in the holder's
favour are listed as plainly as the facts against them. A summary line names the rules that fired. It is never a
verdict, and no output uses a label of guilt.

Why: courts now ask the IO for reasons, not labels.
- Rajasthan HC, *Shree Balaji Enterprises v. RBI* (Aug 2026):
  - where the disputed amount is known, hold only that amount;
  - a whole-account freeze needs written reasons in the case diary;
  - "mule account" is not a reason on its own.
- Delhi HC (*Malabar Gold*, Jan 2026) and Allahabad HC (*Ritesh Yadav*, Aug 2026) cut freezes back to the disputed
  amount.

## Where the code is
- **`code/sakshya_trail/behaviour.py`**
  - `run(transfers, entities, victims, statements, observations)` returns `list[AccountBehaviour]`.
  - `from_store(store)` returns the same views from a case store.
  - Each `AccountBehaviour` has: facts (with sources), flags (the rules that fired, in words), metrics, a pattern,
    a paragraph and the caution line.
- **Which payments carried victim money:** the split engine's own tracing, `split.engine._Run`, run read-only
  under the sequence rule (victim money first).
  - So every figure agrees with the holds.
  - Nothing here feeds the split, the holds or the shares (tested).
- **`pipeline.recompute()`** adds `Result.behaviour`, and one sentence to the split's log line.
- **`code/web/server.py`:** `behaviour_panels(v)` adds `behaviour` to the Trail step's JSON.
- **`code/web/static/app.js`:** `drawBehaviour()`, a panel "How the money moved through each account" under the
  payments.
  - It lists one line per account.
  - Clicking an account (in the drawing or the list) shows its facts, the rules met and the paragraph for the case
    diary.
- **`code/sakshya_trail/drafts/__init__.py`:** `_behaviour()` adds the same section, with "Read from" row
  references, to the report to the Magistrate (s.106(3)) and to the s.107 application, for each approved account.
- **No CONTRACTS change:** the views are computed when needed and not stored. Storing them would need a change to
  the data contract first.

## The rules (constants at the top of `behaviour.py`)
The thresholds were written down before the data was looked at, and were not tuned to any case.

| Rule | Direction | Fires when |
|---|---|---|
| QUICK_ONWARD | against | 75% or more of the victim money left within 24 h of the first victim credit |
| FAST_FIRST_MOVE | against | the first payment out within 120 min |
| QUICK_CASH | against | victim money taken out as cash (ATM, AePS, POS, cheque) or crypto within 180 min |
| SPREAD | against | sent on to 2 or more accounts within 24 h |
| MANY_COMPLAINTS | against | money from 3 or more complaints |
| DORMANT_THEN_BUSY | against | 60+ days of history with at most 2 rows a month, then 10 times as busy |
| REGULAR_PAYER | for | the same payer 3+ times, 25–35 days apart, amounts within 25% |
| LONG_ORDINARY_HISTORY | for | 90+ days of statement with ordinary use in 3+ months |
| MANY_SMALL_PAYERS | for | 20+ credits from 10+ payers in 30 days, median Rs 2,000 or less (a shop) |

**Facts with no rule attached:**
- the victim money still in the account (the amount the bank can be asked to hold);
- the holder's own money at the end (for the holder: a hold above the victim money would freeze it);
- money from other senders;
- the balance before;
- bills;
- statement coverage.

Interest and bank charges are not counted as the holder's activity.

**Summary line:**
- **Pass-through pattern:** QUICK_ONWARD + FAST_FIRST_MOVE + (QUICK_CASH or SPREAD).
- **Signs both ways:** any rule against + any rule for.
- **Ordinary-use pattern:** rules for only.
- **Some pass-through signs:** rules against, but not the full pass-through set.
- **No pass-through signs found:** no rule, with 90+ days of history.
- **Not enough to judge:** no statement, or no rule and a short history.

Every output ends with the FATF / INTERPOL / Egmont 2023 caution that no single indicator is enough on its own.

## What the officer sees
On the Trail step, below the payments, there is a table: account, layer, summary of the rules, rules met. Before the
victims' payments are confirmed (step 4), the panel says the facts appear once they are, because the facts are
measured from victim money only. Clicking an account shows:
- each fact, marked "against the holder", "in the holder's favour" or "fact", with links that open the file at the
  row;
- the rules met;
- "For the case diary": the paragraph, and the caution.

The report to the Magistrate and the s.107 application carry the same facts, with "Read from" references and the
paragraph.

## How it was tested
`code/tests/test_behaviour.py`: 23 tests. The expected values were worked by hand from the case files.
- **Case 1, every account:**
  - M1: Rs 75,000 in, Rs 65,000 (86.7%) out within 24 h, first move 50 min, cash 96 min, 2 onward. Pass-through.
  - M2: 74.3%, just below the 75% line, so the rule does not fire. Some signs.
  - M3 and M4: some signs.
  - M2's first move is 32 min, not 33: the trail takes a payment's time from the sender's statement (11:02:31),
    not the receiver's (11:02:00).
- **Figures agree with the split:** "still there" equals the hold, and own money equals the split's genuine part.
- **The same story from other files gives the same facts:** case 3 matches case 1.
- **Case 2:** M2 has no statement. It says so and judges nothing; the money in is still known from the trail.
- **Case 5, account A (PNB …0701):** pass-through. Rs 38,250 of its balance is the holder's own money, a fact in
  the holder's favour.
- **C01:** AePS counts as cash.
- **SOP_ILL1 and SOP_ILL2:** 3 and 5 complaints fire MANY_COMPLAINTS.
- **SOP_ILL1:** the statement covers only 11 hours after the first credit, and the fact says so.
- **No output uses a label of guilt.** Checked on the engine's own words in all 12 datasets. A bank name printed in
  a file, such as the SOP illustrations' "Mule's Bank", is the file's text.
- **Nothing is changed:** inputs are untouched, and the pipeline and the store give the same views.
- **Website:** the Trail step carries one panel per account. **Papers:** the report to the Magistrate carries the
  section, the figures and the caution.
- **Months of history.** No dataset in the repo has more than a month of statement, so these tests build case 1
  again in a temporary folder with longer statements. The money rows are unchanged, so every hold stays the same
  (tested).
  - **Salaried M2** (4 months of salary, rent, bills): REGULAR_PAYER ("ACME TRADERS PAYROLL", 4 times) and
    LONG_ORDINARY_HISTORY. Summary: signs both ways.
  - **Dormant M4** (1 row in 4 months): DORMANT_THEN_BUSY.
  - **Shop M2** (90 small credits from 90 payers in November): MANY_SMALL_PAYERS. Never called pass-through.

## Measured results
These are measured on synthetic data only. They are counts of what the rules say on our cases, not accuracy: there
is no real labelled data, so no accuracy can be claimed.

- **Tests:**
  - `test_behaviour.py` with `test_score.py` and `test_web.py`: 66 passed.
  - Touched files together (`test_behaviour`, `test_pipeline`, `test_drafts`, `test_drafts_check2`,
    `test_paper_word`, `test_web`, `test_web_languages`, `test_app_case`, `test_app_check2`, `test_app_report`,
    `test_approve`, `test_act`, `test_score`, `test_case5_holds_and_links`, with `-k "not vlm and not
    second_reader"`): 218 passed, 3 skipped (docx and Playwright not installed), 4 failed.
  - Three of those failures (`test_case5_holds_and_links`: rebuild byte for byte, picture values, editing signs)
    fail the same way on the unchanged code (before this feature) on this laptop. They are not from this change.
  - The fourth (`test_score` C02) failed once while another heavy run was going. It passed alone on both copies and
    in the 66-test rerun; its cause was not found.
  - The full suite was not run.
- **ruff** on the changed Python files: clean.
- **Summary line on every account in every dataset** (victim payments confirmed as proposed):

| Dataset | Accounts | Pass-through | Some signs | Not enough to judge (no statement) |
|---|---|---|---|---|
| 1_simple, 3_distorted_image | 4 each | 1 | 3 | 0 |
| 2_mistakes_in_xl, 4_messy_files, D1_CLEAN | 4 each | 1 | 2 | 1 |
| D2_GAP | 4 | 1 | 1 | 2 |
| 5_holds_and_links | 4 | 1 | 2 | 1 |
| C01, C01_SCREENS | 3 each | 1 | 1 | 1 |
| C02 | 3 | 1 | 0 | 2 |
| SOP_ILL1 | 3 | 0 | 1 | 2 |
| SOP_ILL2 | 2 | 0 | 1 | 1 |

- **No dataset fires a rule in the holder's favour**, because none has history. Only the test-built statements do.

## Limits
- **No real statements and no officer has used it yet.** The thresholds are a choice, written down, not learned.
- **A short statement gives "not enough history".** Every case in the repo has at most a month. The holder's
  favourable rules show only on the test-built statements. Adding history to a demo case would change its truth
  files and scored rows, so it has not been done.
- **Shops, students and daily-wage accounts** may still show "against" facts. MANY_SMALL_PAYERS and "signs both
  ways" exist for that, but the false-flag rate is not measured.
- **History facts read the statement rows as read.** An officer's correction to a row reaches the money facts
  (they use the trail), but not the history counts.
- **"Who paid"** is taken from the UPI ID or account when read, else from the narration's name words. A bank that
  prints no name in the narration may hide a regular payer.
- **The screens show the facts in English only.** The website's other languages do not translate them yet.

## How to run its tests
From `code/`:
```
pytest -q tests/test_behaviour.py
```
