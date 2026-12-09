# PakkaBid: web app and dashboard

The demo screen. Everything in this folder is the app; the reading and the rules live in `../tender_agent/`.

## Run

    app/run.sh            # http://127.0.0.1:8765

Stdlib `http.server`, no build step, no CDN, so it works with the Wi-Fi off. It uses the project `.venv`
(PyMuPDF is the only import beyond the standard library, for page images). The server restarts itself
when any `tender_agent/*.py` or `app/*.py` file changes, and re-reads the 60 PDFs (about 12 s) when
`tender_agent/parse.py` changes. A cold start with a warm cache is instant.

## What is on screen

- This week (`#/`): a ring with the number of tenders the firm can bid on out of 60, three facts (deposit
  waived, tenders opened by MSE or startup status, the condition that loses the most), the three biddable
  tenders that close first, and a closing calendar: one column per closing day, a card per tender the
  firm can bid on (verdict, documents to get, worth). Tenders it cannot bid on are only counted at the
  foot of each day; the count opens them in the list.
- All tenders (`#/all`): all 60 in one list with the reason in words, filtered by verdict or searched by
  item, buyer or bid number. Filtering works on what is already loaded.
- Open more (`#/more`): what would open more tenders for this firm, from `tender_agent.whatif`. A ladder from
  today's count through each step (Udyam, DPIIT, BIS licence), one card per step with the tenders it opens and
  the deposit the standard clause would waive, the tenders lost on exactly one condition, and the profile
  facts still missing. Every figure re-runs the real rules on all 60 tenders; nothing is estimated. The home
  screen shows a one-line teaser of it, and a tender the firm cannot bid on says which step would open it.
- Patterns (`#/patterns`): three bar charts (what rules the firm out, what tenders give small firms,
  documents to arrange). A bar in the first chart lists the tenders it fails.
- Tender (`#/t/<file>`): left, the verdict as a sentence, one bar segment per condition, then each
  condition as "Asks X, you have Y" with its page and status; below it what can get a bid rejected, and
  folded lists of terms to price in and good-to-know lines. Right, when it closes with the bid pack
  button, the document checklist (tick one when it is in hand and the verdict is worked out again), and
  a crop of the page that decides the verdict. Every "p. N" (or "attached file p. N" for the buyer's
  attached terms file) opens that page over the right column with the cited words marked. A scanned page
  cannot be marked, so the words are quoted above it instead.
- A PDF that is not a GeM bid gets "This is not a GeM bid document", not a verdict.
- Company profile (top right): the team's sample firms from `data/profiles/` plus three more examples, or
  type your own. Saved in the browser.
- Check a tender PDF (top right, or drop a file anywhere): reads a PDF that is not in the 60.

## Files

- `server.py`   routes, cache, page images, clause location, the dashboard sums
- `adapter.py`  the only place that touches `tender_agent`; stand-ins when a part is missing
- `static/`     `index.html`, `app.css`, `app.js` (plain JS)
- `cache/`      parsed tenders, keyed by PDF and by parser version. Safe to delete
- `uploads/`    PDFs dropped into the app
- `packs/`      bid packs made by `tender_agent.bidpack`, once that exists
- `fixtures/`   one stored tender, used only if the parser cannot be imported

## What the app adds on top of the engine

- Live closing dates. 8 of the 60 bids were extended after their PDF was made, so the PDF still carries
  the old date. `enrich()` lays `data/bids_index.json` (the live GeM listing) over the parsed fields before
  the rules run, and keeps the PDF's date as `pdf_end_date`. An uploaded PDF has no listing, so its date
  is the PDF's.
- Honest modes. If the rules or the parser cannot be imported the app still runs on stand-ins and says so
  in a yellow bar. No bar means the real engine answered.

## Engine functions the adapter looks for

    tender_agent.parse.parse(pdf_path) -> parsed
    tender_agent.rules.evaluate(parsed, profile) -> result
    tender_agent.atc.read_atc(parsed) -> {"flags", "extra_documents"}           optional
    tender_agent.bidpack.build_pack(parsed, profile, result, out_path) -> info  optional, adds the
                                                                                 "Download bid pack" button
    tender_agent.whatif.what_if(parsed_list, profile, evaluate, emd_exempt)     optional, adds "Open more"
                                                                                 (POST /api/whatif)

## Design

Mercury, from getdesign.md (the Mercury DESIGN.md), chosen by Manas on 6 Dec 2026 over the closing-day planner.
- Night bar (`#171721`) on top, near-white canvas (`#fbfcfd`), white and lavender (`#edecfb`) cards with 12 to
  16 px corners and no heavy shadows. The two summary heroes (home count, Open more ladder) are night cards.
- One indigo action colour (`#5266eb`) on 40 px pills; secondary actions are soft translucent pills.
- Inter at light weights (body 400, UI 450, headings 450 to 500), self-hosted in `static/fonts/inter.woff2`
  (SIL OFL, licence beside it), so nothing needs the network.
- The closing-day layout and every rule below are kept: four verdict colours with one meaning each, always
  with a word beside them (green can bid, indigo waiver, amber check first, red cannot bid); yellow only marks
  cited words; lines the page already says elsewhere are not repeated.

Earlier look (closing-day planner, Red Hat fonts) is in git history; its fonts are still in `static/fonts`.
