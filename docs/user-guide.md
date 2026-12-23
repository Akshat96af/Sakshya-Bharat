# User guide: the officer website

This guide follows an Investigating Officer through one case. Start the website with `run_demo.ps1` (see
[setup.md](setup.md)); it opens at `http://localhost:8510`.

## Signing in

Pick an officer on the sign-in page and enter the password. The demo accounts are synthetic (password
`trail-demo-2026`). Every decision is recorded under the officer who signed in.

The **language** menu in the top-right corner switches the interface between English, हिन्दी, বাংলা, मराठी and తెలుగు.
Values (names, amounts, UTRs, dates, accounts), the papers, the log and the source files always stay as they are, because
they are the legal record.

## The Cases page

After signing in, the Cases page lists every case with its FIR number and status. From here you can:

- **open a case** to continue its work; or
- **Open a new case**: pick a folder of case files in the browser. The files are copied byte for byte, each with its
  SHA-256 recorded. Files of a known kind go into their kind's folder; an archive, an email or an unknown file stays
  where it is and is unpacked or refused with a reason. Fill in the FIR details if the folder has none.

## The six steps

A case is worked in six steps, shown down the side of the page. Each step shows its status (To do, Needs review, Done)
and what must be finished first. Urgent items appear as **Now** bands at the top.

### 1. Files

Every file of the case with its kind, its SHA-256 and whether it was read. Checks about a file (unreadable, locked PDF,
duplicate, unknown layout, unsupported type) are shown on that file. A file added by mistake can be removed.

### 2. Readings

What was read from each file, beside the file itself. For screenshots, each value shows how it was read: **OCR**, **AI**
(the local second reader, highlighted so you compare it with the picture) or **OCR+AI** (both agree). For each reading
you can **confirm**, **correct** (with a reason) or **reject** it. Values the readers could not read are left blank for
you to type in. Checks such as a screenshot amount that differs from the bank row (`CLAIM_MISMATCH`), a UTR not found in
any statement, signs of editing, a reused picture or a UTR claimed twice appear here.

The **source viewer** opens the original file at the page, row or picture region the value came from.

### 3. Money trail

The trail drawn per victim: from the victim's account through each layer of accounts to cash-outs and holds, with full
account labels. Large trails are folded. Each hop is matched to its debit and credit rows; mismatches, time gaps, loops,
accounts with no statement and rows not in the trail report are flagged. An account also seen in another case shows
"Also in case ...". The panel **How the money moved through each account** lists facts about each account, with their
rows, for and against the holder; it is never a verdict. The drawing can be saved as SVG.

### 4. Split

How much of each victim's money is in each account, under both MHA SOP rules (sequence and pro-rata), with the working
shown line by line. The tool recommends a rule; you can change it. Accounts with no statement show a ceiling ("up to")
and a notice asking the next bank for its statement. Where the bank's own hold differs from the victim money, the
difference is flagged and a release request can be drafted for the excess.

### 5. Approve

Confirm the victims' payments, the rule, and each hold. An approval goes stale if any file changes afterwards. While a
serious check is open, results are marked provisional.

### 6. Papers

Papers drafted only from approved holds:

- s.106 BNSS hold notice per bank
- next-bank notice asking for a statement
- seizure report to the Magistrate
- s.107 BNSS application
- hold release request for money held above the victim money
- s.63 BSA Part A: evidence register and hash list
- process report

Each downloads as a Word document (A4) for you to check, complete and sign. Places that need your input are marked.

## Process log and errors

The **Process log** shows every step and decision with its time and officer. The log is hash-chained, so a cut or an
edit is detected. If something fails, the page shows a plain diagnosis with an error number, and the full report is saved
on this computer.

## Developer panel

For demonstrations only, not part of the officer's work: shows the truth files of the synthetic cases and has a
**Reset** button that returns every case to Not started. Reset moves earlier work and the reading cache aside to
`code/data/runs/_earlier/` (nothing is deleted), so every picture is read again; it takes about as long as the first
start.
