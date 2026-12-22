DRAFT FOR IO REVIEW. Section 63(4) BSA certificate pre-fill packet. Case {{Evidence.case_id}}

What this packet is: a pre-filled list of the electronic records in this case and their hash values, taken at intake, to help the party (Part A) and the expert (Part B) complete the certificate in the Schedule to the Bharatiya Sakshya Adhiniyam, 2023. It is **not** the certificate and it is **not** signed by the tool.
[LEGAL CHECK: the Schedule's Part A is "To be filled by the Party" and Part B "To be filled by the Expert" (BSA Schedule, read 2026-12-16). Who may sign Part B is an open question after Pune Bar Association v. Union of India, W.P.(C) 599/2026, order of 22 May 2026; see claims_check.md B3 to B6]

## 1. Hash list (for the "HASH value/s" line in Part A and Part B)
Algorithm: SHA256 (the Schedule offers SHA1, SHA256, MD5 or Other).

| # | Evidence ID | File | Kind | Size (bytes) | SHA-256 | Logged at intake (IST) |
|---|---|---|---|---|---|---|
{{#each Evidence}}
| {{index}} | {{Evidence.evidence_id}} | {{Evidence.file}} | {{Evidence.kind}} | {{Evidence.size_bytes}} | {{Evidence.sha256}} | {{Evidence.added_at}} |
{{/each}}

Integrity re-check (rule R4) at packet time: {{R4: "all hashes match intake" or list of mismatches with Finding IDs}}.
[LEGAL CHECK: the Schedule says "Hash report to be enclosed with the certificate"; confirm this table is an acceptable hash report format]

## 2. Part A fields (to be filled by the Party; the tool leaves these blank)
- Name, relation, residence / employment: {{IO: party details}}
- Device / record source (tick): Computer / Storage Media, DVR, Mobile, Flash Drive, CD/DVD, Server, Cloud, Other: {{IO: source}}
- Make & model, colour, serial number, IMEI/UIN/UID/MAC/Cloud ID: {{IO: device details}}
- Owned / maintained / managed / operated by the party: {{IO: select}}
- HASH value(s): see section 1 (copy per record or attach the hash report).
- Date (DD/MM/YYYY), time (IST, 24 h), place, name and signature: {{IO: fill at signing}}

## 3. Part B fields (to be filled by the Expert; the tool leaves these blank)
- Name, relation, residence / employment: {{Expert: details}}
- Device / record source and device details: {{Expert: details}}
- HASH value(s): to be computed independently by the expert; section 1 is for comparison only.
- Name, designation and signature: {{Expert: fill at signing}}

## 4. What the tool can and cannot state
- Can state: each file's SHA-256 at intake, the time it was logged, and whether it is unchanged now (R4).
- Cannot state: the device facts, lawful control, or that the device "was working properly" (s.63(2) conditions). Those are declarations by the party and the expert.
- A hash shows a file has not changed since intake; it does not show the content was genuine before intake (rules R1 to R3 and R5 address that).

---
Generated from the evidence log of case {{Evidence.case_id}}. To be checked by the IO. Synthetic data in the prototype.
