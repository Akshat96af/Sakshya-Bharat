# Who is the victim

Files from outside the case often have no backstory: the mentors hand over a bank statement alone, with no NCRP
complaint and no trail report. Before this, the system read every payment but could not say whose money it was, so
the trail step stayed empty and nothing was held. Now the system says so, and the IO names the victim's payment.

## What the officer sees
- **Readings step, "Who is the victim?"** (below the files):
  - a line saying whether a victim is known: known (a victim's payment is confirmed), proposed (a complaint or
    report names one; confirm it in step 4), or none ("No victim is known in this case: no complaint and no trail
    report is in the case, so the files do not say whose money it is ...");
  - per statement account: payments in and out, different senders, how often the money left again within a day,
    and "Pass-through signs" only when both thresholds are met (never "mule");
  - "Whose statement is it?": it received the fraud money (look at money in), or it is the victim's own (look at
    money out);
  - "Look at these first": up to 20 payments that meet at least two rules, each with its reasons;
  - "Find a payment": a search over everything read, by UTR, account, UPI ID, printed name, amount (41264 or
    41,264) or date (2026-02-20, 20-02-2026, "20 feb"), 25 at a time;
  - "Victim's payment" on any row: the IO picks a victim already in the case or a new one, and may type a name.
- **Trail step, no victim yet:** a notice with a link to the Readings step, and a drawing of the money in and out of
  each statement account: the 4 largest senders and receivers by printed name ("name only, may be more than one
  person"), the rest as "+ N more senders". Column titles: Paid in by, Statement account, Paid out to.
- **After naming:** the trail is drawn from the victim (the named sender's box carries the IO's name), the hold is
  worked out as for any confirmed payment, and the payment can be withdrawn in step 4, Approve.

## How it works (code)
- `sakshya_trail/approve.py` `name_victim_payment(store, tid, by, victim_id=None, label="")`: for a victim already
  in the case, the usual confirmation; else a new victim: stand-in NCRP number `stand_in_ack` (0000 + 10 digits
  from the case and the payment, the same every time, never a portal number) and the label (typed, else the
  sender's printed name, else "Victim n"). The Decision is the usual `seed/confirm_seed` with exactly
  `SEED_KEYS`; the label is in its note after `NAMED_VICTIM`. No contract change.
- `sakshya_trail/trail.py`: `_named` turns each confirmed payment whose NCRP number no complaint, report or case
  detail lists into a victim after the listed ones; `_confirmed_senders` makes the sender of a victim with no
  complaint rows the victim's account (also for the case's own stand-in victim). No `CLAIM_NOT_FOUND` for them.
- `sakshya_trail/whois.py`: `rows`, `situation`, `search`, `suggest`, `holder_facts`. Suggestion rules (named
  constants, chosen before any case was looked at): large (3 times the account's median that way, at least Rs
  5,000); round (a multiple of Rs 1,000, at least Rs 5,000); in: the sender paid only once, 80 % of it left within
  24 hours; out: a payee not paid before in the statement, 3 or more payments out within 2 hours.
- `app/graph.py`: `victim_known`, `grouped` (the drawing with no victim), and `_shown` now draws a name-only sender
  once the IO named it a victim. `app/case.py` `entity_name` gives that sender the IO's name.
- `web/server.py`: `GET /api/case/<id>/whois?q=&side=&from=`, action `name_victim`; `trail_body` gives `no_victim`
  and the grouped drawing. `web/static/app.js`: `loadWhois`, the trail notice, column titles from the server.

## Measured (23 Dec, a look-alike statement `data/onspot/onspot_small.pdf` alone, 160 rows)
- 159 payments, situation "none"; search by UTR, amount with and without commas, name and date finds the row;
  0.02 s to index all rows.
- Suggestions: 20 money-in rows with 2 to 4 reasons each; 7 money-out rows.
- Naming its largest credit (Rs 41,264) made victim "Victim 2" (stand-in NCRP number), the sender a victim account,
  and an exact hold of Rs 41,264 on the statement account. Adding a second, earlier payment of Rs 10,000 to the same
  victim raised the loss to Rs 51,264; the hold stayed Rs 41,264 because that money had already left the account.
- Withdrawing both payments took the victim and the hold away again.

## Limits
- The suggestions only order what to look at. They are not tuned on real cases and are never used by the trail or
  the holds.
- A name-only sender has no account number, so a hold can be on the statement account only, not on the sender.
- The new texts on the page are in English only (the Hindi, Bengali, Marathi and Telugu catalogs do not have them
  yet).
- Large statements: the box reads every payment on each search (fast: 0.02 s for 160 rows); the 249-page statement
  was not timed here.

## Tests
`code/tests/test_whois.py` (8): no victim known; search by UTR, amount, name, date; suggestions with reasons and no
"mule"; the grouped drawing; naming a credit (victim, stand-in number, label, hold, drawing, a second payment,
refusing twice, withdrawing); the case's stand-in victim takes a payment; a victim's own statement (a payment out);
the website body and the `name_victim` action.
