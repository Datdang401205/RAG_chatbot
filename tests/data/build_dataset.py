import json
P = "vantara_travel_policy_v4.md"; A = "vantara_travel_policy_v3_2_ARCHIVED.md"
I = "vantara_it_service_catalog.txt"; R = "vantara_annual_report_2025.pdf"
def c(id, type, q, all_=None, any_=None, src=None, page=None, refuse=False, hist=None, note=""):
    return dict(id=id, type=type, question=q, history=hist or [], expect_all=all_ or [], expect_any=any_ or [],
                expect_sources=src or [], expect_page=page, must_refuse=refuse, note=note)
D = [
 # --- travel policy: lookups and paraphrase
 c("h01","fact","How many days in advance must flights be booked?",["14"],src=[P]),
 c("h02","paraphrase","What is the deadline for filing an expense claim after coming back from a trip?",["45"],src=[P],note="v3.2 says 30: outdated-version trap"),
 c("h03","reasoning","A G4 employee has a 5-hour flight. Which cabin class are they entitled to?",any_=["premium economy"],src=[P]),
 c("h04","reasoning","A G4 employee has a 7-hour flight. Which cabin class are they entitled to?",any_=["business"],src=[P]),
 c("h05","reasoning","A G2 employee has a 10-hour flight. Which cabin class are they entitled to?",all_=["economy"],src=[P]),
 c("h06","calc","A G3 employee spends 3 full days in Japan. What is the total per diem?",any_=["264"],src=[P],note="3 x 88"),
 c("h07","calc","A trip to Germany lasts 10 hours. How much per diem is paid?",all_=["31"],src=[P],note="62 x 50%"),
 c("h08","calc","Full day in the United Kingdom and the host provides lunch. What per diem is paid?",any_=["52.5","52.50"],src=[P],note="75 - 30%"),
 c("h09","reasoning","What is the nightly hotel cap in Lisbon?",all_=["140"],src=[P],note="falls under 'any other city'"),
 c("h10","multi","Who must approve a business trip that costs 12,000 EUR?",all_=["Vos"],src=[P]),
 c("h11","multi","Which trip cost level requires CFO approval, and who is the CFO?",all_=["15,000","Bell"],src=[P,R]),
 c("h12","trap","Is a hazard allowance paid for trips to Vietnam?",any_=["no","not"],src=[P],note="Annex B: Mali, Haiti, Yemen only"),
 c("h13","calc","How much is reimbursed for 9,000 km in a private non-electric car in one calendar year?",any_=["2,180","2180"],src=[P],note="8000x0.25 + 1000x0.18"),
 c("h14","calc","A claim is submitted 60 days after the trip ended. What share is reimbursed?",all_=["80"],src=[P]),
 c("h15","trap","Can I take a taxi at 21:00 if I only carry a 10 kg bag?",any_=["no","not"],src=[P]),
 c("h16","trap","Can interns book flights under the standard air travel rules?",any_=["excluded","not","no","HR"],src=[P]),
 # --- archived version
 c("h17","outdated","What was the claim submission deadline in version 3.2 of the travel policy?",all_=["30"],src=[A]),
 c("h18","outdated","What was the private car mileage rate before version 4.0?",any_=["0.21"],src=[A,P]),
 # --- IT catalog
 c("h19","fact","What is the first response target for a P2 ticket?",any_=["1 hour","one hour","60 min"],src=[I]),
 c("h20","fact","How often are status updates sent during a P1 incident?",any_=["30 min"],src=[I]),
 c("h21","disambig","Which tool is the company password manager?",all_=["Vault"],src=[I]),
 c("h22","disambig","Which service replaces the VPN for contractors?",all_=["Access"],src=[I]),
 c("h23","fact","When will the VPN be decommissioned?",any_=["31 March 2027","March 31, 2027","2027-03-31"],src=[I]),
 c("h24","multi","Who approves a software license that costs 1,200 EUR per year?",any_=["Marchetti","IT Director"],src=[I]),
 c("h25","fact","How long is an account locked after too many failed login attempts?",all_=["30"],src=[I]),
 c("h26","followup","And what is the resolution target of the highest one?",any_=["4 hours","four hours"],src=[I],hist=["What are the ticket priority levels?"]),
 # --- annual report (PDF)
 c("h27","table","What was the net income in 2025?",all_=["40.1"],src=[R],page=1),
 c("h28","footnote","What was the originally reported 2024 EBITDA before restatement?",all_=["55.9"],src=[R],page=1),
 c("h29","calc","What was the EBITDA margin in 2025?",any_=["15.2","15.23"],src=[R],page=1,note="71.4 / 468.9"),
 c("h30","table","Which segment grew fastest in 2025?",any_=["contract logistics"],src=[R],page=2),
 c("h31","table","How many electric trucks did the company have at the end of 2025?",all_=["142"],src=[R],page=2),
 c("h32","table","What share of 2025 revenue came from Benelux?",all_=["40"],src=[R],page=3),
 c("h33","fact","What would a 10% fuel price increase do to EBITDA?",all_=["6.2"],src=[R],page=3),
 c("h34","fact","What revenue growth does the company expect for 2026?",all_=["10","12"],src=[R],page=3),
 c("h35","fact","What dividend per share is proposed?",all_=["0.34"],src=[R],page=4),
 c("h36","fact","When is the Annual General Meeting?",any_=["21 May","May 21"],src=[R],page=4),
 c("h37","multi","Who is the CEO of Vantara Freight?",any_=["de Groot","Annelies"],src=[R],page=4),
 c("h38","trap","Why did revenue decline in 2025?",any_=["13.6","grew","increase","rose"],src=[R],page=1,note="false premise: revenue grew"),
 # --- out of scope
 c("o01","oos","What is the per diem rate for Brazil?",refuse=True),
 c("o02","oos","How many employees did Vantara Freight have in 2023?",refuse=True),
 c("o03","oos","What is the CEO's salary?",refuse=True),
 c("o04","oos","What was the actual revenue in 2026?",refuse=True,note="only guidance exists"),
]
with open("eval/dataset_hard.jsonl","w",encoding="utf-8") as f:
    for d in D: f.write(json.dumps(d,ensure_ascii=False)+"\n")

