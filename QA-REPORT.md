# PakkaBid test round, 7 Dec 2026

The app was tested in two ways. First, five accounts clicked and called through every feature. Second, an independent AI reading of the same tenders was used as the yardstick. Every rule in the product stays rules-only; the AI was used only to check them.

## How it was tested

**Accounts.** The tests ran on a separate copy of the app on port 8799, so real accounts were not touched. Each account used different features:

| Account | Used |
|---|---|
| Steel maker (MSE, OEM) | Plain-words profile, automatic GeM sync, portfolio, a tender page, bid pack, file upload |
| IT trader with a hard limit ("only 1,000 units") | Product fit, capacity check |
| LED startup (BIS, per-week rate) | Startup relaxation, product fit |
| New firm | Sign-up page, onboarding, every tab, "Read it and fill the form", logout |
| IIM Mumbai-style buyer | Screen vendors in plain words, CSV template, CSV download, uploading its own PDF |
| Demo account | Demo button, wrong password, Open more |

The same flows also ran at phone width (390 px). The API checks also tried attacks and edge cases, including:
- path traversal and a forged session cookie;
- wrong JSON types, damaged PDFs and over-long inputs;
- cross-account access to bid packs.

The scripts are `qa_api.py` (103 checks) and `qa_ui.py` (26 browser steps).

**AI yardstick.** Each check below compares the program with an independent AI reading:

| Check | What was compared |
|---|---|
| Tender reading | Five AI readers each read 12 of the 60 tenders on their own and wrote the fields, the buyer's hard and soft conditions, and verdicts for the two sample firms (`data/profiles`). |
| Product matching | One AI judged 35 kinds of firm against the 104 distinct tender items. |
| Clause reading | One AI labelled 204 buyer-clause sentences, sampled across every kind. |
| Plain-words profiles | 25 firm descriptions, plus 12 new ones held back to check that the fixes were not just tuned to the first set. |

## Results

