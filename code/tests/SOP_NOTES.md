# SOP Annexure V rebuilt as test cases: notes and differences

Source: *Standard Operating Procedure on NCRP-CFCFRMS* (MHA, 2 Jan 2026), Annexure V "Illustrations and
Scenarios during Interim custody". Read from the official PDF (copy kept outside the repo, in `local/`).
Tests: `test_split.py` (`sop_ill1`, `sop_ill2`); in-code copies with the published answers:
`sakshya_trail/split/examples.py` (used by `python -m sakshya_trail.split`). Leader's session, 18 Dec 2026.

## Where the figures are

| Item | Printed page | PDF page |
|---|---|---|
| Illustration 1 text (sequence, "attribution possible") | 93 of 98 | 95 |
| Illustration 1 statement and action summary | 94 of 98 | 96 |
| Illustration 2 text and statement (pro-rata, "attribution not possible") | 95 of 98 | 97 |
| Illustration 2 action summary (pro-rata shares) | 96 of 98 | 98 |

`context/research/2026-12-17_sop-rules-tools.md` and design v3 §6.5 cite pp. 94-97; the printed numbers are
93-96 (the PDF numbers are 95-98). Only the page numbers differ, not the figures.

## Illustration 1 (sequence) as transfers

| Row | Time 15.12.2024 | Statement | Rebuilt as |
|---|---|---|---|
| 1 | (14.12.2024) | balance 873 | opening balance Rs 873: the holder's own money |
| 2 | 13:02 | credit 97,000 (A), balance 97,873 | T1 Victim A -> M, seed of A |
| 3 | 13:09 | debit 97,000, balance 873 | T2 M -> NEXT1 |
| 4 | 14:17 | credit 58,000 (B), balance 58,873 | T3 Victim B -> M, seed of B |
| 5 | 14:22 | debit 50,000, balance 8,873 | T4 M -> NEXT2 |
| 6 | 15:11 | credit 1,50,000 (C), balance 1,58,873 | T5 Victim C -> M, seed of C |
| 7 | 16:00 | seizure (FRM alert), balance 1,58,873 | statement closing balance; not a transfer |

SOP restoration: A 0, B 8,000, C 1,50,000. **Reproduced exactly** under sequence (both victim orders) and
under rolling pro-rata.

## Illustration 2 (pro-rata) as transfers

Credits V 85,326 (12:20), W 38,443 (12:51), X 50,000 (13:23), Y 50,000 (13:55), Z 30,000 (14:30), then
one debit of 47,226 (15:06) to NEXT1; balance 2,06,543 at the seizure. SOP shares: V 69,446.97,
W 31,288.82, X 40,695.08, Y 40,695.08, Z 24,417.05. **Reproduced to the paisa** under pro-rata.

## Differences and choices (none changes a published share)

1. **The debits' destinations are not printed.** The statements show only debit amounts. We send them to
   two accounts with no statement, NEXT1 and NEXT2. The engine therefore also lists ceilings and
   next-bank notices for them (A's 97,000 at NEXT1, B's 50,000 at NEXT2). The SOP does not discuss these
   notices; they are our addition and do not change the restoration.
2. **Illustration 2 has no opening row.** By D-19 the opening is the first row's balance minus its credit
   plus its debit: 85,326 - 85,326 + 0 = Rs 0. No assumption is needed.
3. **Typo in Illustration 1:** C's complaint is dated "16.12.2025"; every other date is 14-16.12.2024, so we
   read it as 16.12.2024. Complaint dates do not enter the split.
4. **"Amount put on hold" and "Bal avail" columns are not modelled.** They record the banks'
   *provisional* holds, made first-come as complaints arrive. Each "Bal avail" is the balance left after
   the earlier holds:
   - Illustration 1, complaints in the order B, A, C: 1,58,873 -> 1,00,873 -> 3,873. The holds 58,000 +
     97,000 + 3,873 = 1,58,873 include the holder's Rs 873.
   - Illustration 2, complaints in the order X, V, Y, Z, W: 2,06,543 -> 1,56,543 -> 71,217 -> 21,217 -> 0.

   Every figure in both columns is consistent. The research note's concern that "some balance available
   figures do not match the statement sequence" goes away once the column is read this way. The research
   note also flags Z's hold of 21,217 sitting below Z's share of 24,417.05, and W's hold of 0 against W's
   share of 31,288.82. Both follow from first-come holds, which the final restoration then corrects. The
   engine computes the restoration (the last column), not the provisional holds.
5. **Illustration 1's restoration totals Rs 873 less than the balance** (1,58,000 against 1,58,873). This is
   the holder's opening balance, which goes to no victim. It is not an error: it is the D-14 rule (the
   holder's own money goes out last and is never shared).
6. **Rounding.** The exact Illustration 2 shares are 69,446.9696, 31,288.8199, 40,695.0810, 40,695.0810 and
   24,417.0486 (balance x credit / 2,53,769). Largest-remainder rounding to whole paise gives the printed
   figures, and they add up to 2,06,543.00 exactly. Ordinary rounding gives the same figures here;
   flooring would not (V 69,446.96, W 31,288.81, Z 24,417.04).
7. **Rolling pro-rata, not a one-shot formula.** The SOP's formula (share = credit x balance / total credits)
   is stated for an account with no debit between the credits, as in Illustration 2. When debits fall
   between credits, the engine shares each debit among the victims whose money is in the account *at that
   moment*, in proportion to their current amounts (leader's answer, 17 Dec). On Illustration 2 this is
   the SOP's formula to the paisa. On Illustration 1 it gives A 0, B 8,000, C 1,50,000, the SOP's own
   answer. The one-shot formula on Illustration 1 would give A 50,249.18, B 30,045.90, C 77,704.92: money
   to A, although A's money had left before B and C paid.
8. **Sequence order among victims.** Illustration 1 cannot tell "most recent victim credit first" from
   "oldest first", because only one victim's money is in the account at each debit. The engine defaults
   to most recent first (design §6.5, SOP wording "each debit against the credit it followed"). The
   `victim_order` setting flips it. On Illustration 2 under sequence the two orders differ (hand-worked,
   not printed in the SOP):
   - most recent first: V 85,326, W 38,443, X 50,000, Y 32,774, Z 0;
   - oldest first: V 38,100, W 38,443, X 50,000, Y 50,000, Z 30,000.
9. **Design §6.5.1 / Part B6 (case C01)** is reproduced as printed. Sequence: M2 holds V1 10,000 and
   V2 9,000. Pro-rata: V1 7,600 and V2 11,400. M3 ceiling 2,000 (V1); M1 holds 0 (the holder keeps 3,000).
   Victim 1's Rs 20,000 is fully accounted for under both rules.
