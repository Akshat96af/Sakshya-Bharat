DRAFT FOR IO REVIEW. NOT SENT. Case {{HoldCandidate.case_id}}, revision {{HoldCandidate.revision}}, hold candidate {{HoldCandidate.hc_id}}

From: {{IO: name}}, {{IO: rank}}, {{IO: police station}}, {{IO: district}}
To: The Nodal Officer / Branch Manager, {{Entity.bank}} {{IO: branch or nodal office address}}
Date: {{IO: date}}

Subject: Request to place a hold (debit freeze / lien) limited to ₹{{HoldCandidate.amount_paise | rupees}} on account {{Entity.accounts[0]}}, in FIR No. {{IO: FIR number}} dated {{IO: FIR date}}
[LEGAL CHECK: whether "hold", "lien" or "debit freeze" is the right term for this bank and SOP; see claims_check.md B9, B10]

Sir / Madam,

1. An FIR has been registered at {{IO: police station}} under {{IO: offence sections}} on a complaint of online financial fraud. [LEGAL CHECK: offence sections are entered by the IO from the BNS bare act; the tool does not suggest them]

2. From the bank statements received so far, money traced from the victim's disputed transactions reached the account below:
   - Account: {{Entity.accounts[0]}}   UPI ID(s): {{Entity.upi_ids}}   Name as per statement: {{Entity.names[0]}}
   - Bank: {{Entity.bank}}   IFSC: {{IO: IFSC}}

3. The amount traced to this account is ₹{{HoldCandidate.amount_paise | rupees}}, made up of these transfers:
{{#each Transfer in HoldCandidate.supporting_transfers}}
   - UTR {{Transfer.utr}}, ₹{{Transfer.amount_paise | rupees}}, {{Transfer.ts}}
     Source: {{Transfer.sources[0].file}}, page {{Transfer.sources[0].page}}, row {{Transfer.sources[0].row}}, SHA-256 {{Transfer.sources[0].sha256 | first12}}
{{/each}}
   Balance seen in the latest statement provided: {{Holding.observed_balance_paise | rupees_or "not available"}}.
   Note: {{Holding.note}}. The traced amount is computed with a first-in-first-out assumption over the statements received; it is an estimate for the IO's review.

4. You are requested to place a hold on the above account **limited to ₹{{HoldCandidate.amount_paise | rupees}}**, not the whole account, under section 106 of the Bharatiya Nagarik Suraksha Sanhita, 2023, pending investigation. [LEGAL CHECK: the power cited (BNSS s.106 seizure) and any NCRP-CFCFRMS SOP reference must be confirmed; see claims_check.md B9, B10]

5. Please also provide, for the period {{IO: period from}} to {{IO: period to}}: the full account statement with UTR and counterparty details, KYC details, and onward beneficiary details for debits after the credits listed in para 3.

6. The seizure will be reported to the jurisdictional Magistrate as required. [LEGAL CHECK: reporting requirement under BNSS s.106(3)]

Yours faithfully,

{{IO: name}}
{{IO: rank}}, {{IO: police station}}
(Signature and seal)

---
Approved in the tool by {{Decision.decided_by}} at {{Decision.decided_at}} (decision on hold candidate {{HoldCandidate.hc_id}}, revision {{HoldCandidate.revision}}).
This draft was generated from the statements provided and must be checked by the IO before signing. Generated from synthetic data in the prototype.
