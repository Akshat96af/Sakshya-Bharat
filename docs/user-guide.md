# User guide: the officer website

This guide follows an Investigating Officer (IO) through one case. Start the website with `run_demo.ps1` (see
[setup.md](setup.md)); it opens at `http://localhost:8510`.

## Signing in

1. Pick an officer from the **Demo account** list on the sign-in page. This fills in the officer ID and password (the
   demo accounts are synthetic; password `trail-demo-2026`).
2. Click **Sign in**.

Every decision is recorded under the officer who signed in.

The language menu in the top-right corner (on the sign-in page and in the top bar) switches the interface between
English, हिन्दी, বাংলা, मराठी and తెలుగు. The choice is remembered for the next visit. Values (names, amounts, UTRs,
dates, accounts), the court report, the papers, the process log, check sentences and the source files stay as they
are, because they are the legal record. A text with no translation is shown in English.

## Your cases

After signing in, **Your cases** lists every case with its FIR number and status. Each time the website starts, every
case opens as Not started. From this page you can:

- open a case to work on it;
- click **Open a new case** and drop files, a folder or a ZIP on the drop area (or use **Choose files** or
  **Choose a folder**), then fill in the FIR details. A single folder names the case; anything else gets an automatic
  name;
- click **Remove case** on a case to take it off the list, with an optional reason. Nothing is deleted: the case and
  all its work move to `code/data/removed_cases/` with a note on who removed it, when, why and how to bring it back.

Files are copied byte for byte, each with its SHA-256 recorded. When files are picked one by one, a file of a known
kind goes into its kind's folder; an archive, an email or an unknown file stays where it is and is unpacked or sorted
when the case is read. Unsupported types, such as videos, are refused with a reason.

Long jobs (opening a case, reading new files, sending files, Reset) show a loading card with a percent bar. The bar
never goes back and reaches 100% only when the job is done; a page reloaded during a job picks the job up again.

## The six steps

A case is worked in six steps, listed down the side of the page: Files, Readings, Money trail, Approve, Report and
Recommendation. Each step shows its status (To do, Needs review, Done, or Waiting when an earlier step must be
finished first). A **Now** band at the top of each step says the one thing to do next. **Words used**, below the
steps, explains each status word.

### 1. Files

Every file of the case with its kind, its SHA-256 and whether it was read. Checks about a file (unreadable, locked
PDF, duplicate, unknown layout, unsupported type) are shown on that file.

- To add files, use **Add files**, then click **Read new files**. ZIP, 7Z and email files are taken apart when read.
- To remove a file added by mistake, click **Remove from the case** and give a reason. Its copy and hash stay on
  record.

### 2. Readings

What was read from each file, beside the file itself. For screenshots, each value shows how it was read: **OCR**,
**Warning** (low OCR confidence), **AI** (the local second reader, highlighted so you compare it with the picture) or
**OCR+AI** (both agree).

- For each screenshot reading, click **Confirm as read**, **Correct** (with a reason) or **Reject** (with a reason).
- For a statement, click **Confirm this statement as read**, or correct a row or leave it out of the trail.
- Where the readers could not read a value, type the payment in yourself.
- To look closer at a picture, click **Compare (ELA)**.

Checks such as a screenshot amount that differs from the bank row (`CLAIM_MISMATCH`), a UTR not found in any
statement, signs of editing, a reused picture or a UTR claimed twice appear here. The money trail opens once the
screenshot readings are confirmed.

The source viewer opens the original file at the page, row or picture region a value came from.

**Who is the victim?** (below the files) helps when a case has a bank statement but no complaint and no trail report,
so the files do not say whose money it is. It shows whether a victim is known and a search over every payment read
(UTR, account, UPI ID, name, amount or date). Nothing is suggested until you press **Guess for me**: then it shows facts
about each statement account and up to 20 payments worth looking at first, each with its reasons (a reading aid, never
a finding). **Hide the guesses** puts them away. Mark a row **Victim's payment** to name it for a victim
already in the case or a new one; the trail and the holds then follow it. You can withdraw it in the Approve step.

### 3. Money trail

The trail from the victims' accounts through each layer of accounts to cash-outs and holds, with full account labels.
Pick a victim to see only their trail; a large trail is drawn one victim at a time. Click an account to follow only
its money. Each hop is matched to its debit and credit rows; mismatches, time gaps, loops, accounts with no statement
and rows not in the trail report are flagged. An account also seen in another case shows "Also in case ...".

The panel **How the money moved through each account** lists facts about each account, with their rows, for and
against the holder; it is never a verdict. It appears once the victims' payments are confirmed in Approve. To save
the drawing, click **Save drawing (SVG)**.

### 4. Approve

1. Confirm which payments are the victims' (**Confirm every payment**, or one at a time). A payment that is not a
   victim's can be excluded from the holds, with a reason.
2. For each account, largest hold first, click **Approve** or **Do not approve** (with a reason).

The hold amount is the same under both MHA SOP rules. Accounts with no statement show a ceiling ("up to") and a notice
asking the next bank for its statement. Where the bank's own hold differs from the victim money, the difference is
shown under the account.

An approval goes stale when a later file or correction changes the hold; approve it again. While a serious check is
open, results are marked provisional.

### 5. Report

Two tabs:

- **Report for the court**: what was traced and held, and the papers to send. Papers are drafted only from approved
  holds:
  - s.106 BNSS hold notice per bank
  - next-bank notice asking for a statement
  - hold release request for money held above the victim money
  - report to the Magistrate under s.106(3) BNSS, or an s.107 BNSS application if that is the case's legal basis
  - s.63 BSA Part A: evidence register and hash list
- **Files, hashes and log**: every file with its hash and who added it, **Check hashes now**, and the process report
  (HTML download).

To issue the papers:

1. Click **Read** to check each paper.
2. Click **Download for Word** to get an A4 Word document to complete and sign. Places that need your input are
   marked.
3. Click **Save the papers** to write them into the case folder, each with its SHA-256 in the log.

**Download the whole report** saves both tabs as one HTML file to read, print or save as PDF.

### 6. Recommendation

Optional. How the held money could be shared among the victims under both MHA SOP rules (sequence and pro-rata), with
the working shown line by line. Click **Recommend this rule** under the rule you recommend; you can change it later.
The court decides.

## Process log and errors

**Process log** in the top bar shows every step and decision with its time and officer. The log is hash-chained, so a
cut or an edit is detected. If something fails, the page shows a plain diagnosis with an error number, and the full
report is saved on this computer in `code/data/runs/errors/`.

## Developer panel

For demonstrations only, not part of the officer's work. Open it with **Developer** below the steps. It holds one
button, **Reset every case**.

Reset returns every case to Not started. It moves case work, the reading cache and cases added on the website to
`code/data/runs/_earlier/`, so every picture is read again; this takes about as long as the first start. The five
most recent set-aside folders are kept; older ones are deleted.
