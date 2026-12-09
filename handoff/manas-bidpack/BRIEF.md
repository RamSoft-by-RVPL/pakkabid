# Tender Bid Agent: build the bid pack PDF

This is one self-contained piece of a hackathon project (IIM Mumbai Buildathon, today). Three other
pieces are being built in parallel on another laptop. Your output gets dropped into that project
unchanged, so follow the function signature, file names and data shapes below exactly. Do not
redesign them.

## The project in five lines

Small firms skip government tenders because one bid means reading a 15 to 20 page GeM (Government
e-Marketplace) document and one missed clause gets the bid rejected. Our tool takes a real GeM bid PDF
(goods only) plus a company profile and returns: an eligibility verdict with the page and clause
behind every check, a document checklist (have / missing), and warnings (deposit, deadline, penalty).
A human reviews and submits. The tool never files a bid.

Already built by the others: the PDF parser, the eligibility rules, the web app. They produce the
JSON you receive.

## Your piece

A Python module `bidpack.py` that turns that JSON into one PDF, the "bid pack", which the owner
prints, signs and uploads. It has two halves:

1. The report: what the tool found, every line traceable to a page of the tender.
2. Draft declarations: the standard letters a GeM goods bid asks for, pre-filled from the company
   profile, each on its own page, ready to sign.

## Exact interface

```python
def build_pack(parsed: dict, profile: dict, result: dict, out_path: str) -> dict:
    """Writes the PDF to out_path. Returns
    {"path": str, "pages": int, "declarations": [str, ...], "blanks": [str, ...]}"""
```

- `declarations`: the titles of the declaration pages actually included, in order.
- `blanks`: the profile keys that were missing and were left as a blank line in the PDF.
- Also a CLI: `python bidpack.py samples/exempt_mse.json out.pdf` where the JSON file holds
  `{"parsed": ..., "profile": ..., "result": ...}`. Print the returned dict as JSON.
- Python 3.12. The only third-party import allowed in `bidpack.py` is `reportlab`. No network, no
  AI or LLM call, no other files read at run time. Same input must give the same PDF content.

## Input shapes

Three real examples are in `samples/`. They come from live GeM bids, parsed by our parser. Build and
test against all three.

`parsed`:
- `bid_no` (e.g. `GEM/2026/B/8333684`), `file`, `pages`
- `fields`: `end_date` (ISO), `opening_date`, `validity_days`, `ministry`, `department`,
  `organisation`, `office`, `item_category`, `quantity`, `min_turnover_lakh`, `oem_turnover_lakh`,
  `experience_years`, `past_performance_pct`, `mse_relaxation` and `startup_relaxation`
  (`none` / `experience` / `turnover` / `experience_and_turnover`), `emd_amount` (rupees),
  `epbg_pct`, `epbg_months`, `estimated_value`, `bid_type`, `ra_enabled`, `mii_only_local`,
  `mii_purchase_pref`, `mse_purchase_pref`, `local_content_class1_pct`, `local_content_class2_pct`,
  `delivery_days`, `documents_required` (list of strings), and a few more
- `sources`: `{field: {"page", "label", "text"}}`, where that field was read from
- `clauses`: `{field: {"page", "text"}}`, the standard GeM clause for that field
- `atc`: `[{"n", "heading", "text", "page"}]`, the buyer's extra terms (free text)

`profile`:
- Always present: `name`, `is_mse`, `is_startup`, `is_oem`, `avg_turnover_lakh`,
  `experience_years`, `documents` (names the firm already holds, same strings as
  `documents_required`)
- Optional, may be absent or null: `address`, `gstin`, `pan`, `udyam_no`, `dpiit_no`,
  `signatory_name`, `signatory_designation`, `place`, `local_content_pct`

`result`:
- `verdict`: `eligible` / `eligible_with_exemption` / `not_eligible` / `needs_review`
- `checks`: `[{"id", "name", "required", "company", "status", "reason", "page", "clause"}]`,
  status is `pass` / `fail` / `exempt` / `review`
- `documents`: `[{"name", "status", "page"}]`, status is `have` / `missing`
- `warnings`: `[{"level", "title", "detail", "page", "clause"}]`, level is `high` / `medium` / `info`

Any field can be null or absent. Any list can be empty. Unknown extra keys will appear later
(the rules engine is still growing): ignore them, never crash. Never print the text `None`.

## What the PDF contains, in this order

A4 portrait, 18 mm margins, page number and bid number in the footer of every page.

1. Summary page
   - Title "Bid pack", bid number, item, buyer (organisation, else department, else ministry),
     quantity, bid end date written as `12 Dec 2026, 15:00`, days left counted from today
   - The verdict in one line of plain words: "Eligible", "Eligible under the MSE or startup
     relaxation", "Not eligible", "Needs a human check". Coloured tag next to it.
   - Money at a glance: deposit (EMD), performance guarantee, estimated value, where present
   - One line under it: "Prepared by Tender Bid Agent for review. Check every line against the
     tender before you sign. Nothing here has been submitted."
2. Eligibility checks: a table with condition, what the tender asks, what the firm has, result,
   and "p. N" for the page. Under each row, the clause text in small grey type (cut at about
   300 characters with an ellipsis).
