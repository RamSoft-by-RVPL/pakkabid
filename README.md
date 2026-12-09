# PakkaBid

Know before you bid.

PakkaBid tells a small firm whether it can bid on a GeM (Government e Marketplace) tender, shows the page and clause behind every check, lists the documents the bid needs and prepares a bid pack to sign. A person reviews and submits on GeM; the tool never files a bid.

- Prototype: https://pakkabid.ramyaventures.in
- To try it, click "Try the demo" on the home page, or log in with `demo@tenderbid.local` / `demo1234`. The demo firm is a fictional MSE manufacturer.
- Entry for HACK FOR GOOD, VYUH 11.0 (IBS Hyderabad). Domain: Commerce.

## The problem

MSMEs won Rs 2,37,235 crore on GeM in FY 2025-26, 47.2% of everything bought there (Rajya Sabha reply, reported by KNN India, 12 Aug 2026). But every bid is its own PDF of 5 to 17 pages, and the conditions are spread across it: a table on page 1, a relaxation clause further down, the buyer's own terms at the end and often a separate attached file. A small firm has no tender desk, so it either pays a consultant per bid or skips tenders it could have won.

In the 60 open bids this repository ships with, 24 relax turnover and experience for MSEs, 8 had their closing date moved after the PDF was made, and 33 point to a separate terms file outside the PDF.

## What it does

- Verdict: can bid, can bid on a waiver, check first or cannot bid, with each condition written as "asks X, you have Y". Every line carries its page number, and clicking it opens that page with the words marked.
- Buyer's own terms: the free-text clauses and the attached terms file are read too, with OCR for scanned pages. Clauses that can get a bid rejected are listed first.
- Document checklist: what the bid asks for against what the firm already holds.
- Bid pack: one PDF with the eligibility report and the declarations filled in from the firm's profile, plus Word copies of the letters. A fact the profile does not have is left as a marked blank.
- Open more: the rules run again on every tender with one thing changed (Udyam registration, DPIIT recognition, a BIS licence) to show how many more tenders each step opens.
- Find on GeM: fetches live bids for what the firm sells, or one bid by its number.
- For buyers: screen a list of vendors against a tender, with the reason for each.

## Run

    uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
    .venv/bin/python build_cache.py     # parse the 60 tenders into data/parsed.json
    app/run.sh                          # web app on http://127.0.0.1:8765

No `uv` ? `python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt` does the same.

The 60 tender PDFs, the buyers' attached files and their text (OCR already done) are in the repository, so nothing has to be downloaded. `tesseract` is needed only to read a new scanned attachment, and Google Chrome only for "Find on GeM".

## Tests

    .venv/bin/python -m pytest -q       # 736 tests, about 4 minutes

The suite is in `tests/`. It covers the parser on all 60 real PDFs, the rules, the buyer's terms reader, product matching, the bid pack (page counts and byte-identical output), the what-if module, accounts and sessions, per-account data separation and the vendor screening. `tests/crosscheck.py` is a second reader written a different way (flat text and one pattern per field) that is compared with the parser.

Two records of testing beyond the unit tests:

- `QA-REPORT.md`: a test round on 7 Dec 2026. Six accounts were walked through every feature, 103 API checks and 26 browser steps were run, and the program's readings were compared with an independent AI reading of the same tenders. It lists the bugs found and fixed.
- `VERDICT-CHECK.md`: verdicts on 20 tender and firm pairs checked against the PDFs. The labels were written by an AI assistant, not by a person, and the file says so.

## How it works

