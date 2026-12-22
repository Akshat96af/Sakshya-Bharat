# Sakshya-Trail

Money trail verification and evidence handling for UPI fraud investigations.

Team DevSync, Graphic Era, Dehradun. Surakshit Bharat Innovation Challenge, theme: AI-Powered Tools to Analyse Digital Evidence.

**Status:** planning stage.

## Problem

In a UPI fraud case, CFCFRMS (the system behind the 1930 helpline) gives police a layer-wise money trail report. The investigating officer then has to match that trail against bank statements by hand, work out how much of each victim's money is in each account, and issue hold notices that state the exact amount (courts now quash blanket freezes). The files also need SHA-256 hashes for the Section 63 BSA certificate.

## User

The Investigating Officer (IO) at a cyber crime police station, working one FIR with a few victims and several mule accounts, on a single office computer.

## Planned approach

1. Intake: copy each file, hash it (SHA-256), log it.
2. Classify files by content: trail report, bank statement, complaint, screenshot.
3. Extract transactions: rule-based parsers for statements and trail reports, OCR for screenshots.
4. Rebuild the trail from statements and the trail report; match each hop to its debit and credit rows and flag mismatches.
5. Split held money among victims using the two MHA SOP rules (sequence and pro-rata).
6. Officer reviews and approves; the system drafts the hold notice and evidence register.

Every extracted value keeps a reference to its source file and row.

## Planned stack

- Python
- Streamlit for the officer UI
- PaddleOCR for screenshots
- SQLite for case data
- pytest for tests

Runs locally and offline.

## Out of scope

First-hour freezing, bank response times, identifying the fraudster.

## Data

Synthetic sample cases only. No real case or bank data.

## Repo layout

```
code/      engine, app and sample cases
context/   plan, research and decisions
PPT/       pitch decks
```
