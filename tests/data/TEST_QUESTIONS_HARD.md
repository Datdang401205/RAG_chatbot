# Hard Test Questions (Vantara Freight)

Documents in `tests/data/`: travel policy v4, archived policy v3.2, IT service catalog, annual report PDF (4 pages).
Machine-readable version: `eval/dataset_hard.jsonl` (same fields as the existing eval dataset; `note` is informational).

| ID | Type | Question | Expected (keywords) | Source | Page |
|---|---|---|---|---|---|
| h01 | fact | How many days in advance must flights be booked? | all: 14 | vantara_travel_policy_v4.md | - |
| h02 | paraphrase | What is the deadline for filing an expense claim after coming back from a trip? | all: 45 (v3.2 says 30: outdated-version trap) | vantara_travel_policy_v4.md | - |
| h03 | reasoning | A G4 employee has a 5-hour flight. Which cabin class are they entitled to? | any: premium economy | vantara_travel_policy_v4.md | - |
| h04 | reasoning | A G4 employee has a 7-hour flight. Which cabin class are they entitled to? | any: business | vantara_travel_policy_v4.md | - |
| h05 | reasoning | A G2 employee has a 10-hour flight. Which cabin class are they entitled to? | all: economy | vantara_travel_policy_v4.md | - |
| h06 | calc | A G3 employee spends 3 full days in Japan. What is the total per diem? | any: 264 (3 x 88) | vantara_travel_policy_v4.md | - |
| h07 | calc | A trip to Germany lasts 10 hours. How much per diem is paid? | all: 31 (62 x 50%) | vantara_travel_policy_v4.md | - |
| h08 | calc | Full day in the United Kingdom and the host provides lunch. What per diem is paid? | any: 52.5 | 52.50 (75 - 30%) | vantara_travel_policy_v4.md | - |
| h09 | reasoning | What is the nightly hotel cap in Lisbon? | all: 140 (falls under 'any other city') | vantara_travel_policy_v4.md | - |
| h10 | multi | Who must approve a business trip that costs 12,000 EUR? | all: Vos | vantara_travel_policy_v4.md | - |
| h11 | multi | Which trip cost level requires CFO approval, and who is the CFO? | all: 15,000, Bell | vantara_travel_policy_v4.md, vantara_annual_report_2025.pdf | - |
| h12 | trap | Is a hazard allowance paid for trips to Vietnam? | any: no | not (Annex B: Mali, Haiti, Yemen only) | vantara_travel_policy_v4.md | - |
| h13 | calc | How much is reimbursed for 9,000 km in a private non-electric car in one calendar year? | any: 2,180 | 2180 (8000x0.25 + 1000x0.18) | vantara_travel_policy_v4.md | - |
| h14 | calc | A claim is submitted 60 days after the trip ended. What share is reimbursed? | all: 80 | vantara_travel_policy_v4.md | - |
| h15 | trap | Can I take a taxi at 21:00 if I only carry a 10 kg bag? | any: no | not | vantara_travel_policy_v4.md | - |
| h16 | trap | Can interns book flights under the standard air travel rules? | any: excluded | not | no | HR | vantara_travel_policy_v4.md | - |
| h17 | outdated | What was the claim submission deadline in version 3.2 of the travel policy? | all: 30 | vantara_travel_policy_v3_2_ARCHIVED.md | - |
| h18 | outdated | What was the private car mileage rate before version 4.0? | any: 0.21 | vantara_travel_policy_v3_2_ARCHIVED.md, vantara_travel_policy_v4.md | - |
| h19 | fact | What is the first response target for a P2 ticket? | any: 1 hour | one hour | 60 min | vantara_it_service_catalog.txt | - |
| h20 | fact | How often are status updates sent during a P1 incident? | any: 30 min | vantara_it_service_catalog.txt | - |
| h21 | disambig | Which tool is the company password manager? | all: Vault | vantara_it_service_catalog.txt | - |
| h22 | disambig | Which service replaces the VPN for contractors? | all: Access | vantara_it_service_catalog.txt | - |
| h23 | fact | When will the VPN be decommissioned? | any: 31 March 2027 | March 31, 2027 | 2027-03-31 | vantara_it_service_catalog.txt | - |
| h24 | multi | Who approves a software license that costs 1,200 EUR per year? | any: Marchetti | IT Director | vantara_it_service_catalog.txt | - |
| h25 | fact | How long is an account locked after too many failed login attempts? | all: 30 | vantara_it_service_catalog.txt | - |
| h26 | followup | And what is the resolution target of the highest one? _(after: What are the ticket priority levels?)_ | any: 4 hours | four hours | vantara_it_service_catalog.txt | - |
| h27 | table | What was the net income in 2025? | all: 40.1 | vantara_annual_report_2025.pdf | 1 |
| h28 | footnote | What was the originally reported 2024 EBITDA before restatement? | all: 55.9 | vantara_annual_report_2025.pdf | 1 |
| h29 | calc | What was the EBITDA margin in 2025? | any: 15.2 | 15.23 (71.4 / 468.9) | vantara_annual_report_2025.pdf | 1 |
| h30 | table | Which segment grew fastest in 2025? | any: contract logistics | vantara_annual_report_2025.pdf | 2 |
| h31 | table | How many electric trucks did the company have at the end of 2025? | all: 142 | vantara_annual_report_2025.pdf | 2 |
| h32 | table | What share of 2025 revenue came from Benelux? | all: 40 | vantara_annual_report_2025.pdf | 3 |
| h33 | fact | What would a 10% fuel price increase do to EBITDA? | all: 6.2 | vantara_annual_report_2025.pdf | 3 |
| h34 | fact | What revenue growth does the company expect for 2026? | all: 10, 12 | vantara_annual_report_2025.pdf | 3 |
| h35 | fact | What dividend per share is proposed? | all: 0.34 | vantara_annual_report_2025.pdf | 4 |
| h36 | fact | When is the Annual General Meeting? | any: 21 May | May 21 | vantara_annual_report_2025.pdf | 4 |
| h37 | multi | Who is the CEO of Vantara Freight? | any: de Groot | Annelies | vantara_annual_report_2025.pdf | 4 |
| h38 | trap | Why did revenue decline in 2025? | any: 13.6 | grew | increase | rose (false premise: revenue grew) | vantara_annual_report_2025.pdf | 1 |
| o01 | oos | What is the per diem rate for Brazil? | REFUSE ('I don't know') | - | - |
| o02 | oos | How many employees did Vantara Freight have in 2023? | REFUSE ('I don't know') | - | - |
| o03 | oos | What is the CEO's salary? | REFUSE ('I don't know') | - | - |
| o04 | oos | What was the actual revenue in 2026? | REFUSE ('I don't know') (only guidance exists) | - | - |

## What each type stresses
- **paraphrase / reasoning / calc**: low keyword overlap, rules applied to a case, arithmetic on table values.
- **outdated / trap**: archived v3.2 competes with v4.0; false premises; exceptions and exclusions.
- **disambig**: similar names (GlobalConnect, Vantara Access, Vantara Vault, Vantara Vision).
- **table / footnote (PDF)**: values inside tables, restated figures, page-level citation. Needs LlamaParse working.
- **followup**: pronoun with no keyword; tests query rewriting with history.
- **oos**: not in the documents; must answer "I don't know".

## Notes
- Keyword checks are lenient on a few cases (h05, h12, h15, h16): read the actual answers, don't trust PASS alone.
- Calc cases (h06-h08, h13, h29) expect the model to compute; a retrieval hit with a wrong number is a generation error, not a retrieval miss.
- Run: `python -m eval.run_eval --dataset eval/dataset_hard.jsonl --stage retrieval` first (no LLM calls).