| Part | File | What it does |
|---|---|---|
| Parser | `tender_agent/parse.py` | Reads the Bid Details table of a GeM bid PDF cell by cell. No AI. Every field keeps the page and label it came from. |
| Rules | `tender_agent/rules.py` | Compares the bid with a company profile: pass, fail, exempt or review per condition, a document checklist, and warnings. Plain arithmetic. |
| Buyer terms | `tender_agent/atc.py`, `tender_agent/meaning.py` | Reads the buyer's free-text extra terms and flags penalties, extra documents and clauses that cancel an exemption. |
| Attached files | `tender_agent/attachments.py` | Fetches the buyer's separate terms file from the link in the bid and reads it, with OCR for scans. |
| Products | `tender_agent/products.py` | Reads what a firm sells from its own words and matches it to tender items by meaning, with fixed rules and a word list. |
| Bid pack | `tender_agent/bidpack.py`, `tender_agent/docx_lite.py` | The report and declarations as PDF and Word. |
| What-if | `tender_agent/whatif.py` | Re-runs the rules with one fact changed. It has no rules of its own. |
| GeM fetch | `tender_agent/gem_fetch.py` | Finds bids on bidplus.gem.gov.in and downloads their PDFs, one request at a time. |
| App | `app/` | Python standard library server, plain JavaScript front end, accounts, the dashboard and the buyer's screening. See `app/README.md`. |

The verdict order is: any fail means not eligible; else any review means needs review; else any exemption used means eligible with exemption; else eligible. A figure missing from the profile is always review, never pass.

## Data

`data/tenders/` holds 60 real GeM goods bids (standard category bids, not custom or BOQ), downloaded on 6 Dec 2026 from bidplus.gem.gov.in. `data/bids_index.json` is the GeM listing row for each, including the live end date.

Two things the data taught us:
- 8 of the 60 bids were extended after the PDF was made. The PDF still prints the old end date, so the live listing date is used when there is one.
- 33 of the 60 link a separate terms file that is not inside the PDF. 30 of the 33 are read. The other 3 could not be read and get a warning.

## What is real and what is not

- Real: the 60 tenders, every clause quoted, the parser and the rules.
- Fictional: the company profiles in `data/profiles/` and the demo accounts. They are examples, not real firms.
- Not done: filing a bid. A person reviews and submits on GeM.
- Not checked: the firm's own claims and the price.
- Limit: the 60 tenders are a sample of bids that closed 7 to 12 Dec 2026, not all of GeM. Percentages describe this sample only.

## Team

Team Vagabonds, IIM Mumbai

| Member | Worked on |
|---|---|
| Harsh Bajpai | Parser, rules, buyer's terms and the first web app |
| Manas Bharadia | Bid pack, what-if module, live GeM fetch, product matching, accounts, the buyer's screening, integration and design |
| Jinshri Jain | Research and the deck |

## Where this project has been entered before

PakkaBid was started at the IIM Mumbai BUILDATHON on 6 Dec 2026 and presented there by a team of four: the three members above and Abhishek Kaushal, who worked on market research, pricing and the deck. He is not on the Hack for Good team. The work since 6 Dec (live GeM fetch, accounts, product matching, the buyer's screening and the test round) was done by this team.

## AI tools used

In the product: none. The verdict, the reading of the buyer's terms and the product matching are fixed rules, so the same PDF gives the same answer every time and every answer can be traced to a page. Scanned pages are read with tesseract OCR, which is not a language model.

While building:
- Claude Code (Anthropic) was used as a coding assistant for the parser, the rules, the app, the bid pack and the tests.
- In the 7 Dec test round, AI readings of the tenders were used as a yardstick to check the rules (`QA-REPORT.md`), and an AI assistant wrote the labels in `VERDICT-CHECK.md`.

## Libraries and other material

- Python 3.12: PyMuPDF (reading PDFs), reportlab (bid pack PDF), pandas, numpy, Playwright driving Google Chrome (Find on GeM), pytest, tesseract (OCR)
- Front end: plain HTML, CSS and JavaScript, no framework
- Design reference: the Mercury design notes from getdesign.md
- Fonts, self-hosted in `app/static/fonts/`, all under the SIL Open Font License: Inter, IBM Plex Sans, Red Hat Display and Text, Bricolage Grotesque, Instrument, JetBrains Mono
- Tender documents: public bid PDFs from bidplus.gem.gov.in