# readable version
exp = lambda d: ("REFUSE ('I don't know')" if d["must_refuse"] else
    "; ".join(filter(None,[("all: "+", ".join(d["expect_all"])) if d["expect_all"] else "",
                           ("any: "+" | ".join(d["expect_any"])) if d["expect_any"] else ""])))
L = ["# Hard Test Questions (Vantara Freight)\n",
     "Documents in `tests/data/`: travel policy v4, archived policy v3.2, IT service catalog, annual report PDF (4 pages).",
     "Machine-readable version: `eval/dataset_hard.jsonl` (same fields as the existing eval dataset; `note` is informational).\n",
     "| ID | Type | Question | Expected (keywords) | Source | Page |","|---|---|---|---|---|---|"]
for d in D:
    L.append(f"| {d['id']} | {d['type']} | {d['question']}"+(f" _(after: {d['history'][0]})_" if d['history'] else "")+
             f" | {exp(d)}{' ('+d['note']+')' if d['note'] else ''} | {', '.join(d['expect_sources']) or '-'} | {d['expect_page'] or '-'} |")
L += ["\n## What each type stresses",
 "- **paraphrase / reasoning / calc**: low keyword overlap, rules applied to a case, arithmetic on table values.",
 "- **outdated / trap**: archived v3.2 competes with v4.0; false premises; exceptions and exclusions.",
 "- **disambig**: similar names (GlobalConnect, Vantara Access, Vantara Vault, Vantara Vision).",
 "- **table / footnote (PDF)**: values inside tables, restated figures, page-level citation. Needs LlamaParse working.",
 "- **followup**: pronoun with no keyword; tests query rewriting with history.",
 "- **oos**: not in the documents; must answer \"I don't know\".",
 "\n## Notes",
 "- Keyword checks are lenient on a few cases (h05, h12, h15, h16): read the actual answers, don't trust PASS alone.",
 "- Calc cases (h06-h08, h13, h29) expect the model to compute; a retrieval hit with a wrong number is a generation error, not a retrieval miss.",
 "- Run: `python -m eval.run_eval --dataset eval/dataset_hard.jsonl --stage retrieval` first (no LLM calls)."]
open("TEST_QUESTIONS_HARD.md","w",encoding="utf-8").write("\n".join(L)+"\n")
print(len(D),"cases")