3. Document checklist: a tick box per document, "Have" or "Missing", page reference. Missing ones
   first. A count line on top: "7 documents asked, 2 ready, 5 to arrange".
4. Warnings: high first, then medium, then info. Title in bold, detail under it, page reference.
5. Buyer's extra terms: the `atc` list as numbered items with heading and page, text cut at about
   400 characters. Skip this section if the list is empty.
6. Draft declarations, one per page (rules below).

## Declarations: which ones, and when

Each is a formal letter: company name and address at the top, date, "To, the buyer" line
(organisation and office from the tender), subject line with the bid number, body, then a signature
block (name, designation, place, date, "Signature and stamp"). Fill everything the profile gives.
For a missing value print a ruled blank about 50 mm wide and add its key to `blanks`.

Include a declaration only when its condition holds:

| Title | Include when |
|---|---|
| Undertaking of non-blacklisting | always |
| Declaration under Rule 144 (xi) of the General Financial Rules (land border) | always |
| Acceptance of bid terms (no deviation) | always |
| Declaration of MSE status | `profile.is_mse` and (`mse_relaxation` is not `none`, or `mse_purchase_pref` is true, or `emd_amount` is set) |
| Declaration of startup status | `profile.is_startup` and `startup_relaxation` is not `none` |
| Self-certification of local content (Make in India) | `mii_only_local` or `mii_purchase_pref` is true |
| Request for exemption from the deposit (EMD) | `emd_amount` is set and (`profile.is_mse` or `profile.is_startup`) |

Body text: write short, plain, neutral declaration wording yourself, three to five sentences each.
The MSE one states the Udyam number. The startup one states the DPIIT number. The local content one
states `local_content_pct` and, when the tender gives them, the Class 1 and Class 2 thresholds from
`local_content_class1_pct` and `local_content_class2_pct`. The EMD one quotes the deposit amount and
the page it is on.

Hard rules for the wording:
- Every declaration page carries, in small type at the bottom: "Draft prepared by Tender Bid Agent.
  The firm must check this against the tender and its own records, then sign."
- Do not invent facts about the firm. Only use what the profile holds.
- Do not quote law or rule text from memory, and do not state that an exemption is granted. The
  request page asks for the exemption "as the tender provides on page N", nothing stronger.
- Do not claim the format is the official GeM format. It is a draft in standard letter form.

## Look

Plain and official, like a document a chartered accountant would hand over. Not a marketing page.

- Fonts: Helvetica and Helvetica-Bold (built into reportlab). No font files.
- Ink `#15181c`, secondary text `#454c55`, muted `#6b737d`, hairlines `#d9dbde`, accent `#123c69`
- Status colours (text on wash): pass / have `#00560d` on `#e8f6ea`; fail / missing `#94181a` on
  `#fbebeb`; exempt / medium `#5e4100` on `#fdf3d9`; review / info `#123c69` on `#e6eef8`
- Sentence case for every heading. Small uppercase only for the tiny label above a section title.
- No coloured bar down the side of any box. No emoji, no icons drawn from symbols.
- No em dashes and no arrow characters anywhere in the PDF text.

## Traps that have bitten us, please avoid

- Write `Rs 30,000`, never the rupee sign. Helvetica has no rupee glyph and it prints as a box.
- Indian digit grouping for money: `3,58,800`, not `358,800`.
- Some item names contain Hindi or other non-Latin characters that Helvetica cannot draw. Replace
  any character outside Latin-1 with nothing and collapse the spaces, so no black boxes appear.
- Long clause text and long unbroken strings must wrap inside the table cell, never run off the page.
  Escape `&`, `<`, `>` before passing text to a reportlab Paragraph.
- A table longer than a page must split across pages with its header row repeated.
- `end_date` can be null or already past. Then say "No end date read" or "Closed" instead of a
  negative number of days.

## Tests

`test_bidpack.py`, run with `pytest`. It may import `pymupdf` to read the PDF back. For each of the
three samples:
- the file is written and the page count equals the returned `pages`
- the bid number, the item name and the verdict words appear in the extracted text
- every title in the returned `declarations` appears in the text, and the conditions in the table
  above hold (the startup sample has no MSE page, and so on)
- the text contains no `None`, no rupee sign, no black box character, no em dash
- `blanks` is empty for `exempt_mse` except `dpiit_no` if you use it, and non-empty for the other two
- an input with `checks`, `documents`, `warnings` and `atc` all empty still builds
- an input where every optional field is null still builds

Then open each PDF yourself, look at every page, and fix anything that overlaps, overflows or looks
broken. A passing test is not enough: the rendered pages are what the judges see.

## What to send back

One zip named `manas-bidpack.zip` containing exactly:

```
bidpack.py
test_bidpack.py
out/exempt_mse.pdf
out/not_eligible_startup.pdf
out/eligible_established.pdf
NOTES.md
```

`NOTES.md`, half a page: the pytest result line, anything in this brief you could not do and why,
and a ten line plain explanation of how `bidpack.py` works that Manas can say out loud to a judge
(every team member has to be able to explain the build).

## Not your piece

Do not write a parser, eligibility rules, a web page or an API. Do not change the sample JSON. If
something in this brief looks wrong, build it as written and say so in `NOTES.md`.
