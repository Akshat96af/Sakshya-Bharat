# Features

Each feature below has its own page: what it does, where the code is, its tests, what was measured and its limits.
Every check only flags an item for the officer; none changes a money figure. All numbers are measured on synthetic
data.

| Feature | Page | Check codes |
|---|---|---|
| Data contracts v2.4: new codes, picture fingerprint field, release paper | [data-contracts.md](data-contracts.md) | adds `PICTURE_EDIT_SIGNS`, `PICTURE_REUSED`, `UTR_CLAIMED_TWICE` (all warn); paper `hold_release_request` |
| Case 5 `5_holds_and_links`: one case that shows the bank hold check, edit signs, reused pictures, UTR claimed twice and cross-case links | [case-5-holds-and-links.md](case-5-holds-and-links.md) | its expected checks: `data/truth/5_holds_and_links.expected_checks.json` |
| Case 6 `6_deep_layers` (in `data/incoming/`): four mule layers, a loop, a refund, AePS and POS exits | [case-6-deep-layers.md](case-6-deep-layers.md) | its expected checks: `data/truth/6_deep_layers.expected_checks.json` (`TIME_GAP`, `REPORT_ROW_NO_STATEMENT`, `CLAIM_NOT_FOUND`) |
| Case 7 `7_printout_mule` (in `data/incoming/`): the layer-1 mule's statement is the judges' Bank of India line-printer print (17 pages, 439 rows) with the victims' money in 5 rows | [case-7-printout-mule.md](case-7-printout-mule.md) | its expected checks: `data/truth/7_printout_mule.expected_checks.json` (`OVERDRAFT`, `OTHER_MONEY`, `NOT_IN_REPORT`, `REVERSAL_UNPAIRED`) |
| Bank hold check and release of the excess | [bank-hold-check.md](bank-hold-check.md) | `REPORT_HOLD_DIFFERS` (warn); paper `hold_release_request` |
| Signs of editing in the app | [edit-signs.md](edit-signs.md) | `PICTURE_EDIT_SIGNS` (warn) |
| Reused or copied picture (fingerprint) | [reused-pictures.md](reused-pictures.md) | `PICTURE_REUSED` (warn) |
| One UTR claimed twice | [utr-claimed-twice.md](utr-claimed-twice.md) | `UTR_CLAIMED_TWICE` (warn) |
| Cross-case warning | [cross-case-links.md](cross-case-links.md) | `ACCOUNT_IN_OTHER_CASE` (warn for a full match, info for a masked match or the same complaints) |
| Account behaviour by fixed rules | [account-behaviour.md](account-behaviour.md) | none: facts beside the split, never money |
| Any file type, read as its category: statements, complaints, trail reports and screenshots in every type a victim or bank sends (sheets, Word, web, text, PDF, photos incl. HEIC); the case sub-folder decides the category | [any-format.md](any-format.md) | none new: `UNKNOWN_LAYOUT`, `FILE_UNREADABLE`, `OCR_LOW_CONFIDENCE` with their reasons |
| Every file a victim sends: ZIP, 7Z and emails taken apart, HEIC pictures, videos refused with a reason | [archives-uploads.md](archives-uploads.md) | `FILE_UNREADABLE` (warn) for files inside not taken or a damaged container, `PASSWORD_PENDING` (warn) for a locked one |
| Loading bar: one percent bar on the long waits, quick from the start and speeding up towards the end, never past the work done | [progress-bar.md](progress-bar.md) | none: in memory only, never in the log |
| Who is the victim: a statement alone, files with no backstory; the IO names the victim's payment (search, suggestions with reasons), the trail without a victim | [who-is-the-victim.md](who-is-the-victim.md) | none new |
| Remove a case: the Cases page button moves a case and its work aside, never deletes it | [remove-case.md](remove-case.md) | none |

Every feature of the tool, built or planned, is listed in [master-feature-list.md](master-feature-list.md).

## Case 5 end to end

Run on 23 Dec: cases 1 to 5 were read into one scratch runs folder (so the cross-case index held all five), the
proposed victim payments were confirmed and every case was worked out again. Checks raised on case 5, compared with
`data/truth/5_holds_and_links.expected_checks.json`:

| Expected (truth) | Raised | Result |
|---|---|---|
| Bank hold check: `REPORT_HOLD_DIFFERS` on 999200000701, over by Rs 37,000 (rows 503.xlsx 6, 504.xlsx 5) | yes, Rs 37,000 above the victim money (bank Rs 45,000, victim money Rs 8,000), both rows named | met |
| Bank hold check: `REPORT_HOLD_DIFFERS` on 999200000702, under by Rs 4,000 (504.xlsx row 9) | yes, Rs 4,000 of victim money not held | met |
| Bank hold check: `REPORT_HOLD_DIFFERS` on 999200000703, no statement, Rs 2,000 above the ceiling (504.xlsx row 13) | yes, bank Rs 11,000, ceiling Rs 9,000 | met |
| Bank hold check: no check on 999200000603 (equal) | none | met |
| Edit signs: `PICTURE_EDIT_SIGNS` on V2_receipt_edited.png (truth: possible) | yes, one weak sign (amount box background) | met |
| Edit signs: no check on V1_receipt.png, V1_receipt_resent.jpg, V2_sms.png | none | met |
| Reused pictures: `PICTURE_REUSED` V1_receipt_resent.jpg with V1_receipt.png, same values | yes, "the same receipt was sent twice", 1 of 64 bits apart | met |
| Reused pictures: `PICTURE_REUSED` V2_receipt_edited.png with V1_receipt.png, amount differs (Rs 48,000 / Rs 40,000) | yes, 0 of 64 bits apart, amount named | met |
| Reused pictures, optional: the resent copy with the edited copy | not raised | possible (truth: "also right", not required) |
| UTR claimed twice: `UTR_CLAIMED_TWICE` UTR 634910050503, V2_receipt_edited.png with V1_receipt.png, amount | yes | met |
| UTR claimed twice: `UTR_CLAIMED_TWICE` UTR 634910050503, V2_sms.png with V1_receipt.png, payer (XX0504 / ...0503) | yes | met |
| Cross-case links: `ACCOUNT_IN_OTHER_CASE` (warn) 999200000603 in cases 1 to 4 | yes, one check naming all four cases and their FIRs | met |
| Cross-case links, cases 1 to 4: one info line per other case with the same complaints, no warning per account between them | yes, 3 info lines each; their only warning is 999200000603 in case 5 | met |

Also raised on case 5, both right: `CLAIM_MISMATCH` on V2_receipt_edited.png (Rs 48,000 against the trail's
Rs 40,000) and `REPORT_ROW_NO_STATEMENT` for the ATM cash at 999200000703, which has no statement. 11 checks in all.

On cases 1 to 4, victim money, holds and their composition under both rules, shares and next-bank notices were
identical to the code before these features. The only new checks there were the cross-case lines above and, on case
1, `OCR_LOW_CONFIDENCE` on the Hindi-digit SMS added the same day (the intended flag of the Hindi reading).

Scoreboard (`python -m sakshya_trail.score`, 23 Dec 08:17): every count on case 5 was complete, including the hold
check 4/4, planted problems 1/1, screenshot values 20/20 and sources 41/41.
