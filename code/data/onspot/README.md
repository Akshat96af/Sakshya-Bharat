# On-spot statement look-alikes (made-up data)

The judges handed out one bank statement on 23 Dec 2026 and said a different one will be given for on-spot results.
It is a Bank of India "SWEEP FACILITY ACCOUNTS STATEMENTS" print: 249 pages and 4,898 rows of one mule account. **That file names a real person, so it is not in this repo.** Keep it outside git (for example in `local/`).

These two files copy its layout exactly, with every value invented, so the reader can be tuned and scored quickly:

| file | pages | rows | debits | Dr balances | sha256 (first 16) |
|---|---|---|---|---|---|
| `onspot_small.pdf` | 7 | 160 | 10 | 12 | 87bb9617bc054f17 |
| `onspot_medium.pdf` | 16 | 420 | 16 | 19 | f465db8d6311fd15 |

Each has `<name>.truth.json`, the answer key. For every row it gives:
- date, full particulars, kind and direction;
- amount and running balance in paise (a Dr balance is negative);
- the UTR or reference;
- the other party as printed (name, bank code, handle);
- the page the row starts on.

Rebuild or make a bigger one with `code/data/build_onspot_statement.py`:

```
python data/build_onspot_statement.py                                   # these two, byte for byte
python data/build_onspot_statement.py --rows 5000 --seed 9 --name big   # full size, about 190 pages (do not commit)
```

## What the layout does (the reader must handle all of it)
- **The page:** Courier New Bold 6.3 pt on A4. The 130-column report wraps at 107 characters, so one transaction prints on 2 or 3 lines:
  1. `|date|particulars[0:33]|chq|debit|sweep out|credit|`
  2. `|  balance Cr|` (or `Dr`)
  3. the particulars from character 33 (the bank repeats that character), at most 16 more characters.
- **Header:** the column header is printed once, at the top of page 2. Later pages carry no header. A row can start on one page and end on the next.
- **Page 1 summary:** customer ID, account number, the balance, and the statement period.
- **Number formats:** amounts are printed without commas (`230182.00`). Balances use Indian grouping (`2,01,967.24 Cr`).
- **Row kinds:**
  - `UPI/<UTR>/CR/<name 6>/<bank 4>/<handle 9>/<note>`: the credits.
  - `IMPSUAIB/<UTR>/UAIB<remark>`: IMPS payouts.
  - `UNAWBNEFT/BKID<ref>/KSBK/<payee>`: NEFT payouts.
  - `UNAWBRTGS/BKIDR1<yyyymmdd><n>//KSBK/<payee>`: RTGS payouts.
  - `REV/IMPSUAIB/<UTR>/<date time>` and `A01IMPSREV/<UTR>/<ddmmyy>`: IMPS reversals (credits).
  - `E01UPI/<UTR>/<ddmmyy>/TC`: UPI returns (credits).
  - `<account>:SBInt.Pd:<from> to <to>`: interest.
- **Overdrawn stretch:** one payout overdraws the account, so the following balances read `Dr` until credits bring it back.
- **Text extraction:** pdfplumber squeezes runs of spaces, so split rows on the `|` bars, not on column positions alone.

## Measured on 23 Dec 2026 (main at 40caf68)
`pipeline.run_folder` on a case holding only `onspot_small.pdf`:
- **0 rows read.** The file is flagged FILE_KIND_UNSURE ("a PDF without statement columns or an NCRP acknowledgement number").
- **Time:** 0.3 s.
- **Starting point:** the reader does not yet recognise this layout.
