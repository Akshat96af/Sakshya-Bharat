# Draft templates (Role D)
Used by `drafts.hold_request(case_id, approved_hold_candidates, db) -> str` and `drafts.s63_packet(case_id, evidence) -> str` (CONTRACTS.md). Templates only: no real names, accounts or case data.

## Placeholder syntax
- `{{Model.field}}`: filled from a CONTRACTS shape, e.g. `{{HoldCandidate.amount_paise}}`, `{{Entity.accounts[0]}}`, `{{Source.sha256}}`.
- `{{#each X}} ... {{/each}}`: one block per item (e.g. per supporting Transfer).
- `{{IO: name}}`: typed by the IO at approval time; **not** in CONTRACTS. Listed below so the leader can decide whether to add them.
- `[LEGAL CHECK: ...]`: wording a lawyer or the certifying expert must confirm before real use. See `context/roles/D-pitch-docs/claims_check.md`.
- Amounts: CONTRACTS stores integer paise. The renderer prints them as rupees with Indian grouping (e.g. 9640000 paise -> "₹96,400.00") using the filter `| rupees`.

## Fields used from CONTRACTS
| Template field | CONTRACTS shape |
|---|---|
| hc_id, revision, amount_paise, supporting_transfers, status | HoldCandidate |
| accounts, upi_ids, names, bank | Entity (looked up by HoldCandidate.entity_id) |
| utr, amount_paise, ts, from_entity, to_entity | Transfer (from supporting_transfers) |
| attributable_paise, observed_balance_paise, note | Holding (same entity_id) |
| file, sha256, page, row | Source (Transfer.sources) |
| evidence_id, file, sha256, size_bytes, added_at, kind | Evidence |
| decided_at, decided_by | Decision (the approve decision) |

## Fields not in CONTRACTS (IO types them)
FIR number and date, police station, district, IO name and rank, bank branch / nodal officer address, IFSC, offence sections, the party and expert details in the s.63 certificate. Request to the leader recorded in Role D STATUS.md.

## Rules the renderer must keep
- Draft only if every HoldCandidate is `approved` and not `stale` (CONTRACTS: stale approvals block drafting).
- Print the amount from HoldCandidate (what the IO approved), never the raw Holding estimate.
- Every amount and UTR line ends with its source (file, page/row, sha256 prefix).
- Footer always says the document is a draft generated from statements provided, for the IO to check and sign.
