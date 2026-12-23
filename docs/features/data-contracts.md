# Data contracts v2.4

## What it does
Version 2.4 of the data contracts added the shared names that later features needed. It added names only: the change
on its own raised none of the new codes, filled no new field and drafted no new paper, so the app behaved exactly as
before. The [bank hold check](bank-hold-check.md), [edit signs](edit-signs.md), [reused pictures](reused-pictures.md)
and [UTR claimed twice](utr-claimed-twice.md) features use these names.

It adds:
- three check codes, always raised as `warn`:
  - `PICTURE_EDIT_SIGNS` (reading stage): a screenshot shows signs of editing. These are reasons to look closer, never proof. Raised by the edit-signs check.
  - `PICTURE_REUSED` (reading stage): the same picture, or a near copy of it, was sent twice. A file with exactly the same bytes stays `DUPLICATE_FILE`. Raised by the reused-picture check.
  - `UTR_CLAIMED_TWICE` (trail stage): two files claim one UTR for different payers or amounts. Raised by the UTR-claimed-twice check.
- `Evidence.dhash`: a picture's fingerprint (a 64-bit difference hash) as 16 lowercase hex characters, or null. It is filled at intake for pictures only and used by the reused-picture check.
- the paper type `hold_release_request`: asks a bank to release money held above the victim money and keep the rest on hold. Drafted by the bank hold check.

Like every check, the new codes only flag. They never change a money figure.

## Where the code is
- `code/sakshya_trail/contracts.py`
  - `CONTRACTS_VERSION = "2.4"`
  - `DHash`: the type of the fingerprint, a string matching `^[0-9a-f]{16}$`
  - `CheckCode.PICTURE_EDIT_SIGNS`, `CheckCode.PICTURE_REUSED` (end of the reading group), `CheckCode.UTR_CLAIMED_TWICE` (end of the trail group)
  - `PaperType.hold_release_request` (end of the paper list)
  - `Evidence.dhash: DHash | None = None`
- `code/tests/test_contracts.py`, `code/tests/test_contracts_v23.py`: the tests.

No other place in the code keeps a full list of check codes or paper types, so nothing else needed updating.

## What the officer sees
Nothing from this change alone. The website shows the new checks and the new paper through the features that raise
and draft them (bank hold check, edit signs, reused pictures, UTR claimed twice).

## Old data
`dhash` is optional and null by default. A store written before v2.4 (Evidence with no `dhash`) still loads.

## How it was tested
New tests in `code/tests/test_contracts.py`:
- `test_version_is_2_4`
- `test_the_three_new_check_codes_exist_with_their_contract_names`
- `test_a_warn_check_with_a_new_code_validates_and_round_trips` (one run per new code)
- `test_hold_release_request_is_a_paper_type`
- `test_evidence_dhash_defaults_to_null`
- `test_evidence_dhash_is_16_lowercase_hex_and_round_trips`
- `test_evidence_dhash_rejects_anything_else` (6 bad values: empty, upper case, too short, too long, a non-hex letter, a number instead of text)
- `test_a_v23_evidence_record_still_loads_from_json`
- `test_an_older_sqlite_store_with_evidence_without_dhash_still_loads`
- the field, optional-field, enum and check-code tables now include the new items.

In `code/tests/test_contracts_v23.py`, `test_version_is_2_3_or_later` replaces the exact 2.3 check, because v2.4 only
adds to v2.3.

## Measured results
- Tests first: the new `test_contracts.py` run against the old `contracts.py` gave 14 failed, 201 passed. The failures were the new tests and the four table tests.
- With v2.4: `test_contracts.py`, `test_contracts_v23.py` and `test_integrity.py` gave 257 passed.
- `python sakshya_trail/contracts.py` self-checks: 7/7 passed. ruff on the changed files: clean.
- Old stores: v2.3 stores of cases 1 to 4, built by the old code, opened under v2.4. They hold 11, 12, 8 and 18 Evidence records, all with `dhash` null. A recompute gave 24, 27, 27 and 36 checks, the same as before.
- No behaviour change: all four demo cases were run with the old and the new code. The checks, account splits under both rules, victim shares and transfers were identical. The only difference is a `"dhash": null` key in the stored Evidence.
- Catch and false-flag rates do not apply here, because v2.4 raises no check. They are measured by the features that raise the codes.

## Limits
- The codes, the field and the paper were names only until the features above used them.
- `dhash` is stricter than a plain string: only 16 lowercase hex characters are accepted.
- Severity is not part of the code itself. "Always warn" is a written rule of the contract; each feature must raise its check as `warn`.

## How to run its tests
From `code/`:
```
set PYTHONPATH=.
set PYTHONUTF8=1
..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_contracts.py tests/test_contracts_v23.py tests/test_integrity.py -k "not vlm and not second_reader"
..\.venv\Scripts\python.exe sakshya_trail/contracts.py
```