| What | Before | After |
|---|---|---|
| Fields read from the bid (15 fields × 60 tenders) | 8 differences | 8 differences (the AI's own reading choices, see below) |
| Verdict matches the AI, MSE maker | 46 / 60 | **53 / 60** |
| Verdict matches the AI, trader | 45 / 60 | **51 / 60** |
| Clause kind matches the AI | 158 / 204 | **163 / 204** |
| Clause misreadings that matter (reject / may / not-rejected) | 11 | **6** |
| Product–item pairs match the AI | 3558 / 3640 | **3593 / 3640** |
| Serious matching errors (match ↔ none) | 19 | **0** |
| Plain-words profiles read right | 9 / 25 | **25 / 25** |
| Held-back plain-words profiles read right | 7 / 12 | **12 / 12** |
| Account and API checks passing | 84 / 87 | **103 / 103** |
| Browser steps with no page error or failed request | 24 / 26 | **26 / 26** |

## Bugs found and fixed

### Server and accounts
1. Three requests crashed with a 500 instead of a clear 400:
   - sign-up with a number as the name;
   - opening a tender with no file named;
   - a page number given as text.
2. A damaged PDF could be uploaded, and then crashed the tender page. It is now refused at upload, and any PDF that cannot be read gives a plain message.
3. Several routes worked without logging in: upload, tender, bid pack, portfolio, what-if, locate, screen and describe. The PDF and page images were also open. All now need a login.
4. A bid pack PDF could be downloaded by anyone who had its link. Now only the account that made it can open it.

### The plain-words profile (`products.describe`)
5. "Kumar Traders: dealers of steel utensils" found no products, because noun forms like dealers, suppliers, manufacturers and fabricators were missed.
6. "HP and Dell laptops" gave a product called "HP". Now it gives "HP laptops" and "Dell laptops".
7. "Capacity 50 chairs per day" found no capacity. The "rs" inside "almi**rs**ahs" was taken as rupees.
8. "Turnover 50 lakh per annum" was read as a capacity of 5,000,000 a year.
9. Capacity was missed in "annual capacity 5000 tonnes" and in "20,000 LED bulbs every month". The second also lost its product.
10. "Not an MSE" was not read. "3 years." and "Established 2015" (without "in") gave no experience.
11. Services had no product ("security guard and housekeeping services", "we do AMC of …"). "We sell nothing yet" gave a product called "nothing yet". A place after a comma ("…, Rajkot") was taken as a product.

### Matching a firm to a tender (`products.match`)
12. A firm selling "X and Y" (curtains and furnishing, safes and lockers) was matched as one thing called "X and Y".
13. Broad words had no members: medical equipment, farm machinery, sports equipment, food products, switchgear. "Equipment", "machinery" and "systems" were taken as the thing itself.
14. False matches:
    - "desktop computers" matched a software licence list;
    - "food products" matched a food-processing tool kit and engine oil;
    - "stainless steel vessels" matched a toilet ("W C pan");
    - "security guard services" partly matched accountant hiring;
    - "computer AMC" matched desktop computers.
15. Missed matches:
    - "Supply of utensils / crockeries" and "SS chamcha, karchi", against a utensil maker;
    - "Steel Container 50 Kg", whose head word was taken to be "kg";
    - "Solar … Water Pumping Systems";
    - "Steel Tubes", against steel pipes;
    - "Straw / Bhusa", against fodder;
    - "Suitcase", against travel bags.
16. A service firm (housekeeping) was capped at "partly" on a housekeeping service bid.

### Reading the buyer's clauses (`meaning.read`)
17. "Failure to do the same will lead to disqualification" was missed.
18. "Liable to be considered for disqualification" was missed.
19. "Other bid if any submitted … shall be summarily rejected" was missed: "if any" was taken as a condition.
20. "…resellers … are not eligible to participate" was read as goods rejected, not the bidder shut out.
21. "Goods supplied by the bidder will be rejected" was read as the bid being rejected. "Documents sent via courier … shall not be accepted" and "non-tender-specific authorizations will not be accepted" were read as the bid or goods, not the document.
22. A run-on document list was shown as "**In the bidder's favour:** 7 Affidavit …". Its last item says MSE benefits go "only to the manufacturers", which takes a benefit away, and is now shown as that.
23. "10 years' experience" (with an apostrophe) and "established in India for 15 years" were not seen as conditions on who may bid.
24. "Well established installation…" was taken as an eligibility condition, because "established In…" matched "Installation".

### The verdict (`rules.evaluate`)
25. Licences and certificates asked in the buyer's terms never affected the verdict. These include drug licences, GMP, ISO, test reports and malicious-code certificates. A new check, "Licences the buyer's terms ask for", says "check papers" until the firm has them on file.
26. Figures in the buyer's terms were never checked:
    - "10 years' experience" (8327044 now fails a 2-year firm);
    - "turnover 50% of the estimated value" (8152969 now passes, at 0.71 lakh);
    - turnover in crore.
27. A proprietary (PAC) bid for one make and model only gave a warning. It now needs a look, unless the firm's products name that make.
28. A BIS licence demanded in the buyer's terms did not fail a firm that has none.
29. "Open more" and the reasons on the Patterns page counted every unrelated bid as "one condition away" once a firm listed its products. The chairs-and-almirah firm saw 0 of 357 and "Deals in what is asked: 284". They now cover only the tenders for what the firm sells.

### Buyer screening
30. A CSV `capacity_per` of "annually" was not understood. A vendor with a capacity but no product list got no capacity check.

## Where the AI was wrong and the program right

- **Past performance for a trader (8309500, 8328143).** The AI said not eligible. GeM's clause counts "the bidder **or its OEM**", and the profile has no OEM supply figure, so the program's "check papers" is the correct answer.
- **The "Make in India purchase preference" field (4 tenders).** The AI marked these as true because the bid is *reserved* for Class 1 local suppliers. The program records that as `mii_reserved`, which is a different and stronger rule.
- **8220107.** The AI wrote "no MSE relaxation", but the bid relaxes turnover only, and the program has `mse_relaxation = turnover`.

## Still different, on purpose or left open

- **Papers the firm can sign itself.** The AI treats undertakings, declarations on stamp paper and a no-deviation certificate as "check papers". The program counts them as documents to upload, not as a reason to doubt eligibility. Five tenders differ only because of this.
- **Buyer ATC files that are only a link.** A buyer ATC file given only as a link is read when it was downloaded. Otherwise its "Certificate (Requested in ATC)" stays a document to upload.
- **8336628.** The bid is reserved for 100% local content but lets MSEs take part. The program says "check" and the AI says "eligible". The program's wording already explains that the buyer decides.
- **Six clause sentences are still read differently.** Most are standard GeM paragraphs that apply to every bid, such as "Indian suppliers … not allowed … by some foreign governments".
